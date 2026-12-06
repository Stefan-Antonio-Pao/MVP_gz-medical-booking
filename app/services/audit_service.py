import json


SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "csrf_token",
    "request_token",
    "secret_key",
    "session",
}


def _sanitize(value):
    if isinstance(value, dict):
        return {
            str(key): ("[已隐藏]" if str(key).lower() in SENSITIVE_KEYS else _sanitize(item))
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize(item) for item in value]
    return value


def write_operation_log(
    connection,
    operator,
    action,
    target_type,
    target_id=None,
    details=None,
    ip_address="",
    created_at=None,
):
    payload = json.dumps(
        _sanitize(details or {}), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    connection.execute(
        "INSERT INTO operation_log "
        "(operator, action, target_type, target_id, details, ip_address, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, COALESCE(?, strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')))",
        (
            operator,
            action,
            target_type,
            None if target_id is None else str(target_id),
            payload,
            ip_address or "",
            created_at,
        ),
    )

