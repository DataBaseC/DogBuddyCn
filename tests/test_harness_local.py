# DogBuddyCn — 本地桌面 Harness 接口回归（v0.32.0）
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""桌面形态（本地 loopback / manage.py desktop）才开放终端与工作区选择；
公网服务（0.0.0.0）必须默认关闭。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from dogbuddy.config import AppConfig, LLMConfig, PathsConfig, WebConfig  # noqa: E402
from dogbuddy.main import DogBuddyApp  # noqa: E402

TOKEN = "harness-token"


def _client(tmp_path, host="127.0.0.1"):
    cfg = AppConfig(
        llm=LLMConfig(base_url="", model="", api_key=""),
        web=WebConfig(host=host, auth_token=TOKEN, port=8159),
        paths=PathsConfig(data_dir=str(tmp_path / "data"),
                          workspaces_dir=str(tmp_path / "data" / "workspaces")),
    )
    cfg.gateway.enabled = False
    app = DogBuddyApp(cfg)
    c = TestClient(app.web_app)
    c.headers["X-Auth-Token"] = TOKEN
    return c, app


def test_loopback_reports_local_and_allows_terminal(tmp_path):
    c, _app = _client(tmp_path)
    r = c.get("/api/harness/info")
    assert r.status_code == 200
    info = r.json()
    assert info["local"] is True and info["terminal_enabled"] is True
    assert info["mode"] in ("local", "desktop")
    ws = tmp_path / "proj"
    ws.mkdir()
    opened = c.post("/api/harness/open-workspace", json={"path": str(ws)})
    assert opened.status_code == 200, opened.text
    body = opened.json()
    assert body["created"] is True and body["workspace"] == str(ws.resolve())
    r2 = c.post("/api/harness/exec", json={"command": "echo hello-harness",
                                           "cwd": body["workspace"], "timeout": 15})
    assert r2.status_code == 200, r2.text
    data = r2.json()
    assert data["ok"] is True and "hello-harness" in data["stdout"]
    assert data["code"] == 0


def test_exec_rejects_directory_outside_workspaces(tmp_path):
    c, _app = _client(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    r = c.post("/api/harness/exec", json={"command": "echo x", "cwd": str(outside)})
    assert r.status_code == 403


def test_server_binding_disables_terminal_by_default(tmp_path):
    c, _app = _client(tmp_path, host="0.0.0.0")
    info = c.get("/api/harness/info").json()
    assert info["local"] is False and info["terminal_enabled"] is False
    assert info["mode"] == "server"
    r = c.post("/api/harness/exec", json={"command": "echo x"})
    assert r.status_code == 403
    r2 = c.get("/api/harness/dirs")
    assert r2.status_code == 403


def test_dirs_picker_lists_subdirectories(tmp_path):
    c, _app = _client(tmp_path)
    root = tmp_path / "pick"
    (root / "alpha").mkdir(parents=True)
    (root / "beta").mkdir()
    r = c.get("/api/harness/dirs", params={"path": str(root)})
    assert r.status_code == 200
    names = [d["name"] for d in r.json()["dirs"]]
    assert names == ["alpha", "beta"]
