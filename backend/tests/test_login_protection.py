"""Login throttling (per IP and per email) and the Argon2 concurrency limit."""

import asyncio
import hashlib
import hmac
import logging
import secrets
import threading
from collections.abc import AsyncIterator, Callable
from datetime import datetime

import pytest
from httpx import ASGITransport, AsyncClient, Response
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app import main
from app.auth import password_login, throttle
from app.auth.throttle import ThrottleNotConfigured, client_ip, refund_attempt, reserve_attempt
from app.config import Settings
from app.main import app
from app.models import LoginThrottle
from tests.conftest import (
    TEST_PASSWORD,
    TEST_THROTTLE_SECRET,
    EmployeeFactory,
    SettingsSetter,
    make_settings,
)

LOGIN = "/api/v1/auth/login"
EMAIL = "layla@example.com"
WRONG = {"email": EMAIL, "password": "not-the-right-password"}
RIGHT = {"email": EMAIL, "password": TEST_PASSWORD}
INVALID = {"detail": "Invalid email or password"}
THROTTLED = {"detail": "Too many sign-in attempts. Please wait and try again."}
BUSY = {"detail": "Too many sign-ins are in progress. Please try again in a moment."}

ClientFrom = Callable[..., AsyncClient]


@pytest.fixture
async def client_from(client: AsyncClient) -> AsyncIterator[ClientFrom]:
    """Clients connecting from a chosen address (the `client` fixture wires up the DB)."""
    opened: list[AsyncClient] = []

    def make(ip: str = "203.0.113.10", headers: dict[str, str] | None = None) -> AsyncClient:
        http = AsyncClient(
            transport=ASGITransport(app=app, client=(ip, 50000)),
            base_url="https://test",
            headers=headers,
        )
        opened.append(http)
        return http

    yield make
    for http in opened:
        await http.aclose()


@pytest.fixture
def count_hashes(monkeypatch: pytest.MonkeyPatch) -> Callable[[], int]:
    """Counts Argon2 verifications."""
    calls = 0
    lock = threading.Lock()
    real_verify = password_login.verify_password

    def counting_verify(password: str, password_hash: str) -> bool:
        nonlocal calls
        with lock:
            calls += 1
        return real_verify(password, password_hash)

    monkeypatch.setattr(password_login, "verify_password", counting_verify)
    return lambda: calls


def assert_throttled(response: Response, window: int = 900) -> int:
    assert response.status_code == 429
    assert response.json() == THROTTLED
    retry_after = int(response.headers["Retry-After"])
    assert 1 <= retry_after <= window
    return retry_after


async def shift_windows_back(db: AsyncSession, seconds: int) -> None:
    await db.execute(
        text("UPDATE login_throttles SET window_start = window_start - make_interval(secs => :s)"),
        {"s": seconds},
    )
    await db.commit()


# --- Per-account limit ------------------------------------------------------------


async def test_failures_up_to_the_limit_get_the_usual_401(
    client_from: ClientFrom, make_employee: EmployeeFactory, use_settings: SettingsSetter
) -> None:
    await make_employee()
    use_settings(login_max_failures_per_account=3)
    browser = client_from()

    for _ in range(3):
        response = await browser.post(LOGIN, json=WRONG)
        assert response.status_code == 401
        assert response.json() == INVALID


async def test_exceeding_the_account_limit_returns_429_without_hashing(
    client_from: ClientFrom,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    count_hashes: Callable[[], int],
) -> None:
    await make_employee()
    use_settings(login_max_failures_per_account=3)
    browser = client_from()
    for _ in range(3):
        await browser.post(LOGIN, json=WRONG)

    assert_throttled(await browser.post(LOGIN, json=WRONG))
    assert_throttled(await browser.post(LOGIN, json=RIGHT))  # even the right password waits
    assert count_hashes() == 3  # throttled attempts never reach Argon2


async def test_account_limit_follows_the_email_across_source_addresses(
    client_from: ClientFrom, make_employee: EmployeeFactory, use_settings: SettingsSetter
) -> None:
    await make_employee()
    use_settings(login_max_failures_per_account=2)
    for ip in ("203.0.113.1", "203.0.113.2"):
        assert (await client_from(ip).post(LOGIN, json=WRONG)).status_code == 401

    # Email is normalised, so case and spaces do not give a fresh counter.
    retry = await client_from("203.0.113.3").post(
        LOGIN, json={"email": "  LAYLA@Example.com ", "password": "nope-nope-nope"}
    )
    assert_throttled(retry)


async def test_unknown_and_existing_emails_are_throttled_identically(
    client_from: ClientFrom, make_employee: EmployeeFactory, use_settings: SettingsSetter
) -> None:
    await make_employee()
    use_settings(login_max_failures_per_account=2)

    def attempts(email: str) -> list[tuple[int, dict[str, str]]]:
        return [(r.status_code, r.json()) for r in results[email]]

    results: dict[str, list[Response]] = {}
    for email, ip in ((EMAIL, "203.0.113.20"), ("nobody@example.com", "203.0.113.21")):
        browser = client_from(ip)
        results[email] = [
            await browser.post(LOGIN, json={"email": email, "password": "wrong-password-1"})
            for _ in range(3)
        ]

    assert attempts(EMAIL) == attempts("nobody@example.com")
    assert [status for status, _ in attempts(EMAIL)] == [401, 401, 429]


async def test_a_successful_login_gives_its_attempt_back(
    client_from: ClientFrom, make_employee: EmployeeFactory, use_settings: SettingsSetter
) -> None:
    await make_employee()
    use_settings(login_max_failures_per_account=3)
    browser = client_from()

    statuses = [
        (await browser.post(LOGIN, json=payload)).status_code
        for payload in (WRONG, WRONG, RIGHT, WRONG, WRONG)
    ]

    # Two failures, a success that does not count, a third failure, then the limit.
    assert statuses == [401, 401, 200, 401, 429]


# --- Recovery and Retry-After -------------------------------------------------------


async def test_throttling_lifts_when_the_window_has_passed(
    client_from: ClientFrom,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    db: AsyncSession,
) -> None:
    await make_employee()
    use_settings(login_max_failures_per_account=2)
    browser = client_from()
    for _ in range(3):
        await browser.post(LOGIN, json=WRONG)
    assert_throttled(await browser.post(LOGIN, json=RIGHT))

    await shift_windows_back(db, 901)

    assert (await browser.post(LOGIN, json=WRONG)).status_code == 401  # counting again from 1
    assert (await browser.post(LOGIN, json=RIGHT)).status_code == 200


