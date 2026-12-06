from datetime import datetime

from werkzeug.security import check_password_hash

from app.database import connect_database
from app.services.backup_service import backup_database


def _password_answers(monkeypatch, *answers):
    values = iter(answers)
    monkeypatch.setattr("app.cli.getpass.getpass", lambda prompt: next(values))


def test_init_admin_reset_active_integrity_cli(app, paths, monkeypatch):
    runner = app.test_cli_runner()
    initialized = runner.invoke(args=["init-db"])
    assert initialized.exit_code == 0
    assert "migration" in initialized.output

    _password_answers(monkeypatch, "initial-password", "initial-password")
    created = runner.invoke(args=["create-admin", "cliadmin"])
    assert created.exit_code == 0
    assert "已创建" in created.output
    connection = connect_database(paths["database"])
    try:
        user = connection.execute(
            "SELECT * FROM admin_user WHERE username='cliadmin'"
        ).fetchone()
        assert check_password_hash(user["password_hash"], "initial-password")
    finally:
        connection.close()

    _password_answers(monkeypatch, "changed-password", "changed-password")
    reset = runner.invoke(args=["reset-admin-password", "cliadmin"])
    assert reset.exit_code == 0
    assert runner.invoke(args=["set-admin-active", "cliadmin", "no"]).exit_code == 0
    assert runner.invoke(args=["set-admin-active", "cliadmin", "yes"]).exit_code == 0
    connection = connect_database(paths["database"])
    try:
        user = connection.execute(
            "SELECT * FROM admin_user WHERE username='cliadmin'"
        ).fetchone()
        assert user["is_active"] == 1
        assert check_password_hash(user["password_hash"], "changed-password")
    finally:
        connection.close()
    integrity = runner.invoke(args=["integrity-check"])
    assert integrity.exit_code == 0
    assert "ok" in integrity.output


def test_admin_cli_validation_errors(app, monkeypatch):
    runner = app.test_cli_runner()
    _password_answers(monkeypatch, "short")
    assert runner.invoke(args=["create-admin", "admin"]).exit_code != 0
    _password_answers(monkeypatch, "long-password-one", "different-password")
    assert runner.invoke(args=["create-admin", "admin"]).exit_code != 0
    _password_answers(monkeypatch, "long-password-one", "long-password-one")
    assert runner.invoke(args=["create-admin", "admin"]).exit_code == 0
    _password_answers(monkeypatch, "another-password", "another-password")
    assert runner.invoke(args=["create-admin", "admin"]).exit_code != 0
    _password_answers(monkeypatch, "another-password", "another-password")
    assert runner.invoke(args=["reset-admin-password", "missing"]).exit_code != 0
    assert runner.invoke(args=["set-admin-active", "missing", "no"]).exit_code != 0


def test_backup_and_restore_cli(app, paths):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["backup"])
    assert result.exit_code == 0
    assert "备份成功" in result.output
    source = backup_database(
        paths["database"],
        paths["backups"],
        now=datetime(2099, 12, 31, 23, 59, 59),
    )
    restored = runner.invoke(args=["restore", str(source), "--yes"])
    assert restored.exit_code == 0
    assert "恢复成功" in restored.output
    connection = connect_database(paths["database"])
    try:
        assert connection.execute(
            "SELECT COUNT(*) FROM operation_log WHERE action='RESTORE_SUCCESS'"
        ).fetchone()[0] == 1
    finally:
        connection.close()


def test_cli_reports_backup_and_restore_failures(app, monkeypatch, tmp_path):
    runner = app.test_cli_runner()

    def fail_backup(*args, **kwargs):
        raise RuntimeError("backup failed")

    monkeypatch.setattr("app.cli.backup_database", fail_backup)
    failed = runner.invoke(args=["backup"])
    assert failed.exit_code == 1
    assert "备份失败" in failed.output

    invalid = tmp_path / "invalid.db"
    invalid.write_bytes(b"broken")
    restored = runner.invoke(args=["restore", str(invalid), "--yes"])
    assert restored.exit_code == 1
    assert "恢复失败" in restored.output
