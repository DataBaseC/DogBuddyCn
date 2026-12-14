# DogBuddyCn — configurable event hooks (v0.32.0)
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
from __future__ import annotations

import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dogbuddy.config import AppConfig, HookConfig  # noqa: E402
from dogbuddy.db import Database  # noqa: E402
from dogbuddy.events.bus import Event, EventBus  # noqa: E402
from dogbuddy.hooks import HookManager  # noqa: E402


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_config_parses_hooks():
    cfg = AppConfig.model_validate({"hooks": [
        {"name": "ci", "event": "job.failed", "type": "webhook",
         "url": "https://example.invalid/hook", "timeout_s": 3}]})
    assert len(cfg.hooks) == 1 and cfg.hooks[0].name == "ci"
    assert isinstance(cfg.hooks[0], HookConfig)


def test_command_hook_fires_only_for_matching_event(tmp_path):
    out = tmp_path / "hook.log"
    db = Database(str(tmp_path / "h.db"))
    bus = EventBus()
    hook = HookConfig(name="echo", event="run.finished", type="command",
                      command=f'echo hook-ok >> "{out}"', timeout_s=10)
    mgr = HookManager(bus=bus, hooks=[hook], db=db)
    mgr.start()

    async def main():
        await bus.publish(Event("run.started", {"id": "r1"}))
        await mgr.drain(5)
        assert not out.exists(), "不匹配的事件不应触发"
        await bus.publish(Event("run.finished", {"id": "r2", "status": "done"}))
        await mgr.drain(5)

    _run(main())
    assert out.exists() and "hook-ok" in out.read_text(encoding="utf-8")
    actions = [r[0] for r in db._conn.execute(
        "select action from audit_log where action like 'hook:%'")]
    assert "hook:run" in actions
    _run(mgr.close())
    db.close()


def test_webhook_hook_posts_redacted_payload(tmp_path):
    received = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(n).decode("utf-8", "replace")
            received.append(body)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):  # noqa: D401
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    db = Database(str(tmp_path / "h2.db"))
    bus = EventBus()
    hook = HookConfig(name="wh", event="job.failed", type="webhook",
                      url=f"http://127.0.0.1:{port}/hook", timeout_s=5)
    mgr = HookManager(bus=bus, hooks=[hook], db=db)
    mgr.start()

    async def main():
        await bus.publish(Event("job.failed", {"job_id": "j1", "name": "nightly",
                                               "summary": "api_key: sk-abcdefghijklmnop"}))
        await mgr.drain(5)

    try:
        _run(main())
        assert received, "webhook 没收到请求"
        data = json.loads(received[0])
        assert data["event"] == "job.failed" and data["payload"]["job_id"] == "j1"
        assert "sk-abcdefghijklmnop" not in received[0], "payload 必须先脱敏"
    finally:
        _run(mgr.close())
        srv.shutdown()
        srv.server_close()
        db.close()


def test_disabled_hook_does_not_subscribe(tmp_path):
    bus = EventBus()
    mgr = HookManager(bus=bus, hooks=[HookConfig(name="x", event="*", enabled=False)])
    mgr.start()
    assert mgr.enabled is False and mgr._subscribed is False
    assert mgr.health()["enabled"] == 0
