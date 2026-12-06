import sqlite3
from pathlib import Path

import pytest

from app.database import apply_migrations, connect_database
from app.errors import ConfigurationError


def test_empty_database_initializes_and_migrations_are_idempotent(tmp_path):
    database = tmp_path / "booking.db"
    migrations = Path(__file__).resolve().parents[1] / "migrations"
    apply_migrations(database, migrations)
    apply_migrations(database, migrations)
    connection = connect_database(database)
    try:
        assert connection.execute("SELECT COUNT(*) FROM schema_migration").fetchone()[0] == 1
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        connection.close()


def test_database_constraints_are_real(connection):
    now = "2099-01-01 00:00:00"
    connection.execute(
        "INSERT INTO schedule_day (date, capacity, status, notice, created_at, updated_at) "
        "VALUES ('2099-01-02', 1, 'DRAFT', '', ?, ?)",
        (now, now),
    )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO schedule_day (date, capacity, status, notice, created_at, updated_at) "
            "VALUES ('2099-01-02', 1, 'DRAFT', '', ?, ?)",
            (now, now),
        )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO time_slot (schedule_day_id, start_time, end_time, sequence, status, note, created_at, updated_at) "
            "VALUES (9999, '08:00', '08:30', 1, 'AVAILABLE', '', ?, ?)",
            (now, now),
        )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO schedule_day (date, capacity, status, notice, created_at, updated_at) "
            "VALUES ('2099-01-03', 0, 'DRAFT', '', ?, ?)",
            (now, now),
        )


def test_failed_migration_rolls_back(tmp_path):
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_bad.sql").write_text(
        "CREATE TABLE should_rollback(id INTEGER); THIS IS INVALID;", encoding="utf-8"
    )
    database = tmp_path / "bad.db"
    with pytest.raises(ConfigurationError):
        apply_migrations(database, migrations)
    raw = sqlite3.connect(str(database))
    try:
        assert raw.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE name = 'should_rollback'"
        ).fetchone()[0] == 0
    finally:
        raw.close()

