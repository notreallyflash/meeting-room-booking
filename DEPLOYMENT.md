# Hosted deployment: Render Free + Neon Free + Brevo Free ($0/month)

```
Browser ──HTTPS──> Render web service (Docker, one instance)
                     ├── React production build   (/, /login, /signup, /bookings, /admin, /register/complete, /assets/*)
                     ├── FastAPI                  (/api/v1/*)
                     ├──TLS (verify-full)──> Neon PostgreSQL 18.7 (direct endpoint, Frankfurt)
                     └──HTTPS──────────────> Brevo transactional email API
```

The site and the API share one public origin (`https://<service>.onrender.com`). The
session cookie is therefore first-party (`HttpOnly; Secure; SameSite=Lax`), and the browser
needs no CORS (cross-origin) permission.

**PostgreSQL versions.** The application supports PostgreSQL 16 and newer:

| Database | Version |
|---|---|
| Local development (`docker-compose.yml`, `postgres:16-alpine`) | PostgreSQL 16 |
| Hosted (Neon, Frankfurt) | PostgreSQL 18.7 |

Before anything was migrated, PostgreSQL 18.7 was verified locally in a throwaway
container. The check covered:
* the whole Alembic chain (upgrade, downgrade to empty, upgrade again) and `alembic check`;
* every table, index, foreign key, check constraint, the booking exclusion constraint and
  the trigger;
* the full backend test suite (788 passed), including the 49 overlap and constraint tests;
* the Docker image's sign-in and booking flow;
* `ssl=verify-full` connections (section 4).

That check covered the chain as it then stood (up to 0004), which needed no extension.
**Migrations 0005 to 0012** (0005 installs `btree_gist`, a trusted extension) have since
been run from 0004 on PostgreSQL 18.7, locally and on the Neon branch `rehearsal-0012`
(section 5). Use client tools (`pg_dump`, `psql`) of at least the server's major version
(section 6).

**Status (2026-12-13).** These are observations of the dates given; the latest is
2026-12-14. They have not been re-checked since, so the current state of registration,
Google Calendar sync and its refresh token requires owner verification.
* Neon `production` was migrated from 0004 to 0012 on 2026-12-12 by the owner, with the
  reviewed helper (section 5). The helper's `verify` passed.
* PR #1 was merged and `3a78688` deployed to Render on 2026-12-12 (section 9, steps 9
  and 10).
* Production then ran `42fc1e7`, the merge of PR #3 (frontend and docs only; no
  migration). It was deployed by hand on 2026-12-13 and checked (section 9, step 11).
* The first Office Administrator is provisioned (step 12), and the three new rooms were
  created through Admin.
* Production Brevo delivery is verified, with registration enabled only for a controlled
  test (step 13), then switched off again. Registration was afterwards left temporarily **enabled** (`{"enabled":true}`, observed 2026-12-14) by the owner's decision, pending the supervisor's evaluation; the long-term onboarding policy is still open (D15).
* Google Calendar sync was switched on on 2026-12-14 (section 11): health then reported
  `calendar_sync: ok`.

Every step marked **VERIFY** must be checked on the real services before the supervisor
is given the address.

The Render service has its own `onrender.com` address, which this document does not
record. Render appended a random suffix to the service name, so wherever this document
says `https://<service>.onrender.com`, use the exact address shown on the service's page
in the Render dashboard.

**History: checks on 2026-12-02** (before 0012, of the code deployed then). Read-only
checks of the public site, made from outside, showed:
* `/api/v1/health/live` answers 200;
* the security headers (HSTS, CSP) are present, and `/openapi.json` is 404;
* registration is off;
* `CORS_ORIGINS` accepts the suffixed origin and refuses the address without the suffix;
* `/api/v1/health` and sign-in first answered **500**. That is the behaviour of
  a `DATABASE_URL` that does not start with `postgresql+asyncpg://` (section 4),
  which the API now refuses at start-up.
* After the URL was changed, `/api/v1/health` reported `database: unavailable`,
  and Render logged `connection is insecure (try using 'sslmode=require')`.
  That is the behaviour of a URL whose `ssl=verify-full` does not reach the
  driver (section 4), which the API now also refuses at start-up.

---

## 1. What the free tiers mean for this app

Sourced from the providers' documentation on 2026-12-02:

