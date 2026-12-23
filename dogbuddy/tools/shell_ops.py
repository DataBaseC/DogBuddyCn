# DogBuddyCn — shell execution tool (L4 Capability)
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""shell tool: run commands in the workspace, foreground or background.

  - foreground: merged stdout/stderr capture, hard timeout kills the process
    group (started in its own session), output bounded to head+tail
    (v0.10.20: 20000-char hard truncation dumped the *head* of huge listings
    like a full PyPI index into context for ~5-7k tokens of noise; now the
    default is 8000 chars head+tail with an omission marker, overridable
    per call via max_output_chars)
  - background: returns immediately with the pid and registers the subprocess
    on ctx.extra["bg_processes"] for later inspection/reaping
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
from typing import Any

from .bound_output import (DEFAULT_MAX_CHARS, bound_output)
from .registry import ToolContext, ToolResult

logger = logging.getLogger("dogbuddy.tools.shell")

DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 3600


def _to_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    s = str(value).strip().lower()
    if s in ("true", "1", "yes", "on"):
        return True
    if s in ("false", "0", "no", "off", ""):
        return False
    return default


def _spawn_kwargs() -> dict[str, Any]:
    """POSIX: own session so the whole tree can be killed; Windows: process group."""
    if os.name == "nt":
        import subprocess
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def _child_env() -> dict[str, str]:
    """Minimal env for shell children: do NOT leak DOGBUDDY_* secrets.

    The app process carries the panel token / LLM keys in env. A worker with
    shell could otherwise print them and exfiltrate via web_fetch.
    """
    keys = ("PATH", "HOME", "LANG", "LC_ALL", "TERM", "TMPDIR", "TMP", "TEMP",
            "SystemRoot", "COMSPEC", "PATHEXT", "USERPROFILE", "APPDATA",
            "LOCALAPPDATA", "WINDIR")
    return {k: os.environ[k] for k in keys if k in os.environ}


def _kill_process_group(proc: asyncio.subprocess.Process) -> None:
    """Kill the whole process tree; POSIX uses killpg, Windows uses taskkill /T."""
    if os.name == "nt":
        try:
            import subprocess
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=15)
            return
        except Exception:  # noqa: BLE001 — fall through to plain kill
            pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            return
        except Exception:  # noqa: BLE001 — process may already be gone
            pass
    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass


async def _drain(proc: asyncio.subprocess.Process) -> None:
    """Discard background output so the pipe never blocks the child process."""
    try:
        if proc.stdout is not None:
            while await proc.stdout.read(65536):
                pass
    except Exception:  # noqa: BLE001
        pass
    try:
        await proc.wait()
    except Exception:  # noqa: BLE001
        pass


