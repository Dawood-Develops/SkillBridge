"""Browser-style requests against a disposable database. Never modify the demo database."""

import re
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

import accounts
import database
import main
import web

CARD = (database.FIXTURES / "card.pdf").read_bytes()
PASSWORD = "DemoBridge42!"


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    for module in (main, database, web):
        monkeypatch.setattr(module, "engine", engine)
    monkeypatch.setattr(accounts, "ROOT", tmp_path)
    monkeypatch.setattr(database.settings, "demo", True)
    monkeypatch.setattr(database.settings, "smtp_host", "")
    (tmp_path / "private").mkdir()
    web.hits.clear()
    with TestClient(main.app):
        yield


class Browser:
    def __init__(self, key=None, role=None):
        self.client = TestClient(main.app)
        self.get("/login")
        if key:
            role = role or key
            page = self.post("/login", email=key + "@skillbridge.test", password=PASSWORD, role=role)
            assert self.path == f"/{role}/dashboard", page[:2500]

    def read(self, response):
        assert response.status_code == 200, (response.status_code, response.text[:1000])
        html = response.text
        self.path = response.url.path
        token = re.search(r'name="_token" value="([^"]+)"', html)
        if token:
            self.token = token[1]
        assert "{{" not in html and "{%" not in html and ">None<" not in html
        return html

    def get(self, url):
        return self.read(self.client.get(url))

    def post(self, url, files=None, **fields):
        return self.read(
            self.client.post(url, data={"_token": self.token, "_back": self.path, **fields}, files=files)
        )


def test_public_and_roles():
    guest = Browser()
    for page in [
        "/",
        "/projects",
        "/projects/10",
        "/register",
        "/register?role=business",
        "/forgot-password",
        "/login?role=admin",
    ]:
        assert "SkillBridge" in guest.get(page)
    for asset in [
        "/static/app.css",
        "/static/js/app.js",
        "/static/js/motion.js",
        "/static/js/water.js",
        "/images/bridges/daylight.webp",
        "/fonts/inter-latin-variable.woff2",
    ]:
        assert guest.client.get(asset).status_code == 200
    assert guest.client.get("/projects/5").status_code == 404
    assert "Login to apply" in guest.get("/projects/10")
    assert "5 projects" in guest.get("/projects")
    assert "1 project" in guest.get("/projects?search=Harbor&difficulty=intermediate&pay=paid")
    assert "0 projects" in guest.get("/projects?category=Marketing&pay=unpaid")
    assert guest.client.post("/login", data={}).status_code == 419
    assert "credentials" in guest.post(
        "/login", email="student@skillbridge.test", role="admin", password=PASSWORD
    )
    assert guest.client.get("/admin/users").url.path == "/login"
    student = Browser("student")
    assert "Mussadaq Khawar" in student.get("/student/dashboard")
    assert student.client.get("/admin/users").status_code == 403
    assert student.client.get("/business/dashboard").status_code == 403
    assert student.client.get("/profile/4/edit").status_code == 403
    for url in [
        "/",
        "/student/assignments",
        "/student/projects",
        "/profile/2/edit",
        "/profile/2",
        "/notifications",
        "/profile/4",
    ]:
        student.get(url)
    assert "student@skillbridge.test" not in Browser("business").get("/profile/2")
    admin = Browser("admin")
    for url in [
        "/profile/1",
        "/profile/1/edit",
        "/admin/reports",
        "/admin/users",
        "/admin/users?filter=business",
        "/admin/users?filter=student",
        "/admin/users?filter=suspended",
        "/admin/users?filter=projects",
        "/projects/5",
    ]:
        admin.get(url)
    assert "logged out" in admin.post("/logout")
    assert admin.client.get("/admin/dashboard").url.path == "/login"


