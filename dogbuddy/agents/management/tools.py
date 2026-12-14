# DogBuddyCn — management tool pack (L3 Domain, 角色无关)
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""管理工具（window/workspace/task/context/config/memory/report）——**角色无关**。

Batch 9 · T9.2：从 `agents/admin/tools.py` 搬到这里，并给每个工具加
`required_scope` 元数据（`project` | `system`）。可用性由两层保证：
  1. **装配时**按 scope 过滤工具集（管理员=全部；主管=只装 project 级）
  2. **运行时**由 `PermissionGate.check_scope` 按作用域裁决目标资源（fail-closed）

**工具名与 schema 一个字都没改**（提示词契约稳定），只多了 `required_scope`。
管理员行为逐位不变：`build_admin_tools` = 全部工具 + system 作用域。
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from ...tools.registry import ToolContext, ToolResult

logger = logging.getLogger("dogbuddy.agents.admin")


def _persist_profiles(svc: "AdminServices") -> bool:
    """把改了 profile 的配置写到磁盘（审查报告 P1-9）。

    `profile_save`/`profile_remove` 改的是内存里的 app config；不落盘就等于
    "改了、重启就没了"。Web 路由那条路径一直有 `persist()`，agent 路径漏了。
    落盘失败不算工具失败（配置在内存里仍然生效），但必须如实告知模型。
    """
    fn = getattr(svc, "persist", None)
    if not callable(fn):
        return False
    try:
        return bool(fn())
    except Exception:  # noqa: BLE001 — 落盘失败不该炸掉这次工具调用
        logger.exception("persisting profiles failed")
        return False


class AdminServices:
    """Port shape expected from L2 (implemented by services/*). All optional;
    a missing service degrades the corresponding tool to a clear failure."""

    def __init__(self, windows: Any = None, jobs: Any = None, sessions: Any = None,
                 workspaces: Any = None, memory: Any = None, config: Any = None,
                 progress: Callable[[], dict] | None = None,
                 self_status: Callable[[bool], dict] | None = None,
                 self_update: Callable[..., dict] | None = None,
                 supervision: Any = None,
                 persist: Callable[[], Any] | None = None,
                 models: Any = None,
                 groups: Any = None,
                 runs: Any = None):
        self.windows = windows      # WindowManager: create/list/get/update/pause/resume/delete/status/dispatch
        self.jobs = jobs            # JobManager: create/list/get/update/pause/resume/remove/run_now
        self.sessions = sessions    # SessionManager: get/compress/reset/inject
        self.workspaces = workspaces  # create/list/assign
        self.memory = memory        # MemoryService
        self.config = config        # get/set/report_set
        self.progress = progress
        # self-upgrade: (check_remote: bool) -> dict  /  (ref, force, start_delay) -> dict
        self.self_status = self_status
        self.self_update = self_update
        # T9.4 指挥链：管理员→主管 的指令下发（`supervisor_command` 用）
        self.supervision = supervision
        # v0.10.17：模型目录（管理员只能"选"，不能自己拉/造模型）
        self.models = models
        # v0.10.20：群组（共享工作频道）——圆桌测试暴露"管理员没有任何 group 工具"，
        # owner 让建群组时只能退化成"共享工作区+多窗口"土办法（DB 里 0 个群组）。
        self.groups = groups
        # v0.10.37（P0 · 逻辑复核 W1/W2/W3）：运行台账 + 取消。
        # owner 在对话里"把前端站做完 / 进度怎么样 / 停掉"以前**全都没入口** ——
        # 管理员没有任何"启动运行"的工具（唯一歪路是 task_create + task_run_now，
        # 结果变成定时任务），progress_report 也读不到群组运行，更没有取消原语。
        self.runs = runs
        # 配置落盘（审查报告 P1-9）：`profile_save`/`profile_remove` 改的是内存里的
        # app config，**不调 persist 就等于重启即丢**。Web 路由那边是调了的
        # （`web/routes/settings.py`），agent 路径漏了。
        self.persist = persist


class FnTool:
    """Adapter turning a plain async function into the Tool protocol."""

    def __init__(self, name: str, description: str, parameters: dict[str, Any],
                 fn: Callable[[dict[str, Any], ToolContext], Awaitable[ToolResult] | ToolResult],
                 permission: str = "read"):
        self.name = name
        self.description = description
        self.parameters = parameters
        self.permission = permission
        self._fn = fn

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            out = self._fn(args, ctx)
            if hasattr(out, "__await__"):
                out = await out
            return out
        except Exception as e:  # noqa: BLE001
            logger.exception("admin tool %s failed", self.name)
            return ToolResult.failure(f"{self.name} failed: {e}")


_OBJ = {"type": "object", "properties": {}}


def _props(**kw: Any) -> dict[str, Any]:
    """工具参数对象。

    `_p(..., required=True)` 只是给这里用的**标记**，必须在这里摘掉——
    属性里的 `"required": true` 是**非法 JSON Schema**，而 DeepSeek 会严格校验整轮
    函数定义，直接 400（owner 实测）：
      Invalid schema for function 'approve_decision': true is not of type "array"
    """
    required = [k for k, v in kw.items() if v.pop("_required", False)]
    return {"type": "object", "properties": kw, "required": required}


def _p(t: str, desc: str, required: bool = False, **extra: Any) -> dict[str, Any]:
    d: dict[str, Any] = {"type": t, "description": desc}
    d.update(extra)
    if required:
        d["_required"] = True     # 由 _props 收走；绝不发到线上
    return d