async def test_retry_after_is_the_time_left_in_the_window(
    client_from: ClientFrom,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    db: AsyncSession,
) -> None:
    await make_employee()
    use_settings(login_max_failures_per_account=1, login_rate_window_seconds=900)
    browser = client_from()
    await browser.post(LOGIN, json=WRONG)
    await shift_windows_back(db, 600)

    retry_after = assert_throttled(await browser.post(LOGIN, json=WRONG))

    assert 295 <= retry_after <= 301


async def test_window_length_follows_configuration(
    client_from: ClientFrom, make_employee: EmployeeFactory, use_settings: SettingsSetter
) -> None:
    await make_employee()
    use_settings(login_max_failures_per_account=1, login_rate_window_seconds=60)
    browser = client_from()
    await browser.post(LOGIN, json=WRONG)

    assert_throttled(await browser.post(LOGIN, json=WRONG), window=60)


async def test_throttling_works_at_the_maximum_window_of_86400_seconds(
    client_from: ClientFrom, make_employee: EmployeeFactory, use_settings: SettingsSetter
) -> None:
    await make_employee()
    use_settings(login_max_failures_per_account=1, login_rate_window_seconds=86_400)
    browser = client_from()

    assert (await browser.post(LOGIN, json=WRONG)).status_code == 401  # window opened in the DB
    retry_after = assert_throttled(await browser.post(LOGIN, json=WRONG), window=86_400)

    assert retry_after > 86_000  # computed from the full one-day window


# --- Per-IP limit and source address -------------------------------------------------


async def test_ip_limit_stops_trying_many_different_emails(
    client_from: ClientFrom, use_settings: SettingsSetter
) -> None:
    use_settings(login_max_failures_per_ip=3, login_max_failures_per_account=100)
    attacker = client_from("198.51.100.66")

    statuses = [
        (
            await attacker.post(
                LOGIN, json={"email": f"guess{n}@example.com", "password": "password123"}
            )
        ).status_code
        for n in range(4)
    ]

    assert statuses == [401, 401, 401, 429]
    other = client_from("198.51.100.67")  # someone else is unaffected
    assert (
        await other.post(LOGIN, json={"email": "guess9@example.com", "password": "x" * 12})
    ).status_code == 401


async def test_successful_logins_cannot_reset_failures_counted_against_the_ip(
    client_from: ClientFrom,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    count_hashes: Callable[[], int],
) -> None:
    """An employee who guesses at colleagues' accounts between sign-ins to their own
    still reaches the IP limit after exactly that many failures (MRB-SEC-11).
    """
    await make_employee()  # the insider's own account
    use_settings(login_max_failures_per_ip=3, login_max_failures_per_account=100)
    insider = client_from("198.51.100.70")

    statuses = []
    for n in range(3):
        guess = {"email": f"colleague{n}@example.com", "password": "guess-password-1"}
        statuses.append((await insider.post(LOGIN, json=guess)).status_code)
        statuses.append((await insider.post(LOGIN, json=RIGHT)).status_code)

    # Each success gave back only its own attempt, so the three failures still count
    # and the next attempt is over the IP limit, even with the right password.
    assert statuses == [401, 200, 401, 200, 401, 429]
    assert_throttled(await insider.post(LOGIN, json=RIGHT))
    assert count_hashes() == 5  # throttled attempts never reach Argon2
    # The limit belongs to the address, not the account: elsewhere the employee signs in.
    assert (await client_from("198.51.100.71").post(LOGIN, json=RIGHT)).status_code == 200


async def test_a_success_refund_gives_back_only_its_own_reservation(db: AsyncSession) -> None:
    settings = make_settings()
    ip = "198.51.100.72"

    def key(name: str) -> str:
        return hmac.new(TEST_THROTTLE_SECRET.encode(), name.encode(), hashlib.sha256).hexdigest()

    for n in range(1, 4):
        # A failed guess at a colleague: reserved and never refunded.
        await reserve_attempt(db, settings, ip=ip, email=f"colleague{n}@example.com")
        await db.commit()
        # A successful sign-in to the employee's own account: reserved, then refunded.
        success = await reserve_attempt(db, settings, ip=ip, email=EMAIL)
        await db.commit()
        assert (await counters(db))[key(f"ip:{ip}")][1] == n + 1
        await refund_attempt(db, success)
        await db.commit()

        stored = await counters(db)
        assert stored[key(f"ip:{ip}")][1] == n  # exactly the failures so far
        assert stored[key(f"account:{EMAIL}")][1] == 0  # the success left nothing behind
        for earlier in range(1, n + 1):
            assert stored[key(f"account:colleague{earlier}@example.com")][1] == 1


async def test_requests_over_the_ip_limit_do_not_count_against_any_email(
    client_from: ClientFrom,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    db: AsyncSession,
) -> None:
    await make_employee()
    use_settings(login_max_failures_per_ip=2, login_max_failures_per_account=2)
    employee_browser = client_from("198.51.100.81")
    assert (await employee_browser.post(LOGIN, json=WRONG)).status_code == 401  # 1 of 2

    attacker = client_from("198.51.100.80")
    for n in range(2):  # the attacker's address reaches its limit
        guess = {"email": f"guess{n}@example.com", "password": "guess-password-1"}
        assert (await attacker.post(LOGIN, json=guess)).status_code == 401
    before = await counters(db)

    # Over the IP limit: new addresses, the employee's address, even the right password.
    for n in range(2, 5):
        guess = {"email": f"guess{n}@example.com", "password": "guess-password-1"}
        assert_throttled(await attacker.post(LOGIN, json=guess))
    assert_throttled(await attacker.post(LOGIN, json=WRONG))
    assert_throttled(await attacker.post(LOGIN, json=RIGHT))

    after = await counters(db)
    attacker_ip = counter_key("ip:198.51.100.80")
    assert set(after) == set(before)  # no counter was created for any new address
    for n in range(2, 5):
        assert counter_key(f"account:guess{n}@example.com") not in after
    assert {k: v for k, v in after.items() if k != attacker_ip} == {
        k: v for k, v in before.items() if k != attacker_ip
    }  # every email counter, the employee's included, is exactly as it was
    assert after[attacker_ip][1] == before[attacker_ip][1] + 5  # the IP still counts them

    # From allowed addresses the employee's account limit works as usual: the refused
    # attempts used none of it, so the second failure is allowed and the third is not.
    assert (await employee_browser.post(LOGIN, json=WRONG)).status_code == 401  # 2 of 2
    assert_throttled(await client_from("198.51.100.82").post(LOGIN, json=WRONG))


