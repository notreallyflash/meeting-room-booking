# Hosted deployment: Render Free + Neon Free + Brevo Free ($0/month)

```
Browser ──HTTPS──> Render web service (Docker, one instance)
                     ├── React production build   (/, /login, /signup, /bookings, /register/complete, /assets/*)
                     ├── FastAPI                  (/api/v1/*)
                     ├──TLS (verify-full)──> Neon PostgreSQL 18.7 (direct endpoint, Frankfurt)
                     └──HTTPS──────────────> Brevo transactional email API
```

One public origin (`https://<service>.onrender.com`), so the session cookie stays
first-party: `HttpOnly; Secure; SameSite=Lax`, with no CORS needed by the browser.

**PostgreSQL versions.** The application supports PostgreSQL 16 and newer:

| Database | Version |
|---|---|
| Local development (`docker-compose.yml`, `postgres:16-alpine`) | PostgreSQL 16 |
| Hosted (Neon, Frankfurt) | PostgreSQL 18.7 |

PostgreSQL 18.7 was verified locally before anything was migrated, in a
throwaway container: the whole Alembic chain (upgrade, downgrade to empty,
upgrade again) and `alembic check`; every table, index, foreign key, check
constraint, the booking exclusion constraint and the trigger; the full backend
test suite (788 passed), including the 49 overlap and constraint tests; the
Docker image's sign-in and booking flow; and `ssl=verify-full` connections
(section 4). The schema needs no extension on either version. Use client tools
(`pg_dump`, `psql`) of at least the server's major version: section 6.

**Status (2026-12-02).** The Render service is deployed at
**`https://meeting-room-booking-zzjb.onrender.com`**. Render appended `-zzjb` to
the service name, so wherever this document says `https://<service>.onrender.com`,
use that exact address. Read-only checks of the public site from outside showed:
* `/api/v1/health/live` answers 200;
* the security headers (HSTS, CSP) are present, and `/openapi.json` is 404;
* registration is off;
* `CORS_ORIGINS` accepts the `-zzjb` origin and refuses the address without it;
* `/api/v1/health` and sign-in first answered **500**. That is the behaviour of
  a `DATABASE_URL` that does not start with `postgresql+asyncpg://` (section 4),
  which the API now refuses at start-up.
* After the URL was changed, `/api/v1/health` reported `database: unavailable`,
  and Render logged `connection is insecure (try using 'sslmode=require')`.
  That is the behaviour of a URL whose `ssl=verify-full` does not reach the
  driver (section 4), which the API now also refuses at start-up.

Neon and Brevo have not been tested from this repository. Every step marked
**VERIFY** must be checked on the real services before the supervisor is given
the address.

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
| Neon Free: 1 GB storage per project, 100 CU-hours per project per month, 6 h point-in-time restore window. | Plenty for this app. Keep your own backups (section 6). |

## 2. Environment variables for Render (names only)

Set in Render's dashboard (or prompted by `render.yaml`). **Never** commit values.

