import re
import smtplib
import ssl
from datetime import timedelta
from email.message import EmailMessage
from secrets import token_urlsafe
from urllib.parse import urlencode

import jwt
from fastapi import APIRouter
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import delete, select, update

from database import ROOT, passwords, settings
from models import (
    Assignment,
    Business,
    LoginSession,
    Notification,
    Project,
    Report,
    Review,
    Student,
    User,
    now,
)
from uploads import deliver, upload
from web import AsStudent, FormError, Member, Public, check, require

router = APIRouter()
email_type = TypeAdapter(EmailStr)
dummy_hash = passwords.hash(token_urlsafe())


def email_address(c):
    email = c.field("email").lower()
    if settings.demo and re.fullmatch(r"[a-z0-9_.+-]+@skillbridge\.test", email):
        return email
    try:
        return email_type.validate_python(email)
    except ValidationError:
        raise FormError("Enter a valid email address.")


def new_password(c):
    password = c.form.get("password")
    check(
        isinstance(password, str)
        and 10 <= len(password) <= 72
        and re.search("[0-9]", password)
        and re.search("[A-Za-z]", password),
        "Use 10–72 characters with a letter and a number.",
    )
    check(password == c.form.get("password_confirmation"), "The password confirmation does not match.")
    return passwords.hash(password)


def profile_fields(c, role, editing=False):
    if role == "student":
        fields = {k: c.field(k) for k in ("university", "department", "degree", "academic_year")}
        if editing:
            fields.update(about_me=c.field("about_me", 1500, 0), skills=c.field("skills", 255, 0))
            fields.update({k: c.url(k) for k in ("portfolio_url", "github_url", "linkedin_url")})
        else:
            fields["reg_number"] = c.field("reg_number")
        return fields
    fields = {
        "business_name": c.field("business_name"),
        "industry": c.field("industry"),
        "description": c.field("description", 3000),
        "website": c.url("website"),
    }
    if editing:
        fields["contact_details"] = c.field("contact_details", 255, 0)
    return fields


@router.get("/register")
def register_form(c: Public):
    return c.render("auth/register", user=None, profile={}, editing=False)


@router.post("/register/{role}")
def register(c: Public, role: str):
    c.back = "/register" + ("?role=business" if role == "business" else "")
    check(role != "admin", "Admin accounts cannot be created through public registration.")
    require(role in ("student", "business"), 404)
    check(c.field("role") == role, "Invalid registration type.")
    email = email_address(c)
    check(not c.count(User, User.email == email), "That email has already been registered.")
    user = User(name=c.field("name"), email=email, password=new_password(c), role=role)
    fields = profile_fields(c, role)
    if role == "student":
        user.student_profile = Student(**fields)
        message = "Your account has been created. Upload your university card on the dashboard to apply."
    else:
        user.business_profile = Business(**fields)
        message = "Your business account has been created."
    c.db.add(user)
    c.db.flush()
    c.rotate(user)
    return c.go("/projects", message)


@router.get("/login")
def login_form(c: Public):
    return c.render("auth/login")


@router.post("/login")
def login(c: Public):
    c.back = "/login"
    email = email_address(c)
    user = c.db.scalar(select(User).where(User.email == email))
    password = c.form.get("password", "")
    valid = (
        isinstance(password, str)
        and 0 < len(password) <= 4096
        and passwords.verify(password, user.password if user else dummy_hash)
    )
    check(
        valid and user and not user.suspended_at and user.role == c.field("role"),
        "The provided credentials do not match our records.",
    )
    c.rotate(user, c.form.get("remember") == "1")
    return c.go(f"/{user.role}/dashboard", f"Welcome back, {user.name}!")


@router.post("/logout")
def logout(c: Member):
    c.rotate()
    return c.go("/", "You have been logged out.")


@router.get("/forgot-password")
@router.get("/reset-password/{token}")
def reset_form(c: Public, token: str = ""):
    return c.render("auth/password", token=token, local_mail=settings.demo and not settings.smtp_host)


def send_reset(email, link):
    if not settings.smtp_host and settings.demo:
        with (ROOT / "private/reset.log").open("a", encoding="utf8") as log:
            print(link, file=log)
        return
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = email
    message["Subject"] = "Reset your SkillBridge password"
    message.set_content("This single-use link expires in one hour.\n\n" + link)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(message)


@router.post("/forgot-password")
def forgot(c: Public):
    c.back = "/forgot-password"
    email = email_address(c)
    check(
        settings.demo or settings.smtp_host,
        "Email delivery is not configured. Contact your administrator.",
    )
    user = c.db.scalar(select(User).where(User.email == email).with_for_update())
    if user:
        user.reset_key = token_urlsafe(32)
        token = jwt.encode(
            {"sub": str(user.id), "exp": now() + timedelta(hours=1)}, user.reset_key, algorithm="HS256"
        )
        link = (
            settings.app_url.rstrip("/") + "/reset-password/" + token + "?" + urlencode({"email": email})
        )
        try:
            send_reset(email, link)
        except OSError:
            raise FormError("Email delivery is unavailable. Try again later.")
    return c.go(message="If the email matches an account, a reset link will be sent.")


