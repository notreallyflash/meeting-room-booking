"""The DATABASE_URL checker: every rule, and that it never reveals the URL. Fake values only."""

import pytest

from app import check_database_url as tool

USER = "fake_owner"
PASSWORD = "Fake_Pw_9f3k2Xq"
HOST = "ep-quiet-sky-a1b2c3d4.eu-central-1.aws.neon.tech"
POOLED = "ep-quiet-sky-a1b2c3d4-pooler.eu-central-1.aws.neon.tech"
DB = "fakedb"
GOOD = f"postgresql+asyncpg://{USER}:{PASSWORD}@{HOST}/{DB}?ssl=verify-full"
SECRET_PARTS = (USER, PASSWORD, "quiet-sky", "a1b2c3d4", DB)


def failed(url: str) -> set[str]:
    return {check.rule for check in tool.check_database_url(url) if not check.ok}


def test_the_expected_form_passes_every_check() -> None:
    checks = tool.check_database_url(GOOD)
    assert all(check.ok for check in checks)
    assert "the driver receives ssl=verify-full" in {check.rule for check in checks}


def test_an_explicit_5432_port_is_accepted() -> None:
    assert failed(GOOD.replace(HOST, f"{HOST}:5432")) == set()


@pytest.mark.parametrize(
    ("url", "rule"),
    [
        # Scheme: as Neon prints it, and the Heroku-style short form.
        (GOOD.replace("postgresql+asyncpg://", "postgresql://"), "scheme is postgresql+asyncpg"),
        (GOOD.replace("postgresql+asyncpg://", "postgres://"), "scheme is postgresql+asyncpg"),
        # Pooled endpoint.
        (GOOD.replace(HOST, POOLED), "direct endpoint, not the pooler"),
        (GOOD.replace(HOST, "db.example.com"), "host is a Neon endpoint (ep-....neon.tech)"),
        (GOOD.replace(HOST, f"{HOST}:6543"), "port is the default (5432)"),
        # The query lost or glued onto the database name: asyncpg would use sslmode=prefer.
        (GOOD.removesuffix("?ssl=verify-full"), "query has ssl=verify-full"),
        (GOOD.replace("?ssl=", "&ssl="), "database name is a plain name"),
        (GOOD.replace("?ssl=verify-full", "%3Fssl%3Dverify-full"), "database name is a plain name"),
        (GOOD.replace(f"/{DB}?", "/?"), "database name is a plain name"),
        # Weaker or misspelled modes.
        (GOOD.replace("verify-full", "require"), "query has ssl=verify-full"),
        (GOOD.replace("verify-full", "verify-ca"), "query has ssl=verify-full"),
        (GOOD.replace("verify-full", "prefer"), "query has ssl=verify-full"),
        (GOOD.replace("verify-full", "VERIFY-FULL"), "query has ssl=verify-full"),
        (GOOD.replace("?ssl=", "?SSL="), "query has ssl=verify-full"),
        # Extra parameters, including the CA bundle put in the wrong place.
        (GOOD + "&sslmode=require", "query has nothing else"),
        (GOOD + "&channel_binding=require", "query has nothing else"),
        (GOOD + "&sslrootcert=/etc/ssl/certs/ca-certificates.crt", "query has nothing else"),
        # Credentials.
        (GOOD.replace(f":{PASSWORD}@", "@"), "password present"),
        (GOOD.replace(f"{USER}:{PASSWORD}@", ""), "user name present"),
        # Paste accidents.
        (GOOD + "\n", "one line, no spaces or quotes"),
        (f'"{GOOD}"', "one line, no spaces or quotes"),
        (f" {GOOD}", "one line, no spaces or quotes"),
        (
            GOOD + " PGSSLROOTCERT=/etc/ssl/certs/ca-certificates.crt",
            "one line, no spaces or quotes",
        ),
    ],
)
def test_each_mistake_fails_its_rule(url: str, rule: str) -> None:
    assert rule in failed(url)


@pytest.mark.parametrize(
    "url",
    [
        f"DATABASE_URL={GOOD}",
        GOOD.replace(HOST, f"{HOST}:54x2"),
        "",
        f"{USER}:{PASSWORD}@{HOST}/{DB}",
    ],
)
def test_text_that_is_not_a_usable_url_fails(url: str) -> None:
    checks = tool.check_database_url(url)
    assert not all(check.ok for check in checks)


@pytest.mark.parametrize(
    "url",
    [
        GOOD,
        GOOD.replace(HOST, POOLED).replace("?ssl=", "&ssl="),
        GOOD.replace(HOST, f"{HOST}:54x2"),
        f'"{GOOD}&sslmode=require"',
        GOOD.replace("postgresql+asyncpg", "postgres"),
    ],
)
def test_the_output_never_contains_any_part_of_the_url(
    url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prompts: list[str] = []
    monkeypatch.setattr(tool.getpass, "getpass", lambda prompt: prompts.append(prompt) or url)
    status = tool.main([])
    output = capsys.readouterr()
    assert prompts == ["DATABASE_URL (input hidden): "]  # read hidden, not from argv
    for part in SECRET_PARTS:
        assert part not in output.out and part not in output.err
    assert status == (0 if url == GOOD else 1)


def test_it_can_read_the_environment_instead_of_prompting(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", GOOD)
    monkeypatch.setattr(tool.getpass, "getpass", lambda prompt: pytest.fail("prompted"))
    assert tool.main(["--env"]) == 0
    out = capsys.readouterr().out
    assert "All checks passed." in out
    assert all(part not in out for part in SECRET_PARTS)

    monkeypatch.delenv("DATABASE_URL")
    assert tool.main(["--env"]) == 1


def test_the_url_is_never_accepted_as_a_command_line_argument() -> None:
    with pytest.raises(SystemExit):
        tool.main([GOOD])


def test_the_local_ca_bundle_state_never_shows_its_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    bundle = tmp_path / "bundle.pem"
    bundle.write_text("x")
    monkeypatch.setenv("PGSSLROOTCERT", str(bundle))
    assert tool.local_root_cert_state() == "set, file readable"
    monkeypatch.setenv("PGSSLROOTCERT", str(tmp_path / "missing.pem"))
    assert "NOT readable" in tool.local_root_cert_state()
    monkeypatch.delenv("PGSSLROOTCERT")
    assert tool.local_root_cert_state().startswith("unset")
