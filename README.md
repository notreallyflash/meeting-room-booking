# Meeting Room Booking

Internal booking system for the single HQ meeting room.
React (Vite, TypeScript) frontend, FastAPI backend, PostgreSQL database.

**Status:** Phase 0 (project setup) complete. No booking features yet.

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
.\.venv\Scripts\alembic.exe revision --autogenerate -m "describe the change"
.\.venv\Scripts\alembic.exe upgrade head
```

## Layout

```
backend/     FastAPI app (app/), Alembic migrations (alembic/), tests (tests/)
frontend/    React app (src/)
docker/      PostgreSQL init script
```