class ShellTool:
    """shell — execute a shell command inside the workspace."""

    name = "shell"
    description = (
        "Run a shell command with the workspace as working directory. stdout and "
        "stderr are merged and bounded to head+tail (default 8000 chars, with an "
        "omission marker telling you how much was skipped and how to page: "
        "sed -n/grep/head/tail, or raise max_output_chars). The command is "
        "killed after `timeout` seconds (default 60). Set background=true to "
        "start the command without waiting; the pid is returned and the process "
        "is tracked in ctx.extra['bg_processes']."
    )
    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "Shell command line to execute.",
            },
            "timeout": {
                "type": "integer",
                "description": "Seconds to wait before killing the process (default 60).",
            },
            "max_output_chars": {
                "type": "integer",
                "description": (
                    f"Output size cap in characters (default {DEFAULT_MAX_CHARS}). "
                    "Output is kept as head+tail with an omission marker; raise this "
                    "only when you really need more of a large output."),
            },
            "background": {
                "type": "boolean",
                "description": "Start the command and return immediately with its pid (default false).",
            },
        },
        "required": ["command"],
    }
    permission = "shell"

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            command = args.get("command")
            if command is None or not str(command).strip():
                return ToolResult.failure("command must be a non-empty string")
            command = str(command)
            timeout = _to_int(args.get("timeout"), DEFAULT_TIMEOUT)
            timeout = max(1, min(timeout, MAX_TIMEOUT))
            max_out = max(1, _to_int(args.get("max_output_chars"), DEFAULT_MAX_CHARS))
            background = _to_bool(args.get("background"), False)
            cwd = str(ctx.workspace)

            # T7.4：shell 是绕过文件边界的缝——越界必须走 ELEVATED + 留痕
            from .shell_guard import (ERROR_CODES, analyze_command,
                                      dynamic_notes, is_elevated,
                                      refusal_message)
            risks = analyze_command(command, cwd)
            # v0.10.20：他语言内联代码 / 循环体内的不可判定构造 → 放行 + 留痕
            # （不拒绝：静态拦 shell 文本但放 .py 文件执行 = 纯噪音，还把工人
            # 逼去写脚本文件绕行——圆桌测试里正是这么逃逸的）
            notes = dynamic_notes(command)
            audit = getattr(ctx, "db", None)
            elevated = is_elevated(ctx)
            actor = getattr(ctx, "actor", "worker")
            if notes and audit is not None:
                try:
                    audit.audit(actor, "shell:dynamic-allowed",
                                f"cmd={command[:200]} notes="
                                f"{[n['reason'] for n in notes]}")
                except Exception:  # noqa: BLE001 — 留痕失败不能反过来挡住判断
                    logger.warning("dynamic audit failed", exc_info=True)
            if risks:
                detail = (f"elevated={elevated} trust={((ctx.extra or {}).get('trust') or '')} "
                          f"approval_mode={((ctx.extra or {}).get('approval_mode') or '')} "
                          f"cmd={command[:200]} risks="
                          f"{[r['reason'] for r in risks]}")
                if audit is not None:
                    try:
                        audit.audit(actor, "shell:boundary", detail)
                    except Exception:  # noqa: BLE001 — 留痕失败不能反过来挡住判断
                        logger.warning("boundary audit failed", exc_info=True)
                if not elevated:
                    logger.warning("shell boundary refused: %s", [r["reason"] for r in risks])
                    # v0.10.20：单行 + 错误码；同一轮对话同一错误码只完整说明一次
                    # （5 行长文每次被拦都喂回上下文，烧 token 又被压缩摘要继承）
                    codes = {ERROR_CODES.get(r["kind"], "E_BOUNDARY") for r in risks}
                    shown = ctx.extra.setdefault("boundary_codes_shown", set())
                    first_time = bool(codes - shown)
                    shown |= codes
                    return ToolResult.failure(
                        refusal_message(risks, cwd, first_time=first_time),
                        boundary=True, risks=risks, error_code=sorted(codes))
                logger.info("shell boundary allowed (elevated): %s",
                            [r["reason"] for r in risks])

            if background:
                proc = await asyncio.create_subprocess_shell(
                    command,
                    cwd=cwd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    env=_child_env(),
                    **_spawn_kwargs(),
                )
                ctx.extra.setdefault("bg_processes", []).append(proc)
                asyncio.ensure_future(_drain(proc))
                return ToolResult.success(
                    f"background process started (pid={proc.pid})",
                    pid=proc.pid,
                    background=True,
                )

            proc = await asyncio.create_subprocess_shell(
                command,
                cwd=cwd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=_child_env(),
                **_spawn_kwargs(),
            )
            try:
                out_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            except asyncio.TimeoutError:
                _kill_process_group(proc)
                try:
                    out_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
                except Exception:  # noqa: BLE001
                    out_bytes = b""
                output = (out_bytes or b"").decode("utf-8", errors="replace")
                output, stats = bound_output(output, max_chars=max_out)
                suffix = f"\n{output}" if output.strip() else ""
                return ToolResult.failure(
                    f"timeout: command killed after {timeout}s: {command}{suffix}",
                    timeout=True, **stats)

            output = (out_bytes or b"").decode("utf-8", errors="replace")
            output, stats = bound_output(output, max_chars=max_out)
            return ToolResult.success(output, returncode=proc.returncode, **stats)
        except Exception as e:  # noqa: BLE001
            logger.warning("shell failed", exc_info=True)
            return ToolResult.failure(f"shell failed: {e}")


def all_tools() -> list:
    return [ShellTool()]
