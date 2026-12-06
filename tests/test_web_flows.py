from datetime import datetime
import re

from werkzeug.security import generate_password_hash

from app.database import connect_database
from app.services.booking_service import book_slot, generate_request_token
from app.services.schedule_service import datetime_text
from tests.conftest import set_csrf
from tests.helpers import BOOKING_NOW, booking_data, create_open_day


ADMIN_PASSWORD = "very-secure-password"


def _create_admin(paths):
    connection = connect_database(paths["database"])
    try:
        now = datetime_text()
        connection.execute(
            "INSERT INTO admin_user (username, password_hash, is_active, created_at, updated_at) "
            "VALUES ('admin', ?, 1, ?, ?)",
            (generate_password_hash(ADMIN_PASSWORD), now, now),
        )
        connection.commit()
    finally:
        connection.close()


def _post(client, path, data=None, follow_redirects=False):
    payload = dict(data or {})
    payload["csrf_token"] = set_csrf(client)
    return client.post(path, data=payload, follow_redirects=follow_redirects)


def _login(client, paths):
    _create_admin(paths)
    response = _post(
        client,
        "/admin/login",
        {"username": "admin", "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 302


def test_complete_public_booking_and_search_flow(client, paths, connection):
    slot = create_open_day(connection)[0]
    index = client.get("/")
    assert "2099-07-20" in index.get_data(as_text=True)
    assert client.get("/dates").status_code == 200
    detail = client.get("/date/2099-07-20")
    assert "08:00" in detail.get_data(as_text=True)
    confirm = client.get("/booking/confirm?slot_id=%d" % slot["id"])
    assert confirm.status_code == 200
    assert "确认登记信息" in confirm.get_data(as_text=True)
    token_match = re.search(r'name="request_token" value="([^"]+)"', confirm.get_data(as_text=True))
    assert token_match
    response = _post(
        client,
        "/booking/submit",
        dict(booking_data(), slot_id=slot["id"], request_token=token_match.group(1)),
    )
    assert response.status_code == 302
    assert "/booking/success/MB-" in response.headers["Location"]
    success = client.get(response.headers["Location"])
    assert "登记成功" in success.get_data(as_text=True)
    search = _post(
        client,
        "/search",
        {"action": "search", "name": "测试人", "identifier": "", "date": "", "date_from": "", "date_to": ""},
    )
    text = search.get_data(as_text=True)
    assert search.status_code == 200
    assert "ID-0001" in text
    assert "020-12345678" not in text


def test_public_search_code_mode(client, app):
    app.config["SEARCH_ACCESS_MODE"] = "code"
    app.config["SEARCH_ACCESS_CODE"] = "internal-code"
    locked = client.get("/search")
    assert "查询口令" in locked.get_data(as_text=True)
    wrong = _post(client, "/search", {"action": "unlock", "access_code": "wrong"})
    assert "查询口令不正确" in wrong.get_data(as_text=True)
    unlocked = _post(
        client,
        "/search",
        {"action": "unlock", "access_code": "internal-code"},
        follow_redirects=True,
    )
    assert "查询条件" in unlocked.get_data(as_text=True)
    with client.session_transaction() as session:
        session["search_authorized_at"] = "2000-01-01 00:00:00"
    assert "查询口令" in client.get("/search").get_data(as_text=True)


def test_public_rejects_unissued_booking_token(client, connection):
    slot = create_open_day(connection)[0]
    response = _post(
        client,
        "/booking/submit",
        dict(booking_data(), slot_id=slot["id"], request_token="user-created-token" * 3),
    )
    assert response.status_code == 400
    assert "令牌无效" in response.get_data(as_text=True)


def test_admin_day_slot_template_copy_and_listing(client, paths):
    _login(client, paths)
    assert client.get("/admin/day/create").status_code == 200
    created = _post(
        client,
        "/admin/day/create",
        {
            "date": "2099-10-01",
            "capacity": "4",
            "registration_open_at": "",
            "registration_close_at": "",
            "notice": "国庆体检",
        },
    )
    assert created.status_code == 302
    updated = _post(
        client,
        "/admin/day/2099-10-01",
        {
            "capacity": "5",
            "registration_open_at": "",
            "registration_close_at": "",
            "notice": "更新公告",
        },
    )
    assert updated.status_code == 302
    add = _post(
        client,
        "/admin/slots?date=2099-10-01",
        {
            "date": "2099-10-01",
            "action": "add",
            "start_time": "08:10",
            "end_time": "08:35",
            "sequence": "1",
            "note": "第一段",
        },
    )
    assert add.status_code == 302
    connection = connect_database(paths["database"])
    try:
        slot_id = connection.execute("SELECT id FROM time_slot").fetchone()[0]
    finally:
        connection.close()
    edited = _post(
        client,
        "/admin/slots?date=2099-10-01",
        {
            "date": "2099-10-01",
            "action": "edit",
            "slot_id": slot_id,
            "start_time": "08:15",
            "end_time": "08:40",
            "sequence": "2",
            "note": "已编辑",
        },
    )
    assert edited.status_code == 302
    assert _post(client, "/admin/slots?date=2099-10-01", {"date": "2099-10-01", "action": "disable", "slot_id": slot_id}).status_code == 302
    assert _post(client, "/admin/slots?date=2099-10-01", {"date": "2099-10-01", "action": "restore", "slot_id": slot_id}).status_code == 302
    opened = _post(
        client,
        "/admin/day/2099-10-01/status",
        {"status": "OPEN", "reason": "", "confirm": "yes"},
    )
    assert opened.status_code == 302
    assert client.get("/admin/calendar?month=2099-10").status_code == 200
    assert client.get("/admin/day/2099-10-01").status_code == 200

    _post(
        client,
        "/admin/day/create",
        {"date": "2099-10-02", "capacity": "5", "registration_open_at": "", "registration_close_at": "", "notice": ""},
    )
    copied = _post(
        client,
        "/admin/day/2099-10-02/copy-slots",
        {"source_date": "2099-10-01", "mode": "append", "confirm": "yes"},
    )
    assert copied.status_code == 302

    created_template = _post(
        client,
        "/admin/templates",
        {"action": "create", "name": "下午模板", "note": "模板说明"},
    )
    assert created_template.status_code == 302
    connection = connect_database(paths["database"])
    try:
        template_id = connection.execute("SELECT id FROM slot_template").fetchone()[0]
    finally:
        connection.close()
    _post(
        client,
        "/admin/templates",
        {"action": "add_item", "template_id": template_id, "start_time": "14:00", "end_time": "14:45", "sequence": "1", "note": "下午"},
    )
    connection = connect_database(paths["database"])
    try:
        item_id = connection.execute("SELECT id FROM slot_template_item").fetchone()[0]
    finally:
        connection.close()
    assert _post(client, "/admin/templates", {"action": "update", "template_id": template_id, "name": "下午模板（更新）", "note": "新说明"}).status_code == 302
    assert _post(client, "/admin/templates", {"action": "update_item", "item_id": item_id, "start_time": "14:10", "end_time": "14:50", "sequence": "2", "note": "更新"}).status_code == 302
    assert _post(client, "/admin/templates/%d/apply" % template_id, {"target_date": "2099-10-02", "mode": "append", "confirm": "yes"}).status_code == 302
    page = client.get("/admin/templates")
    assert page.status_code == 200
    assert "下午模板（更新）" in page.get_data(as_text=True)
    assert _post(client, "/admin/templates", {"action": "toggle", "template_id": template_id}).status_code == 302
    assert _post(client, "/admin/templates", {"action": "delete_item", "item_id": item_id, "confirm": "yes"}).status_code == 302


def test_admin_booking_export_void_logs_backup_and_password(client, paths, connection):
    _login(client, paths)
    slot = create_open_day(connection)[0]
    booking = book_slot(
        paths["database"],
        slot["id"],
        generate_request_token(),
        booking_data(),
        "192.168.100.20",
        now=BOOKING_NOW,
    )
    listing = client.get("/admin/bookings?name=测试&status=CONFIRMED")
    assert listing.status_code == 200
    assert booking["confirmation_number"] not in listing.get_data(as_text=True)
    detail = client.get("/admin/booking/%d" % booking["id"])
    assert booking["confirmation_number"] in detail.get_data(as_text=True)
    export = _post(
        client,
        "/admin/export",
        {"date": booking["date"], "date_from": "", "date_to": "", "department": "", "name": "", "identifier": "", "include_voided": "1"},
    )
    assert export.status_code == 200
    assert export.mimetype == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    voided = _post(
        client,
        "/admin/booking/%d/void" % booking["id"],
        {"reason": "后台确认异常", "confirm": "yes"},
    )
    assert voided.status_code == 302
    assert "VOIDED" in client.get("/admin/booking/%d" % booking["id"]).get_data(as_text=True)
    assert client.get("/admin/logs?action=BOOKING_VOIDED").status_code == 200
    assert client.get("/admin/export").status_code == 200
    backup = _post(client, "/admin/backup", {"confirm": "yes"})
    assert backup.status_code == 302
    assert list(paths["backups"].glob("booking_*.db"))
    assert client.get("/admin/account/password").status_code == 200
    changed = _post(
        client,
        "/admin/account/password",
        {"old_password": ADMIN_PASSWORD, "new_password": "new-secure-password", "confirm_password": "new-secure-password"},
    )
    assert changed.status_code == 302
    _post(client, "/admin/logout")
    failed = _post(client, "/admin/login", {"username": "admin", "password": ADMIN_PASSWORD})
    assert "用户名或密码不正确" in failed.get_data(as_text=True)
    success = _post(client, "/admin/login", {"username": "admin", "password": "new-secure-password"})
    assert success.status_code == 302


def test_error_pages_and_session_timeout(client, paths):
    _login(client, paths)
    with client.session_transaction() as session:
        session["admin_last_activity"] = "2000-01-01 00:00:00"
    expired = client.get("/admin/calendar")
    assert expired.status_code == 302
    assert "expired=1" in expired.headers["Location"]
    assert client.get("/does-not-exist").status_code == 404
    assert client.get("/date/not-a-date").status_code == 400
    assert client.get("/booking/confirm?slot_id=9999").status_code == 404
