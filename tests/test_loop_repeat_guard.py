# DogBuddyCn — 重复成功工具调用的熔断回归（v0.32.0）
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""线上回归（2026-12-14）：管理员的 AgentLoop 连续 10 次调用 `context_view`
（参数相同、输出相同），旧熔断只统计“连续失败”，于是一路空转到 max_iterations。

现在：同一签名 + 同一输出连续达到 guard_threshold 次 → 注入 LOOP-GUARD；
再重复一次 → 直接以 stop_reason=loop_detected 收尾，不再烧 token。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dogbuddy.agents.core.loop import AgentLoop  # noqa: E402
from dogbuddy.llm.provider import LLMResponse, ToolCall  # noqa: E402
from dogbuddy.tools.registry import ToolContext, build_registry  # noqa: E402
from dogbuddy.windows.context import ContextBuilder  # noqa: E402
from dogbuddy.windows.session import WindowSession  # noqa: E402


class ScriptedLLM:
    def __init__(self, script):
        self.script = list(script)

    async def chat(self, messages, tools=None, **kw):
        return self.script.pop(0) if self.script else LLMResponse(content="done")

    async def stream_chat(self, messages, tools=None, **kw):
        yield type("C", (), {"delta": "", "tool_calls": [], "finish_reason": "stop",
                             "usage": {}, "done": True})()


class _Session:
    """Minimal in-memory session (matches the WindowSession surface the loop uses)."""

    def __init__(self):
        self.messages = []

    def append(self, role, content, tokens=0, meta=None):
        m = type("M", (), {"role": role, "content": content, "tokens": tokens,
                           "meta": meta or {}, "id": len(self.messages)})()
        self.messages.append(m)
        return m

    def recent(self, limit=200):
        return self.messages[-limit:]

    def build_context(self, builder):
        return [{"role": m.role, "content": m.content} for m in self.messages]

    def note_usage(self, usage):
        pass


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _ctx(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir(exist_ok=True)
    (ws / "a.txt").write_text("same", encoding="utf-8")
    return ToolContext(window_id="w1", workspace=str(ws), mode="BUILD")


def test_repeated_successful_call_is_guarded_and_stopped(tmp_path):
    tc = ToolCall(id="c1", name="read_file", arguments={"path": "a.txt"})
    llm = ScriptedLLM([LLMResponse(content="", tool_calls=[tc]) for _ in range(6)]
                      + [LLMResponse(content="不应到达")])
    loop = AgentLoop(llm=llm, registry=build_registry(), session=_Session(),
                     builder=ContextBuilder(), transient_delay=0.0,
                     guard_threshold=3, max_iterations=10)
    ctx = _ctx(tmp_path)
    res = _run(loop.run("读文件", ctx))
    assert res.stop_reason == "loop_detected", res.stop_reason
    assert res.error_code == "loop_detected"
    assert res.loop_guards == 2
    assert "重复调用" in (res.content or "")
    guard_msgs = [m for m in loop.session.recent(30)
                  if m.role == "tool" and "LOOP-GUARD" in (m.content or "")]
    # 第 3 次命中注入警告，第 4 次命中直接停止；两次都会留下 LOOP-GUARD 工具结果。
    assert len(guard_msgs) == 2
    # 不应跑到 max_iterations：4 次调用后即收尾
    assert res.iterations == 4


def test_two_identical_calls_are_allowed(tmp_path):
    tc = ToolCall(id="c1", name="read_file", arguments={"path": "a.txt"})
    llm = ScriptedLLM([LLMResponse(content="", tool_calls=[tc]),
                       LLMResponse(content="", tool_calls=[tc]),
                       LLMResponse(content="看完了")])
    loop = AgentLoop(llm=llm, registry=build_registry(), session=_Session(),
                     builder=ContextBuilder(), transient_delay=0.0,
                     guard_threshold=3, max_iterations=5)
    res = _run(loop.run("读文件", _ctx(tmp_path)))
    assert res.stop_reason == "done"
    assert res.loop_guards == 0
    assert res.content == "看完了"