async def test_forwarded_for_is_ignored_without_a_trusted_proxy(
    client_from: ClientFrom, use_settings: SettingsSetter
) -> None:
    use_settings(login_max_failures_per_ip=2, login_max_failures_per_account=100)

    statuses = []
    for n in range(3):  # a different made-up address each time
        spoofing = client_from("203.0.113.50", headers={"X-Forwarded-For": f"192.0.2.{n}"})
        response = await spoofing.post(
            LOGIN, json={"email": f"user{n}@example.com", "password": "wrong-password-1"}
        )
        statuses.append(response.status_code)

    assert statuses == [401, 401, 429]  # all counted against the real peer


async def test_forwarded_for_is_used_behind_a_trusted_proxy(
    client_from: ClientFrom, use_settings: SettingsSetter
) -> None:
    use_settings(
        trusted_proxies="10.0.0.0/8",
        login_max_failures_per_ip=2,
        login_max_failures_per_account=100,
    )

    async def via_proxy(forwarded_for: str, n: int) -> int:
        proxy = client_from("10.0.0.5", headers={"X-Forwarded-For": forwarded_for})
        response = await proxy.post(
            LOGIN, json={"email": f"user{n}@example.com", "password": "wrong-password-1"}
        )
        return response.status_code

    assert await via_proxy("198.51.100.7", 1) == 401
    assert await via_proxy("198.51.100.7", 2) == 401
    assert await via_proxy("198.51.100.8", 3) == 401  # a different client behind the proxy
    # A client-supplied entry on the left is ignored: this is still 198.51.100.7.
    assert await via_proxy("192.0.2.99, 198.51.100.7", 4) == 429


async def test_ipv6_clients_are_counted_per_64_block(
    client_from: ClientFrom, use_settings: SettingsSetter
) -> None:
    use_settings(login_max_failures_per_ip=2, login_max_failures_per_account=100)

    async def attempt(ip: str, n: int) -> int:
        response = await client_from(ip).post(
            LOGIN, json={"email": f"user{n}@example.com", "password": "wrong-password-1"}
        )
        return response.status_code

    assert await attempt("2001:db8:0:1::1", 1) == 401
    assert await attempt("2001:db8:0:1::2", 2) == 401
    assert await attempt("2001:db8:0:1::ffff", 3) == 429  # same /64
    assert await attempt("2001:db8:0:2::1", 4) == 401  # different /64


def request_from(peer: str, forwarded_for: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded_for.encode())] if forwarded_for else []
    return Request({"type": "http", "client": (peer, 1234), "headers": headers})


def proxies(value: str) -> Settings:
    return make_settings(trusted_proxies=value)


@pytest.mark.parametrize(
    ("trusted", "peer", "forwarded_for", "expected"),
    [
        ("", "203.0.113.1", None, "203.0.113.1"),
        ("", "203.0.113.1", "192.0.2.1", "203.0.113.1"),  # untrusted peer: header ignored
        ("10.0.0.1", "10.0.0.1", "192.0.2.1", "192.0.2.1"),
        ("10.0.0.1", "10.0.0.2", "192.0.2.1", "10.0.0.2"),  # not the trusted proxy
        ("10.0.0.0/8", "10.0.0.1", "192.0.2.9, 192.0.2.1, 10.0.0.7", "192.0.2.1"),
        ("10.0.0.0/8", "10.0.0.1", "10.0.0.7, 10.0.0.8", "10.0.0.1"),  # all hops trusted
        ("10.0.0.0/8", "10.0.0.1", "not-an-ip", "10.0.0.1"),  # malformed: not believed
        ("10.0.0.0/8", "10.0.0.1", None, "10.0.0.1"),
        ("::1", "::1", "2001:db8::5", "2001:db8::5"),
    ],
)
def test_client_ip_resolution(
    trusted: str, peer: str, forwarded_for: str | None, expected: str
) -> None:
    settings = proxies(trusted)

    assert client_ip(request_from(peer, forwarded_for), settings.trusted_proxies) == expected


def test_invalid_trusted_proxy_setting_is_rejected() -> None:
    with pytest.raises(ValueError, match="TRUSTED_PROXIES"):
        proxies("10.0.0.1,not-a-network")


# --- Client address from the hosting edge's header (CLIENT_IP_HEADER) -----------------

CF = "cf-connecting-ip"
EDGE_PEER = "10.231.0.9"  # stands for the hosting platform's internal proxy


def raw_request(peer: str | None, headers: list[tuple[str, str]]) -> Request:
    return Request(
        {
            "type": "http",
            "client": (peer, 1234) if peer is not None else None,
            "headers": [(name.encode(), value.encode()) for name, value in headers],
        }
    )


def edge_settings(**overrides: object) -> Settings:
    return make_settings(client_ip_header="cf-connecting-ip", **overrides)


