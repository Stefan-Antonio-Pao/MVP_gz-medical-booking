import hmac
import ipaddress
import secrets
from datetime import datetime, timedelta
from functools import wraps
from urllib.parse import urlparse

from flask import abort, current_app, redirect, request, session, url_for


CSRF_SESSION_KEY = "csrf_token"


def get_csrf_token():
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def validate_csrf():
    expected = session.get(CSRF_SESSION_KEY, "")
    received = request.form.get("csrf_token", "")
    if not expected or not received or not hmac.compare_digest(expected, received):
        abort(400, description="表单已过期或安全校验失败，请返回后重试")


def safe_next_url(value):
    if not value:
        return None
    if "\\" in value or "\r" in value or "\n" in value:
        return None
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc or not value.startswith("/") or value.startswith("//"):
        return None
    return value


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_id"):
            return redirect(url_for("admin.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapped


def _enforce_session_timeout():
    if not session.get("admin_id"):
        return None
    if request.path.startswith("/admin"):
        from app.database import get_db

        active = get_db().execute(
            "SELECT is_active FROM admin_user WHERE id = ?", (session["admin_id"],)
        ).fetchone()
        if active is None or not active["is_active"]:
            session.clear()
            return redirect(url_for("admin.login"))
    raw = session.get("admin_last_activity")
    now = datetime.now()
    if raw:
        try:
            last = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            last = now - timedelta(days=1)
        timeout = timedelta(minutes=current_app.config["SESSION_TIMEOUT_MINUTES"])
        if now - last > timeout:
            session.clear()
            return redirect(url_for("admin.login", expired="1"))
    session["admin_last_activity"] = now.strftime("%Y-%m-%d %H:%M:%S")
    return None


def _enforce_network():
    if current_app.config.get("TESTING"):
        return None
    remote = request.remote_addr
    if not remote:
        abort(403, description="无法识别访问来源")
    try:
        address = ipaddress.ip_address(remote)
        subnet = ipaddress.ip_network(current_app.config["ALLOWED_SUBNET"], strict=False)
    except ValueError:
        abort(403, description="访问来源不在允许的内网范围内")
    if not address.is_loopback and address not in subnet:
        abort(403, description="访问来源不在允许的内网范围内")
    return None


def init_app(app):
    app.jinja_env.globals["csrf_token"] = get_csrf_token

    @app.before_request
    def protect_requests():
        network_result = _enforce_network()
        if network_result is not None:
            return network_result
        timeout_result = _enforce_session_timeout()
        if timeout_result is not None:
            return timeout_result
        if request.method == "POST":
            validate_csrf()
        return None
