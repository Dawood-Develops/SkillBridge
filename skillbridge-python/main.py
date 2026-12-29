"""Run locally with python main.py."""

import mimetypes
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

import accounts
import market
import moderation
import work
from database import ROOT, engine, initialize
from web import templates


@asynccontextmanager
async def lifespan(app):
    initialize()
    yield
    engine.dispose()


# Make web asset types independent of Windows registry settings.
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("text/javascript", ".js")
app = FastAPI(title="SkillBridge", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
for router in (accounts.router, market.router, work.router, moderation.router):
    app.include_router(router)

for folder in ("images", "fonts", "static"):
    directory = ROOT / "static"
    if folder != "static":
        directory = directory / folder
    app.mount("/" + folder, StaticFiles(directory=directory), name=folder)


@app.get("/up")
def health():
    return {"status": "ok"}


ERRORS = {
    400: ("Invalid request", "Check your filters or form and try again."),
    403: (
        "Access restricted",
        "Sign in with the account that owns this item or has permission to open it.",
    ),
    404: ("Page unavailable", "This link may be outdated or the item may no longer be available."),
    409: ("Already updated", "Refresh the page and check the latest status."),
    413: (
        "File too large",
        "Choose a smaller file and try again. Cards can be up to 5 MB and work files up to 20 MB.",
    ),
    419: ("Session expired", "Open the form again and sign in if prompted."),
    429: ("Please slow down", "Wait a minute before trying again."),
    500: (
        "Something went wrong",
        "Please try again later. If the problem persists, contact the platform administrator.",
    ),
    503: ("Maintenance in progress", "Please try again in a few minutes."),
}


@app.exception_handler(HTTPException)
@app.exception_handler(Exception)
async def error_page(request, exc):
    code = exc.status_code if isinstance(exc, HTTPException) else 500
    if code == 303:
        return RedirectResponse(exc.headers["Location"], 303)
    heading, message = ERRORS.get(code, ERRORS[400])
    return HTMLResponse(
        templates.get_template("errors/status.html").render(code=code, heading=heading, message=message),
        code,
    )


@app.middleware("http")
async def headers(request, call_next):
    response = await call_next(request)
    response.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            "Content-Security-Policy": "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'; img-src 'self' data:",
        }
    )
    if not request.url.path.startswith(("/static/", "/fonts/", "/images/")):
        response.headers["Cache-Control"] = "private, no-store"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)
