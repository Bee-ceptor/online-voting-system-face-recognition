# SecureVote — Online Voting System with Face Identity Verification

A web-based election platform built with **Python**, **Flask**, **SQLite**, and **TensorFlow**. It provides separate **admin** and **voter** portals, role-based access, election and ballot management, and **face verification** before vote submission using deep image embeddings (MobileNetV2).

---

## Table of contents

- [Overview](#overview)
- [Tech stack](#tech-stack)
- [Project structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [How to run](#how-to-run)
- [Default credentials (after seed)](#default-credentials-after-seed)
- [Environment variables](#environment-variables)
- [Admin features](#admin-features)
- [Voter (user) features](#voter-user-features)
- [Face verification](#face-verification)
- [Seed data](#seed-data)
- [Important URLs](#important-urls)
- [Production notes](#production-notes)

---

## Overview

- **Landing page** — Public marketing-style page with sign-in and registration links.
- **Authentication** — Separate flows for administrators and voters; passwords are hashed; sessions via Flask-Login.
- **Role-based access** — Only `admin` users reach `/admin/*`; only approved `voter` users reach `/voter/*`.
- **Elections** — Create elections with schedule, descriptions, activation, manual close, and deletion when no votes exist.
- **Candidates & ballots** — Per-election candidates (name, symbol, department/party, photo); ballot options (e.g. single choice) and publish flag.
- **Voting** — One vote per voter per election; face verification required before submit; duplicate attempts logged.
- **Results** — Admin can publish or hide results; voters see published, non-hidden results.
- **Security & compliance helpers** — Audit log, login history, face verification logs, fraud/signal records, CSV exports, SQLite backup download.

Notifications are **in-app** (stored in the database), not email/SMS, unless you extend the project.

---

## Tech stack

| Layer | Technology |
|--------|------------|
| Web framework | Flask 3.x |
| ORM / database | Flask-SQLAlchemy, SQLite (`voting.db`) |
| Auth | Flask-Login, Werkzeug password hashing |
| Images | Pillow |
| Face matching | TensorFlow 2.x — MobileNetV2 (ImageNet) embeddings + cosine similarity |
| Frontend | Jinja2 templates, custom CSS (`app/static/css/app.css`) |

---

## Project structure

```
├── run.py                 # Application entrypoint
├── config.py            # Configuration (DB, uploads, thresholds)
├── requirements.txt     # Python dependencies
├── seed_data.py         # Resets DB and loads demo data
├── voting.db            # SQLite database (created after first run/seed)
├── app/
│   ├── __init__.py      # App factory, blueprints, DB init
│   ├── models.py        # SQLAlchemy models
│   ├── extensions.py    # db, login_manager
│   ├── face_service.py  # TensorFlow embedding + comparison
│   ├── utils.py         # Audit / notification helpers
│   ├── routes/
│   │   ├── main.py      # Landing page
│   │   ├── auth.py      # Login, signup, logout, change password
│   │   ├── admin.py     # Admin panel routes
│   │   └── voter.py     # Voter portal routes
│   ├── templates/       # Jinja2 HTML (landing, auth, admin, voter)
│   └── static/
│       ├── css/app.css
│       └── uploads/     # Face and candidate images (created at runtime)
```

---

## Prerequisites

- **Python 3.9+** (3.10–3.12 recommended; TensorFlow wheels must match your OS/Python version).
- **pip** for installing dependencies.
- **Webcam** recommended for voter face verification on the ballot page (browser will request camera permission).

---

## Installation

Open a terminal in the project root (the folder that contains `run.py` and `requirements.txt`):

```bash
pip install -r requirements.txt
```

On Windows (PowerShell), if `pip` is not on PATH:

```powershell
python -m pip install -r requirements.txt
```

---

## How to run

### 1. (Optional) Load demo data

This **drops all tables** and recreates them, then inserts the admin, voters, elections, candidates, sample votes, and generated face images:

```bash
python seed_data.py
```

### 2. Start the server

```bash
python run.py
```

Default bind: **http://127.0.0.1:5000** (see `run.py`; host/port can be changed there).

### 3. Open in browser

- **Home / landing:** [http://127.0.0.1:5000/](http://127.0.0.1:5000/)
- **Login:** [http://127.0.0.1:5000/auth/login](http://127.0.0.1:5000/auth/login)
- **Register (voters):** [http://127.0.0.1:5000/auth/signup](http://127.0.0.1:5000/auth/signup)

After login, **admins** are redirected to `/admin/dashboard`, **voters** to `/voter/dashboard`.

---

## Default credentials (after seed)

| Role | Username | Password | Notes |
|------|-----------|----------|--------|
| **Administrator** | `admin` | `admin123` | Full access to `/admin/*` |
| **Voter (demo)** | `voter1` … `voter7` | `voter123` | Same password for all seeded voters |

**Change these passwords before any real deployment.** The seed script is for development and demos only.

---

## Environment variables

| Variable | Description | Default |
|----------|-------------|---------|
| `SECRET_KEY` | Flask session signing key | Dev key in `config.py` (change in production) |
| `DATABASE_URL` | SQLAlchemy URI | SQLite file `voting.db` in project root |
| `FACE_MATCH_THRESHOLD` | Minimum cosine similarity for face match | `0.72` |
| `MAX_FACE_VERIFICATION_RETRIES` | Reserved for future strict retry limits | `5` |

Example (PowerShell):

```powershell
$env:FACE_MATCH_THRESHOLD="0.65"
python run.py
```

---

## Admin features

Accessible under **`/admin/*`** after logging in as `admin`.

| Area | Functionality |
|------|-----------------|
| **Dashboard** | Summary stats: voters, elections, votes cast, pending face tasks, completed elections; recent audit snippets |
| **Profile** | View/update admin email; link to change password |
| **Voters** | List/search (voter ID, name, email, phone); add voter manually; edit; delete; activate/deactivate; approve registration; reset password (notifies user in-app) |
| **Face data** | List voters; per-voter gallery; delete unclear images; request re-upload; mark enrollment complete |
| **Elections** | Create/edit (title, description, start/end, single-choice ballot); activate/deactivate; close; delete if no votes; list states (upcoming/active/ended) |
| **Ballot** | Publish ballot; configure single-candidate-only option |
| **Candidates** | Per election: add/edit/delete (with photo); constraints before voting starts / when no votes |
| **Account control** | Approve pending voters; block users; unlock accounts |
| **Face verification logs** | View attempts; scores; mark suspicious / reviewed |
| **Fraud records** | View signals; resolve; flag; restrict voting |
| **Votes** | Monitor cast votes with verification metadata |
| **Results** | Per-election tallies, percentages; publish/hide for voters; CSV download link |
| **Reports** | Participation CSV, verification-failure CSV; election results CSV via results page |
| **Notifications** | Broadcast to all voters or one user (in-app) |
| **Audit log** | System actions with actor and details |
| **Login history** | Success/failure, IP, username attempted |
| **Database backup** | Download SQLite file (`voting_backup.db`) |

---

## Voter (user) features

Accessible under **`/voter/*`** for users with role `voter` who are **approved** and not **blocked**.

| Area | Functionality |
|------|----------------|
| **Registration** | Sign up with profile fields + optional face image; duplicate username/email/voter ID rejected; pending approval until admin approves |
| **Login** | Email or username + password; blocked/inactive/pending users cannot proceed as normal voters |
| **Dashboard** | Profile summary; notifications; active/upcoming/completed elections; voted indicators |
| **Profile** | Update email, phone, address; change password |
| **Face enrollment** | Upload one or more face images; preview list; respond to admin re-upload requests |
| **Elections** | List open and all elections; detail view with candidates |
| **Voting** | Open ballot during election window; **camera capture** + server-side verification; select candidate; single vote per election |
| **Results** | View elections whose results are **published** and **not hidden** by admin |
| **Logout** | Ends session |

---

## Face verification

1. **Enrollment:** Voters store one or more face images (registration and/or **Face data** page).
2. **Before voting:** The ballot page captures a frame from the webcam, sends it to the server, and the server compares embeddings against enrolled images.
3. **Threshold:** Controlled by `FACE_MATCH_THRESHOLD` (higher = stricter).

**Note:** Demo seed images are simple generated PNGs. A real person’s live capture usually **will not match** those unless you enroll **real photos of the same person** (ideally from the same camera/lighting). Adjust the threshold or enrollment images when testing.

---

## Seed data

Running `python seed_data.py`:

- Creates **1 admin** and **7 voters** with profiles and **generated face PNGs** under `app/static/uploads/faces/`.
- Creates **2 elections** (one active with published ballot and published results; one upcoming).
- Adds **5 candidates** across those elections.
- Records **3 sample votes** on the active election.

Re-running seed **wipes the database** and resets files referenced by the script.

---

## Important URLs

| URL | Description |
|-----|-------------|
| `/` | Landing page |
| `/auth/login` | Login |
| `/auth/signup` | Voter registration |
| `/auth/logout` | Logout |
| `/auth/change-password` | Change password (logged-in users) |
| `/admin/dashboard` | Admin home |
| `/voter/dashboard` | Voter home |

---

## Production notes

- Set a strong **`SECRET_KEY`** and prefer a production database (e.g. PostgreSQL) via **`DATABASE_URL`**.
- Use HTTPS and secure cookies; review Flask deployment guides (e.g. Gunicorn + reverse proxy).
- Do not expose default seed credentials; run without seed or create accounts through a controlled process.
- Email/SMS notifications and WebSocket “live” dashboards are **not** included; they can be added as extensions.

---

## License

Use and modify this project for educational or internal purposes according to your organization’s policies.
