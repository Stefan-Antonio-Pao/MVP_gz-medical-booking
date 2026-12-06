import hmac
import sqlite3
from datetime import datetime, timedelta

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for

from app.database import get_db
from app.errors import ConflictError, NotFoundError, ValidationError
from app.services.booking_service import (
    book_slot,
    generate_request_token,
    get_booking_by_confirmation,
)
from app.services.schedule_service import validate_date


public_bp = Blueprint("public", __name__)


def _now_text():
    return datetime.now().replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")


def _today_text():
    return datetime.now().strftime("%Y-%m-%d")


def _issue_booking_token(slot_id):
    now = datetime.now().replace(microsecond=0)
    token = generate_request_token()
    pending = []
    for item in session.get("pending_booking_tokens", []):
        try:
            issued_at = datetime.strptime(item["issued_at"], "%Y-%m-%d %H:%M:%S")
            item_slot_id = int(item["slot_id"])
        except (KeyError, TypeError, ValueError):
            continue
        if now - issued_at <= timedelta(hours=2):
            pending.append(
                {"token": item.get("token", ""), "slot_id": item_slot_id, "issued_at": item["issued_at"]}
            )
    pending.append(
        {"token": token, "slot_id": int(slot_id), "issued_at": now.strftime("%Y-%m-%d %H:%M:%S")}
    )
    session["pending_booking_tokens"] = pending[-20:]
    return token


def _validate_issued_booking_token(token, slot_id):
    received = (token or "").strip()
    try:
        expected_slot_id = int(slot_id)
    except (TypeError, ValueError):
        raise ValidationError("时间段参数无效")
    now = datetime.now().replace(microsecond=0)
    for item in session.get("pending_booking_tokens", []):
        try:
            issued_at = datetime.strptime(item["issued_at"], "%Y-%m-%d %H:%M:%S")
            item_slot_id = int(item["slot_id"])
            expected = item["token"]
        except (KeyError, TypeError, ValueError):
            continue
        if (
            item_slot_id == expected_slot_id
            and now - issued_at <= timedelta(hours=2)
            and hmac.compare_digest(expected, received)
        ):
            return received
    raise ValidationError("登记请求令牌无效或已过期，请返回时间段页面重新操作")


def _open_days(connection):
    return connection.execute(
        "SELECT d.*, "
        "SUM(CASE WHEN s.status = 'AVAILABLE' THEN 1 ELSE 0 END) AS remaining, "
        "SUM(CASE WHEN s.status = 'BOOKED' THEN 1 ELSE 0 END) AS booked_count "
        "FROM schedule_day d LEFT JOIN time_slot s ON s.schedule_day_id = d.id "
        "WHERE d.status = 'OPEN' AND d.date >= ? "
        "AND (d.registration_open_at IS NULL OR d.registration_open_at <= ?) "
        "AND (d.registration_close_at IS NULL OR d.registration_close_at >= ?) "
        "GROUP BY d.id HAVING remaining > 0 ORDER BY d.date",
        (_today_text(), _now_text(), _now_text()),
    ).fetchall()


@public_bp.route("/")
@public_bp.route("/dates")
def index():
    return render_template("public/index.html", days=_open_days(get_db()))


@public_bp.route("/date/<date_text>")
def day_detail(date_text):
    date_text = validate_date(date_text)
    connection = get_db()
    day = connection.execute(
        "SELECT d.*, "
        "SUM(CASE WHEN s.status = 'BOOKED' THEN 1 ELSE 0 END) AS booked_count, "
        "SUM(CASE WHEN s.status = 'AVAILABLE' THEN 1 ELSE 0 END) AS remaining "
        "FROM schedule_day d LEFT JOIN time_slot s ON s.schedule_day_id = d.id "
        "WHERE d.date = ? GROUP BY d.id",
        (date_text,),
    ).fetchone()
    if day is None:
        raise NotFoundError("未找到该体检日期")
    slots = connection.execute(
        "SELECT * FROM time_slot WHERE schedule_day_id = ? ORDER BY sequence, start_time",
        (day["id"],),
    ).fetchall()
    available_now = (
        day["status"] == "OPEN"
        and day["date"] >= _today_text()
        and (not day["registration_open_at"] or day["registration_open_at"] <= _now_text())
        and (not day["registration_close_at"] or day["registration_close_at"] >= _now_text())
    )
    return render_template(
        "public/day_detail.html", day=day, slots=slots, available_now=available_now
    )


