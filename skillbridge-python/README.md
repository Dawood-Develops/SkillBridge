# SkillBridge

Software Engineering semester project · **Mussadaq Khawar**

SkillBridge connects students with businesses offering short projects. Students browse openings and apply after enrollment verification. Businesses review applications, track assignments, and request revisions. Administrators review enrollment documents, moderate accounts and listings, and resolve reports.

## Start on Windows

From the extracted project folder, run these commands in PowerShell with Python 3.13 and uv available. uv can also install the requested interpreter.

```powershell
uv venv --python 3.13
uv pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

If you already have the prepared workspace, run just the last command from `skillbridge-python`. Open [SkillBridge](http://127.0.0.1:8000/). Stop the server with Ctrl+C in the terminal that started it. No PHP, Composer, Node.js or frontend build is required.

For a standard Python installation with pip, use the following commands instead.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

On macOS or Linux, create the virtual environment with `python3.13 -m venv .venv` and replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`.

## Classroom accounts

Choose the matching [login tab](http://127.0.0.1:8000/login). Each demo account uses **DemoBridge42!**. Log out before changing roles, or use separate browser profiles.

| Role | Display name | Email | Starting point |
| --- | --- | --- | --- |
| Student | Mussadaq Khawar | student@skillbridge.test | Verified, with applications and work in several stages |
| Student | Hamza Malik | pending@skillbridge.test | Waiting for enrollment review |
| Business | Zain Ahmed · Kite Studio | business@skillbridge.test | Projects, applicants and submissions |
| Business | Hassan Ali · Nori Labs | studio@skillbridge.test | Software projects |
| Business | Omar Saeed · Harbor Analytics | data@skillbridge.test | Research projects |
| Business | Usman Tariq · Mori Press | research@skillbridge.test | Publishing projects |
| Admin | Bilal Farooq | admin@skillbridge.test | Moderation queue, reports and history |

## Demonstrate the workflow

1. Sign in as Mussadaq. Search for **Mobile App UI Design**. Submit a cover letter of at least 50 characters.
2. Sign in as Zain. In **My projects**, open that project's applications and accept Mussadaq. This creates an assignment and fills the last position.
3. As Mussadaq, open **Assignments**, start work, add a progress note, and submit `fixtures/submission.pdf` or a project URL.
4. As Zain, download the work and request a revision with at least ten characters of feedback. Submit another version as Mussadaq. Complete the assignment as Zain. Each participant can leave one review.
5. As Bilal, open **Moderation** and review Hamza’s fictional enrollment card. Request resubmission with separate private notes and student feedback. As Hamza, upload `fixtures/card.pdf`. Return as Bilal to approve it.
6. Open **Reports** and inspect a reported item. Record a decision, then sign in as the reporter to check its status on the profile. Use the bell to see notifications.

The seed includes seven accounts, ten projects, five applications, four assignments, three submissions, one review, one report and two notifications. The homepage shows the latest three openings. Five listings accept applications on a fresh run. Deadlines use UTC and include the full date. The app displays compensation in USD and does not process payments.

## Implementation

| File or folder | Responsibility |
| --- | --- |
| `main.py` | FastAPI application, static assets, error pages and Uvicorn startup |
| `web.py` | Session cookies, CSRF validation, role dependencies, form validation, pagination and Jinja environment |
| `models.py`, `database.py` | SQLAlchemy models, Pydantic settings, database setup and demo data |
| `accounts.py`, `uploads.py` | Registration, login, password recovery, profiles, verification, notifications and private files |
| `market.py` | Marketplace, dashboards, applications and project management |
| `work.py` | Assignment transitions, progress, submission versions, reviews and downloads |
| `moderation.py` | Card decisions, suspensions, reports and moderation history |
| `templates/` | HTML templates, shared layout, SVG icons, forms and error pages |
| `static/` | CSS, JavaScript modules, local fonts, bridge scenes and photography |
| `fixtures/` | Fictional PDFs and project descriptions |
| `tests/test_app.py` | Integration tests with disposable databases |

The HTML templates preserve the original page structure. The CSS includes the original base styles and responsive rules. The JavaScript handles the menu, form feedback, compensation controls, photo switching, water animation, motion preferences and pause control.

The requested 15 packages and minimum versions are listed in `requirements.txt`. Passwords use Argon2 through pwdlib. Password resets use PyJWT and a one-time key. The application does not import the legacy `jose` module or require alternative password or token implementations.

## Data and configuration

The first launch creates a new SQLite database at `private/skillbridge.db`. Later launches preserve edits. The application does not read or modify the previous Laravel database. Uploaded content is stored in private database records. For an independent walkthrough, set `DATABASE_URL` to a fresh SQLite file in a copy of `.env.example` named `.env`.

```dotenv
DATABASE_URL=sqlite:///private/second-demo.db
DEMO=true
APP_URL=http://127.0.0.1:8000
```

For PostgreSQL, set `DATABASE_URL` to a `postgresql+psycopg://` connection URL for an empty database. Use a dedicated database for the demo. The included tests run on SQLite.

- Account sessions last two hours with activity-based renewal. Remember me sets a 30-day cookie. Password changes and suspensions invalidate existing sessions.
- Without an SMTP host, demo password reset links go to `private/reset.log` and expire in one hour. Configure a STARTTLS mail server with the fields in `.env.example` for real delivery.
- To start without sample users, use a **new database** and set `DEMO=false` before startup. Run `.\.venv\Scripts\python.exe create_admin.py` from a trusted terminal to create an administrator. Disabling demo mode does not erase existing accounts.
- Upload limits are 2 MB for portraits, 5 MB for student cards, and 20 MB for work files. Use fictional documents. File checks do not include malware scanning. Keep the demo on loopback. Keep the database, logs, environment settings and real uploads out of shared archives.

## Check the project

```powershell
uv pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check .
```

The tests exercise registration, role restrictions, password recovery, project visibility, search, pagination, deadlines, submissions, reviews, account suspension, verification, file access, report privacy, notifications and repeatable seeding. The health endpoint is [up](http://127.0.0.1:8000/up).

## Credits

The supplied project includes bridge photographs by [@mvdheuvel](https://unsplash.com/photos/golden-gate-bridge-during-daytime-gZXx8lKAb7Y), [Van Phat Phan](https://unsplash.com/photos/golden-gate-bridge-under-white-sky-during-daytime-6Riy7XQSJCg) and [@vay2250](https://unsplash.com/photos/golden-gate-bridge-san-francisco-california-QhYTCG3CTeI). The collaboration photo is by [Brooke Cagle](https://unsplash.com/photos/three-people-sitting-in-front-of-table-laughing-together-g1Kr4Ozfoac). The photos are available under the [Unsplash License](https://unsplash.com/license). Font licenses are included in `static/fonts/`.
