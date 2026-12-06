import os
from datetime import datetime, timedelta

import pytest
from openpyxl import load_workbook

from app.errors import ValidationError
from app.services.backup_service import backup_database, check_integrity, restore_database
from app.services.export_service import EXPORT_HEADERS, create_export, resolve_export_path
from tests.helpers import create_booking


def test_excel_content_and_print_settings(paths, connection):
    booking = create_booking(paths, connection)
    path, count = create_export(
        connection,
        paths["exports"],
        {"date": booking["date"], "include_voided": False},
        "admin",
        now=datetime(2099, 7, 19, 12, 0, 0),
    )
    assert count == 1
    workbook = load_workbook(str(path))
    sheet = workbook.active
    assert [cell.value for cell in sheet[1]] == EXPORT_HEADERS
    assert sheet["B2"].value == booking["patient_name"]
    assert sheet["F2"].value.strftime("%Y-%m-%d") == booking["date"]
    assert sheet["F2"].number_format == "yyyy-mm-dd"
    assert sheet["G2"].number_format == "hh:mm"
    assert sheet["J2"].number_format == "yyyy-mm-dd hh:mm:ss"
    assert sheet.freeze_panes == "A2"
    assert sheet.auto_filter.ref == "A1:L2"
    assert sheet.page_setup.orientation == "landscape"
    assert sheet.page_setup.fitToWidth == 1
    assert sheet.print_title_rows == "$1:$1"
    assert resolve_export_path(paths["exports"], path.name) == path
    with pytest.raises(ValidationError):
        resolve_export_path(paths["exports"], "../secret.txt")


def test_zero_result_workbook_is_valid(paths, connection):
    path, count = create_export(
        connection,
        paths["exports"],
        {"date": "2099-12-31", "include_voided": False},
        "admin",
    )
    assert count == 0
    sheet = load_workbook(str(path)).active
    assert sheet.max_row == 2
    assert "无符合条件" in sheet["A2"].value


def test_export_rejects_invalid_date_range(paths, connection):
    with pytest.raises(ValidationError):
        create_export(
            connection,
            paths["exports"],
            {"date_from": "2099-02-01", "date_to": "2099-01-01"},
            "admin",
        )


def test_backup_uses_sqlite_api_and_retention(paths, connection):
    create_booking(paths, connection)
    old = paths["backups"] / "booking_20000101_000000.db"
    old.write_bytes(b"old")
    old_time = (datetime.now() - timedelta(days=30)).timestamp()
    os.utime(str(old), (old_time, old_time))
    unrelated = paths["backups"] / "keep-me.txt"
    unrelated.write_text("keep", encoding="utf-8")
    path = backup_database(paths["database"], paths["backups"], retention_days=14)
    assert path.is_file()
    assert check_integrity(path) == "ok"
    assert not old.exists()
    assert unrelated.exists()


def test_backup_failure_is_audited(paths, connection):
    moment = datetime(2099, 1, 2, 3, 4, 5)
    backup_database(paths["database"], paths["backups"], now=moment)
    with pytest.raises(Exception):
        backup_database(paths["database"], paths["backups"], now=moment)
    row = connection.execute(
        "SELECT action, details FROM operation_log WHERE action='BACKUP_FAILED' ORDER BY id DESC"
    ).fetchone()
    assert row is not None
    assert "ConflictError" in row["details"]


def test_restore_rejects_corrupt_and_restores_valid_backup(paths, connection):
    create_booking(paths, connection)
    backup = backup_database(
        paths["database"],
        paths["backups"],
        now=datetime(2099, 1, 1, 1, 1, 1),
    )
    corrupt = paths["backups"] / "corrupt.db"
    corrupt.write_bytes(b"not sqlite")
    with pytest.raises(Exception):
        restore_database(paths["database"], corrupt, paths["backups"])
    connection.close()
    sidecar_wal = paths["database"].with_name(paths["database"].name + "-wal")
    sidecar_shm = paths["database"].with_name(paths["database"].name + "-shm")
    sidecar_wal.write_bytes(b"")
    sidecar_shm.write_bytes(b"")
    emergency = restore_database(
        paths["database"],
        backup,
        paths["backups"],
    )
    assert emergency.is_file()
    assert check_integrity(paths["database"]) == "ok"
    assert not sidecar_wal.exists()
    assert not sidecar_shm.exists()
