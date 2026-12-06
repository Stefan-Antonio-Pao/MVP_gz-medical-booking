from app.database import transaction
from app.errors import ConflictError, NotFoundError, ValidationError
from app.services.audit_service import write_operation_log
from app.services.schedule_service import (
    _ensure_capacity,
    _ensure_no_overlap,
    datetime_text,
    get_day,
    validate_slot_values,
)


def create_template(connection, name, note="", operator="SYSTEM", ip_address=""):
    clean_name = (name or "").strip()
    clean_note = (note or "").strip()
    if not clean_name or len(clean_name) > 100:
        raise ValidationError("模板名称必须为 1–100 个字符")
    if len(clean_note) > 500:
        raise ValidationError("模板备注不能超过 500 个字符")
    now = datetime_text()
    with transaction(connection, immediate=True):
        exists = connection.execute(
            "SELECT 1 FROM slot_template WHERE name = ? COLLATE NOCASE", (clean_name,)
        ).fetchone()
        if exists:
            raise ConflictError("模板名称已存在")
        cursor = connection.execute(
            "INSERT INTO slot_template (name, note, is_active, created_at, updated_at) "
            "VALUES (?, ?, 1, ?, ?)",
            (clean_name, clean_note, now, now),
        )
        template_id = cursor.lastrowid
        write_operation_log(
            connection,
            operator,
            "TEMPLATE_CREATE",
            "slot_template",
            template_id,
            {"name": clean_name},
            ip_address,
            now,
        )
    return connection.execute(
        "SELECT * FROM slot_template WHERE id = ?", (template_id,)
    ).fetchone()


def update_template(
    connection, template_id, name, note="", operator="SYSTEM", ip_address=""
):
    template = _get_template(connection, template_id)
    clean_name = (name or "").strip()
    clean_note = (note or "").strip()
    if not clean_name or len(clean_name) > 100:
        raise ValidationError("模板名称必须为 1–100 个字符")
    if len(clean_note) > 500:
        raise ValidationError("模板备注不能超过 500 个字符")
    with transaction(connection, immediate=True):
        exists = connection.execute(
            "SELECT 1 FROM slot_template WHERE name = ? COLLATE NOCASE AND id <> ?",
            (clean_name, template["id"]),
        ).fetchone()
        if exists:
            raise ConflictError("模板名称已存在")
        now = datetime_text()
        connection.execute(
            "UPDATE slot_template SET name = ?, note = ?, updated_at = ? WHERE id = ?",
            (clean_name, clean_note, now, template["id"]),
        )
        write_operation_log(
            connection,
            operator,
            "TEMPLATE_UPDATE",
            "slot_template",
            template["id"],
            {"name": clean_name},
            ip_address,
            now,
        )
    return _get_template(connection, template["id"])


def _get_template(connection, template_id, active_only=False):
    sql = "SELECT * FROM slot_template WHERE id = ?"
    if active_only:
        sql += " AND is_active = 1"
    row = connection.execute(sql, (template_id,)).fetchone()
    if row is None:
        raise NotFoundError("未找到该时间段模板")
    return row


def add_template_item(
    connection,
    template_id,
    start_time,
    end_time,
    note="",
    sequence=0,
    operator="SYSTEM",
    ip_address="",
):
    template = _get_template(connection, template_id)
    start, end, clean_note, clean_sequence = validate_slot_values(
        start_time, end_time, note, sequence
    )
    with transaction(connection, immediate=True):
        conflict = connection.execute(
            "SELECT start_time, end_time FROM slot_template_item WHERE template_id = ? "
            "AND start_time < ? AND end_time > ? LIMIT 1",
            (template["id"], end, start),
        ).fetchone()
        if conflict:
            raise ConflictError(
                "时间段与模板中的 %s-%s 冲突"
                % (conflict["start_time"], conflict["end_time"])
            )
        now = datetime_text()
        cursor = connection.execute(
            "INSERT INTO slot_template_item "
            "(template_id, start_time, end_time, sequence, note) VALUES (?, ?, ?, ?, ?)",
            (template["id"], start, end, clean_sequence, clean_note),
        )
        item_id = cursor.lastrowid
        write_operation_log(
            connection,
            operator,
            "TEMPLATE_ITEM_CREATE",
            "slot_template_item",
            item_id,
            {"template_id": template["id"], "start_time": start, "end_time": end},
            ip_address,
            now,
        )
    return connection.execute(
        "SELECT * FROM slot_template_item WHERE id = ?", (item_id,)
    ).fetchone()


