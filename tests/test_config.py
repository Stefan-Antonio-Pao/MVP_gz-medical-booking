from pathlib import Path

import pytest

from app.config import load_config
from app.errors import ConfigurationError


def _write_config(path, root, secret="s" * 40, access_mode="open", access_code=""):
    content = """[server]
host = 0.0.0.0
port = 8080
threads = 4
[application]
secret_key = {secret}
language = zh_CN
session_timeout_minutes = 30
[paths]
database = {root}/data/booking.db
exports = {root}/exports
backups = {root}/backups
logs = {root}/logs
[backup]
retention_days = 14
[network]
allowed_subnet = 192.168.100.0/24
[search]
access_mode = {mode}
access_code = {code}
[logging]
level = INFO
max_bytes = 5242880
backup_count = 5
""".format(secret=secret, root=root, mode=access_mode, code=access_code)
    path.write_text(content, encoding="utf-8")


def test_valid_config_loads(tmp_path):
    for name in ("data", "exports", "backups", "logs"):
        (tmp_path / name).mkdir()
    path = tmp_path / "config.ini"
    _write_config(path, tmp_path)
    config = load_config(path)
    assert config["SERVER_PORT"] == 8080
    assert config["ALLOWED_SUBNET"] == "192.168.100.0/24"


@pytest.mark.parametrize(
    "secret,mode,code",
    [("short", "open", ""), ("s" * 40, "wrong", ""), ("s" * 40, "code", "")],
)
def test_dangerous_config_is_rejected(tmp_path, secret, mode, code):
    for name in ("data", "exports", "backups", "logs"):
        (tmp_path / name).mkdir()
    path = tmp_path / "config.ini"
    _write_config(path, tmp_path, secret, mode, code)
    with pytest.raises(ConfigurationError):
        load_config(path)


def test_missing_config_and_runtime_directory_fail(tmp_path):
    with pytest.raises(ConfigurationError):
        load_config(tmp_path / "missing.ini")
    path = tmp_path / "config.ini"
    _write_config(path, tmp_path)
    with pytest.raises(ConfigurationError):
        load_config(path)


def test_relative_and_unc_database_paths_are_rejected(tmp_path):
    for name in ("data", "exports", "backups", "logs"):
        (tmp_path / name).mkdir()
    path = tmp_path / "config.ini"
    _write_config(path, tmp_path)
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(str(tmp_path / "data" / "booking.db"), "data/booking.db"), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="绝对路径"):
        load_config(path)
    path.write_text(text.replace(str(tmp_path / "data" / "booking.db"), r"\\server\share\booking.db"), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="UNC"):
        load_config(path)


def test_existing_database_path_must_be_a_file(tmp_path):
    for name in ("data", "exports", "backups", "logs"):
        (tmp_path / name).mkdir()
    (tmp_path / "data" / "booking.db").mkdir()
    path = tmp_path / "config.ini"
    _write_config(path, tmp_path)
    with pytest.raises(ConfigurationError, match="不是文件"):
        load_config(path)
