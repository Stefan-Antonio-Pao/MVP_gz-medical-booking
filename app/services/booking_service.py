import secrets
import sqlite3
from datetime import datetime

from app.database import connect_database, transaction
from app.errors import (
    ConflictError,
    IdempotencyConflictError,
    NotFoundError,
    SlotUnavailableError,
    ValidationError,
)
from app.services.audit_service import write_operation_log
from app.services.schedule_service import datetime_text


BOOKING_FIELDS = (
    "patient_name",
    "patient_identifier",
    "department",
    "phone",
    "remarks",
)
FIELD_LIMITS = {
    "patient_name": (1, 50, "姓名"),
    "patient_identifier": (1, 50, "人员编号"),
    "department": (0, 100, "部门"),
    "phone": (0, 30, "联系电话"),
    "remarks": (0, 500, "备注"),
}


def generate_request_token():
    return secrets.token_urlsafe(32)


def _normalize_booking_data(data):
    cleaned = {}
    field_errors = {}
    for field in BOOKING_FIELDS:
        value = (data.get(field) or "").strip()
        minimum, maximum, label = FIELD_LIMITS[field]
        if len(value) < minimum:
            field_errors[field] = "%s为必填项" % label
        elif len(value) > maximum:
            field_errors[field] = "%s不能超过 %d 个字符" % (label, maximum)
        cleaned[field] = value
    if field_errors:
        raise ValidationError("请修正登记信息", field_errors=field_errors)
    return cleaned


def _get_existing_by_token(connection, token):
    return connection.execute(
        "SELECT b.*, s.schedule_day_id, s.start_time, s.end_time, d.date "
        "FROM booking b JOIN time_slot s ON s.id = b.slot_id "
        "JOIN schedule_day d ON d.id = s.schedule_day_id WHERE b.request_token = ?",
        (token,),
    ).fetchone()


def _same_request(row, slot_id, cleaned):
    if int(row["slot_id"]) != int(slot_id):
        return False
    return all(row[field] == cleaned[field] for field in BOOKING_FIELDS)


def _generate_confirmation(date_text):
    return "MB-%s-%s" % (date_text.replace("-", ""), secrets.token_hex(4).upper())


def _booking_result(connection, booking_id):
    return connection.execute(
        "SELECT b.*, s.start_time, s.end_time, d.date, d.notice "
        "FROM booking b JOIN time_slot s ON s.id = b.slot_id "
        "JOIN schedule_day d ON d.id = s.schedule_day_id WHERE b.id = ?",
        (booking_id,),
    ).fetchone()