| Fact | Consequence |
|---|---|
| Render Free spins a service down after **15 min** without inbound traffic; spin-up takes **about a minute**; browsers see Render's loading page meanwhile ([render.com/docs/free](https://render.com/docs/free)). | Warm the service before a demo (section 8). The web app also explains slow loads and retries "server starting" errors by itself. |
| **750** free instance hours per workspace per month; when used up, all free services are suspended until the next month. | One always-on service would need about 744 h. Sleeping time does not count, so normal use is well within the allowance. Do not run a second free service in the same workspace. |
| Free services have an **ephemeral filesystem**. | The app stores nothing on disk; all state is in Neon. |
| Free services **cannot send on ports 25, 465 or 587**. | Gmail SMTP cannot work on Render, hence Brevo's HTTPS API (`MAIL_PROVIDER=brevo`). |
| **No pre-deploy command** on free web services. | Migrations are run by hand from the laptop (section 5). |
| `PORT` defaults to **10000**; bind to `0.0.0.0`. | Done in the Dockerfile. |
| Health checks: **2xx/3xx = healthy**, 5 s timeout; failing for 60 s restarts the instance. | `healthCheckPath: /api/v1/health/live`, which never touches the database. |
| Render **redirects HTTP to HTTPS** and terminates TLS. | `HSTS_SECONDS=31536000` adds HSTS (Render does not document adding it). |
| Environment variables are **also passed to Docker builds as build args**. | The Dockerfile declares no `ARG`, so no secret can reach an image layer. |
| Neon Free compute **scales to zero after 5 min** idle (cannot be disabled on Free) and resumes in a few hundred ms to a few seconds; open connections are **terminated** on suspend ([neon.com/docs/introduction/scale-to-zero](https://neon.com/docs/introduction/scale-to-zero)). | `pool_pre_ping=True` replaces dead connections transparently (tested); connect timeout 10 s. |
| Neon Free: 1 GB storage per project, 100 CU-hours (compute-unit hours) per project per month, 6 h point-in-time restore window. | Plenty for this app. Keep your own backups (section 6). |

## 2. Environment variables for Render (names only)

Set in Render's dashboard (or prompted by `render.yaml`). **Never** commit values.

| Name | Value / source |
|---|---|
| `DATABASE_URL` | Neon **direct** endpoint, converted (section 4), ending in `?ssl=verify-full`. Secret. |
| `PGSSLROOTCERT` | `/etc/ssl/certs/ca-certificates.crt` (the image's CA bundle). **Required**: without it no database connection can be made (section 4). Not a secret; already in `render.yaml`. |
| `CORS_ORIGINS` | The address Render shows on the service page, exactly, with no trailing slash: `https://<service>.onrender.com` (note the suffix Render added to the service name). |
| `APP_BASE_URL` | The same origin, character for character. It becomes the start of every verification link. If it is wrong, links point to a site that does not exist, or the API refuses to start once registration is on. |
| `SESSION_COOKIE_SECURE` | `true` |
| `API_DOCS_ENABLED` | `false` |
| `HSTS_SECONDS` | `31536000` |
| `LOGIN_THROTTLE_HASH_SECRET` | `generateValue` in render.yaml (new random value, never the local one). |
| `REGISTRATION_TOKEN_SECRET` | `generateValue` in render.yaml (different random value). |
| `LOGIN_HASH_CONCURRENCY` | `2` (512 MB instance; one Argon2 check measured 3.0–3.5 s at 0.1 CPU). |
| `LOGIN_HASH_QUEUE` | `8`, so a burst of sign-ins fails fast with 503 and a retry hint instead of queueing for about 50 s. |
| `REGISTRATION_ENABLED` | Currently `true` (observed 2026-12-14): left on temporarily by the owner's decision until the supervisor has evaluated Atrium. The long-term onboarding policy is open (roadmap D15). Brevo delivery is verified (section 7). The code's default is `false`. |
| `REGISTRATION_LINK_MINUTES` | Optional, default `30` (at most `1440`): how long an emailed registration link stays valid. Not in `render.yaml`; leave unset. |
| `MAIL_PROVIDER` | `brevo` (the code's default is `smtp`, which cannot work on Render Free: section 1). |
| `BREVO_API_KEY` | From Brevo. Secret. |
| `MAIL_FROM` | `Meeting Room Booking <verified-sender@...>` (section 7). |
| `MAIL_REPLY_TO` | Optional. One bare address that replies go to, sent as Reply-To. Useful because Brevo replaces a Gmail sender address (section 7). Leave unset for no Reply-To. |
| `ROOM_NAME`, `OFFICE_TIMEZONE`, `SLOT_MINUTES` | `Classroom` (the HQ room's name from migration 0010 on; must equal the stored name), `Asia/Kuwait`, `30` |
| `CLIENT_IP_HEADER` | Leave unset until the checks in section 3 pass, then `cf-connecting-ip` (the only accepted value). |
| `FORWARDED_ALLOW_IPS` | Leave unset. Uvicorn's default, `127.0.0.1,::1`, trusts no remote proxy. Never `*`. See section 3. |
| `TRUSTED_PROXIES` | Leave unset (empty). It cannot be combined with `CLIENT_IP_HEADER`. |
| Optional booking policy | `OFFICE_OPEN`, `OFFICE_CLOSE`, `WORKING_DAYS`, `MAX_BOOKING_MINUTES`, `MAX_ADVANCE_DAYS`: only once approved. |
| `GOOGLE_CALENDAR_ID` | Optional (section 11). The dedicated calendar's ID. All three `GOOGLE_*` together, or none (sync off). |
| `GOOGLE_OAUTH_CLIENT_FILE` | Optional (section 11). `/etc/secrets/<name>.json`: the path of the Render **Secret File** holding the OAuth client JSON. |
| `GOOGLE_OAUTH_REFRESH_TOKEN` | Optional (section 11). From `scripts/google_connect.py`, run locally. Secret. |
| `GOOGLE_CALENDAR_VERIFY_MINUTES` | Optional, default `15` (5 to 1440). After an event create whose outcome is unknown, how long a cancelled booking's deletion is checked again for an event Google committed late (section 11, F3). |
| `GOOGLE_CALENDAR_CHECK_MINUTES` | Optional, default `60` (0 to 10080; `0` = never). How often each upcoming synced event is checked for having been deleted in Google Calendar by hand (section 11, F2). |
| `GOOGLE_CALENDAR_RESTORE_DELETED` | Leave unset (`false`) until the restore has been rehearsed on a throwaway calendar (section 11, F2). |

**Conditions checked at start-up** (the API refuses to start, naming the settings
but never their values):
* **Registration.** With `REGISTRATION_ENABLED=true`, these must all be set:
  * `REGISTRATION_TOKEN_SECRET`, `APP_BASE_URL` and `MAIL_FROM`;
  * with `MAIL_PROVIDER=brevo`, also `BREVO_API_KEY`;
  * with `smtp`, also `SMTP_HOST`, `SMTP_USERNAME` and `SMTP_PASSWORD`.

  While it is `false`, no mail setting is used and no email is sent.
  `REGISTRATION_EMAIL_DOMAINS`, `REGISTRATION_LINK_MINUTES` and `MAIL_REPLY_TO` are
  optional.
* **Google Calendar sync** is on only when all three of `GOOGLE_CALENDAR_ID`,
  `GOOGLE_OAUTH_CLIENT_FILE` and `GOOGLE_OAUTH_REFRESH_TOKEN` are set.
  * An empty value counts as unset.
  * Setting only some of them stops the API at start-up.
  * With all three set, the client file must be outside the repository and must
    load.
  * `GOOGLE_CALENDAR_VERIFY_MINUTES`, `GOOGLE_CALENDAR_CHECK_MINUTES` and
    `GOOGLE_CALENDAR_RESTORE_DELETED` matter only while sync is on. Restoring
    deleted events stays off (`false`) unless it is set explicitly.

`FRONTEND_DIST_DIR` and `PORT` are set by the Dockerfile. Do not set
`TEST_DATABASE_URL` on Render.

## 3. Proxy headers and client IPs (**VERIFY** before the supervisor gets access)

> **About this heading.** It is kept as first written, because code and other documents
> cite this section by its number and name. This document does not record that the
> verification below has been carried out: the roadmap lists the client IP header checks
> as "Not verified" (`docs/ATRIUM_MASTER_ROADMAP.md`, section 9), and section 9 of this
> document lists enabling `CLIENT_IP_HEADER` as an optional later step.

**Why it matters.** Sign-in and registration throttling (limits on repeated attempts)
count per source IP, as well as per email address. Behind Render, the TCP peer (the
address that opens the connection) is Render's internal proxy (a private `10.x`
address), not the visitor. With the defaults, every visitor therefore shares one IP
bucket (or a few, one per proxy node): 50
failed sign-ins or 10 registration requests from *anyone* within 15 minutes would
make *everyone* wait. Per-account limits are unaffected.

**Defaults (safe, coarse).** `CLIENT_IP_HEADER`, `TRUSTED_PROXIES` and
`FORWARDED_ALLOW_IPS` are all unset. Uvicorn runs with `--proxy-headers`, but its
default `FORWARDED_ALLOW_IPS` (`127.0.0.1,::1`) trusts no remote proxy, and the app
reads no forwarded header. No client can choose its address; everyone shares the
peer's bucket.

**The opt-in strategy: `CLIENT_IP_HEADER=cf-connecting-ip`.** When set, the app
takes the client's address from the `CF-Connecting-IP` header, and from nothing
else (`backend/app/auth/throttle.py`, `resolve_client_ip`). Sign-in and
registration both use it. The header is believed only when both of these hold:
* **the direct connecting peer is a private address**: RFC 1918 IPv4
  (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`) or IPv6 unique-local
  (`fc00::/7`), as Render's internal proxy is. A public, loopback, link-local or
  malformed connecting address is never treated as the edge;
* the header appears exactly once and holds one plain IPv4 or IPv6 address (no
  list, port, brackets, zone or whitespace).

Otherwise, and whenever the header is missing, the app falls back to the
connecting address, which is today's behaviour. IPv6 clients are still counted per
/64, and only HMACs of addresses are stored. `CF-Connecting-IP` is the only value
accepted; anything else, `X-Forwarded-For` and `True-Client-IP` included, stops the
API at start-up, as does setting `CLIENT_IP_HEADER` together with `TRUSTED_PROXIES`.

**What this trusts, and why it is safe on Render's free plan.**
* Render's edge sets the header. Render's docs say all public traffic to a web
  service passes Cloudflare and Render's load balancer, and the service's port
  is not directly reachable from the internet
  ([web services](https://render.com/docs/web-services),
  [DDoS protection](https://render.com/docs/ddos-protection)). Cloudflare sets
  `CF-Connecting-IP` on every request it proxies. Observations of Render
  (not Render documentation) show a client-supplied `CF-Connecting-IP` is refused
  at the edge (403, Cloudflare error 1000). **This depends on Render's edge
  behaviour, which Render does not document as a contract**: hence opt-in, and
  verified on the real service before use.
* Private-network traffic does **not** pass the edge, so it could carry any
  header, and it also connects from a private address. The private-peer check
  therefore cannot tell Render's proxy from a private-network caller: such a
  caller **could spoof `CF-Connecting-IP`** and choose its own throttling
  address. What prevents this today is the hosting plan, not the code: Render's
  docs say *free* web services cannot *receive* private-network requests
  ([private network](https://render.com/docs/private-network)), so every request
  comes through the edge, and header-less ones (health checks) fall back to the
  connecting address. The private-peer check protects against a different
  mistake: an app reachable straight from the internet, where every peer is
  public and the header is ignored.
* **Reassess this trust model before**: moving the service to a paid plan (or
  any plan that can receive private-network requests), allowing private-network
  callers, adding any other service to the same Render workspace that could call
  it privately,
  putting another proxy or CDN in front of it, or moving off Render. If in doubt,
  unset `CLIENT_IP_HEADER`.
* Never set `CLIENT_IP_HEADER` where requests can reach the app without passing
  Render's edge (local development, Docker Compose): any client could then choose
  its own address and get around the per-IP limit (not the per-account one).

**Why not `X-Forwarded-For` or trusted proxy ranges.**
* A client can put anything in `X-Forwarded-For`; proxies append to it. On Render
  the observed chain is `client-supplied…, real client, Cloudflare, Render`. The
  left-most entry is forgeable, and the right-most entry that is not a trusted
  proxy is a **Cloudflare** address unless every Cloudflare range is trusted too.
* That would need Render's internal proxy range, which Render does not publish.
  An address seen in the logs (such as the health checker's private `10.x` address) is
  not a documented, permanent range.
* `FORWARDED_ALLOW_IPS=*`, or a catch-all `TRUSTED_PROXIES` (refused at start-up
  anyway), would let any client choose its address. Never use either. Keep
  `FORWARDED_ALLOW_IPS` and `TRUSTED_PROXIES` unset on Render; tests check that
  `render.yaml` and the `Dockerfile` do not set them.

**Production rollout and verification, in order** (each step is a deliberate
action; do not skip one):

1. Deploy the version containing `CLIENT_IP_HEADER` support with the setting
   **unset**. Behaviour is unchanged.
2. In Render's **Environment**, add `CLIENT_IP_HEADER` = `cf-connecting-ip` and
   save (Render redeploys). Confirm the service starts and `/api/v1/health/live`
   answers 200.
3. **Is the real address recovered?** Uvicorn's access log keeps showing the
   peer (`10.x`), so use the account-limit warning instead, which names the
   resolved address. From a phone on mobile data, sign in 11 times with an
   address that belongs to no one, such as `ip-check-1@example.com`, and any
   password. The 11th attempt logs
   `Login throttle: account limit exceeded ... Triggering request's source IP: …`.
   That IP must be the phone's public IP (check it on the phone). Unknown
   addresses are counted exactly like real ones; no account is affected.
4. **Can it be forged?** From the laptop (Windows PowerShell), make the 11
   attempts for `ip-check-2@example.com` with forged headers on each:
   ```powershell
   $site = 'https://<service>.onrender.com'   # the exact address from the Render dashboard
   $body = @{ email = 'ip-check-2@example.com'; password = 'not-a-real-password' } | ConvertTo-Json
   $forged = @{ 'X-Forwarded-For' = '203.0.113.77'; 'True-Client-IP' = '203.0.113.78' }
   1..11 | ForEach-Object {
     try { Invoke-RestMethod -Method Post -Uri "$site/api/v1/auth/login" -ContentType 'application/json' -Headers $forged -Body $body }
     catch { $_.Exception.Response.StatusCode.value__ }
   }
   ```
   Expect ten `401` and one `429`. The warning in Render's log must show the
   laptop's real public IP, never `203.0.113.x`. Then, in the same window, send
   one request with a forged `CF-Connecting-IP`:
   ```powershell
   $cf = @{ 'CF-Connecting-IP' = '203.0.113.79' }
   try { Invoke-RestMethod -Method Post -Uri "$site/api/v1/auth/login" -ContentType 'application/json' -Headers $cf -Body $body }
   catch { $_.Exception.Response.StatusCode.value__ }
   ```
   The edge should refuse it (`403`). If the app answers instead (`401` or
   `429`), repeat the 11 attempts with `-Headers $cf` and a body for
   `ip-check-3@example.com`: the logged IP must still be the laptop's real one,
   or **roll back** (below).
5. **Isolation.** Make 3 wrong sign-ins from the phone, then sign in correctly
   with a demo account from the laptop: the laptop is not affected.

These checks cost 26 failed attempts (37 if step 4's extra check is needed),
each counted against your own address and against made-up accounts only.

**Rollback.** If any step fails, or the trust assumptions above stop holding:
remove `CLIENT_IP_HEADER` in Render's Environment and save (Render redeploys).
* The app is back to the shared peer bucket: safe, only coarser.
* No database change is involved; throttle counters expire within 15 minutes.
* This applies while the site is deployed and in use (section 3 comes after section 9,
  step 13). During a suspended migration and deployment window, section 9, step 10
  applies instead: **Save only**, never a save that deploys.
* To roll back the code itself, redeploy the previous commit by hand in Render
  (Auto-Deploy must be off: section 9, step 7).

Leave `CLIENT_IP_HEADER` out of `render.yaml` until the checks have passed; a
test allows it there only with the value `cf-connecting-ip`.

## 4. Neon connection string

Use the **direct** (non-`-pooler`) endpoint. A single app instance with at most
about 15 pooled connections is far below Neon's limit (112 at 0.25 CU). The
direct endpoint also avoids PgBouncer transaction-mode caveats, and the booking
advisory lock (`pg_advisory_xact_lock`) is transaction-scoped either way.
Neon recommends the direct endpoint for migrations and `pg_dump`.

Neon prints a libpq URL such as

```
postgresql://USER:PASSWORD@ep-xxxx.REGION.aws.neon.tech/neondb?sslmode=require&channel_binding=require
```

For this app (SQLAlchemy 2.1 + asyncpg 0.32, checked against the installed
libraries), change the scheme and the query:

```
postgresql+asyncpg://USER:PASSWORD@ep-xxxx.REGION.aws.neon.tech/neondb?ssl=verify-full
```

* **Check the URL before pasting it into Render** with the checker. It
  connects to nothing and never prints, logs or saves the URL. It reads the URL
  at a hidden prompt (not from the command line, so it stays out of shell
  history). It checks the scheme, the user and password, the direct (not
  `-pooler`) Neon host, the port, the plain database name, `ssl=verify-full`
  with nothing else in the query, and that the driver receives
  `ssl=verify-full`:
  ```powershell
  cd backend
  .venv\Scripts\python -m app.check_database_url    # paste at the hidden prompt; expect "All checks passed."
  ```
* The scheme must be exactly `postgresql+asyncpg://`. With `postgresql://` (as
  Neon prints it) or `postgres://`, SQLAlchemy cannot load a driver. The API
  used to start anyway and answer `/api/v1/health` and every sign-in with 500,
  while `/api/v1/health/live` stayed green. It now refuses to start, with a
  message that names the rule but not the URL.
* `sslmode` and `channel_binding` are passed straight to `asyncpg.connect()`,
  which does not accept them. The API now refuses to start with them and says
  what to use instead, without printing the URL.
* `?ssl=verify-full` must be the URL's query: right after the database name,
  introduced by `?`, not `&`, and not percent-encoded. Otherwise asyncpg
  receives no `ssl` setting and falls back to `prefer`. In that mode, after
  *any* early failure of the TLS attempt (a wrong password, database or role),
  it retries **without TLS**, and Neon answers `connection is insecure (try
  using 'sslmode=require')`, which hides the real error. The API now refuses
  to start when a database on another machine lacks `ssl=verify-full`, and it
  logs one line at start-up, for example
  `Database TLS: driver=postgresql+asyncpg ssl=verify-full PGSSLROOTCERT=readable PGSSLMODE=unset`
  (never the host, user, password or URL).
* Keep `?ssl=verify-full`: it encrypts **and** verifies Neon's certificate and
  host name. Never use `ssl=require` (encrypts without verifying anything),
  `ssl=prefer`/`allow`/`disable`, or any setting that turns verification off.
* **`PGSSLROOTCERT` is required with it.** Given `ssl=verify-full` in the URL,
  asyncpg 0.32 does *not* use the system's trusted CAs: it reads them only from
  the file named by `PGSSLROOTCERT`, or else from `~/.postgresql/root.crt`. The
  image's `app` user has no home directory, so without the variable every
  connection fails with `root certificate file "/home/app/.postgresql/root.crt"
  does not exist`. Point it at a CA *bundle*, not at one certificate:
  * **Render:** `PGSSLROOTCERT=/etc/ssl/certs/ca-certificates.crt`, the Debian
    CA bundle in the Docker image (readable by the `app` user; includes ISRG
    Root X1/X2). It is set in `render.yaml`; set it by hand if the service is
    created without the Blueprint.
  * **Windows, for Alembic run from the laptop:** the `certifi` bundle in the
    backend's virtual environment (`certifi` is pinned in
    `backend/constraints.txt`):
    `<repository>\backend\.venv\Lib\site-packages\certifi\cacert.pem`.
    The production migration helper (section 5) does not need it. Without it the error names
    `C:\Users\<you>\.postgresql\root.crt`.
    This describes the setting only. It does not authorise running `alembic` by hand
    against Neon, which section 5 forbids.

  Both were checked locally against PostgreSQL 18.7 with TLS required: the
  connection succeeds through a bundle containing the server's CA, and is refused
  for a certificate from an unknown CA and for a host name not in the certificate.
  That Neon's certificate chains to a root in these bundles is confirmed by the
  first real connection (`/api/v1/health` reporting `database: ok`).
* The Neon project uses **PostgreSQL 18.7** (local development uses 16; both are
  supported, see the versions note at the top).
* **The `btree_gist` extension is needed from migration 0005 on.** The original
  0004 schema does not need it: its overlap constraint covers all bookings with a
  GiST exclusion on `tstzrange` alone, which core PostgreSQL supports. The release
  target, 0012, does need it:
  * **0005** runs `CREATE EXTENSION btree_gist WITH SCHEMA public`, only if the
    extension is missing. An extension that is already installed is used as it is.
  * **0008** replaces that constraint with a room-scoped one,
    `EXCLUDE USING gist (room_id WITH =, tstzrange(start_at, end_at, '[)') WITH &&)`
    on confirmed bookings, so two bookings may overlap only in different rooms.
    The `room_id WITH =` part needs `btree_gist`'s GiST operator class for `uuid`
    (`btree_gist` 1.5 or later).

  `btree_gist` is a trusted extension: a role with CREATE on the database can
  install it without being a superuser. Before any migration, the owner-run
  read-only preflight (kept outside this repository) checks one of two cases:
  * the extension is already installed and provides the `uuid` operator class;
  * or it is available in version 1.5 or later, it is trusted (or the role is a
    superuser), and the role has CREATE on the database.

  Section 5's stop rules include the CREATE-on-the-database condition.
* Timestamps are `timestamptz` and stored in UTC; nothing depends on the server's
  time zone.

## 5. Migrating the schema on Neon to 0012 (do this only after approval)

**Status: done on 2026-12-12.** `production` is at 0012 and the helper's `verify` passed.
This section is the record of how it was done, and the rules for any later Neon migration.
The heading is kept as first written, because code and other documents cite this section
by its number: "do this only after approval" is the rule for any later Neon migration, not
a step still waiting for this one.

The release target is revision **0012**:
* 0009: `calendar_sync`;
* 0010: room names;
* 0011: the sync verification window;
* 0012: the Office Administrator role and audit trail
  (`docs/FULL_PRODUCT_COMPLETION_CYCLE7.md`).

Cycles 4 to 6 targeted 0010; that target is superseded.

**Why the order matters.** Render runs no migration (no pre-deploy command on free web
services, section 1), and the API does not check the revision at start-up. So **migrate
to 0012 before deploying this code.** The code reads `employees.role` on every signed-in
request and `calendar_sync` for every booking answer, so on an older schema sign-in and
bookings fail. The code deployed before (written for 0004) is expected to keep working on
0012, because every addition is a new table, a defaulted column or a nullable column. That
is untested, so the Render service is kept suspended from before the migration until the
new code is deployed.

### The Neon branches

```
production                    the live database (0012 since 2026-12-12); the only branch Render uses
└── backup-before-0012        the pre-migration branch, at 0004; never written to
    └── rehearsal-0012        rehearsed 0004 → 0012; kept
```

There is no branch called `main`. `rehearsal-0012` is a child of `backup-before-0012`, not
of `production`.

**`backup-before-0012` is the only pre-migration branch.** It was made from `production`
before the rehearsal, at revision 0004. On 2026-12-12, after the migration, the owner read it
in the Neon console: revision `0004`, with the same employee and booking counts as the
production preflight. Only those counts were compared, not the rows themselves.

**`backup-at-migration` was not created.** Step 2 of the table below was not carried out
before the production migration of 2026-12-12, so no branch of that name exists, and no
record may say that one was made. A branch made from `production` now would hold the
migrated 0012 schema: it is not a pre-migration backup and must not be described as one.

Leave all of these branches in place: **do not delete, reset or restore any of them** as
part of this procedure. The helper below refuses every branch but `production`,
and recognises it by Neon's endpoint, branch and timeline IDs; a reset or restore of
`production` can change the timeline ID, after which the helper must be reviewed again.

### Starting states

`production` was at `0004` and has been at `0012` since 2026-12-12 (migrated with the
helper below). Never assume a revision: the helper's `status` mode reads it.

* The helper migrates from 0004 **only** and stops at anything else. For `0004` it makes
  every check in that row of the table.
* The other rows are reference only and need a separate decision. Their `alembic`
  commands describe what a separately reviewed procedure would run, never something to
  type against Neon.
* The upgrade runs all its migrations in **one transaction** (`alembic/env.py`), so a
  failure normally changes nothing; only `status` can show that it did.
* In every state, **stop** if `server_version` is not 18.x, if `alembic_version` holds
  more than one row, or if `public` has tables that are not Atrium's.

**Which migration instruction applies where.** The `alembic` commands in the table below
are not a production procedure. Read the table with this in mind:

| Where | What applies |
|---|---|
| Local development and disposable databases on your own machine | The plain Alembic commands in `docs/REFERENCE.md` ("Database migrations") and `docs/DEVELOPMENT.md`. They use the local `.env` |
| Rehearsal on a Neon branch | Owner only, and only after a decision. The one rehearsal on record is 0004 to 0012 on `rehearsal-0012` (2026-12-12). A rehearsal is the only Neon migration work allowed outside the reviewed helper (roadmap, section 16, rule 6), and it proves nothing about `production` |
| `production`, from 0004 to 0012 | Only the reviewed helper, run by the owner ("Migrating production", below). Done on 2026-12-12 |
| `production`, from any other starting state, or to any revision after 0012 | **No reviewed procedure exists.** The helper stops at anything but 0004. Do not type the table's `alembic` commands against Neon: stop, and have a procedure written and reviewed first |

| Starting state (read by `status`) | What to do | Stop instead if |
|---|---|---|
| **Empty**: no tables in `public`, no `alembic_version` | `alembic upgrade 0012` creates 0001 to 0012. | `can_create_ext` or `can_create_tables` is false. |
| **`0004`**, tables exactly `employees`, `auth_sessions`, `bookings`, `login_throttles` (and `alembic_version`) | Migrate with the helper (below): it applies 0005 to 0012. | Any other table exists; `btree_gist` is absent and `can_create_ext` is false; the connecting role does not own `employees` and `bookings` (0007, 0008 and 0012 alter them). |
| **`0005` to `0008`** | Do not migrate yet. Neon was never meant to stop there; find out how it got there. The path 0008 → 0012 is tested on PostgreSQL 16, and on PostgreSQL 18.7 as part of the 0004 → 0012 rehearsal (2026-12-12), so after that explanation and the owner's decision, `alembic upgrade 0012` on a rehearsal branch first. | No explanation is found. |
| **`0009`** (has `calendar_sync`) | `alembic upgrade 0012` applies 0010 to 0012: room renames, the verification column, the administrator schema. | `calendar_sync` is missing. |
| **`0010`** (rooms already renamed) | `alembic upgrade 0012` applies 0011 and 0012. | The HQ room (`00000000-0000-4000-8000-000000000001`) is not named `Classroom`; check `ROOM_NAME` (section 2) first. |
| **`0011`** (has `calendar_sync.verify_absent_until`) | `alembic upgrade 0012` applies 0012 only. | The column is missing. |
| **`0012`** | Nothing to migrate; `alembic current` must show `0012 (head)`. | `admin_audit` or `employees.role` is missing. |
| **Anything else**: another value, tables without `alembic_version`, a revision this repository does not have | **Stop.** Not covered by this procedure. | Always. |

### Migrating production

Rehearsed on `rehearsal-0012`. Production is migrated **only** with the reviewed helper and
by the owner, following its `PRODUCTION.md` exactly. The helper is held outside the
repository by the owner, in a folder named:

    atrium-neon-preflight\production-0012\

**Never run `alembic` by hand against Neon.** It would load `backend/.env`, could reach any
branch, and proves nothing about the outcome. The helper takes the URL at a hidden prompt,
never reads `.env`, and is started only by the `Invoke-ProductionMigration` function in
`PRODUCTION.md`, which checks its SHA-256 on every run.

| Step | Owner's action | Continue only if |
|---|---|---|
| A | In advance: `status` and `preflight` (read-only) | The output and the migration are approved |
| 1 | **Suspend** the Render service; close the Neon SQL Editor | |
| 2 | Create the Neon branch `backup-at-migration` from `production` | **Not done on 2026-12-12**: the pre-migration branch is `backup-before-0012` (above) |
| 3 | `preflight` | `PREFLIGHT: PASS`; note the row counts |
| 4 | `migrate`, typing `MIGRATE production 0004 TO 0012` | `MIGRATION COMMITTED`, exit code 0 |
| 5 | `verify` | `VERIFICATION: PASS`, with the same row counts |
| 6 | Merge, resume and deploy (section 9, steps 9 and 10) | |

**If it is interrupted or fails** (exit code 6, a closed window, or no exit code): keep
Render suspended, and do not retry, repair, stamp, downgrade, restore or run SQL. Wait two
minutes, then run `status`, which opens a fresh read-only connection:

| `status` says | Meaning |
|---|---|
| `NOT COMMITTED` | Still at 0004. Send the output; retry only once that is agreed |
| `COMMITTED` | At 0012. Run `verify` |
| `UNDETERMINED` | With activity: wait two minutes and run it again. Otherwise stop |
| nothing | The check did not complete: nothing is known yet. Try once more, then stop |

0012 creates one PL/pgSQL trigger function (`admin_audit_append_only`), which needs the
CREATE privilege on schema `public`. 0010 logs one line per room (renamed, absent, already
named, or left as is).

Do **not** use `scripts/migrate_neon.py` for this: it accepts only an empty database,
and its reference fingerprint (`migrate_neon_expected.json`) describes the 0004
schema, so its verification cannot pass at 0012.

If the helper reports `CERTIFICATE_VERIFY_FAILED`, stop: never weaken TLS.

At 0012 the schema has `employees` (every row `role = 'employee'`), `auth_sessions`,
`bookings` (with the room-scoped exclusion constraint; `cancelled_by` and
`cancel_reason` empty), `login_throttles`, `rooms` (the HQ room named `Classroom`),
`calendar_sync`, `admin_audit` (empty, append-only) and `alembic_version`, so the
migration history is preserved. The helper's `verify` mode checks all of this, and must run
before the new code is deployed. The same by hand, read-only, in the Neon SQL editor:

```sql
SELECT version_num FROM alembic_version;                     -- 0012
SELECT id, name, capacity FROM rooms ORDER BY id;            -- HQ room named Classroom
SELECT count(*) FROM calendar_sync;                          -- 0 from Empty or 0004; else unchanged
SELECT role, count(*) FROM employees GROUP BY role;          -- employee only (before section 12)
SELECT count(*) FROM admin_audit;                            -- 0
SELECT count(*) FROM bookings;                               -- the count in the preflight
```

**Going back.** The upgrade is one transaction, so a failure normally leaves the schema as
it was; only `status` shows whether it did. After a commit there is no automatic way back,
and none should be tried without a decision:
* The only pre-migration branch is `backup-before-0012` (at 0004). Restoring `production`
  from it would lose everything written to `production` after that branch was made.
* The downgrades refuse once there is an administrator, an administrator's cancellation
  or an audit row (0012), an open verification window (0011) or multi-room data.

## 6. Copying existing demo data (optional; only after approval)

> **Do not use this section before or during the production migration, or on a database that
> already holds real bookings.** It writes to Neon. It is not a backup procedure; the
> pre-migration branch is `backup-before-0012` (section 5, "The Neon branches").

**Since 0007, bookings also reference rooms.** The local database is at 0008 and Neon
is at 0012.
* A booking in a local room that does not exist on Neon (same id) makes the bookings
  restore fail. Before copying, either create the same rooms (same ids) on Neon, or copy
  only HQ-room bookings.
* After the copy, `alembic_version` differs on purpose (local 0008, Neon 0012).
* The data-only dump names its columns, so the copied employees get `role = 'employee'`
  and the copied bookings no administrator cancellation, from the 0012 defaults.

Copy **employees, then bookings** (bookings reference employees). Do **not** copy
`auth_sessions` (local sign-ins), `login_throttles`, or `alembic_version` (Neon
already has it). Password hashes and booking descriptions are personal data:
the dump file must not go into the repository, cloud drives or chat, and must be
deleted after use.

```powershell
# 1. Backup of the local database (custom format), kept outside the repository.
docker exec meeting-room-booking-db-1 pg_dump -U booking -d booking -Fc --no-owner --no-acl -f /tmp/local-full.dump
docker cp meeting-room-booking-db-1:/tmp/local-full.dump $HOME\Documents\mrb-backup-local.dump

# 2. Data-only dump of the two tables to copy.
docker exec meeting-room-booking-db-1 pg_dump -U booking -d booking -Fc --data-only -t employees -t bookings -f /tmp/mrb-data.dump

# 3. Restore into Neon (schema already created by Alembic). The libpq URL uses
#    sslmode=verify-full with the system CA store (libpq 16+). pg_restore 16 from
#    the local container into the PostgreSQL 18.7 server works (a newer server is
#    fine for restoring; checked with this exact data-only dump: rows, password
#    hashes, descriptions and the overlap constraint all intact).
$neon = Read-Host "Neon direct URL (postgresql://...?sslmode=verify-full&sslrootcert=system)"
docker exec -e NEON_URL=$neon meeting-room-booking-db-1 sh -c 'pg_restore --data-only --no-owner --no-acl -t employees -d "$NEON_URL" /tmp/mrb-data.dump && pg_restore --data-only --no-owner --no-acl -t bookings -d "$NEON_URL" /tmp/mrb-data.dump'
Remove-Variable neon

# 4. Remove the temporary dumps from the container.
docker exec meeting-room-booking-db-1 rm /tmp/local-full.dump /tmp/mrb-data.dump
```

**Restore verification** (in Neon's SQL editor):

```sql
SELECT count(*) FROM employees;                     -- equals the local count
SELECT count(*) FROM bookings;                      -- equals the local count
SELECT count(*) FROM bookings WHERE status = 'confirmed' AND end_at > now();
SELECT count(*) FROM auth_sessions;                 -- 0
SELECT count(*) FROM login_throttles;               -- 0
SELECT version_num FROM alembic_version;            -- 0012 (local stays 0008)
```

Then sign in on the deployed site with an existing account, check one booking's
times in Kuwait time, and try to double-book it (expect 409).

**Backups afterwards:** back up Neon before every migration and before the demo.
Neon Free's own point-in-time restore covers only the last 6 hours. Use `pg_dump`
**18** (a throwaway `postgres:18-alpine` container), never the local
container's `pg_dump` 16: it refuses a newer server (`aborting because of server
version mismatch ... server version: 18.7; pg_dump version: 16`, checked). If
Neon is ever upgraded, use that major version's image.

```powershell
$neon = Read-Host "Neon direct URL (postgresql://...?sslmode=verify-full&sslrootcert=system)"
docker run --rm -e NEON_URL=$neon -v "${HOME}\Documents:/backup" postgres:18-alpine sh -c 'pg_dump -Fc --no-owner --no-acl -d "$NEON_URL" -f /backup/mrb-neon-$(date +%Y%m%d-%H%M).dump'
Remove-Variable neon
```

The dump holds password hashes and booking descriptions: keep it out of the
repository, cloud drives and chat.

## 7. Brevo email: sender identity, link rewriting and delivery

`REGISTRATION_ENABLED` is `false` in `render.yaml` and by default in the code.
With it off, the registration endpoints answer 404 and the sign-up page is not
offered. Turn it on only after every check below passes, and only under an agreed
onboarding policy.

**Status (2026-12-13).**
* **Local test (outside production):** a real email through the Brevo API, then
  registration, password setup and sign-in on an isolated test database; reusing the
  link was refused. That test's API key was then revoked.
* **Production set-up (owner-reported):** a separate production key was created,
  Render's outbound IP ranges were authorised in Brevo, and the Brevo settings were saved
  and deployed to Render.
* **Production test (2026-12-13, owner-reported):** `REGISTRATION_ENABLED=true` was set
  only for a controlled test. A real registration email was delivered through the
  deployed Render service, and the owner's account was registered, its password set and
  signed in. Registration was then set back to `false` (`{"enabled":false}` observed).
* **Not tested in production:** reusing the link (it was refused in the local test).
* **Last observed state (2026-12-14; the current setting requires owner verification):** on
  (`{"enabled":true}`), left on temporarily by
  the owner's decision until the supervisor has evaluated Atrium. While it is on, anyone who
  reaches `/signup` can create an employee account; not having shared the address is not
  an access control. The onboarding policy is still open (`docs/ATRIUM_MASTER_ROADMAP.md`,
  D15).

**What the app sends.** One `POST https://api.brevo.com/v3/smtp/email` per email,
with header `api-key`. Brevo requires `htmlContent` when no template is used, so
each message has two parts:

* `textContent`: the existing wording, unchanged.
* `htmlContent`: the same words, every character HTML-escaped. Only `http(s)`
  URLs become links, and each link shows its full address.

The confirmation link is `https://<service>.onrender.com/register/complete#<token>`.
The token (signed, 30-minute expiry, single use) is only after `#`, so browsers
never send it to the server and it is never in the app's logs. The optional
`MAIL_REPLY_TO` is sent as Reply-To. Free plan: 300 emails per day, transactional
included.

**Sender rewriting (documented by Brevo).** "If you are sending from a free email
address or have not authenticated your domain, Brevo temporarily replaces your
sender address with a compliant one." For a gmail.com sender, transactional mail
goes out **From `<name>@<account-id>.t-sender-sib.com`**; the display name is kept.

* Verifying the Gmail address in Brevo only proves you own it. It is **not**
  domain authentication.
* Free-mail domains (gmail.com and similar) "cannot be authenticated". A domain
  can be authenticated only by whoever manages its DNS. A university Google
  Workspace address changes nothing unless the university's IT adds Brevo's DKIM,
  DMARC and verification records to the university domain.
* SPF/DKIM/DMARC: the visible From domain becomes Brevo's own, which Brevo signs,
  so mail is not rejected for spoofing gmail.com. But the sender looks unfamiliar,
  and Brevo warns that without your own authenticated domain, Microsoft-hosted
  mailboxes (common at universities) may mark it as spam or reject it.
* Brevo does not document what happens to replies when the sender is replaced.
  Set `MAIL_REPLY_TO` to the Gmail address if replies should reach it.

**Link rewriting (cannot be switched off on Free).** Brevo tracks clicks "by
default" through "link redirection", including for transactional mail sent by
API. There is no documented setting to turn it off on the Free plan. A Brevo
representative on its community forum said disabling is available "upon request
and to our Enterprise plans". So **assume Brevo may rewrite the verification link**
into its own redirect.

* Brevo does not document whether the `#token` part survives that redirect.
* This is not a new confidentiality exposure: Brevo, like Google with Gmail SMTP,
  already sees every email it sends.
* It is a **functional** risk: if the redirect drops or changes the part after
  `#`, the link no longer works.

**Mandatory test of the actual link.** Do this before enabling registration for
anyone else. In production on 2026-12-13, delivery and a real registration were verified
(Status above); opening the same link again was checked only in the local test.

1. Create the Brevo account, verify the sender address, and create an API key
   (stored only in Render's environment settings).
2. API-key IP protection (Settings → Security → Authorized IPs). The list is
   shared by all keys on the account, accepts single IPs and CIDR ranges, and
   adding any entry starts blocking every IP not on it. Brevo also authorises the
   first IPs that use a key (as /24s), then blocks all others after 30 days with
   no new IP. Choose one option:
   * **More secure:** authorise Render's outbound ranges for Frankfurt. Find them
     on the service page under **Connect → Outbound**; Render does not say
     whether this tab exists on Free. Add your laptop's IP too if you test from
     it. These ranges are shared by all Render customers in the region, so this
     limits misuse of a leaked key but does not replace keeping it secret.
   * **Simpler:** deactivate blocking for API keys. Then protection rests only
     on the key staying secret.
3. Choose where to test:
   * **(a) Preferred:** run the app locally with `MAIL_PROVIDER=brevo`,
     `BREVO_API_KEY` and `MAIL_FROM` set in your shell or `.env`, never committed.
     Public sign-up never opens.
   * **(b)** Set `REGISTRATION_ENABLED=true` on Render briefly, with
     `REGISTRATION_EMAIL_DOMAINS` restricting sign-up to the university domain,
     then switch it back off.
4. Register with the university address. In the email that arrives:
   * Note the arrival time, and whether it landed in the inbox or spam/junk.
   * Note the From address shown and the Reply-To.
   * Hover over (or copy) the link. It must be exactly
     `…/register/complete#<token>`, or a Brevo redirect.
   * **Click it.** The page must show **"Choose your password"**. "Link not
     found" means the `#token` was lost; "This link can't be used" means it was
     changed.
   * Finish registration and sign in.
   * Open the same link again: it must now show "This link can't be used".
5. Read the logs for `Registration email could not be sent (…)`. Only Brevo's
   status code and a cleaned reason are logged, never the address, link, Reply-To
   or key. A `MailApiError 400` names the invalid field.

**If the token is lost or modified, or the mail is not delivered to the university
inbox, Brevo Free is unsuitable for this registration flow.** Keep
`REGISTRATION_ENABLED=false`. The $0 alternatives (none chosen automatically):

* Create the demo accounts with the existing seed script (`python -m app.seed`,
  run from the laptop against Neon). It needs `DATABASE_URL` and `PGSSLROOTCERT`
  (section 4) and writes to production, so it needs its own reviewed procedure and
  approval first. It needs no email and adds no backdoor.
* Another HTTPS email API with a free tier, checked for the same sender and
  link-tracking behaviour.
* A free subdomain whose DNS you control, authenticated in Brevo. This improves
  deliverability but does not, by itself, turn off click tracking.

## 8. Warming up and the supervisor demonstration

* **5–10 minutes before**, open `https://<service>.onrender.com/` and sign in.
  The first visit after 15 idle minutes shows Render's loading page for up to
  about a minute; the app then says "The server is waking up…" while Neon resumes.
* Do **not** use uptime monitors or keep-alive scripts: they work around the free
  tier's sleeping and spend the 750-hour allowance.
* Have **two pre-verified test accounts** (Employee A and B). Keep their passwords
  only in a password manager, never in a file or in the repository.
* Fallback sequence if email is slow:
  1. Sign in as A.
  2. Book a slot, including one ending at midnight.
  3. Show it under My Bookings.
  4. Sign in as B in a private window and show A's booking (title and name only, no description).
  5. Have B try to book the same time (409).
  6. Have A cancel; the slot frees up on B's schedule after refresh or tab focus.
  7. Show registration up to "check your inbox", and explain the emailed link.
* No admin backdoor and no verification bypass exist, and none should be added.

## 9. Order of operations

**Status (2026-12-13).** Steps 1 to 13 are done (step 7 owner-verified). The list below
is the record of this release. For a later release, the owner runs the same kind of steps
in this order, and none may be skipped.

The infrastructure already exists:
* the Neon project (PostgreSQL 18.7, Frankfurt);
* **the Render service** (its address is on the service's page in the Render dashboard). It was
  created once; since 2026-12-13 it runs the `42fc1e7` application (steps 10 and 11). **Do not create
  another service or apply the Blueprint (`render.yaml`) again.** A second free service
  would also share the workspace's free hours (section 1).

1. **Done: release commit.** The release is on `feat/g15-calendar-sync` and pushed
   (the release commit `b04715d` and documentation commits after it).
2. **Done: pull request.** PR #1, `feat/g15-calendar-sync` into
   `deploy/render-neon-brevo`.
3. **Done: Neon branches** `backup-before-0012` and `rehearsal-0012` (section 5). Neither is
   deleted.
4. **Done: read-only preflight of `production`** (at 0004).
5. **Done: rehearsal of 0012 on `rehearsal-0012`** (2026-12-12: eight migrations
   committed in one transaction, `VERIFICATION: PASS`).
6. **Done: explicit approval** for the production migration, after review of the
   production helper's own read-only `status` and `preflight` output (section 5, step A).
7. **Done: Auto-Deploy confirmed off** on the live Render service (service Settings).
   The owner checked it in the Render dashboard on 2026-12-13 (owner-verified; no tool
   can read this setting).
   * `render.yaml` says `autoDeployTrigger: "off"`, but the live service's own setting
     is what counts, and the repository cannot show it.
   * With Auto-Deploy on, any merge into `deploy/render-neon-brevo` would deploy at
     once, before a migration or a check could run. So check the setting again before
     every future merge.
8. **Done: `production` migrated to 0012** (2026-12-12) with the reviewed helper
   (section 5, steps 1 to 5); `verify` passed. The Render service was kept suspended
   until the deployment in step 10, completed on 2026-12-12.
9. **Done: PR #1 merged** into `deploy/render-neon-brevo` (2026-12-12 13:47 UTC, merge
   `3a78688`). It was merged after step 8, while the service was still suspended,
   because this code fails on an older schema (section 5). There is nothing to merge
   again.
10. **Done: deployed** (`3a78688`, Render deployment record: success, 2026-12-12 13:55
    UTC). How it was done:
    * Environment variables were changed in Render → Environment with **Save only**,
      never *Save and deploy* or *Save, rebuild and deploy*, so that no save could start
      a build before the merge had been checked.
    * The service was then resumed and deployed by hand straight away (Manual Deploy,
      latest commit). Resuming could briefly start the old code on the new schema, which
      was untested (**VERIFY**), so the site was not to be used until the new deploy was
      live.
    * The planned fallback, had the deploy or step 11 failed, was to suspend the service
      again and stop.

    Later deploys:
    * 2026-12-13: Render deployed `6a13f73` (GitHub deployment record: success, 08:28
      UTC), the merge of PR #2. Compared with `3a78688` it changes only
      `.github/workflows/ci.yml`, so the application and its frontend build are the
      same. How that deploy was started is not recorded (owner to confirm).
    * 2026-12-13: `42fc1e7`, the merge of PR #3 (frontend and docs only; no migration),
      deployed by hand and checked (step 11). Its application is what production runs.
      After the Google settings were added on 2026-12-14, Render may have built `1b92120`
      instead, which differs only in the local sign-in helper; which commit it built is
      not recorded.

    Compared with the previously deployed commit `2e2b867`, this release added **no
    required variable**; `render.yaml` added only the optional `GOOGLE_*` keys, which
    stayed unset. The procedure was to read every value first and change only what the
    list below shows as wrong (usually only `ROOM_NAME`). These environment rules applied
    to this release and still hold:
    * `CORS_ORIGINS` and `APP_BASE_URL` must equal the service origin, with its suffix, exactly
      (section 2).
    * `ROOM_NAME` must be `Classroom`.
    * `REGISTRATION_ENABLED` stays `false`.
    * The `GOOGLE_*` settings stay unset (section 11).
    * `CLIENT_IP_HEADER` stays unset until section 3 is verified; never set
      `FORWARDED_ALLOW_IPS` or `TRUSTED_PROXIES`.
11. **Done: smoke tests** (quick checks that the main features work after a deploy). A
    green health check proves nothing about the schema (see "Health checks are not
    schema checks" below).

    **`42fc1e7` (2026-12-13):** health, database and registration-off observed; employee
    and administrator checks owner-reported; no booking created.

    **`6a13f73` (2026-12-13):**
    * Observed by a tool (GET only): the two health checks and
      `GET /api/v1/auth/registration` (`{"enabled":false}`) passed.
    * 09:33 to 09:35 UTC: all 12 checks of the owner's record sheet passed. They were run
      in a scripted, throwaway browser after the owner signed in by hand with an existing
      non-admin employee account (the tool read only its role: `employee`). Observed:
      * the Day view for today and the next day (one room, Classroom, "Capacity not
        listed");
      * one booking created (201, calendar sync `disabled`), listed under Upcoming,
        opened (200, `disabled`) and cancelled (200, then listed under Past & cancelled);
      * `/admin` showed the notice and sent no Admin API request;
      * `GET /api/v1/admin/rooms` answered 403 "Office Administrators only";
      * sign-out.

      No API answer was a 5xx.
    * They leave one **cancelled** test booking in production, kept in history by design.
    * They do not prove overlap prevention or safety under concurrent booking (the
      evidence for those is CI), any `calendar_sync` write or the 0011 column, or
      `admin_audit`.

    **Procedure: the checks, for this and every later deploy:**
    * `/api/v1/health/live` answers 200.
    * `/api/v1/health` reports `database: ok`. The first call after Neon has been
      idle can report `unavailable` while Neon resumes: repeat it once.
    * Sign in as an employee. If the person who will be the first Office Administrator
      signs in here, this also proves their password before step 12.
    * Open the schedule, book a free test slot, then cancel the booking.
    * Check that `/admin` shows the employee a notice and that the Admin API
      answers 403.

    The health check does not log why the database is `unavailable`. The reason
    appears in Render's log at the first request that needs the database: a
    sign-in then fails with 500.

    | Log message | Meaning |
    |---|---|
    | `root certificate file ... does not exist` | `PGSSLROOTCERT` is missing (section 4). |
    | `CERTIFICATE_VERIFY_FAILED` | `PGSSLROOTCERT` names the wrong file, or the URL's host is wrong (section 4). |
    | `relation "..." does not exist` or `column employees.role does not exist` (or another missing column) | The schema is not at 0012 (section 5). |
    | `connection is insecure (try using 'sslmode=require')` | `ssl=verify-full` did not reach the driver (section 4). The start-up `Database TLS:` line shows what it received. |

    Fix the setting; never weaken `ssl=verify-full`.
12. **Done 2026-12-13: first Office Administrator.**

    **Status (owner-reported):** the first designated employee account was promoted, and the
    `role.grant` audit row was verified. Meeting Room 10, Workspace 6 and Focus Room 4 were then created through
    Admin, with three `room.create` rows verified; Classroom is unchanged.

    **Procedure (section 12, P0 to P5):**
    * The owner chooses an existing employee and promotes them with the audited SQL.
    * Sign in as them, open Admin, and check that the rooms, bookings, utilisation and
      audit views load. The audit view must show exactly one entry: "Owner (operator
      tool)", role granted.
    * Do not create or edit anything just to test it: every admin action is audited
      permanently.
    * If no account is suitable, stop (section 12): the site works without an
      administrator.
13. **Done 2026-12-13: Brevo delivery verified** (section 7).

    **Status:** verified in a controlled window with `REGISTRATION_ENABLED=true`, then
    set back to `false`. On 2026-12-14 it was observed on again, left on temporarily by
    the owner's decision pending the supervisor's evaluation (section 7).

    **Procedure:** verify Brevo delivery (section 7); only then, with approval, set
    `REGISTRATION_ENABLED=true` and test a registration end to end.

Afterwards, optionally:
* enable `CLIENT_IP_HEADER` as in section 3;
* rehearse the demo once from a phone and from another network (section 8).

Google Calendar sync was switched on on 2026-12-14 after section 11 was worked through.

**Health checks are not schema checks.**
* `/api/v1/health/live` is liveness only. It answers 200 as soon as the process
  serves requests and never touches the database. Render's health check uses it.
* `/api/v1/health` adds one `SELECT 1`, waiting at most 2 s, and a one-word
  calendar sync state. It shows that the database can be reached, and nothing more.
* Neither reads `alembic_version` or any table, and the API does not check the
  revision at start-up. Both stay green on a database at 0004, or on one with no
  tables at all.
* So **neither proves that migration 0012 is installed**: only the real sign-in,
  booking and administrator tests of steps 11 and 12 do.
  * Signing in reads `employees.role` (0012).
  * `calendar_sync` (0009) with Google Calendar sync off, as in production: creating
    or cancelling a booking neither writes nor reads it (the answer says `disabled`
    without it). Only My Bookings, a booking's details and the Admin bookings list
    read it (`booking_id` and `state`). Rows are written only while sync is on. The
    0011 column `verify_absent_until` is used only by the sync worker, which does not
    run while sync is off, so no ordinary test reaches it: the helper's `verify`
    (section 5, owner-reported) is the evidence for it.
  * Admin reads `admin_audit` (0012).

## 10. Open findings kept for a business decision

* **LOW, booking horizon:** no advance-booking limit is configured
  (`MAX_ADVANCE_DAYS` unset), so a booking can be made years ahead. A booking in
  year 9999 is accepted, but the schedule shows dates only up to 2100, so such a
  booking would appear only under My Bookings. Nothing is changed until the policy
  is confirmed; then set `MAX_ADVANCE_DAYS`.
* **Unchanged, booking length:** the 8-hour technical maximum
  (`MAX_BOOKING_DURATION_HOURS`) stays; no policy length (`MAX_BOOKING_MINUTES`) is set.
* **LOW, timestamps:** a bare Unix timestamp is accepted for `start_at` / `end_at`
  and read as UTC. All booking rules still apply to it.

## 11. Google Calendar sync (design G1.5; optional, off by default)

> **About this heading.** "Optional, off by default" describes the application: sync runs
> only when all three `GOOGLE_*` settings are set, and `render.yaml` gives them no values.
> It does not describe production, whose status follows. The heading is kept as first
> written because the README links to it and code cites this section by its number.

**Status (2026-12-14): on in production.** This is the state observed on that date. It has
not been re-checked since, and this document records no sign-in after it: because the
refresh token expires seven days after each sign-in, whether sync still works
requires owner verification.
* Rehearsed on 2026-12-13 with a spare account and a throwaway calendar: R0–R8 passed,
  including restoring hand-deleted events and reconnecting after revoked access (evidence
  outside Git, in `atrium-rehearsal-evidence`).
* Production uses its own Google Cloud project and Desktop OAuth client, and one
  dedicated shared calendar. The permanent ownership arrangement for the Google Cloud
  project, OAuth client and shared calendar remains unresolved and awaits the
  supervisor's decision (D17).
* The OAuth app is **External, in Testing**, so the refresh token expires **seven days**
  after each sign-in. Reconnect before then (below). Personal mode is not being pursued.
* Render has the client JSON as a Secret File and all three `GOOGLE_*` settings. The worker
  starts and `/api/v1/health` reports `calendar_sync: ok`. The owner checked by hand that
  a booking appeared in the calendar and was removed after cancellation; this is a manual
  check, not automated coverage.
* Bookings made before 2026-12-14 were not backfilled (roadmap D8).
* Time zones: Atrium writes events in `Asia/Kuwait`; the calendar's own time zone is
  `Asia/Riyadh`. Both are UTC+3 without daylight saving, so times agree. Change neither
  without a decision.

Off unless all three `GOOGLE_*` variables are set (section 2). The deployment target
for this branch is schema revision **0012** on Neon: 0009 adds `calendar_sync`, which
the code needs whether or not sync is on (booking answers read the sync state),
0010 gives the rooms their corporate names (docs/REFERENCE.md, "Migration 0010"), 0011 the
verification window (F3) and 0012 the Office Administrator role (section 12). After
0010, `ROOM_NAME` must be `Classroom` (section 2).

**Before turning it on (each needs the owner's approval; done for production on 2026-12-14):**

1. **OAuth app type.** If the central calendar account belongs to a Google Workspace
   organisation, use an **Internal** OAuth app: no Google verification and no
   7-day token expiry. Otherwise an **External** app must be **In production**: in
   "Testing", refresh tokens expire after 7 days and every booking's sync would
   then fail until someone reconnects. The scope `calendar.events.owned` is a
   sensitive scope, so an unverified External app shows Google's "unverified app"
   warning at the one-time sign-in.
2. **Refresh token.** Run `scripts/google_connect.py` locally (never on Render), sign
   in once with the central account, and paste the token into Render's dashboard
   as `GOOGLE_OAUTH_REFRESH_TOKEN`. It is never committed or logged.
3. **Client file.** Upload the OAuth client JSON as a Render **Secret File** and set
   `GOOGLE_OAUTH_CLIENT_FILE=/etc/secrets/<its name>`. The app refuses a client file
   inside the repository; `/etc/secrets` is outside it.
4. **Rehearse on a throwaway calendar first** (create, cancel, retry, an event
   deleted by hand), then switch `GOOGLE_CALENDAR_ID` to the real one. With
   `GOOGLE_CALENDAR_RESTORE_DELETED=true` on the throwaway calendar only, delete an
   upcoming event by hand and check that it comes back with the same event id within
   `GOOGLE_CALENDAR_CHECK_MINUTES` (plus a worker round). Seen against Google in the
   2026-12-13 rehearsal (R6, R6b).

**How it behaves on Render Free and Neon Free:**

* Every API process runs one background worker that polls the database about every
  15 s (one index scan, design F1). While the Render instance is awake this keeps
  Neon awake too; Neon can suspend only once Render has spun down after its idle
  period.
* While the instance sleeps, nothing is retried: pending work waits for the next
  request to wake the service, then the worker finds it at once. A booking is
  always saved first; its `calendar_sync` shows `pending` until then.
* On shutdown the worker stops and in-flight attempts are given time to finish. An
  attempt cut off by the platform is taken up again once its 180 s lease expires;
  nothing is lost, it is only delayed.
* `/api/v1/health/live` is unchanged (no database access, so Neon can sleep).
* **Events deleted by hand (F2).** Once a minute the worker checks up to 5 upcoming,
  synced events that were not checked in the last `GOOGLE_CALENDAR_CHECK_MINUTES`
  (one Google read each). A deleted event is queued again: with
  `GOOGLE_CALENDAR_RESTORE_DELETED=true` it is restored under its own id; with the
  default `false` the attempt fails for good, the booking shows "Google Calendar not
  updated" and health reports `degraded`, so an operator sees it. An event whose id
  Google no longer knows at all is simply created again.
* **An uncertain create (F3).** When a create was sent but no answer came back (or
  the process doing it stopped), Google may still commit that event later. If the
  booking is then cancelled, the deletion is checked again, about 2 minutes later and
  at the end of `GOOGLE_CALENDAR_VERIFY_MINUTES`, and a late event is deleted. Google
  documents no maximum delay, so this is a heuristic that narrows the gap, not a
  guarantee that no stray event can remain.
* `/api/v1/health` adds one word, `calendar_sync`: `off` (not configured), `ok`, or
  `degraded` (the worker is not running or has not completed a round for 2 minutes,
  a round or backlog count failed, a booking's sync failed for good, or due work has
  waited over 15 minutes). It is computed from what the worker last measured, so the
  endpoint does no extra database work, and it is per instance. Nothing else is public:
  no counts, booking ids, titles, people, errors or tokens.
* Detail for operators, never public:
  * Render's log, every 5 minutes: `Google Calendar sync: ok pending=0 failed=0
    oldest_due=0s last_success=40s` (counts and ages only).
  * `scripts/calendar_sync_status.py` (read-only) and `scripts/calendar_sync_retry.py`
    (dry run unless `--apply`). Both refuse anything but a database on the machine they
    run on, so they **cannot be used against Neon in this version**; a production path
    needs the owner's approval first.
  * An expired refresh token still shows as `invalid_grant` warnings in the log, and
    then as `degraded` once a sync fails for good.
* The backlog is counted by the worker once a minute between its rounds. With sync on,
  the worker polls the database every ~15 s anyway, so Neon does not sleep while sync
  is enabled; with sync off there is no worker and no count.

**Creating or renewing the production token** (owner; about every seven days while the
OAuth app is in Testing, and whenever access is revoked or `invalid_grant` appears in
the log):
1. Use the local production workspace, never the rehearsal one: a detached worktree
   (the owner's is named `atrium-gcal-prod`) with its own `backend\.venv` and a `.env` holding only
   `OFFICE_TIMEZONE`, `ROOM_NAME`, `SLOT_MINUTES` and a placeholder `DATABASE_URL` that
   points nowhere. Start no backend there.
2. Keep the Desktop client JSON outside every repository and synced folder.
3. In your own PowerShell window, with no `GOOGLE_*` variable set, run
   `scripts/google_connect.py --account <account> --calendar-id <ID> --client-file <path>`,
   sign in, and type `yes` only if the account is right. The token goes into that
   workspace's `.env` and is never printed.
4. Copy the new token into Render's `GOOGLE_OAUTH_REFRESH_TOKEN` by hand (never into chat
   or a file) and redeploy. Check that health reports `calendar_sync: ok`.
5. Bookings still `pending` are retried automatically. A booking whose sync `failed` can
   be retried only by **its own booker**: they open it (My Bookings or the schedule) and
   press **Try again** in its details. The API allows
   `POST /api/v1/bookings/{id}/calendar-sync` only for the signed-in employee's own
   booking; anyone else, Office Administrators included, gets `404`. Bookers see the
   failure themselves (a "Google Calendar not updated" marker in My Bookings). Health and
   the log show only counts; `GET /api/v1/admin/bookings` returns each booking's
   `calendar_sync`, but the Admin tab neither displays it nor offers a retry. There is
   no in-app retry for other people's bookings (roadmap D9), and the bulk
   `scripts/calendar_sync_retry.py --all-failed` is local-only in this version.
6. Delete the workspace's `.env` and the local client file, or keep the client file
   offline. Do not revoke the token now in Render.

## 12. Office Administrators (migration 0012)

Two roles: **Employee** (everyone, the default) and **Office Administrator**. An
administrator gets an **Admin** tab: every booking of every employee, cancelling a
booking on someone's behalf with a reason (the booker sees "Cancelled by the
office" and the reason), creating and editing rooms (name, capacity, description,
amenities), deactivating and reactivating rooms (existing bookings are kept), room
utilisation over office hours, and the audit trail. The booking rules (office
hours, working days, limits) stay environment variables (section 2); the Admin API
shows them read-only (`GET /api/v1/admin/policies`).

* **The server decides.** Every `/api/v1/admin/...` request is checked against the
  role stored in the database, at each request: signed out gets 401, an employee 403.
  A revoked role ends at the next request; nothing is cached in the session.
* **No way in from the app.** Registration always creates an employee; no request
  body anywhere accepts a role; there is no bootstrap route, default account,
  default password or environment variable that makes an administrator.
* **Audit trail.** Every change writes one `admin_audit` row (who, what, which
  room/booking/employee, when, the reason and the changed values) in the same
  transaction as the change. The table is append-only: a trigger refuses UPDATE and
  DELETE.

**Making someone an administrator.** There is no bootstrap account, so the first
administrator, like every later one, is an existing employee whom the owner promotes. That
person already has an account, knows its password (there is no password reset), and has
signed in at least once as an ordinary employee.

* *Local or disposable databases:* `scripts/admin_role.py` (dry run unless `--apply`;
  refuses anything but a database on this machine, and port 5432):

  ```powershell
  cd backend
  .venv\Scripts\python scripts\admin_role.py grant  --email person@example.com --reason "Office manager"
  .venv\Scripts\python scripts\admin_role.py grant  --email person@example.com --reason "Office manager" --apply
  .venv\Scripts\python scripts\admin_role.py revoke --email person@example.com --reason "Left the role" --apply
  ```

* *Neon (production): the owner runs P0 to P5, after approval, at section 9, step 12.*
  Status: done for the first administrator on 2026-12-13 (section 9, step 12). The same
  steps apply to every later administrator.

**P0. Choose the account (no SQL).** One named, real person who will act as Office
Administrator, with an active account and a password that only they know. Never a demo,
test or shared account, nor one nobody signs in to. Ask them to sign in to the live site
once as an ordinary employee first (section 9, step 11's sign-in can be theirs): that proves
the password before the role is granted.

Rules for P1 to P4:

* In the Neon SQL editor, check before every block that the branch is **`production`** and
  the database `neondb`: the same SQL would also run on the backup and rehearsal branches.
* Replace `person@example.com` (in P2, P3, P4 and the revoke) and the reason (in P3 and
  the revoke, 3 to 300 characters); change nothing else. Run each statement whole, never a
  highlighted part of it.
* Check the reason's length yourself before running P3 or the revoke. On this SQL path the
  database checks only two things:
  * `ck_admin_audit_reason_length` allows a reason that is NULL or at most 300 characters,
    and refuses a longer one;
  * `ck_admin_audit_actor_present` requires a non-NULL reason when `actor_id` is NULL, as
    it is in P3 and the revoke (the owner's SQL names no actor).

  Neither sets a minimum length, so the database accepts an empty string (`''`) and a
  reason of one or two characters, and the audit row is then kept permanently. The
  3-character minimum is enforced only by `scripts/admin_role.py`, which cannot reach
  Neon.
* P1 and P4 each hold more than one `SELECT`. If the editor does not show a result for
  every statement, run and check them one at a time.
* Whether the grant worked is decided by P4's results, not by the editor's message after
  P3: the editor may word or show that message differently from the `INSERT 0 1` written
  here.
* Never use `SELECT *`, never select `password_hash`, and take no screenshots or exports.
  Do not paste results anywhere; report only whether each check matched.
* The reason is kept permanently, in an append-only table: describe the role, never the
  person. Neon's query history keeps the email and the reason; do not run these queries
  through Neon's AI assistant.

```sql
-- P1. Read-only context. Run and check each SELECT. For the FIRST administrator expect:
-- 0012; exactly one role row, employee | 6, and no admin row; audit_rows = 0.
-- (For a later administrator: 0012 and the current counts.) Otherwise stop.
SELECT version_num FROM alembic_version;
SELECT role, count(*) FROM employees GROUP BY role;
SELECT count(*) AS audit_rows FROM admin_audit;
```

```sql
-- P2. Identify the account (read-only). Expect exactly one row: the expected name,
-- role = employee, is_active = true, has_password = true. Otherwise stop (see below).
-- has_password only tells whether a password is set: the hash itself is never selected.
SELECT id, full_name, role, is_active, password_hash IS NOT NULL AS has_password
FROM employees
WHERE email = lower('person@example.com');
```

**P3. Grant.** One statement, so the role change and its audit row are written together or
not at all. The append-only trigger on `admin_audit` writes nothing itself: the audit row is
the `INSERT` in this statement, with no actor (`actor_id` NULL, which the table allows only
for a role change with a reason), shown in Admin as "Owner (operator tool)".

```sql
-- P3. Grant. Expect "INSERT 0 1"; "INSERT 0 0" means nothing matched and nothing changed.
-- Whatever the editor shows, P4 decides the outcome.
WITH changed AS (
  UPDATE employees SET role = 'admin', updated_at = now()
  WHERE email = lower('person@example.com') AND role = 'employee' AND is_active
  RETURNING id
)
INSERT INTO admin_audit (actor_id, action, target_type, target_id, reason, detail)
SELECT NULL, 'role.grant', 'employee', id, 'First Office Administrator for the pilot',
       jsonb_build_object('role', jsonb_build_object('from', 'employee', 'to', 'admin'),
                          'by', 'Neon SQL editor')
FROM changed;
```

```sql
-- P4. Verify (read-only); these results decide whether the grant succeeded. Run and
-- check each SELECT. Expect "admin" one more and "employee" one fewer than in P1 (for the
-- first administrator: admin | 1 and employee | 5), and one new audit row: role.grant,
-- by_operator = true, your reason,
-- detail {"by": "Neon SQL editor", "role": {"to": "admin", "from": "employee"}},
-- right_account = true. For the first administrator it is the only audit row.
SELECT role, count(*) FROM employees GROUP BY role;
SELECT action, actor_id IS NULL AS by_operator, reason, detail, created_at,
       target_id = (SELECT id FROM employees WHERE email = lower('person@example.com'))
         AS right_account
FROM admin_audit
ORDER BY created_at;
```

**P5. Verify in the application.** The role is read on every request, so the person only
reloads the page; no new sign-in is needed. The **Admin** tab appears and
`GET /api/v1/auth/me` returns `"role": "admin"`. All bookings, Rooms, Utilisation and
Audit trail load (policies are API-only: `GET /api/v1/admin/policies`); Audit shows the grant from P3. Do not create or edit anything just to test it.
Another employee still sees the notice on `/admin`, and the Admin API answers 403.

**If P3 is interrupted or fails:**

| What you see | Meaning | Action |
|---|---|---|
| `INSERT 0 1` | Probably done: the role and its audit row | P4 (which decides), then P5 |
| `INSERT 0 0` | Nothing matched (wrong email, already an admin, or deactivated); nothing changed | Run P2 again and find out why. Never loosen the `WHERE` |
| An error (for example, a reason longer than 300 characters) | Rolled back; nothing changed | Correct the email or the reason, then run P3 again |
| `INSERT 0 1`, but the reason was shorter than 3 characters or empty | Done, with that reason: the database does not refuse a short reason (see the rules above), and the audit row cannot be edited or deleted | Do not try to correct the audit row: the trigger refuses. No procedure for this case has been reviewed, so do not improvise one |
| Connection lost, tab closed, no result shown, or an unclear message | Unknown | Do not guess: run P4. One more admin and the grant row: done. Otherwise nothing changed: run P3 again. Never only one of the two, because it is one statement. A repeated P3 is safe: on an account that is already an admin it gives `INSERT 0 0` |
| The wrong person was promoted | | Revoke them (below, with the reason "Granted in error"), then grant the right account. Never delete or edit audit rows: the trigger refuses, and the record of the mistake is wanted |
| It was run on the wrong branch | `production` is unchanged | Run P1 to P4 on `production`. On the other branch, run the revoke there: the backup branch `backup-before-0012` must not keep the change; on `rehearsal-0012` it may stay |

**If no account is suitable**, stop. Never insert an employee or a password hash by hand,
promote a demo or shared account, enable registration before Brevo is verified and the
onboarding policy is decided (section 7), or reset a password with an unreviewed script. The site works without
an administrator; only the Admin tab goes unused. Then choose one of two ways:
* Wait until registration is opened under that policy: the person registers through the
  app as an ordinary employee with their own password, and then P0 to P5 follow.
* Have a separate owner-run procedure for creating an account or resetting a password
  written and reviewed first, like the migration helper.

To revoke (expect "INSERT 0 1" again; it also works for a deactivated account):

```sql
WITH changed AS (
  UPDATE employees SET role = 'employee', updated_at = now()
  WHERE email = lower('person@example.com') AND role = 'admin'
  RETURNING id
)
INSERT INTO admin_audit (actor_id, action, target_type, target_id, reason, detail)
SELECT NULL, 'role.revoke', 'employee', id, 'No longer the office manager',
       jsonb_build_object('role', jsonb_build_object('from', 'admin', 'to', 'employee'),
                          'by', 'Neon SQL editor')
FROM changed;
```

These five SQL blocks (P1, P2, P3, P4 and the revoke) are run, verbatim, by
`backend/tests/test_admin_provisioning_sql.py` against the disposable test database (never
against Neon).

**Deactivating an administrator's account** (`is_active = false`, the existing
procedure) also ends their admin access at once: inactive accounts are signed out.

## 13. Routine operations checklist

A summary of the recurring checks for the production service. Each row points to the
procedure; follow that, not this table. **Owner** is the project owner, who holds the
Render, Neon and Google accounts and runs every step that touches them. **Office
Administrator** means work done in Atrium's Admin tab.

| When | What | Who | Procedure |
|---|---|---|---|
| About every seven days, before the Google refresh token expires (while the OAuth app is External and in Testing), and whenever `invalid_grant` appears in the log | Renew the Google token, then check that `/api/v1/health` reports `calendar_sync: ok` | Owner | Section 11, "Creating or renewing the production token" |
| After a renewal or a sync outage | Bookings whose sync failed: each booker presses **Try again** in their booking's details. Only the booking's own booker can retry it; Office Administrators and other employees cannot | Each booker | Section 11, step 5; `docs/REFERENCE.md`, "When sync fails" |
| Before a demonstration, and when something looks wrong | `/api/v1/health/live` answers 200; `/api/v1/health` reports `database: ok` (repeat once if Neon was idle) and `calendar_sync: ok`. Health checks are not schema checks | Owner | Section 9, step 11 and "Health checks are not schema checks"; section 8 |
| Every 5 minutes, in Render's log, when investigating | The counts line `Google Calendar sync: ok pending=… failed=…` | Owner | Section 11 |
| Before every merge into `deploy/render-neon-brevo` | Auto-Deploy is still off on the live service | Owner | Section 9, step 7 |
| After every deploy | Smoke tests | Owner | Section 9, step 11 |
| Whenever the onboarding decision changes | `GET /api/v1/auth/registration` matches the decided state (last observed on, temporarily, on 2026-12-14; the current setting requires owner verification) | Owner | Section 7; roadmap D15 |
| When room details change | Rooms, capacities and amenities are kept current through Admin → Rooms (audited) | Office Administrator | Section 12; roadmap D1 |

**Backups and recovery.** No scheduled backup of the production database is recorded in
this repository. The recovery options on record are Neon Free's point-in-time restore
window (6 hours, as sourced in section 1 on 2026-12-02; check the current value in Neon)
and the pre-migration branch `backup-before-0012`, which is at revision 0004 and predates
everything written since (section 5). Restoring or resetting `production` loses later
writes and can change its timeline ID, after which the migration helper must be reviewed
again (section 5): do it only after a decision. Regular backups and a tested restore
are an open task for the owner. The self-managed guidance in `docs/REFERENCE.md`
("Backups and recovery") describes what such a procedure should cover.
