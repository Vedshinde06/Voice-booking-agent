"""Scripts and helpers must never print database credentials.

Each script's real main() runs with a fake DATABASE_URL carrying a recognisable
fake password; database work is stubbed so nothing connects anywhere. The
captured output must not contain the password, the username, or any
"://user:password@" pattern.
"""
import re
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

FAKE_USER = "leakcanaryuser"
FAKE_PASSWORD = "FAKE-PW-leak-canary-7Q2x"
FAKE_URL = f"postgresql://{FAKE_USER}:{FAKE_PASSWORD}@db.example.invalid:5432/leakdb?sslmode=require"
SAFE_FORM = "postgresql://db.example.invalid:5432/leakdb"

# "://" then "user:password@" (any non-empty user and password).
CREDENTIALS_IN_URL = re.compile(r"://[^\s/@:]+:[^\s/@]+@")


def assert_no_credentials(output: str) -> None:
    assert FAKE_PASSWORD not in output
    assert FAKE_USER not in output
    assert not CREDENTIALS_IN_URL.search(output), output


def _fake_settings(**overrides):
    values = {"database_url": FAKE_URL, "environment": "development", "debug": False}
    values.update(overrides)
    return SimpleNamespace(**values)


@asynccontextmanager
async def _fake_session():
    yield object()


def test_pattern_catches_a_raw_url():
    """Guard against a regex that never matches."""
    with pytest.raises(AssertionError):
        assert_no_credentials(f"Database: {FAKE_URL}")


@pytest.mark.parametrize(
    "url, expected",
    [
        (FAKE_URL, SAFE_FORM),
        (f"postgres://{FAKE_USER}:{FAKE_PASSWORD}@h.example.invalid/d", "postgres://h.example.invalid/d"),
        (f"postgresql+asyncpg://{FAKE_USER}:{FAKE_PASSWORD}@localhost:5432/x", "postgresql+asyncpg://localhost:5432/x"),
        (f"postgresql://h.example.invalid/d?password={FAKE_PASSWORD}", "postgresql://h.example.invalid/d"),
        ("not a url", "<invalid-database-url>"),
        ("", "<invalid-database-url>"),
    ],
)
def test_redact_database_url_drops_user_password_and_query(url, expected):
    from app.core.database import redact_database_url

    redacted = redact_database_url(url)
    assert redacted == expected
    assert_no_credentials(redacted)


async def test_seed_if_empty_prints_masked_url(monkeypatch, capsys):
    import scripts.seed_if_empty as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _fake_settings())
    monkeypatch.setattr(mod, "ensure_tables_exist", AsyncMock())
    monkeypatch.setattr(mod, "seed_data", AsyncMock(return_value=False))
    monkeypatch.setattr(mod, "async_session_maker", _fake_session)
    monkeypatch.setattr(mod, "engine", SimpleNamespace(dispose=AsyncMock()))

    assert await mod.main() == 0
    out = capsys.readouterr().out
    assert f"Database: {SAFE_FORM}" in out
    assert_no_credentials(out)


async def test_reset_and_seed_prints_masked_url(monkeypatch, capsys):
    import scripts.reset_and_seed as mod

    monkeypatch.setattr(sys, "argv", ["reset_and_seed.py", "--yes"])
    monkeypatch.setattr(mod, "get_settings", lambda: _fake_settings())
    monkeypatch.setattr(mod, "reset_database", AsyncMock())
    monkeypatch.setattr(mod, "seed_data", AsyncMock())
    monkeypatch.setattr(mod, "verify_seed", AsyncMock())
    monkeypatch.setattr(mod, "async_session_maker", _fake_session)
    monkeypatch.setattr(mod, "engine", SimpleNamespace(dispose=AsyncMock()))

    await mod.main()
    out = capsys.readouterr().out
    assert f"Database: {SAFE_FORM}" in out
    assert_no_credentials(out)


async def test_check_prod_db_prints_masked_url(monkeypatch, capsys):
    import scripts.check_prod_db as mod

    # Remote host without --allow-remote: prints the URL line, then refuses
    # before any connection is attempted.
    monkeypatch.setenv("DATABASE_URL", FAKE_URL)
    monkeypatch.setattr(sys, "argv", ["check_prod_db.py"])

    assert await mod.main() == 2
    out = capsys.readouterr().out
    assert "db.example.invalid" in out
    assert_no_credentials(out)


def test_rename_doctors_hides_url_in_driver_errors(monkeypatch, capsys):
    import scripts.rename_doctors as mod

    class EngineThatEchoesUrl:
        def begin(self):
            raise RuntimeError(f"could not connect to {FAKE_URL}")

        async def dispose(self):
            pass

    monkeypatch.setenv("DATABASE_URL", FAKE_URL)
    monkeypatch.setattr(mod, "create_async_engine", lambda *a, **k: EngineThatEchoesUrl())

    assert mod.main(["--confirm"]) == 1
    out = capsys.readouterr().out
    assert "RuntimeError" in out
    assert_no_credentials(out)
