"""SkillBridge persistence. Dates and timestamps are UTC."""

import re
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    select,
)
from sqlalchemy.orm import DeclarativeBase, column_property, deferred, relationship


def now():
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


class Base(DeclarativeBase):
    pass


class Record(Base):
    __abstract__ = True
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=now, nullable=False)


def reference(table, **options):
    return Column(Integer, ForeignKey(table + ".id"), nullable=False, index=True, **options)


class Document(Record):
    """Private data is committed and replaced atomically with its owner."""

    __tablename__ = "documents"
    filename = Column(Text, nullable=False)
    mime = Column(Text, nullable=False)
    content = deferred(Column(LargeBinary, nullable=False))


class User(Record):
    __tablename__ = "users"
    name = Column(Text, nullable=False)
    email = Column(String(255), unique=True, nullable=False)
    password = Column(Text, nullable=False)
    role = Column(String(12), index=True, nullable=False)
    demo_key = Column(String(20), unique=True)
    suspended_at = Column(DateTime)
    reset_key = Column(Text)
    portrait_id = Column(ForeignKey("documents.id"))
    portrait = relationship(Document, single_parent=True, cascade="all,delete-orphan")
    student_profile = relationship("Student", uselist=False, back_populates="user")
    business_profile = relationship("Business", uselist=False, back_populates="user")


class LoginSession(Base):
    __tablename__ = "sessions"
    id = Column(String(64), primary_key=True)
    user_id = Column(ForeignKey("users.id"), index=True)
    user = relationship(User)
    expires = Column(DateTime, index=True, nullable=False)
    csrf = Column(Text, nullable=False)
    flash = Column(JSON)


class Student(Record):
    __tablename__ = "students"
    user_id = reference("users", unique=True)
    user = relationship(User, back_populates="student_profile")
    university = Column(Text, nullable=False)
    department = Column(Text, nullable=False)
    degree = Column(Text, nullable=False)
    reg_number = Column(Text, nullable=False)
    academic_year = Column(Text, nullable=False)
    status = Column(String(32), default="pending_verification", index=True)
    verified_at = Column(DateTime)
    card_path = Column(ForeignKey("documents.id"))
    card = relationship(Document, single_parent=True, cascade="all,delete-orphan")
    feedback = Column(Text)
    admin_notes = Column(Text)
    about_me = Column(Text)
    skills = Column(Text)
    portfolio_url = Column(Text)
    github_url = Column(Text)
    linkedin_url = Column(Text)


class Business(Record):
    __tablename__ = "businesses"
    user_id = reference("users", unique=True)
    user = relationship(User, back_populates="business_profile")
    business_name = Column(Text, nullable=False)
    industry = Column(Text, nullable=False)
    description = Column(Text, nullable=False)
    website = Column(Text)
    contact_details = Column(Text)


class Project(Record):
    __tablename__ = "projects"
    business_id = reference("businesses")
    business = relationship(Business)
    title = Column(Text, nullable=False)
    description = Column(Text, nullable=False)
    category = Column(Text, nullable=False)
    skills = Column(Text)
    difficulty = Column(Text)
    duration = Column(Text)
    deadline = Column(Date, index=True)
    compensation_type = Column(Text)
    compensation_amount = Column(Numeric(10, 2))
    positions = Column(Integer, nullable=False)
    status = Column(String(20), index=True, nullable=False)
    suspended_at = Column(DateTime)

    @property
    def icon(self):
        for pattern, icon in [
            ("design|ui|ux|graphic", "design"),
            ("data|analysis|science", "chart"),
            ("market|writ|social", "marketing"),
        ]:
            if re.search(pattern, self.category, re.IGNORECASE):
                return icon
        return "code"

    @property
    def skill_list(self):
        return [v.strip() for v in (self.skills or "").split(",") if v.strip()]

    def compensation(self):
        amount = self.compensation_amount
        if not amount:
            return self.compensation_type.capitalize()
        return f"${amount:,.2f}" if amount % 1 else f"${amount:,.0f}"

    def remaining(self):
        return max(0, self.positions - self.occupied)