def test_client_ip_header_is_off_by_default() -> None:
    assert Settings.model_fields["client_ip_header"].default is None
    assert make_settings().client_ip_header is None


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ([], EDGE_PEER),  # missing (health checks, private network): the peer
        ([(CF, "198.51.100.7")], "198.51.100.7"),
        ([(CF, "2001:db8::7")], "2001:db8::7"),
        ([(CF, "2001:DB8:0:0::7")], "2001:db8::7"),  # canonical form
        # IPv4-mapped: canonical here; _ip_key counts it as 198.51.100.7 (tested below).
        ([(CF, "::ffff:198.51.100.7")], "::ffff:198.51.100.7"),
        # Repeated header, even with the same value: not believed.
        ([(CF, "198.51.100.7"), (CF, "198.51.100.7")], EDGE_PEER),
        ([(CF, "198.51.100.7"), (CF, "203.0.113.9")], EDGE_PEER),
        # Lists, ports, brackets, zones, whitespace, empty, malformed: not believed.
        ([(CF, "198.51.100.7, 203.0.113.9")], EDGE_PEER),
        ([(CF, "198.51.100.7,203.0.113.9")], EDGE_PEER),
        ([(CF, "198.51.100.7:443")], EDGE_PEER),
        ([(CF, "[2001:db8::7]:443")], EDGE_PEER),
        ([(CF, "[2001:db8::7]")], EDGE_PEER),
        ([(CF, "fe80::1%eth0")], EDGE_PEER),
        ([(CF, " 198.51.100.7")], EDGE_PEER),
        ([(CF, "198.51.100.7\t")], EDGE_PEER),
        ([(CF, "   ")], EDGE_PEER),
        ([(CF, "")], EDGE_PEER),
        ([(CF, "not-an-ip")], EDGE_PEER),
        ([(CF, "198.51.100.256")], EDGE_PEER),
        ([(CF, "01.2.3.4")], EDGE_PEER),  # leading zeros: ambiguous, refused
        ([(CF, "1.2.3")], EDGE_PEER),
        ([(CF, "１.2.3.4")], EDGE_PEER),  # non-ASCII digit
        # Other headers are never read in this mode, alone or alongside it.
        ([("x-forwarded-for", "192.0.2.1")], EDGE_PEER),
        ([("true-client-ip", "192.0.2.1"), ("x-real-ip", "192.0.2.2")], EDGE_PEER),
        ([("forwarded", "for=192.0.2.1")], EDGE_PEER),
        ([("x-forwarded-for", "192.0.2.1"), (CF, "198.51.100.7")], "198.51.100.7"),
        ([(CF, "198.51.100.7"), ("x-forwarded-for", "192.0.2.1, 10.0.0.1")], "198.51.100.7"),
    ],
)
def test_edge_header_resolution(headers: list[tuple[str, str]], expected: str) -> None:
    request = raw_request(EDGE_PEER, headers)

    assert throttle.edge_header_ip(request, CF) == expected
    assert throttle.resolve_client_ip(request, edge_settings()) == expected


def test_edge_header_without_a_peer_is_not_believed() -> None:
    assert throttle.resolve_client_ip(raw_request(None, []), edge_settings()) == ""
    request = raw_request(None, [(CF, "198.51.100.7")])
    assert throttle.resolve_client_ip(request, edge_settings()) == ""


@pytest.mark.parametrize(
    ("peer", "eligible"),
    [
        ("10.231.27.132", True),  # RFC 1918, as Render's proxy appears
        ("10.0.0.0", True),
        ("172.16.0.1", True),
        ("172.31.255.254", True),
        ("192.168.1.10", True),
        ("fd12:3456:789a::1", True),  # IPv6 unique-local (fc00::/7)
        ("fc00::1", True),
        ("::ffff:10.1.2.3", True),  # IPv4-mapped form of a private peer
        ("172.15.255.255", False),  # just outside 172.16.0.0/12
        ("172.32.0.1", False),
        ("100.64.0.1", False),  # carrier-grade NAT: not RFC 1918
        ("203.0.113.10", False),  # public IPv4
        ("8.8.8.8", False),
        ("2001:db8::1", False),  # public IPv6
        ("2606:4700::1", False),
        ("::ffff:203.0.113.10", False),
        ("127.0.0.1", False),  # loopback
        ("::1", False),
        ("169.254.1.1", False),  # link-local
        ("fe80::1", False),
        ("fd12::1%eth0", False),  # zone id
        ("", False),  # malformed
        ("not-an-ip", False),
        ("10.0.0.256", False),
        ("10.0.0.1:443", False),
        ("[fd12::1]", False),
        (" 10.0.0.1", False),
        ("0.0.0.0", False),
        ("::", False),
    ],
)
def test_only_private_peers_may_be_the_edge(peer: str, eligible: bool) -> None:
    assert throttle.is_edge_peer(peer) is eligible
    request = raw_request(peer, [(CF, "198.51.100.7")])
    expected = "198.51.100.7" if eligible else peer
    assert throttle.resolve_client_ip(request, edge_settings()) == expected


async def test_a_forged_edge_header_from_a_public_peer_is_ignored(
    client_from: ClientFrom, use_settings: SettingsSetter
) -> None:
    """An app reachable straight from the internet: the header counts for nothing."""
    use_settings(
        client_ip_header="cf-connecting-ip",
        login_max_failures_per_ip=2,
        login_max_failures_per_account=100,
    )

    statuses = [
        await wrong_login(client_from("203.0.113.50", headers={CF: f"192.0.2.{n}"}), n)
        for n in range(3)
    ]

    assert statuses == [401, 401, 429]  # every made-up address counted against the peer


async def test_a_forged_edge_header_from_loopback_or_link_local_is_ignored(
    client_from: ClientFrom, use_settings: SettingsSetter, db: AsyncSession
) -> None:
    use_settings(client_ip_header="cf-connecting-ip")
    for peer in ("127.0.0.1", "::1", "169.254.7.7", "fe80::7"):
        await wrong_login(client_from(peer, headers={CF: "198.51.100.200"}), 1)

    stored = await counters(db)
    assert counter_key("ip:198.51.100.200") not in stored
    for key in ("ip:127.0.0.1", "ip:::/64", "ip:169.254.7.7", "ip:fe80::/64"):
        assert stored[counter_key(key)][1] == 1


# --- IPv4-mapped addresses are counted as IPv4 on every path --------------------------


@pytest.mark.parametrize(
    ("ip", "key"),
    [
        ("198.51.100.7", "ip:198.51.100.7"),
        ("::ffff:198.51.100.7", "ip:198.51.100.7"),
        ("::FFFF:C633:6407", "ip:198.51.100.7"),
        ("::1", "ip:::/64"),
        ("2001:db8:0:1::7", "ip:2001:db8:0:1::/64"),
        ("not-an-ip", "ip:not-an-ip"),
    ],
)
def test_ip_key_maps_ipv4_mapped_addresses_to_ipv4(ip: str, key: str) -> None:
    assert throttle._ip_key(ip) == key


async def test_ipv4_mapped_peer_shares_the_ipv4_bucket_not_the_loopback_one(
    client_from: ClientFrom, use_settings: SettingsSetter, db: AsyncSession
) -> None:
    use_settings(login_max_failures_per_ip=2, login_max_failures_per_account=100)

    assert await wrong_login(client_from("::ffff:198.51.100.7"), 1) == 401
    assert await wrong_login(client_from("198.51.100.7"), 2) == 401
    assert await wrong_login(client_from("::ffff:198.51.100.7"), 3) == 429  # one client
    assert await wrong_login(client_from("::ffff:198.51.100.8"), 4) == 401  # another one
    assert await wrong_login(client_from("::1"), 5) == 401  # not grouped with them

    stored = await counters(db)
    assert stored[counter_key("ip:198.51.100.7")][1] == 3
    assert stored[counter_key("ip:198.51.100.8")][1] == 1
    assert stored[counter_key("ip:::/64")][1] == 1