| Name | Value / source |
|---|---|
| `DATABASE_URL` | Neon **direct** endpoint, converted (section 4), ending in `?ssl=verify-full`. Secret. |
| `PGSSLROOTCERT` | `/etc/ssl/certs/ca-certificates.crt` (the image's CA bundle). **Required**: without it no database connection can be made (section 4). Not a secret; already in `render.yaml`. |
| `CORS_ORIGINS` | The address Render shows on the service page, exactly, with no trailing slash: `https://meeting-room-booking-zzjb.onrender.com` (note the `-zzjb` suffix Render added). |
| `APP_BASE_URL` | The same origin, character for character. It becomes the start of every verification link. If it is wrong, links point to a site that does not exist, or the API refuses to start once registration is on. |
| `SESSION_COOKIE_SECURE` | `true` |
| `API_DOCS_ENABLED` | `false` |
| `HSTS_SECONDS` | `31536000` |
| `LOGIN_THROTTLE_HASH_SECRET` | `generateValue` in render.yaml (new random value, never the local one). |
| `REGISTRATION_TOKEN_SECRET` | `generateValue` in render.yaml (different random value). |
| `LOGIN_HASH_CONCURRENCY` | `2` (512 MB instance; one Argon2 check measured 3.0–3.5 s at 0.1 CPU). |
| `LOGIN_HASH_QUEUE` | `8`, so a burst of sign-ins fails fast with 503 and a retry hint instead of queueing for about 50 s. |
| `REGISTRATION_ENABLED` | `false` until Brevo delivery is verified (section 7), then `true`. |
| `MAIL_PROVIDER` | `brevo` |
| `BREVO_API_KEY` | From Brevo. Secret. |
| `MAIL_FROM` | `Meeting Room Booking <verified-sender@...>` (section 7). |
| `MAIL_REPLY_TO` | Optional. One bare address that replies go to, sent as Reply-To. Useful because Brevo replaces a Gmail sender address (section 7). Leave unset for no Reply-To. |
| `ROOM_NAME`, `OFFICE_TIMEZONE`, `SLOT_MINUTES` | `HQ Meeting Room`, `Asia/Kuwait`, `30` |
| `FORWARDED_ALLOW_IPS` | Leave unset at first. Uvicorn's default, `127.0.0.1,::1`, trusts no remote proxy. See section 3. |
| `TRUSTED_PROXIES` | Leave unset (empty). |
| Optional booking policy | `OFFICE_OPEN`, `OFFICE_CLOSE`, `WORKING_DAYS`, `MAX_BOOKING_MINUTES`, `MAX_ADVANCE_DAYS`: only once approved. |

`FRONTEND_DIST_DIR` and `PORT` are set by the Dockerfile. Do not set
`TEST_DATABASE_URL` on Render.

## 3. Proxy headers and client IPs (**VERIFY** after the first deploy, before the supervisor gets access)

**What the image does now.** Uvicorn runs with `--proxy-headers` but trusts
forwarded headers only from `FORWARDED_ALLOW_IPS`. Left unset, that is uvicorn's
default `127.0.0.1,::1`, which trusts no remote proxy. The app's own
`TRUSTED_PROXIES` is empty. Nothing reads `True-Client-IP` or `CF-Connecting-IP`.
This stays until the checks below have been done on the real service.

**Why it matters.** Sign-in and registration throttling count per source IP.
Behind Render, the TCP peer is Render's proxy. Until the client IP is recovered
correctly, every visitor shares one bucket (or a few, one per proxy node): 50
failed sign-ins or 10 registration requests from *anyone* within 15 minutes would
make *everyone* wait. Per-account limits are unaffected. Fix this before the
supervisor is given access.

**What is known.** Render documents none of its forwarded headers and no proxy
address range; its edge uses Cloudflare. The only statements are on Render's
feedback board, not in the docs: Render's CEO (2021) says the first
`X-Forwarded-For` entry is set to the real client, while a later user report says
Render only appends to whatever the client sent. Uvicorn picks the **right-most**
entry that is not a trusted proxy. That is spoof-proof only if the proxy we trust
appends the real client's address. `FORWARDED_ALLOW_IPS=*` would make uvicorn
take the **left-most** entry, which a client can forge, so it must never be used.

**Post-deployment checks, in order:**

1. **Find the peer address.** Open the site, then read Render's **Logs**. Uvicorn's
   access lines begin with the address it saw, e.g.
   `10.x.y.z:port - "GET /api/v1/auth/me HTTP/1.1" 401`. Note the addresses over a
   few requests and a few minutes, and whether they all fall in one private range.
2. **Find your own public IP** (your router's status page, or any "what is my IP"
   page), and compare it with the `clientIP` Render records for your request in its
   request logs.
3. **Narrow the trust**, only if step 1 shows a stable private range (for example
   `10.0.0.0/8`): set `FORWARDED_ALLOW_IPS` to that CIDR, never `*`, and redeploy.
   Check the value carefully: uvicorn silently ignores a malformed entry (it is
   treated as a non-matching literal), which would leave trust off without
   warning. Free web services cannot *receive* private-network traffic, so only
   Render's proxy connects from that range.
4. **Confirm the real IP is recovered.** The access log must now show *your*
   public IP from step 2.
   * If it shows a Cloudflare address instead, the right-most entry is not the
     client. **Stop and revert `FORWARDED_ALLOW_IPS`.** The remedy then needs a
     code change: read one specific header that Render's proxy sets and
     overwrites. That should be done only after step 5 proves clients cannot
     forge it.
5. **Spoofing tests.** Send each forged header and confirm the log still shows
   your real IP, never the forged one:
   ```
   curl -H "X-Forwarded-For: 203.0.113.77"            https://<service>.onrender.com/api/v1/health/live
   curl -H "X-Forwarded-For: 203.0.113.77, 198.51.100.9" https://<service>.onrender.com/api/v1/health/live
   curl -H "True-Client-IP: 203.0.113.77"             https://<service>.onrender.com/api/v1/health/live
   curl -H "CF-Connecting-IP: 203.0.113.77"           https://<service>.onrender.com/api/v1/health/live
   ```
6. **Throttling isolation.** Make 3 wrong sign-ins from a phone on mobile data
   (a different IP), then sign in correctly from the laptop. The laptop must not
   be throttled. Per-account limits still apply to both.
7. Leave `TRUSTED_PROXIES` empty: once trust is set, uvicorn has already replaced
   the peer address with the client's.

If any check fails, keep the current default (shared bucket: safe, only coarser
throttling) and report it rather than widening trust.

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
    `C:\Users\HP\meeting-room-booking\backend\.venv\Lib\site-packages\certifi\cacert.pem`.
    Section 5 sets it for you. Without it the error names
    `C:\Users\<you>\.postgresql\root.crt`.

  Both were checked locally against PostgreSQL 18.7 with TLS required: the
  connection succeeds through a bundle containing the server's CA, and is refused
  for a certificate from an unknown CA and for a host name not in the certificate.
  That Neon's certificate chains to a root in these bundles is confirmed by the
  first real connection (`/api/v1/health` reporting `database: ok`, or
  `alembic current` in section 5).
* The Neon project uses **PostgreSQL 18.7** (local development uses 16; both are
  supported, see the versions note at the top). The exclusion constraint uses
  core PostgreSQL only (GiST on `tstzrange`): no extension such as `btree_gist`
  is needed.
* Timestamps are `timestamptz` and stored in UTC; nothing depends on the server's
  time zone.

## 5. Creating the schema on Neon (do this only after approval)

From the laptop, in PowerShell, in `backend/`. The URL is typed at a prompt, not
saved in a file or in shell history:

```powershell
# Trusted CAs for ?ssl=verify-full (section 4): the certifi bundle of this venv.
$env:PGSSLROOTCERT = (.venv\Scripts\python -c "import certifi; print(certifi.where())")
Test-Path $env:PGSSLROOTCERT         # expect: True
$env:DATABASE_URL = Read-Host "Neon direct URL (postgresql+asyncpg://...?ssl=verify-full)"
.venv\Scripts\alembic current        # first: proves TLS verification works (expect no revision yet)
.venv\Scripts\alembic upgrade head
.venv\Scripts\alembic current        # expect: 0004 (head)
Remove-Item Env:DATABASE_URL, Env:PGSSLROOTCERT
```

The certifi path resolves to
`C:\Users\HP\meeting-room-booking\backend\.venv\Lib\site-packages\certifi\cacert.pem`.
If the first `alembic current` fails with `CERTIFICATE_VERIFY_FAILED` or a
`root.crt` error, stop: do not work around it by changing `ssl=verify-full`.

This creates `employees`, `auth_sessions`, `bookings` (with the exclusion
constraint), `login_throttles` and `alembic_version`, so the migration history is
preserved.

## 6. Copying existing demo data (optional; only after approval)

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
SELECT version_num FROM alembic_version;            -- the same head as locally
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

## 7. Brevo email: sender identity, link rewriting and delivery (**blocker: registration stays off until verified**)

`REGISTRATION_ENABLED` is `false` in `render.yaml` and by default in the code.
With it off, the registration endpoints answer 404 and the sign-up page is not
offered. Turn it on only after every check below passes.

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
anyone else.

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
  run from the laptop against Neon). Set `PGSSLROOTCERT` and `DATABASE_URL`
  exactly as in section 5 first. It needs no email and adds no backdoor.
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

