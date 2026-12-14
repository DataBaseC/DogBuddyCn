# DogBuddyCn — 凭据脱敏回归（v0.32.0）
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""2026-12-14 事故：管理员把整份 config.yaml 注入员工上下文后，消息历史里
明文留下 LLM API key / web auth token / web password。

这里钉住写入口径：已知密钥、YAML/JSON 键值、URL query、Authorization 头
在消息、审计、日志和 Run 台账里都必须脱敏；同时不能误伤普通内容。
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dogbuddy.config import AppConfig, LLMConfig, WebConfig  # noqa: E402
from dogbuddy.config import PathsConfig  # noqa: E402
from dogbuddy.db import Database  # noqa: E402
from dogbuddy.main import DogBuddyApp  # noqa: E402
from dogbuddy.redact import (SecretRedactingFilter, clear_secrets, collect_secrets,  # noqa: E402
                             redact_obj, redact_text, register_secrets)


def _config():
    cfg = AppConfig(
        llm=LLMConfig(api_key="sk-very-secret-llm-key-0123456789",
                      base_url="https://api.example/v1", model="m"),
        web=WebConfig(auth_token="web-token-ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                      password="s3cret-pass"),
    )
    return cfg


def test_collect_secrets_finds_config_values():
    got = collect_secrets(_config(), include_env=False)
    assert "sk-very-secret-llm-key-0123456789" in got
    assert "web-token-ABCDEFGHIJKLMNOPQRSTUVWXYZ" in got
    assert "s3cret-pass" in got


def test_redact_text_known_values_and_shapes():
    clear_secrets()
    register_secrets(config=_config(), include_env=False)
    try:
        raw = ("api_key: sk-very-secret-llm-key-0123456789\n"
               "auth_token: web-token-ABCDEFGHIJKLMNOPQRSTUVWXYZ\n"
               "password: s3cret-pass\n"
               "GET /api/events?token=web-token-ABCDEFGHIJKLMNOPQRSTUVWXYZ HTTP/1.1\n"
               "Authorization: Bearer abcdefghijklmnop\n"
               "X-Agent-Token: another-token-value\n"
               "some other key sk-abcdefghijklmnopqrstuvwx")
        out = redact_text(raw)
        assert "sk-very-secret-llm-key-0123456789" not in out
        assert "web-token-ABCDEFGHIJKLMNOPQRSTUVWXYZ" not in out
        assert "s3cret-pass" not in out
        assert "abcdefghijklmnop" not in out
        assert "another-token-value" not in out
        assert "sk-abcdefghijklmnopqrstuvwx" not in out
        assert "[REDACTED]" in out
    finally:
        clear_secrets()


def test_redact_does_not_touch_ordinary_prose():
    clear_secrets()
    text = "任务完成：更新了 3 篇文章，token 用量约 1200，密码学不是密码。"
    assert redact_text(text) == text
    assert redact_obj({"summary": "ok", "count": 3}) == {"summary": "ok", "count": 3}


def test_redact_keeps_template_variables_but_removes_real_values():
    clear_secrets()
    try:
        # `$POST_TOKEN` / `<TOKEN>` are variable names, not secrets.
        assert redact_text("curl -H 'Authorization: Bearer $POST_TOKEN'") == \
            "curl -H 'Authorization: Bearer $POST_TOKEN'"
        assert redact_text("token=<TOKEN>") == "token=<TOKEN>"
        # A literal token value is still removed.
        out = redact_text("POST_TOKEN='509509dae9640a1c9b34cab379d41cb01d"
                          "64555851abc3a6569f845789671c5d'")
        assert "509509dae9640a1c" not in out and "[REDACTED]" in out
    finally:
        clear_secrets()


def test_db_message_and_audit_are_redacted(tmp_path):
    clear_secrets()
    register_secrets(config=_config(), include_env=False)
    try:
        db = Database(str(tmp_path / "r.db"))
        db.add_message("w1", "user", "api_key: sk-very-secret-llm-key-0123456789\n"
                       "password: s3cret-pass",
                       meta={"raw": "web-token-ABCDEFGHIJKLMNOPQRSTUVWXYZ"})
        db.audit("system", "test", "auth_token: web-token-ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        db.finish_run(db.start_run("j1", "w1").id, "ok",
                      "used sk-very-secret-llm-key-0123456789")
        m = db.list_messages("w1", 5)[0]
        assert "sk-very-secret" not in m.content and "s3cret-pass" not in m.content
        assert "web-token-ABCDEFGHIJKLMNOPQRSTUVWXYZ" not in str(m.meta)
        audit = db._conn.execute("select detail from audit_log").fetchone()[0]
        assert "web-token-ABCDEFGHIJKLMNOPQRSTUVWXYZ" not in audit
        jr = db._conn.execute("select summary from job_runs").fetchone()[0]
        assert "sk-very-secret" not in jr
        db.close()
    finally:
        clear_secrets()


def test_logging_filter_redacts_record():
    clear_secrets()
    register_secrets(["token-abcdefgh"], include_env=False)
    try:
        rec = logging.LogRecord("x", logging.INFO, __file__, 1,
                                "GET /api/events?token=token-abcdefgh", (), None)
        SecretRedactingFilter().filter(rec)
        assert "token-abcdefgh" not in rec.getMessage()
        assert "REDACTED" in rec.getMessage()
    finally:
        clear_secrets()


def test_console_sends_security_headers(tmp_path):
    """控制台必须挡住点击劫持 / MIME 嗅探 / 外部脚本注入；API 不缓存。"""
    from fastapi.testclient import TestClient
    cfg = AppConfig(
        llm=LLMConfig(base_url="", model="", api_key=""),
        web=WebConfig(auth_token="hdr-token", port=8158),
        paths=PathsConfig(data_dir=str(tmp_path / "data"),
                          workspaces_dir=str(tmp_path / "ws")),
    )
    cfg.gateway.enabled = False
    app = DogBuddyApp(cfg)
    with TestClient(app.web_app) as client:
        r = client.get("/healthz")
        assert r.status_code == 200
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.headers["X-Frame-Options"] == "DENY"
        assert r.headers["Referrer-Policy"] == "no-referrer"
        csp = r.headers["Content-Security-Policy"]
        assert "default-src 'self'" in csp
        assert "script-src 'self'" in csp and "unsafe-eval" not in csp
        assert "frame-ancestors 'none'" in csp
        r2 = client.get("/api/status")
        assert r2.status_code == 401
        assert r2.headers["Cache-Control"] == "no-store"