async def test_ipv4_mapped_forwarded_for_is_counted_as_ipv4(
    client_from: ClientFrom, use_settings: SettingsSetter, db: AsyncSession
) -> None:
    use_settings(trusted_proxies="10.0.0.0/8")
    proxy = client_from("10.0.0.5", headers={"X-Forwarded-For": "::ffff:198.51.100.9"})
    await wrong_login(proxy, 1)

    stored = await counters(db)
    assert stored[counter_key("ip:198.51.100.9")][1] == 1
    assert counter_key("ip:::/64") not in stored


async def test_ipv4_mapped_edge_header_is_counted_as_ipv4(
    client_from: ClientFrom, use_settings: SettingsSetter, db: AsyncSession
) -> None:
    use_settings(
        client_ip_header="cf-connecting-ip",
        login_max_failures_per_ip=2,
        login_max_failures_per_account=100,
    )

    assert await wrong_login(edge_client(client_from, "::ffff:198.51.100.10"), 1) == 401
    assert await wrong_login(edge_client(client_from, "198.51.100.10"), 2) == 401
    assert await wrong_login(edge_client(client_from, "::ffff:198.51.100.10"), 3) == 429
    stored = await counters(db)
    assert stored[counter_key("ip:198.51.100.10")][1] == 3
    assert counter_key("ip:::/64") not in stored


@pytest.mark.parametrize(
    ("trusted", "peer", "forwarded_for"),
    [
        ("", "203.0.113.1", None),
        ("", "203.0.113.1", "192.0.2.1"),
        ("10.0.0.1", "10.0.0.1", "192.0.2.1"),
        ("10.0.0.1", "10.0.0.2", "192.0.2.1"),
        ("10.0.0.0/8", "10.0.0.1", "192.0.2.9, 192.0.2.1, 10.0.0.7"),
        ("10.0.0.0/8", "10.0.0.1", "not-an-ip"),
        ("::1", "::1", "2001:db8::5"),
    ],
)
def test_disabled_header_keeps_the_previous_resolution_exactly(
    trusted: str, peer: str, forwarded_for: str | None
) -> None:
    headers = [("x-forwarded-for", forwarded_for)] if forwarded_for else []
    headers.append((CF, "198.51.100.99"))  # present, and ignored while the setting is off
    request = raw_request(peer, headers)
    settings = proxies(trusted)

    assert throttle.resolve_client_ip(request, settings) == client_ip(
        request, settings.trusted_proxies
    )
    assert throttle.resolve_client_ip(request, settings) != "198.51.100.99"


@pytest.mark.parametrize("value", ["cf-connecting-ip", "CF-Connecting-IP", " CF-CONNECTING-IP "])
def test_client_ip_header_accepts_cf_connecting_ip_in_any_case(value: str) -> None:
    assert make_settings(client_ip_header=value).client_ip_header == "cf-connecting-ip"


@pytest.mark.parametrize(
    "value",
    [
        "x-forwarded-for",
        "X-Forwarded-For",
        "true-client-ip",
        "x-real-ip",
        "forwarded",
        "cf-connecting-ip,x-forwarded-for",
        "cf-connecting-ipx",
        "x-mrb-probe-7f3a9",
        "*",
        "",
    ],
)
def test_client_ip_header_rejects_every_other_value_without_echoing_it(value: str) -> None:
    with pytest.raises(ValidationError) as rejected:
        make_settings(client_ip_header=value)
    message = str(rejected.value)
    assert "CLIENT_IP_HEADER must be cf-connecting-ip or unset" in message
    if value.strip():
        assert value not in message.replace("X-Forwarded-For and other", "")


def test_client_ip_header_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLIENT_IP_HEADER", "CF-Connecting-IP")
    assert make_settings().client_ip_header == "cf-connecting-ip"
    monkeypatch.setenv("CLIENT_IP_HEADER", "")  # empty counts as unset
    assert make_settings().client_ip_header is None
    monkeypatch.setenv("CLIENT_IP_HEADER", "x-forwarded-for")
    with pytest.raises(ValidationError, match="CLIENT_IP_HEADER"):
        make_settings()


def test_client_ip_header_and_trusted_proxies_cannot_both_be_set() -> None:
    with pytest.raises(ValidationError) as rejected:
        edge_settings(trusted_proxies="10.0.0.0/8")
    message = str(rejected.value)
    assert "set CLIENT_IP_HEADER or TRUSTED_PROXIES, not both" in message
    assert "10.0.0.0" not in message
    # Either one alone is fine.
    assert edge_settings().trusted_proxies == []
    assert proxies("10.0.0.0/8").client_ip_header is None


def edge_client(client_from: ClientFrom, address: str | None, **extra_headers: str) -> AsyncClient:
    """A browser reaching the app through the edge: same peer, its own header."""
    headers = {**({CF: address} if address is not None else {}), **extra_headers}
    return client_from(EDGE_PEER, headers=headers)


async def wrong_login(http: AsyncClient, n: int, **kwargs: object) -> int:
    response = await http.post(
        LOGIN, json={"email": f"user{n}@example.com", "password": "wrong-password-1"}, **kwargs
    )
    return response.status_code


async def test_when_disabled_a_spoofed_edge_header_is_ignored(
    client_from: ClientFrom, use_settings: SettingsSetter
) -> None:
    use_settings(login_max_failures_per_ip=2, login_max_failures_per_account=100)

    statuses = [await wrong_login(edge_client(client_from, f"192.0.2.{n}"), n) for n in range(3)]

    assert statuses == [401, 401, 429]  # every made-up address counted against the peer


async def test_two_clients_behind_the_edge_get_independent_ip_buckets(
    client_from: ClientFrom, use_settings: SettingsSetter, db: AsyncSession
) -> None:
    use_settings(
        client_ip_header="cf-connecting-ip",
        login_max_failures_per_ip=2,
        login_max_failures_per_account=100,
    )
    first = edge_client(client_from, "198.51.100.7")
    second = edge_client(client_from, "198.51.100.8")

    assert [await wrong_login(first, n) for n in range(3)] == [401, 401, 429]
    assert await wrong_login(second, 10) == 401  # not affected by the first client
    assert await wrong_login(edge_client(client_from, None), 11) == 401  # nor the peer itself

    stored = await counters(db)
    assert stored[counter_key("ip:198.51.100.7")][1] == 3
    assert stored[counter_key("ip:198.51.100.8")][1] == 1
    assert stored[counter_key(f"ip:{EDGE_PEER}")][1] == 1  # only the header-less request