def update_template_item(
    connection,
    item_id,
    start_time,
    end_time,
    note="",
    sequence=0,
    operator="SYSTEM",
    ip_address="",
):
    item = connection.execute(
        "SELECT * FROM slot_template_item WHERE id = ?", (item_id,)
    ).fetchone()
    if item is None:
        raise NotFoundError("未找到该模板时间段")
    start, end, clean_note, clean_sequence = validate_slot_values(
        start_time, end_time, note, sequence
    )
    with transaction(connection, immediate=True):
        conflict = connection.execute(
            "SELECT start_time, end_time FROM slot_template_item WHERE template_id = ? "
            "AND id <> ? AND start_time < ? AND end_time > ? LIMIT 1",
            (item["template_id"], item["id"], end, start),
        ).fetchone()
        if conflict:
            raise ConflictError(
                "时间段与模板中的 %s-%s 冲突"
                % (conflict["start_time"], conflict["end_time"])
            )
        now = datetime_text()
        connection.execute(
            "UPDATE slot_template_item SET start_time = ?, end_time = ?, sequence = ?, note = ? WHERE id = ?",
            (start, end, clean_sequence, clean_note, item["id"]),
        )
        write_operation_log(
            connection,
            operator,
            "TEMPLATE_ITEM_UPDATE",
            "slot_template_item",
            item["id"],
            {"start_time": start, "end_time": end},
            ip_address,
            now,
        )
    return connection.execute(
        "SELECT * FROM slot_template_item WHERE id = ?", (item["id"],)
    ).fetchone()


def delete_template_item(connection, item_id, operator="SYSTEM", ip_address=""):
    item = connection.execute(
        "SELECT * FROM slot_template_item WHERE id = ?", (item_id,)
    ).fetchone()
    if item is None:
        raise NotFoundError("未找到该模板时间段")
    with transaction(connection, immediate=True):
        connection.execute("DELETE FROM slot_template_item WHERE id = ?", (item["id"],))
        write_operation_log(
            connection,
            operator,
            "TEMPLATE_ITEM_DELETE",
            "slot_template_item",
            item["id"],
            {
                "template_id": item["template_id"],
                "start_time": item["start_time"],
                "end_time": item["end_time"],
            },
            ip_address,
        )


def _source_items_for_day(connection, source_date):
    source = get_day(connection, source_date)
    rows = connection.execute(
        "SELECT start_time, end_time, sequence, note FROM time_slot "
        "WHERE schedule_day_id = ? AND status IN ('AVAILABLE', 'BOOKED') "
        "ORDER BY sequence, start_time",
        (source["id"],),
    ).fetchall()
    return rows


def copy_day_slots(
    connection,
    source_date,
    target_date,
    mode,
    operator="SYSTEM",
    ip_address="",
):
    with transaction(connection, immediate=True):
        items = _source_items_for_day(connection, source_date)
        return _apply_items_locked(
            connection,
            items,
            target_date,
            mode,
            operator,
            ip_address,
            "DAY_SLOTS_COPIED",
            {"source_date": source_date},
        )


def apply_template(
    connection,
    template_id,
    target_date,
    mode,
    operator="SYSTEM",
    ip_address="",
):
    with transaction(connection, immediate=True):
        template = _get_template(connection, template_id, active_only=True)
        items = connection.execute(
            "SELECT start_time, end_time, sequence, note FROM slot_template_item "
            "WHERE template_id = ? ORDER BY sequence, start_time",
            (template["id"],),
        ).fetchall()
        return _apply_items_locked(
            connection,
            items,
            target_date,
            mode,
            operator,
            ip_address,
            "TEMPLATE_APPLIED",
            {"template_id": template["id"], "template_name": template["name"]},
        )


def _apply_items_locked(
    connection,
    items,
    target_date,
    mode,
    operator,
    ip_address,
    action,
    details,
):
    if mode not in ("append", "replace"):
        raise ValidationError("应用模式只能是 append 或 replace")
    if not items:
        raise ValidationError("来源中没有可复制的时间段")
    target = get_day(connection, target_date)
    if target["status"] in ("FINISHED", "CANCELLED"):
        raise ConflictError("终态日期不能应用时间段")
    if mode == "replace":
        history = connection.execute(
            "SELECT 1 FROM booking b JOIN time_slot s ON s.id = b.slot_id "
            "WHERE s.schedule_day_id = ? LIMIT 1",
            (target["id"],),
        ).fetchone()
        if history:
            raise ConflictError("目标日期存在登记历史，不能使用 replace")
        connection.execute(
            "DELETE FROM time_slot WHERE schedule_day_id = ? AND status <> 'BOOKED'",
            (target["id"],),
        )
    _ensure_capacity(connection, target["id"], adding=len(items))
    now = datetime_text()
    created = []
    for item in items:
        _ensure_no_overlap(
            connection,
            target["id"],
            item["start_time"],
            item["end_time"],
        )
        cursor = connection.execute(
            "INSERT INTO time_slot "
            "(schedule_day_id, start_time, end_time, sequence, status, note, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'AVAILABLE', ?, ?, ?)",
            (
                target["id"],
                item["start_time"],
                item["end_time"],
                item["sequence"],
                item["note"],
                now,
                now,
            ),
        )
        created.append(cursor.lastrowid)
    log_details = dict(details)
    log_details.update({"target_date": target["date"], "mode": mode, "count": len(created)})
    write_operation_log(
        connection,
        operator,
        action,
        "schedule_day",
        target["id"],
        log_details,
        ip_address,
        now,
    )
    return len(created)