def build_admin_tools(svc: AdminServices) -> list[Any]:
    tools: list[Any] = []
    W, J, S = svc.windows, svc.jobs, svc.sessions
    M = getattr(svc, "models", None)

    def need(obj: Any, name: str) -> None:
        if obj is None:
            raise RuntimeError(f"service {name} not wired")

    # ------------------------------------------------------------- windows
    def _catalog_models() -> list[dict]:
        if M is None:
            return []
        try:
            return [m for m in M.catalog() if m.get("enabled", 1)]
        except Exception:  # noqa: BLE001 — 目录查询失败按"无目录"处理
            logger.warning("model catalog lookup failed", exc_info=True)
            return []

    def _check_model_in_catalog(name: str) -> str:
        """工位模型必须来自模型目录（空 = 继承）。

        v0.10.17（owner 决定）：**不搞"默认模型"了，全从模型目录里配**；
        管理员不能自己拉模型，只能从模型页里的列表选。以前这里随手写个名字也能过，
        请求就打到 profile 的端点上，报错看起来还像"模型配置没配好"。
        返回空串 = 通过，否则返回给人看的失败原因。
        """
        name = (name or "").strip()
        if not name:
            return ""
        entries = _catalog_models()
        if not entries:
            return ("模型目录是空的：先让用户在「模型管理」页拉取/新增模型，"
                    "再选一个（管理员不能自己拉模型）")
        if any(str(m.get("model") or "") == name for m in entries):
            return ""
        avail = "、".join(str(m.get("model") or "") for m in entries[:12])
        return f"模型「{name}」不在模型目录里，不能使用。可选：{avail}"

    async def window_create(args: dict, ctx: ToolContext) -> ToolResult:
        need(W, "windows")
        bad = _check_model_in_catalog(args.get("model", ""))
        if bad:
            return ToolResult.failure(bad)
        params: dict[str, Any] = {}
        if args.get("compact_threshold") not in (None, ""):
            params["compact_threshold"] = args["compact_threshold"]
        if args.get("max_context_tokens") not in (None, ""):
            params["max_context_tokens"] = args["max_context_tokens"]
        if args.get("max_iterations") not in (None, ""):
            params["max_iterations"] = args["max_iterations"]
        try:
            w = W.create(name=args["name"], role=args.get("role", "worker_programmer"),
                         workspace_path=args["workspace"], model=args.get("model", ""),
                         mode=args.get("mode", "BUILD"),
                         llm_profile=args.get("llm_profile", ""),
                         params=params or None)
        except ValueError as e:  # 参数越界 / 重名 / 未知角色 → 让模型看见人话
            return ToolResult.failure(f"建工位失败：{e}")
        extra = f"，压缩阈值 {params['compact_threshold']}" if "compact_threshold" in params else ""
        if "max_iterations" in params:
            extra += f"，轮次上限 {params['max_iterations']}"
        return ToolResult.success(f"window created: {w.id} ({w.name}){extra}", window_id=w.id)

    tools.append(FnTool("window_create",
        "Create an employee window (workstation). Omit `model`/`llm_profile` unless the user "
        "asked for a specific model: empty means the new window inherits the same model the "
        "admin itself runs on, which is the desired default. `compact_threshold` (0.3~0.95) is "
        "how full the context may get before the app compacts it; `max_iterations` (1~200) is "
        "the per-task tool-round cap. Ask the user when they care about cost/context, otherwise "
        "leave them empty (= inherit the global default).",
        _props(name=_p("string", "window name", True), role=_p("string", "role, default worker_programmer"),
               workspace=_p("string", "workspace path", True),
               model=_p("string", "model override; leave empty to inherit the admin's model"),
               mode=_p("string", "BUILD|PLAN|AUTO, default BUILD"),
               llm_profile=_p("string", "named LLM config set to use (empty = inherit)"),
               compact_threshold=_p("number", "context compaction threshold 0.3~0.95 (empty = inherit)"),
               max_context_tokens=_p("integer", "context window override in tokens (empty = inherit)"),
               max_iterations=_p("integer", "per-task tool-round cap 1~200 (empty = inherit)")),
        window_create, "write"))

    async def window_list(args: dict, ctx: ToolContext) -> ToolResult:
        need(W, "windows")
        rows = []
        for w in W.list():
            rows.append(f"{w.id} | {w.name} | role={w.role} | model={w.model} | mode={w.mode} | status={w.status}")
        return ToolResult.success("\n".join(rows) or "(no windows)")

    tools.append(FnTool("window_list", "List all windows with status.", _OBJ, window_list))

    async def window_status(args: dict, ctx: ToolContext) -> ToolResult:
        need(W, "windows")
        info = W.status(args.get("window_id") or args.get("name", ""))
        text = str(info)
        # v0.10.38：附上该窗口**最近的运行**（状态+摘要）——以前只有一个
        # `last_output`（最近一次运行的摘要，400 字符）：连派三个任务时前两个
        # 的结果被覆盖，"任务 X 完成没、产出什么"探测不到（owner 问"员工的活
        # 干完了吗"时管理员只能答"在跑/闲着"，答不了"产出是什么"）。
        # runs 台账是权威源（manual/group/coordinated 全在里面）。
        runs = getattr(svc, "runs", None)
        if runs is not None:
            try:
                lines = []
                # v0.10.41：按工位**直接查**（recent(30) 再筛会被更忙的工位挤掉）
                # 注意：返回的是 **dict**（活跃 + 历史合并），不是对象
                for r in runs.recent_for_window(info.get("window_id", ""), limit=3):
                    lines.append(
                        f"  {r.get('id')} [{r.get('kind')}] {r.get('status')} "
                        f"{str(r.get('started_at'))[:19]} "
                        f"{(r.get('summary') or '')[:100]}")
                if lines:
                    text += "\n最近运行:\n" + "\n".join(lines)
            except Exception:  # noqa: BLE001 — 台账读失败不影响状态本身
                logger.debug("window_status runs lookup failed", exc_info=True)
        return ToolResult.success(text, **{k: v for k, v in info.items() if isinstance(v, (int, str, bool))})

    tools.append(FnTool("window_status", "Detailed status of one window (current task, queue, tokens).",
        _props(window_id=_p("string", "window id or name", True)), window_status))

    async def window_update(args: dict, ctx: ToolContext) -> ToolResult:
        need(W, "windows")
        bad = _check_model_in_catalog(args.get("model", ""))
        if bad:
            return ToolResult.failure(bad)
        fields = {k: v for k, v in args.items()
                  if k in ("name", "model", "mode", "llm_profile") and v is not None and v != ""}
        # 压缩阈值/上下文上限/轮次上限走工位参数覆盖：与**已有覆盖合并**（不是整包替换）
        param_keys = ("compact_threshold", "max_context_tokens", "max_iterations")
        if any(args.get(k) not in (None, "") for k in param_keys):
            try:
                cur = W.get(args["window_id"])
                merged = dict(getattr(cur, "params", {}) or {})
            except Exception:  # noqa: BLE001 — 取不到就当空
                merged = {}
            for key in param_keys:
                if args.get(key) not in (None, ""):
                    merged[key] = args[key]
            fields["params"] = merged
        try:
            w = W.update(args["window_id"], **fields)
        except ValueError as e:
            return ToolResult.failure(f"更新失败：{e}")
        return ToolResult.success(f"updated {w.id}: {fields}")

    tools.append(FnTool("window_update",
        "Update window name/model/mode/llm_profile, and optionally compact_threshold (0.3~0.95), "
        "max_context_tokens, or max_iterations (1~200, the per-task tool-round cap).",
        _props(window_id=_p("string", "window id", True), name=_p("string", "new name"),
               model=_p("string", "new model"), mode=_p("string", "BUILD|PLAN|AUTO"),
               llm_profile=_p("string", "named LLM config set"),
               compact_threshold=_p("number", "context compaction threshold 0.3~0.95"),
               max_context_tokens=_p("integer", "context window in tokens"),
               max_iterations=_p("integer", "per-task tool-round cap 1~200")),
        window_update, "write"))

    for action, verb in (("window_pause", "pause"), ("window_resume", "resume"), ("window_delete", "delete")):
        def make(verb: str):
            async def fn(args: dict, ctx: ToolContext) -> ToolResult:
                need(W, "windows")
                ok = getattr(W, verb)(args["window_id"])
                return ToolResult.success(f"{verb} {args['window_id']}: {'ok' if ok else 'not found'}")
            return fn
        tools.append(FnTool(action, f"{verb.capitalize()} a window.",
            _props(window_id=_p("string", "window id", True)), make(verb), "write"))

    # ---------------------------------------------------------- workspaces
    async def workspace_create(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.workspaces, "workspaces")
        info = svc.workspaces.create(args["path"], git_init=bool(args.get("git_init")))
        return ToolResult.success(f"workspace ready: {info}")

    tools.append(FnTool("workspace_create", "Create a workspace directory (optionally git init).",
        _props(path=_p("string", "absolute directory path", True),
               git_init=_p("boolean", "run git init")), workspace_create, "write"))

    async def workspace_list(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.workspaces, "workspaces")
        return ToolResult.success("\n".join(svc.workspaces.list()) or "(none)")

    tools.append(FnTool("workspace_list", "List known workspaces.", _OBJ, workspace_list))

    async def workspace_assign(args: dict, ctx: ToolContext) -> ToolResult:
        need(W, "windows")
        w = W.update(args["window_id"], workspace_path=args["path"])
        return ToolResult.success(f"window {w.id} workspace -> {args['path']}")

    tools.append(FnTool("workspace_assign", "Point a window at a workspace.",
        _props(window_id=_p("string", "window id", True), path=_p("string", "workspace path", True)),
        workspace_assign, "write"))

    # ---------------------------------------------------------------- jobs
    async def task_create(args: dict, ctx: ToolContext) -> ToolResult:
        need(J, "jobs")
        # v0.10.44：`group` 给了就建成**群组任务**（到点跑一条完整群组流水线，
        # 如"方向/程序员/审查"按小时迭代前端模板）。window_id 用组长工位。
        group_id = ""
        window_id = str(args.get("window_id") or "")
        gname = str(args.get("group") or "").strip()
        if gname:
            if getattr(svc, "groups", None) is None:
                return ToolResult.failure("群组服务不可用")
            try:
                g = svc.groups.get(gname)
            except Exception:
                g = None
            if g is None:
                return ToolResult.failure(f"没有这个群组：{gname}（先用 group_list 查）")
            group_id = g.id
            window_id = window_id or str(getattr(g, "lead_window_id", "") or "")
            if not window_id:
                return ToolResult.failure(f"群组「{g.name}」还没有组长，先 group_assign 设一个")
        if not window_id:
            return ToolResult.failure("window_id 或 group 必须给一个")
        job = J.create(window_id=window_id, name=args["name"], schedule=args["schedule"],
                       prompt=args["prompt"], report_strategy=args.get("report_strategy", "brief"),
                       kind=args.get("kind", "prompt"),
                       report_channel=args.get("report_channel", ""),
                       llm_profile=args.get("llm_profile", ""),
                       group_id=group_id)
        # v0.10.20（圆桌实测）：一次性任务被 park 到远期绝对时间（如 2030-01-01）
        # 后"启用中但永不再跑"。建的时候就警告，别等 owner 在控制台发现。
        from ...services.job_manager import far_future_warning
        warn = far_future_warning(job)
        msg = f"job created: {job.id} ({job.name}) next={job.next_run_at}"
        if warn:
            msg += f"\n{warn}"
        return ToolResult.success(msg, job_id=job.id)

    tools.append(FnTool("task_create",
        "Create a scheduled task for a window OR a group. schedule formats: '30m', "
        "'every 1 hour', 'every monday 9am', '0 9 * * *', ISO timestamp "
        "'2026-02-03T14:00:00'. Pass `group` (name or id) to run a full group pipeline "
        "(lead + members) on each fire — window_id then defaults to the group's lead. "
        "For a one-shot manual run prefer 'in 30m' or a near-term timestamp — a far-future "
        "one-shot never fires by itself (use task_run_now to trigger it).",
        _props(window_id=_p("string", "target window id (required unless `group` is given)"),
               group=_p("string", "group name/id — run a group pipeline instead of one window"),
               name=_p("string", "task name", True),
               schedule=_p("string", "schedule expression", True),
               prompt=_p("string", "what the employee should do", True),
               report_strategy=_p("string", "silent|brief|detailed"),
               kind=_p("string", "prompt|script"),
               report_channel=_p("string", "notifier channel name (empty = all channels)"),
               llm_profile=_p("string", "named LLM config set (empty = inherit window)")),
        task_create, "write"))

    async def task_list(args: dict, ctx: ToolContext) -> ToolResult:
        need(J, "jobs")
        from ...services.job_manager import far_future_warning
        rows = []
        for j in J.list(args.get("window_id")):
            warn = far_future_warning(j)
            rows.append(f"{j.id} | {j.name} | win={j.window_id} | {j.schedule_raw} | "
                        f"enabled={j.enabled} | next={j.next_run_at} | fails={j.fail_count}"
                        + (f"\n    {warn}" if warn else ""))
        return ToolResult.success("\n".join(rows) or "(no jobs)")

    tools.append(FnTool("task_list", "List scheduled tasks.",
        _props(window_id=_p("string", "filter by window")), task_list))

    async def task_update(args: dict, ctx: ToolContext) -> ToolResult:
        need(J, "jobs")
        fields = {k: v for k, v in args.items() if k in ("name", "schedule", "prompt", "report_strategy") and v}
        job = J.update(args["job_id"], **fields)
        return ToolResult.success(f"job updated: {job.id} -> {fields}")

    tools.append(FnTool("task_update", "Update task fields (schedule re-parsed).",
        _props(job_id=_p("string", "job id", True), name=_p("string", "new name"),
               schedule=_p("string", "new schedule"), prompt=_p("string", "new prompt"),
               report_strategy=_p("string", "silent|brief|detailed")), task_update, "write"))

    for action, verb in (("task_pause", "pause"), ("task_resume", "resume"),
                         ("task_remove", "remove"), ("task_run_now", "run_now")):
        def make(verb: str):
            async def fn(args: dict, ctx: ToolContext) -> ToolResult:
                need(J, "jobs")
                # v0.10.46：群组任务的"立即执行"要在后台起整条流水线
                if verb == "run_now" and hasattr(J, "run_now_async"):
                    res = await J.run_now_async(args["job_id"])
                    if not res.get("ok"):
                        return ToolResult.failure(res.get("reason") or "启动失败")
                    return ToolResult.success(
                        f"run_now {args['job_id']}: {res.get('note', '已启动')}")
                kwargs = ({"actor": getattr(ctx, "actor", "") or "system"}
                          if verb in ("pause", "resume") else {})
                out = getattr(J, verb)(args["job_id"], **kwargs)
                return ToolResult.success(f"{verb} {args['job_id']}: {out}")
            return fn
        tools.append(FnTool(action, f"{verb} a task (run_now inserts at queue head).",
            _props(job_id=_p("string", "job id", True)), make(verb), "write"))

    # ------------------------------------------------------------- context
    async def context_view(args: dict, ctx: ToolContext) -> ToolResult:
        need(S, "sessions")
        info = S.view(args["window_id"])
        return ToolResult.success(info["text"], tokens=info.get("tokens", 0), messages=info.get("messages", 0))

    tools.append(FnTool("context_view", "View a window's session context usage and tail.",
        _props(window_id=_p("string", "window id", True)), context_view))

    async def context_compress(args: dict, ctx: ToolContext) -> ToolResult:
        need(S, "sessions")
        rec = await S.compress(args["window_id"])
        return ToolResult.success(f"compacted: replaced {rec.replaced_count if rec else 0} messages")

    tools.append(FnTool("context_compress", "Force context compaction now (anti-loss summary).",
        _props(window_id=_p("string", "window id", True)), context_compress, "write"))

    async def context_reset(args: dict, ctx: ToolContext) -> ToolResult:
        need(S, "sessions")
        n = S.reset(args["window_id"])
        return ToolResult.success(f"context reset, dropped {n} messages")

    tools.append(FnTool("context_reset", "Drop all session messages of a window (memory files kept).",
        _props(window_id=_p("string", "window id", True)), context_reset, "write"))

    async def context_inject(args: dict, ctx: ToolContext) -> ToolResult:
        need(S, "sessions")
        S.inject(args["window_id"], args["text"])
        return ToolResult.success("text injected into window context")

    tools.append(FnTool("context_inject", "Inject a note/answer into a window's context.",
        _props(window_id=_p("string", "window id", True), text=_p("string", "text to inject", True)),
        context_inject, "write"))

    # --------------------------------------------------------------- config
    async def config_get(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.config, "config")
        from ...redact import redact_text
        if args.get("key"):
            val = redact_text(repr(svc.config.get(args['key'])))
            return ToolResult.success(f"{args['key']} = {val}")
        return ToolResult.success(redact_text(str(svc.config.dump())))

    tools.append(FnTool("config_get", "Read global config (all or one key).",
        _props(key=_p("string", "config key")), config_get))

    async def config_set(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.config, "config")
        svc.config.set(args["key"], args["value"])
        return ToolResult.success(f"config set: {args['key']} = {args['value']!r}")

    tools.append(FnTool("config_set", "Set a global config key.",
        _props(key=_p("string", "config key", True), value=_p("string", "value (JSON allowed)", True)),
        config_set, "write"))

    async def report_set(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.config, "config")
        strategy = args.get("strategy", "brief")
        if args.get("job_id"):
            need(J, "jobs")
            J.update(args["job_id"], report_strategy=strategy)
            return ToolResult.success(f"job {args['job_id']} report strategy -> {strategy}")
        svc.config.set("report.default_strategy", strategy)
        return ToolResult.success(f"default report strategy -> {strategy}")

    tools.append(FnTool("report_set", "Set report strategy (default or per job).",
        _props(strategy=_p("string", "silent|brief|detailed", True),
               job_id=_p("string", "optional job id")), report_set, "write"))

    # --------------------------------------------------------- llm profiles
    def _app_cfg():
        need(svc.config, "config")
        app = getattr(svc.config, "app", None)
        if app is None:
            raise RuntimeError("config service has no AppConfig bound")
        return app

    async def profile_list(args: dict, ctx: ToolContext) -> ToolResult:
        app = _app_cfg()
        lines = [f"- (default): {app.llm.provider} {app.llm.base_url} model={app.llm.model or '(unset)'}"
                 + (" [ACTIVE]" if not app.active_llm_profile else "")]
        for name, section in sorted(app.llm_profiles.items()):
            mark = " [ACTIVE]" if name == app.active_llm_profile else ""
            lines.append(f"- {name}: {section.provider} {section.base_url} model={section.model or '(unset)'}{mark}")
        return ToolResult.success("\n".join(lines), active=app.active_llm_profile or "(default)")

    async def model_catalog(args: dict, ctx: ToolContext) -> ToolResult:
        """列出模型目录（管理员**只能从这里选**，不能自己拉取或编造模型名）。"""
        entries = _catalog_models()
        if not entries:
            return ToolResult.success("模型目录是空的 —— 请用户在「模型管理」页拉取或新增模型。")
        cur = ""
        try:
            cur = str(getattr(getattr(M, "app", None), "llm", None).model or "")
        except Exception:  # noqa: BLE001
            cur = ""
        lines = []
        for m in entries:
            mark = " ← 管理员当前" if m.get("model") == cur else ""
            note = (m.get("note") or "").strip().replace("\n", " ")[:60]
            ctx_n = int(m.get("context_window") or 0)
            lines.append(f"{m.get('model')} | {m.get('provider') or '-'} | "
                         f"{'有独立密钥' if m.get('has_api_key') else '用全局密钥'} | "
                         f"上下文 {ctx_n or '继承'}{(' | ' + note) if note else ''}{mark}")
        return ToolResult.success("\n".join(lines))

    tools.append(FnTool("model_catalog",
        "List the model catalog (the ONLY models you may use). You cannot fetch models "
        "from a provider and you must not invent model names.",
        _OBJ, model_catalog))

    async def model_select(args: dict, ctx: ToolContext) -> ToolResult:
        """把目录里的某条设为**管理员模型**，或给某个工位指定。

        只允许选择目录里已有的条目（owner 决定："不搞默认模型了，全从模型目录里自己配"）。
        """
        need(M, "models")
        name = str(args.get("model") or "").strip()
        if not name:
            return ToolResult.failure("要选哪个模型？先用 model_catalog 看列表。")
        entries = _catalog_models()
        hit = [m for m in entries if str(m.get("model") or "") == name]
        if not hit:
            avail = "、".join(str(m.get("model") or "") for m in entries[:12]) or "(目录为空)"
            return ToolResult.failure(f"模型「{name}」不在目录里。可选：{avail}")
        wid = str(args.get("window_id") or "").strip()
        if wid:
            need(W, "windows")
            try:
                w = W.update(wid, model=name)
            except Exception as e:  # noqa: BLE001
                return ToolResult.failure(f"设置工位模型失败：{e}")
            return ToolResult.success(f"工位 {w.id}（{w.name}）已改用模型 {name}")
        res = M.activate(hit[0]["id"])
        note = "（该条目自带密钥，已一并切换）" if res.get("api_key_switched") else ""
        return ToolResult.success(f"管理员模型已切换为 {name}{note}")

    tools.append(FnTool("model_select",
        "Switch the model the ADMIN itself runs on (no window_id), or set one window's "
        "model (with window_id). The model must exist in the catalog — see model_catalog.",
        _props(model=_p("string", "exact model name from model_catalog", True),
               window_id=_p("string", "optional window id; empty = change the admin's own model")),
        model_select, "write"))

    tools.append(FnTool("profile_list", "List named LLM config sets (profiles) and which is active.",
        _OBJ, profile_list))

    async def profile_save(args: dict, ctx: ToolContext) -> ToolResult:
        app = _app_cfg()
        name = str(args["name"]).strip()
        section = app.llm_profiles.get(name) or app.llm.model_copy(deep=True)
        for key in ("provider", "base_url", "model", "api_key", "temperature",
                    "max_context_tokens", "compact_threshold", "request_timeout"):
            if args.get(key) not in (None, ""):
                setattr(section, key, args[key])
        app.save_profile(name, section)
        if args.get("set_active"):
            app.active_llm_profile = name
        saved = _persist_profiles(svc)
        svc.config.db.audit("admin", "profile:save", f"{name} persisted={saved}")
        return ToolResult.success(f"profile saved: {name}"
                                  + (" (active)" if app.active_llm_profile == name else "")
                                  + ("" if saved else "（警告：未能写入磁盘，重启后会丢）"))

    tools.append(FnTool("profile_save",
        "Create or update a named LLM config set (model/base_url/key may be updated partially).",
        _props(name=_p("string", "profile name", True),
               provider=_p("string", "openai_compat|ollama"), base_url=_p("string", "API base url"),
               model=_p("string", "model id"), api_key=_p("string", "api key"),
               temperature=_p("number", "sampling temperature"),
               set_active=_p("boolean", "make this profile the default for new windows")),
        profile_save, "write"))

    async def profile_remove(args: dict, ctx: ToolContext) -> ToolResult:
        app = _app_cfg()
        name = str(args["name"]).strip()
        ok = app.delete_profile(name)
        if ok and app.active_llm_profile == name:
            app.active_llm_profile = ""
        saved = _persist_profiles(svc)
        svc.config.db.audit("admin", "profile:remove", f"{name} persisted={saved}")
        return ToolResult.success((f"removed: {name}" if ok else f"not found: {name}")
                                  + ("" if saved else "（警告：未能写入磁盘，重启后会回来）"))

    tools.append(FnTool("profile_remove", "Delete a named LLM config set (the default one is kept).",
        _props(name=_p("string", "profile name", True)), profile_remove, "write"))

    # --------------------------------------------------------------- memory
    async def memory_write(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.memory, "memory")
        svc.memory.write(args.get("scope", "global"), args["fact"])
        return ToolResult.success(f"memory written ({args.get('scope', 'global')})")

    tools.append(FnTool("memory_write", "Write a fact to memory (global or a window id).",
        _props(scope=_p("string", "'global' or window id"), fact=_p("string", "the fact", True)),
        memory_write, "write"))

    async def memory_recall(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.memory, "memory")
        scope = args.get("scope", "global")
        text = svc.memory.recall(scope) if scope == "global" else svc.memory.recall_window(scope)
        return ToolResult.success(text or "(empty)")

    tools.append(FnTool("memory_recall", "Read memory (global or a window id).",
        _props(scope=_p("string", "'global' or window id")), memory_recall))

    # -------------------------------------------------------------- report
    async def progress_report(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.progress, "progress")
        data = svc.progress()
        return ToolResult.success(data.get("text", str(data)))

    tools.append(FnTool("progress_report", "Summarize all windows, tasks and recent runs.",
        _OBJ, progress_report))

    # ---------------------------------------------------------- self upgrade
    async def self_version(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.self_status, "self_status")
        info = svc.self_status(bool(args.get("check_remote")))
        lines = [f"当前版本: {info.get('version')}",
                 f"构建标记: {info.get('build') or '(none)'}"]
        g = info.get("git") or {}
        if g.get("is_git"):
            lines.append(f"代码来源: git {g.get('describe') or g.get('short') or '?'}"
                         f" @ {g.get('remote') or '(no remote)'}")
        else:
            lines.append("代码来源: 离线 bundle 安装（无 .git）——只能从本机升级")
        lu = info.get("last_update")
        if lu:
            lines.append("上次升级: {status} {prev} → {ver} @ {when}{extra}".format(
                status=lu.get("status"), prev=lu.get("previous") or "?",
                ver=lu.get("version") or "?", when=lu.get("finished_at_iso") or "?",
                extra=("（" + str(lu.get("detail")) + "）") if lu.get("detail") else ""))
        else:
            lines.append("上次升级: 无记录")
        if lu and lu.get("status") == "success" and lu.get("version") \
                and lu.get("version") == (lu.get("previous") or ""):
            # 版本号没变却报 success：要么这次发布确实没 bump 版本，要么**重启没生效**
            # （游离进程占着端口时，健康检查读到的就是旧进程）。如实提示，不要报喜。
            seen = lu.get("observed") or {}
            lines.append("注意: 升级后版本号与升级前相同——若本次发布本应改版本号，"
                         f"很可能是重启没生效，请核对 /healthz 的 pid（本次观测 pid={seen.get('pid')}）")
        remote = info.get("remote")
        if isinstance(remote, dict):
            if not remote.get("ok"):
                lines.append(f"远端检查: 失败（{remote.get('error')}）")
            elif remote.get("update_available"):
                lines.append(f"远端检查: 有新版本可升级（{str(remote.get('remote'))[:10]}）")
            else:
                lines.append("远端检查: 已是最新")
        return ToolResult.success("\n".join(lines),
                                  version=info.get("version"), last_update=lu or {})

    tools.append(FnTool("self_version",
        "Show DogBuddyCn's own version, where its code came from, the result of the last "
        "self-upgrade, and (with check_remote=true) whether the remote has a newer commit.",
        _props(check_remote=_p("boolean", "also ask the git remote (needs network)")),
        self_version))

    async def self_update(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.self_update, "self_update")
        res = svc.self_update(
            ref=str(args.get("ref") or "").strip(),
            force=bool(args.get("force")),
            start_delay=int(args.get("start_delay") or 45))
        if not res.get("started"):
            return ToolResult.failure(f"无法启动自升级: {res.get('error') or res}")
        return ToolResult.success(
            "自升级已在后台启动（pid {pid}）。\n"
            "流程：等待 {d}s（让本轮对话落盘）→ 拉取代码 → 装依赖 → 重启服务 → "
            "健康检查断言新版本号 → 不通过则自动回滚。\n"
            "**请立刻结束本轮回复**，不要继续调用工具（服务马上会重启）。\n"
            "告诉用户：升级进行中，约 1~2 分钟后可以再问一次「现在什么版本」查看结果。\n"
            "升级日志: {log}".format(pid=res.get("pid"), d=res.get("start_delay"),
                                     log=res.get("log")),
            started=True, pid=res.get("pid"))

    tools.append(FnTool("self_update",
        "Upgrade DogBuddyCn's own code from the git remote (fetch → install deps → restart → "
        "health check → rollback on failure). Returns immediately; the service restarts ~45s "
        "later, so end the turn right after calling it. Only call when the user asks to "
        "upgrade/update the software.",
        _props(ref=_p("string", "git ref, default origin/main"),
               force=_p("boolean", "stash local code changes instead of aborting"),
               start_delay=_p("integer", "seconds to wait before switching code (default 45)")),
        self_update, "shell"))

    # -------------------------------------------------- T9.4 管理员 → 主管（P1-1）
    async def supervisor_command(args: dict, ctx: ToolContext) -> ToolResult:
        """把目标/优先级下发给项目主管（指挥链的第一跳）。

        初版这里**没有任何入口**：`SupervisionService.command()` 零调用者，
        四向信息流的第一向在生产里不可达（审查报告 P1-1）。
        """
        sup = getattr(svc, "supervision", None)
        if sup is None:
            return ToolResult.failure("指挥链服务不可用（supervision 未注入）")
        pid = str(args.get("project_id") or "").strip()
        text = str(args.get("text") or "").strip()
        if not pid or not text:
            return ToolResult.failure("project_id 与 text 都不能为空")
        if svc.windows is not None and svc.windows.get(pid) is not None:
            return ToolResult.failure(f"{pid} 是一个工位 id，不是项目 id——请用 window_list 之外的项目列表确认。")
        try:
            target = sup.supervisor_for(pid)
        except Exception as e:  # noqa: BLE001
            return ToolResult.failure(f"无法解析项目主管：{e}")
        if not target:
            return ToolResult.failure(
                f"项目 {pid} 还没有主管工位：请先建一个 role=supervisor 的工位，"
                f"并用 project_patch 把 owner_supervisor_id 指到它（或把主管工位挂进该项目）。")
        sup.command(pid, text)
        return ToolResult.success(f"已把指令下发给项目 {pid} 的主管工位 {target}。",
                                  project_id=pid, supervisor=target)

    tools.append(FnTool("supervisor_command",
        "Send a goal / instruction from the ADMIN to a project's SUPERVISOR "
        "(管理员→主管，指挥链第一跳). The supervisor then breaks it down and dispatches to its "
        "project's workers. Use this instead of dispatching to employee windows directly when "
        "the project has a supervisor.",
        _props(project_id=_p("string", "project id", True),
               text=_p("string", "the goal/instruction to hand down", True)),
        supervisor_command, "write"))

    # -------------------------------------------------- T9.6 审批闭环（P1-6）
    async def approve_decision(args: dict, ctx: ToolContext) -> ToolResult:
        """主管裁决一条**投给自己**的待批事项（员工升级上来的高危操作）。

        初版完全没有这个通道：`loop.py` 把审批升级给主管后只投一条文本就返回失败，
        主管手上**没有任何工具**能批准它 → 操作永久卡死（"配了主管反而更差"：
        无主管时用户还能在控制台批准并重放）。现在升级会落 `pending_decisions`，
        这个工具负责把它裁决掉，员工那边的 `decisions.wait()` 随即拿到答复并重放。
        """
        decisions = (getattr(ctx, "extra", None) or {}).get("decisions")
        if decisions is None:
            return ToolResult.failure("待决事项服务不可用（decisions 未注入）")
        try:
            did = int(args.get("decision_id"))
        except (TypeError, ValueError):
            return ToolResult.failure("decision_id 必须是整数")
        approve = bool(args.get("approve"))
        d = None
        try:
            d = ctx.db.get_pending_decision(did) if getattr(ctx, "db", None) is not None else None
        except Exception as e:  # noqa: BLE001
            return ToolResult.failure(f"查询待决事项失败：{e}")
        if d is None:
            return ToolResult.failure(f"待决事项 #{did} 不存在")
        if d.status != "pending":
            return ToolResult.failure(f"待决事项 #{did} 已经是 {d.status}，无需再裁决。")
        # 只能裁决**投给自己**的（防止代理去批别的工位/别的项目的审批）。
        # system 作用域（管理员）例外——它是全权层，也是升级链的终点。
        scope = getattr(ctx, "scope", None)
        is_system = bool(getattr(scope, "is_system", False))
        if not is_system and str(getattr(d, "window_id", "")) != str(ctx.window_id or ""):
            return ToolResult.failure(
                f"待决事项 #{did} 不属于你（收件人 {getattr(d, 'window_id', '?')}），无权裁决。")
        answer = "批准" if approve else "拒绝"
        if decisions.answer(did, answer) is None:
            return ToolResult.failure(f"裁决 #{did} 失败（可能已被别处处理）")
        return ToolResult.success(
            f"已{'批准' if approve else '拒绝'}待决事项 #{did}；"
            + ("申请方将继续执行该操作。" if approve else "申请方会收到拒绝并停止该操作。"),
            decision_id=did, approved=approve)

    tools.append(FnTool("approve_decision",
        "Approve or reject a pending approval request that was escalated TO YOU by a worker "
        "(high-risk operation needing your sign-off). Use `decision_list`/the console to see "
        "the id — it is also quoted in the escalation message.",
        _props(decision_id=_p("integer", "pending decision id", True),
               approve=_p("boolean", "true = 批准, false = 拒绝", True)),
        approve_decision, "write"))

    async def decision_list(args: dict, ctx: ToolContext) -> ToolResult:
        """列出**投给自己**的待裁决事项（主管的收件箱）。"""
        decisions = (getattr(ctx, "extra", None) or {}).get("decisions")
        if decisions is None:
            return ToolResult.failure("待决事项服务不可用（decisions 未注入）")
        try:
            items = [d for d in decisions.list(status="pending", limit=100)
                     if is_system
                     or str(getattr(d, "window_id", "")) == str(ctx.window_id or "")]
        except Exception as e:  # noqa: BLE001
            return ToolResult.failure(f"读取待决事项失败：{e}")
        if not items:
            return ToolResult.success("(没有待你裁决的事项)")
        lines = [f"#{d.id} {'⚠️' if getattr(d, 'source', '') == 'escalated_to_supervisor' else '❓'} "
                 f"{str(d.question).splitlines()[0][:120]}" for d in items]
        return ToolResult.success("\n".join(lines), count=len(items))

    tools.append(FnTool("decision_list",
        "List the pending approval requests / questions waiting for YOU (the supervisor's inbox).",
        _OBJ, decision_list))

    # -------------------------------------------- 群组（共享工作频道，v0.10.20）
    # 圆桌测试（2026-10-15）暴露的缺口：管理员**没有任何 group 工具**，owner 说
    # "建个群组让他们自己聊"时，管理员只能退化成"共享工作区 + 多窗口圆桌"的土办法
    # （它自己在对话里说明了这一点），于是 DB 里 0 个群组、前端群组页永远空白。
    # 这里补上四个工具：建/列/加成员/发频道。工人消息在窗口 assign 进组后由
    # WindowSession.append 自动带 group_id 进频道（T3.1 既有机制）。
    async def group_create(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.groups, "groups")
        name = str(args.get("name") or "").strip()
        if not name:
            return ToolResult.failure("群组名不能为空")
        try:
            g = svc.groups.create(
                name, description=str(args.get("description") or ""),
                lead_window_id=str(args.get("lead_window") or ""),
                project_id=str(args.get("project_id") or ""))
        except ValueError as e:  # 重名等 → 让人看见原因
            return ToolResult.failure(f"建群组失败：{e}")
        return ToolResult.success(
            f"group created: {g.id} ({g.name})。用 group_assign 把工位拉进来，"
            f"之后他们的会话会自动进入共享频道。", group_id=g.id)

    tools.append(FnTool("group_create",
        "Create a group (shared work channel) so several windows can collaborate on one "
        "job. Then use group_assign to add member windows; their session messages then "
        "flow into the group channel automatically.",
        _props(name=_p("string", "group name", True),
               description=_p("string", "what this group is for"),
               lead_window=_p("string", "lead window id/name (summarizes at the end)"),
               project_id=_p("string", "attach a project so members share its root dir")),
        group_create, "write"))

    async def group_list(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.groups, "groups")
        groups = svc.groups.list()
        if not groups:
            return ToolResult.success("(还没有群组——用 group_create 建一个)")
        lines = []
        for g in groups:
            try:
                members = svc.groups.members(g.id)
            except Exception:  # noqa: BLE001 — 单个群的成员渲染失败不拖垮列表
                members = []
            names = "、".join(
                f"{m['window_name']}{'👑' if m.get('role') == 'lead' else ''}"
                for m in members) or "（无成员）"
            lines.append(f"- {g.name} [{g.id}] 成员 {len(members)}：{names}")
        return ToolResult.success("\n".join(lines), count=len(groups))

    tools.append(FnTool("group_list", "List all groups with their members.",
                        _OBJ, group_list))

    async def group_assign(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.groups, "groups")
        gref = str(args.get("group_id") or "").strip()
        win = str(args.get("window") or "").strip()
        if not gref or not win:
            return ToolResult.failure("group_id 与 window 都不能为空")
        try:
            g = svc.groups.assign(gref, win, role=str(args.get("role") or "member"))
        except ValueError as e:  # 组不存在 / 工位不存在 → 让人看见原因
            return ToolResult.failure(f"加成员失败：{e}")
        return ToolResult.success(
            f"已把工位 {win} 加入群组 {g.name}（{args.get('role') or 'member'}）。"
            f"它之后的会话消息会自动进入群共享频道。", group_id=g.id)

    tools.append(FnTool("group_assign",
        "Add a window to a group as member or lead. From then on the window's session "
        "messages flow into the group's shared channel (visible in the console 群组 page).",
        _props(group_id=_p("string", "group id or name", True),
               window=_p("string", "window id or name", True),
               role=_p("string", "member|lead (lead summarizes)")),
        group_assign, "write"))

    async def group_channel_post(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.groups, "groups")
        gref = str(args.get("group_id") or "").strip()
        text = str(args.get("text") or "").strip()
        if not gref or not text:
            return ToolResult.failure("group_id 与 text 都不能为空")
        try:
            m = svc.groups.post(gref, str(getattr(ctx, "window_id", "") or "admin"), text)
        except ValueError as e:
            return ToolResult.failure(f"发频道失败：{e}")
        return ToolResult.success(
            f"已发进群组 {gref} 的共享频道（控制台群组页可见）。",
            message_id=m["id"])

    tools.append(FnTool("group_channel_post",
        "Post a message into a group's shared channel — use it to hand conclusions, "
        "decisions or instructions to the whole group. Members see it in the channel "
        "and in their next group run's recap.",
        _props(group_id=_p("string", "group id or name", True),
               text=_p("string", "message content", True)),
        group_channel_post, "write"))

    # ---------------------------------------------- 运行（v0.10.37 · P0）
    # 逻辑复核 W1/W2/W3：owner 在对话里"把前端站做完 / 进度怎么样 / 停掉吧"，
    # 管理员以前**全都没有入口** —— 没有任何"启动运行"的工具（唯一歪路是
    # `task_create` + `task_run_now`，于是"一次编排运行"变成了"一个定时任务"），
    # `progress_report` 也读不到群组运行（只读 windows.status + cron 的 job_runs），
    # 更没有取消入口（`AgentLoop`/`TaskQueue` 都没有）。这里一次补齐。
    async def _run_group_now(gref: str, prompt: str, ctx: ToolContext) -> dict:
        """先登记**父运行**，再跑群组；跑完收尾。"""
        from ..core.roles import get_role as _get_role  # noqa: F401 — 保持导入一致性

        grp = svc.groups.get(gref) if hasattr(svc.groups, "get") else None
        if grp is None:
            raise ValueError(f"群组不存在：{gref}")
        parent = None
        if svc.runs is not None:
            parent = svc.runs.start(kind="group", group_id=grp.id,
                                    group_name=getattr(grp, "name", "") or "",
                                    project_id=getattr(grp, "project_id", "") or "",
                                    window_id=getattr(grp, "lead_window_id", "") or "",
                                    prompt_chars=len(prompt))
        try:
            out = await svc.groups.run(grp.id, prompt)
        except BaseException as e:  # noqa: BLE001
            if parent is not None:
                import asyncio as _aio
                svc.runs.finish(parent.id, "cancelled" if isinstance(e, _aio.CancelledError)
                                else "failed", summary=str(e)[:400])
            raise
        if parent is not None:
            out["run_id"] = parent.id
            limited = int(out.get("rate_limited") or 0)
            svc.runs.finish(parent.id, "done",
                            summary=(f"[限速暂停 {limited} 项] " if limited else "")
                            + (out.get("summary") or "")[:800])
        return out

    async def group_run(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.groups, "groups")
        gref = str(args.get("group") or "").strip()
        prompt = str(args.get("prompt") or "").strip()
        if not gref or not prompt:
            return ToolResult.failure("group 与 prompt 都不能为空")
        try:
            out = await _run_group_now(gref, prompt, ctx)
        except ValueError as e:
            return ToolResult.failure(f"启动群组任务失败：{e}")
        except Exception as e:  # noqa: BLE001
            return ToolResult.failure(f"启动群组任务失败：{e}")
        limited = int(out.get("rate_limited") or 0)
        delegated = sum(1 for x in out.get("steps", []) if x.get("delegated"))
        return ToolResult.success(
            f"群组任务已完成：{out.get('group_name')} · {len(out.get('steps', []))} 步"
            f"（组长派活 {delegated} 项，限速暂停 {limited} 项）run={out.get('run_id', '')}\n"
            f"{(out.get('summary') or '')[:1200]}",
            run_id=out.get("run_id", ""), rate_limited=limited)

    tools.append(FnTool("group_run",
        "Run a group task NOW (the lead plans, delegates to members via member_dispatch, "
        "then summarizes and joins their results). Use this to start real multi-employee "
        "work the owner asked for. It waits for the run and returns the summary; the run "
        "is visible in the console and can be stopped with run_cancel.",
        _props(group=_p("string", "group id or name", True),
               prompt=_p("string", "the task for the whole group", True)),
        group_run, "write"))

    async def window_dispatch(args: dict, ctx: ToolContext) -> ToolResult:
        need(svc.windows, "windows")
        ref = str(args.get("window") or "").strip()
        prompt = str(args.get("prompt") or "").strip()
        if not ref or not prompt:
            return ToolResult.failure("window 与 prompt 都不能为空")
        w = svc.windows.get(ref)
        if w is None:
            return ToolResult.failure(f"工位不存在：{ref}")
        try:
            handle = svc.windows.dispatch_manual(w.id, prompt)
        except RuntimeError as e:      # Router 接管中：不能绕过 WorkItem
            return ToolResult.failure(str(e))
        if handle is None:
            return ToolResult.failure("派单未入队（队列已满或台账不可用）")
        run_id = getattr(handle, "run_id", "")
        return ToolResult.success(
            f"已把任务派给「{w.name}」（后台运行，run={run_id or '（未登记）'}）。"
            f"用 run_list 看进度、run_cancel 停止。", window_id=w.id, run_id=run_id)

    tools.append(FnTool("window_dispatch",
        "Dispatch a prompt to ONE employee window right now (runs in the background). "
        "Use it for a single-employee task; use group_run when several employees "
        "should collaborate.",
        _props(window=_p("string", "window id or name", True),
               prompt=_p("string", "the task for that employee", True)),
        window_dispatch, "write"))

    async def run_list(args: dict, ctx: ToolContext) -> ToolResult:
        if svc.runs is None:
            return ToolResult.failure("运行台账不可用")
        limit = int(args.get("limit") or 10)
        live = svc.runs.active()
        recent = svc.runs.recent(limit=limit)
        lines = ["## 正在跑"]
        for r in live:
            lines.append(f"- {r.id} [{r.kind}] {r.window_name or r.group_name or '-'} "
                         f"phase={r.phase or '-'} status={r.status} "
                         f"限速暂停{r.pause_count}次/共{r.paused_seconds:.0f}s")
        if not live:
            lines.append("- (无)")
        lines.append("## 最近")
        for d in recent[:limit]:
            lines.append(f"- {d.get('id')} [{d.get('kind')}] "
                         f"{d.get('window_name') or d.get('group_name') or '-'} "
                         f"status={d.get('status')} {str(d.get('summary') or '')[:60]}")
        return ToolResult.success("\n".join(lines), live=len(live))

    tools.append(FnTool("run_list",
        "List what is running right now plus recent runs (id / kind / window / status / "
        "how many times rate limits paused it). Use it to answer '进度怎么样' — window "
        "status alone does NOT show group runs.",
        _props(limit=_p("integer", "how many recent runs to show (default 10)", False)),
        run_list, "read"))

    async def run_cancel(args: dict, ctx: ToolContext) -> ToolResult:
        rid = str(args.get("run_id") or "").strip()
        if not rid:
            return ToolResult.failure("run_id 不能为空（先用 run_list 查）")
        if svc.windows is not None and hasattr(svc.windows, "cancel_run"):
            out = svc.windows.cancel_run(rid)
        elif svc.runs is not None:
            out = svc.runs.cancel(rid)
        else:
            return ToolResult.failure("运行台账不可用")
        if not out.get("ok"):
            return ToolResult.failure(f"取消失败：{out.get('reason', out)}")
        if out.get("already"):
            return ToolResult.success(f"这次运行已经是终态（{out.get('status')}），无需取消。")
        extra = []
        if out.get("interrupted"):
            extra.append("已打断正在执行的那一项")
        if out.get("dropped"):
            extra.append(f"已从队列拿掉 {out['dropped']} 项")
        if out.get("children_cancelled"):
            extra.append(f"级联取消子运行 {len(out['children_cancelled'])} 个")
        return ToolResult.success(
            f"已取消 {rid}（{'；'.join(extra) or '已标记取消'}）。已产出的文件保留，"
            f"**不算失败**。")

    tools.append(FnTool("run_cancel",
        "Cancel a running task (idempotent). Nothing is deleted: artifacts stay on disk "
        "and it is NOT recorded as a failure. Use it when the owner says stop / stuck.",
        _props(run_id=_p("string", "run id from run_list", True)),
        run_cancel, "write"))

    async def run_retry(args: dict, ctx: ToolContext) -> ToolResult:
        """v0.10.40（owner）：异常导致循环停下后，管理员要把未完成的任务**唤醒**。"""
        if svc.runs is None:
            return ToolResult.failure("运行台账不可用")
        rid = str(args.get("run_id") or "").strip()
        if not rid:
            return ToolResult.failure("run_id 不能为空（先用 run_list 查）")
        from ...services.run_retry import retry_run as _retry
        out = await _retry(svc, rid)
        if not out.get("ok"):
            return ToolResult.failure(out.get("reason", "重试失败"))
        return ToolResult.success(
            f"已唤醒 {rid}：{out.get('note', '')}",
            **{k: v for k, v in out.items() if k in ("mode", "run_id") and isinstance(v, str)})

    tools.append(FnTool("run_retry",
        "Wake up an unfinished run after it stopped abnormally (error, crash, process "
        "restart, rate-limit pause, iteration cap). It cancels the stuck one first, then "
        "re-dispatches the ORIGINAL task text stored in the run ledger — so it still works "
        "after a restart. Find the id with run_list (status failed/interrupted/timeout/"
        "partial/paused). Runs created before v0.10.40 may lack the original text; then tell "
        "the owner to re-dispatch instead of guessing.",
        _props(run_id=_p("string", "run id from run_list", True)),
        run_retry, "write"))

    async def run_status(args: dict, ctx: ToolContext) -> ToolResult:
        if svc.runs is None:
            return ToolResult.failure("运行台账不可用")
        rid = str(args.get("run_id") or "").strip()
        run = svc.runs.get(rid)
        if run is None:
            return ToolResult.failure(f"没有这个运行：{rid}")
        kids = [x for x in svc.runs.active() if x.parent_run_id == rid]
        text = (f"{run.id} [{run.kind}] status={run.status} phase={run.phase or '-'} "
                f"step={run.step_no}/{run.steps_total}\n"
                f"工位={run.window_name or run.window_id or '-'} "
                f"群组={run.group_name or run.group_id or '-'}\n"
                f"开始={run.started_at} 更新={run.updated_at} 结束={run.finished_at or '-'}\n"
                f"限速暂停 {run.pause_count} 次 / 共 {run.paused_seconds:.0f}s\n"
                f"摘要：{(run.summary or '')[:600]}")
        if kids:
            text += "\n子运行：\n" + "\n".join(
                f"- {k.id} {k.window_name} phase={k.phase} status={k.status}" for k in kids)
        return ToolResult.success(text)

    tools.append(FnTool("run_status",
        "Detailed status of ONE run: phase, step, how long, how many rate-limit pauses, "
        "its child runs (members the lead delegated to) and the latest summary.",
        _props(run_id=_p("string", "run id from run_list", True)),
        run_status, "read"))

    # -------------------------------------------- 宿主机运维（v0.10.29）
    # `server_exec` 声明 `required_scope="system"` —— 只有管理员过得去。但它以前
    # **只挂在员工工具箱里**，于是员工每次调用都被 fail-closed 拒绝（今天实测：
    # 管理员把"整理线上工作区"派给 worker-1 → 先被拒 server_exec、再被边界守卫拦
    # 绝对路径，任务根本做不到），而唯一合法调用者**没有这个工具**（管理员自己在
    # 对话里如实报告"工具未挂载"）。这里把它装进管理员的注册表。
    from ...tools.server_exec import ServerExecTool
    tools.append(ServerExecTool())

    # -------------------------------------------- MCP 桥接（v0.32.0）
    # 之前 MCP bridge 只把工具注册进工位 registry，但角色白名单是静态的 →
    # 没有任何 agent 能调用（端到端不可达）。管理员通过 mcp_call 统一调用，
    # 受 system 作用域保护；MCP 工具的 permission/required_scope 仍由 wrapper 约束。
    async def mcp_call(args: dict, ctx: ToolContext) -> ToolResult:
        need(W, "windows")
        bridge = getattr(W, "mcp_bridge", None)
        if bridge is None or not getattr(bridge, "started", False):
            return ToolResult.failure(
                "MCP 未启用：在 config 里设置 mcp.enabled=true 与 mcp.servers 后重启服务")
        tools = {t.name: t for t in (getattr(bridge, "tools", None) or [])}
        if not tools:
            return ToolResult.failure("MCP 已启用但没有发现任何工具（检查 mcp.servers / 重启）")
        name = str(args.get("tool") or "").strip()
        if not name:
            lines = ["可用 MCP 工具："]
            for n in sorted(tools):
                t = tools[n]
                lines.append(f"- {n} [{getattr(t, 'permission', 'read')}] {getattr(t, 'description', '')[:100]}")
            return ToolResult.success("\n".join(lines), tools=sorted(tools))
        tool = tools.get(name)
        if tool is None:
            return ToolResult.failure(
                f"没有 MCP 工具 {name}。可用：{', '.join(sorted(tools))}")
        arguments = args.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}
        return await tool.execute(arguments, ctx)

    tools.append(FnTool("mcp_call",
        "Call an external MCP tool bridged into DogBuddyCn. Omit `tool` to list available "
        "MCP tools. MCP tools are external and their permission is conservative (read by "
        "default; configure mcp.permissions to upgrade). Admin-only (system scope).",
        _props(tool=_p("string", "MCP tool name (mcp_<server>_<tool>); empty = list tools"),
               arguments=_p("object", "arguments object for the MCP tool")),
        mcp_call, "write"))

    return tools


