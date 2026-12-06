from datetime import datetime

from app.database import transaction
from app.errors import ConflictError, NotFoundError, ValidationError
from app.services.audit_service import write_operation_log


DAY_STATUSES = ("DRAFT", "OPEN", "CLOSED", "FINISHED", "CANCELLED")
SLOT_STATUSES = ("AVAILABLE", "BOOKED", "DISABLED", "CANCELLED")
ALLOWED_DAY_TRANSITIONS = {
    "DRAFT": ("OPEN", "CANCELLED"),
    "OPEN": ("CLOSED", "FINISHED", "CANCELLED"),
    "CLOSED": ("OPEN", "FINISHED", "CANCELLED"),
    "FINISHED": (),
    "CANCELLED": (),
}


def local_now():
    return datetime.now().replace(microsecond=0)


def datetime_text(value=None):
    return (value or local_now()).strftime("%Y-%m-%d %H:%M:%S")


def validate_date(value):
    text = (value or "").strip()
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise ValidationError("日期必须使用 YYYY-MM-DD 格式")
    if parsed.strftime("%Y-%m-%d") != text:
        raise ValidationError("日期无效")
    return text


def validate_time(value, field_name="时间"):
    text = (value or "").strip()
    try:
        parsed = datetime.strptime(text, "%H:%M")
    except ValueError:
        raise ValidationError("%s必须使用 HH:MM 格式" % field_name)
    if parsed.strftime("%H:%M") != text:
        raise ValidationError("%s无效" % field_name)
    return text


