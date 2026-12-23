# DogBuddyCn — approval policy modes: manual / auto / full (v0.33.0)
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""人工审批太复杂 → 加“自动审批 / 全部权限”（显式 opt-in，逐次留审计）。

覆盖：
  * 全局 approval.mode + 工位/项目 approval_mode 覆盖解析；
  * AgentLoop 自动放行（含 server_exec / 不可逆），不再落 pending_decision / 问 owner；
  * full：shell 与文件工具可越界、无人值守 AUTO 可用；
  * auto：不越过工作区边界、不放开 PLAN、不放开无人值守 AUTO；
  * 安全红线：ServerPanel 文件、作用域、PLAN 只读仍然拒绝；
  * /api/config 的 dump 能读回 approval.*（修设置卡只写不读）。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dogbuddy.agents.core.loop import AgentLoop  # noqa: E402
from dogbuddy.agents.core.permissions import PermissionGate  # noqa: E402
from dogbuddy.agents.core.scope import Scope  # noqa: E402
from dogbuddy.config import AppConfig  # noqa: E402
from dogbuddy.db import Database, Window  # noqa: E402
from dogbuddy.events.bus import EventBus  # noqa: E402
from dogbuddy.memory.service import MemoryService  # noqa: E402
from dogbuddy.services.admin_service import AdminService, _AdminGate  # noqa: E402
from dogbuddy.services.config_service import ConfigService  # noqa: E402
from dogbuddy.services.window_manager import WindowManager  # noqa: E402
from dogbuddy.tools.file_ops import WriteFileTool, _resolve_in_workspace  # noqa: E402
from dogbuddy.tools.registry import (GateDecision, ToolContext, ToolRegistry,  # noqa: E402
                                     ToolResult, build_registry)
from dogbuddy.tools.shell_guard import is_elevated  # noqa: E402


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _ctx(workspace="/tmp/ws", mode="BUILD", **extra):
    return ToolContext(window_id="w1", workspace=workspace, mode=mode,
                       actor="worker", extra=extra)


class EchoTool:
    name = "shell"
    description = "echo"
    parameters = {"type": "object", "properties": {"command": {"type": "string"}}}
    permission = "shell"

    def __init__(self):
        self.executed = []

    async def execute(self, args, ctx):
        self.executed.append(dict(args))
        return ToolResult.success("ran: " + str(args.get("command", "")))


async def _run_flow(registry, name, args, ctx):
    result = await registry.execute(name, args, ctx)
    if not result.needs_confirm:
        return result
    fake_loop = object.__new__(AgentLoop)
    fake_loop.registry = registry
    fake_loop.session = None
    fake_loop.llm = None
    tc = SimpleNamespace(name=name, arguments=args)
    return await fake_loop._approval_flow(tc, result, ctx)


# ----------------------------------------------------------- 配置解析
def test_config_defaults_and_override_chain():
    cfg = AppConfig()
    assert cfg.approval.mode == "manual"
    w = Window(id="w1", name="w", role="worker_programmer",
               workspace_path="/tmp", model="", mode="AUTO",
               params={"approval_mode": "auto"})
    assert cfg.effective_params(w)["approval_mode"] == "auto"
    proj = SimpleNamespace(params={"approval_mode": "full"})
    assert cfg.effective_params(w, project=proj)["approval_mode"] == "auto"  # 工位压过项目
    w2 = Window(id="w2", name="w2", role="worker_programmer",
                workspace_path="/tmp", model="", mode="AUTO", params={})
    assert cfg.effective_params(w2, project=proj)["approval_mode"] == "full"


def test_config_service_dump_exposes_approval():
    db = Database(":memory:")
    cfg = AppConfig()
    svc = ConfigService(db, cfg)
    d = svc.dump()
    assert d["approval.mode"] == "manual"  # YAML 默认也能被 UI 读到
    svc.set("approval.mode", "auto")
    svc.set("approval.allowlist", ["git status"])
    d2 = svc.dump()
    assert d2["approval.mode"] == "auto"
    assert d2["approval.allowlist"] == ["git status"]
    db.close()