async def test_behind_the_edge_forwarded_for_cannot_change_the_bucket(
    client_from: ClientFrom, use_settings: SettingsSetter
) -> None:
    use_settings(
        client_ip_header="cf-connecting-ip",
        login_max_failures_per_ip=2,
        login_max_failures_per_account=100,
    )

    statuses = [
        await wrong_login(
            edge_client(client_from, "198.51.100.7", **{"X-Forwarded-For": f"192.0.2.{n}"}), n
        )
        for n in range(3)
    ]

    assert statuses == [401, 401, 429]


async def test_behind_the_edge_unusable_headers_count_against_the_peer(
    client_from: ClientFrom, use_settings: SettingsSetter
) -> None:
    use_settings(
        client_ip_header="cf-connecting-ip",
        login_max_failures_per_ip=3,
        login_max_failures_per_account=100,
    )
    http = client_from(EDGE_PEER)

    statuses = [
        await wrong_login(http, 1, headers={CF: "198.51.100.7, 203.0.113.9"}),
        await wrong_login(http, 2, headers={CF: "198.51.100.7:443"}),
        await wrong_login(http, 3, headers=[(CF, "198.51.100.7"), (CF, "198.51.100.8")]),
        await wrong_login(http, 4),  # missing
    ]

    assert statuses == [401, 401, 401, 429]  # all four counted against the one peer
    # A well-formed header from the same peer still gets its own, untouched bucket.
    assert await wrong_login(http, 5, headers={CF: "198.51.100.7"}) == 401


async def test_behind_the_edge_ipv6_clients_are_counted_per_64_block(
    client_from: ClientFrom, use_settings: SettingsSetter
) -> None:
    use_settings(
        client_ip_header="cf-connecting-ip",
        login_max_failures_per_ip=2,
        login_max_failures_per_account=100,
    )

    async def attempt(address: str, n: int) -> int:
        return await wrong_login(edge_client(client_from, address), n)

    assert await attempt("2001:db8:0:1::1", 1) == 401
    assert await attempt("2001:db8:0:1::2", 2) == 401
    assert await attempt("2001:db8:0:1::ffff", 3) == 429  # same /64
    assert await attempt("2001:db8:0:2::1", 4) == 401  # different /64


async def test_behind_the_edge_the_account_limit_follows_the_email(
    client_from: ClientFrom, make_employee: EmployeeFactory, use_settings: SettingsSetter
) -> None:
    await make_employee()
    use_settings(client_ip_header="cf-connecting-ip", login_max_failures_per_account=2)
    for address in ("198.51.100.1", "198.51.100.2"):
        assert (await edge_client(client_from, address).post(LOGIN, json=WRONG)).status_code == 401

    assert_throttled(await edge_client(client_from, "198.51.100.3").post(LOGIN, json=WRONG))
    assert_throttled(await edge_client(client_from, "198.51.100.3").post(LOGIN, json=RIGHT))


async def test_behind_the_edge_successful_logins_give_their_attempt_back(
    client_from: ClientFrom, make_employee: EmployeeFactory, use_settings: SettingsSetter
) -> None:
    await make_employee()
    use_settings(
        client_ip_header="cf-connecting-ip",
        login_max_failures_per_ip=2,
        login_max_failures_per_account=100,
    )
    browser = edge_client(client_from, "198.51.100.7")

    statuses = []
    for body in (WRONG, RIGHT, RIGHT, WRONG, WRONG):
        statuses.append((await browser.post(LOGIN, json=body)).status_code)

    assert statuses == [401, 200, 200, 401, 429]


async def test_behind_the_edge_counters_store_no_raw_address(
    client_from: ClientFrom, use_settings: SettingsSetter, db: AsyncSession
) -> None:
    use_settings(client_ip_header="cf-connecting-ip")
    await wrong_login(edge_client(client_from, "198.51.100.23"), 1)

    rows = (await db.execute(select(LoginThrottle))).scalars().all()
    stored = " ".join(f"{row.key_hash} {row.window_start} {row.attempts}" for row in rows)
    assert counter_key("ip:198.51.100.23") in stored
    assert "198.51.100.23" not in stored


async def test_behind_the_edge_the_limit_warning_names_the_resolved_address(
    client_from: ClientFrom,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="app.auth.throttle")
    await make_employee()
    use_settings(client_ip_header="cf-connecting-ip", login_max_failures_per_account=1)
    browser = edge_client(client_from, "198.51.100.44")
    assert (await browser.post(LOGIN, json=WRONG)).status_code == 401

    assert_throttled(await browser.post(LOGIN, json=WRONG))
    (warning,) = limit_warnings(caplog)
    assert warning.triggering_request_source_ip == "198.51.100.44"
    assert EDGE_PEER not in warning.getMessage()
    assert EMAIL not in warning.getMessage()


# --- Stored records -------------------------------------------------------------------


async def test_counters_store_no_raw_email_or_address(
    client_from: ClientFrom, db: AsyncSession
) -> None:
    await client_from("198.51.100.23").post(
        LOGIN, json={"email": "Secret.Person@Example.com", "password": "hunter2hunter2"}
    )

    rows = (await db.execute(select(LoginThrottle))).scalars().all()
    stored = " ".join(f"{row.key_hash} {row.window_start} {row.attempts}" for row in rows)
    assert len(rows) == 2  # one for the IP, one for the email
    assert all(len(row.key_hash) == 64 for row in rows)
    for raw in ("secret.person", "Secret.Person", "198.51.100.23", "hunter2"):
        assert raw not in stored


async def test_expired_counters_are_deleted(client_from: ClientFrom, db: AsyncSession) -> None:
    await client_from("198.51.100.30").post(LOGIN, json=WRONG)
    await shift_windows_back(db, 901)

    await client_from("198.51.100.31").post(
        LOGIN, json={"email": "other@example.com", "password": "wrong-password-1"}
    )

    rows = (await db.execute(select(LoginThrottle))).scalars().all()
    assert len(rows) == 2  # only the new attempt's counters remain


