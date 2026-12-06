from werkzeug.security import generate_password_hash

from app.database import connect_database
from app.services.schedule_service import datetime_text
from tests.conftest import set_csrf


def _create_admin(paths, username="admin", password="very-secure-password"):
    connection = connect_database(paths["database"])
    try:
        now = datetime_text()
        connection.execute(
            "INSERT INTO admin_user (username, password_hash, is_active, created_at, updated_at) "
            "VALUES (?, ?, 1, ?, ?)",
            (username, generate_password_hash(password), now, now),
        )
        connection.commit()
    finally:
        connection.close()


def test_public_routes_and_health(client):
    assert client.get("/").status_code == 200
    health = client.get("/health")
    assert health.status_code == 200
    assert health.get_json() == {"status": "ok"}
    assert b"cdn" not in client.get("/").data.lower()


def test_admin_requires_login_and_csrf(client):
    response = client.get("/admin/calendar")
    assert response.status_code == 302
    assert "/admin/login" in response.headers["Location"]
    assert client.post("/admin/login", data={"username": "x", "password": "x"}).status_code == 400


def test_login_generic_failure_safe_next_and_logout(client, paths):
    _create_admin(paths)
    token = set_csrf(client)
    failed = client.post(
        "/admin/login",
        data={"csrf_token": token, "username": "missing", "password": "wrong"},
    )
    assert failed.status_code == 200
    assert "用户名或密码不正确" in failed.get_data(as_text=True)
    token = set_csrf(client)
    logged_in = client.post(
        "/admin/login",
        data={
            "csrf_token": token,
            "username": "admin",
            "password": "very-secure-password",
            "next": "https://evil.example/",
        },
    )
    assert logged_in.status_code == 302
    assert logged_in.headers["Location"].endswith("/admin/calendar")
    assert client.get("/admin/calendar").status_code == 200
    token = set_csrf(client)
    assert client.get("/admin/logout").status_code == 405
    assert client.post("/admin/logout", data={"csrf_token": token}).status_code == 302


def test_disabled_admin_session_is_invalidated(client, paths):
    _create_admin(paths)
    token = set_csrf(client)
    assert client.post(
        "/admin/login",
        data={"csrf_token": token, "username": "admin", "password": "very-secure-password"},
    ).status_code == 302
    connection = connect_database(paths["database"])
    try:
        connection.execute("UPDATE admin_user SET is_active = 0 WHERE username = 'admin'")
        connection.commit()
    finally:
        connection.close()
    response = client.get("/admin/calendar")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/login")


def test_all_change_posts_require_csrf(client, paths):
    _create_admin(paths)
    token = set_csrf(client)
    client.post(
        "/admin/login",
        data={
            "csrf_token": token,
            "username": "admin",
            "password": "very-secure-password",
        },
    )
    for path in (
        "/admin/day/create",
        "/admin/slots?date=2099-01-01",
        "/admin/templates",
        "/admin/export",
        "/admin/account/password",
        "/admin/backup",
    ):
        assert client.post(path, data={}).status_code == 400


def test_no_public_mutation_routes(app):
    rules = {rule.rule: sorted(rule.methods) for rule in app.url_map.iter_rules()}
    assert "/booking/update" not in rules
    assert "/booking/delete" not in rules
    assert "/booking/cancel" not in rules
    assert "POST" not in rules["/booking/success/<confirmation_number>"]
