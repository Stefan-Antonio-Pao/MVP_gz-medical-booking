import logging
import os
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from app.database import connect_database
from app.errors import ConflictError, ValidationError
from app.services.audit_service import write_operation_log


BACKUP_PATTERN = re.compile(r"^booking_[0-9]{8}_[0-9]{6}\.db$")
LOGGER = logging.getLogger(__name__)


def check_integrity(database_path):
    connection = sqlite3.connect(str(database_path))
    try:
        result = connection.execute("PRAGMA integrity_check").fetchone()[0]
        return result
    finally:
        connection.close()


def _cleanup_old_backups(backup_root, retention_days, now):
    cutoff = now - timedelta(days=retention_days)
    removed = []
    for path in backup_root.iterdir():
        if not path.is_file() or not BACKUP_PATTERN.match(path.name):
            continue
        try:
            backup_time = datetime.strptime(path.name, "booking_%Y%m%d_%H%M%S.db")
        except ValueError:
            continue
        if backup_time < cutoff:
            path.unlink()
            removed.append(path.name)
    return removed


def _backup_database_impl(
    database_path,
    backups_dir,
    retention_days=14,
    operator="SYSTEM",
    ip_address="",
    now=None,
):
    current = (now or datetime.now()).replace(microsecond=0)
    root = Path(backups_dir).resolve()
    if not root.is_dir() or not os.access(str(root), os.W_OK):
        raise ValidationError("备份目录不存在或不可写")
    filename = "booking_%s.db" % current.strftime("%Y%m%d_%H%M%S")
    target = (root / filename).resolve()
    if target.parent != root:
        raise ValidationError("备份文件路径无效")
    if target.exists():
        raise ConflictError("同一秒内的备份文件已存在，请稍后重试")
    source = connect_database(database_path)
    backup_valid = False
    try:
        destination = sqlite3.connect(str(target))
        try:
            source.backup(destination)
        finally:
            destination.close()
        if check_integrity(target) != "ok":
            raise ConflictError("备份完整性检查失败")
        backup_valid = True
        removed = _cleanup_old_backups(root, int(retention_days), current)
        write_operation_log(
            source,
            operator,
            "BACKUP_SUCCESS",
            "backup",
            filename,
            {"removed": removed},
            ip_address,
            current.strftime("%Y-%m-%d %H:%M:%S"),
        )
        source.commit()
        LOGGER.info("数据库备份成功：%s", filename)
        return target
    except Exception:
        if not backup_valid and target.exists():
            target.unlink()
        raise
    finally:
        source.close()


def backup_database(
    database_path,
    backups_dir,
    retention_days=14,
    operator="SYSTEM",
    ip_address="",
    now=None,
):
    try:
        return _backup_database_impl(
            database_path,
            backups_dir,
            retention_days,
            operator,
            ip_address,
            now,
        )
    except Exception as exc:
        LOGGER.exception("数据库备份失败：%s", exc.__class__.__name__)
        _record_backup_failure(database_path, operator, ip_address, exc)
        raise


def _record_backup_failure(database_path, operator, ip_address, error):
    try:
        connection = connect_database(database_path)
        try:
            write_operation_log(
                connection,
                operator,
                "BACKUP_FAILED",
                "backup",
                None,
                {"error_type": error.__class__.__name__},
                ip_address,
            )
            connection.commit()
        finally:
            connection.close()
    except Exception:
        return False
    return True


def restore_database(
    database_path,
    backup_path,
    backups_dir,
    retention_days=14,
    operator="LOCAL_ADMIN",
):
    source_path = Path(backup_path).expanduser().resolve()
    if not source_path.is_file():
        raise ValidationError("指定的备份文件不存在")
    if check_integrity(source_path) != "ok":
        raise ValidationError("备份文件完整性检查失败，禁止恢复")
    emergency = backup_database(
        database_path,
        backups_dir,
        retention_days,
        operator=operator,
    )
    target = Path(database_path).resolve()
    temporary = target.with_name(target.name + ".restore-tmp")
    if temporary.exists():
        temporary.unlink()
    source_connection = sqlite3.connect(str(source_path))
    target_connection = sqlite3.connect(str(temporary))
    try:
        try:
            source_connection.backup(target_connection)
        finally:
            target_connection.close()
            source_connection.close()
    except Exception:
        if temporary.exists():
            temporary.unlink()
        raise
    if check_integrity(temporary) != "ok":
        temporary.unlink()
        raise ValidationError("恢复临时数据库完整性检查失败")
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(target) + suffix)
        if sidecar.exists():
            sidecar.unlink()
    os.replace(str(temporary), str(target))
    return emergency