# --------------------------------------------------------------- T9.2 作用域元数据
#: 需要 **system** 作用域的（仅管理员）：全局配置 / 密钥相关 / 账号 / 自升级 / 全局记忆
SYSTEM_TOOL_NAMES: frozenset[str] = frozenset({
    "config_get", "config_set",
    "profile_list", "profile_save", "profile_remove",
    "report_set",                     # 全局上报策略
    "self_version", "self_update",    # 自升级：绝不下放给主管
    "memory_write", "memory_recall",  # 全局记忆（主管只有项目/工位记忆）
    "supervisor_command",             # 管理员→主管 的指令下发（T9.4，主管不能命令自己）
    "server_exec",                    # v0.10.29：宿主机命令（面板 agent API），仅管理员
    "mcp_call",                       # v0.32.0：外部 MCP 工具（仅管理员，system 作用域）
    # v0.10.37（P0）：启动/查看/取消运行 —— 主管**不给**（它管项目，不负责全局运行台账）
    "group_run", "window_dispatch", "run_list", "run_cancel", "run_status",
    "run_retry",  # v0.10.40：唤醒未完成的运行（异常/重启/限速暂停之后）
})

#: 需要 **project** 作用域的：管本项目里的工位 / 任务 / 上下文 / 工作区
PROJECT_TOOLS: frozenset[str] = frozenset({
    "window_create", "window_list", "window_status", "window_update",
    "window_pause", "window_resume", "window_delete",
    "workspace_create", "workspace_list", "workspace_assign",
    "task_create", "task_list", "task_update", "task_pause", "task_resume",
    "task_remove", "task_run_now",
    "context_view", "context_compress", "context_reset", "context_inject",
    "progress_report",
    # T9.6 审批闭环（P1-6）：主管裁决员工升级上来的高危操作
    "approve_decision", "decision_list",
    # v0.10.20 群组（共享工作频道）：圆桌测试暴露"管理员没有 group 工具"。
    # 放 project 级 = 主管也能编排自己项目里的群组；运行时 gate 按
    # group/window 归属 fail-closed（跨项目的工位/群组会被拒）。
    "group_create", "group_list", "group_assign", "group_channel_post",
})


def annotate_scopes(tools: list[Any]) -> list[Any]:
    """给每个工具打上 `required_scope`。

    **未知名字按 system 处理**（fail-closed：新加的管理工具默认不下放给主管，
    必须显式纳入 `PROJECT_TOOLS` 才能给主管用）。
    """
    for t in tools:
        name = getattr(t, "name", "")
        t.required_scope = "project" if name in PROJECT_TOOLS else "system"
    return tools


def build_management_tools(svc: "AdminServices", scopes: set[str] | None = None) -> list[Any]:
    """按所需 scope 装配管理工具。

    `scopes=None` = 全装（管理员）。`scopes={"project"}` = 只装项目级（主管）。
    """
    tools = annotate_scopes(build_admin_tools(svc))
    if scopes is None:
        return tools
    return [t for t in tools if getattr(t, "required_scope", "system") in scopes]


def build_supervisor_tools(svc: "AdminServices", scopes: set[str] | None = None) -> list[Any]:
    """主管的管理工具集：**只含 project 级**（不含 config / self_update / 全局记忆）。"""
    return build_management_tools(svc, scopes=scopes or {"project"})
