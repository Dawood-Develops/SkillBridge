import json
from datetime import timedelta
from pathlib import Path

from pwdlib import PasswordHash
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from models import (
    Application,
    Assignment,
    Base,
    Business,
    Document,
    Notification,
    Project,
    Report,
    Review,
    Student,
    Submission,
    User,
    now,
)

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    database_url: str = "sqlite:///" + (ROOT / "private/skillbridge.db").as_posix()
    app_url: str = "http://127.0.0.1:8000"
    demo: bool = True
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = "skillbridge@localhost"


settings = Settings()
passwords = PasswordHash.recommended()
engine = create_engine(settings.database_url)
if engine.dialect.name == "sqlite":

    @event.listens_for(engine, "connect")
    def sqlite_settings(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")


def seed(db):
    if db.scalar(select(User.id).where(User.demo_key == "admin")):
        return

    def account(key, name, role):
        u = User(
            name=name,
            role=role,
            email=f"{key}@skillbridge.test",
            demo_key=key,
            password=passwords.hash("DemoBridge42!"),
        )
        db.add(u)
        db.flush()
        return u

    def pdf(name, filename):
        return Document(
            filename=filename, mime="application/pdf", content=(FIXTURES / name).read_bytes()
        )

    account("admin", "Bilal Farooq", "admin")
    for key, name in [("student", "Mussadaq Khawar"), ("pending", "Hamza Malik")]:
        pending = key == "pending"
        profile = Student(
            user=account(key, name, "student"),
            university="Cedar Bay University",
            department="Interaction Design",
            degree="BDes",
            reg_number="DEMO-402" if pending else "DEMO-401",
            academic_year="2026-27",
            status="pending_verification" if pending else "verified",
            verified_at=None if pending else now(),
            card=pdf("card.pdf", "card.pdf") if pending else None,
            skills="Figma, Prototyping, HTML",
            about_me="I design accessible interfaces for campus and community services.",
        )
        db.add(profile)
        db.flush()
        if not pending:
            student = profile

    businesses = {}
    for key, owner, name, industry in [
        ("business", "Zain Ahmed", "Kite Studio", "Product design"),
        ("studio", "Hassan Ali", "Nori Labs", "Software"),
        ("data", "Omar Saeed", "Harbor Analytics", "Research"),
        ("research", "Usman Tariq", "Mori Press", "Publishing"),
    ]:
        business = Business(
            user=account(key, owner, "business"),
            business_name=name,
            industry=industry,
            description=f"{name} is a small {industry.lower()} team working with independent shops and student groups. Each project pairs a student with a mentor for weekly feedback.",
        )
        db.add(business)
        db.flush()
        businesses[key] = business

    handoff = pdf("submission.pdf", "demo-handoff.pdf")
    items = json.loads((FIXTURES / "projects.json").read_text("utf8"))
    for i, (key, title, category, skills, amount, duration, state, description) in enumerate(items):
        biz = businesses[key]
        project = Project(
            business=biz,
            title=title,
            description=description,
            category=category,
            skills=skills,
            difficulty="intermediate" if i % 3 else "beginner",
            duration=duration,
            deadline=now().date() + timedelta(days=14 + i * 2),
            compensation_type="paid" if amount else "unpaid",
            compensation_amount=amount or None,
            positions=1,
            status={"draft": "draft", "completed": "closed"}.get(state, "published"),
        )
        db.add(project)
        db.flush()
        if state in (None, "draft"):
            continue
        application = Application(
            project=project,
            profile=student,
            status="pending" if state == "pending" else "accepted",
            submitted_at=now() - timedelta(days=7),
            cover_letter="I recently prototyped a library search tool for the campus design club. I can run usability sessions and share an annotated handoff each week.",
        )
        db.add(application)
        db.flush()
        if state == "pending":
            continue
        work = Assignment(
            project=project,
            profile=student,
            business=biz,
            application_id=application.id,
            status=state,
            started_at=now() - timedelta(days=6),
            completed_at=now() if state == "completed" else None,
            submitted_at=now() - timedelta(days=1) if state != "active" else None,
            revision_note="Please add the keyboard navigation steps for the payment form."
            if state == "revision_requested"
            else None,
        )
        db.add(work)
        db.flush()
        if state != "active":
            db.add(
                Submission(
                    assignment=work, document=handoff, notes="First pass ready for review.", version=1
                )
            )
        if state == "completed":
            db.add(
                Review(
                    assignment=work,
                    reviewer_id=biz.user_id,
                    recipient_id=student.user_id,
                    rating=5,
                    comment="Mussadaq documented each walk clearly and translated observations into actionable signage changes.",
                )
            )
    db.add_all(
        [
            Report(
                reporter_id=student.user_id,
                target_type="project",
                target_id=project.id,
                reason="other",
                description="Demo report for review. Please confirm the number of screens expected in this brief.",
            ),
            Notification(
                user_id=student.user_id,
                message="Kite Studio requested changes to the checkout audit.",
                path="/student/assignments",
            ),
            Notification(
                user_id=businesses["business"].user_id,
                message="A new library booking prototype is ready for review.",
                path="/business/assignments",
            ),
        ]
    )


def initialize():
    (ROOT / "private").mkdir(exist_ok=True)
    Base.metadata.create_all(engine)
    if settings.demo:
        with Session(engine) as db, db.begin():
            seed(db)