@router.post("/reset-password")
def reset(c: Public):
    user = c.db.scalar(select(User).where(User.email == email_address(c)).with_for_update())
    error = "This reset link is invalid or has expired."
    check(user and user.reset_key, error)
    try:
        jwt.decode(
            c.field("token", 1024),
            user.reset_key,
            algorithms=["HS256"],
            subject=str(user.id),
            options={"require": ["exp", "sub"]},
        )
    except jwt.InvalidTokenError:
        raise FormError(error)
    user.password = new_password(c)
    user.reset_key = None
    c.db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    if c.user == user:
        c.session = None
        c.rotate()
    return c.go("/login", "Password updated. Sign in again.")


@router.get("/profile/{id:int}")
def profile(c: Member, id: int):
    user = c.find(User, id)
    business = user.business_profile
    student = user.student_profile
    reviews = c.db.scalars(
        select(Review)
        .where(Review.recipient_id == id, Review.hidden_at.is_(None))
        .order_by(Review.id.desc())
    ).all()
    projects = None
    if business and not user.suspended_at:
        projects = c.page(
            select(Project)
            .where(
                Project.business_id == business.id,
                Project.status == "published",
                Project.suspended_at.is_(None),
            )
            .order_by(Project.id.desc()),
            6,
        )
    completed = (
        c.db.scalars(
            select(Assignment)
            .where(Assignment.student_id == student.id, Assignment.status == "completed")
            .order_by(Assignment.id.desc())
            .limit(8)
        ).all()
        if student
        else []
    )
    reports = (
        c.page(select(Report).where(Report.reporter_id == id).order_by(Report.id.desc()), 5, "reports")
        if user == c.user
        else None
    )
    return c.render(
        "profile/show",
        user=user,
        student=student,
        business=business,
        projects=projects,
        completed=completed,
        reports=reports,
        reviews=reviews,
        average=sum(r.rating for r in reviews) / len(reviews) if reviews else 0,
    )


@router.get("/profile/{id:int}/portrait")
def portrait(c: Member, id: int):
    return deliver(c.find(User, id).portrait)


@router.get("/profile/{id:int}/edit")
def edit(c: Member, id: int):
    require(c.user.id == id)
    return c.render(
        "profile/edit",
        user=c.user,
        editing=True,
        choice=c.role,
        profile=c.user.student_profile or c.user.business_profile,
    )


@router.put("/profile/{id:int}")
@router.post("/profile/{id:int}")
def save_profile(c: Member, id: int):
    require(c.user.id == id and c.role != "admin")
    name = c.field("name")
    fields = profile_fields(c, c.role, True)
    picture = upload(c, "portrait")
    profile = c.user.student_profile or c.user.business_profile
    if (
        c.role == "student"
        and profile.status == "verified"
        and (name != c.user.name or fields["university"] != profile.university)
    ):
        profile.status = "resubmission_required"
        profile.verified_at = None
        profile.feedback = (
            "Your identity details changed. Upload your current card on your dashboard for a new review."
        )
        c.notify(id, "Your identity details changed. Upload a new student card.", "/student/dashboard")
    c.user.name = name
    for key, value in fields.items():
        setattr(profile, key, value)
    if picture:
        c.user.portrait = picture
    return c.go(f"/profile/{id}", "Profile updated successfully.")


@router.post("/verification/upload")
def upload_card(c: AsStudent):
    profile = c.find(Student, c.user.student_profile.id, True)
    check(
        not profile.card_path or profile.status not in ("verified", "pending_verification", "pending"),
        "This card is already verified or awaiting review.",
    )
    profile.card = upload(c, "card")
    profile.status = "pending_verification"
    profile.feedback = profile.admin_notes = profile.verified_at = None
    c.notify(c.user.id, "Your card is awaiting review.", "/student/dashboard")
    return c.go(
        "/student/dashboard", "Student card uploaded successfully and is now pending admin verification."
    )


@router.get("/student-cards/{id:int}")
def card(c: Member, id: int):
    profile = c.find(Student, id)
    require(c.role == "admin" or c.user.id == profile.user_id)
    return deliver(profile.card)


@router.get("/notifications")
def notifications(c: Member):
    items = (
        select(Notification).where(Notification.user_id == c.user.id).order_by(Notification.id.desc())
    )
    return c.render("notifications/index", notifications=c.page(items, 15))


@router.post("/notifications/{id:int}/read")
def mark_one(c: Member, id: int):
    item = c.find(Notification, id)
    require(item.user_id == c.user.id, 404)
    item.read_at = now()
    return c.go(message="Notification marked as read.")


@router.post("/notifications/read-all")
def mark_all(c: Member):
    c.db.execute(
        update(Notification)
        .where(Notification.user_id == c.user.id, Notification.read_at.is_(None))
        .values(read_at=now())
    )
    return c.go(message="All notifications marked as read.")
