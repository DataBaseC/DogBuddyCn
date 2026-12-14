# DogBuddyCn — 群组步骤 Run 生命周期回归（v0.32.0）
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""线上回归：群组步骤走 `_custom_runners` 提前 return，runs 台账的终态收尾
写在 `_execute_inner` 默认路径末尾 → 步骤 Run 永远是 running。

实测（2026-12-14，r-06ddaab1）：父 Run r-eb6da279 已 done，步骤 Run 在
12:00 起跑后再也没更新，顶栏一直显示「1 个任务在跑」，Watchdog 每分钟告警。
这里钉住：自定义执行体正常返回后，步骤 Run 必须有终态，且不再挂在 active()。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dogbuddy.db import Database  # noqa: E402
from dogbuddy.llm.provider import LLMResponse  # noqa: E402
from dogbuddy.services.group_manager import GroupManager  # noqa: E402
from dogbuddy.services.run_registry import RunRegistry  # noqa: E402
from dogbuddy.services.window_manager import WindowManager  # noqa: E402


class _FastLLM:
    async def chat(self, messages, tools=None, **kw):
        return LLMResponse(content="步骤完成")

    async def stream_chat(self, messages, tools=None, **kw):
        yield type("C", (), {"delta": "步骤完成", "tool_calls": [],
                             "finish_reason": "stop", "usage": {},
                             "done": True})()


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_group_step_run_reaches_terminal_state(tmp_path):
    db = Database(str(tmp_path / "g.db"))
    llm = _FastLLM()
    wm = WindowManager(db, llm_factory=lambda *a, **k: llm, bus=None,
                       checkpoints_dir=tmp_path / "ck")
    wm.param_resolver = lambda w, project=None: {
        "max_iterations": 5, "max_context_tokens": 128000,
        "compact_threshold": 0.8, "task_timeout": 30}
    wm.create("solo", workspace_path=str(tmp_path / "solo"))
    wid = db.get_window_by_name("solo").id
    runs = RunRegistry(db)
    wm.runs = runs
    gm = GroupManager(db, wm)
    gm.runs = runs
    gm.create("solo-team")
    gm.assign("solo-team", wid, role="lead")

    result = _run(gm.run("solo-team", "做一件小事"))
    assert result["status"] == "done"
    assert result["run_id"], "父 Run 应已登记"

    step_runs = [r for r in runs.recent(limit=20) if r.get("kind") == "group_step"]
    assert len(step_runs) == 1, "单成员群组应只有一条步骤 Run"
    assert step_runs[0]["status"] == "done", "步骤 Run 不能停在 running"
    assert "步骤完成" in (step_runs[0].get("summary") or ""), "AgentResult 的 content 也要进 summary"
    assert int(step_runs[0].get("iterations") or 0) >= 1, "步骤 Run 应回写 iterations"
    assert runs.active() == [], "父/子 Run 结束后 active() 必须为空"
    parent = runs.get(result["run_id"])
    assert parent is not None and parent.status == "done"
    db.close()


def test_group_step_failure_still_finishes_run(tmp_path):
    """自定义执行体抛异常时也不能留下 running 的步骤 Run。"""
    db = Database(str(tmp_path / "g2.db"))

    class _BoomLLM:
        async def chat(self, messages, tools=None, **kw):
            raise RuntimeError("boom")

        async def stream_chat(self, messages, tools=None, **kw):
            raise RuntimeError("boom")
            yield  # pragma: no cover

    wm = WindowManager(db, llm_factory=lambda *a, **k: _BoomLLM(), bus=None,
                       checkpoints_dir=tmp_path / "ck")
    wm.param_resolver = lambda w, project=None: {
        "max_iterations": 2, "max_context_tokens": 128000,
        "compact_threshold": 0.8, "task_timeout": 10}
    wm.create("solo", workspace_path=str(tmp_path / "solo"))
    wid = db.get_window_by_name("solo").id
    runs = RunRegistry(db)
    wm.runs = runs
    gm = GroupManager(db, wm)
    gm.runs = runs
    gm.create("solo-team")
    gm.assign("solo-team", wid, role="lead")

    result = _run(gm.run("solo-team", "会失败的任务"))
    assert result["status"] == "failed"
    step_runs = [r for r in runs.recent(limit=20) if r.get("kind") == "group_step"]
    assert len(step_runs) == 1
    assert step_runs[0]["status"] in ("failed", "cancelled", "timeout"), step_runs[0]
    assert runs.active() == []
    db.close()
