"""Shared FastAPI dependencies, form validation, session and template helpers."""

import re
from collections import defaultdict, deque
from datetime import timedelta
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from threading import Lock
from time import monotonic
from typing import Annotated
from urllib.parse import urlencode, urlsplit

from fastapi import Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from jinja2 import Environment, FileSystemLoader
from pydantic import HttpUrl, ValidationError
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from database import ROOT, engine, settings
from models import Event, LoginSession, Notification, now

NAV = {
    None: {
        "/": "Home",
        "/projects": "Projects",
        "/#how": "How it works",
        "/#business": "For businesses",
    },
    "student": {
        "/student/dashboard": "Dashboard",
        "/projects": "Projects",
        "/student/assignments": "Assignments",
    },
    "business": {
        "/business/dashboard": "Dashboard",
        "/business/projects": "My projects",
        "/business/assignments": "Assignments",
        "/projects": "Explore",
    },
    "admin": {
        "/admin/dashboard": "Admin Dashboard",
        "/admin/users": "Moderation",
        "/admin/reports": "Reports",
        "/projects": "Projects",
    },
}


def ago(value):
    seconds = max(1, int((now() - value).total_seconds()))
    for unit, length in [
        ("year", 31536000),
        ("month", 2592000),
        ("week", 604800),
        ("day", 86400),
        ("hour", 3600),
        ("minute", 60),
        ("second", 1),
    ]:
        if seconds >= length:
            n = seconds // length
            return f"{n} {unit}{'s' if n != 1 else ''} ago"


templates = Environment(
    loader=FileSystemLoader(ROOT / "templates"),
    autoescape=True,
    finalize=lambda value: "" if value is None else value,
)
templates.filters.update(date=lambda d: f"{d:%b} {d.day}, {d.year}", ago=ago)
templates.globals["icon"] = templates.get_template("components/icon.html").module.icon
templates.globals["pager"] = templates.get_template("components/pager.html").module.pager


class Page:
    def __init__(self, db, statement, params, size, key):
        self.params = dict(params)
        self.key = key
        page = params.get(key, "1")
        self.number = max(1, int(page)) if re.fullmatch("[0-9]{1,8}", page) else 1
        self.total = db.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))
        self.pages = (self.total + size - 1) // size
        offset = (self.number - 1) * size
        self.rows = db.scalars(statement.limit(size).offset(offset)).all()
        self.first = offset + 1
        self.last = offset + len(self.rows)
        self.numbers = sorted(
            {1, self.pages, *range(max(1, self.number - 3), min(self.pages, self.number + 3) + 1)}
        )

    def __iter__(self):
        return iter(self.rows)

    def url(self, n):
        return "?" + urlencode({**self.params, self.key: n})


class FormError(Exception):
    pass


def require(condition, code=403):
    if not condition:
        raise HTTPException(code)


def check(condition, message):
    if not condition:
        raise FormError(message)


