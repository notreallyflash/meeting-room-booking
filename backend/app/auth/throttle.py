"""Login throttling: temporary limits on failed sign-ins, shared by all API processes.

Every attempt is counted against the source IP first. If that IP is within its
limit, the attempt is also counted against the email address tried (whether or
not that employee exists, so a 429 reveals nothing). An attempt refused for its
IP is not counted against the email, so a client already over its IP limit cannot
create a counter for every new address it tries, nor use up an employee's account
limit. The counters live in PostgreSQL, so every worker and instance using the same
database shares them, and each is raised with a single atomic upsert before any
password hashing happens. Under concurrent requests exactly the allowed number
get through; a throttled request never reaches Argon2.

A successful login gives its attempt back, so in effect only failures count and
an office full of employees behind one IP is not throttled by its own logins.

Counters use a fixed window: the first attempt starts it, and once it has passed
the next attempt starts a new one at 1. Nothing is ever locked permanently.

Only an HMAC-SHA256 of "ip:<address>" or "account:<email>" is stored, keyed with
LOGIN_THROTTLE_HASH_SECRET, and expired rows are deleted, at most
EXPIRED_CLEANUP_BATCH_SIZE per attempt. Without the secret, a
database dump cannot be used to test guessed emails or addresses offline.

A refund matches both the key and the exact window its reservation was made in,
so a reservation from a window that has since expired can never decrement the
counter of a newer window.
"""

import hashlib
import hmac
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from ipaddress import IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network

