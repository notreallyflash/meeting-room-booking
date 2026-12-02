# syntax=docker/dockerfile:1
#
# One image for hosted deployment (Render): FastAPI serves /api/v1 and the built
# React app from the same origin. See DEPLOYMENT.md.
#
# No secret is used at build time: there are no ARG instructions, and every
# secret (database URL, keys, API key) is read from environment variables when
# the container starts. Render also turns environment variables into build
# arguments, which is why none are declared here.

# --- Stage 1: build the frontend -------------------------------------------------
# Node 22 LTS, the version the frontend is developed and tested with. Debian-based
# (glibc), matching the linux-x64-gnu native packages in package-lock.json.
FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- Stage 2: install the backend's Python packages ----------------------------------
# Python 3.13, the version the backend is developed and tested with (>= 3.12 required).
FROM python:3.13-slim-bookworm AS backend-build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /build
COPY backend/pyproject.toml backend/constraints.txt ./
COPY backend/app ./app
# Exact versions the test suite passed with; runtime dependencies only (no [dev]).
RUN pip install -c constraints.txt .

# --- Stage 3: runtime ---------------------------------------------------------------
FROM python:3.13-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    FRONTEND_DIST_DIR=/srv/app/frontend \
    PORT=10000

# An unprivileged user that owns nothing it could change in the application.
RUN groupadd --system app && useradd --system --gid app --no-create-home --shell /usr/sbin/nologin app

WORKDIR /srv/app
COPY --from=backend-build /opt/venv /opt/venv
# Alembic files, so migrations can be run from this image when wanted.
COPY backend/alembic.ini ./alembic.ini
COPY backend/alembic ./alembic
COPY --from=frontend /build/dist ./frontend

USER app
EXPOSE 10000

# --proxy-headers: X-Forwarded-For / X-Forwarded-Proto are believed only from the
# addresses in FORWARDED_ALLOW_IPS (read by uvicorn from the environment; its
# default, "127.0.0.1,::1", trusts no remote proxy). See DEPLOYMENT.md, "Proxy headers",
# before changing it. Never "*".
# One worker: Render Free has 512 MB and 0.1 CPU, and login hashing is memory-hard.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT}\" --proxy-headers --no-server-header --workers 1"]
