from fastapi import APIRouter
from sqlalchemy import select

from models import Assignment, Review, Submission, now
from uploads import deliver, upload
from web import AsBusiness, AsStudent, Member, check, require

router = APIRouter()
STATUSES = {
    "assigned": "Assigned",
    "active": "In Progress",
    "submitted": "Submitted",
    "revision_requested": "Revision Requested",
    "completed": "Completed",
    "cancelled": "Cancelled",
}
TRANSITIONS = {
    "assigned": {"active", "cancelled"},
    "active": {"submitted", "cancelled"},
    "submitted": {"revision_requested", "completed", "cancelled"},
    "revision_requested": {"submitted", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}


def transition(work, state):
    check(state in TRANSITIONS[work.status], "This assignment cannot be updated in its current state.")
    work.status = state
    if state == "active":
        work.started_at = now()
    elif state == "submitted":
        work.submitted_at = now()
        work.revision_note = None
    elif state == "completed":
        work.completed_at = now()


def owned(c, id):
    work = c.find(Assignment, id, True)
    require(c.user.id in (work.profile.user_id, work.business.user_id))
    return work


def listing(c):
    student = c.role == "student"
    mine = (
        Assignment.student_id == c.user.student_profile.id
        if student
        else Assignment.business_id == c.user.business_profile.id
    )
    stmt = select(Assignment).where(mine).order_by(Assignment.updated_at.desc(), Assignment.id.desc())
    status = c.params.get("status")
    if status:
        require(status in STATUSES, 400)
        stmt = stmt.where(Assignment.status == status)
    return c.render("assignments", student=student, statuses=STATUSES, assignments=c.page(stmt, 8))


@router.get("/student/assignments")
def student_work(c: AsStudent):
    return listing(c)


@router.get("/business/assignments")
def business_work(c: AsBusiness):
    return listing(c)


@router.post("/student/assignments/{id:int}/progress")
def progress(c: AsStudent, id: int):
    work = owned(c, id)
    check(
        work.status in ("assigned", "active", "revision_requested"),
        "Progress cannot be changed in this state.",
    )
    work.progress = c.field("progress", 1000, 0)
    if work.status == "assigned":
        transition(work, "active")
    return c.go(message="Progress saved.")


@router.post("/student/assignments/{id:int}/submit")
@router.post("/student/assignments/{id:int}/resubmit")
def submit(c: AsStudent, id: int):
    work = owned(c, id)
    transition(work, "submitted")
    link = c.url("work_url")
    doc = upload(c, "submission_file")
    check(doc or link, "Attach a file, a link, or both.")
    version = work.submissions[0].version + 1 if work.submissions else 1
    c.db.add(
        Submission(
            assignment_id=id,
            version=version,
            document=doc,
            work_url=link,
            notes=c.field("notes", 2000, 0),
        )
    )
    c.notify(
        work.business.user_id,
        f'{work.student.name} has uploaded a submission (version {version}) for project "{work.project.title}".',
        "/business/assignments",
    )
    return c.go(message=f"Submission uploaded successfully (Version {version}).")


@router.get("/submissions/{id:int}/download")
def download(c: Member, id: int):
    item = c.find(Submission, id)
    if c.role == "admin":
        c.audit("submission", id, "download")
    else:
        require(c.user.id in (item.assignment.profile.user_id, item.assignment.business.user_id))
    return deliver(item.document, download=True)


@router.post("/business/assignments/{id:int}/request-revision")
def revise(c: AsBusiness, id: int):
    work = owned(c, id)
    transition(work, "revision_requested")
    work.revision_note = c.field("revision_reason", 500, 10)
    c.notify(
        work.student.id,
        f'A revision has been requested for your assignment on project "{work.project.title}".',
        "/student/assignments",
    )
    return c.go(message="Revision requested. Student will be notified.")


def finish(c, id, status):
    work = owned(c, id)
    transition(work, status)
    result = "marked as completed" if status == "completed" else "cancelled"
    for user in (work.student, work.business.user):
        c.notify(
            user.id,
            f'Your assignment on project "{work.project.title}" has been {result}.',
            f"/{user.role}/assignments",
        )
    return c.go(
        message="Assignment cancelled." if status == "cancelled" else "Assignment marked as completed."
    )


@router.post("/business/assignments/{id:int}/complete")
def complete(c: AsBusiness, id: int):
    return finish(c, id, "completed")


@router.post("/student/assignments/{id:int}/cancel")
def cancel_student(c: AsStudent, id: int):
    return finish(c, id, "cancelled")


@router.post("/business/assignments/{id:int}/cancel")
def cancel_business(c: AsBusiness, id: int):
    return finish(c, id, "cancelled")


@router.post("/assignments/{id:int}/review")
def review(c: Member, id: int):
    work = owned(c, id)
    check(work.status == "completed", "You can only review a completed assignment.")
    check(not work.review_by(c.user.id), "You have already reviewed this assignment.")
    recipient = work.business.user_id if c.role == "student" else work.profile.user_id
    require(recipient != c.user.id)
    rating = c.number("rating", 5)
    c.db.add(
        Review(
            assignment_id=id,
            reviewer_id=c.user.id,
            recipient_id=recipient,
            rating=rating,
            comment=c.field("comment", 2000, 5),
        )
    )
    c.notify(
        recipient,
        f"{c.user.name} left you a {rating}/5 review.",
        f"/profile/{recipient}",
    )
    return c.go(message="Your review has been submitted.")