from sqlalchemy import (
    ColumnElement,
    Interval,
    and_,
    case,
    delete,
    func,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.auth.password_login import normalize_email
from app.config import Settings
from app.models import LoginThrottle

TrustedProxies = Sequence[IPv4Network | IPv6Network]

# Most expired counters one login attempt deletes. Each attempt creates at most two
# counters, so cleanup still keeps ahead of new rows, while the work any single
# request can trigger stays bounded however many rows have expired.
EXPIRED_CLEANUP_BATCH_SIZE = 100

logger = logging.getLogger(__name__)
# Hex characters of an account's HMAC key shown in log events: enough to correlate
# events, and like the full key, useless for testing guessed emails without the secret.
LOG_KEY_PREFIX_LENGTH = 12


class ThrottleNotConfigured(RuntimeError):
    """LOGIN_THROTTLE_HASH_SECRET is not set."""


@dataclass(frozen=True)
class Reservation:
    """The counters one attempt was charged to, each with the window it was charged in."""

    counters: tuple[tuple[str, datetime], ...] = field(default=())
    retry_after: int | None = None  # set when a limit is exceeded: seconds to wait
    # (account key hash, window start), set only on the attempt that took its account
    # counter from exactly the limit to one over it. Logged by report_account_limit_crossed
    # once the reservation has been committed, never before.
    account_limit_crossed: tuple[str, datetime] | None = None

    @property
    def throttled(self) -> bool:
        return self.retry_after is not None


def resolve_client_ip(request: Request, settings: Settings) -> str:
    """The address to throttle, the one way every endpoint should ask for it.

    With CLIENT_IP_HEADER set, only that header is read (see edge_header_ip);
    otherwise the connecting peer, or X-Forwarded-For behind TRUSTED_PROXIES
    (see client_ip). Settings refuse to have both configured.
    """
    if settings.client_ip_header is not None:
        return edge_header_ip(request, settings.client_ip_header)
    return client_ip(request, settings.trusted_proxies)


# Peers the header may come from: the hosting platform's own proxies, which connect
# from private addresses (RFC 1918 IPv4, IPv6 unique-local). A public, loopback,
# link-local or malformed peer is never the edge, so its header is not believed.
EDGE_PEER_NETWORKS = (
    ip_network("10.0.0.0/8"),
    ip_network("172.16.0.0/12"),
    ip_network("192.168.0.0/16"),
    ip_network("fc00::/7"),
)


def is_edge_peer(peer: str) -> bool:
    """True if the connecting address may be the hosting edge's proxy.

    Only a plain private address qualifies. This rejects a deployment reachable
    straight from the internet; it cannot tell the edge from another private
    caller (Render's private network), which DEPLOYMENT.md, section 3 covers.
    """
    if not peer or "%" in peer:
        return False
    try:
        address = ip_address(peer)
    except ValueError:
        return False
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return any(address in network for network in EDGE_PEER_NETWORKS)


def edge_header_ip(request: Request, header: str) -> str:
    """The address in `header`, set by the hosting edge; else the connecting peer.

    Believed only when the peer is a private address (is_edge_peer) and the
    request carries the header exactly once, holding one plain IPv4 or IPv6
    address: no list, no port, no zone, no whitespace. Anything else (a public,
    loopback or malformed peer; a missing header, as on health checks; repeated;
    malformed) falls back to the peer, never to another header. X-Forwarded-For
    is not read here.
    """
    peer = request.client.host if request.client else ""
    if not is_edge_peer(peer):
        return peer
    values = request.headers.getlist(header)
    if len(values) != 1:
        return peer
    value = values[0]
    if not value or "%" in value or any(char.isspace() for char in value):
        return peer
    try:
        address = ip_address(value)
    except ValueError:
        return peer
    return str(address)  # canonical form; _ip_key maps ::ffff:a.b.c.d to IPv4


def client_ip(request: Request, trusted_proxies: TrustedProxies) -> str:
    """The address to throttle: the connecting peer, unless it is a trusted proxy.

    X-Forwarded-For is only read when the direct peer is a configured trusted
    proxy. The header is then walked from the right (the entries added by our
    own proxies) to the first address that is not a trusted proxy; anything to
    its left was supplied by the client and is ignored.
    """
    peer = request.client.host if request.client else ""
    if not _is_trusted(peer, trusted_proxies):
        return peer
    hops = [
        hop.strip()
        for header in request.headers.getlist("x-forwarded-for")
        for hop in header.split(",")
        if hop.strip()
    ]
    for hop in reversed(hops):
        if not _is_trusted(hop, trusted_proxies):
            return hop if _is_ip(hop) else peer  # a malformed hop is not believed
    return peer


def _is_ip(value: str) -> bool:
    try:
        ip_address(value)
    except ValueError:
        return False
    return True


def _is_trusted(value: str, trusted_proxies: TrustedProxies) -> bool:
    try:
        address = ip_address(value)
    except ValueError:
        return False
    return any(address in network for network in trusted_proxies)


def _ip_key(ip: str) -> str:
    try:
        address = ip_address(ip)
    except ValueError:
        return f"ip:{ip}"
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        # ::ffff:a.b.c.d is an IPv4 client, whichever path reported it: count it as
        # that IPv4 address, not in ::/64 with every other mapped address and ::1.
        address = address.ipv4_mapped
    if address.version == 6:
        # One host usually controls a whole /64, so count the block, not the address.
        return f"ip:{ip_network(f'{address}/64', strict=False)}"
    return f"ip:{address}"


def _hash(key: str, settings: Settings) -> str:
    secret = settings.login_throttle_hash_secret
    if secret is None:
        raise ThrottleNotConfigured("LOGIN_THROTTLE_HASH_SECRET is not set")
    return hmac.new(secret.get_secret_value().encode(), key.encode(), hashlib.sha256).hexdigest()


def _keys(ip: str, email: str, settings: Settings) -> list[tuple[str, int]]:
    """(key hash, failure limit) pairs, the IP first.

    The order is fixed so locks are always taken alike, and so that an attempt over
    the IP limit is refused before its email is counted (see reserve_attempt).
    """
    return [
        (_hash(_ip_key(ip), settings), settings.login_max_failures_per_ip),
        (
            _hash(f"account:{normalize_email(email)}", settings),
            settings.login_max_failures_per_account,
        ),
    ]


async def reserve_attempt(
    db: AsyncSession, settings: Settings, *, ip: str, email: str
) -> Reservation:
    """Count this attempt against the IP and the email, and say whether it may go ahead.

    The IP is counted first. Once it is over its limit the attempt is refused
    without counting the email, so the reservation then holds only the IP counter
    and Retry-After is the time left in the IP's window.

    The caller must commit straight away, before any slow work, so that other
    processes see the reservation. Keep the returned Reservation to refund it.
    """
    window = _window(settings)
    retry_after = None
    counters: list[tuple[str, datetime]] = []
    crossed: tuple[str, datetime] | None = None
    keys = _keys(ip, email, settings)
    account_key = keys[-1][0]
    for key_hash, limit in keys:
        attempts, window_start, seconds_left = await _charge(db, key_hash, window)
        counters.append((key_hash, window_start))
        if key_hash == account_key and attempts == limit + 1:
            # The upsert holds this row's lock until commit, so of all concurrent
            # attempts exactly one sees the counter step from the limit to one over it.
            crossed = (key_hash, window_start)
        if attempts > limit:
            wait = max(1, int(seconds_left))
            retry_after = max(retry_after or 0, wait)
            break  # refused: no later counter (the email, after the IP) is charged

    await _delete_expired(db, window)
    return Reservation(
        counters=tuple(counters), retry_after=retry_after, account_limit_crossed=crossed
    )


def _window(settings: Settings) -> ColumnElement[timedelta]:
    return literal(timedelta(seconds=settings.login_rate_window_seconds), Interval())


async def _charge(
    db: AsyncSession, key_hash: str, window: ColumnElement[timedelta]
) -> tuple[int, datetime, float]:
    """Add one to a counter with a single atomic upsert: (attempts, window start, seconds left).

    The row stays locked until the caller's transaction ends, so concurrent
    attempts on the same key take turns and each sees the count before it.
    """
    expired = LoginThrottle.window_start <= func.now() - window
    upsert = (
        insert(LoginThrottle)
        .values(key_hash=key_hash, window_start=func.now(), attempts=1)
        .on_conflict_do_update(
            index_elements=[LoginThrottle.key_hash],
            set_={
                # Capped, so a client that keeps hammering cannot overflow the column.
                "attempts": case(
                    (expired, 1), else_=func.least(LoginThrottle.attempts + 1, 1_000_000)
                ),
                "window_start": case((expired, func.now()), else_=LoginThrottle.window_start),
            },
        )
        .returning(
            LoginThrottle.attempts,
            LoginThrottle.window_start,
            func.ceil(func.extract("epoch", LoginThrottle.window_start + window - func.now())),
        )
    )
    attempts, window_start, seconds_left = (await db.execute(upsert)).one()
    return attempts, window_start, seconds_left


async def _delete_expired(db: AsyncSession, window: ColumnElement[timedelta]) -> None:
    """Housekeeping: drop expired counters, a bounded batch at a time.

    SKIP LOCKED means this never waits for, or deadlocks with, another request
    that is updating one of them.
    """
    expired = LoginThrottle.window_start <= func.now() - window
    expired_keys = (
        select(LoginThrottle.key_hash)
        .where(expired)
        .limit(EXPIRED_CLEANUP_BATCH_SIZE)
        .with_for_update(skip_locked=True)
    )
    await db.execute(delete(LoginThrottle).where(LoginThrottle.key_hash.in_(expired_keys)))


async def reserve_registration(
    db: AsyncSession, settings: Settings, *, ip: str, email: str
) -> int | None:
    """Count one registration request; return Retry-After seconds if it is refused.

    Counted like a login attempt, in the same table and window, under keys of
    their own ("register-ip:..." first, then "register-email:..."), with
    REGISTRATION_MAX_PER_IP and REGISTRATION_MAX_PER_EMAIL. Nothing is ever
    refunded: every request may send an email. The per-email limit is what stops
    the form being used to flood one inbox. The caller must commit.
    """
    window = _window(settings)
    keys = [
        (_hash(f"register-{_ip_key(ip)}", settings), settings.registration_max_per_ip),
        (
            _hash(f"register-email:{normalize_email(email)}", settings),
            settings.registration_max_per_email,
        ),
    ]
    retry_after = None
    for key_hash, limit in keys:
        attempts, _window_start, seconds_left = await _charge(db, key_hash, window)
        if attempts > limit:
            retry_after = max(1, int(seconds_left))
            break  # refused for its IP: the email is not counted
    await _delete_expired(db, window)
    return retry_after


def report_account_limit_crossed(reservation: Reservation, ip: str) -> None:
    """Log a warning if this attempt took an account over its limit.

    Call only after the reservation has been committed, so an attempt that was
    rolled back never produces an event. Only the attempt that steps the counter from
    the limit to one over it carries the crossing, so this is not repeated for every
    refused attempt after it, and concurrent attempts cannot all report it. One rare
    exception: an attempt allowed just before the crossing may succeed (or be turned
    away by the hashing gate) just after it, and its refund puts the counter back at
    the limit, so the next attempt crosses again. That second event has the same key
    prefix and window start, so the two are easy to recognise as one.

    The event names the account only by a prefix of its HMAC key and never contains
    the email or password. `ip` is the source address of the request that crossed
    the limit; earlier failures in the window may have come from other addresses.
    """
    if reservation.account_limit_crossed is None:
        return
    key_hash, window_start = reservation.account_limit_crossed
    key_prefix = key_hash[:LOG_KEY_PREFIX_LENGTH]
    logger.warning(
        "Login throttle: account limit exceeded for account key %s in the window "
        "starting %s; new sign-in attempts for it are refused while it remains over its limit. "
        "Triggering request's source IP: %s (earlier failed attempts in this window "
        "may have come from other addresses).",
        key_prefix,
        window_start.isoformat(),
        ip,
        extra={
            "account_key_prefix": key_prefix,
            "window_start": window_start.isoformat(),
            "triggering_request_source_ip": ip,
        },
    )


async def refund_attempt(db: AsyncSession, reservation: Reservation) -> None:
    """Give a reservation back: the login succeeded, or was never tried.

    Only counters still in the window the reservation was made in are touched.
    If a window has since expired and a new one started, that counter is left alone.
    """
    if not reservation.counters:
        return
    same_window = or_(
        *(
            and_(LoginThrottle.key_hash == key_hash, LoginThrottle.window_start == window_start)
            for key_hash, window_start in reservation.counters
        )
    )
    await db.execute(
        update(LoginThrottle)
        .where(same_window)
        .values(attempts=func.greatest(LoginThrottle.attempts - 1, 0))
    )


# Searches of employee names one employee may run per window (the login window). A
# person assigning action items types a few names; walking the alphabet to collect
# every name takes many more searches than that.
EMPLOYEE_SEARCH_MAX_PER_WINDOW = 40


async def reserve_employee_search(
    db: AsyncSession, settings: Settings, employee_id: object
) -> int | None:
    """Count one name search by an employee; return Retry-After seconds if it is refused.

    Counted like a login attempt, in the same table and window, under a key of its own
    ("employee-search:<id>"). Never refunded. The caller must commit. This slows the
    collection of names through the search; it cannot prevent it (a small office's
    names fit in a few dozen searches).
    """
    window = _window(settings)
    key_hash = _hash(f"employee-search:{employee_id}", settings)
    attempts, _window_start, seconds_left = await _charge(db, key_hash, window)
    await _delete_expired(db, window)
    if attempts > EMPLOYEE_SEARCH_MAX_PER_WINDOW:
        return max(1, int(seconds_left))
    return None
