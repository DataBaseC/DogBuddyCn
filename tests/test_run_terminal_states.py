# DogBuddyCn — run 终态口径（v0.32.0）
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""r-f3fb553b 形态回归：PromptRunner 把 stop_reason 放在 `meta`，旧 `_run_terminal`
只读 `result.stop_reason` → max_iterations 被记成 done（截断谎报成功）。
同样覆盖 loop_detected 与 AgentResult 形状。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dogbuddy.agents.core.loop import AgentResult  # noqa: E402
from dogbuddy.agents.core.runners import RunnerResult  # noqa: E402
from dogbuddy.services.window_manager import _run_terminal  # noqa: E402


def test_runner_meta_max_iterations_is_partial_not_done():
    res = RunnerResult(
        status="ok", summary="(stopped: max iterations reached — 60 轮 / 80 次工具调用)",
        meta={"stop_reason": "max_iterations", "iterations": 60})
    status, prefix, code = _run_terminal(res)
    assert status == "partial", f"撞上限必须 partial，不能 done：{status}"
    assert code == "max_iterations_reached"
    assert "迭代上限" in prefix


def test_runner_meta_loop_detected_is_failed():
    res = RunnerResult(status="failed", summary="重复调用",
                       meta={"stop_reason": "loop_detected", "error_code": "loop_detected"})
    status, prefix, code = _run_terminal(res)
    assert status == "failed" and code == "loop_detected"
    assert "重复调用" in prefix


def test_agent_result_max_iterations_is_partial():
    res = AgentResult(content="(stopped: max iterations reached)", stop_reason="max_iterations",
                      iterations=8)
    status, _prefix, code = _run_terminal(res)
    assert status == "partial" and code == "max_iterations_reached"


def test_cancelled_error_result_is_failed():
    res = RunnerResult(status="failed", summary="boom", error_code="network",
                       meta={"stop_reason": "error"})
    status, _prefix, code = _run_terminal(res)
    assert status == "failed" and code == "network"
