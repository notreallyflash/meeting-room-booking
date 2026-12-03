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
| `CLIENT_IP_HEADER` | Leave unset until the checks in section 3 pass, then `cf-connecting-ip` (the only accepted value). |
| `FORWARDED_ALLOW_IPS` | Leave unset. Uvicorn's default, `127.0.0.1,::1`, trusts no remote proxy. Never `*`. See section 3. |
| `TRUSTED_PROXIES` | Leave unset (empty). It cannot be combined with `CLIENT_IP_HEADER`. |
| Optional booking policy | `OFFICE_OPEN`, `OFFICE_CLOSE`, `WORKING_DAYS`, `MAX_BOOKING_MINUTES`, `MAX_ADVANCE_DAYS`: only once approved. |

`FRONTEND_DIST_DIR` and `PORT` are set by the Dockerfile. Do not set
`TEST_DATABASE_URL` on Render.

## 3. Proxy headers and client IPs (**VERIFY** before the supervisor gets access)

**Why it matters.** Sign-in and registration throttling count per source IP, as
well as per email address. Behind Render, the TCP peer the app sees is Render's
internal proxy (a private `10.x` address), not the visitor. With the defaults,
every visitor therefore shares one IP bucket (or a few, one per proxy node): 50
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
  An address seen in the logs (such as the health checker's `10.231.27.132`) is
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
   $site = 'https://meeting-room-booking-zzjb.onrender.com'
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
The app is back to the shared peer bucket: safe, only coarser. No database change
is involved; throttle counters expire within 15 minutes. To roll back the code
itself, redeploy the previous commit by hand in Render (auto-deploy is off).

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
   * leave `CLIENT_IP_HEADER` unset at first, then enable and verify it as in section 3 (never set `FORWARDED_ALLOW_IPS` or `TRUSTED_PROXIES`);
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
