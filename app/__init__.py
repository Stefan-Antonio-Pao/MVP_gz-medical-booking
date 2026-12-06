import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, render_template, request
from werkzeug.exceptions import HTTPException

from app import database, security
from app.config import load_config
from app.errors import MedicalBookingError


def _testing_defaults():
    return {
        "SECRET_KEY": "test-secret-key-not-for-production-0000000000",
        "LANGUAGE": "zh_CN",
        "SESSION_TIMEOUT_MINUTES": 30,
        "SERVER_HOST": "127.0.0.1",
        "SERVER_PORT": 8080,
        "SERVER_THREADS": 4,
        "BACKUP_RETENTION_DAYS": 14,
        "ALLOWED_SUBNET": "127.0.0.0/8",
        "SEARCH_ACCESS_MODE": "open",
        "SEARCH_ACCESS_CODE": "",
        "LOG_LEVEL": "INFO",
        "LOG_MAX_BYTES": 5242880,
        "LOG_BACKUP_COUNT": 5,
        "TESTING": True,
    }


def _configure_logging(app):
    if app.config.get("TESTING"):
        return
    logs_dir = Path(app.config["LOGS_DIR"])
    handler = RotatingFileHandler(
        str(logs_dir / "medical_booking.log"),
        maxBytes=app.config["LOG_MAX_BYTES"],
        backupCount=app.config["LOG_BACKUP_COUNT"],
        encoding="utf-8",
    )
    handler.setLevel(getattr(logging, app.config["LOG_LEVEL"]))
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(module)s %(message)s")
    )
    app.logger.addHandler(handler)
    app.logger.setLevel(getattr(logging, app.config["LOG_LEVEL"]))


def create_app(config_path=None, test_config=None):
    app = Flask(__name__)
    if test_config is None:
        app.config.from_mapping(load_config(config_path))
    else:
        app.config.from_mapping(_testing_defaults())
        app.config.from_mapping(test_config)
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=False,
    )

    _configure_logging(app)
    database.init_app(app)
    security.init_app(app)

    @app.template_filter("pretty_json")
    def pretty_json(value):
        try:
            payload = json.loads(value)
        except (TypeError, ValueError):
            return str(value)
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2)

    from app.blueprints.admin import admin_bp
    from app.blueprints.public import public_bp
    from app.cli import register_cli

    app.register_blueprint(public_bp)
    app.register_blueprint(admin_bp)
    register_cli(app)

    @app.errorhandler(MedicalBookingError)
    def expected_error(error):
        return (
            render_template(
                "errors/error.html",
                status_code=error.status_code,
                message=error.message,
                field_errors=error.field_errors,
            ),
            error.status_code,
        )

    @app.errorhandler(HTTPException)
    def http_error(error):
        messages = {
            400: "提交的信息无效或表单已过期，请返回后重试。",
            401: "请先登录。",
            403: "您没有权限执行此操作。",
            404: "未找到请求的页面或记录。",
            409: "当前状态发生冲突，请刷新后重试。",
            503: "系统暂时繁忙，请稍后重试。",
        }
        return (
            render_template(
                "errors/error.html",
                status_code=error.code,
                message=getattr(error, "description", None) or messages.get(error.code, "请求处理失败。"),
                field_errors={},
            ),
            error.code,
        )

    @app.errorhandler(Exception)
    def unexpected_error(error):
        app.logger.exception(
            "未预期错误 method=%s path=%s remote_addr=%s",
            request.method,
            request.path,
            request.remote_addr or "",
        )
        return (
            render_template(
                "errors/error.html",
                status_code=500,
                message="系统发生未预期错误，请联系管理员并提供发生时间。",
                field_errors={},
            ),
            500,
        )

    return app
