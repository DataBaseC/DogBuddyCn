# DogBuddyCn — local desktop harness routes (v0.32.0)
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""Local-desktop affordances that stay OFF on a public server.

The same console is used in two shapes:
  * **server**  — bound to 0.0.0.0 / exposed publicly; remote users manage agents,
    tasks, files. No arbitrary local shell unless `web.local_terminal=true`.
  * **desktop** — `manage.py desktop` (or plain loopback start); the browser runs
    as a standalone app window. Adds a local workspace picker and a terminal
    rooted in configured workspaces.

All endpoints are authenticated; mutating ones are additionally gated by
`local_terminal_enabled()` (desktop env, loopback bind, or explicit opt-in).
"""
from __future__ import annotations

import asyncio
import os
import platform
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ... import __version__
from ...redact import redact_text
from ...tools.shell_ops import _child_env, _kill_process_group, _spawn_kwargs

MAX_OUTPUT = 40_000
MAX_TIMEOUT = 120.0
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "0:0:0:0:0:0:0:1"}


class ExecIn(BaseModel):
    command: str
    cwd: str = ""
    timeout: float = 60.0


class OpenWorkspaceIn(BaseModel):
    path: str
    name: str = ""


def _desktop_env() -> bool:
    return os.environ.get("DOGBUDDY_DESKTOP", "").strip().lower() in ("1", "true", "yes", "on")


def local_terminal_enabled(cfg: Any) -> bool:
    """Terminal/workspace APIs: explicit opt-in, desktop env, or loopback bind."""
    if cfg is None:
        return False
    web = getattr(cfg, "web", None)
    if bool(getattr(web, "local_terminal", False)):
        return True
    if _desktop_env():
        return True
    host = str(getattr(web, "host", "") or "").strip().lower()
    return host in LOOPBACK_HOSTS


def _is_local(cfg: Any) -> bool:
    if _desktop_env():
        return True
    host = str(getattr(getattr(cfg, "web", None), "host", "") or "").strip().lower()
    return host in LOOPBACK_HOSTS


def mode_of(cfg: Any) -> str:
    """`desktop` | `local` | `server` — one definition shared by /healthz and /harness/info."""
    if _desktop_env():
        return "desktop"
    return "local" if _is_local(cfg) else "server"


def _allowed_roots(svc: Any) -> list[str]:
    roots: list[str] = []
    cfg = getattr(svc, "app_config", None)
    try:
        for w in svc.windows.list():
            try:
                roots.append(str(Path(svc.windows.effective_workspace(w)).resolve()))
            except Exception:  # noqa: BLE001
                roots.append(str(Path(w.workspace_path).resolve()))
    except Exception:  # noqa: BLE001
        pass
    try:
        for p in svc.db.list_projects():
            if getattr(p, "root_path", ""):
                roots.append(str(Path(p.root_path).resolve()))
    except Exception:  # noqa: BLE001
        pass
    if cfg is not None:
        try:
            roots.append(str(Path(cfg.paths.workspaces).resolve()))
            roots.append(str(Path(cfg.paths.data).resolve()))
        except Exception:  # noqa: BLE001
            pass
    out: list[str] = []
    for r in roots:
        if r and r not in out:
            out.append(r)
    return out


def _within(path: Path, roots: list[str]) -> bool:
    p = str(Path(path).resolve())
    for root in roots:
        r = str(Path(root).resolve())
        if p == r:
            return True
        try:
            if os.path.commonpath([p, r]) == r:
                return True
        except ValueError:  # different drives on Windows
            continue
    return False


def _pick_cwd(svc: Any, raw: str) -> Path:
    roots = _allowed_roots(svc)
    if raw:
        cwd = Path(raw).expanduser().resolve()
        if not cwd.is_dir():
            raise HTTPException(status_code=400, detail=f"目录不存在：{raw}")
        if not _within(cwd, roots):
            raise HTTPException(
                status_code=403,
                detail="工作目录不在已登记的工作区/项目/数据目录内；请先在控制台打开该工作区。")
        return cwd
    for r in roots:
        if Path(r).is_dir():
            return Path(r)
    return Path(svc.app_config.paths.data).resolve()


def router(svc, auth_deps) -> APIRouter:
    r = APIRouter(tags=["harness"])

    def _local_gate() -> None:
        if not local_terminal_enabled(getattr(svc, "app_config", None)):
            raise HTTPException(
                status_code=403,
                detail="本地终端仅在本机桌面模式可用（manage.py desktop / loopback 绑定）；"
                       "公网服务默认关闭，可在 config.yaml 的 web.local_terminal=true 显式开启。")

    @r.get("/harness/info", dependencies=auth_deps)
    def harness_info() -> dict:
        cfg = getattr(svc, "app_config", None)
        desktop = _desktop_env()
        local = _is_local(cfg)
        roots = _allowed_roots(svc)
        workspaces = []
        try:
            for w in svc.windows.list():
                try:
                    p = svc.windows.effective_workspace(w)
                except Exception:  # noqa: BLE001
                    p = w.workspace_path
                workspaces.append({"window_id": w.id, "name": w.name,
                                   "role": w.role, "path": p})
        except Exception:  # noqa: BLE001
            pass
        return {
            "mode": "desktop" if desktop else ("local" if local else "server"),
            "desktop": desktop,
            "local": local,
            "terminal_enabled": local_terminal_enabled(cfg),
            "platform": sys.platform,
            "python": platform.python_version(),
            "version": __version__,
            "data_dir": str(cfg.paths.data) if cfg is not None else "",
            "home": str(Path.home()),
            "cwd": os.getcwd(),
            "allowed_roots": roots,
            "workspaces": workspaces,
            "remote": not local,
        }

    @r.get("/harness/dirs", dependencies=auth_deps)
    def harness_dirs(path: str = "") -> dict:
        """Directory picker for the local desktop workspace chooser."""
        _local_gate()
        raw = (path or "").strip() or str(Path.home())
        p = Path(raw).expanduser()
        try:
            p = p.resolve()
        except OSError:
            raise HTTPException(status_code=400, detail=f"非法路径：{raw}") from None
        if not p.is_dir():
            raise HTTPException(status_code=400, detail=f"目录不存在：{raw}")
        dirs = []
        try:
            for child in sorted(p.iterdir(), key=lambda x: x.name.lower()):
                if child.name.startswith("."):
                    continue
                try:
                    if child.is_dir():
                        dirs.append({"name": child.name, "path": str(child)})
                except OSError:
                    continue
        except PermissionError:
            raise HTTPException(status_code=403, detail=f"无权限读取目录：{p}") from None
        parent = str(p.parent) if p.parent != p else ""
        return {"path": str(p), "parent": parent, "dirs": dirs,
                "home": str(Path.home())}

    @r.post("/harness/open-workspace", dependencies=auth_deps)
    def open_workspace(body: OpenWorkspaceIn) -> dict:
        """Pick a local folder as a workspace: reuse/create an agent window."""
        _local_gate()
        if not svc.windows:
            raise HTTPException(status_code=503, detail="工位服务未启用")
        raw = (body.path or "").strip()
        if not raw:
            raise HTTPException(status_code=400, detail="path 不能为空")
        p = Path(raw).expanduser()
        try:
            p = p.resolve()
        except OSError:
            raise HTTPException(status_code=400, detail=f"非法路径：{raw}") from None
        if not p.is_dir():
            raise HTTPException(status_code=400, detail=f"目录不存在：{raw}")
        target = str(p)
        for w in svc.windows.list():
            try:
                cur = str(Path(svc.windows.effective_workspace(w)).resolve())
            except Exception:  # noqa: BLE001
                cur = ""
            if cur == target:
                return {"window": {"id": w.id, "name": w.name, "role": w.role,
                                   "workspace_path": w.workspace_path},
                        "workspace": target, "created": False}
        base = (body.name or p.name or "workspace").strip()[:40] or "workspace"
        name = base
        n = 2
        while svc.db.get_window_by_name(name):
            name = f"{base}-{n}"
            n += 1
        try:
            w = svc.windows.create(name=name, role="worker_programmer",
                                   workspace_path=target, mode="BUILD")
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"创建工位失败：{e}") from e
        svc.db.audit("web", "harness:open_workspace", f"{w.id} {w.name} {target}")
        return {"window": {"id": w.id, "name": w.name, "role": w.role,
                           "workspace_path": w.workspace_path},
                "workspace": target, "created": True}

    @r.post("/harness/exec", dependencies=auth_deps)
    async def harness_exec(body: ExecIn) -> dict:
        """Run one command for the desktop terminal panel (local/desktop only)."""
        _local_gate()
        cmd = str(body.command or "").strip()
        if not cmd:
            raise HTTPException(status_code=400, detail="command 不能为空")
        if len(cmd) > 8000:
            raise HTTPException(status_code=400, detail="command 过长")
        cwd = _pick_cwd(svc, str(body.cwd or "").strip())
        try:
            timeout = max(1.0, min(float(body.timeout or 60), MAX_TIMEOUT))
        except (TypeError, ValueError):
            timeout = 60.0
        svc.db.audit("web", "harness:exec", f"cwd={cwd} cmd={redact_text(cmd)[:300]}")
        try:
            # create_subprocess_shell handles cmd.exe/POSIX quoting, pipes and
            # redirection correctly (exec(cmd.exe, "/c", cmd) mangles quotes).
            proc = await asyncio.create_subprocess_shell(
                cmd, cwd=str(cwd), stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, env=_child_env(), **_spawn_kwargs())
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "code": 127, "stdout": "", "stderr": f"启动失败：{e}",
                    "cwd": str(cwd), "duration": 0.0, "timed_out": False}
        import time as _time
        started = _time.monotonic()
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            timed_out = False
        except asyncio.TimeoutError:
            timed_out = True
            _kill_process_group(proc)
            try:
                out, err = await asyncio.wait_for(proc.communicate(), timeout=5)
            except Exception:  # noqa: BLE001
                out, err = b"", b""
        duration = round(_time.monotonic() - started, 2)
        stdout = (out or b"").decode("utf-8", "replace")
        stderr = (err or b"").decode("utf-8", "replace")
        truncated = False
        if len(stdout) > MAX_OUTPUT:
            stdout = stdout[:MAX_OUTPUT] + "\n…（输出已截断）"
            truncated = True
        if len(stderr) > MAX_OUTPUT:
            stderr = stderr[:MAX_OUTPUT] + "\n…（输出已截断）"
            truncated = True
        code = int(proc.returncode if proc.returncode is not None else 124)
        return {"ok": (not timed_out and code == 0), "code": 124 if timed_out else code,
                "stdout": stdout, "stderr": stderr, "cwd": str(cwd),
                "duration": duration, "timed_out": timed_out, "truncated": truncated}

    return r
