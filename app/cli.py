import getpass
import sys
from pathlib import Path

import click
from flask import current_app
from werkzeug.security import generate_password_hash

from app.database import apply_migrations, connect_database
from app.services.audit_service import write_operation_log
from app.services.backup_service import backup_database, check_integrity, restore_database
from app.services.schedule_service import datetime_text


def _migrations_dir():
    return Path(__file__).resolve().parent.parent / "migrations"


def _read_password(confirm=True):
    first = getpass.getpass("管理员密码：")
    if len(first) < 10:
        raise click.ClickException("密码至少需要 10 个字符")
    if confirm:
        second = getpass.getpass("再次输入密码：")
        if first != second:
            raise click.ClickException("两次输入的密码不一致")
    return first


def register_cli(app):
    @app.cli.command("init-db")
    def init_db_command():
        """Initialize or upgrade the database."""
        apply_migrations(current_app.config["DATABASE"], _migrations_dir())
        click.echo("数据库初始化和 migration 检查完成。")

    @app.cli.command("create-admin")
    @click.argument("username")
    def create_admin_command(username):
        """Create the first or an additional administrator."""
        clean_username = username.strip()
        if not clean_username or len(clean_username) > 50:
            raise click.ClickException("用户名必须为 1–50 个字符")
        password = _read_password()
        connection = connect_database(current_app.config["DATABASE"])
        try:
            now = datetime_text()
            exists = connection.execute(
                "SELECT 1 FROM admin_user WHERE username = ? COLLATE NOCASE", (clean_username,)
            ).fetchone()
            if exists:
                raise click.ClickException("管理员用户名已存在")
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "INSERT INTO admin_user "
                "(username, password_hash, is_active, created_at, updated_at) VALUES (?, ?, 1, ?, ?)",
                (clean_username, generate_password_hash(password), now, now),
            )
            write_operation_log(
                connection,
                "LOCAL_ADMIN",
                "ADMIN_CREATE",
                "admin_user",
                cursor.lastrowid,
                {"username": clean_username},
                "127.0.0.1",
                now,
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        click.echo("管理员 %s 已创建。" % clean_username)

    @app.cli.command("reset-admin-password")
    @click.argument("username")
    def reset_admin_password_command(username):
        password = _read_password()
        connection = connect_database(current_app.config["DATABASE"])
        try:
            row = connection.execute(
                "SELECT id FROM admin_user WHERE username = ? COLLATE NOCASE", (username.strip(),)
            ).fetchone()
            if row is None:
                raise click.ClickException("管理员不存在")
            now = datetime_text()
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE admin_user SET password_hash = ?, updated_at = ? WHERE id = ?",
                (generate_password_hash(password), now, row["id"]),
            )
            write_operation_log(
                connection,
                "LOCAL_ADMIN",
                "ADMIN_PASSWORD_RESET",
                "admin_user",
                row["id"],
                {},
                "127.0.0.1",
                now,
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        click.echo("管理员密码已重置。")

    @app.cli.command("set-admin-active")
    @click.argument("username")
    @click.argument("active", type=click.Choice(["yes", "no"]))
    def set_admin_active_command(username, active):
        connection = connect_database(current_app.config["DATABASE"])
        try:
            row = connection.execute(
                "SELECT id FROM admin_user WHERE username = ? COLLATE NOCASE", (username.strip(),)
            ).fetchone()
            if row is None:
                raise click.ClickException("管理员不存在")
            enabled = 1 if active == "yes" else 0
            now = datetime_text()
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE admin_user SET is_active = ?, updated_at = ? WHERE id = ?",
                (enabled, now, row["id"]),
            )
            write_operation_log(
                connection,
                "LOCAL_ADMIN",
                "ADMIN_ACTIVE_CHANGE",
                "admin_user",
                row["id"],
                {"is_active": bool(enabled)},
                "127.0.0.1",
                now,
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        click.echo("管理员状态已更新。")

    @app.cli.command("backup")
    def backup_command():
        try:
            path = backup_database(
                current_app.config["DATABASE"],
                current_app.config["BACKUPS_DIR"],
                current_app.config["BACKUP_RETENTION_DAYS"],
                operator="SCHEDULED_TASK",
                ip_address="127.0.0.1",
            )
        except Exception as exc:
            click.echo("备份失败：%s" % exc, err=True)
            raise click.exceptions.Exit(1)
        click.echo("备份成功：%s" % path)

    @app.cli.command("restore")
    @click.argument("backup_path", type=click.Path(exists=True, dir_okay=False))
    @click.option("--yes", is_flag=True, help="确认服务已停止并执行恢复。")
    def restore_command(backup_path, yes):
        if not yes:
            click.confirm("请确认 Waitress 已停止。恢复前将创建紧急备份，是否继续？", abort=True)
        try:
            emergency = restore_database(
                current_app.config["DATABASE"],
                backup_path,
                current_app.config["BACKUPS_DIR"],
                current_app.config["BACKUP_RETENTION_DAYS"],
            )
            apply_migrations(current_app.config["DATABASE"], _migrations_dir())
            result = check_integrity(current_app.config["DATABASE"])
            if result != "ok":
                raise RuntimeError("恢复后完整性检查失败：%s" % result)
            connection = connect_database(current_app.config["DATABASE"])
            try:
                write_operation_log(
                    connection,
                    "LOCAL_ADMIN",
                    "RESTORE_SUCCESS",
                    "backup",
                    Path(backup_path).name,
                    {"emergency_backup": emergency.name},
                    "127.0.0.1",
                )
                connection.commit()
            finally:
                connection.close()
        except Exception as exc:
            current_app.logger.exception("数据库恢复失败")
            click.echo("恢复失败：%s" % exc, err=True)
            raise click.exceptions.Exit(1)
        current_app.logger.info("数据库恢复成功：%s", Path(backup_path).name)
        click.echo("恢复成功。恢复前紧急备份：%s" % emergency)

    @app.cli.command("integrity-check")
    def integrity_check_command():
        result = check_integrity(current_app.config["DATABASE"])
        click.echo(result)
        if result != "ok":
            sys.exit(1)