1. Review this branch, commit it, then push it (with your approval).
2. Neon project: created with PostgreSQL 18.7 in Neon's Frankfurt region (matching Render's `region: frankfurt`) and verified compatible (versions note at the top). Copy its **direct** URL.
3. Back up the local database, then run Alembic against Neon (section 5) and optionally copy data (section 6).
4. Create the Render service from `render.yaml` (Blueprint) or by hand with the same settings. The region (Frankfurt) cannot be changed later, and auto-deploy is off (`autoDeployTrigger: "off"`), so each deploy is started by hand.
5. After the first deploy:
   * set `CORS_ORIGINS`/`APP_BASE_URL` to the assigned origin, copied from the service page (it may carry a suffix such as `-zzjb`);
   * verify proxy IPs (section 3);
   * check `/api/v1/health/live` and `/api/v1/health` (`database: ok`). The health check does not log why the database is `unavailable`; the reason appears in Render's log at the first request that needs the database (a sign-in then fails with 500). `root certificate file ... does not exist` means `PGSSLROOTCERT` is missing, `CERTIFICATE_VERIFY_FAILED` that it names the wrong file or the URL's host is wrong (section 4). `relation "employees" does not exist` means the schema was not created (section 5). `connection is insecure (try using 'sslmode=require')` means `ssl=verify-full` did not reach the driver (section 4); the start-up `Database TLS:` line shows what it received. The database check waits at most 2 s, so the first call after Neon has been idle can report `unavailable` while Neon resumes: repeat it once. Fix the setting; never weaken `ssl=verify-full`.
6. Set up Brevo and run the delivery test (section 7), then decide on `REGISTRATION_ENABLED`.
7. Rehearse the demo once from a phone and from another network.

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