def test_window_manager_validates_and_injects_approval_mode(tmp_path):
    cfg = AppConfig()
    db = Database(tmp_path / "t.db")
    mem = MemoryService(tmp_path / "memory")
    wm = WindowManager(
        db=db, llm_factory=lambda *a, **k: None, bus=EventBus(), memory=mem,
        checkpoints_dir=tmp_path / "ckpt", model_resolver=cfg.effective_model,
        param_resolver=cfg.effective_params,
        approval_config=lambda k, d=None: {"approval.mode": "auto"}.get(k, d))
    # 校验：非法值拒绝；空串 = 继承
    try:
        wm._check_params({"approval_mode": "yolo"})
        raise AssertionError("非法 approval_mode 应被拒绝")
    except ValueError as e:
        assert "approval_mode" in str(e)
    assert wm._check_params({"approval_mode": ""})["approval_mode"] == ""
    assert wm._check_params({"approval_mode": "FULL"})["approval_mode"] == "full"

    db.insert_window(Window(id="w1", name="员工", role="worker_programmer",
                            workspace_path=str(tmp_path / "ws"), model="",
                            mode="AUTO", status="idle"))
    w = db.get_window("w1")
    assert wm.params_for(w)["approval_mode"] == "auto"  # 继承全局

    # 工位覆盖 manual 压过全局 auto
    db.update_window("w1", params={"approval_mode": "manual"})
    w = db.get_window("w1")
    assert wm.params_for(w)["approval_mode"] == "manual"

    # 走真实执行路径：extra["approval_mode"] 必须注入
    captured = {}

    class ProbeRunner:
        kind = "probe"

        async def run(self, task, env):
            captured["extra"] = dict(env.ctx.extra or {})
            from dogbuddy.agents.core.runners import RunnerResult
            return RunnerResult(status="ok", summary="probe")

    from dogbuddy.agents.core.runners import RunnerRegistry
    reg = RunnerRegistry()
    reg.register(ProbeRunner())
    wm.runners = reg
    rt = wm._rt("w1")
    _run(wm._execute(rt, SimpleNamespace(prompt="x", kind="probe", job_id=None, llm_profile="")))
    assert captured["extra"]["approval_mode"] == "manual"
    db.close()


# ----------------------------------------------------------- gate 规则
def test_gate_modes_boundaries_and_red_lines():
    gate = PermissionGate(confirm_available=True)
    # auto：危险命令仍交给 loop 自动批；工作区外写仍拒
    auto = _ctx(approval_mode="auto")
    d = gate.check("shell", "shell", {"command": "rm -rf /data"}, auto)
    assert d.needs_confirm and d.irreversible
    assert gate.check("write_file", "write", {"path": "/etc/x"}, auto).allowed is False
    # 无人值守 AUTO 在 auto 下仍禁
    assert gate.check("shell", "shell", {"command": "ls"}, _ctx(mode="AUTO", scheduled=True,
                                                               approval_mode="auto")).allowed is False

    full = _ctx(mode="AUTO", approval_mode="full")
    w = gate.check("write_file", "write", {"path": "/etc/x"}, full)
    assert w.needs_confirm is True and w.allowed is False
    assert gate.check("write_file", "write", {"path": "/etc/x"},
                      _ctx(mode="AUTO", approval_mode="full", confirmed=True)).allowed is True
    # 无人值守 AUTO 在 full 下放行（危险命令由 loop 自动批）
    assert gate.check("shell", "shell", {"command": "ls"}, _ctx(
        mode="AUTO", scheduled=True, approval_mode="full")).allowed is True
    # ServerPanel 文件红线：full 也不放
    for mode in ("auto", "full"):
        d = gate.check("write_file", "write", {"path": "AegisServerPanel/config.json"},
                       _ctx(approval_mode=mode, confirmed=True))
        assert d.allowed is False and "panel" in d.reason.lower()
    # PLAN 只读：full 也不放开
    d = gate.check("write_file", "write", {"path": "a.txt"}, _ctx(mode="PLAN", approval_mode="full"))
    assert d.allowed is False
    # shell 越界放行标记
    assert is_elevated(_ctx(approval_mode="full")) is True
    assert is_elevated(_ctx(approval_mode="auto")) is False


# ----------------------------------------------------------- loop 自动放行
def test_loop_auto_approves_dangerous_without_asking_and_audits(tmp_path):
    db = Database(tmp_path / "t.db")
    reg = ToolRegistry(gate=PermissionGate(confirm_available=True), audit=db)
    tool = EchoTool()
    reg.register(tool)
    ctx = _ctx(approval_mode="auto")
    ctx.db = db
    ctx.ask_user_fn = lambda *a, **k: (_ for _ in ()).throw(AssertionError("auto 不应问 owner"))
    res = _run(_run_flow(reg, "shell", {"command": "rm -rf /important"}, ctx))
    assert res.ok and tool.executed == [{"command": "rm -rf /important"}]
    actions = [e.action for e in db.list_audit(20)]
    assert "approval:auto_approved" in actions
    detail = [e.detail for e in db.list_audit(20) if e.action == "approval:auto_approved"][0]
    assert "mode=auto" in detail
    db.close()


