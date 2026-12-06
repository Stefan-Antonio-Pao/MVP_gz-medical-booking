import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import current_app, g

from app.errors import BusyError, ConfigurationError


def connect_database(database_path):
    connection = None
    try:
        connection = sqlite3.connect(
            str(database_path),
            timeout=5.0,
            isolation_level=None,
            check_same_thread=True,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection
    except sqlite3.OperationalError as exc:
        if connection is not None:
            connection.close()
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            raise BusyError("系统繁忙，请稍后重试")
        raise ConfigurationError("无法打开数据库：%s" % exc)
    except sqlite3.Error as exc:
        if connection is not None:
            connection.close()
        raise ConfigurationError("无法打开数据库：%s" % exc)


def get_db():
    if "db" not in g:
        g.db = connect_database(current_app.config["DATABASE"])
    return g.db


def close_db(error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


@contextmanager
def transaction(connection, immediate=False):
    try:
        connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
        yield connection
        connection.commit()
    except sqlite3.OperationalError as exc:
        connection.rollback()
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            raise BusyError("系统繁忙，请稍后重试")
        raise
    except Exception:
        connection.rollback()
        raise


def _migration_files(migrations_dir):
    files = []
    for path in Path(migrations_dir).glob("[0-9][0-9][0-9]_*.sql"):
        prefix = path.name.split("_", 1)[0]
        files.append((int(prefix), path))
    return sorted(files, key=lambda item: item[0])


def apply_migrations(database_path, migrations_dir):
    connection = connect_database(database_path)
    try:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migration ("
            "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        applied = {
            row["version"]: row["name"]
            for row in connection.execute("SELECT version, name FROM schema_migration")
        }
        for version, path in _migration_files(migrations_dir):
            expected_name = path.name
            if version in applied:
                if applied[version] != expected_name:
                    raise ConfigurationError(
                        "migration 版本 %s 名称不匹配" % version
                    )
                continue
            sql = path.read_text(encoding="utf-8")
            safe_name = expected_name.replace("'", "''")
            script = (
                "BEGIN IMMEDIATE;\n"
                + sql
                + "\nINSERT INTO schema_migration(version, name, applied_at) "
                + "VALUES (%d, '%s', strftime('%%Y-%%m-%%d %%H:%%M:%%S', 'now', 'localtime'));\n"
                % (version, safe_name)
                + "COMMIT;"
            )
            try:
                connection.executescript(script)
            except sqlite3.Error as exc:
                if connection.in_transaction:
                    connection.rollback()
                raise ConfigurationError(
                    "执行 migration %s 失败：%s" % (expected_name, exc)
                )
        result = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise ConfigurationError("数据库完整性检查失败：%s" % result)
    finally:
        connection.close()


def init_app(app):
    app.teardown_appcontext(close_db)