def book_slot(
    database_path,
    slot_id,
    request_token,
    data,
    submitted_ip,
    submitted_operator="PUBLIC",
    now=None,
):
    token = (request_token or "").strip()
    if len(token) < 32 or len(token) > 200:
        raise ValidationError("登记请求令牌无效，请返回上一页重新操作")
    try:
        slot_id = int(slot_id)
    except (TypeError, ValueError):
        raise ValidationError("时间段参数无效")
    cleaned = _normalize_booking_data(data)
    current = (now or datetime.now()).replace(microsecond=0)
    current_text = datetime_text(current)
    connection = connect_database(database_path)
    try:
        with transaction(connection, immediate=True):
            existing = _get_existing_by_token(connection, token)
            if existing:
                if not _same_request(existing, slot_id, cleaned):
                    write_operation_log(
                        connection,
                        submitted_operator,
                        "BOOKING_TOKEN_CONFLICT",
                        "booking",
                        existing["id"],
                        {"slot_id": slot_id},
                        submitted_ip,
                        current_text,
                    )
                    raise IdempotencyConflictError("同一登记请求包含了不同信息，请重新开始登记")
                booking_id = existing["id"]
            else:
                slot = connection.execute(
                    "SELECT s.*, d.date, d.status AS day_status, d.registration_open_at, "
                    "d.registration_close_at FROM time_slot s "
                    "JOIN schedule_day d ON d.id = s.schedule_day_id WHERE s.id = ?",
                    (slot_id,),
                ).fetchone()
                if slot is None:
                    raise NotFoundError("未找到该时间段")
                if slot["day_status"] != "OPEN":
                    raise ConflictError("该日期当前未开放登记")
                if slot["registration_open_at"] and current_text < slot["registration_open_at"]:
                    raise ConflictError("尚未到登记开放时间")
                if slot["registration_close_at"] and current_text > slot["registration_close_at"]:
                    raise ConflictError("登记时间已截止")
                if slot["date"] < current.strftime("%Y-%m-%d"):
                    raise ConflictError("过期日期不能登记")
                if slot["status"] != "AVAILABLE":
                    raise SlotUnavailableError("该时间段刚刚已被其他人登记，请重新选择")

                booking_id = None
                for attempt in range(5):
                    confirmation = _generate_confirmation(slot["date"])
                    try:
                        cursor = connection.execute(
                            "INSERT INTO booking "
                            "(slot_id, patient_name, patient_identifier, department, phone, remarks, "
                            "confirmation_number, request_token, status, submitted_operator, submitted_ip, "
                            "confirmed_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'CONFIRMED', ?, ?, ?, ?)",
                            (
                                slot_id,
                                cleaned["patient_name"],
                                cleaned["patient_identifier"],
                                cleaned["department"],
                                cleaned["phone"],
                                cleaned["remarks"],
                                confirmation,
                                token,
                                submitted_operator,
                                submitted_ip,
                                current_text,
                                current_text,
                            ),
                        )
                        booking_id = cursor.lastrowid
                        break
                    except sqlite3.IntegrityError as exc:
                        text = str(exc).lower()
                        if "confirmation_number" in text:
                            if attempt < 4:
                                continue
                            raise ConflictError("生成确认号失败，请稍后重试")
                        if "request_token" in text:
                            duplicate = _get_existing_by_token(connection, token)
                            if duplicate and _same_request(duplicate, slot_id, cleaned):
                                booking_id = duplicate["id"]
                                break
                            raise IdempotencyConflictError("登记请求令牌冲突，请重新开始登记")
                        if "slot_id" in text:
                            raise SlotUnavailableError("该时间段刚刚已被其他人登记，请重新选择")
                        raise
                if booking_id is None:
                    raise ConflictError("生成确认号失败，请稍后重试")
                update = connection.execute(
                    "UPDATE time_slot SET status = 'BOOKED', updated_at = ? "
                    "WHERE id = ? AND status = 'AVAILABLE'",
                    (current_text, slot_id),
                )
                if update.rowcount != 1:
                    raise SlotUnavailableError("该时间段刚刚已被其他人登记，请重新选择")
                write_operation_log(
                    connection,
                    submitted_operator,
                    "BOOKING_CONFIRMED",
                    "booking",
                    booking_id,
                    {"slot_id": slot_id, "confirmation_number": confirmation},
                    submitted_ip,
                    current_text,
                )
        return _booking_result(connection, booking_id)
    except ConflictError as exc:
        action = (
            "BOOKING_TOKEN_CONFLICT"
            if isinstance(exc, IdempotencyConflictError)
            else "BOOKING_CONFLICT"
        )
        try:
            with transaction(connection, immediate=True):
                write_operation_log(
                    connection,
                    submitted_operator,
                    action,
                    "time_slot",
                    slot_id,
                    {"error_type": exc.__class__.__name__},
                    submitted_ip,
                    current_text,
                )
        except Exception:
            if connection.in_transaction:
                connection.rollback()
        raise
    finally:
        connection.close()


def get_booking_by_confirmation(connection, confirmation_number):
    row = connection.execute(
        "SELECT b.*, s.start_time, s.end_time, d.date FROM booking b "
        "JOIN time_slot s ON s.id = b.slot_id JOIN schedule_day d ON d.id = s.schedule_day_id "
        "WHERE b.confirmation_number = ?",
        ((confirmation_number or "").strip(),),
    ).fetchone()
    if row is None:
        raise NotFoundError("未找到该登记记录")
    return row


def void_booking(
    connection, booking_id, reason, operator, ip_address="", now=None
):
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 2 or len(clean_reason) > 500:
        raise ValidationError("作废原因必须为 2–500 个字符")
    timestamp = datetime_text(now)
    with transaction(connection, immediate=True):
        booking = connection.execute(
            "SELECT * FROM booking WHERE id = ?", (booking_id,)
        ).fetchone()
        if booking is None:
            raise NotFoundError("未找到该登记记录")
        if booking["status"] == "VOIDED":
            raise ConflictError("该登记记录已经作废")
        connection.execute(
            "UPDATE booking SET status = 'VOIDED', voided_by = ?, voided_at = ?, void_reason = ? "
            "WHERE id = ? AND status = 'CONFIRMED'",
            (operator, timestamp, clean_reason, booking["id"]),
        )
        slot_update = connection.execute(
            "UPDATE time_slot SET status = 'CANCELLED', updated_at = ? WHERE id = ? AND status = 'BOOKED'",
            (timestamp, booking["slot_id"]),
        )
        if slot_update.rowcount != 1:
            raise ConflictError("登记记录与时间段状态不一致，已取消作废操作")
        write_operation_log(
            connection,
            operator,
            "BOOKING_VOIDED",
            "booking",
            booking["id"],
            {"reason": clean_reason, "slot_id": booking["slot_id"]},
            ip_address,
            timestamp,
        )
    return connection.execute("SELECT * FROM booking WHERE id = ?", (booking_id,)).fetchone()