class Context:
    def __init__(self, request, form, db):
        self.db = db
        self.request = request
        self.form = form
        self.params = request.query_params
        self.values = {
            k: v.strip()
            for k, v in form.items()
            if isinstance(v, str)
            and not k.startswith("_")
            and k not in ("password", "password_confirmation", "token")
            and len(v) <= 5000
        }
        self.cookie = None
        self.back = "/"
        self.session = None
        self.user = None
        self.role = None
        raw = request.cookies.get("skillbridge", "")
        if raw:
            self.session = db.get(LoginSession, sha256(raw.encode()).hexdigest())
        if self.session and self.session.expires > now():
            self.user = self.session.user
            if self.user and self.user.suspended_at:
                self.rotate()
            if self.user:
                self.role = self.user.role
                self.back = f"/{self.role}/dashboard"
        elif request.method == "GET":
            self.rotate()
        else:
            raise HTTPException(419)
        if request.method != "GET":
            token = form.get("_token")
            require(
                isinstance(token, str) and token.isascii() and compare_digest(self.session.csrf, token),
                419,
            )
            origin = form.get("_back", "")
            if isinstance(origin, str) and re.fullmatch(
                r"/[a-zA-Z0-9][a-zA-Z0-9/_\-.]*(?:\?[^\s\\#]*)?", origin
            ):
                self.back = origin

    def rotate(self, user=None, remember=False):
        if self.session and self.session in self.db:
            if self.session in self.db.new:
                self.db.expunge(self.session)
            else:
                self.db.delete(self.session)
        self.db.execute(
            delete(LoginSession)
            .where(LoginSession.expires <= now())
            .execution_options(synchronize_session=False)
        )
        self.cookie = token_urlsafe(32)
        self.max_age = 2592000 if remember else None
        self.user = user
        self.role = user.role if user else None
        self.session = LoginSession(
            id=sha256(self.cookie.encode()).hexdigest(),
            user=user,
            csrf=token_urlsafe(32),
            expires=now() + timedelta(seconds=self.max_age or 7200),
        )
        self.db.add(self.session)

    def response(self, res):
        if self.cookie:
            res.set_cookie(
                "skillbridge",
                self.cookie,
                httponly=True,
                secure=settings.app_url.startswith("https://"),
                samesite="lax",
                max_age=self.max_age,
            )
        return res

    def render(self, name, **data):
        flash = self.session.flash or {}
        if flash:
            self.session.flash = None
        if self.session.expires < now() + timedelta(minutes=110):
            self.session.expires = now() + timedelta(hours=2)
        path = self.request.url.path
        current_url = path + ("?" + urlencode(self.params) if self.params else "")
        unread = (
            self.count(
                Notification, Notification.user_id == self.user.id, Notification.read_at.is_(None)
            )
            if self.user
            else 0
        )
        html = templates.get_template(name + ".html").render(
            viewer=self.user,
            role=self.role,
            links=NAV[self.role],
            current_path=path,
            current_url=current_url,
            csrf=self.session.csrf,
            unread=unread,
            today=now().date(),
            old=flash.get("old", {}).get,
            query=self.params.get,
            notice=flash.get("notice"),
            error=flash.get("error"),
            **data,
        )
        return self.response(HTMLResponse(html))

    def go(self, path=None, message=None):
        if message:
            self.session.flash = {"notice": message}
        return self.response(RedirectResponse(path or self.back, status_code=303))

    def find(self, model, id, lock=False):
        require(0 < id < 2**31, 404)
        obj = self.db.get(model, id, with_for_update=True if lock else None)
        require(obj is not None, 404)
        return obj

    def count(self, model, *conditions):
        return self.db.scalar(select(func.count()).select_from(model).where(*conditions))

    def page(self, statement, size=10, key="page"):
        return Page(self.db, statement, self.params, size, key)

    def field(self, key, limit=255, minimum=1):
        value = self.form.get(key, "")
        label = key.replace("_", " ").capitalize()
        check(isinstance(value, str) and "\x00" not in value, f"Invalid {label.lower()}.")
        value = value.strip()
        check(
            minimum <= len(value) <= limit, f"{label} must be between {minimum} and {limit} characters."
        )
        return value

    def choice(self, key, choices):
        value = self.field(key).lower()
        check(value in choices, f"Choose a valid {key.replace('_', ' ')}.")
        return value

    def number(self, key, maximum):
        value = self.field(key, 10)
        check(
            value.isascii() and value.isdigit() and 1 <= int(value) <= maximum,
            f"{key.capitalize()} must be between 1 and {maximum}.",
        )
        return int(value)

    def url(self, key):
        value = self.field(key, 255, 0)
        if value:
            try:
                if not re.match(r"^https?://", value, re.IGNORECASE) or not urlsplit(value).hostname:
                    raise ValueError
                HttpUrl(value)
            except (ValueError, ValidationError):
                raise FormError("Enter a valid HTTP or HTTPS URL.")
        return value

    def notify(self, user_id, message, path):
        self.db.add(Notification(user_id=user_id, message=message, path=path))

    def audit(self, subject, id, action, notes=None):
        self.db.add(
            Event(admin_id=self.user.id, subject=subject, subject_id=id, action=action, notes=notes)
        )


# Per-process limits for the single-worker semester demo.
hits = defaultdict(deque)
hit_lock = Lock()
limits = {
    "/login": 8,
    "/forgot-password": 3,
    "/reset-password": 5,
    "/register/{role}": 5,
    "/reports": 8,
    "/verification/upload": 6,
    "/profile/{id:int}": 10,
    "/student/projects/{id:int}/apply": 12,
    "/student/assignments/{id:int}/submit": 10,
    "/student/assignments/{id:int}/resubmit": 10,
}


async def form_data(request: Request):
    if request.method == "GET":
        yield FormData()
        return
    path = request.scope["route"].path
    if path in limits:
        with hit_lock:
            history = hits[(request.client.host if request.client else "", path)]
            instant = monotonic()
            while history and instant - history[0] >= 60:
                history.popleft()
            require(len(history) < limits[path], 429)
            history.append(instant)
    length = request.headers.get("content-length", "0")
    require(length.isdigit() and len(length) < 10 and int(length) <= 24 * 1024**2, 413)
    async with request.form(max_files=2, max_fields=40, max_part_size=32768) as data:
        yield data


def context(request: Request, form: Annotated[FormData, Depends(form_data)]):
    with Session(engine) as db:
        if request.method != "GET" and engine.dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        ctx = Context(request, form, db)
        try:
            yield ctx
            db.commit()
        except (FormError, IntegrityError) as exc:
            db.rollback()
            if request.method == "GET":
                raise
            message = (
                str(exc)
                if isinstance(exc, FormError)
                else "This record has already changed. Please check it and try again."
            )
            if ctx.session in db:
                ctx.session.flash = {"error": message, "old": ctx.values}
                db.commit()
            raise HTTPException(303, headers={"Location": ctx.back}) from exc


Public = Annotated[Context, Depends(context, scope="function")]


def restricted(role=None):
    def dependency(ctx: Public):
        if not ctx.user:
            raise HTTPException(303, headers={"Location": "/login"})
        require(not role or ctx.role == role)
        return ctx

    return Annotated[Context, Depends(dependency)]


Member = restricted()
AsStudent = restricted("student")
AsBusiness = restricted("business")
AsAdmin = restricted("admin")