def validate_window(value, field_name):
    text = (value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        raise ValidationError("%s必须使用 YYYY-MM-DD HH:MM:SS 格式" % field_name)
    if parsed.strftime("%Y-%m-%d %H:%M:%S") != text:
        raise ValidationError("%s无效" % field_name)
    return text


def validate_capacity(value):
    try:
        capacity = int(value)
    except (TypeError, ValueError):
        raise ValidationError("每日容量必须是正整数")
    if capacity <= 0:
        raise ValidationError("每日容量必须是正整数")
    return capacity


def validate_slot_values(start_time, end_time, note="", sequence=0):
    start = validate_time(start_time, "开始时间")
    end = validate_time(end_time, "结束时间")
    if start >= end:
        raise ValidationError("开始时间必须早于结束时间")
    clean_note = (note or "").strip()
    if len(clean_note) > 200:
        raise ValidationError("时间段备注不能超过 200 个字符")
    try:
        clean_sequence = int(sequence)
    except (TypeError, ValueError):
        raise ValidationError("排序值必须是整数")
    return start, end, clean_note, clean_sequence


def get_day(connection, date_text):
    date_text = validate_date(date_text)
    row = connection.execute(
        "SELECT * FROM schedule_day WHERE date = ?", (date_text,)
    ).fetchone()
    if row is None:
        raise NotFoundError("未找到该体检日期")
    return row


def get_day_by_id(connection, day_id):
    row = connection.execute(
        "SELECT * FROM schedule_day WHERE id = ?", (day_id,)
    ).fetchone()
    if row is None:
        raise NotFoundError("未找到该体检日期")
    return row


def create_day(
    connection,
    date,
    capacity=8,
    registration_open_at=None,
    registration_close_at=None,
    notice="",
    operator="SYSTEM",
    ip_address="",
):
    date_text = validate_date(date)
    clean_capacity = validate_capacity(capacity)
    open_at = validate_window(registration_open_at, "登记开放时间")
    close_at = validate_window(registration_close_at, "登记关闭时间")
    if open_at and close_at and open_at >= close_at:
        raise ValidationError("登记开放时间必须早于关闭时间")
    clean_notice = (notice or "").strip()
    if len(clean_notice) > 1000:
        raise ValidationError("日期公告不能超过 1000 个字符")
    now = datetime_text()
    with transaction(connection, immediate=True):
        exists = connection.execute(
            "SELECT 1 FROM schedule_day WHERE date = ?", (date_text,)
        ).fetchone()
        if exists:
            raise ConflictError("该体检日期已存在")
        cursor = connection.execute(
            "INSERT INTO schedule_day "
            "(date, capacity, status, registration_open_at, registration_close_at, notice, created_at, updated_at) "
            "VALUES (?, ?, 'DRAFT', ?, ?, ?, ?, ?)",
            (date_text, clean_capacity, open_at, close_at, clean_notice, now, now),
        )
        day_id = cursor.lastrowid
        write_operation_log(
            connection,
            operator,
            "DAY_CREATE",
            "schedule_day",
            day_id,
            {"date": date_text, "capacity": clean_capacity},
            ip_address,
            now,
        )
    return get_day_by_id(connection, day_id)


def _active_slot_count(connection, day_id):
    return connection.execute(
        "SELECT COUNT(*) FROM time_slot WHERE schedule_day_id = ? "
        "AND status IN ('AVAILABLE', 'BOOKED')",
        (day_id,),
    ).fetchone()[0]


def _confirmed_booking_count(connection, day_id):
    return connection.execute(
        "SELECT COUNT(*) FROM booking b JOIN time_slot s ON s.id = b.slot_id "
        "WHERE s.schedule_day_id = ? AND b.status = 'CONFIRMED'",
        (day_id,),
    ).fetchone()[0]


def update_day(
    connection,
    date,
    capacity,
    registration_open_at=None,
    registration_close_at=None,
    notice="",
    operator="SYSTEM",
    ip_address="",
):
    day = get_day(connection, date)
    clean_capacity = validate_capacity(capacity)
    open_at = validate_window(registration_open_at, "登记开放时间")
    close_at = validate_window(registration_close_at, "登记关闭时间")
    if open_at and close_at and open_at >= close_at:
        raise ValidationError("登记开放时间必须早于关闭时间")
    clean_notice = (notice or "").strip()
    if len(clean_notice) > 1000:
        raise ValidationError("日期公告不能超过 1000 个字符")
    with transaction(connection, immediate=True):
        fresh_day = get_day_by_id(connection, day["id"])
        if fresh_day["status"] in ("FINISHED", "CANCELLED"):
            raise ConflictError("终态日期不能修改")
        active_count = _active_slot_count(connection, fresh_day["id"])
        confirmed_count = _confirmed_booking_count(connection, fresh_day["id"])
        if clean_capacity < active_count or clean_capacity < confirmed_count:
            raise ConflictError("容量不能低于当前有效时间段数或已确认登记数")
        now = datetime_text()
        connection.execute(
            "UPDATE schedule_day SET capacity = ?, registration_open_at = ?, "
            "registration_close_at = ?, notice = ?, updated_at = ? WHERE id = ?",
            (clean_capacity, open_at, close_at, clean_notice, now, fresh_day["id"]),
        )
        write_operation_log(
            connection,
            operator,
            "DAY_UPDATE",
            "schedule_day",
            fresh_day["id"],
            {"date": fresh_day["date"], "capacity": clean_capacity},
            ip_address,
            now,
        )
    return get_day_by_id(connection, day["id"])


def _overlap(connection, day_id, start_time, end_time, exclude_slot_id=None):
    sql = (
        "SELECT id, start_time, end_time FROM time_slot "
        "WHERE schedule_day_id = ? AND status IN ('AVAILABLE', 'BOOKED') "
        "AND start_time < ? AND end_time > ?"
    )
    params = [day_id, end_time, start_time]
    if exclude_slot_id is not None:
        sql += " AND id <> ?"
        params.append(exclude_slot_id)
    sql += " ORDER BY start_time LIMIT 1"
    return connection.execute(sql, params).fetchone()


def _ensure_no_overlap(connection, day_id, start_time, end_time, exclude_slot_id=None):
    conflict = _overlap(connection, day_id, start_time, end_time, exclude_slot_id)
    if conflict:
        raise ConflictError(
            "时间段与现有时间段 %s-%s 冲突"
            % (conflict["start_time"], conflict["end_time"])
        )


def _ensure_capacity(connection, day_id, adding=1):
    day = get_day_by_id(connection, day_id)
    if _active_slot_count(connection, day_id) + adding > day["capacity"]:
        raise ConflictError("新增或恢复时间段后将超过当日容量")


def add_slot(
    connection,
    date,
    start_time,
    end_time,
    note="",
    sequence=0,
    operator="SYSTEM",
    ip_address="",
):
    day = get_day(connection, date)
    start, end, clean_note, clean_sequence = validate_slot_values(
        start_time, end_time, note, sequence
    )
    with transaction(connection, immediate=True):
        fresh_day = get_day_by_id(connection, day["id"])
        if fresh_day["status"] in ("FINISHED", "CANCELLED"):
            raise ConflictError("终态日期不能新增时间段")
        _ensure_no_overlap(connection, fresh_day["id"], start, end)
        _ensure_capacity(connection, fresh_day["id"])
        now = datetime_text()
        cursor = connection.execute(
            "INSERT INTO time_slot "
            "(schedule_day_id, start_time, end_time, sequence, status, note, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'AVAILABLE', ?, ?, ?)",
            (fresh_day["id"], start, end, clean_sequence, clean_note, now, now),
        )
        slot_id = cursor.lastrowid
        write_operation_log(
            connection,
            operator,
            "SLOT_CREATE",
            "time_slot",
            slot_id,
            {"date": fresh_day["date"], "start_time": start, "end_time": end},
            ip_address,
            now,
        )
    return connection.execute("SELECT * FROM time_slot WHERE id = ?", (slot_id,)).fetchone()


def get_slot(connection, slot_id):
    row = connection.execute("SELECT * FROM time_slot WHERE id = ?", (slot_id,)).fetchone()
    if row is None:
        raise NotFoundError("未找到该时间段")
    return row


def edit_slot(
    connection,
    slot_id,
    start_time,
    end_time,
    note="",
    sequence=0,
    operator="SYSTEM",
    ip_address="",
):
    slot = get_slot(connection, slot_id)
    start, end, clean_note, clean_sequence = validate_slot_values(
        start_time, end_time, note, sequence
    )
    with transaction(connection, immediate=True):
        fresh_slot = get_slot(connection, slot["id"])
        if fresh_slot["status"] == "BOOKED":
            raise ConflictError("已登记时间段不能编辑")
        if fresh_slot["status"] == "CANCELLED":
            raise ConflictError("已取消时间段不能编辑")
        if fresh_slot["status"] == "AVAILABLE":
            _ensure_no_overlap(
                connection,
                fresh_slot["schedule_day_id"],
                start,
                end,
                fresh_slot["id"],
            )
        now = datetime_text()
        connection.execute(
            "UPDATE time_slot SET start_time = ?, end_time = ?, sequence = ?, note = ?, updated_at = ? "
            "WHERE id = ?",
            (start, end, clean_sequence, clean_note, now, fresh_slot["id"]),
        )
        write_operation_log(
            connection,
            operator,
            "SLOT_UPDATE",
            "time_slot",
            fresh_slot["id"],
            {"start_time": start, "end_time": end},
            ip_address,
            now,
        )
    return get_slot(connection, slot["id"])


def change_slot_status(
    connection, slot_id, new_status, operator="SYSTEM", ip_address=""
):
    slot = get_slot(connection, slot_id)
    if new_status not in SLOT_STATUSES:
        raise ValidationError("时间段状态无效")
    allowed = {
        "AVAILABLE": ("DISABLED", "CANCELLED"),
        "DISABLED": ("AVAILABLE", "CANCELLED"),
        "BOOKED": (),
        "CANCELLED": (),
    }
    with transaction(connection, immediate=True):
        fresh_slot = get_slot(connection, slot["id"])
        if new_status not in allowed[fresh_slot["status"]]:
            raise ConflictError(
                "不允许从 %s 变更为 %s" % (fresh_slot["status"], new_status)
            )
        if new_status == "AVAILABLE":
            _ensure_no_overlap(
                connection,
                fresh_slot["schedule_day_id"],
                fresh_slot["start_time"],
                fresh_slot["end_time"],
                fresh_slot["id"],
            )
            _ensure_capacity(connection, fresh_slot["schedule_day_id"])
        now = datetime_text()
        connection.execute(
            "UPDATE time_slot SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, now, fresh_slot["id"]),
        )
        action = "SLOT_%s" % new_status
        write_operation_log(
            connection,
            operator,
            action,
            "time_slot",
            fresh_slot["id"],
            {"old_status": fresh_slot["status"], "new_status": new_status},
            ip_address,
            now,
        )
    return get_slot(connection, slot["id"])


def _validate_day_can_open(connection, day, now=None):
    current = now or local_now()
    if day["date"] < current.strftime("%Y-%m-%d"):
        raise ConflictError("过期日期不能开放")
    if day["registration_open_at"] and day["registration_close_at"]:
        if day["registration_open_at"] >= day["registration_close_at"]:
            raise ConflictError("登记开放时间必须早于关闭时间")
    count = _active_slot_count(connection, day["id"])
    available_count = connection.execute(
        "SELECT COUNT(*) FROM time_slot WHERE schedule_day_id = ? AND status = 'AVAILABLE'",
        (day["id"],),
    ).fetchone()[0]
    if available_count < 1:
        raise ConflictError("至少需要一个可登记时间段才能开放")
    if count > day["capacity"]:
        raise ConflictError("有效时间段数量超过当日容量")
    rows = connection.execute(
        "SELECT id, start_time, end_time FROM time_slot WHERE schedule_day_id = ? "
        "AND status IN ('AVAILABLE', 'BOOKED') ORDER BY start_time, end_time",
        (day["id"],),
    ).fetchall()
    previous = None
    for row in rows:
        if previous and row["start_time"] < previous["end_time"]:
            raise ConflictError("日期中存在重叠时间段")
        previous = row


def transition_day(
    connection,
    date,
    new_status,
    reason="",
    operator="SYSTEM",
    ip_address="",
    now=None,
):
    day = get_day(connection, date)
    if new_status not in DAY_STATUSES:
        raise ValidationError("日期状态无效")
    clean_reason = (reason or "").strip()
    if new_status == "CANCELLED" and len(clean_reason) < 2:
        raise ValidationError("取消日期时必须填写至少 2 个字符的原因")
    timestamp = datetime_text(now)
    with transaction(connection, immediate=True):
        fresh_day = get_day_by_id(connection, day["id"])
        if new_status not in ALLOWED_DAY_TRANSITIONS[fresh_day["status"]]:
            raise ConflictError(
                "不允许从 %s 变更为 %s" % (fresh_day["status"], new_status)
            )
        if new_status == "OPEN":
            _validate_day_can_open(connection, fresh_day, now)
        if new_status == "CANCELLED":
            connection.execute(
                "UPDATE time_slot SET status = 'CANCELLED', updated_at = ? "
                "WHERE schedule_day_id = ? AND status = 'AVAILABLE'",
                (timestamp, fresh_day["id"]),
            )
        connection.execute(
            "UPDATE schedule_day SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, timestamp, fresh_day["id"]),
        )
        write_operation_log(
            connection,
            operator,
            "DAY_STATUS_CHANGE",
            "schedule_day",
            fresh_day["id"],
            {
                "date": fresh_day["date"],
                "old_status": fresh_day["status"],
                "new_status": new_status,
                "reason": clean_reason,
            },
            ip_address,
            timestamp,
        )
    return get_day_by_id(connection, day["id"])
