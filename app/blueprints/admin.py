from datetime import datetime

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from app.database import get_db, transaction
from app.errors import NotFoundError, ValidationError
from app.security import admin_required, safe_next_url
from app.services.audit_service import write_operation_log
from app.services.backup_service import backup_database
from app.services.booking_service import void_booking
from app.services.export_service import create_export
from app.services.schedule_service import (
    add_slot,
    change_slot_status,
    create_day,
    datetime_text,
    edit_slot,
    get_day,
    transition_day,
    update_day,
    validate_date,
    validate_time,
)
from app.services.template_service import (
    add_template_item,
    apply_template,
    copy_day_slots,
    create_template,
    delete_template_item,
    update_template,
    update_template_item,
)


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _operator():
    return session.get("admin_username", "UNKNOWN")


def _ip():
    return request.remote_addr or ""


def _require_confirmation(message="请勾选确认后再执行该操作"):
    if request.form.get("confirm") != "yes":
        raise ValidationError(message)


@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()[:100]
        password = request.form.get("password") or ""
        connection = get_db()
        user = connection.execute(
            "SELECT * FROM admin_user WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()
        now = datetime_text()
        if user and user["is_active"] and check_password_hash(user["password_hash"], password):
            with transaction(connection, immediate=True):
                connection.execute(
                    "UPDATE admin_user SET last_login_at = ?, updated_at = ? WHERE id = ?",
                    (now, now, user["id"]),
                )
                write_operation_log(
                    connection,
                    user["username"],
                    "ADMIN_LOGIN_SUCCESS",
                    "admin_user",
                    user["id"],
                    {},
                    _ip(),
                    now,
                )
            next_url = safe_next_url(request.form.get("next"))
            session.clear()
            session["admin_id"] = user["id"]
            session["admin_username"] = user["username"]
            session["admin_last_activity"] = now
            return redirect(next_url or url_for("admin.calendar"))
        with transaction(connection, immediate=True):
            write_operation_log(
                connection,
                username or "[空用户名]",
                "ADMIN_LOGIN_FAILED",
                "admin_user",
                None,
                {},
                _ip(),
                now,
            )
        flash("用户名或密码不正确。", "error")
    return render_template(
        "admin/login.html",
        next_url=safe_next_url(request.args.get("next")) or "",
        expired=request.args.get("expired") == "1",
    )


@admin_bp.route("/logout", methods=["POST"])
@admin_required
def logout():
    connection = get_db()
    with transaction(connection, immediate=True):
        write_operation_log(
            connection,
            _operator(),
            "ADMIN_LOGOUT",
            "admin_user",
            session["admin_id"],
            {},
            _ip(),
        )
    session.clear()
    return redirect(url_for("admin.login"))


@admin_bp.route("/")
@admin_bp.route("/calendar")
@admin_required
def calendar():
    month = (request.args.get("month") or "").strip()
    where = ""
    params = []
    if month:
        try:
            datetime.strptime(month, "%Y-%m")
        except ValueError:
            raise ValidationError("月份必须使用 YYYY-MM 格式")
        where = "WHERE substr(d.date, 1, 7) = ?"
        params.append(month)
    days = get_db().execute(
        "SELECT d.*, "
        "SUM(CASE WHEN s.status IN ('AVAILABLE','BOOKED') THEN 1 ELSE 0 END) AS active_count, "
        "SUM(CASE WHEN s.status = 'BOOKED' THEN 1 ELSE 0 END) AS booked_count, "
        "SUM(CASE WHEN s.status = 'AVAILABLE' THEN 1 ELSE 0 END) AS remaining "
        "FROM schedule_day d LEFT JOIN time_slot s ON s.schedule_day_id = d.id "
        + where
        + " GROUP BY d.id ORDER BY d.date DESC",
        params,
    ).fetchall()
    return render_template("admin/calendar.html", days=days, month=month)


@admin_bp.route("/day/create", methods=["GET", "POST"])
@admin_required
def day_create():
    if request.method == "POST":
        day = create_day(
            get_db(),
            request.form.get("date"),
            request.form.get("capacity", 8),
            request.form.get("registration_open_at"),
            request.form.get("registration_close_at"),
            request.form.get("notice"),
            _operator(),
            _ip(),
        )
        flash("体检日期已创建。", "success")
        return redirect(url_for("admin.day_manage", date_text=day["date"]))
    return render_template("admin/day_form.html", day=None)


@admin_bp.route("/day/<date_text>", methods=["GET", "POST"])
@admin_required
def day_manage(date_text):
    connection = get_db()
    if request.method == "POST":
        day = update_day(
            connection,
            date_text,
            request.form.get("capacity"),
            request.form.get("registration_open_at"),
            request.form.get("registration_close_at"),
            request.form.get("notice"),
            _operator(),
            _ip(),
        )
        flash("日期设置已更新。", "success")
        return redirect(url_for("admin.day_manage", date_text=day["date"]))
    day = get_day(connection, date_text)
    slots = connection.execute(
        "SELECT * FROM time_slot WHERE schedule_day_id = ? ORDER BY sequence, start_time",
        (day["id"],),
    ).fetchall()
    return render_template("admin/day_form.html", day=day, slots=slots)


@admin_bp.route("/day/<date_text>/status", methods=["POST"])
@admin_required
def day_status(date_text):
    _require_confirmation("请确认已理解状态变更会立即影响登记")
    day = transition_day(
        get_db(),
        date_text,
        request.form.get("status"),
        request.form.get("reason"),
        _operator(),
        _ip(),
    )
    flash("日期状态已变更为 %s。" % day["status"], "success")
    return redirect(url_for("admin.day_manage", date_text=day["date"]))


@admin_bp.route("/day/<date_text>/copy-slots", methods=["POST"])
@admin_required
def day_copy_slots(date_text):
    _require_confirmation("请确认复制或替换时间段操作")
    count = copy_day_slots(
        get_db(),
        request.form.get("source_date"),
        date_text,
        request.form.get("mode"),
        _operator(),
        _ip(),
    )
    flash("已复制 %d 个时间段。" % count, "success")
    return redirect(url_for("admin.day_manage", date_text=date_text))


@admin_bp.route("/slots", methods=["GET", "POST"])
@admin_required
def slots():
    date_text = (request.values.get("date") or "").strip()
    if not date_text:
        raise ValidationError("请指定日期")
    validate_date(date_text)
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            add_slot(
                get_db(),
                date_text,
                request.form.get("start_time"),
                request.form.get("end_time"),
                request.form.get("note"),
                request.form.get("sequence", 0),
                _operator(),
                _ip(),
            )
            flash("时间段已新增。", "success")
        elif action == "edit":
            edit_slot(
                get_db(),
                request.form.get("slot_id"),
                request.form.get("start_time"),
                request.form.get("end_time"),
                request.form.get("note"),
                request.form.get("sequence", 0),
                _operator(),
                _ip(),
            )
            flash("时间段已更新。", "success")
        elif action in ("disable", "restore", "cancel"):
            if action == "cancel":
                _require_confirmation("请确认取消时间段；取消后不可恢复")
            target = {"disable": "DISABLED", "restore": "AVAILABLE", "cancel": "CANCELLED"}[action]
            change_slot_status(
                get_db(), request.form.get("slot_id"), target, _operator(), _ip()
            )
            flash("时间段状态已更新。", "success")
        else:
            raise ValidationError("时间段操作无效")
        return redirect(url_for("admin.slots", date=date_text))
    day = get_day(get_db(), date_text)
    slot_rows = get_db().execute(
        "SELECT * FROM time_slot WHERE schedule_day_id = ? ORDER BY sequence, start_time",
        (day["id"],),
    ).fetchall()
    return render_template("admin/slots.html", day=day, slots=slot_rows)


@admin_bp.route("/templates", methods=["GET", "POST"])
@admin_required
def templates():
    connection = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "create":
            create_template(
                connection,
                request.form.get("name"),
                request.form.get("note"),
                _operator(),
                _ip(),
            )
            flash("模板已创建。", "success")
        elif action == "add_item":
            add_template_item(
                connection,
                request.form.get("template_id"),
                request.form.get("start_time"),
                request.form.get("end_time"),
                request.form.get("note"),
                request.form.get("sequence", 0),
                _operator(),
                _ip(),
            )
            flash("模板时间段已新增。", "success")
        elif action == "update":
            update_template(
                connection,
                request.form.get("template_id"),
                request.form.get("name"),
                request.form.get("note"),
                _operator(),
                _ip(),
            )
            flash("模板设置已更新。", "success")
        elif action == "update_item":
            update_template_item(
                connection,
                request.form.get("item_id"),
                request.form.get("start_time"),
                request.form.get("end_time"),
                request.form.get("note"),
                request.form.get("sequence", 0),
                _operator(),
                _ip(),
            )
            flash("模板时间段已更新。", "success")
        elif action == "delete_item":
            _require_confirmation("请确认删除该模板时间段")
            delete_template_item(
                connection,
                request.form.get("item_id"),
                _operator(),
                _ip(),
            )
            flash("模板时间段已删除。", "success")
        elif action == "toggle":
            template_id = int(request.form.get("template_id"))
            with transaction(connection, immediate=True):
                row = connection.execute(
                    "SELECT * FROM slot_template WHERE id = ?", (template_id,)
                ).fetchone()
                if row is None:
                    raise NotFoundError("未找到该时间段模板")
                active = 0 if row["is_active"] else 1
                now = datetime_text()
                connection.execute(
                    "UPDATE slot_template SET is_active = ?, updated_at = ? WHERE id = ?",
                    (active, now, template_id),
                )
                write_operation_log(
                    connection,
                    _operator(),
                    "TEMPLATE_ACTIVE_CHANGE",
                    "slot_template",
                    template_id,
                    {"is_active": bool(active)},
                    _ip(),
                    now,
                )
            flash("模板状态已更新。", "success")
        else:
            raise ValidationError("模板操作无效")
        return redirect(url_for("admin.templates"))
    rows = connection.execute(
        "SELECT t.*, COUNT(i.id) AS item_count FROM slot_template t "
        "LEFT JOIN slot_template_item i ON i.template_id = t.id GROUP BY t.id ORDER BY t.name"
    ).fetchall()
    items = connection.execute(
        "SELECT * FROM slot_template_item ORDER BY template_id, sequence, start_time"
    ).fetchall()
    return render_template("admin/templates.html", templates=rows, items=items)


@admin_bp.route("/templates/<int:template_id>/apply", methods=["POST"])
@admin_required
def template_apply(template_id):
    _require_confirmation("请确认应用模板；发生冲突时整个操作将回滚")
    count = apply_template(
        get_db(),
        template_id,
        request.form.get("target_date"),
        request.form.get("mode"),
        _operator(),
        _ip(),
    )
    flash("模板已生成 %d 个时间段。" % count, "success")
    return redirect(url_for("admin.templates"))


def _booking_filters():
    filters = {
        key: (request.args.get(key) or "").strip()
        for key in (
            "name",
            "identifier",
            "department",
            "date",
            "date_from",
            "date_to",
            "status",
            "slot",
            "operator",
        )
    }
    for key in ("date", "date_from", "date_to"):
        if filters[key]:
            validate_date(filters[key])
    if filters["date_from"] and filters["date_to"] and filters["date_from"] > filters["date_to"]:
        raise ValidationError("开始日期不能晚于结束日期")
    if filters["status"] and filters["status"] not in ("CONFIRMED", "VOIDED"):
        raise ValidationError("登记状态筛选无效")
    if filters["slot"]:
        validate_time(filters["slot"], "时间段筛选")
    return filters


def _booking_where(filters):
    clauses = []
    params = []
    mappings = {
        "identifier": ("b.patient_identifier = ?", filters["identifier"]),
        "department": ("b.department = ?", filters["department"]),
        "date": ("d.date = ?", filters["date"]),
        "date_from": ("d.date >= ?", filters["date_from"]),
        "date_to": ("d.date <= ?", filters["date_to"]),
        "status": ("b.status = ?", filters["status"]),
        "slot": ("s.start_time = ?", filters["slot"]),
        "operator": ("b.submitted_operator = ?", filters["operator"]),
    }
    if filters["name"]:
        clauses.append("b.patient_name LIKE ?")
        params.append("%%%s%%" % filters["name"])
    for key, value in mappings.items():
        if filters[key]:
            clauses.append(value[0])
            params.append(value[1])
    return clauses, params


@admin_bp.route("/bookings")
@admin_required
def bookings():
    filters = _booking_filters()
    clauses, params = _booking_where(filters)
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    connection = get_db()
    total = connection.execute(
        "SELECT COUNT(*) FROM booking b JOIN time_slot s ON s.id = b.slot_id "
        "JOIN schedule_day d ON d.id = s.schedule_day_id" + where,
        params,
    ).fetchone()[0]
    rows = connection.execute(
        "SELECT b.*, s.start_time, s.end_time, d.date FROM booking b "
        "JOIN time_slot s ON s.id = b.slot_id JOIN schedule_day d ON d.id = s.schedule_day_id"
        + where
        + " ORDER BY d.date DESC, s.start_time LIMIT 50 OFFSET ?",
        params + [(page - 1) * 50],
    ).fetchall()
    return render_template(
        "admin/bookings.html",
        bookings=rows,
        filters=filters,
        page=page,
        total=total,
        has_next=page * 50 < total,
    )


@admin_bp.route("/booking/<int:booking_id>")
@admin_required
def booking_detail(booking_id):
    booking = get_db().execute(
        "SELECT b.*, s.start_time, s.end_time, d.date FROM booking b "
        "JOIN time_slot s ON s.id = b.slot_id JOIN schedule_day d ON d.id = s.schedule_day_id "
        "WHERE b.id = ?",
        (booking_id,),
    ).fetchone()
    if booking is None:
        raise NotFoundError("未找到该登记记录")
    logs = get_db().execute(
        "SELECT * FROM operation_log WHERE target_type = 'booking' AND target_id = ? ORDER BY id",
        (str(booking_id),),
    ).fetchall()
    return render_template("admin/booking_detail.html", booking=booking, logs=logs)


@admin_bp.route("/booking/<int:booking_id>/void", methods=["POST"])
@admin_required
def booking_void(booking_id):
    _require_confirmation("请确认作废登记；原时间段不会重新放号")
    void_booking(
        get_db(), booking_id, request.form.get("reason"), _operator(), _ip()
    )
    flash("登记记录已受控作废，原时间段不会重新放号。", "success")
    return redirect(url_for("admin.booking_detail", booking_id=booking_id))


@admin_bp.route("/export", methods=["GET", "POST"])
@admin_required
def export():
    if request.method == "POST":
        filters = {
            "date": (request.form.get("date") or "").strip(),
            "date_from": (request.form.get("date_from") or "").strip(),
            "date_to": (request.form.get("date_to") or "").strip(),
            "department": (request.form.get("department") or "").strip(),
            "name": (request.form.get("name") or "").strip(),
            "identifier": (request.form.get("identifier") or "").strip(),
            "include_voided": request.form.get("include_voided") == "1",
        }
        path, count = create_export(
            get_db(),
            current_app.config["EXPORTS_DIR"],
            filters,
            _operator(),
            _ip(),
        )
        flash("已生成包含 %d 条记录的 Excel。" % count, "success")
        return send_file(
            str(path),
            as_attachment=True,
            download_name=path.name,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    return render_template("admin/export.html")


@admin_bp.route("/logs")
@admin_required
def logs():
    filters = {
        key: (request.args.get(key) or "").strip()
        for key in ("date", "operator", "action", "target_type")
    }
    clauses = []
    params = []
    if filters["date"]:
        validate_date(filters["date"])
        clauses.append("substr(created_at, 1, 10) = ?")
        params.append(filters["date"])
    for key in ("operator", "action", "target_type"):
        if filters[key]:
            clauses.append("%s = ?" % key)
            params.append(filters[key])
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    rows = get_db().execute(
        "SELECT * FROM operation_log" + where + " ORDER BY id DESC LIMIT 50 OFFSET ?",
        params + [(page - 1) * 50],
    ).fetchall()
    return render_template("admin/logs.html", logs=rows, filters=filters, page=page)


@admin_bp.route("/account/password", methods=["GET", "POST"])
@admin_required
def account_password():
    if request.method == "POST":
        old_password = request.form.get("old_password") or ""
        new_password = request.form.get("new_password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        if len(new_password) < 10:
            raise ValidationError("新密码至少需要 10 个字符")
        if new_password != confirm_password:
            raise ValidationError("两次输入的新密码不一致")
        connection = get_db()
        user = connection.execute(
            "SELECT * FROM admin_user WHERE id = ?", (session["admin_id"],)
        ).fetchone()
        if user is None or not check_password_hash(user["password_hash"], old_password):
            raise ValidationError("当前密码不正确")
        now = datetime_text()
        with transaction(connection, immediate=True):
            connection.execute(
                "UPDATE admin_user SET password_hash = ?, updated_at = ? WHERE id = ?",
                (generate_password_hash(new_password), now, user["id"]),
            )
            write_operation_log(
                connection,
                _operator(),
                "ADMIN_PASSWORD_CHANGE",
                "admin_user",
                user["id"],
                {},
                _ip(),
                now,
            )
        flash("密码已修改。", "success")
        return redirect(url_for("admin.calendar"))
    return render_template("admin/password.html")


@admin_bp.route("/backup", methods=["POST"])
@admin_required
def backup():
    _require_confirmation("请确认立即创建数据库备份")
    path = backup_database(
        current_app.config["DATABASE"],
        current_app.config["BACKUPS_DIR"],
        current_app.config["BACKUP_RETENTION_DAYS"],
        _operator(),
        _ip(),
    )
    flash("备份成功：%s" % path.name, "success")
    return redirect(url_for("admin.calendar"))