async def test_expired_counters_are_deleted_in_bounded_batches(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(throttle, "EXPIRED_CLEANUP_BATCH_SIZE", 2)
    settings = make_settings()
    for n in range(3):  # six counters: an IP and an email for each attempt
        await reserve_attempt(db, settings, ip=f"198.51.100.{90 + n}", email=f"old{n}@example.com")
        await db.commit()
    await shift_windows_back(db, 901)  # all six expire

    expired_left = []
    for _ in range(4):
        await reserve_attempt(db, settings, ip="198.51.100.99", email="current@example.com")
        await db.commit()
        expired_left.append(len(await counters(db)) - 2)  # minus the two live counters

    # At most one batch (2) per attempt, and repeated attempts clear them all.
    assert expired_left == [4, 2, 0, 0]


# --- Refunds are tied to their window ----------------------------------------------------


async def counters(db: AsyncSession) -> dict[str, tuple[datetime, int]]:
    rows = await db.execute(select(LoginThrottle).execution_options(populate_existing=True))
    return {row.key_hash: (row.window_start, row.attempts) for row in rows.scalars()}


def counter_key(name: str) -> str:
    """The stored key for "ip:<address>" or "account:<email>" under the test secret."""
    return hmac.new(TEST_THROTTLE_SECRET.encode(), name.encode(), hashlib.sha256).hexdigest()


async def test_refund_within_the_same_window_gives_one_attempt_back(db: AsyncSession) -> None:
    settings = make_settings()
    first = await reserve_attempt(db, settings, ip="198.51.100.40", email=EMAIL)
    await db.commit()
    await reserve_attempt(db, settings, ip="198.51.100.40", email=EMAIL)
    await db.commit()
    assert {attempts for _, attempts in (await counters(db)).values()} == {2}

    await refund_attempt(db, first)
    await db.commit()

    assert {attempts for _, attempts in (await counters(db)).values()} == {1}


async def test_refund_from_an_expired_window_leaves_the_new_window_alone(
    db: AsyncSession,
) -> None:
    settings = make_settings()
    # 1. A reservation in window A (say a login that then spends a while in Argon2).
    window_a = await reserve_attempt(db, settings, ip="198.51.100.41", email=EMAIL)
    await db.commit()
    # 2. Window A expires.
    await shift_windows_back(db, 901)
    # 3. Another attempt opens window B for the same IP and email.
    window_b = await reserve_attempt(db, settings, ip="198.51.100.41", email=EMAIL)
    await db.commit()
    before = await counters(db)
    assert {attempts for _, attempts in before.values()} == {1}
    assert {start for _, start in window_a.counters}.isdisjoint(
        {start for _, start in window_b.counters}
    )

    # 4. The window-A login now succeeds and refunds its reservation.
    await refund_attempt(db, window_a)
    await db.commit()

    # 5. Window B's counters are untouched.
    assert await counters(db) == before


async def test_refund_after_expiry_cannot_free_a_throttled_new_window(
    client_from: ClientFrom,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    db: AsyncSession,
) -> None:
    """End to end: an old success must not hand an attacker an extra try in the new window."""
    await make_employee()
    settings = use_settings(login_max_failures_per_account=1)
    old = await reserve_attempt(db, settings, ip="198.51.100.42", email=EMAIL)
    await db.commit()
    await shift_windows_back(db, 901)
    browser = client_from("198.51.100.43")
    assert (await browser.post(LOGIN, json=WRONG)).status_code == 401  # window B: 1 of 1

    await refund_attempt(db, old)
    await db.commit()

    assert_throttled(await browser.post(LOGIN, json=WRONG))  # still exhausted


# --- Keyed hashing (HMAC-SHA256) ---------------------------------------------------------


async def test_counters_are_keyed_with_the_configured_secret(
    client_from: ClientFrom, db: AsyncSession
) -> None:
    await client_from("198.51.100.44").post(LOGIN, json=WRONG)

    stored = set(await counters(db))
    expected = hmac.new(
        TEST_THROTTLE_SECRET.encode(), f"account:{EMAIL}".encode(), hashlib.sha256
    ).hexdigest()
    plain_sha256 = hashlib.sha256(f"account:{EMAIL}".encode()).hexdigest()
    assert expected in stored
    assert plain_sha256 not in stored  # an unkeyed hash could be checked against guesses
    assert TEST_THROTTLE_SECRET not in " ".join(stored)


async def test_a_different_secret_gives_different_counters(db: AsyncSession) -> None:
    first = await reserve_attempt(db, make_settings(), ip="198.51.100.45", email=EMAIL)
    other_secret = make_settings(login_throttle_hash_secret=secrets.token_urlsafe(48))
    second = await reserve_attempt(db, other_secret, ip="198.51.100.45", email=EMAIL)
    await db.commit()

    first_keys = {key for key, _ in first.counters}
    assert first_keys.isdisjoint({key for key, _ in second.counters})
    assert len(await counters(db)) == 4  # old rows simply stop matching and later expire


async def test_logins_fail_closed_without_a_secret(
    client: AsyncClient, use_settings: SettingsSetter
) -> None:
    use_settings(login_throttle_hash_secret=None)

    with pytest.raises(ThrottleNotConfigured):
        await client.post(LOGIN, json=WRONG)


async def test_the_api_refuses_to_start_without_a_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main, "get_settings", lambda: make_settings(login_throttle_hash_secret=None)
    )
    with pytest.raises(RuntimeError, match="LOGIN_THROTTLE_HASH_SECRET is not set"):
        async with main.lifespan(app):
            pass

    monkeypatch.setattr(main, "get_settings", make_settings)
    async with main.lifespan(app):  # starts normally once it is set
        pass


# --- Warning when an account goes over its limit (MRB-SEC-13) -------------------------------


def limit_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == "app.auth.throttle" and record.levelno == logging.WARNING
    ]


