import re
from datetime import date
from decimal import Decimal

from fastapi import APIRouter
from sqlalchemy import func, or_, select

from models import Application, Assignment, Business, Project, User, now
from web import AsBusiness, AsStudent, FormError, Public, check, require

router = APIRouter()
PENDING = ("pending", "under_review")
FINISHED = ("completed", "cancelled")
LEVELS = ("beginner", "intermediate", "advanced")
PAY = ("paid", "stipend", "unpaid")


def published():
    return (
        select(Project)
        .join(Project.business)
        .join(Business.user)
        .where(
            User.suspended_at.is_(None), Project.suspended_at.is_(None), Project.status == "published"
        )
    )


def openings():
    return published().where(Project.deadline >= now().date(), Project.occupied < Project.positions)


@router.get("/")
def home(c: Public):
    return c.render(
        "welcome", projects=c.db.scalars(openings().order_by(Project.id.desc()).limit(3)).all()
    )


@router.get("/student/projects")
def student_projects(c: AsStudent):
    return projects(c)


@router.get("/projects")
def projects(c: Public):
    p = c.params
    stmt = openings()
    categories = c.db.scalars(
        stmt.with_only_columns(Project.category).distinct().order_by(Project.category)
    ).all()
    term = p.get("search", "").strip()
    require(
        len(term) <= 120 and len(p.get("category", "")) <= 100 and len(p.get("difficulty", "")) <= 40,
        400,
    )
    if term:
        stmt = stmt.where(
            or_(
                *(
                    col.icontains(term, autoescape=True)
                    for col in (
                        Project.title,
                        Project.description,
                        Project.category,
                        Project.skills,
                        Business.business_name,
                    )
                )
            )
        )
    for key, col in (
        ("category", Project.category),
        ("difficulty", Project.difficulty),
        ("pay", Project.compensation_type),
    ):
        if p.get(key):
            stmt = stmt.where(func.lower(col) == p[key].lower())
    orders = {
        "newest": Project.created_at.desc(),
        "oldest": Project.id,
        "deadline": Project.deadline,
        "compensation": Project.compensation_amount.desc().nullslast(),
    }
    sort = p.get("sort") or "newest"
    require(sort in orders and (not p.get("pay") or p["pay"] in PAY), 400)
    filters = {
        "category": {"": "All categories", **{v: v for v in categories}},
        "difficulty": {"": "Any level", **{v: v.capitalize() for v in LEVELS}},
        "pay": {"": "All types", **{v: v.capitalize() for v in PAY}},
        "sort": {
            "newest": "Newest",
            "oldest": "Oldest",
            "deadline": "Deadline",
            "compensation": "Highest pay",
        },
    }
    return c.render(
        "projects/index",
        projects=c.page(stmt.order_by(orders[sort], Project.id.desc()), 12),
        filters=filters,
    )


@router.get("/projects/{id:int}")
def detail(c: Public, id: int):
    project = c.find(Project, id)
    owner = c.user == project.business.user
    if project.status == "draft" or project.suspended_at or project.business.user.suspended_at:
        require(owner or c.role == "admin", 404)
    application = None
    if c.role == "student":
        application = c.db.scalar(
            select(Application).where(
                Application.student_id == c.user.student_profile.id, Application.project_id == id
            )
        )
    available = c.db.scalar(openings().where(Project.id == id)) is not None
    return c.render(
        "projects/show", project=project, owner=owner, application=application, available=available
    )


@router.get("/student/dashboard")
def student_dashboard(c: AsStudent):
    profile = c.user.student_profile
    mine = Assignment.student_id == profile.id
    apps = select(Application).where(Application.student_id == profile.id)
    recent = (
        openings()
        .where(~Project.id.in_(apps.with_only_columns(Application.project_id)))
        .order_by(Project.id.desc())
        .limit(3)
    )
    return c.render(
        "student/dashboard",
        profile=profile,
        applications=c.page(apps.order_by(Application.id.desc()), 8),
        ongoing=c.count(Assignment, mine, Assignment.status.not_in(FINISHED)),
        completed=c.count(Assignment, mine, Assignment.status == "completed"),
        projects=c.db.scalars(recent).all(),
    )


@router.get("/business/dashboard")
def business_dashboard(c: AsBusiness):
    profile = c.user.business_profile
    mine = Assignment.business_id == profile.id
    apps = (
        select(Application)
        .join(Project)
        .where(Project.business_id == profile.id, Application.status.in_(PENDING))
        .order_by(Application.id.desc())
    )
    return c.render(
        "business/dashboard",
        profile=profile,
        applications=c.page(apps, 8),
        project_count=c.count(Project, Project.business_id == profile.id),
        ongoing=c.count(Assignment, mine, Assignment.status.not_in(FINISHED)),
        submitted=c.count(Assignment, mine, Assignment.status == "submitted"),
    )


def owned(c, id, lock=False):
    project = c.find(Project, id, lock)
    require(project.business_id == c.user.business_profile.id)
    return project


@router.get("/business/projects")
def manage(c: AsBusiness):
    stmt = (
        select(Project)
        .where(Project.business_id == c.user.business_profile.id)
        .order_by(Project.id.desc())
    )
    return c.render("business/projects", projects=c.page(stmt))


@router.get("/business/projects/create")
def create_form(c: AsBusiness):
    return c.render("business/form", project=Project())


@router.get("/business/projects/{id:int}/edit")
def edit_form(c: AsBusiness, id: int):
    return c.render("business/form", project=owned(c, id))