def test_project_lifecycle_and_reviews():
    s, b = Browser("student"), Browser("business")
    s.get("/projects/10")
    letter = "I can prototype and test the onboarding screens with students in my design class."
    assert "50" in s.post("/student/projects/10/apply", cover_letter="Short")
    assert "HTTP" in s.post(
        "/student/projects/10/apply", cover_letter=letter, portfolio_url="javascript:alert(1)"
    )
    assert "successfully" in s.post("/student/projects/10/apply", cover_letter=letter)
    assert "already applied" in s.post("/student/projects/10/apply", cover_letter=letter)
    assert "Mussadaq Khawar" in b.get("/business/projects/10/applications")
    assert "under review" in b.post("/business/applications/6/handle", action="review")
    assert "Assignment created" in b.post("/business/applications/6/handle", action="accept")
    assert "already been processed" in b.post("/business/applications/6/handle", action="accept")
    assert "Mobile App UI Design" not in s.get("/projects")
    assert "Begin assignment" in s.get("/student/assignments")
    assert "current state" in s.post("/student/assignments/5/submit", work_url="https://example.org")
    assert "Progress saved." in s.post("/student/assignments/5/progress", progress="Design ready")
    assert "Attach a file" in s.post("/student/assignments/5/submit")
    assert "Version 1" in s.post(
        "/student/assignments/5/submit", files={"submission_file": ("work.pdf", CARD, "application/pdf")}
    )
    assert b.client.get("/submissions/4/download").content == CARD
    assert Browser("studio", "business").client.get("/submissions/4/download").status_code == 403
    b.get("/business/assignments")
    assert "Revision requested" in b.post(
        "/business/assignments/5/request-revision", revision_reason="Please improve the labels."
    )
    assert "improve the labels" in s.get("/student/assignments")
    page = s.post("/student/assignments/5/resubmit", work_url="https://example.org/design")
    assert "Version 2" in page and "work.pdf" in page and "improve the labels" not in page
    assert "marked as completed" in b.post("/business/assignments/5/complete")
    for actor in [s, b]:
        assert "review has been submitted" in actor.post(
            "/assignments/5/review", rating=5, comment="Clear feedback and excellent delivery."
        )
        assert "already reviewed" in actor.post(
            "/assignments/5/review", rating=4, comment="Another rating"
        )
    assert "5.0 / 5" in b.get("/profile/2")
    assert "current state" in s.post("/student/assignments/5/cancel")
    assert "cancelled" in s.post("/student/assignments/4/cancel")
    assert "Community events calendar" in s.get("/projects")


def test_verification_and_moderation():
    s, a = Browser("pending", "student"), Browser("admin")
    assert "Hamza Malik" in a.get("/admin/users")
    assert a.client.get("/student-cards/2").content == CARD
    assert Browser("student").client.get("/student-cards/2").status_code == 403
    assert "Verify your student card" in s.post("/student/projects/10/apply", cover_letter="x" * 70)
    a.post(
        "/admin/users/2/verify",
        action="request_resubmission",
        feedback="Use your latest card",
        admin_notes="Private remark",
    )
    for url in ["/student/dashboard", "/notifications"]:
        html = s.get(url)
        assert "Use your latest card" in html and "Private remark" not in html
    assert "supported file" in s.post("/verification/upload", files={"card": ("bad.pdf", b"wrong")})
    assert "pending admin verification" in s.post(
        "/verification/upload", files={"card": ("new.pdf", CARD)}
    )
    assert "verified successfully" in a.post("/admin/users/2/verify", action="approve")
    assert "Submit application" in s.get("/projects/10")
    s.get("/profile/2")
    assert "Report submitted" in s.post(
        "/reports",
        target_type="review",
        target_id=1,
        reason="other",
        description="Review needs clarification",
    )
    assert "already submitted" in s.post(
        "/reports", target_type="review", target_id=1, reason="other", description="Duplicate report"
    )
    assert "Hide review" in a.get("/admin/reports")
    a.post("/admin/reports/2", status="resolved", visibility="hide", admin_notes="Moderator decision")
    assert "No reviews yet" in s.get("/profile/2")
    page = s.get("/profile/3")
    assert "resolved" in page and "Moderator decision" not in page
    a.post("/admin/reports/2", status="dismissed", visibility="restore", admin_notes="Review restored")
    assert "Mussadaq documented" in s.get("/profile/2")
    assert "Moderator decision" in a.get("/admin/dashboard")
    a.post("/admin/moderate/project/10", action="suspend", reason="Review listing")
    assert s.client.get("/projects/10").status_code == 404
    a.post("/admin/moderate/user/3", action="suspend", reason="Review account")
    assert s.client.get("/student/dashboard").url.path == "/login"


def test_projects_and_notifications():
    b = Browser("business")
    for url in [
        "/business/projects/create",
        "/business/projects/5/edit",
        "/business/projects",
        "/notifications",
    ]:
        b.get(url)
    assert "marked as read" in b.post("/notifications/2/read")
    assert b.client.post("/notifications/1/read", data={"_token": b.token}).status_code == 404
    assert "All notifications" in b.post("/notifications/read-all")
    fields = {
        "title": "New listing",
        "description": "Publication test",
        "category": "Design",
        "duration": "3 weeks",
        "compensation_type": "unpaid",
        "positions": 1,
        "status": "draft",
        "difficulty": "beginner",
        "deadline": str(database.now().date()),
    }
    assert "Project saved" in b.post("/business/projects", **fields)
    assert b.client.get("/projects/11").status_code == 200
    assert Browser().client.get("/projects/11").status_code == 404
    assert "Draft deleted" in b.post("/business/projects/11", _method="DELETE")
    fields.update(status="published", compensation_type="stipend", compensation_amount="123.50")
    assert "Project saved" in b.post("/business/projects/5", _method="PUT", **fields)
    assert "$123.50" in Browser().get("/projects/5")
    assert "Listing closed" in b.post("/business/projects/5/close")
    assert "Applications are closed" in Browser().get("/projects/5")
    s = Browser("student")
    assert "withdrawn" in s.post("/student/applications/5/withdraw")
    assert "already applied" in s.post("/student/projects/6/apply", cover_letter="a" * 60)
    assert "Assignment cancelled" in b.post("/business/assignments/3/cancel")
    database.initialize()
    assert "Applications are closed" in Browser().get("/projects/5")


