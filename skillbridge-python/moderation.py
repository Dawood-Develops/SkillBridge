from fastapi import APIRouter
from sqlalchemy import delete, or_, select

from market import FINISHED, PENDING, published
from models import (
    Application,
    Assignment,
    Business,
    Event,
    LoginSession,
    Project,
    Report,
    Review,
    Student,
    User,
    now,
)
from web import AsAdmin, Member, check, require

router = APIRouter()
QUEUE = (Student.status == "pending_verification", Student.card_path.is_not(None))


@router.get("/admin/dashboard")
def dashboard(c: AsAdmin):
    stats = {
        "Students": c.count(Student),
        "Verified students": c.count(Student, Student.status == "verified"),
        "Cards to review": c.count(Student, *QUEUE),
        "Businesses": c.count(User, User.role == "business"),
        "Published projects": c.count(published().subquery()),
        "Applications": c.count(Application),
        "Ongoing assignments": c.count(Assignment, Assignment.status.not_in(FINISHED)),
        "Completed": c.count(Assignment, Assignment.status == "completed"),
        "Open reports": c.count(Report, Report.status.in_(PENDING)),
    }
    return c.render(
        "admin/dashboard", stats=stats, events=c.page(select(Event).order_by(Event.id.desc()), 12)
    )


@router.get("/admin/users")
def users(c: AsAdmin):
    mode = c.params.get("filter") or "queue"
    term = c.params.get("search", "").strip()
    require(mode in ("queue", "student", "business", "suspended", "projects") and len(term) <= 120, 400)
    if mode == "projects":
        stmt = (
            select(Project)
            .where(Project.title.icontains(term, autoescape=True))
            .order_by(Project.id.desc())
        )
    else:
        stmt = (
            select(User)
            .outerjoin(User.business_profile)
            .where(
                User.role != "admin",
                or_(
                    User.name.icontains(term, autoescape=True),
                    User.email.icontains(term, autoescape=True),
                    Business.business_name.icontains(term, autoescape=True),
                ),
            )
            .order_by(User.id.desc())
        )
        if mode == "queue":
            stmt = stmt.join(User.student_profile).where(*QUEUE)
        elif mode == "suspended":
            stmt = stmt.where(User.suspended_at.is_not(None))
        else:
            stmt = stmt.where(User.role == mode)
    return c.render("admin/users", mode=mode, records=c.page(stmt))


@router.post("/admin/moderate/{kind}/{id:int}")
def moderate(c: AsAdmin, kind: str, id: int):
    require(kind in ("user", "project"), 404)
    target = c.find(User if kind == "user" else Project, id, True)
    require(kind != "user" or target.role != "admin", 404)
    action = c.choice("action", ["suspend", "restore"])
    c.audit(kind, id, action, c.field("reason", 1000, 5))
    target.suspended_at = now() if action == "suspend" else None
    if kind == "user" and target.suspended_at:
        c.db.execute(delete(LoginSession).where(LoginSession.user_id == id))
    return c.go(message="Moderation decision saved.")


@router.post("/admin/users/{id:int}/verify")
def verify(c: AsAdmin, id: int):
    profile = c.find(Student, id, True)
    action = c.choice("action", ["approve", "reject", "request_resubmission"])
    check(
        profile.status in ("pending", "pending_verification") and profile.card,
        "A current pending card is required for approval.",
    )
    profile.admin_notes = c.field("admin_notes", 1000, 0)
    feedback = c.field("feedback", 500, 0)
    c.audit("student", id, action, profile.admin_notes)
    profile.status = {
        "approve": "verified",
        "reject": "rejected",
        "request_resubmission": "resubmission_required",
    }[action]
    profile.verified_at = now() if action == "approve" else None
    name = profile.user.name
    if action == "approve":
        profile.feedback = None
        message = f"Student {name} has been verified successfully."
        notice = "Your student ID verification has been approved. You can now apply for projects."
    elif action == "reject":
        profile.feedback = feedback or "The document did not confirm current enrollment."
        message = f"Student {name} verification was rejected."
        notice = "Your student ID verification was rejected. " + profile.feedback
    else:
        profile.feedback = feedback or "Please resubmit a clear copy of your current student card."
        message = f"Student {name} has been asked to resubmit documents."
        notice = "Your student ID verification requires resubmission. " + profile.feedback
    c.notify(profile.user_id, notice, "/projects" if action == "approve" else "/student/dashboard")
    return c.go("/admin/users", message)


@router.post("/reports")
def report(c: Member):
    models = {"user": User, "project": Project, "review": Review}
    kind = c.choice("target_type", models)
    id = c.number("target_id", 2**31 - 1)
    item = c.find(models[kind], id, True)
    check(item != c.user, "You cannot report yourself.")
    if kind == "project":
        check(
            item.status != "draft" and item.business.user_id != c.user.id,
            "This item cannot be reported.",
        )
    if kind == "review":
        check(item.reviewer_id != c.user.id, "This item cannot be reported.")
    check(
        not c.count(
            Report,
            Report.reporter_id == c.user.id,
            Report.target_type == kind,
            Report.target_id == id,
            Report.status.in_(PENDING),
        ),
        "You have already submitted a pending report for this item.",
    )
    reason = c.choice("reason", ["spam", "inappropriate", "harassment", "fraud", "other"])
    c.db.add(
        Report(
            target_type=kind,
            target_id=id,
            reporter_id=c.user.id,
            reason=reason,
            description=c.field("description", 2000, 10),
        )
    )
    return c.go(message="Report submitted. Our team will review it.")


@router.get("/admin/reports")
def reports(c: AsAdmin):
    items = c.page(select(Report).order_by(Report.id.desc()), 20)
    ids = [r.target_id for r in items if r.target_type == "review"]
    reviews = c.db.scalars(select(Review).where(Review.id.in_(ids)))
    return c.render("admin/reports", reports=items, reviews={r.id: r for r in reviews})


@router.post("/admin/reports/{id:int}")
def resolve(c: AsAdmin, id: int):
    report = c.find(Report, id, True)
    visibility = c.field("visibility", 10, 0)
    report.status = c.choice("status", [*PENDING, "resolved", "dismissed"])
    report.admin_notes = c.field("admin_notes", 2000, 1 if visibility else 0)
    if visibility:
        require(report.target_type == "review")
        check(visibility in ("hide", "restore"), "Choose a valid visibility.")
        review = c.find(Review, report.target_id, True)
        review.hidden_at = now() if visibility == "hide" else None
        c.audit("review", review.id, visibility, report.admin_notes)
    c.audit("report", id, report.status, report.admin_notes)
    return c.go(message="Report updated.")