@router.get("/business/projects/{id:int}/applications")
def applicants(c: AsBusiness, id: int):
    project = owned(c, id)
    apps = select(Application).where(Application.project_id == id).order_by(Application.id.desc())
    return c.render(
        "business/applicants", project=project, applications=c.page(apps), remaining=project.remaining()
    )


@router.post("/business/projects")
def create(c: AsBusiness):
    return save(c, Project(business_id=c.user.business_profile.id))


@router.put("/business/projects/{id:int}")
@router.post("/business/projects/{id:int}")
def change(c: AsBusiness, id: int):
    if c.request.method == "POST" and c.form.get("_method") == "DELETE":
        return remove(c, id)
    return save(c, owned(c, id, True))


def save(c, project):
    status = c.choice("status", ["published", "draft"])
    positions = c.number("positions", 1000)
    if project.id:
        check(
            (project.status == "draft" or status != "draft") and positions >= project.occupied,
            "Keep published listings public and allow space for all selected students.",
        )
    pay = c.choice("compensation_type", PAY)
    amount = None
    if pay != "unpaid":
        value = c.field("compensation_amount", 12)
        check(
            re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", value) and 0 < Decimal(value) <= 10000000,
            "Enter an amount between $0.01 and $10,000,000.",
        )
        amount = Decimal(value)
    try:
        deadline = date.fromisoformat(c.field("deadline", 10))
        check(deadline >= now().date(), "Choose today or a later deadline.")
    except ValueError:
        raise FormError("Choose a valid deadline.")
    project.title = c.field("title", 150)
    project.description = c.field("description", 5000)
    project.category = c.field("category", 100)
    project.skills = c.field("skills", 500, 0)
    project.difficulty = c.choice("difficulty", LEVELS)
    project.duration = c.field("duration", 100)
    project.deadline = deadline
    project.compensation_type = pay
    project.compensation_amount = amount
    project.positions = positions
    project.status = status
    c.db.add(project)
    return c.go("/business/projects", "Project saved.")


@router.delete("/business/projects/{id:int}")
def remove(c: AsBusiness, id: int):
    project = owned(c, id, True)
    require(project.status == "draft" and not project.applications_count)
    c.db.delete(project)
    return c.go("/business/projects", "Draft deleted.")


@router.post("/business/projects/{id:int}/close")
def close(c: AsBusiness, id: int):
    project = owned(c, id, True)
    require(project.status == "published", 409)
    project.status = "closed"
    return c.go(message="Listing closed. You can still review existing applications.")


@router.post("/student/projects/{id:int}/apply")
def apply(c: AsStudent, id: int):
    profile = c.user.student_profile
    check(profile.status == "verified", "Verify your student card before applying.")
    project = c.find(Project, id, True)
    check(
        c.db.scalar(openings().where(Project.id == id)) and project.business.user_id != c.user.id,
        "This project is no longer accepting applications.",
    )
    check(
        not c.count(Application, Application.project_id == id, Application.student_id == profile.id),
        "You have already applied for this project.",
    )
    c.db.add(
        Application(
            student_id=profile.id,
            project_id=id,
            cover_letter=c.field("cover_letter", 5000, 50),
            skills=c.field("skills", 255, 0),
            portfolio_url=c.url("portfolio_url"),
        )
    )
    c.notify(
        project.business.user_id,
        f'{c.user.name} has applied for your project "{project.title}".',
        "/business/projects",
    )
    return c.go(f"/projects/{id}", "Your application has been submitted successfully.")


@router.post("/student/applications/{id:int}/withdraw")
def withdraw(c: AsStudent, id: int):
    app = c.find(Application, id, True)
    require(app.student_id == c.user.student_profile.id)
    check(app.status in PENDING, "This decision is final.")
    app.status = "withdrawn"
    c.notify(
        app.project.business.user_id,
        f"An application for {app.project.title} was withdrawn.",
        "/business/projects",
    )
    return c.go(message="Application withdrawn.")


@router.post("/business/applications/{id:int}/handle")
def decide(c: AsBusiness, id: int):
    app = c.find(Application, id, True)
    project = owned(c, app.project_id, True)
    action = c.choice("action", ["accept", "review", "reject"])
    check(
        app.status in PENDING and (action != "review" or app.status == "pending"),
        "The application has already been processed.",
    )
    if action == "accept":
        # Re-count after the project row lock to serialize decisions for the last position.
        occupied = c.count(
            Assignment, Assignment.project_id == project.id, Assignment.status != "cancelled"
        )
        check(
            occupied < project.positions
            and not app.student.suspended_at
            and app.profile.status == "verified"
            and not project.suspended_at
            and project.status in ("published", "closed"),
            "No position is available or the applicant is no longer eligible.",
        )
        app.status = "accepted"
        c.db.add(
            Assignment(
                application_id=id,
                student_id=app.student_id,
                project_id=project.id,
                business_id=project.business_id,
            )
        )
        c.notify(
            app.student.id,
            f'Your application was accepted. An assignment has been created for project "{project.title}".',
            "/student/assignments",
        )
        message = "Application accepted. Assignment created."
    else:
        app.status = "under_review" if action == "review" else "rejected"
        message = "Application updated."
    if action == "review":
        c.notify(
            app.student.id,
            f"Your application for {project.title} is under review.",
            "/student/dashboard",
        )
    else:
        c.notify(
            app.student.id,
            f'Your application for project "{project.title}" has been {app.status}.',
            "/student/assignments" if action == "accept" else "/projects",
        )
    return c.go(message=message)