def test_registration_profile_and_recovery(tmp_path):
    s = Browser()
    fields = {
        "name": "Imran Khan",
        "university": "Cedar Bay University",
        "department": "Design",
        "degree": "BDes",
        "academic_year": "2026-27",
    }
    email = "imran@example.org"
    s.post(
        "/register/student",
        **fields,
        reg_number="DEMO-411",
        email=email,
        role="student",
        password=PASSWORD,
        password_confirmation=PASSWORD,
    )
    assert s.path == "/projects"
    assert "Imran Khan" in s.get("/student/dashboard")
    assert "Profile updated" in s.post("/profile/8", **fields, skills="Figma")
    b = Browser()
    b.post(
        "/register/business",
        name="Saqib Ali",
        email="saqib@example.org",
        role="business",
        password=PASSWORD,
        password_confirmation=PASSWORD,
        business_name="Pine Studio",
        industry="Design",
        description="A design team",
    )
    assert "Pine Studio" in b.get("/business/dashboard")
    account = Browser("student")
    assert "Profile updated" in account.post("/profile/2", **fields)
    assert "Upload your current card" in account.get("/student/dashboard")
    recovery = Browser()
    recovery.get("/forgot-password")
    recovery.post("/forgot-password", email=email)
    url = urlsplit((tmp_path / "private/reset.log").read_text().strip())
    recovery.get(url.path + "?" + url.query)
    fields = {
        "token": url.path.split("/")[-1],
        "email": email,
        "password": "UpdatedTest123",
        "password_confirmation": "UpdatedTest123",
    }
    assert "Password updated" in recovery.post("/reset-password", **fields)
    assert s.client.get("/student/dashboard").url.path == "/login"
    assert "invalid or has expired" in recovery.post("/reset-password", **fields)
    assert "Welcome back" in recovery.post(
        "/login", email=email, role="student", password="UpdatedTest123"
    )


def test_pagination_deadlines_and_visibility():
    from datetime import timedelta

    from sqlalchemy.orm import Session

    from models import Project

    with Session(database.engine) as db, db.begin():
        for i in range(15):
            db.add(
                Project(
                    title=f"Sample #{i}",
                    business_id=1,
                    category="Samples",
                    skills="Sketch",
                    difficulty="advanced",
                    description="Review the design.",
                    duration="2 weeks",
                    deadline=database.now().date() - timedelta(days=int(i == 14)),
                    positions=1,
                    compensation_type="paid",
                    compensation_amount=i + 1,
                    status="published",
                )
            )
    guest = Browser()
    url = "/projects?category=Samples&sort=compensation"
    first = guest.get(url)
    assert "14 projects" in first and "Sample #14" not in first and "Sample #13" in first
    assert "category=Samples&amp;sort=compensation&amp;page=2" in first
    second = guest.get(url + "&page=2")
    assert "Sample #0" in second and "Sample #13" not in second
    assert "Applications are closed" in guest.get("/projects/25")
    assert "Login to apply" in guest.get("/projects/24")
    assert "Next page" in Browser("business").get("/business/projects")


def test_document_and_owner_restrictions():
    s = Browser("student")
    other = Browser("studio", "business")
    a = Browser("admin")
    assert other.client.get("/business/projects/5/edit").status_code == 403
    assert other.client.get("/business/projects/10/applications").status_code == 403
    assert (
        other.client.post(
            "/business/projects/5", data={"_token": other.token, "_method": "DELETE"}
        ).status_code
        == 403
    )
    assert (
        other.client.post(
            "/business/applications/5/handle", data={"_token": other.token, "action": "accept"}
        ).status_code
        == 403
    )
    assert s.client.get("/private/skillbridge.db").status_code == 404
    assert s.client.get("/fixtures/card.pdf").status_code == 404
    assert a.client.get("/submissions/1/download").status_code == 200
    assert "download" in a.get("/admin/dashboard")
    assert s.client.get("/student-cards/2").status_code == 403
    assert "cannot report yourself" in s.post(
        "/reports", target_type="user", target_id=2, reason="spam", description="Self report"
    )
    assert "already verified" in Browser("pending", "student").post(
        "/verification/upload", files={"card": ("new.pdf", CARD)}
    )
    assert "Only" not in s.get("/projects/10")
    assert "Submit application" in s.get("/projects/10")
    assert "font/woff2" in s.client.get("/fonts/inter-latin-variable.woff2").headers["content-type"]
