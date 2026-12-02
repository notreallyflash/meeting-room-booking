# Hosted deployment: Render Free + Neon Free + Brevo Free ($0/month)

```
Browser ──HTTPS──> Render web service (Docker, one instance)
                     ├── React production build   (/, /login, /signup, /bookings, /register/complete, /assets/*)
                     ├── FastAPI                  (/api/v1/*)
                     ├──TLS (verify-full)──> Neon PostgreSQL 16 (direct endpoint)
                     └──HTTPS──────────────> Brevo transactional email API
```

One public origin (`https://<service>.onrender.com`), so the session cookie stays
first-party: `HttpOnly; Secure; SameSite=Lax`, with no CORS needed by the browser.

Nothing in this document has been run against Render, Neon or Brevo yet. Every
step marked **VERIFY** must be checked on the real services before the
supervisor is given the address.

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
| `DATABASE_URL` | Neon **direct** endpoint, converted (section 4). Secret. |
| `CORS_ORIGINS` | `https://<service>.onrender.com`, exactly, with no trailing slash. |
| `APP_BASE_URL` | The same origin. |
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

* `sslmode` and `channel_binding` are passed straight to `asyncpg.connect()`,
  which does not accept them. The API now refuses to start with them and says
  what to use instead, without printing the URL.
* `ssl=verify-full` encrypts **and** verifies Neon's certificate and host name
  against the system CAs. `ssl=require` would encrypt without verifying.
* Create the Neon project with **PostgreSQL 16**, the version developed and
  tested against (`btree_gist` and the exclusion constraint are standard).
* Timestamps are `timestamptz` and stored in UTC; nothing depends on the server's
  time zone.

## 5. Creating the schema on Neon (do this only after approval)

From the laptop, in PowerShell, in `backend/`. The URL is typed at a prompt, not
saved in a file or in shell history:

```powershell
$env:DATABASE_URL = Read-Host "Neon direct URL (postgresql+asyncpg://...?ssl=verify-full)"
.venv\Scripts\alembic upgrade head
.venv\Scripts\alembic current        # expect: 0004 (head)
Remove-Item Env:DATABASE_URL
```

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
#    sslmode=verify-full with the system CA store (libpq 16+).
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

**Backups afterwards:** run the same `pg_dump -Fc` against Neon's direct URL (with
`sslmode=verify-full&sslrootcert=system`) before every migration and before the
demo. Neon Free's own point-in-time restore covers only the last 6 hours.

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
  run from the laptop against Neon). It needs no email and adds no backdoor.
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
2. Create the Neon project (PostgreSQL 16, in Neon's Frankfurt region, to match Render's `region: frankfurt`), copy the **direct** URL.
3. Back up the local database, then run Alembic against Neon (section 5) and optionally copy data (section 6).
4. Create the Render service from `render.yaml` (Blueprint) or by hand with the same settings. The region (Frankfurt) cannot be changed later, and auto-deploy is off (`autoDeployTrigger: "off"`), so each deploy is started by hand.
5. After the first deploy:
   * set `CORS_ORIGINS`/`APP_BASE_URL` to the assigned origin;
   * verify proxy IPs (section 3);
   * check `/api/v1/health/live` and `/api/v1/health` (`database: ok`).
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
