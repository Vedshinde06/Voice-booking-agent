"""Tests for the one-off scripts/rename_doctors.py (runs on the local _test DB)."""
from sqlalchemy import text

from scripts.rename_doctors import main, rename_doctors

OLD = [
    (1, "Dr. Sneha Shinde", "Physiotherapy", "p1@test.com"),
    (2, "Dr. Rahul Patil", "Dentist", "p2@test.com"),
    (3, "Dr. Atharva Jadhav", "Skin Specialist", "p3@test.com"),
]
NEW = {1: "Dr. Priya Shah", 2: "Dr. Ravi Kumar", 3: "Dr. Maya Singh"}


async def _insert(conn, rows):
    for pid, name, spec, email in rows:
        await conn.execute(
            text(
                "INSERT INTO providers (id, name, specialization, email, is_active, created_at) "
                "VALUES (:id, :name, :spec, :email, true, now())"
            ),
            {"id": pid, "name": name, "spec": spec, "email": email},
        )


async def _snapshot(conn):
    rows = await conn.execute(
        text("SELECT id, name, specialization, email FROM providers ORDER BY id")
    )
    return [tuple(r) for r in rows]


async def test_renames_old_names_and_keeps_everything_else(test_engine):
    async with test_engine.begin() as conn:
        await _insert(conn, OLD)
        report = await rename_doctors(conn)

    async with test_engine.connect() as conn:
        rows = await _snapshot(conn)

    assert rows == [(pid, NEW[pid], spec, email) for pid, _, spec, email in OLD]
    assert report == [
        "provider 1: 'Dr. Sneha Shinde' -> 'Dr. Priya Shah'",
        "provider 2: 'Dr. Rahul Patil' -> 'Dr. Ravi Kumar'",
        "provider 3: 'Dr. Atharva Jadhav' -> 'Dr. Maya Singh'",
    ]


async def test_second_run_is_a_no_op(test_engine):
    async with test_engine.begin() as conn:
        await _insert(conn, OLD)
        await rename_doctors(conn)
    async with test_engine.begin() as conn:
        before = await _snapshot(conn)
        report = await rename_doctors(conn)
        after = await _snapshot(conn)

    assert before == after
    assert all("already" in line and "->" not in line for line in report)


async def test_unexpected_rows_are_skipped(test_engine):
    rows = [
        (1, "Dr. Someone Else", "Physiotherapy", "p1@test.com"),  # unknown name
        (2, "Dr. Rahul Patil", "Cardiology", "p2@test.com"),  # wrong specialty
    ]  # id 3 missing
    async with test_engine.begin() as conn:
        await _insert(conn, rows)
        report = await rename_doctors(conn)
        after = await _snapshot(conn)

    assert after == [tuple(r) for r in rows]
    assert report == [
        "provider 1: unexpected name 'Dr. Someone Else', skipped",
        "provider 2: specialty is 'Cardiology', expected 'Dentist', skipped",
        "provider 3: not found, skipped",
    ]


def test_refuses_without_confirm(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@example.invalid/db")

    assert main([]) == 2
    out = capsys.readouterr().out
    assert "Refusing" in out
    assert "secret" not in out and "example.invalid" not in out
