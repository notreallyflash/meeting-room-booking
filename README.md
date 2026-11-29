# Meeting Room Booking

Internal booking system for the single HQ meeting room.
React (Vite, TypeScript) frontend, FastAPI backend, PostgreSQL database.

**Status:** Phase 1 (employee authentication) complete. No booking features yet.

## Prerequisites

- Docker Desktop (runs PostgreSQL)
- Python 3.12 or 3.13
- Node.js 20 or newer

## First-time setup

Run from the project root, in PowerShell.

```powershell
# 1. Configuration
Copy-Item .env.example .env

# 2. Database
docker compose up -d --wait

# 3. Backend
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\alembic.exe upgrade head
cd ..

# 4. Frontend
cd frontend
npm install
cd ..
```

## Running locally

Use two terminals.

```powershell
# Terminal 1: API on http://localhost:8000 (docs at /docs)
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload

# Terminal 2: web app on http://localhost:5173
cd frontend
npm run dev
```

The web app forwards `/api` requests to the API, so open http://localhost:5173.

## Test employees

There is no sign-up screen. Test employees are created with a seed script, which is
safe to run repeatedly: employees that already exist are left unchanged.

```powershell
cd backend

# Creates employee1@example.com, employee2@example.com and employee3@example.com.
# You are asked for a password (hidden, entered twice); all three share it.
.\.venv\Scripts\python.exe -m app.seed

# One specific employee
.\.venv\Scripts\python.exe -m app.seed --email "name@example.com" --name "Full Name"

# Set the password again for employees that already exist
.\.venv\Scripts\python.exe -m app.seed --reset-password
```

- The password must be at least 12 characters. It is stored only as an Argon2id hash
  and is never printed or logged.
- For unattended use, set the `SEED_EMPLOYEE_PASSWORD` environment variable instead of
  typing the password. Do not put it in `.env` or on the command line.
- Run migrations first (`alembic upgrade head`), or the `employees` table will not exist.

## Authentication

Employees sign in with their work email and password. A successful login starts a
server-side session and sets an `HttpOnly` cookie named `mrb_session`; the browser
sends it automatically on later requests. Logging out deletes the session on the
server, so a copied cookie stops working immediately.

| Method | Path | Purpose | Responses |
|---|---|---|---|
| POST | `/api/v1/auth/login` | Sign in with `{"email", "password"}` | `200` employee, `401` invalid credentials |
| POST | `/api/v1/auth/logout` | End the current session | `204` |
| GET | `/api/v1/auth/me` | The signed-in employee | `200` employee, `401` not signed in |

Try it with curl (ships with Windows) while the API is running:

```powershell
'{"email": "employee1@example.com", "password": "<the password you chose>"}' | Set-Content login.json

curl.exe -c cookies.txt -H "Content-Type: application/json" --data "@login.json" http://127.0.0.1:8000/api/v1/auth/login
curl.exe -b cookies.txt http://127.0.0.1:8000/api/v1/auth/me
curl.exe -b cookies.txt -c cookies.txt -X POST http://127.0.0.1:8000/api/v1/auth/logout

Remove-Item login.json, cookies.txt
```

The interactive API docs at http://localhost:8000/docs work too.

Notes:

- A wrong password, an unknown email and a deactivated employee all get the same
  `401 Invalid email or password`, so the API does not reveal which accounts exist.
- Setting `is_active` to false on an employee ends their access on the next request.
- Sessions last `SESSION_HOURS` (default 12).
- The cookie is marked `Secure` unless `SESSION_COOKIE_SECURE=false`. Keep it `true`
  anywhere served over HTTPS. For local development over plain http, set it to
  `false` in your `.env`.
- To require a signed-in employee on a new route, add a parameter of type
  `CurrentEmployee` (from `app.auth.dependencies`).

### Adding single sign-on later

The code is split so that Microsoft Entra ID (or another provider) can be added
without changing what already exists:

- `app/auth/sessions.py` and `app/auth/dependencies.py` only know about employees
  and sessions, not about how someone signed in.
- `app/auth/password_login.py` is the one module that knows about passwords.
- `employees.password_hash` is optional, so an employee can exist without a local password.

An SSO login would be a new module that identifies the employee and then calls
`sessions.create_session`, plus a table linking employees to their provider identity.

## Tests and checks

```powershell
# Backend (needs the database container running)
cd backend
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\ruff.exe check .

# Frontend
cd frontend
npm test
npm run lint
npm run build
```

Backend tests use the separate `booking_test` database and never touch development data.

## Configuration

All settings live in `.env` (see `.env.example` for the full list).

| Setting | Required | Meaning |
|---|---|---|
| `DATABASE_URL` | yes | PostgreSQL connection used by the API |
| `TEST_DATABASE_URL` | for tests | Database used by the test suite |
| `SESSION_HOURS` | no | Hours a login lasts (default 12) |
| `SESSION_COOKIE_SECURE` | no | Send the login cookie over HTTPS only (default `true`) |
| `ROOM_NAME` | yes | Display name of the room |
| `OFFICE_TIMEZONE` | yes | IANA time zone, e.g. `Asia/Kuwait` |
| `SLOT_MINUTES` | yes | Slot length; must divide 24 hours evenly |
| `OFFICE_OPEN`, `OFFICE_CLOSE` | no | Bookable hours (`HH:MM`); set both or neither |
| `WORKING_DAYS` | no | Bookable weekdays, e.g. `sun,mon,tue,wed,thu` |
| `MAX_BOOKING_MINUTES` | no | Longest single booking |
| `MAX_ADVANCE_DAYS` | no | How far ahead bookings are allowed |

An optional rule that is unset is not enforced. The API refuses to start if a value is invalid.

## Database migrations

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head      # apply all migrations
.\.venv\Scripts\alembic.exe current           # show the applied revision
.\.venv\Scripts\alembic.exe downgrade -1      # undo the latest migration

# After changing app/models.py, generate a migration and review it before applying
.\.venv\Scripts\alembic.exe revision --autogenerate -m "describe the change"
```

| Revision | Creates |
|---|---|
| `0001` | `employees` and `auth_sessions` tables |

## Layout

```
backend/     FastAPI app (app/), Alembic migrations (alembic/), tests (tests/)
frontend/    React app (src/)
docker/      PostgreSQL init script
```
