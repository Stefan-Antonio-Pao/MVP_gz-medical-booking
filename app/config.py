import configparser
import ipaddress
import os
import re
from pathlib import Path

from app.errors import ConfigurationError


CONFIG_ENV_VAR = "MEDICAL_BOOKING_CONFIG"


def _required(parser, section, option):
    if not parser.has_section(section) or not parser.has_option(section, option):
        raise ConfigurationError("配置缺少 [%s] %s" % (section, option))
    return parser.get(section, option).strip()


def _positive_int(parser, section, option, minimum=1, maximum=None):
    raw = _required(parser, section, option)
    try:
        value = int(raw)
    except ValueError:
        raise ConfigurationError("配置 [%s] %s 必须是整数" % (section, option))
    if value < minimum or (maximum is not None and value > maximum):
        raise ConfigurationError("配置 [%s] %s 超出允许范围" % (section, option))
    return value


def load_config(config_path=None):
    selected = config_path or os.environ.get(CONFIG_ENV_VAR)
    if not selected:
        raise ConfigurationError(
            "未指定配置文件。请设置 %s 或向 create_app 传入配置路径。" % CONFIG_ENV_VAR
        )
    path = Path(selected).expanduser()
    if not path.is_file():
        raise ConfigurationError("配置文件不存在：%s" % path)

    parser = configparser.ConfigParser(interpolation=None)
    try:
        with path.open("r", encoding="utf-8") as handle:
            parser.read_file(handle)
    except (OSError, configparser.Error) as exc:
        raise ConfigurationError("无法读取配置文件：%s" % exc)

    secret_key = _required(parser, "application", "secret_key")
    if len(secret_key) < 32:
        raise ConfigurationError("配置 application.secret_key 必须至少 32 个字符")

    host = _required(parser, "server", "host")
    port = _positive_int(parser, "server", "port", 1, 65535)
    threads = _positive_int(parser, "server", "threads", 1, 64)
    timeout = _positive_int(parser, "application", "session_timeout_minutes", 1, 1440)
    retention = _positive_int(parser, "backup", "retention_days", 1, 3650)
    max_bytes = _positive_int(parser, "logging", "max_bytes", 1024)
    backup_count = _positive_int(parser, "logging", "backup_count", 1, 100)

    access_mode = _required(parser, "search", "access_mode").lower()
    access_code = _required(parser, "search", "access_code")
    if access_mode not in ("open", "code"):
        raise ConfigurationError("配置 search.access_mode 只能是 open 或 code")
    if access_mode == "code" and not access_code:
        raise ConfigurationError("查询模式为 code 时必须设置 search.access_code")

    subnet_text = _required(parser, "network", "allowed_subnet")
    try:
        subnet = ipaddress.ip_network(subnet_text, strict=False)
    except ValueError:
        raise ConfigurationError("配置 network.allowed_subnet 不是合法网段")

    level = _required(parser, "logging", "level").upper()
    if level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ConfigurationError("配置 logging.level 不合法")

    path_values = {
        "DATABASE": _required(parser, "paths", "database"),
        "EXPORTS_DIR": _required(parser, "paths", "exports"),
        "BACKUPS_DIR": _required(parser, "paths", "backups"),
        "LOGS_DIR": _required(parser, "paths", "logs"),
    }
    if path_values["DATABASE"].startswith(("\\\\", "//")):
        raise ConfigurationError("数据库必须位于服务器本地磁盘，不能使用 UNC 网络共享")
    for key, value in path_values.items():
        is_windows_absolute = re.match(r"^[A-Za-z]:[\\/]", value) is not None
        if not Path(value).is_absolute() and not is_windows_absolute:
            raise ConfigurationError("配置路径必须是绝对路径：%s" % key)
    config = {
        "CONFIG_PATH": str(path.resolve()),
        "SECRET_KEY": secret_key,
        "LANGUAGE": _required(parser, "application", "language"),
        "SESSION_TIMEOUT_MINUTES": timeout,
        "SERVER_HOST": host,
        "SERVER_PORT": port,
        "SERVER_THREADS": threads,
        "DATABASE": path_values["DATABASE"],
        "EXPORTS_DIR": path_values["EXPORTS_DIR"],
        "BACKUPS_DIR": path_values["BACKUPS_DIR"],
        "LOGS_DIR": path_values["LOGS_DIR"],
        "BACKUP_RETENTION_DAYS": retention,
        "ALLOWED_SUBNET": str(subnet),
        "SEARCH_ACCESS_MODE": access_mode,
        "SEARCH_ACCESS_CODE": access_code,
        "LOG_LEVEL": level,
        "LOG_MAX_BYTES": max_bytes,
        "LOG_BACKUP_COUNT": backup_count,
    }
    validate_runtime_paths(config)
    return config


def validate_runtime_paths(config):
    database = Path(config["DATABASE"])
    if database.exists() and not database.is_file():
        raise ConfigurationError("数据库路径不是文件：%s" % database)
    if database.exists() and not (
        os.access(str(database), os.R_OK) and os.access(str(database), os.W_OK)
    ):
        raise ConfigurationError("数据库文件不可读写：%s" % database)
    directories = [database.parent]
    directories.extend(
        Path(config[key]) for key in ("EXPORTS_DIR", "BACKUPS_DIR", "LOGS_DIR")
    )
    for directory in directories:
        if not directory.is_dir():
            raise ConfigurationError("运行目录不存在：%s" % directory)
        if not os.access(str(directory), os.W_OK):
            raise ConfigurationError("运行目录不可写：%s" % directory)