@public_bp.route("/booking/confirm")
def booking_confirm():
    try:
        slot_id = int(request.args.get("slot_id", ""))
    except ValueError:
        raise ValidationError("时间段参数无效")
    row = get_db().execute(
        "SELECT s.*, d.date, d.status AS day_status, d.notice, "
        "d.registration_open_at, d.registration_close_at "
        "FROM time_slot s JOIN schedule_day d ON d.id = s.schedule_day_id WHERE s.id = ?",
        (slot_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError("未找到该时间段")
    now = _now_text()
    if (
        row["status"] != "AVAILABLE"
        or row["day_status"] != "OPEN"
        or row["date"] < _today_text()
        or (row["registration_open_at"] and row["registration_open_at"] > now)
        or (row["registration_close_at"] and row["registration_close_at"] < now)
    ):
        raise ConflictError("该时间段当前不可登记，请重新选择")
    return render_template(
        "public/booking_confirm.html", slot=row, request_token=_issue_booking_token(slot_id)
    )


@public_bp.route("/booking/submit", methods=["POST"])
def booking_submit():
    request_token = _validate_issued_booking_token(
        request.form.get("request_token"), request.form.get("slot_id")
    )
    result = book_slot(
        current_app.config["DATABASE"],
        request.form.get("slot_id"),
        request_token,
        request.form,
        request.remote_addr or "",
    )
    return redirect(
        url_for("public.booking_success", confirmation_number=result["confirmation_number"])
    )


@public_bp.route("/booking/success/<confirmation_number>")
def booking_success(confirmation_number):
    booking = get_booking_by_confirmation(get_db(), confirmation_number)
    return render_template("public/booking_success.html", booking=booking)


def _search_authorized():
    if current_app.config["SEARCH_ACCESS_MODE"] == "open":
        return True
    raw = session.get("search_authorized_at")
    if not raw:
        return False
    try:
        authorized_at = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return False
    return datetime.now() - authorized_at <= timedelta(
        minutes=current_app.config["SESSION_TIMEOUT_MINUTES"]
    )


def _escape_like(value):
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@public_bp.route("/search", methods=["GET", "POST"])
def search():
    if request.method == "POST" and request.form.get("action") == "unlock":
        received = request.form.get("access_code", "")
        expected = current_app.config["SEARCH_ACCESS_CODE"]
        if expected and hmac.compare_digest(received, expected):
            session["search_authorized_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            flash("查询权限已验证。", "success")
            return redirect(url_for("public.search"))
        flash("查询口令不正确。", "error")
    if not _search_authorized():
        return render_template("public/search.html", authorized=False, results=None)

    results = None
    filters = {
        "name": (request.values.get("name") or "").strip(),
        "identifier": (request.values.get("identifier") or "").strip(),
        "date": (request.values.get("date") or "").strip(),
        "date_from": (request.values.get("date_from") or "").strip(),
        "date_to": (request.values.get("date_to") or "").strip(),
    }
    if request.method == "POST" and request.form.get("action") == "search":
        where = []
        params = []
        if filters["name"]:
            where.append("b.patient_name LIKE ? ESCAPE '\\'")
            params.append("%%%s%%" % _escape_like(filters["name"]))
        if filters["identifier"]:
            where.append("b.patient_identifier = ?")
            params.append(filters["identifier"])
        for key, operator in (("date", "="), ("date_from", ">="), ("date_to", "<=")):
            if filters[key]:
                validate_date(filters[key])
                where.append("d.date %s ?" % operator)
                params.append(filters[key])
        if filters["date_from"] and filters["date_to"] and filters["date_from"] > filters["date_to"]:
            raise ValidationError("开始日期不能晚于结束日期")
        if not where:
            raise ValidationError("请至少填写一个查询条件")
        results = get_db().execute(
            "SELECT b.patient_name, b.patient_identifier, b.department, b.status, "
            "d.date, s.start_time, s.end_time FROM booking b "
            "JOIN time_slot s ON s.id = b.slot_id JOIN schedule_day d ON d.id = s.schedule_day_id "
            "WHERE "
            + " AND ".join(where)
            + " ORDER BY d.date DESC, s.start_time LIMIT 200",
            params,
        ).fetchall()
    return render_template(
        "public/search.html", authorized=True, results=results, filters=filters
    )


@public_bp.route("/health")
def health():
    try:
        value = get_db().execute("SELECT 1").fetchone()[0]
    except sqlite3.Error:
        current_app.logger.exception("健康检查数据库失败")
        return {"status": "unavailable"}, 503
    if value != 1:
        return {"status": "unavailable"}, 503
    return {"status": "ok"}, 200
