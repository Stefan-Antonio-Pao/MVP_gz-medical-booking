from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _read(name):
    return (ROOT / "scripts" / name).read_text(encoding="utf-8")


def test_required_windows_scripts_exist():
    names = {
        "install.bat",
        "start_server.bat",
        "create_admin.bat",
        "backup_database.bat",
        "restore_database.bat",
        "health_check.bat",
        "configure_firewall.bat",
        "create_scheduled_tasks.bat",
        "create_client_shortcut.bat",
    }
    assert names.issubset({path.name for path in (ROOT / "scripts").glob("*.bat")})


def test_install_is_offline_locked_and_checks_python_3810_x64():
    content = _read("install.bat")
    assert "(3,8,10)" in content
    assert "64bit" in content
    assert "--no-index" in content
    assert "--find-links" in content
    assert "requirements-lock.txt" in content
    assert "init-db" in content
    assert "net session" in content


def test_server_health_firewall_and_tasks_match_production_contract():
    server = _read("start_server.bat")
    assert "waitress-serve.exe" in server
    assert "--host=0.0.0.0" in server
    assert "--port=8080" in server
    assert "--threads=4" in server
    assert "debug" not in server.lower()
    health = _read("health_check.bat") + _read("health_check.py")
    assert "http://127.0.0.1:8080/health" in health
    firewall = _read("configure_firewall.bat")
    assert "netsh advfirewall" in firewall
    assert "remoteip=192.168.100.0/24" in firewall
    assert "localport=8080" in firewall
    tasks = _read("create_scheduled_tasks.bat")
    assert "/SC ONSTART" in tasks
    assert "/SC DAILY" in tasks
    assert "/ST 02:00" in tasks
    assert "/F" in tasks


def test_scripts_propagate_exit_codes_and_restore_requires_path():
    for name in (
        "install.bat",
        "start_server.bat",
        "create_admin.bat",
        "backup_database.bat",
        "restore_database.bat",
        "health_check.bat",
        "configure_firewall.bat",
        "create_scheduled_tasks.bat",
        "create_client_shortcut.bat",
    ):
        assert "exit /b" in _read(name).lower()
    restore = _read("restore_database.bat")
    assert 'if "%~1"==""' in restore
    assert "flask --app run.py restore" in restore
    admin = _read("create_admin.bat")
    assert "reset-admin-password" in admin
    assert "set-admin-active" in admin
    assert '"%USERNAME%" no' in admin
    assert '"%USERNAME%" yes' in admin


def test_no_external_frontend_dependencies_or_modern_core_javascript():
    template_text = "\n".join(
        path.read_text(encoding="utf-8") for path in (ROOT / "app" / "templates").rglob("*.html")
    ).lower()
    script_text = "\n".join(
        path.read_text(encoding="utf-8") for path in (ROOT / "app" / "static" / "js").glob("*.js")
    )
    assert "cdn" not in template_text
    assert 'type="module"' not in template_text
    assert "fetch(" not in script_text
    assert "=>" not in script_text
    assert "const " not in script_text
    assert "let " not in script_text