def test_loop_admin_server_exec_auto_approved_in_auto_mode():
    reg = ToolRegistry(gate=_AdminGate(), audit=None)
    tool = EchoTool()
    tool.name = "server_exec"
    reg.register(tool)
    ctx = ToolContext(window_id="admin:default", workspace=".", mode="AUTO",
                      actor="admin:default",
                      scope=Scope(level="system", actor="admin:default", source="role:admin"),
                      extra={"manual": True, "approval_mode": "auto"})
    ctx.ask_user_fn = lambda *a, **k: (_ for _ in ()).throw(AssertionError("auto 不应问 owner"))
    res = _run(_run_flow(reg, "server_exec", {"command": "ls /"}, ctx))
    assert res.ok and tool.executed == [{"command": "ls /"}]


def test_admin_mode_reader_and_admin_gate_still_asks_in_manual():
    class Cfg:
        def __init__(self, mode):
            self.mode = mode

        def get(self, key, default=None):
            return self.mode if key == "approval.mode" else default

    admin = AdminService(db=None, llm_factory=lambda: None, windows=None, jobs=None,
                         sessions=None, workspaces=None, memory=None, config=Cfg("auto"),
                         decisions=None)
    assert admin._approval_mode() == "auto"
    admin2 = AdminService(db=None, llm_factory=lambda: None, windows=None, jobs=None,
                          sessions=None, workspaces=None, memory=None, config=Cfg("weird"),
                          decisions=None)
    assert admin2._approval_mode() == "manual"
    gate = _AdminGate()
    ctx = ToolContext(window_id="admin:default", workspace=".", mode="AUTO",
                      actor="admin:default",
                      scope=Scope(level="system", actor="admin:default", source="role:admin"))
    d = gate.check("server_exec", "shell", {"command": "ls /"}, ctx, "system")
    assert d.needs_confirm and d.irreversible


# ----------------------------------------------------------- full 越界能力
def test_full_allows_shell_outside_workspace_auto_does_not(tmp_path):
    db = Database(tmp_path / "t.db")
    reg = build_registry(audit=db)
    ws = tmp_path / "ws"
    ws.mkdir()
    full_ctx = ToolContext(window_id="w1", workspace=str(ws), mode="BUILD",
                           actor="worker", db=db,
                           checkpoint_root=str(tmp_path / "ckpt"),
                           extra={"approval_mode": "full"})
    res = _run(reg.execute("shell", {"command": "cd .. && echo ok"}, full_ctx))
    assert res.ok, res.output
    auto_ctx = ToolContext(window_id="w1", workspace=str(ws), mode="BUILD",
                           actor="worker", db=db,
                           checkpoint_root=str(tmp_path / "ckpt"),
                           extra={"approval_mode": "auto"})
    res2 = _run(reg.execute("shell", {"command": "cd .. && echo ok"}, auto_ctx))
    assert not res2.ok and res2.data.get("boundary") is True
    db.close()


def test_full_allows_file_write_outside_workspace_through_auto_flow(tmp_path):
    db = Database(tmp_path / "t.db")
    reg = build_registry(gate=PermissionGate(confirm_available=True), audit=db)
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "outside.txt"

    def ctx(mode):
        c = ToolContext(window_id="w1", workspace=str(ws), mode="AUTO",
                        actor="worker", db=db,
                        checkpoint_root=str(tmp_path / "ckpt"),
                        extra={"manual": True, "approval_mode": mode})
        c.ask_user_fn = lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应问 owner"))
        return c

    res = _run(_run_flow(reg, "write_file", {"path": str(outside), "content": "full"}, ctx("full")))
    assert res.ok, res.output
    assert outside.read_text(encoding="utf-8") == "full"

    # auto 只自动批"确认类"，不放宽工作区边界
    res2 = _run(_run_flow(reg, "write_file", {"path": str(tmp_path / "no.txt"),
                                              "content": "x"}, ctx("auto")))
    assert not res2.ok and not (tmp_path / "no.txt").exists()
    db.close()


def test_full_resolver_and_plan_readonly():
    full = _ctx(approval_mode="full")
    p = _resolve_in_workspace(full, "/etc/hosts")
    assert str(p) in ("/etc/hosts", "\\etc\\hosts") or p.name == "hosts"
    manual = _ctx(approval_mode="auto")
    try:
        _resolve_in_workspace(manual, "/etc/hosts")
        raise AssertionError("auto 不应绕过文件边界")
    except ValueError:
        pass
