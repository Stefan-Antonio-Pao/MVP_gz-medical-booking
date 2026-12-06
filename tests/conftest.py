from pathlib import Path

import pytest

from app import create_app
from app.database import apply_migrations, connect_database


@pytest.fixture
def paths(tmp_path):
    result = {
        "database": tmp_path / "data" / "booking.db",
        "exports": tmp_path / "exports",
        "backups": tmp_path / "backups",
        "logs": tmp_path / "logs",
    }
    for key in ("exports", "backups", "logs"):
        result[key].mkdir()
    result["database"].parent.mkdir()
    apply_migrations(result["database"], Path(__file__).resolve().parents[1] / "migrations")
    return result


@pytest.fixture
def connection(paths):
    value = connect_database(paths["database"])
    yield value
    value.close()


@pytest.fixture
def app(paths):
    app = create_app(
        test_config={
            "DATABASE": str(paths["database"]),
            "EXPORTS_DIR": str(paths["exports"]),
            "BACKUPS_DIR": str(paths["backups"]),
            "LOGS_DIR": str(paths["logs"]),
        }
    )
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def set_csrf(client, token="test-csrf-token"):
    with client.session_transaction() as session:
        session["csrf_token"] = token
    return token