class Applicant:
    @property
    def student(self):
        return self.profile.user


class Application(Applicant, Record):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("project_id", "student_id"),)
    project_id = reference("projects")
    project = relationship(Project)
    student_id = reference("students")
    profile = relationship(Student)
    status = Column(String(24), default="pending", index=True)
    cover_letter = Column(Text, nullable=False)
    skills = Column(Text)
    portfolio_url = Column(Text)
    submitted_at = Column(DateTime, default=now)


class Assignment(Applicant, Record):
    __tablename__ = "assignments"
    application_id = reference("applications", unique=True)
    project_id = reference("projects")
    project = relationship(Project)
    student_id = reference("students")
    profile = relationship(Student)
    business_id = reference("businesses")
    business = relationship(Business)
    status = Column(String(24), default="assigned", index=True)
    progress = Column(Text)
    revision_note = Column(Text)
    started_at = Column(DateTime)
    submitted_at = Column(DateTime)
    completed_at = Column(DateTime)
    updated_at = Column(DateTime, default=now, onupdate=now)
    submissions = relationship(
        "Submission", back_populates="assignment", order_by="Submission.version.desc()"
    )
    reviews = relationship("Review", back_populates="assignment")

    def review_by(self, user_id):
        return next((r for r in self.reviews if r.reviewer_id == user_id), None)


Project.occupied = column_property(
    select(func.count(Assignment.id))
    .where(Assignment.project_id == Project.id, Assignment.status != "cancelled")
    .correlate_except(Assignment)
    .scalar_subquery()
)
Project.applications_count = column_property(
    select(func.count(Application.id))
    .where(Application.project_id == Project.id)
    .correlate_except(Application)
    .scalar_subquery()
)


class Submission(Record):
    __tablename__ = "submissions"
    __table_args__ = (UniqueConstraint("assignment_id", "version"),)
    assignment_id = reference("assignments")
    assignment = relationship(Assignment, back_populates="submissions")
    version = Column(Integer, nullable=False)
    notes = Column(Text)
    work_url = Column(Text)
    file_path = Column(ForeignKey("documents.id"))
    document = relationship(Document)

    @property
    def original_filename(self):
        return self.document.filename if self.document else "Project link"


class Review(Record):
    __tablename__ = "reviews"
    __table_args__ = (UniqueConstraint("assignment_id", "reviewer_id"),)
    assignment_id = reference("assignments")
    assignment = relationship(Assignment, back_populates="reviews")
    reviewer_id = reference("users")
    reviewer = relationship(User, foreign_keys=[reviewer_id])
    recipient_id = reference("users")
    rating = Column(Integer, nullable=False)
    comment = Column(Text, nullable=False)
    hidden_at = Column(DateTime)


class Notification(Record):
    __tablename__ = "notifications"
    user_id = reference("users")
    message = Column(Text, nullable=False)
    path = Column(Text)
    read_at = Column(DateTime)


class Report(Record):
    __tablename__ = "reports"
    reporter_id = reference("users")
    reporter = relationship(User)
    target_type = Column(String(12), nullable=False)
    target_id = Column(Integer, nullable=False)
    reason = Column(Text, nullable=False)
    description = Column(Text, nullable=False)
    status = Column(String(24), default="pending", index=True)
    admin_notes = Column(Text)

    def link(self, review):
        if self.target_type == "user":
            return f"/profile/{self.target_id}"
        if self.target_type == "project":
            return f"/projects/{self.target_id}"
        if review and not review.hidden_at:
            return f"/profile/{review.recipient_id}#review-{review.id}"


class Event(Record):
    __tablename__ = "moderation_events"
    admin_id = reference("users")
    admin = relationship(User)
    subject = Column(Text, nullable=False)
    subject_id = Column(Integer, nullable=False)
    action = Column(Text, nullable=False)
    notes = Column(Text)

    @property
    def name(self):
        return self.admin.name