async def test_crossing_the_account_limit_logs_one_warning_per_window(
    client_from: ClientFrom,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="app.auth.throttle")
    await make_employee()
    use_settings(login_max_failures_per_account=3)
    for ip in ("198.51.100.101", "198.51.100.102", "198.51.100.103"):
        assert (await client_from(ip).post(LOGIN, json=WRONG)).status_code == 401
    assert limit_warnings(caplog) == []  # at the limit, not over it

    assert_throttled(await client_from("198.51.100.104").post(LOGIN, json=WRONG))
    (first,) = limit_warnings(caplog)

    # Further refused attempts in the same window, even the right password, repeat nothing.
    for ip in ("198.51.100.105", "198.51.100.101"):
        assert_throttled(await client_from(ip).post(LOGIN, json=WRONG))
    assert_throttled(await client_from("198.51.100.105").post(LOGIN, json=RIGHT))
    assert limit_warnings(caplog) == [first]

    # Only the request that crossed the limit is named, and only as the trigger.
    assert first.account_key_prefix == counter_key(f"account:{EMAIL}")[:12]
    assert first.triggering_request_source_ip == "198.51.100.104"
    message = first.getMessage()
    assert "Triggering request's source IP: 198.51.100.104" in message
    assert "may have come from other addresses" in message
    for earlier in ("198.51.100.101", "198.51.100.102", "198.51.100.103"):
        assert earlier not in message

    # A new fixed window can be reported again.
    await shift_windows_back(db, 901)
    for ip in ("198.51.100.106", "198.51.100.107", "198.51.100.108"):
        assert (await client_from(ip).post(LOGIN, json=WRONG)).status_code == 401
    assert_throttled(await client_from("198.51.100.109").post(LOGIN, json=WRONG))
    assert len(limit_warnings(caplog)) == 2
    second = limit_warnings(caplog)[1]
    assert second.account_key_prefix == first.account_key_prefix
    assert second.window_start != first.window_start
    assert second.triggering_request_source_ip == "198.51.100.109"


async def test_the_warning_contains_no_email_password_or_full_key(
    client_from: ClientFrom,
    use_settings: SettingsSetter,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="app.auth.throttle")
    use_settings(login_max_failures_per_account=1)
    attempt = {"email": "Secret.Person@Example.com", "password": "hunter2-very-secret"}
    for ip in ("198.51.100.111", "198.51.100.112"):
        await client_from(ip).post(LOGIN, json=attempt)

    (record,) = limit_warnings(caplog)
    logged = record.getMessage() + " " + " ".join(str(value) for value in vars(record).values())
    for raw in ("secret.person", "Secret.Person", "example.com", "hunter2"):
        assert raw not in logged
    full_key = counter_key("account:secret.person@example.com")
    assert full_key not in logged
    assert full_key[:12] in logged


async def test_a_crossing_that_is_rolled_back_logs_nothing(
    db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="app.auth.throttle")
    settings = make_settings(login_max_failures_per_account=1)
    await reserve_attempt(db, settings, ip="198.51.100.113", email=EMAIL)
    await db.commit()

    crossing = await reserve_attempt(db, settings, ip="198.51.100.114", email=EMAIL)
    assert crossing.account_limit_crossed is not None
    assert limit_warnings(caplog) == []  # reserving never logs; only a committed one is reported
    await db.rollback()

    assert (await counters(db))[counter_key(f"account:{EMAIL}")][1] == 1  # still at the limit
    assert limit_warnings(caplog) == []


# --- Concurrency -------------------------------------------------------------------------


async def test_concurrent_attempts_cannot_exceed_the_limit(
    client_from: ClientFrom,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    count_hashes: Callable[[], int],
) -> None:
    await make_employee()
    use_settings(login_max_failures_per_account=3, login_hash_concurrency=8)

    responses = await asyncio.gather(
        *(client_from(f"203.0.113.{100 + n}").post(LOGIN, json=WRONG) for n in range(10))
    )

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [401] * 3 + [429] * 7
    assert count_hashes() == 3


async def test_concurrent_attempts_log_the_account_limit_warning_once(
    client_from: ClientFrom,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="app.auth.throttle")
    await make_employee()
    use_settings(login_max_failures_per_account=3, login_hash_concurrency=8)

    responses = await asyncio.gather(
        *(client_from(f"203.0.113.{120 + n}").post(LOGIN, json=WRONG) for n in range(10))
    )

    assert sorted(r.status_code for r in responses) == [401] * 3 + [429] * 7
    (warning,) = limit_warnings(caplog)  # exactly one, whichever request crossed
    assert warning.triggering_request_source_ip in {f"203.0.113.{120 + n}" for n in range(10)}


async def test_concurrent_attempts_from_one_ip_cannot_exceed_its_limit(
    client_from: ClientFrom,
    use_settings: SettingsSetter,
    count_hashes: Callable[[], int],
    db: AsyncSession,
) -> None:
    use_settings(
        login_max_failures_per_ip=3, login_max_failures_per_account=100, login_hash_concurrency=8
    )

    responses = await asyncio.gather(
        *(
            client_from("198.51.100.85").post(
                LOGIN, json={"email": f"guess{n}@example.com", "password": "wrong-password-1"}
            )
            for n in range(10)
        )
    )

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [401] * 3 + [429] * 7
    assert count_hashes() == 3
    # The IP's counter, plus one email counter for each of the three attempts allowed.
    stored = await counters(db)
    assert len(stored) == 4
    assert stored[counter_key("ip:198.51.100.85")][1] == 10


async def test_argon2_concurrency_is_bounded_and_overflow_gets_503(
    client_from: ClientFrom,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    monkeypatch: pytest.MonkeyPatch,
    db: AsyncSession,
) -> None:
    await make_employee()
    use_settings(login_hash_concurrency=2, login_hash_queue=1)
    lock = threading.Lock()
    two_running, release = threading.Event(), threading.Event()
    running = peak = 0
    thread_names: set[str] = set()
    real_verify = password_login.verify_password

    def slow_verify(password: str, password_hash: str) -> bool:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
            thread_names.add(threading.current_thread().name)
            if running == 2:
                two_running.set()
        release.wait(timeout=10)
        with lock:
            running -= 1
        return real_verify(password, password_hash)

    monkeypatch.setattr(password_login, "verify_password", slow_verify)

    logins = [
        asyncio.create_task(client_from(f"203.0.113.{200 + n}").post(LOGIN, json=WRONG))
        for n in range(3)  # two run, one waits in the queue
    ]
    try:
        assert await asyncio.to_thread(two_running.wait, 10)
        await asyncio.sleep(0.2)  # give the third time to queue
        overflow = await client_from("203.0.113.250").post(
            LOGIN, json={"email": "late@example.com", "password": "wrong-password-1"}
        )
    finally:
        release.set()
        results = await asyncio.gather(*logins)

    assert overflow.status_code == 503
    assert overflow.json() == BUSY
    assert overflow.headers["Retry-After"] == "1"
    assert [response.status_code for response in results] == [401, 401, 401]
    assert peak == 2
    assert all(name.startswith("argon2") for name in thread_names)
    # The refused attempt was never tried, so it was given back.
    attempts = (await db.execute(select(LoginThrottle.attempts))).scalars().all()
    assert sorted(attempts) == [0, 0, 1, 1, 1, 3]
