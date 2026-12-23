# DogBuddyCn 开发路线图 / 外包交接文档

> 面向接手本项目的开发 Agent。本文档 = **决策定稿** + **批次任务卡** + 已确认缺陷（带代码位置）+ 验收标准。
> 最后更新：2026-10-14，对应版本 `0.10.3`，状态：**Batch 1-9 完成 + 独立审查报告的 32 项缺陷已修**。
> **453 个测试通过（4 个跳过）**。
>
> ⚠️ **审查结论修正**：文档此前多处写"完成"，但独立审查（`审查/REPORT.md`）证明
> Batch 8/9 存在"零件在、没接线"的缺陷（指挥链四向只有审批一通、参数页点了没反应、
> 主管角色控制台造不出来）。这些**已在本版修复**，详见本文档 §6 下方"审查修复批次"。
>
> ⚠️ **v2 最终口径（用户 2026-10-14 拍板）**：只有**一个管理员**，它是用户唯一的对接窗口
> （员工不直接找用户，逐级上报）；用户**可以新建对话**（每个对话独立上下文）。
> 据此**移除了多管理员 CRUD**（`/api/admins` → 404；`admins` 表保留但不再用于鉴权/CRUD）。
> 详见 `docs/DECISIONS-指挥链口径.md`。各批次完成情况见下方各批次小节。
>
> ### 模型管理页（2026-10-14 追加，v0.5.2）
> 用户诉求原话："得有个模型管理页，不然用户怎么替换模型？每个模型后边可以写备注，方便管理员了解模型能力和限制。"
>
> 落地：`models` 表（**迁移 v5**，`projects` 因此顺延到 v6）+ `dogbuddy/services/model_service.py` +
> `web/routes/models.py` + 前端 `views-models.js`（导航「模型」）。要点：
> * 目录与运行时配置**解耦**：目录是备选清单，`POST /api/models/{id}/activate` 才写
>   `AppConfig.llm` 并**落盘**（否则重启回退）——这是"换模型"的唯一入口。
> * **`note` 是核心字段**：能力与限制备注；`import_fetched` 批量导入时
>   **绝不覆盖用户手写的 note**（有专项测试）。
> * 附 `capability`(能力标签) / `context_window` / `speed` / `cost` / `enabled` / `is_default` / `source`。
> * 页面：当前生效横幅、统计、搜索、只看启用、「拉取模型」批量导入、行内改备注、
>   设为当前、启停、删除；切换后提示"已写盘，重启后仍生效"。
> * 这同时提前兑现了 T8.4 的**模型能力表**部分，T8.4 只剩 `RoleSpec` 员工画像。
> 设计方案与选项对比见 `docs/PROPOSALS.md`（决策依据，已全部拍板）。

---

## 0. 交接须知（先读这一节）

### 0.1 这是什么

常驻 Ubuntu 服务器的**个人服务器生产力系统**（多 Agent 数字团队）：管理员 Agent 经 QQ / Web 控制台对接用户，
程序员员工 Agent 在持久"工位（window）"里被定时任务持续驱动干活，Web 控制台管理一切。
**定位是生产用途**：可靠性 / 审计 / 成本可见 / 产出导向优先于交互花哨。

产品叙事（对外）："QQ 驱动的服务器管家"；内核保持数字团队模型。
**默认用户画像 = 股东**：长时间不在场，数据自己看（拉取为主），系统要能在无人值守下安全推进，
只在"需要拍板"和"着火"时才触达用户。

代码基线来自 `AegisAgent v1.3`（见 `docs/` 下的原始设计文档），已在 `DogBuddyCn` 下重命名并修复了一批
阻断性缺陷。**本仓库 = 可运行的真实系统，不是原型。**

### 0.2 技术栈与目录

```
dogbuddy/            Python 包（五层架构，依赖只许向下）
  gateway/adapters/  L1 IM 适配器（OneBot v11 反向 WS）
  web/               L1 FastAPI 控制台 + 静态前端（原生 JS，零构建）
  main.py            DI 装配根 / 生命周期
  services/          L2 应用服务（admin/report/window/job/session/workspace/file/config）
  cron/  events/     L2 定时调度 / 事件总线
  agents/core/       L3 AgentLoop / roles / permissions / runners
  agents/admin/      L3 管理员工具包（32 个工具）
  windows/           L3 工位会话 / 串行队列 / 上下文组装 / 抗损压缩
  tools/             L4 工具集 + ToolRegistry（统一权限裁决 + 审计）
  llm/               L4 provider / openai_compat / ollama / retry / profile_registry
  db.py  config.py  ports.py  memory/  updater.py   L5 基础设施
manage.py            CLI：start|stop|restart|status|logs|backup|restore|version|update
scripts/             make_bundle.py（打包）/ deploy_bundle.py（远程部署）/ bootstrap_git.sh
tests/               457 个用例（453 passed / 4 skipped，环境相关），pytest 全绿
docs/                设计文档（ARCHITECTURE / DESIGN / DEV_PROMPT / EXTENSIBILITY / PROPOSALS）+ 本文档
```

### 0.3 本地开发（Windows / Linux 均可）

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt     # 运行时依赖 + pytest
.venv/bin/python -m pytest -q                     # 必须全绿再提交
```

### 0.4 部署与验证（服务器）

线上实例：Ubuntu 24.04 (PRoot/aarch64, Python 3.12.3)，代码在 `/opt/dogbuddy`，
配置 `/etc/dogbuddy/config.yaml`，数据 `/var/lib/dogbuddy`。

```bash
# 打包（含目标平台 wheels，可离线安装）
python scripts/make_bundle.py --with-wheels \
  --platform manylinux2014_aarch64 --python-version 3.12 --abi cp312

# 远程部署（登录取 cookie + 上传包 + 触发服务器端自更新）
python scripts/deploy_bundle.py --bundle dist/dogbuddy-<ver>.tar.gz \
  --panel http://<面板>:8787 --password '<面板密码>' --agent-token '<Agent令牌>' \
  --app-dir /opt/dogbuddy --config /etc/dogbuddy/config.yaml --panel-app-id <应用ID>
```

> ⚠️ **本仓库是公开仓库，凭据一律不要写进代码或文档**。面板地址、密码、Agent 令牌、
> LLM API key 由项目 owner 私下提供。

### 0.5 环境约束（必须遵守）

| 约束 | 说明 |
|---|---|
| **不要修改 AegisServerPanel** | 面板是已上线的独立资产，只走它的 HTTP/CLI 契约 |
| **不要 import 面板的模块** | `app.config` / `app.apps` / `app.auth` 是模块级单例，import 即绑定 `/etc/serverpanel/config.json`，会互相覆盖 |
| **服务器无 systemd** | PRoot 环境；进程由面板「常驻应用」托管（`restart=always` / `restart_delay=5` / `max_restarts=100`） |
| **pip 可能无外网/极慢** | 依赖必须能离线装：`wheels/` 目录随包携带，`_pip_install` 会优先 `--no-index`，失败自动回退联网 |
| **自更新会重启进程** | 任何"改完代码立即生效"的设计都要考虑重启，见 `dogbuddy/updater.py` |
| **配置改动必须落盘** | 只有 `ConfigService.persist()` / `DogBuddyApp.persist_config()` 这一条写路径，绕过它重启即丢 |

---

## 1. 设计决策定稿（2026-10-14 用户拍板，不再讨论，直接执行）

| # | 决策 | 结论 | 落地影响 |
|---|------|------|---------|
| 1 | 产品定位 | **个人服务器生产力**（生产用途） | 功能取舍以可靠性/审计/成本/产出为先 |
| 2 | 前端路线 | **不用 Vue**；原生 JS + 工程化补强（tsc 类型检查、缓存指纹） | 不做框架迁移 |
| 3 | 实时推送 | **SSE**（不做 WebSocket） | `GET /api/events` 单向事件流 |
| 4 | 用户角色 | **股东模式**：用户长时间不在场，数据自取（拉取为主）；**不做日报/周报内容汇报** | 只保留"通知最小集"（见 1.1） |
| 5 | 多用户 | **暂不做**多用户/多租户 | `whitelist.role` 保留字段不动 |
| 6 | 插件生态 | **先 MCP**（bridge 接入），skills 后置等真实场景 | 工具面扩展走 ToolRegistry |
| 7 | 高危命令审批 | **发 QQ 人工审批**；用户开启**管理员托管模式**后由管理员 agent 代审 | 三道保险见 1.2 |
| 8 | 工位参数 | 做**全套工位级覆盖机制**（压缩阈值/上下文窗口/温度等），不做单点补丁 | 见 Batch 1 |
| 9 | 可发现性 | 能力清单页 + 管理员主动引导（从注册表自动生成） | 见 Batch 1 |
| 10 | 员工协作 | **共享工作频道**（不做自由多智能体会话；主从编排后置看需要） | 见 Batch 3 |

### 1.1 通知最小集（"不汇报"的边界，必须遵守）

砍掉的是**内容汇报**（日报/周报/进度播报）。但以下两类**必须触达**（可合并为一条通知）：

- **待决事项**：审批请求、员工提问、需要用户拍板的选择 —— 合并通知如"有 3 件事等您拍板"
- **重大异常**：任务连续失败自动暂停、服务故障、资源/额度告警

原则：**内容不推、决策点和火警才推**；其余数据用户自己上面板看。

### 1.2 托管代审三道保险（必须遵守）

1. **保守默认**：不可逆动作（删数据/改生产配置/重启关键服务）一律拒绝或升级人工；只自动放行白名单类动作
2. **独立审查**：代审必须用独立提示词 + 独立会话（可用 profiles 配便宜稳当的模型专司审批）；严禁干活的 agent 自查自批
3. **留痕 + 可关闭**：每笔代审记录理由进审计；用户可复核追认；一键关闭托管模式

### 1.3 MCP 权限映射原则

每个接入的 MCP server 的工具权限级别（read/write/shell）**必须显式配置、默认从紧（read）**，
不得默认放行——否则一个 MCP server 就绕过全部权限门控。

---

## 2. 开发批次（按序开工，合计约 6~8 周）

> 每个任务卡含：目标 / 要点 / 验收。**验收不过不算完成**；改动遵守 §5 DoD。

### Batch 1｜工位参数 + 可发现性（约 1~1.5 周）— 用户痛点优先

**T1.1 工位级参数全套覆盖**（原 P0-2.3）
- 目标：压缩阈值等参数工位级可调，默认继承全局。
- 要点：
  1. `windows` 表加 `params_json` 覆盖列（NULL=全继承），走 `_MIGRATIONS`
  2. `AppConfig.effective_*(window)` 统一解析链：**工位覆盖 → 绑定 profile → active profile → 全局默认**
     （扩展现有 `effective_model()`，消除"两套覆盖机制"并存的坑；`WindowManager._compactor_for()`/`_execute()` 改用解析值）
  3. 覆盖字段：`max_context_tokens` / `compact_threshold` / `temperature` / `request_timeout` / `max_iterations` / `retry.*`
  4. UI：工位详情加「参数」标签页，每字段显示 `继承中（当前 xxx）` / `已覆盖` + "恢复继承"按钮；默认全继承
  5. 附带：工位上下文用量进度条 + 「立即压缩」按钮（API 已有）
- 验收：新建工位不填参数即可用；某工位上下文窗口改 8k 后仅该工位生效；有单测覆盖解析链四级优先。

**T1.2 能力清单 + 管理员引导**（原用户痛点②）
- 目标：新用户一眼能看到系统能干什么。
- 要点：
  1. 后端 `GET /api/capabilities`：从 `ToolRegistry.schemas()` + `RoleSpec` 自动生成工具卡（名称/说明/权限级/所属角色）+ 角色能力矩阵 + 调度格式/回报策略/权限模式速查
  2. 前端新增「能力」视图（卡片网格 + 角色矩阵）
  3. 管理员会话：首条消息带能力菜单；识别"你能做什么"类问题返回能力目录（复用同一数据源）
  4. 新增工具自动上架（禁止手写第二份清单——会漂移）
- 验收：注册新工具后能力页自动出现；QQ 问"你能做什么"返回能力目录。

**T1.3 UI"按钮不显示"复现**（原 P0-2.1，阻塞项）
- 按原 2.1 的 6 步排查清单在浏览器复现（Console 报错 / 304 缓存 / 登录遮罩 / 逐视图截图 / script 顺序 / 响应式隐藏）。
- 验收：修复前后截图 + Console 报错文本；`python scripts/audit_ui.py --strict` 通过。
  （2026-10-14 已达成：`--strict` 输出 **0 个未定义 CSS class、0 个缺失图标、exit 0**，
  可以真正挂 CI。此前它恒 exit=1 —— 报的 10 个 class 逐个核对后 0 个是真缺失，
  详见"审查修复批次"P2-8。）

**T1.4 前端工程化补强**（决策 2 的配套，可穿插）
- JSDoc 类型注解 + `tsc --noEmit` 检查 + ESLint；静态资源加 `?v=<__version__>` 指纹。
- 验收：tsc 零错误；升级后无需强刷即见新 UI。

**T1.5 文档一致性**（原 P2 小件，穿插）
- `docs/ARCHITECTURE.md` 的 aiosqlite→stdlib sqlite3、版本号统一为 0.3.1+。

### Batch 2｜SSE + 股东仪表盘（约 2 周）

**T2.1 SSE 事件通道**（原 P0-2.4）
- `GET /api/events`（SSE，鉴权头）：订阅进程内 EventBus，先推四类：工位状态 / 任务运行 / 限速 / 升级进度。
- 前端 EventSource + 指数退避重连。
- 验收：派活后 1 秒内看到 idle→running→idle，无需刷新。

**T2.2 通知最小集**（决策 4）
- 待决事项合并通知（"有 3 件事等您拍板"）+ 重大异常告警（连败暂停/服务故障/资源告警）；
  明确**不做**日报/周报。推送通道走 notify 插件（gateway→QQ）。
- 验收：产生 3 个待决事项只推 1 条合并通知；任务连败暂停必有告警。

**T2.3 待决事项队列**（股东模式核心）
- `pending_decisions` 表（类型：审批/提问/选择；状态：open/answered/declined/expired）+ 默认超时策略（如 24h 未答按配置默认走，不卡死任务）。
- 面板「待决」视图 + QQ 快捷回复入口；`ask_user` 改造为写队列（原 P1-3.4 的前半）。
- 验收：员工提问进入队列，QQ/面板答复后回填工位上下文；超时任务按默认策略继续。

**T2.4 账本页（用量/成本）**（原 P1-3.2 升格）
- `messages.tokens` 落库（`LLMResponse.usage` 已拿到）；账本视图：按工位/按天的 token 消耗、成本估算（可配单价）、任务产出、成功率。
- 验收：账本数字与 messages.tokens 求和一致；成本估算随单价配置变动。

**T2.5 流式输出**（原 P1-3.1）
- `llm/provider.py` 加 `stream_chat()` 端口；openai_compat 实现 `stream=True`；SSE 透传对话打字机（管理员对话 + 工位会话流）。
- 验收：控制台对话逐字出现；FakeLLM 契约测试 + 真实 provider 契约测试各一份。

**T2.6 工具调用显示工具名**（原 P0-2.2）
- messages DTO 带 `tool_name`/`tool_call_id`；`renderToolCard(name, args, result)` 显式接收；展示工具名徽章/参数/耗时/状态，可折叠。
- 验收：会话流工具气泡显示真实工具名（`window_create`/`shell`/…）。

**T2.7 run_now 落 run 记录**（原 P1-3.3）：手动触发与调度路径统一走"执行+落 job_runs"。
**T2.8 限速状态接通**（原 P1-3.9）：`RateLimitWaiting` 按接口抛出状态事件，接 SSE 通道，替换字符串匹配。

### Batch 3｜共享工作频道（群组协作）（约 2 周）— 兑现原设计承诺

**T3.1 群组数据模型**
- `groups(id, name, goal)` + `group_members(group_id, window_id, role)` + `messages` 加 `group_id`；
  迁移走 `_MIGRATIONS`；`windows.group_id` 预留字段启用。

**T3.2 群组任务流**
- `task_create(group_id=...)` → 组员按分工/轮序在**共享上下文**接力执行 → 中间产出进群组频道 → 指定组长收尾汇总。
- 会话组装 = 共享频道上下文 + 组员私有记忆；压缩按共享上下文整体做（阈值用 T1.1 的组级参数）。
- **权限：取组员中最严模式**（安全优先）。

**T3.3 群组 UI**
- 群组视图：成员卡（各员工状态）+ 共享频道时间线 + 组任务 + 「汇总报告」输出区。

**T3.4 并发治理**
- `drop_messages` 竞争修复（原 P2）：组内多成员并行写共享上下文，改为按 id 游标软删除或加锁。

- 验收：建组→派组任务→组员接力产出→组长汇总报告，全程控制台可演示；组任务的审批按最严模式拦截有效。

### Batch 4｜审批回路 + 托管代审（约 1.5 周）

**T4.1 高危命令审批流**（原 P1-3.4 后半）
- 危险命令 → 写待决队列（T2.3）→ QQ 推送"批不批" → 批准/拒绝 → 批准入放行清单 + 审计。
- 验收：审批闭环全程可演示；拒绝后任务安全降级（不执行该动作）。

**T4.2 ELEVATED 信任级**
- 权限模式增加 ELEVATED：经逐条批准的动作进入**工位级放行清单**（带次数/有效期），夜间定时任务可跑高危动作。
- 验收：批准过的动作再次执行不再询问（或按次数衰减），清单面板可见可撤。

**T4.3 托管代审**（决策 7，三道保险见 §1.2）
- 托管模式开关（per 用户）；独立审查 agent（独立提示词+独立会话+可配专用 profile）；保守默认策略；升级人工通道。
- 验收：托管下代审全程留痕可追认；不可逆动作必被拦或升级；一键关闭生效。

**T4.4 审计强化**（原 P2）
- 审计视图补 actor/action/时间过滤 + 导出 + 工位完整执行时间线；代审记录高亮。

### Batch 5｜MCP 接入（约 1 周）

**T5.1 MCP bridge**：按 Tool 协议适配 MCP client（stdio + SSE 传输），`registry.register()` 挂载；管理员/员工可分别配置启用。
**T5.2 权限映射**：每个 MCP server/工具的权限级别显式配置，**默认 read 从紧**（§1.3）。
**T5.3 能力上架**：MCP 工具自动进 T1.2 能力清单。
- 验收：接一个真实 MCP server（如 filesystem）工具可用；权限按配置拦截有效；能力清单自动出现。

### Batch 6｜纠错与架构加固（✅ 已完成，按方案 A 全做）

> **完成情况（2026-10-14，v0.5.0）**：A1 + C1~C5 全部落地，新增 23 个专项测试，全量 217 绿、零回归。
>
> | 项 | 落地位置 | 说明 |
> |---|---|---|
> | **A1 错误分类** | `dogbuddy/errors.py`（新） | 四类 `Transient/Permanent/PolicyDenied/ToolFailure` × 四处置 `RETRY/STOP/ASK/FEEDBACK`；`classify()` 永不自爆；`unwrap()` 把 `RetryExhausted` 剥到根因；`llm.retry.is_retryable()` 改为委托，**"什么算可重试"只剩一个定义** |
> | **C1 瞬态续跑** | `agents/core/loop.py: _chat_with_continuation` | 瞬态错误最多续跑 `transient_retries`（默认 3）× `transient_delay`（默认 10s）；**永久错误（认证/4xx）立即停**；provider 内部重试与 loop 层续跑是两层，各自有界 |
> | **C2 死循环熔断** | `agents/core/loop.py: _run_tool` + `_signature` | 同签名（工具名+参数 sha256）连续失败达阈值（默认 3）即拒执行，注入"换一种做法"提示；成功即清零；**参数不同不合并计数** |
> | **C3 坏参数容错** | `tools/registry.py: _validate_args` | 不是对象 / 缺必填 / 未知参数 → 回传"错在哪 + 正确 schema"，让模型自改；工具内部崩溃也变 `ToolResult.failure`（带分类与处置建议），不再抛 |
> | **C4 上限降级** | `agents/core/loop.py: _degradation_summary` | 到 `max_iterations` 产出"做到哪了 / 最近调了哪些工具 / 卡在哪 / 下次怎么接"，落进会话与任务记录（`summary`） |
> | **C5 孤儿清扫** | `db.py: sweep_orphan_runs` + `main.py: start()` | 启动时把卡 `running` 的 `job_runs` 标 failed+原因、`windows` 复位 idle；幂等、不误伤已结束记录 |
>
> **未做（有意）**：全库剩余裸 `except Exception` 集中在"绝不能打断主流程"的边界（审计、压缩、MCP 启动、SSE 扇出、审批留痕），这些是**刻意的防御性吞异常**，各自位置已写明理由；把它们改成分类处理只会增加打断主流程的风险，故保留。已收敛的是两条热路径（LLM 调用、工具执行）。

#### 原始任务卡（保留，供核对）

> 2026-10-14 立项。现状：纠错是"回传式"（工具失败文本给 LLM 看）+ LLM 层 RetryPolicy，缺兜底层。
> **范围待用户拍板**：A = 全做（A1+C1~C5）/ B = 只做 A1+C1+C2 / C = 自定。先做 A1（其余的地基）。

**A1 错误分类体系（地基，1 天）**：建 `dogbuddy/errors.py` 统一异常分类
（Transient 瞬态 / Permanent 永久 / PolicyDenied 策略拒绝 / ToolFailure 工具失败），每类映射标准处置
（重试 / 停 / 问人 / 降级）；收敛全库 20+ 处裸 `except Exception`；`llm/retry.RetryPolicy` 复用到
工具执行层（仅幂等工具重试）。
- 验收：分类有测试；LLM 契约测试（tests/test_llm_provider_contract.py）不回归。

**C1 LLM 瞬态失败续跑（0.5 天）**：loop 层 LLM 调用失败不再直接 `break`——瞬态错误
（超时/5xx/连接）按 RetryPolicy 续跑 N 次，永久错误（认证/4xx）才停。
**C2 死循环检测（0.5 天）**：同签名 tool_call（name+args 哈希）连续失败 3 次 → 拒执行并注入
"该路径已失败 3 次，换策略"提示，防烧 token 到 max_iterations。
**C3 坏参数容错（0.5 天）**：LLM 传的工具参数 JSON/schema 校验失败 → 错误回传让模型自改
（与工具失败同路），不直接抛。
**C4 max_iterations 降级（0.5 天）**：到顶不再硬截断，自动总结"做到哪了+卡在哪"存入任务记录
（AgentResult.stop_reason 已有该分支，补总结产出）。
**C5 孤儿任务清扫（0.5 天）**：服务启动时把 in-flight 悬挂任务（卡 running）标 failed+原因，
防崩溃重启后无人收尸。
- 验收（C1~C5）：每项配专项测试（LLM 瞬态 stub、重复调用注入、坏参数注入、超限触发、
  崩溃恢复模拟）；187+ 测试全绿不回归。
- **明确不做**：多步任务补偿回滚（sagas）——个人服务器场景副作用轻，不做。

### Batch 7｜工作区划分重构：项目层（✅ 已完成，2026-10-14，v0.6.0）

> **完成情况**：T7.1~T7.6 全部落地，新增 29 个专项测试（T7.4 的 15 个 + 项目层 14 个），**263 测试全绿、零回归**。
>
> | 项 | 落地位置 | 说明 |
> |---|---|---|
> | **T7.1 projects 表** | `db.py: _migrate_v6`（**迁移 v6**，v5 被模型表占用） | `projects(id,name,root_path,params_json)` + `windows.project_id/subdir` + `groups.project_id`；**老库自动一目录一项目**（把已有 `workspace_path` 包成项目并挂上工位），老数据零人工处理；删项目只解挂、绝不删目录/工位 |
> | **T7.2 挂载解析 + 四级参数链** | `window_manager.effective_workspace/project_for/params_for`、`config.effective_params(param_sources)`、`session.workspace_override` | 参数优先级 **工位 > 项目 > 绑定 profile > 全局**（`retry` 逐键合并，项目调 `max_retries`、工位调 `base_interval` 能叠加）；生效工作区 = `项目根/(工位子目录)`，**已存在时自动创建**、子目录越出项目根直接拒绝；该工作区同时写进 `ToolContext.workspace`（文件工具与 shell 越界守卫的唯一边界）**和提示词的 Workstation 块**（否则模型会按老路径找文件） |
> | **T7.3 群组共享工作区** | `group_manager.run` | 群组挂了项目 → **全体成员跑项目根**（组员看到同一批文件、组长汇总的产物就在同目录），没挂项目才退回各自工作区 |
> | **T7.4 shell 逃逸缝** | `tools/shell_guard.py`（v0.5.1 已完成） | 见下 |
> | **T7.5 文件管理器边界** | `workspace_manager.list/create_project/mount` | 可见根按**项目**对齐：已挂项目的工位不再列出被取代的 `workspace_path`；未挂项目的保留老行为 |
> | **T7.6 项目 UI** | `web/routes/projects.py`、`views-projects.js`、`tools/wire_projects_view.py` | 项目卡片（根目录/默认参数/已挂工位带子目录/关联群组）、新建/编辑/删除、挂载工位（可选子目录）、**参数继承链可视化**（`GET /api/projects/{id}/params-chain` 摊开每层的值与来源 window/project/inherited）、工位 DTO 增加 `project_id/subdir/project_name/effective_workspace` |

#### T7.4 补 shell 逃逸缝（✅ v0.5.1 已完成）
>
> **T7.4 D1 补 shell 逃逸缝（✅ 已完成）**：新增 `dogbuddy/tools/shell_guard.py`，
> `shell` 执行前先分析越界（`cd` 出工作区 / 重定向与写命令的绝对路径出界 /
> 写命令用 `..` 爬出），默认拒绝并给可行动提示；工位信任级
> `params.trust = "elevated"` 时放行，**但无论放行还是拒绝都写审计 `shell:boundary`**。
> 刻意**不拦工作区外的读**（`uname`/`df`/`which`/`cat /etc/os-release`）——那归
> PermissionGate 的危险命令黑名单管，一刀切禁读会废掉正常运维。
> 边界取 `ctx.workspace`，因此 Batch 7 把 workspace 改成项目根后无需返工。
> 新增 `tests/test_shell_guard.py`(11) + `tests/test_t74_trust_switch.py`(4)，
> 其中一条专门验证"放行开关真的可达"（否则拦住却放不开=死锁）。

> 拍板结论：采用**项目层**方案（A）。现状"工位=目录"一对一硬隔离的三个缺口：
> ①群组无共享工作区（协作靠消息抄）②无"项目"概念（多工位干同一活被迫割裂）
> ③shell 有逃逸缝（文件工具锁死，但 shell `cd /` 就绕过）。
> 目标划分：**项目=根目录+默认参数**，工位挂载项目（可带子目录），群组挂项目。

**T7.1 projects 表 + 迁移 v6**：`projects(id, name, root_path, params_json, created_at)`；
`windows` 加 `project_id`（+ `subdir` 子目录，可空）；`groups` 加 `project_id`。
兼容旧库：迁移时把已有 `workspace_path` 自动包一层项目（一目录一项目），数据无痛。
**T7.2 挂载解析与参数链**：`ToolContext.workspace` = 项目根 + 工位 `subdir`；文件工具边界
改项目根（工位带 subdir 时锁 subdir）；工位参数解析链延长为
**项目 params → 工位 params → 绑定 profile → active profile → 全局**（`effective_params` 加项目层，
`param_sources` 同步显示来源）。
**T7.3 群组共享工作区**：群组任务跑群组所挂项目的根（成员共享上下文+共享文件）；接力可直接
引用相对路径；权限仍取最严（沿用 T3.2）。
**T7.4 D1 补 shell 逃逸缝（必做）**：shell 命令强制锁在工作区内执行（检测 `cd` 越界/绝对路径
写出界），越界访问必须走 ELEVATED 信任级 + 审批留痕才放行。
**T7.5 D2 文件管理器边界对齐**：Web 文件管理器浏览根改为**项目维度**（按项目/挂载展示），
与工具侧边界口径一致（当前浏览根=全局+全部工位目录，越权可见）。
**T7.6 项目管理 UI**：项目视图（创建项目/挂载工位/挂群组）+ 参数继承链可视化
（项目→工位→profile，复用 T1.1 的"继承中/已覆盖"展示）。
- 验收：两工位挂同一项目可互读文件；旧库迁移无痛（迁移测试）；shell 越界被拦且有专项测试；
  文件管理器只见授权范围；参数继承链四级来源正确；187+ 测试全绿不回归。

### Batch 8｜自动化调度与项目迭代（进行中：组三已完成）

> 拍板：迭代自动档 = **方案 c（三档预设 + 手动覆盖并存）**；追加需求——
> **大模型限速非常慢时的智能退避**。三组能力，咬合 Batch 3（群组）/ Batch 7（项目层）。
> 现状底座：`cron/jobs.py` 4 种排程 + 60s tick + `job_runs` + 连续失败 auto_paused；
> `llm/retry.py` 指数退避（10s→20→…cap 300s，5 次，**不读 Retry-After、无历史记忆**）。

> **组二 · 能力画像与项目迭代（✅ 已完成，v0.8.0）**：新增 29 个专项测试，全量 332 绿、零回归。

> **组一 · 任务自动化（✅ 已完成，v0.7.1）**：新增 19 个专项测试，全量 303 绿、零回归。
>
> | 项 | 落地 | 说明 |
> |---|---|---|
> | **T8.4 员工画像** | `roles.RoleSpec` + `capabilities` 路由 | `RoleSpec` 新增 `domains`（擅长域）/ `can_deliver_alone`（能否独立交付）/ `needs_approval`（是否需审批）/ `iteration_speed`（推进节奏档）/ `note`（画像备注）；`tool_breadth`（工具集广度）**由工具数推导**（narrow<8≤standard<18≤broad）。内置：程序员=可独立交付/标准节奏，管理员=运维域/保守节奏。**模型能力表部分已在 v0.5.2 的模型管理页提前完成** |
> | **T8.5 迭代计划** | `services/iteration_service.py` + **迁移 v7**（`iterations` / `iteration_rounds`） | 项目级 `{目标, 参与工位, 档位}`。**方案 c：三档预设 + 手动覆盖并存**——预设（保守 240min/20 轮/2 轮无进展；标准 60min/50 轮/3 轮；激进 15min/100 轮/5 轮）给默认值，`speed_minutes`/`max_rounds`/`no_progress_limit` 一旦显式填写就以填的为准。**节奏按画像自动推**：参与工位里最慢的节奏档（木桶原理）× 当前模型能力表的速度档 × T8.8 限速严重度（banned ×6），模型越慢/工位越保守/正在被限速 → 迭代越慢（避免排队雪崩）。`effective_plan().derived` 逐项写明**每个数字来自哪一层**，控制台能解释"为什么它 4 小时才跑一轮"。停止条件：**达成目标 / 无进展 N 轮 / 次数上限**，预算上限是可选字段（0=不限） |
> | **T8.6 迭代执行器** | `services/iteration_executor.py` + `report_iteration` 工具 + `/api/iterations` + 项目页迭代块 | 到点把项目团队拉进**共享工作区**跑一轮（优先用项目上已有的群组，天然共享工作区+频道记录；没有群组则逐个派发，仍在同一共享目录）。轮次 +1、记 `iteration_rounds`；达停止条件即停、发 `iteration.stopped` 并写明原因；每轮发 `iteration.round` 汇报进展与下次时间。**进展判定**靠 `report_iteration`（工位自己汇报 progress/note/goal_achieved）——**没汇报也算一次"无进展"**，否则会永远转下去；progress 与上轮持平也算无进展，有进展则清零。单轮崩溃只记一次无进展，不会停掉整个迭代 |
>
> | 项 | 落地 | 说明 |
> |---|---|---|
> | **T8.1 自助排期** | `tools/automation_ops.py: ScheduleTool` + `registry.build_registry(jobs=…)` | 工位可用 `schedule` 工具建/改/删/暂停/恢复/立即执行/列出定时任务。**权限从紧**：只能管**本工位**与**同项目**工位的任务，跨项目一律拒绝（`_allowed_windows` + 逐操作校验），所有写操作过 PermissionGate 并审计。排期表达式写错会**回传正确语法让模型自改**。注意 `ADMIN_TOOLS` 必须恰好等于 `agents/admin/tools.py` 的集合（管理员用独立注册表），所以这三件工具只进员工工具箱——这个约束被不变量测试守着 |
> | **T8.2 条件任务** | `NotifyOwnerTool` + `JobOutcome.notify*` + `scheduler` 分支 + `JOB_QUIET` 事件 | `report_strategy=conditional` 时**只有工位调用过 `notify_owner` 才真的通知**；没调用就静默（发 `job.quiet`，不发 `job.completed`），砍掉"没事也报一遍"。有事时报告用**工位写给人的那段话**（`notify_text`）而不是整段执行输出。`brief` 任务行为不变 |
> | **T8.3 自调度** | `RescheduleTool` + `JobStore.mark_success(next_run_at=…)` + `scheduler` | 工位在本轮里用 `reschedule`（`after='2h'` 或 `at=ISO`）自决下次运行时间，**覆盖 cron 默认**；带 60s 下限（防疯狂空转）与 90 天上限；一次性任务自调度后**保持启用**（工位意图是"过会儿再来"，不是跑完即止）；任务失败时**不安排**下次运行（失败有失败的处理） |
>
> 数据流：工具把意图写进 `ctx.extra` → `PromptRunner` 提取成 `RunnerResult.next_run_at/notify*` → `WindowManager._to_outcome` 映射到 `JobOutcome` → `CronScheduler` 消费。中间任何一跳丢失都会让工位的意图失效，所以每一跳都有测试。

> **组三 · 限速自适应退避（✅ 已完成，v0.7.0）**：新增 20 个专项测试，全量 284 绿、零回归。
>
> | 项 | 落地 | 说明 |
> |---|---|---|
> | **T8.7①读 Retry-After** | `llm/retry.py: parse_retry_after / retry_after_from` | 秒数与 HTTP-date 两种格式都支持（过去时间归零）；能穿透 `RetryExhausted` 等包装异常挖到响应头。有服务端提示就**精确等待**，不再瞎猜指数 |
> | **T8.7②AIMD** | `RetryPolicy._bump_interval / delay_for` | 连续限速**先乘性放缓再等**（10→20→40→80…），连续成功**加性恢复**（每次只回收半个基准，不会一步回到基准）。修掉一个真实缺陷：原实现是"先等完再放缓"，等于第一次限速只等基准时长 |
> | **T8.7③每 profile 记忆** | `RetryMemory`（`data_dir/retry_memory.json`） | 记住"上次退避多久才成功"，新 policy 直接从该量级起跳；按 profile 隔离；文件损坏一律当空、写失败只记日志——记忆坏掉绝不影响调用 |
> | **T8.7④动态预算** | `effective_max_retries()` | 重档 +5 次、封禁档 +10 次，避免"5 次×5 分钟就放弃"；服务端给的量级可以突破 `max_interval`（否则 1 小时被砍成 5 分钟） |
> | **T8.8 分档** | `RateLimitSeverity / severity_for / RateLimitPaused` | 轻（<60s）原地等 / 重（<30min）等待+通知 / 封禁（≥30min）**抛 `RateLimitPaused` 暂停**——不原地睡小时级 |
> | **T8.8 联动** | `main._on_llm_severity`、`runners.PromptRunner`、`loop.AgentLoop` | 发 `rate_limit.paused` 事件；`AgentLoop` 把暂停映射成 `stop_reason=rate_limited`，`PromptRunner` 映射成状态 `rate_limited`，调度器因此**只标暂停并通知、不计入连续失败**（区别于 fail 暂停）。`_last_rate_limit_wait` 留给 T8.5 算"模型越慢→迭代越慢" |
>
> 顺带修掉一个真实缺陷：封禁级限速原本会**先按普通瞬态续跑 3 轮退避（30 秒）才暂停**；
> 现已改为立即暂停（有专门的回归断言 `transient_retries == 0`），测试耗时也从 31s 降到 0.7s。

**组一 · 任务自动化（原定 W1/W2/W4）**
- **T8.1 Agent 自助排期（W1，1 天）**：新增员工可用的 schedule 工具（权限从紧——只能给本工位/
  本项目排期）；对话里"这事每天做"→自动落成 job。
- **T8.2 条件任务（W2，1 天）**：job 跑完由 Agent 判定"有事才通知 / 才动作"（条件分支），
  砍掉无用通知。
- **T8.3 自调度（W4，0.5 天）**：任务可返回"下次运行时间"覆盖默认 cron，Agent 自决节奏。

**组二 · 能力画像与项目迭代（新增，管理员视角）**
- **T8.4 能力画像层（1 天）**：`RoleSpec` 扩展**员工画像**（擅长域 / 工具集广度 / 能否独立交付 /
  是否需审批）；新增**模型能力表**（速度档 / 上下文窗口 / 是否支持工具调用 / 成本档 / 擅长推理or代码），
  内置常见模型（GPT/Claude/Qwen/DeepSeek/Ollama 本地）+ 管理员可改。
- **T8.5 项目迭代计划（1.5 天）**：项目级配置 `{目标, 参与工位, 迭代模式(保守/标准/激进)}`；
  系统据能力画像（T8.4）自动推**迭代速度**与**迭代次数**，**三档预设 + 手动覆盖并存**（方案 c）。
  停止条件：达成目标 / 无进展 N 轮 / 次数上限（**预算上限预留为可选字段**）。
- **T8.6 迭代执行器（项目调度器，1 天）**：到点把项目团队拉进**共享工作区**跑一轮协作
  （吃 T3 群组 + T7 项目），轮次 +1、记进展；达停止条件即停并通知；每轮结束由 Agent 汇报进展
  （复用 T8.3 自调度）。

**组三 · 限速自适应退避（新增，针对"限速非常慢"）**
- **T8.7 智能退避（1 天）**：`RetryPolicy` 升级——①优先读服务端 `Retry-After` 精确等待
  （不再瞎猜指数）；②**AIMD 自适应**（连续限速乘性放缓 / 连续成功加性恢复）；③**每 profile 记忆**
  "上次退避多久才成功"，下次直接从该量级起跳。重度限速允许 `max_interval`/`max_retries` 动态扩展
  （避免 5 次×5 分钟就放弃）。
- **T8.8 限速严重度分档 + 联动（0.5 天）**：轻（秒级）原地等 / 重（分钟级）等待 + 放慢迭代节奏 /
  封禁级（小时级）暂停任务并通知（**区别于 fail 暂停**，沿用 `rate_limit.status` 事件通道）；
  把"当前限速严重度"喂给 T8.5 迭代速度计算（**模型越慢 → 迭代越慢**，避免排队雪崩）。
- 验收：限速 stub 测试（读 Retry-After、AIMD 收敛、记忆起跳）；重度限速下项目迭代自动降速；
  187+ 测试全绿不回归。

### Batch 9｜角色体系：三层指挥链（✅ 已完成，v0.9.0）

> 落地 `ROLES.md`（角色职能）+ `ARCHITECTURE-v2-ROLES.md`（架构 v2）。
> 核心：**主管 = 装了管理工具的工位（scope=项目）**；管理工具统一化；汇报逐级收敛。
>
> **两处文档矛盾的拍板见 `docs/DECISIONS-指挥链口径.md`**（主管工具集 = 员工工具 + scoped 管理工具；
> 多管理员先做 owner/admin 最小可用、配置文件 token 视作 owner 永不失联）。
> **完成情况**：T9.1-T9.6 全部落地，新增 26 个专项测试，全量 357 绿、零回归。
>
> | 项 | 落地 | 说明 |
> |---|---|---|
> | **T9.1 底座** | `agents/core/scope.py`（新）、`permissions.check_scope`、`roles.RoleSpec.scope_level` | `Scope{level,project_ids}` 值对象 + `ScopeResolver`（**由角色推导、不接受自报**；主管按 owner 字段 ∪ 项目内 `role=supervisor` 工位兜底）。Gate 新增作用域维度并**在模式矩阵之前**裁决：未声明/判不出目标/越界 → **一律拒绝（fail-closed）** |
> | **T9.2 工具统一化** | `agents/admin/tools.py` → `agents/management/tools.py`（admin 变兼容再导出） | 每个工具加 `required_scope`；`SYSTEM_TOOL_NAMES`（11 个）vs `PROJECT_TOOLS`（24 个）；**未归类的新工具默认 system**（不下放主管）。管理员 = 全部 35 个工具，**行为逐位不变**（T9.2 时为 32；T9.4 起 +`supervisor_command`/`approve_decision`/`decision_list`） |
> | **T9.3 主管装配** | `agents/supervisor/tools.py`、`SUPERVISOR_TOOLS`、`SUPERVISOR_SYSTEM_PROMPT` | 主管 = 员工工具 + 项目级管理工具 + `project_memory_write`（共 48，随工具集增长，以 `len(SUPERVISOR_TOOLS)` 为准），**零 system 级**。主管工位 workspace = 项目根（吃 T7），提示词要求多项目时按 project 分段 |
> | **T9.4 指挥链服务** | `services/supervision_service.py` | 四向事件 `supervisor.command` / `worker.report` / `supervisor.digest` / `project.iteration.step`；寻址 `project_id → owner_supervisor_id → 主管工位`；**无主管/主管工位不存在 → 退化直连管理员**（v1 行为零回归）。`report_up()` 按角色自动分流 |
> | **T9.5 数据与 API** | 迁移 v8（`projects.owner_supervisor_id` + `admins`）、**迁移 v9（`conversations`）**、`tools/project_memory_ops.py`、`/api/projects/{id}/chain` | 项目主管字段是寻址枢纽；**v2 最终口径：只有一个管理员**（多管理员 CRUD 已移除，`admins` 表保留但不再用于鉴权/CRUD）；**用户可新建多个对话**（各自独立上下文，见 `docs/DECISIONS-指挥链口径.md`）；项目记忆 `memory/projects/<id>.md`（**主管可写、员工只读**）；`/chain` 摊开 管理员→主管→员工 与健康度 |
> | **T9.6 既有批次修正** | `loop._approval_flow` + `SupervisionService.approval_target` | 审批改**逐级**：不可逆动作永远升级管理员（第一道保险）；普通高危先投主管；**投出去后本轮仍然暂停**（不能算批准）。无主管 → 管理员 |
>
> **验收达成**：主管能派活给本项目员工并收回报 ✅；**主管改他人工位失败** ✅（`test_主管改他人工位必须失败`）；管理员功能零回归 ✅（工具集合与 32 个工具逐位一致）；无主管退化直连 ✅；作用域 fail-closed ✅。

**T9.1 角色与作用域底座（0.5 天）**
- `agents/core/roles.py`：新增 `supervisor` RoleSpec；RoleSpec 增 `scope_level` / `capability` 字段。
- `agents/core/scope.py`（新）：`Scope` 值对象 + `ScopeResolver`（角色/工位 → Scope）。
- `agents/core/permissions.py`：Gate 增**作用域维度**，**fail-closed**（未声明/越界一律拒绝）。

**T9.2 管理工具统一化（0.5 天，重构）**
- `agents/admin/tools.py` → `agents/management/tools.py`，每工具声明 `required_scope`（project|system）。
- `admin` 角色改为「引用 management 工具集 + system 装配」——**管理员行为逐位不变**（回归保障）。
- 验收：管理员功能零回归；主管装配出的工具集**不含** system 级工具（config/self_update/账号）。

**T9.3 主管角色装配（0.5 天）**
- `agents/supervisor/`（新）：主管工具集 = 员工工具 + scoped 管理工具（window_/task_/group_/context_ 限本项目）。
- 主管工位 `workspace` = 项目根；管多项目时指令按 `project` 分段防止上下文串味。

**T9.4 指挥链服务 supervision_service（1 天）**
- 四向事件：`supervisor.command`（管理员→主管）/ `worker.report`（员工→主管）/
  `supervisor.digest`（主管→管理员）/ `project.iteration.step`。
- 寻址：`project_id → projects.owner_supervisor_id → 主管工位`；**无主管时退化直连管理员**。
- `report_service` 改造为逐级路由（无 project_id 事件走原直连路径，行为不变）。

**T9.5 数据与 API（0.5 天）**
- 迁移：`projects` / `windows.project_id` / `groups.project_id` / `admins`（多管理员实体化）。
- L1：`routes/projects.py`、`routes/iterations.py`；`auth` 支持多管理员账号（可选）。
- 项目记忆 `memory/projects/<id>.md`（主管读写，员工只读）。

**T9.6 对既有批次的修正（同步生效）**
- Batch 4 审批：路由改**逐级**（员工→主管→管理员；不可逆动作升级管理员）。
- Batch 7 项目：owner = **主管**（非管理员）。
- Batch 8 迭代：执行者 = **主管**。

- 验收：主管能派活给本项目员工并收回报；**主管改他人工位必须失败**（越权专项测试）；
  管理员功能零回归；无主管场景退化直连正常；187+ 测试全绿不回归。

### 后置 / 暂不做（明确不做，避免接手者发散）

| 项 | 原因 |
|---|---|
| skills 技能系统（原 P1-3.5） | 决策 6：等有 3 个以上真实复用场景再定格式，不做空壳 |
| 多用户/多租户（原 P1-3.8） | 决策 5：暂不做；`whitelist.role` 字段保留 |
| 多模态输入（原 P1-3.10） | 后置；等 vision 模型成为刚需 |
| 前端框架迁移 | 决策 2：不做；tsc 检查足够 |
| 主从编排 / 自由多智能体会话 | 决策 10：共享频道先行，看效果再议 |
| 日报/周报类内容汇报 | 决策 4：明确不做（通知最小集除外） |

### 误报澄清（原缺陷清单中不成立的项）

- **原 P1-3.6 "员工工具包是空壳"：误报。** `agents/worker_programmer/tools.py` 是刻意的薄装配层：
  工具全量注册于 `tools/registry.build_registry()`，角色工具集经 `RoleSpec.tool_names` 在 AgentLoop
  的 schema 层过滤。非缺陷；顺手把 `spec` 变量用起来或删掉未使用警告即可。

---

## 3. 原缺陷清单 → 批次映射（保底：不丢任何欠账）

| 原编号 | 内容 | 归宿 |
|---|---|---|
| P0-2.1 | UI 按钮不显示 | Batch 1 · T1.3 |
| P0-2.2 | 工具名不显示 | Batch 2 · T2.6 |
| P0-2.3 | 工位参数调不了 | Batch 1 · T1.1 |
| P0-2.4 | 状态不实时 | Batch 2 · T2.1 |
| P1-3.1 | 无流式输出 | Batch 2 · T2.5 |
| P1-3.2 | 无 token/成本统计 | Batch 2 · T2.4 |
| P1-3.3 | run_now 不落记录 | Batch 2 · T2.7 |
| P1-3.4 | ask_user 不闭环 | Batch 2 · T2.3（队列）+ Batch 4 · T4.1（审批） |
| P1-3.5 | skills 空壳 | 后置 |
| P1-3.6 | 员工工具包空壳 | 误报（见上） |
| P1-3.7 | MCP 未实现 | Batch 5 |
| P1-3.8 | 单用户模型 | 暂不做 |
| P1-3.9 | RateLimitWaiting 死码 | Batch 2 · T2.8 |
| P1-3.10 | 多模态 | 后置 |
| P2 前端构建化 | → 决策 2 改为 tsc 补强 | Batch 1 · T1.4 |
| P2 文档不一致 | | Batch 1 · T1.5 |
| P2 测试可移植性 | | 各 Batch DoD 顺带 |
| P2 drop_messages 竞争 | | Batch 3 · T3.4 |
| P2 审计可观测 | | Batch 4 · T4.4 |

---

## 4. 现状：已经做完的事（不要重复修）

以下缺陷在原基线里存在，**均已修复并有测试覆盖**，接手时不要"重新发现"一遍：

| 已修复 | 位置 | 说明 |
|---|---|---|
| 配置永不落盘 | `dogbuddy/config.py: save_config()`、`main.py: persist_config()` | 控制台/管理员改的设置以前只改内存，重启全丢。现在原子写 + 0600 + `.bak` + env 注入的密钥不写回文件 |
| 无任何自更新能力 | `manage.py: cmd_update()`、`dogbuddy/updater.py` | 锁 / 脏树检查 / 配置备份 / 切代码 / 装依赖 / 重启 / **`/healthz` 断言版本** / 失败自动回滚 |
| 无 schema 迁移 | `dogbuddy/db.py:_MIGRATIONS` + `schema_version` 表 | 幂等有序迁移；**当前 SCHEMA_VERSION = 11**。旧代码打开"未来库"会 fail-fast（`SchemaTooNewError`），`manage.py update` 升级前也会拒绝降级到更旧的 schema |
| 控制台无法与管理员对话 | `dogbuddy/web/routes/chat.py` + 前端「对话」视图 | `/api/admin/chat{,/admins,/messages,/reset}` |
| `settings.py` 未导入 `HTTPException` | `web/routes/settings.py` | 无效 profile 名以前 500 |
| 工位提问进不了管理员上下文 | `main.py: _on_worker_question` | 订阅 `worker.question` / `confirm.request` |
| 工位 model 字段是装饰性的 | `llm/profile_registry.py`、`services/window_manager.py` | 以前填了不起作用；现在「工位指定 > 配置套 > 活动配置套 > 全局默认」，provider 缓存按 `(profile, model)` 建键 |
| **真实 LLM 一调就崩**（三处） | `main.py: llm_factory`、`llm/provider.py: chat()`、`llm/openai_compat.py: _usage_dict()` | ① 工厂接线错返回 lambda；② 只实现 `text_chat` 而调用方用 `chat`；③ `int(dict)` 解析嵌套 usage 崩溃。**测试全用 FakeLLM，所以以前完全没暴露** |
| `cron` 更新丢字段 | `cron/jobs.py: JobStore.update` | `report_channel` / `llm_profile` 以前被静默忽略 |

**教训（写测试时必须注意）**：现有测试大量注入 `FakeLLM`，它满足的契约和真实 provider **不一致**，
上面的三个致命 bug 就是这样漏掉的。**任何 LLM 相关改动都必须补"对着真实 provider 契约"的测试**，
见 `tests/test_llm_provider_contract.py`。

---

## 5. 全局验收标准（Definition of Done，适用于所有提交）

1. `python -m pytest -q` 全绿；新增功能必须有测试（LLM 相关必须对着真实 provider 契约测）
2. 配置改动走 `persist_config()`；DB 改动走 `_MIGRATIONS + SCHEMA_VERSION`
3. 自更新：`manage.py update` 服务器实跑一次，并故意做坏版本验证回滚
4. UI 改动：手工过 **总览 / 对话 / 工位 / 任务 / 文件管理器 / 日志审计 / 设置** 七个视图（Batch 1 后加「能力」视图）
5. 提交信息写清"改了什么+为什么"，并 bump `dogbuddy/__init__.py: __version__`
6. LLM 相关：FakeLLM 测试与真实契约测试**成对**提交

---

## 6. 已知坑（影响执行，开工前读完）

| 坑 | 说明 |
|---|---|
| FakeLLM 与真实契约不一致 | 曾致 3 个致命 bug 漏测；见 §4 教训 |
| PRoot 无 systemd | 面板 restart 只认 Cookie 不认 Agent 令牌（401）；进程由面板常驻应用托管 |
| 离线 wheels 陷阱 | 目标机无 PyPI 通路，`wheels/` 必须随包 |
| 升级期间进程重启 | 长任务需幂等；自更新走独立进程（45s 延迟） |
| `save_config` 不写 env 密钥 | 有意设计（密钥不落盘），改配置时别"修复"它 |
| `Window.model` 与 `llm_profile` 双机制 | Batch 1 的 T1.1 必须统一进 `effective_*` 解析链，别再加第三套 |
| GitHub 匿名 HTTPS 不可靠 | 用 SSH deploy key（GnuTLS recv error (-110)） |
| 升级后前端缓存 | T1.4 的 `?v=` 指纹解决；未解决前 Ctrl+Shift+R |
| 新增工具必须同步角色白名单 | `ADMIN_TOOLS` / `WORKER_PROGRAMMER_TOOLS`，有不变量测试 `test_self_upgrade_tool.py` 守着 |
| 本仓库公开 | 凭据绝不入库；面板地址/密码/令牌由 owner 私下提供 |
| **别用 PowerShell 的 `Invoke-RestMethod -Body <字符串>` 传中文** | WinPS 5.1 按 Latin-1 发送，中文全变 `?` 且服务端"看起来成功"→ 数据静默损坏（实测模型备注被写成 `??????;429 ????,???? 2;???`）。改用：本地 UTF-8 文件 + `-InFile`，或 base64 落地后 `curl --data-binary @file`。**验证**：读回字段打印 `ascii(v)`，能见 `\u5de5\u5177` 才对；见到真 `?` 就是被截断。产品自身 API 用 UTF-8 完全正常 |
| **也别用 PowerShell 调 `curl.exe -d "<JSON>"`** | WinPS 5.1 把参数交给原生程序时**不转义内嵌双引号**，`{"name":"x"}` 会变成 `{name:x}`，服务端报 `json_invalid / Expecting property name enclosed in double quotes`（实测创建群组时踩到）。**推荐姿势**：把验证脚本整段通过面板 `bash` 执行（那里 `-d '{...}'` 由 bash 解析，一切正常），或先把 body 写进文件再 `curl --data-binary @file`（`-F` 上传文件同理，`Invoke-RestMethod -Form` 在 5.1 不存在） |
| `manage.py update` 不为前端做构建 | 改了 `web/static/**` 必须本地跑 `tools/rebuild-bundles.py` 再提交，否则 bundle/指纹过期（有 `--check` 守卫；⚠️ 仓库里**没有 `.github/`**，`--check` 目前只在本地/手工流程里生效，尚未挂 CI） |
| **升级"看起来成功"但其实回滚了** | 2026-10-14 实测踩到：面板托管的应用被 kill 后，**旧进程仍占着 :8100 在应答**，新进程起不来；`manage.py update` 的健康检查读到的是旧版本号（`version=0.7.0` 而非 `0.7.1`），于是**自动回滚代码**——日志里只有一句 `已完成: version=...` 且 exit=0，很容易看漏。**判断方法**：`curl /healthz` 看 `version` 与 `build` 是否等于刚推的 commit；**处理**：确认旧进程已退出（`ps aux | grep dogbuddy`）后**再跑一次** `manage.py update` 即可（第二次会成功）。这是回滚保护在起作用，不是 bug，但会造成"我明明升级了却没变"。**⚠️ 0.10.6 更正**：其中一半其实是**诊断本身错了**——"重启机制不可用"被写成"新版本起不来"，从而回滚了一份正确代码；而游离旧进程冒充新版本那次是**假 success**。现已改为 `_probe()` 记录现场 + **pid 身份断言**（同一 pid → `restart-noop`，不回滚）+ 终态必写，详见 §8 |

---

## 7. 审查修复批次（2026-10-14，独立审查报告落地）

背景：`docs/REVIEW-PROMPT.md` 交独立审查者跑了一轮，产出 `审查/REPORT.md`
（P0×4 / P1×16 / P2×12）。**报告的大部分结论经过我方独立复现**——
包括它最致命的一条：把 `registry.py` 的 `required_scope` 转发删掉、或把迭代
执行器的工具白名单换掉，**375 条测试全绿**（`scripts/verify_mutation_catch.sh` 现在
会红 5 条 / 1 条，见下）。修复按九个批次落地：

| 批次 | 覆盖 | 关键点 |
|---|---|---|
| B1 | P0-1、P0-2 | `server_exec` 声明 `required_scope="system"`（员工/主管 fail-closed）；`shell_guard` 口径收紧——工作区外的**读写一律拦**，含无法静态判定的构造（`$VAR`/`$( )`/`sh -c`/`sed -i`/`python -c`…）；面板路径保护扩到 shell 通道 |
| B2 | P0-3 | 删对话不再连带删同名真实工位的消息；对话 id 白名单；`system` 保留频道不可被对话接口操作 |
| B3 | P0-4、P2-1、P2-4 | 解包改用 `Path.is_relative_to` + 不提取链接成员；未来库 fail-fast；`/tmp` pid 加 cmdline 校验 |
| B4 | P1-7、P0-2降级 | `schemas(only=[])` 不再等于"不过滤"；删除 `except TypeError` fail-open 回退；未知角色不给工具 |
| B5 | P1-4、P1-5 | 新增 `project_read` 读级（员工只读项目记忆）+ `window_memory_*`（本工位记忆）；五条装配路径全部注入 `ctx.scope` |
| B6 | P1-1 | **指挥链四向事件的生产者**：`ReportService` 逐级收敛 + `supervisor_command` 入口；应用级接线测试（真实 `DogBuddyApp` + 真实总线） |
| B7 | P1-6 | 审批升级**落 `pending_decisions` 并可回传**（主管工具 `approve_decision`）；超时/未答一律 fail-closed |
| B8 | P1-8、P1-10、P2-6、P2-7 | 手动推轮与自动 tick 共用并发锁 + `UNIQUE(iteration_id, round)`；迭代停摆推送停因；重启收尸含轮次；长任务超时不再计失败 |
| B9 | P1-9、P1-11、P1-12、P1-13、P1-15 | profile 落盘；MCP 默认 system 作用域；cron 按时区比较 + 跨进程锁；`job_runs.owner_pid` 只收死属主；后台进程表统一 |
| B10 | P1-2、P1-3、P1-16 | 角色下拉加 `supervisor` 去掉 `admin`；项目表单加主管字段；指挥链接口接上前端；参数页补分支 + 分发加 `else`；**前端不变量加强**（三种绕过手法均被抓住） |
| B11 | P2-2/3/5/8/9/10/12 | 历史清理 + WAL 收回 + 快照 prune；允许根按需重算；日志先装后建；`audit_ui --strict` 真正 exit 0；project_id 校验 |

### 测试可信度（审查报告第六节的直接回答）

报告问"我不小心把作用域检查关掉，测试能不能拦住我？"——**当时不能**（v1 与基线
逐字节相同的失败集）。现在有两条**验证过的**回归守卫：

```bash
bash scripts/verify_mutation_catch.sh    # v1 / v4 变异各自被新测试抓住
bash scripts/verify_frontend_guards.sh   # 前端三种绕过手法各自被抓住
```

判据：新测试在变异下**必须变红**，恢复后**必须全绿**。两个脚本都会自证这一点。

---

## 8. 第二轮修复批次（2026-10-15，`0.10.6`）

背景：B1~B11 上线后现场又暴露四类问题（其中两类是 owner 亲自报的）。本轮**不依赖模型额度**
（额度 429 仍卡着所有"真跑一轮"的验证），因此全部可本地复现 + 单测钉死。

| 组 | 问题 | 修法 |
|---|---|---|
| **上下文口径** | `messages.tokens` 一个列被两种语义共用：账本要"累计花费"、压缩器要"当前占用"。`loop.py` 两处 `append("assistant", …)` **都不传 tokens** → 恒 0 → 用量条恒 0、**压缩永不触发**（比显示为 0 严重得多） | 新增 `WindowSession.last_prompt_tokens` / `note_usage()` / `context_tokens()`；assistant 消息记 `total_tokens`（账本+显示），压缩器与用量条改用**最近一次调用的 `prompt_tokens`**（拿不到则按字符粗估并标注"粗估"），**绝不回落 `SUM(tokens)`** |
| **管理员用量入口** | 管理员会话挂在**内存里的合成窗口** `admin:<cid>`（不写 windows 表），唯一用量端点 `GET /api/windows/{id}/usage` 对它必然 404 → 管理员侧界面上零元素 | 新增 `GET /api/admin/chat/usage?conversation=`（合成会话 + `db.sum_tokens("admin:<id>")`，**不依赖 windows 表**）；`usageHTML()` 抽到 `ui.js` 由工位/对话共用；`views-chat.js` 在加载/发送/切换对话后刷新 |
| **一次触发两本账** | cron 路径 `scheduler.py` 开行A、运行时 `window_manager.py` 又开行B，两行互不知情 → 历史两条相邻记录、仪表盘次数翻倍、成功率被那条**永远不可能变 timeout** 的行拉低 | cron 路径标记 `run_owned_by_caller`，运行时不再开行（调度器仍负责 ok/rate_limited/**timeout**/failed）；手动/`run_now` 路径维持"运行时开行" |
| **`_run_status` 认 `status`** | 真实 runner 返回 `RunnerResult`（无 `stop_reason`/`ok`，只有 `status`）→ 两条分支都命中不了 → **每次执行都记成 failed**（假失败） | 先认 `result.status ∈ {ok, failed, rate_limited}`，保留原 `stop_reason`/`ok` 分支（老测试全绿） |
| **`task_timeout` 无效** | 不在 `AppConfig.WINDOW_PARAM_KEYS` → `effective_params()` 静默丢弃 → `_wait_timeout()` 永远返回 1800s；控制台参数面板也没有这个字段（"看着设了、实际无效"） | 加进白名单 + 基础默认值 1800.0 + `views-params.js` FIELDS 入口（单轮等待上限） |
| **升级诊断不诚实** | ① 缺 `DOGBUDDY_PANEL_PASSWORD` 时"重启机制不可用"被当成"新版本有毛病"→ **回滚掉正确代码**；② 游离进程占端口 → 健康检查读到旧进程却报 `success`（假成功）；③ 一堆提前 return 让结果文件永远停在 `running` | `_panel_restart()` 返回 `(ok, reason)`；新增 `_probe()`（不过滤版本）与 `_observed()` 记录现场；**重启前后 pid 相同即判 `restart-noop`（不回滚、不写 VERSION 戳）**；失败时区分"无人应答"与"旧进程还在应答"；`_finalize_result()` 保证任何退出路径落终态（`failed`/`noop`）；`self_version` 对 `success` 且版本未变追加告警 |

测试：新增 `tests/test_context_usage.py`、`test_run_bookkeeping.py`、`test_update_diagnostics.py`
（18 条），**总基线 476 passed / 4 skipped**；压缩器口径与 assistant 记账两处变异各自被新测试抓住
（把 `compactor._used_tokens` 换回 `token_usage()`、或去掉 `tokens=` → 立刻红）。

未做（留给下一任，理由见 `HANDOVER.md §11`）：模型额度 429（owner 侧）、worker 限速可见化、
退避记忆把 600s 首等持久化、部署通道"不依赖外部守护"的正解（面板密码注入 vs agent-token 路线）。

---

## 9. 第三轮：模型接入"一条表单"（2026-10-15，`0.10.7`，schema 12）

背景：owner 报"我怎么新增 llm 模型，太不方便了吧"。实测痛点有两条，第二条是**真缺陷**：

| 问题 | 说明 |
|---|---|
| 目录条目**没有密钥** | `models` 表只有 provider/base_url，密钥永远取全局 `llm.api_key`。于是"设为当前"换到**另一家服务商**的模型时，带着上一家的 key 去请求（401），只能再回设置页手改——切模型 ≠ 切成一套可用配置 |
| 表单太重 | 新增模型要一次填 9 个字段（provider 还要手打），没有"填地址+密钥→拉列表选一个→测通→保存"的直线路径；拉取导入也不接受密钥 |

修法（**schema v12，新增 `models.api_key`**）：

| 层 | 改动 |
|---|---|
| L5 | `SCHEMA_VERSION 11 → 12`；`_migrate_v12` 给 `models` 补 `api_key`（老库自动升级，幂等）；`_MODEL_FIELDS` 加该列 |
| L2 | `ModelService.upsert/update` 接受密钥（**留空或回传掩码 = 保持原值**）；`activate()` 把条目自带密钥一起写进运行时配置并落盘，返回 `api_key_switched`；`catalog()` 一律回 `mask_key()`；`import_fetched` 把"用哪把 key 拉的列表"记在新条目上；新增 `PROVIDER_PRESETS`（8 个常见服务商，只预填地址） |
| L1 | `ModelIn/ModelPatch` 加 `api_key`；`GET /api/models/options` 回 `providers` 预设；`POST /api/settings/test_llm` 支持 `model_ref`（按目录条目自带密钥测连接） |
| L4/前端 | 模型页表单重做：服务商预设一键带入 → 模型名（可拉取列表选）→ 地址 → **API Key**（密码框）→「拉取模型列表 / 测试连接」→ 保存并可**勾选"保存后立即设为当前"**；备注与高级字段折叠；列表加"自带密钥 / 用全局密钥"徽标；导入弹窗也能带密钥 |

**安全口径**：密钥只落本地库（与 config.yaml 同级 0600），**任何接口只回掩码**（`********` + 末 4 位，
且长度 < 12 的短 key 连末 4 位都不给）；`PATCH` 回传掩码会被识别为"未修改"，不会把掩码存成真密钥；
审计日志只记"自带/全局"，不记密钥值。

测试：`tests/test_model_catalog_keys.py`（9 条）覆盖 v11→v12 迁移、掩码不回传、掩码回传不覆盖、
`activate` 连密钥一起切且落盘、HTTP 层不回明文、预设枚举、前端接入要素。**基线 485 passed / 4 skipped**。

⚠️ **运维后果**：生产库一旦升到 schema 12，**回滚到 0.10.5/0.10.6 会 `SchemaTooNewError` 拒绝启动**
（这是 fail-fast 的设计，不是 bug）。部署 0.10.7 前请先确认不需要回滚，或先备份 `/var/lib/dogbuddy/dogbuddy.db`。

### 9.1 同日发现并修掉的事故：`pytest` 会覆盖**真实用户配置**

本地部署试用时发现 `%LOCALAPPDATA%\dogbuddy\config.yaml` 的内容是测试垃圾
（`base_url: http://invalid.local/v1`、`model: fake`、`data_dir: <pytest 临时目录>`）。
根因：`tests/test_web_api.py::test_settings_profiles_crud` 打
`/api/settings/profiles/cheap` → `persist()` → `save_config()`，而它**没有隔离
`DOGBUDDY_CONFIG`** → 写到平台默认配置路径，把用户真实的 LLM 配置（含密钥）静默覆盖。

修法：`tests/conftest.py` 加 autouse fixture，把 `DOGBUDDY_CONFIG`（Windows 下连带
`LOCALAPPDATA`，因为 `default_data_dir()` 读它）钉到每个测试自己的 `tmp_path`；
新增 `tests/test_config_isolation.py`（3 条）复现事故路径并断言落点在 tmp 内、
真实配置字节不变。**自证**：去掉 fixture 后这 3 条立刻变红（实测），恢复后全绿。
基线 **488 passed / 4 skipped**。

教训写进这里是因为它满足"静默 + 数据损坏"两个条件：跑一次测试就毁掉用户凭据，
而且只有对比文件内容才发现。

---

## 10. 首次真正上生产（2026-10-15 当天，0.10.7 → 0.10.8 → 0.10.9）

前两轮修复一直卡在"没有凭据、服务停着"。当天拿到**面板 Agent Token** 后，
本地三次改动全部上线并逐条验证。生产现状：`/opt/dogbuddy` = GitHub `main` = 本地，
`schema_version=12`，单个面板托管进程。

### 10.1 部署通道（实测有效，已写进 `运维/README.md`）

面板的 Agent API 是真正的入口——**它等价于服务器 root**：

```bash
POST http://192.168.1.2:8787/api/terminal/exec
X-Agent-Token: <面板 Agent Token>
{"command":"id","cwd":"/","timeout":60}   →  {"code":0,"stdout":"uid=0(root)…"}
```

流程：`git diff --binary` → gzip+base64（55KB 补丁 → 8KB）→ 分片 `printf` 追加到
`/tmp/dbc.b64` → `sha256sum -c` → `git apply` → `compileall` → `git commit` →
`git push origin HEAD:refs/heads/main`（服务器有 SSH deploy key，**GitHub 顺带同步**）→
`git rev-parse HEAD > VERSION` → **kill 进程让面板 `restart=always` 拉起** →
轮询 `/healthz` 断言版本号与 `schema_version`。

三个坑（都真踩过，见 `运维/README.md` §3）：
**① 别用 `serverpanel --apps restart` 重启**（外部进程启动会把应用变成游离进程，
面板再拉一个 → `[Errno 98] address already in use` → 启动/退出码3/再启动 死循环，
日志看起来像"升级失败"）；**② 长命令别塞 argv**（Windows 侧 `Argument list too long`），
命令写文件走 stdin；**③ SIGTERM 曾经不退**（见 10.3）。

### 10.2 `0.10.8`：面板 Agent Token 明文泄露（部署当天顺手撞见的 P0）

`GET /api/settings` 里 `"panel": cfg.panel.model_dump()` → 面板 `agent_token` **明文**返回，
前端还把它渲染进 `<input value=...>`。而那个 token 能在服务器上以 root 执行任意命令
（10.1 就是用它）。即"任何拿到控制台 web token 的人 = 拿到服务器 root"。

同时发现第二个真缺陷：`PUT /api/settings` 对 `api_key`/`keys` **没有掩码判断**，
前端把 `********abcd` 原样回传时会把**真密钥覆盖掉**（实测复现）→ LLM 静默认证失败；
配置套 `_apply_llm` 同样中招。

修法：`config.py` 提供唯一掩码口径 `mask_secret()` / `is_masked_secret()`；
`_panel_dump()` 掩码 agent token；`PUT` 全面"空或掩码 = 保持不变"；
前端 Agent Token 改密码框 + "留空保持不变"（不再预填）。新增
`tests/test_secret_masking.py`（5 条）。

### 10.3 `0.10.9`：关停无界 → SIGTERM 卡死 → 面板重启循环

实测：`kill`（SIGTERM）后进程一直不退（`State=S`，`epoll_wait`），必须 `kill -9`；
它不退就一直占着 `:8100`，守护拉起的新进程 `[Errno 98]` 秒退 → 面板"启动/退出码3/再启动"循环。

修法：`DogBuddyApp.stop()` 每一步有 `SHUTDOWN_STEP_TIMEOUT=8s` 上限（超时只记日志、继续清理；
WAL 库不怕强退）＋ 抽出 `build_uvicorn_config()` 加 `timeout_graceful_shutdown=10`（第二道保险）。
新增 `tests/test_shutdown_bounded.py`（4 条）。**生产实测**：SIGTERM 后 **1s 释放端口、11s 进程退出**，
面板随后干净拉起单个新进程（此前是"永不退出"）。

### 10.4 未修（留给下一任）

- SSE 的 `GET /api/events?token=<web token>`（EventSource 不能带自定义头）会让 **web token 进访问日志**；
  要么日志层对该路由 query 脱敏，要么改成一次性短票换 Cookie。
- 模型额度 `429 429003` 仍在——所有"真跑一轮"的验证依然做不了（本轮验证的都是
  启动/接口/进程/迁移这些**不需要模型**的部分）。

测试基线：**497 passed / 4 skipped**。





---

## 11. 第四轮：拉取到的模型列表"只能选第一个"（2026-10-15 晚，`0.10.11`）

owner 报："拉取列表无法选择，只能选第一个。"

- **API 是好的**：SiliconFlow 一次返回 **99** 个模型（`GET /api/settings/models`）。
- **根因在前端**：拉取成功后代码把**第一个模型自动填进了输入框**，而 `<datalist>` 的候选是
  **按输入框里已有的文字过滤**的——输入框里已经是 `BAAI/bge-large-en-v1.5`，下拉里就只剩它自己。
  （同源问题：输入框里本来就有旧模型名时，下拉同样会"看起来拉不到东西"。）
- **修法**：拉取结果放进真正的 `<select>`（全量、不过滤），不预填输入框；选中后写回"模型名"。
  共用实现放在 `ui.js: fillModelSelect()`，四个能拉取模型的地方全部接上：
  模型管理页新增/编辑、设置页「LLM 接入」卡片、首次设置向导、工位编辑弹窗、LLM 配置套弹窗；
  向导里那行 `state.model = state.models[0]` 删掉。
- **顺带修**：条目**自带密钥**时，"拉取模型列表"原来会拿全局密钥去请求（401）——
  现在拉取也支持 `model_ref`（服务端取该条目的地址与密钥），与 `test_llm` 同口径。
- 测试：`tests/test_model_picker.py`（4 条）——`model_ref` 参数口径、未知条目 404、
  "不许自动填第一个"、四个弹窗都要有真下拉。

---

## 12. 第五轮：模型上下文 / 建员工时的压缩阈值 / 管理员的模型（2026-10-15 晚，`0.10.12`）

owner 的三条口径：

> - 模型拉取应该采用服务商默认的上下文
> - 然后管理员建立员工时会指定压缩阈值
> - 我还想设置管理员的模型

落地成这样：

| 诉求 | 实现 |
|---|---|
| **上下文跟服务商走** | `llm/models.py` 新增 `fetch_model_meta()`：从各家网关的 `context_length` / `context_window` / `max_model_len` / `max_input_tokens`、以及嵌套的 `top_provider` / `meta` 里读上下文；`/api/settings/models` 多返回 `details: [{id, context_window}]`。**服务商没给就留 `0`（= 继承），绝不替它编一个数**——实测 SiliconFlow 的 `/v1/models` 只回 `id/object/created/owned_by`。拉取后在下拉里选中模型会自动把上下文填进表单；导入（`/api/models/import`）只补"还没有值"的条目，**用户手填过的一律不覆盖**；`activate()` 只在该条目有值时改运行时上下文 |
| **建员工时指定压缩阈值** | 控制台「新建工位」加 `压缩阈值 0.3~0.95` + `上下文上限`（留空=继承）；`POST /api/windows` 已有 `params`；**校验放进 L3**（`WindowManager._check_params`，越界 → 400，避免 `compact_threshold: 5` 让它"永不压缩"却看不出来）；管理员用对话建员工时 `window_create` / `window_update` 也能带这个参数（更新是**合并**已有覆盖，不是整包替换） |
| **管理员的模型** | 管理员没有工位 → 它的模型就是运行时全局配置，"设为当前"就是给它换模型。所以：`/api/admin/chat/usage` 增加 `model` / `base_url` / `provider`；**对话页顶部显示「模型：xxx」+「换模型」按钮**；模型管理页把「当前生效」改成「**管理员当前模型**」、按钮改成「**设为管理员模型**」，并写明"工位没单独指定模型时继承它"；设置页的兜底卡片只留地址/密钥/参数 + "去模型管理页换模型" |

测试：`tests/test_context_window_and_threshold.py`（10 条）覆盖上下文字段解析、导入不编数/不覆盖、
`activate` 保留全局、建工位带阈值（API + agent 工具 + 越界报错）、管理员模型可见可换（含 SSE/前端接线）。
基线 **513 passed / 4 skipped**。

---

## 13. 第六轮：汇报到用户眼前 + 管理员模型一致性（2026-10-15 晚，`0.10.14`）

owner 报了两件事：

> - 两个员工测试完成后，管理员没有向用户做简短汇报
> - 管理员好像调用了模型列表里不存在的模型

### 13.1 员工干完活 → 用户眼前（三处缺口）

| 缺口 | 证据 | 修法 |
|---|---|---|
| 人工/对话派单跑完**不发任何事件** | `JOB_COMPLETED` 只有 `cron/scheduler.py` 发；"让两个员工做测试"是对话派单，没有 `job_id` | `WindowManager._report_manual_run()`：无 `job_id` 的 prompt 运行结束时发 `job.completed`（失败发 `job.failed`），`report_strategy="brief"`；**带 job_id 的不发**（调度器已发，避免用户收到两条） |
| console 渠道**只写日志** | `ConsoleNotifier.send()` 只 `logger.info`，用户不会去看日志 | 新增 `notify/chat.py: ChatNotifier`：日志 + **写进用户对话流**；`build_notifiers(..., chat_sink=...)` 注入，名字仍叫 `console`（按名路由不变） |
| 用户对话流需要即时更新 | 之前只有整页刷新才看得到 | `AdminService.notify_user()` 落库到**最近活跃的对话**并推 SSE `admin.notice`；`views-chat.js` 订阅后即时追加气泡（别的对话则 toast 提示） |

### 13.2 "管理员调用了列表里不存在的模型"

真相：模型**是存在的**（实测：`zai-org/GLM-5.3-Flash`、`Qwen/Qwen3.5-9B` 都在 SiliconFlow 返回的
99 个里），缺的是**控制台的目录没登记它** —— 模型管理页只有 5 条旧的 Sensenova/DeepSeek 条目，
于是页面显示"未纳入目录"，看起来就像"用了一个列表里没有的模型"。

修法（两条都给）：
- `POST /api/models/adopt-current`：**一键把正在运行的模型收进目录**（密钥不复制，继续用全局那把）；
  页面在"未纳入目录"时直接给按钮。
- `GET /api/models/verify-current`：**向服务商核对**当前模型在不在它的列表里（拼错/下线会在
  调用时才 400，界面上看不出来）；不在时给出相近候选。页面给「校验它在服务商列表里」按钮。

测试：`tests/test_user_reporting.py`（7 条）+ `tests/test_model_catalog_keys.py` 扩 3 条。
基线 **531 passed / 4 skipped**。

---

## 14. 第七轮：流式不闪 / 工位选模型 / 掉线要有终态（2026-10-15 深夜，`0.10.15`）

owner 的三条反馈：

> 1. 流式输出时，输出窗口会闪动
> 2. 工位点击修改模型，应该从模型列表里直接选配置好的模型
> 3. 刚才工位模型掉线了，显示的还是正在输入（上方提示限速等待中），但是确实是掉线了，也没有错误代码

| 反馈 | 根因 | 修法 |
|---|---|---|
| **闪动** | 每个 delta 都用 `outerHTML` 替换整块气泡 → 整棵子树重建 + 重排重绘 | 气泡只建一次，之后只更新 `<span class="stream-text">` 的 **textContent**（换行交给 CSS `white-space: pre-wrap`）；并且**只有用户本来就贴在底部时**才自动滚动（`stickToBottom`，gap>80px 就不抢滚动条） |
| **工位选模型** | 下拉只有点了「拉取模型」才出现，而拉取问的是服务商**全量**列表；选中的只是名字，地址/密钥还来自 profile → 换服务商必然 401/404 | ①弹窗打开即从**模型目录**（`GET /api/models`）填下拉，空选项显示"跟随管理员模型（当前 xxx）"，并标出"管理员当前"；「从服务商拉取更多」保留为次要入口。②`LLMProfileRegistry.model_lookup`（注入 `db.get_model_by_name`）：条目自带 provider/base_url/密钥时**用它建 provider**，空字段退回 profile（绝不拿空串覆盖） |
| **掉线还显示"正在输入"** | ①LLM 失败落库的是 **system** 消息，而前端只认新的 **assistant** 消息 → 死等到 180s 超时；②限速徽标只有"亮"没有"灭" | ①`AgentResult.error_code/error_detail` → `RunnerResult.error_code` → `window_manager._emit_run_finished()` 发 `window.run_finished`（终态+错误码+错误文本），前端收到**立刻**收起气泡并按错误码弹提示；②轮询兜底也认终态 system（`[LLM error/`、`[限速暂停]`），但**瞬态重试的 `[LLM 瞬态失败…继续重试]` 不算**（否则重试期间气泡就没了）；③`main._on_run_finished` 清掉 `_rate_limit` 并广播 `rate_limit.status{waiting:false}` |

测试：`tests/test_stream_and_model_binding.py`（9 条）+ 前端结构断言。基线 **540 passed / 4 skipped**。

### 14.1 补一刀：人工派单**失败**也要汇报（`0.10.16`）

0.10.14 让"员工干完活"汇报给用户，但**失败那一路被静默了**：`ReportService._on_job_failed`
只在"自动暂停"或"连败 ≥3 次"时才触达人，单次失败只写日志（对定时任务是降噪，
对**用户正等着结果的人工派单**就是"掉线了没人告诉我"）。
现在：`payload.manual=True` 的失败**立即按 brief 汇报**（模板里带 `[错误码]` + 人话），
定时任务仍按连败降噪；给主管看的原文也带上错误码。

---

## 15. 第八轮：`tool` 配对 400 的真正原因 + 模型只从目录里选（2026-10-15 深夜，`0.10.17`）

owner 报：

> 我配置模型是不是没配好？
> `[LLM error/permanent] ... Messages with role 'tool' must be a response to a
>  preceding message with 'tool_calls'`
> 要不不搞默认模型了，全从模型目录里自己配得了。管理员不能自己拉取模型，
> 只能从模型页里的模型列表选。

### 15.1 那个 400 **不是他配错了**，是我们重建请求时形状错了

`ContextBuilder.build()` 把持久化消息映射成 OpenAI 形状时是**逐条独立**映射的：
一条 `tool` 结果只要有 `tool_call_id` 就原样发出。可是历史一旦被
`recent_limit=60` 裁剪、被压缩、或被 `context_reset` 清掉一半，就会出现
**"有 tool 结果、它的 assistant.tool_calls 已被裁掉"** —— DeepSeek 对这条极严格，
整轮 400，而用户看到的是一个像"配置问题"的报错。

生产数据里的实锤（本机脚本扫的）：

```
tester-2: 全量 119 条 | limit= 60 段首=tool ← 孤儿开头=True 内部断裂=1
tester-1: 全量  58 条 | limit= 60 段首=user 孤儿开头=False 内部断裂=0
```

修法（`windows/context.py`，L3 域内）：
- **孤儿 tool 结果 → 降级成 `user` 文本**（信息不丢，形状合法）；
- **assistant 声明了 tool_calls 却没有结果 → 在下一条非 tool 消息前补占位 tool 结果**；
- 用与服务商同规则的校验器写测试（`tests/test_tool_call_pairing.py`，5 条），
  并用 **tester-2 的真实历史**验证：裁剪到 60 条后构建 **61 条消息、0 处形状问题**。

### 15.2 模型只从目录里选（owner 的决定）

- 管理员新增两个工具：`model_catalog`（只读列表，标出"管理员当前"）与
  `model_select`（只选目录里的条目：给自己换，或 `window_id` 指定某个工位）。
- `window_create` / `window_update` 的 `model` **必须命中目录**，否则失败并**列出候选**
  （以前随手写也能过 → 请求打到 profile 端点上，报错还像"模型没配好"）。
- 管理员**没有任何拉取服务商模型列表的工具**（本就没有，加测试钉住）；
  `ADMIN_TOOLS` 同步补上两个新名字（不变量测试会拦）。
- 向导保存凭据后自动 `adopt-current`：填的模型立刻进目录 ——"配置里的模型"和
  "模型页里的模型"不再有两套说法。

---

## 16. 第九轮：函数定义非法导致的 400（切到 DeepSeek 才暴露）（`0.10.18`）

owner 报：

> `[LLM error/permanent] ... Invalid schema for function 'approve_decision':
>  true is not of type "array"` —— 你这 deepseek 预设不对啊

**不是预设不对，是我们发出去的函数定义非法。** `_p()` 把 `required` 当**布尔**塞进属性里：

```json
"properties": {"decision_id": {"type": "integer", "description": "...", "required": true}}
```

JSON Schema 里 `required` 只能是**字符串数组**。SiliconFlow / Sensenova 不校验，
所以一直没暴露；切到 **DeepSeek**（严格校验整轮 `tools`）立刻 400，而报错指向工具名，
看起来就像"模型配置不对"。

修法：
- `_p()` 改用内部标记 `_required`，由 `_props()` 收走并生成顶层字符串数组；线上定义里
  再也不会出现属性级布尔 `required`。
- 新增 `dogbuddy/tools/schema_check.py`：`schema_problems()` 递归校验（顶层 object、
  `required` 是数组且已声明、属性不许带布尔 `required`/内部标记、array 必须有 items、
  enum 是数组、type 合法…）。**注册时**每个工具都会自检并记 error 日志（不抛，避免起不来）。
- `tests/test_tool_schemas_valid.py`：把**所有注册表**（admin/management/supervisor/
  worker/generic，共 194 个定义）过一遍校验器，并专门钉住这次的具体形状；
  另有一条测试证明校验器能复现原故障（免得测试变成永远为真的摆设）。

教训：**别把"服务商特定的严格性"当成"用户配置问题"** —— 报错里的工具名和
`true is not of type "array"` 已经指得很清楚了。

---

## 17. 第十轮：圆桌测试复盘 —— 群组工具 / 误拦收敛 / 任务挂死 / token 优化（2026-10-15 夜，`0.10.20`）

owner 报："我前端无法看到群组，还有他们的沟通"。复盘圆桌测试（qagroup 三工位）
的生产数据 + 代码现状，四条根因全部坐实，本轮一次修完；token 优化参考
`github.com/T-Auto/dsh-ops`（DSH 的底层操作插件），**只移植适用 Linux 服务端的思想**
（Rust 原生工具与独立 Windows Shell 不适用）。

### 17.1 群组系统：管理员一个 group 工具都没有（最优先）

| 现象 | 根因（生产数据实证） |
|---|---|
| 控制台群组页永远空白；owner 让管理员"建个群组让他们自己聊" | `groups`/`group_members`/频道消息 **0 行**；`ADMIN_TOOLS` 里没有任何 `group_*`。管理员在对话里明说只能退化成"共享工作区 + 多窗口圆桌"土办法（msg id 474）——它**没有能力**走 Group 功能 |
| "他们的沟通"看不见 | 群频道（`messages.group_id`）没有任何生产者；工人发言散在各窗口会话 + 工作区文件 |

修法：
- `GroupManager.post()`：群频道唯一生产入口（写 `messages.group_id` + 审计）。
- 管理工具包新增 4 个工具：`group_create` / `group_list` / `group_assign` /
  `group_channel_post`（`agents/management/tools.py`），登记进 `ADMIN_TOOLS`
  与 `PROJECT_TOOLS`（project 级 = 主管也能编排自己项目里的群组；运行时 gate 按
  group/window 归属 fail-closed，跨项目拒绝）。
- `AdminServices`/`AdminService`/`main.py` 注入 `GroupManager`。
- 窗口 assign 进组后 `WindowSession.append` 自动带 `group_id` 进频道（T3.1 既有
  机制被激活）。
- 前端群组详情成员行加「会话」入口（跳到该工位会话流）；部署后把 qagroup 三工位
  建成真群组，此后他们的对话自动进共享频道。

### 17.2 边界守卫误拦（圆桌实测：9 次 shell 4 次被拦，每次 5 行长文）

qa-env 因此烧掉大量轮次、最终撞 `max iterations reached`（25 轮/43 次工具调用，
`job_runs` id 20 的 summary 实证）。三条 owner 交接书点名的误拦：

| 误拦 | 修法 |
|---|---|
| `grep -oE '"/api/[a-z]+'`、`curl "http://h$c"` 里的 `/api`、URL 被当路径 | 词法级引号掩码（`_mask_quoted`）：任一引号 region 脱引号后**像纯路径**才参与判定（`rm -rf '/var/log'`、`cat "/etc/passwd"` 依然拦）；URL（`://`）、正则/glob 图案、普通文本一律掩码。重定向与 `cd` 目标照旧在原文上判定（`echo x >"/etc/x"`、`cd "/etc"` 仍拦） |
| `for c in /api /docs; do …` 的词表被当路径 | `for/while/until/if` 构造本身不拦（词表与测试条件不是路径引用）；**命令体逐段照常判**（`do cp $f /etc/` 仍拦）。循环体内的不可判定构造按交接书"放行+记录"（audit `shell:dynamic-allowed`），不再拒绝 |
| `python -c` 一律拒 | 他语言内联代码（python/perl/node/ruby/php）从拒绝降为**放行+审计**：内容从来不可静态分析，且写进 .py 文件执行本就放行——拦它不改变真实攻击面，只制造噪音与绕行动机（qa-env 正是被逼去写脚本文件，随后读到了 `/etc/dogbuddy/config.yaml` 明文密钥）。真正绕不过 shell 分析的构造（`sh -c`/`eval`/`sudo`/`xargs`/`find -exec`/`$( )`/反引号/`${ }`/`$VAR`）仍一律拒 |

拒绝消息**单行化 + 错误码**（`E_BOUNDARY_OUTSIDE_PATH` / `E_BOUNDARY_UNEVALUABLE`），
同一轮对话同一错误码只完整说明一次（`ctx.extra["boundary_codes_shown"]`）。
新增只读工具 `run_status`（已用 token、上下文上限与阈值、轮次/等待上限、信任级、
工作区可写性、待办、定时/人工）——替代 worker 去撞 `env`/`/proc`（qa-ops 查不到
预算只能瞎跑，正是撞上限的推手）。

### 17.3 任务 park 到 2030："启用中"但永不再跑

生产 6 个任务里 5 个 `next_run_at=2030-01-01`、`enabled=1`、`last_run_at=null`
（qa-ops 原话："启用 ≠ 会跑"）。根因：`JobManager.run_now` 只派单，
**从不更新任务生命周期**——一次性任务被 park 到远期后靠手动 run_now 触发，
跑完依然显示启用中。修法：once 任务派单即 consumed（禁用 + 清 next_run，
留审计）；`task_create`/`task_list` 对 > 30 天的下次运行时间给 ⚠ 警告；
前端任务页同名标记。

### 17.4 token 优化（移植 dsh-ops 思想）

- **有界结果引用（PTC 思想）**：`tools/bound_output.py`——shell/web_fetch 的
  20000 字符硬截（留巨大输出的头部，圆桌实测：PyPI simple 索引全量、GitHub API
  root、360KB HTML，每次 ~5-7k token 噪音）改为 head+tail（默认 8000，3:1 分配），
  中间标注省略量与翻页办法（`sed -n`/`grep`/`head`/`tail` 或 `max_output_chars`）；
  grep 截断现在也告诉模型"停在 200 条"。
- **缓存命中可见化**（交接书 §2.2）：`_usage_dict()` 规范化两种形状
  （DeepSeek 顶层 `prompt_cache_hit/miss_tokens`；OpenAI 风格
  `prompt_tokens_details.cached_tokens`，miss 由 prompt 推）→ `WindowSession
  .note_usage()/cache_stats()` → `/api/admin/chat/usage` 与
  `/api/windows/{id}/usage` 新增 `cache_hit_tokens/cache_miss_tokens/
  cache_hit_ratio` → 前端用量条「缓存命中 x% (h/m)」（全 0 时不显示，不造假数字）。
  **验收**：连发两条相同前缀的请求 → 第二条 `cache_hit_tokens > 0`（用 DeepSeek 验）。
- **渐进式披露（按需加载工具 schema）**：改的是工具调用契约，风险高——
  列为待 owner 决策的后继项，本轮不做。

### 17.5 顺带

- `progress_report` 的 NULL summary 崩溃（`0.10.19` 已修）随本轮部署生效。
- 测试基线 559 → **601 passed / 4 skipped**（新增 42 条：群组工具 9 / 守卫误拦 8 /
  run_status 4 / 任务挂死 5 / 有界输出 7 / 缓存命中 9）。`audit_ui --strict` exit 0；
  五条变异（v1/v4/前端 A/B/C）全部被抓住（本机无 bash，守卫脚本的 PowerShell
  复刻在 `scripts/verify_guards.ps1`）。

**已知未修（需 owner 决策）**：沙箱 `.py` 逃逸 P0（qa-tools 实证：脚本文件可读
`/etc/dogbuddy/config.yaml` 明文密钥 + worker env 内 `DOGBUDDY_PANEL_TOKEN`
可 root 执行）——静态检查器的固有局限，真修需要容器/只读挂载级方案。


---

## 18. 第十一轮：群组真机验收 + 模型配置三处硬伤（2026-10-16，`0.10.21`）

owner 交付了 3 个新工位（worker-1 deepseek-v4-flash / worker-2 sensenova-6.8-flash-lite /
worker-3 继承），让我在**真机 + 真限速**下验收群组，并提了三条模型配置反馈。
本节把验收证据与随之修掉的三处硬伤记下来。

### 18.1 群组真机验收（通过）

`能力测试 [9174e4b248cc]`：管理员**自己**用 `group_create`/`group_assign` 建的群
（12.2s，未触发限速）→ `POST /groups/{id}/run` 一轮真实任务 → 三名成员全部 `ok`：

| 证据 | 值 |
|---|---|
| 产物 | `ws1/hello.txt`=`hello-from-worker-1`、`ws2/…-2`、`ws3/hello-from-worker` |
| 频道 | 20 条消息（worker-1/2 各 6 条、worker-3 8 条），组长产出 3 人汇总 |
| 总耗时 | 400.3s（HTTP 200） |
| 限速 | `rate_limit.status {attempt:1, delay:340.0}`，severity=**heavy** → 原地等 340s 后**成功续跑**，未记失败 |
| 缓存命中 | worker-1 `6144/608 = 91.0%`、worker-2 `6144/616 = 90.9%`、worker-3(SiliconFlow) `0/7307 = 0%` |

缓存命中数据在真实 provider 上拿到了非零值（SenseNova 报 cache 字段，SiliconFlow 不报）
—— §17.4 那条"换成会报缓存的 provider 才看得见"得到实证。

### 18.2 模型配置三处硬伤

| 现象（owner 原话） | 根因 | 修法 |
|---|---|---|
| "我好像新增的会覆盖掉原来的" | 目录条目 id 只由 `provider+model` 决定（`make_model_id`），**不含端点**：同名模型换地址必然撞 id，第二条把第一条的 `base_url` 静默改掉，而 key 没跟着换 → 之后请求带着上一家的密钥打到新端点 → **401**（圆桌实测 worker-1/worker-2 的 401 正是这条） | `ModelService._resolve_id()`：同名条目已指向另一个端点时另存 `...@host`，两条共存；`upsert` 回报 `endpoint_conflict`；`_public()` 出 `endpoint/endpoint_host/key_source`；前端列表给同名条目打「同名 · 端点」标签、新增时明确提示"已另存" |
| "拉取模型有时候拉取过多" | `import_fetched` 无任何过滤，SiliconFlow 一次 99 条全入库 | `POST /models/import` 新增 `q`（关键词）与 `only`（只导勾选的）；前端改成**两步**：先「拉取列表（只看不写）」→ 勾选 → 「只导入勾选的」（`mdl-pick` 复选框 + 过滤框 + 全选/清空） |
| "把默认 key 的模型也拉取了" | 导入接口留空即静默回落到"当前生效"的端点与密钥，用户看不到用了谁 | 响应回报 `used_base_url`/`key_source`/`filtered_from`/`filtered`/`conflicts`；前端顶部明说"这次用的端点 + 密钥来源"；**并且不再改写已存在条目的 `base_url`/`provider`**（只在空值时补） |
| "本地 lmstudio 部署的模型不识别" | 实测**不是应用问题**：服务器只有 `192.168.1.2/24`（路由表仅 `192.168.1.0/24`），而 LM Studio 在 `192.168.3.78:1234` → ping 100% 丢包、curl 连接超时。界面却把"连不上"呈现成"模型不存在" | 新增 `fetch_error_hint()`：连接类错误一律附人话（同网段 / Serve on Local Network / 防火墙 / 先在服务器 `curl <base_url>/models` 自检），并回报 `used_endpoint` |

### 18.3 顺带修掉：限速徽标"等完不灭"

群组实测暴露：退避 340s 早已结束、任务跑完、HTTP 已返回 200，`/api/status` 里
`rate_limit.waiting` **仍是 true**。根因：清徽标的钩子挂在 `window.run_finished`
事件上，而**群组运行、管理员对话、工具调用都不发这个事件**（owner 之前报的
"上方提示限速等待中，但是确实掉线了"同源）。

修法：`RetryPolicy` 新增 `on_success`——等待过至少一次之后一旦调用成功就回调，
`LLMProfileRegistry(on_resume_hook=…)` → `main._on_llm_resumed()` 灭徽标并发
`rate_limit.status{waiting:false, reason:"resumed"}`。这条覆盖**所有**调用路径，
不再依赖某个事件恰好被人发出。

### 18.4 基线

614 passed / 4 skipped（+13：身份/导入 8、限速恢复 5）；`audit_ui --strict` exit 0；
bundle 已重建。

---

## 19. 第十二轮：群组频道 recap 的 token 优化 + 验证按钮真调用 + 统一模型实验（2026-10-16，`0.10.22`）

owner 四条反馈：①"将群聊记录重新全发一遍会浪费很多的 token"；②"4.1 有但是无法用"；
③"统一后会非常慢，你可以试一下"；④ LM Studio 不整了。逐条落地。

### 19.1 recap 的 token 浪费：根因是**自指嵌套**（最优先）

生产实测（群组 `9174e4b248cc` 一次 3 人任务）：

| 证据 | 值 |
|---|---|
| 频道消息 | 20 条，其中 **6 条（30%）是编排提示词本身** |
| 提示词长度 | 385 → 915 → 1403 → 1910 → 2471 → **3028** 字符（逐条膨胀） |
| 嵌套深度 | 最后一条里出现 10 次同样的提示词签名 —— 提示词里有 recap、recap 又读回提示词 |
| 按旧口径模拟 | recap 每次注入 402 / 958 / 1462 / 2018 / 2579 / 3152 字符 |
| 一轮合计 | **≈10571 字符 ≈ 3523 tokens** 纯粹的重复 |

旧实现 `group_manager._channel_recap()`：每次给"最近 30 条 × 每条 400 字符"的全量，
而且把编排提示词也算成频道内容；`WindowSession.append` 又把每条提示词写进频道
（T3.1 的"工会话进频道"没有区分**输入**与**产出**）。

修法（四条）：
1. **提示词不进频道**：`WindowSession.append` 认 `session.channel_mute = {marker,left}`，
   只静音"恰好那一条带签名的编排提示词"（不劫持正常 user 输入）；recap 侧同样过滤签名。
2. **增量**：`run()` 开始时取频道最新 id 作水位，每个成员只读"本轮此前成员的产出"；
   跨轮次的上下文由一条**有界历史尾部**（预算减半）承载。
3. **按字符预算裁**（÷3 ≈ token），不是按条数：默认 3600 字符 / 尾部 1800；超出丢最旧的
   （保留最后 3 条），并给出"更早的 N 条已省略"的可行动提示。
4. **可见性**：每一步回报 `recap_chars/recap_tokens/recap_lines/recap_dropped/prompt_chars`，
   审计写 `group:run` 汇总 —— 谁烧了多少 token 不再黑盒。

### 19.2 「验证」按钮：只查"在不在列表"不够（ds4.1 实测）

`deepseek-v4.1-flash` 在 SenseNova 的 `/v1/models` 里，但这把 key 一调就是
`403 permission_denied_error: model is not available in the current token plan`（code 7）——
**列表校验显示绿灯，真跑任务才炸**。现在 `/models/verify-current?probe=1` 会再发一个
1-token 真调用（复用 `test_connection`，`max_retries=0` 快速失败），并在"在列表里但调用被拒"
时给出 warning + 原因；前端「验证」按钮走 `probe=1`，默认路径不花这次调用。

### 19.3 统一模型实验：不只是"慢"，是**级联退避**

owner 说"统一后会非常慢，你可以试一下"。实测（三个工位全部指向 `deepseek-v4-flash`，
同一把 key，干净群组，任务与混合模型那次逐字相同）：

* 运行 **9 分钟**后，第一名成员**连第一条产出都还没出来**（频道里只有那条编排提示词）；
* `/api/status` = `{waiting: true, severity: "heavy", delay: 600.0}`；
* `/var/lib/dogbuddy/retry_memory.json` = `{"": {"last_interval": 600.0, "last_severity": "heavy", "waits": 7, "successes": 6}}`
  —— 退避基准被抬到 **600 秒**并持续生效；
* 对照：混合模型那次（3 个不同 provider）**400.3s 跑完三人**，其中包含一次 340s 退避。

**结论：不要统一。** 多 provider 分散的不只是能力差异，更是限速预算；同一个 key 上串行
三个成员会把退避推高到分钟级以上。实验跑完前我停掉了客户端（服务端没有取消入口）。

顺带修掉一个由此暴露的运行风险：**群组运行没有总时间上限**（限速退避是"无限耐心"设计，
heavy 档还追加重试预算），一次运行可以挂几小时。现在每个成员的步骤用已有的
`task_timeout`（默认 1800s）由 `asyncio.wait_for` 封顶，超时如实记 `timeout: true`
并告诉用户"要放宽就调该工位的 task_timeout"，不再无限等。

### 19.4 基线

624 passed / 4 skipped（+10：recap 预算 6、验证探测 4）＋群组预算 3；`audit_ui --strict` exit 0。

---

## 20. 第十三轮：新增模型**真的**不再覆盖同名（2026-10-23，`0.10.23`）

owner 第二次报同一个问题："创建新模型还是会覆盖同名模型啊"。复现坐实：
0.10.21 只修了"同名但**不同**端点"（另存 `...@host`），**同名同端点**仍然落到
`upsert` 的更新语义上 —— 生产实测（修复前）：

```
create#1 -> 200 openai_compat___lead_tmp_dup_test  note='第一条：原始备注'
create#2 -> 200 openai_compat___lead_tmp_dup_test  note='第二条：新备注'
目录里同名条数: 1        ← 第一条被吃掉，HTTP 200，界面无任何提示
```

**修法**：
* `ModelService.create()`（新增专用入口）：同名同端点 ⇒ 抛 `ModelExistsError`
  （路由 **409** + 人话：告诉你原条目 id/端点/备注，并指路"点那一行的备注编辑"或
  "改名字/换端点另存一条"）；同名不同端点 ⇒ 仍另存。
* `POST /api/models` 改走 `create()`；空模型名等输入错误仍是 400。
* 改配置仍走 `PATCH /models/{id}`（页面「备注」按钮），语义不变；`upsert()` 作为
  低层写入者保留更新语义（`import_fetched` / `adopt_current` 依赖它）。
* 前端：**提交前**就用与后端同口径的 `endpointHostOf()` 判断会不会撞上，
  撞上直接红字提示并拦下（不再"提交了才发现"）。

基线：632 passed / 4 skipped（+5 服务层 +1 路由层）。

---

## 21. 第十四轮：目录条目身份 = **模型名 + 端点 + 密钥**（2026-10-23，`0.10.24`）

owner 第三次纠正口径："我的意思是**两个服务商一样、模型一样，但是 key 不同**，我还是不能创建两个。"

前两轮把身份定义错了：
* 0.10.21：身份 = 名 + `provider`（换个地址就覆盖）；
* 0.10.23：身份 = 名 + 端点（**同端点换 key 仍被当成同一条** → 就是这次报的问题）。

**定稿口径：身份 = 模型名 + 端点 + 密钥指纹**
| 场景 | 行为 |
|---|---|
| 同名 + 同端点 + **同一把 key** | 409（完全同身份，新增不覆盖；要改用「备注」按钮） |
| 同名 + 同端点 + **不同 key**（owner 的诉求） | **各存一条**，新条目 id `...-k<key 尾 4 位>` |
| 同名 + 不同端点 | 各存一条，id `...@<host>`；两者都不同 → `...@host-k<尾4>` |
| 条目**没写 key**（用全局）与另一把 key | 视为不同身份 → 可各存一条 |
| **导入**（`import_fetched`） | 走**弱匹配**（同名+端点，不管 key）：同步服务商列表不该因 key 不同造重复条目，也不挤掉手写备注 |

实现要点：
* `key_signature()`（后 4 位，可读，界面本来就以掩码显示）与
  `key_identity()`（sha1 前 12 位，用来判断"是不是同一把 key"，不泄露密钥）。
* 分隔符**必须路径安全**：`#` 在 URL 里会被当 fragment 截断（`PATCH /api/models/{id}` 直接 404），
  所以用 `@`（pchar 合法）与 `-k`。踩过一次：初版用 `#`，`_safe_id()` 把它替换成了 `_`。
* `adopt_current()` 按身份找，且"条目没写 key = 用全局那把 key"也算同身份，避免每次收编都造重复。
* 前端提交前按同口径拦（同名+同端点+同 key 尾才拦；换 key 放行）。

基线：`tests/test_model_create_no_overwrite.py` 9 条 + 路由 1 条；全套 642 passed / 4 skipped。

---

## 22. 第十五轮：设置页全局密钥停用，密钥归模型条目（2026-10-23，`0.10.25`）

owner："把设置页里全局 llm key 这个给禁用了，我感觉一点用都没有，只留模型页里的列表。"

**口径**：密钥归属**模型条目**（`activate()` 本来就会把条目的密钥切到运行时），
设置页不再提供全局密钥的编辑入口。

| 位置 | 变化 |
|---|---|
| 设置页 · LLM 卡片 | API Key 输入框改为 **disabled**，只读显示当前生效密钥的掩码 + 说明"密钥统一在模型管理页按条目配置"；保存时**不再读取/提交**它 |
| `PUT /api/settings` | 收到一把真密钥（非掩码）→ **400 + 人话**（"请到模型管理页把密钥配到具体条目"），不再默默写入、也不默默忽略；掩码/留空照旧放行 |
| 模型管理页 | "用全局密钥"徽标改为**黄色警告**并注明"设置页已停用"；概览新增一栏"用全局密钥（设置页已停用）：N"，一眼看出哪些条目还依赖它 |
| 条目自带密钥 | 完全不受影响：新增/编辑条目填 API Key →「设为管理员模型」连密钥一起切换（有回归钉住） |

注意：**停用的是"设置页那个框"，不是"全局密钥"这个机制** —— 运行时 `cfg.llm.api_key`
仍然存在（条目切换会写它、没有自带密钥的条目仍会用它），所以已有配置不会因为这次改动而断掉。

基线：新增 4 条回归；全套 642 passed / 4 skipped；`audit_ui --strict` exit 0。

### 22.1 补丁（`0.10.26`）：向导不能绕过停用

`0.10.25` 上线后发现一个自己造的坑：**首次设置向导**（7 步）最后一步仍然
`PUT /api/settings {llm:{…, api_key}}` —— 全局密钥停用后这条路会被 400 拒掉，
**新装用户会卡在向导最后一步**。

修法：向导保存分支改成与全局口径一致的两步 ——
① `POST /api/models` 建一条**带密钥**的条目（409 = 同身份已存在 → 列表定位那条 → `PATCH` 补密钥）；
② `POST /api/models/{id}/activate` 设为当前（密钥随之切换）。
没选模型时退回"只存兜底地址"并提示去模型管理页新增条目。
另：`endpointHost()` 提到 `ui.js`（模型页与向导共用同一口径），并加两条静态守卫测试钉住
"向导不得再往设置页塞密钥"。

---

## 23. 第十六轮：删掉设置页的「LLM 兜底配置」与「LLM 配置套」两张卡（2026-10-23，`0.10.27`）

owner："所以设置里的兜底配置和 LLM 配置套可以删了。"

**模型只有一个来源**：模型管理页的目录（密钥、地址、上下文都在条目上，`activate()` 写运行时）。
设置页从此只剩与模型无关的运维设置。

| 删除 | 说明 |
|---|---|
| `Settings.cardLLM`（LLM 兜底配置） | 连同 `#set-provider` / `#set-base-url` / 已停用的 `#set-api-key` / 高级参数（temperature、max_context_tokens、compact_threshold、request_timeout）/ 「测试兜底配置」按钮 / 三个绑定监听（高级折叠、打开模型管理、测试兜底）一并删除 |
| `Profiles.cardHTML()`（LLM 配置套） | 设置页不再渲染其编辑卡片 |

**保留**（重要）：
* `views-profiles.js` **模块保留** —— 工位/任务表单里的"配置套"下拉仍然由
  `ProfilesMod.fillSelect` 提供；后端 `/api/settings/profiles` 与 `llm_profile` 字段不动。
  只是不再有设置页那个编辑入口（实验阶段没人用配置套：所有工位 `llm_profile=""`）。
* `PUT /api/settings` 的 `llm` 段保留（限速重试卡片仍走它；向导"没选模型"时也用它存地址），
  但写全局密钥仍然 **400**（上一轮的停用规则不放松）。
* temperature / compact_threshold / max_context_tokens / request_timeout 现在只在
  **工位参数页**按工位调（每个模型条目的 `context_window` 决定 `max_context_tokens`），
  全局默认值保持不动。

基线：644 passed / 4 skipped；`audit_ui --strict` exit 0；bundle 已重建。

---

## 24. 第十七轮：长限速"不再睡在请求里" + 退避记忆按 (端点,key) 分桶（2026-10-23，`0.10.28`）

owner："600 秒是不是太长了"。生产实测（SenseNova `Retry-After: 600` / `inference exceeds
tpm/rpm limit`）暴露的不是一个参数，而是四个放大器：

| # | 旧行为 | 后果 |
|---|---|---|
| A | 单次调用内 `await sleep(600)` | HTTP 请求挂着、工位串行队列堵着、界面零进展 |
| B | heavy 档重试预算按**次数**（5+5=10 次）× 每次 600s | 单次调用最坏 **100 分钟** |
| C | 恢复是**加性 5 秒**（600→595→…） | 回到基准要约 118 次成功，实测**几乎永不恢复** |
| D | 退避记忆按 **profile** 分桶（默认全是 `""`） | 管理员被限速把 600s **传染给所有工位** |

修法：

1. **P0 长等待改"暂停 + 调度"**（`llm/retry.py`）：新增 `inline_cap`（默认 90s）与
   `wait_budget`（默认 300s，可被工位 `params.retry` 覆盖，也可在设置页「限速重试」改）。
   超过任一阈值 → 抛 `RateLimitPaused`（**不 sleep**）。定时任务会自己排到 5 分钟后重试
   （`mark_rate_limited`），交互路径立刻拿到明确答复。短等待仍在原地重试。
2. **P1 分桶 + 比例恢复 + TTL**：记忆键改成 `端点|key尾4`（`_memory_key()`）；
   恢复改成"每 2 次成功减半"（600→300→150→…→10）；记忆加 900s TTL 与 schema 版本
   （旧文件直接丢弃，避免那个 600s 又回来）。
3. **P3.1 可解释**：`rate_limit.status` 现在带 `source`（server-retry-after / aimd）、
   `retry_after`、`key_tail`、`endpoint`、`interval`、`action`（slept/paused）、`reason`
   —— 以前一个 600s 的等待**无法归因**。
4. **群组运行如实记**：成员被限速时 `step.rate_limited=true`（不再混进"失败"），
   summary 前缀 `[限速暂停 N/M 名成员]`，审计记 `rate_limited=N`。

实测收益（同一场景）：服务端要 600s 时，调用**在 1 秒内**返回"已暂停"，而不是挂 600s；
`inline_cap=90` / `wait_budget=300` 都是可配的。

基线：655 passed / 4 skipped；`audit_ui --strict` exit 0。

---

## 25. 第十八轮：`server_exec` 装错了工具箱（2026-10-23，`0.10.29`）

owner："先让管理员整理线上工作区。" 结果暴露一个真 bug（管理员自己在对话里如实报告
"我这个管理接口**没有 server_exec 工具**"，而不是权限被拒）：

| 角色 | 旧状态 | 问题 |
|---|---|---|
| 员工（worker） | `WORKER_PROGRAMMER_TOOLS` **含** `server_exec` | 它声明 `required_scope="system"`，员工作用域永远过不了作用域裁决 → 每次调用必然被 fail-closed 拒绝（实测：管理员把"整理工作区"派给 worker-1 → 先被拒 server_exec、再被边界守卫拦绝对路径，任务根本做不到） |
| 主管（supervisor） | 经 `PROJECT_TOOLS` 继承？否 —— 同样没有 | 同上（project 作用域也过不了 system） |
| 管理员 | **没有**该工具 | 唯一合法调用者反而不能用 → 宿主机级操作（清工作区、看磁盘/日志、重启服务）无人可做，只能"派给做不了的员工" |

**修法**：
1. `build_admin_tools()` 末尾装上 `ServerExecTool()`（管理员的独立注册表里），
   `ADMIN_TOOLS` / `SYSTEM_TOOL_NAMES` 同步登记（不变量测试要求三者一致）；
2. `WORKER_PROGRAMMER_TOOLS` **移除** `server_exec` —— 挂上只是"白给一个必然被拒的工具"：
   白烧 schema token（TPM 紧张时尤其亏），还会把模型引向"被拒 → 换个方式绕"的死循环；
3. 两处系统提示词同步：员工提示词不再承诺 server_exec（并说明越界会被拦、有事找管理员），
   管理员提示词明确"**宿主机的事只有你能做**，别派给员工"。

基线：656 passed / 4 skipped；`audit_ui --strict` exit 0。

### 25.1 补丁（`0.10.30`）：管理员路径**没把面板客户端传进 ToolContext**

`0.10.29` 把 `server_exec` 挂给了管理员，但管理员一调就报
`server_exec unavailable: panel client not configured` —— 它自己在对话里如实回报：
"工具存在，但 AegisServerPanel 客户端未配置"。

根因：`AdminService._run_turn()` 构造 `ToolContext` 时**只传了 db/scope/llm_factory**，
漏了 `panel=`；而工位派发路径（`WindowManager` / `GroupManager`）一直是传的。
于是"工具挂了、依赖没接" —— 与 0.10.29 是同一类装配漏洞的两半。

修法：`AdminService(panel=…)` 新增参数并存入 `self.panel`，`_run_turn` 的
ToolContext 带上它；`main.py` 用既有的 `self.panel`（`_build_panel()` 建的面板客户端）注入。
新增回归：装配层面钉住"管理员的 ToolContext 必须带 panel 且 scope 是 system"。

### 25.2 补丁（`0.10.31`）：把等待时间整体缩短（owner："太折磨了"）

| 参数 | 旧 | 新 | 理由 |
|---|---|---|---|
| `base_interval` | 10s | **5s** | 起跳更短 |
| `max_interval` | 300s | **120s** | AIMD 封顶，别一路涨到 5 分钟 |
| `inline_cap`（在线等待上限） | 90s | **20s** | 超过 20 秒就暂停重排，不让人盯着转圈 |
| `wait_budget`（单次等待预算） | 300s | **60s** | 一次调用最多原地等 1 分钟 |
| 限速暂停后的重排间隔（`mark_rate_limited`） | 5 分钟 | **60 秒** | v0.10.28 之后"长等待改暂停"，那 5 分钟就成了新的等待成本 |

记忆量级也会被 `max_interval` 夹住（240s 的记忆回来是 120s），避免历史惩罚把等待又拉长。
设置页「限速重试」卡片可以直接改这几项。

---

## 26. 第十九轮：限速暂停后**人工派单没人叫醒**（2026-10-23，`0.10.32`）

owner："他好像卡住了。" 生产事实：

```
14:03:10  worker-1  [限速暂停] 服务端要求等待 600 秒（heavy 档）；本轮暂停，不是失败，
                    稍后会自动重试。        ← 这句话对人工派单是**假的**
14:03 → 14:34  worker-1 一直 idle，没有任何后续动作
```

**根因**：v0.10.28 把长限速从"睡 600s"改成"立刻暂停"，但**只有定时任务有调度器重排**
（`mark_rate_limited` 会把 `next_run_at` 排到 60s 后）。`dispatch_manual` 没有调度器
—— 被暂停后就没人叫醒它。改动本身是对的（不再占着调用栈），只是**少了一半**：
"暂停"必须配"自动续跑"。

**修法**：
1. `WindowManager.dispatch_manual()` 记住最后一次人工派单（prompt + 续跑次数）；
2. 新增 `requeue_after_rate_limit(window_id, delay=60)`：排一个 60s 后的任务再次派单，
   审计记 `window:requeue_rate_limited`；次数用尽（`RATE_LIMIT_REQUEUE_MAX=15`）→
   记 `window:requeue_giveup` 并**明确放弃**，提示"换模型/换 key，或稍后手动重发"；
3. `main._on_run_finished()`：`status == "rate_limited" and manual` 时调用它，
   并 `admin.notify_user()` 如实告诉用户"已自动续跑第 N 次 / 已停止自动续跑"；
4. 群组运行仍按原样（成员被限速如实标 `rate_limited`，由用户决定是否重跑）。

基线：662 passed / 4 skipped；`audit_ui --strict` exit 0。

---

## 27. 第二十轮：组长 → 组员"派活"（子代理）（2026-10-23，`0.10.33`）

owner 实测："**组长没给组员派活**，按理说组长可以让组员成为他的子代理进行工作。"

查证成立，是**两个缺口叠加**：

| 缺口 | 事实 |
|---|---|
| 没有工具 | 员工工具箱里**没有任何"派活给别的工位"的工具**。`explore_subagent` 只是进程内只读研究小助手，不是组员工位；`supervisor_command` 是管理员→主管；`dispatch` 只有控制台/调度器能调 |
| 排班错了 | 群组运行 `order = 其他成员 + [组长]` —— 组长被排在**最后**，那一轮只能"汇总"，根本没有机会分工 |

**修法**：

1. 新工具 **`member_dispatch`**（`tools/member_ops.py`）：组长把任务派给组员，
   `wait=true` 等结果并拿回摘要（组员就是子代理），`wait=false` 只排队。
   安全口径全部在工具内部 **fail-closed** 裁决：必须在群组运行里（`ctx.extra["group_id"]`）
   + 必须是组长（`is_lead`）+ 目标必须是**本群组**成员 + 不能给自己派活。
   *为什么不用 `required_scope`：员工作用域是 none，声明作用域会把组长自己也挡在门外
   （这正是 0.10.29/0.10.30 那两处装配漏洞的同一类陷阱）。*
2. **群组运行改成"组长开场编排 → 组员执行 → 组长收尾汇总"**：
   组长先拆任务并用 `member_dispatch` 派活；**被派过活的成员不再跑接力轮**
   （`phase="skipped"`，避免"派一次 + 接力一次"做两遍）；单人组仍只跑一轮（T7.6 抓到）。
3. 组长派活标 `coordinated=True`：`window.run_finished` 里 `manual=False`，
   免得**限速自动续跑**（0.10.32）和组长的等待变成两次执行。
4. `ToolContext.extra` 在群组运行里带上 `group_id / is_lead / group_lead_id /
   dispatched_windows`（工具靠它裁决；集成测试专门钉住这条装配，防止"单测全绿、功能是死的"）。

基线：670 passed / 4 skipped；`audit_ui --strict` exit 0。

---

## 28. 第二十一轮：让"跑着的活"看得见（2026-10-23，`0.10.34` / `0.10.35`）

owner 连问两句："**你在哪跑呢，我咋没看见**"、"我能看到项目，但前端根本没显示工位被挂在"。
都是可见性问题，而且都踩在同一个根上：**状态的真相在 DB 里，界面上没有出口**。

### 28.1 `0.10.34` 群组运行不可见

事实：群组运行由 API/脚本触发时，控制台**没有任何地方**显示"运行中" ——
工位状态一直是 `idle`（群组运行不走队列，没人碰状态），群组页只有"点按钮的人"
能看到按钮转圈。owner 因此以为任务卡住了（其实是 worker-2 正在写 `styles/paper.*`）。

修法：`GroupManager.run` 每步开始把成员状态翻成 `running`、结束（含超时/异常）翻回 `idle`，
并补 `group:run_start` 审计（进行中的运行以前在审计里查不到）。

### 28.2 `0.10.35` 项目页不显示"谁挂在这个项目上"

事实：工位有**两条**挂载路径 ——
① 直接 `window.project_id`；② **通过群组**（群组挂项目 → 成员在项目共享工作区里干活）。
`_dto()` 只统计 ①，于是"群组挂项目"时项目页 `windows: []`、`window_count: 0`、
显示"还没有工位挂载"，而实际上 3 个工位正在这个项目里跑。

修法：DTO 新增 `group_members[]`（含 `via/group_id/group_name/group_role`）与
`direct_window_count` / `group_window_count`；项目页用蓝色 chip 画出"通过群组"的工位
（组长/组员 + 群组名），"工位 N 个（直接 x · 群组 y）"；迭代弹窗的"参与工位"也算上群组成员。

基线：672 passed / 4 skipped；`audit_ui --strict` exit 0。

---

## 29. 第二十二轮：组长派活的两处**逻辑漏洞**（2026-10-23，`0.10.36`）

逻辑复核（方案文档《附：逻辑复核 v2》W6）发现 `0.10.33` 的派活**会产出错误结论**：

| 漏洞 | 事实 | 后果 |
|---|---|---|
| ① 汇总提前 | `MemberDispatchTool` 无论 `wait` 真假都把自己记进 `dispatched_windows`，接力轮据此**跳过**该成员；随后收尾轮立刻开跑 | `wait=false` 时组员**还没开工**，组长已经"汇总"——结论必然错；且步骤记成 `ok=True` 等于**假装完成** |
| ② 缺失无人补 | 组员被限速暂停时，coordinated 派单**不计 manual**（防重复执行是我特意加的）→ 没有调度器、也没有自动续跑 | 组员那部分活**永久缺失**，而 run 仍显示正常结束 |

修法（都不问 LLM，纯系统行为）：

1. `WindowManager.dispatch_pending()`：`wait=false` 也返回**可 await 的句柄**（"不阻塞这一轮"≠"等不到"）；
2. 派单台账 `delegated[]` + 未决句柄 `pending_runs[]` 由 GroupManager 持有并塞进 `ctx.extra`（**同一批 list 对象**贯穿各步 —— 少了这一步工具写的是自己的临时 list，实测就是这么漏的）；
3. 收尾轮之前 `_settle_delegated()`：先 `join` 未决句柄（`shield`，等超时**不取消**组员的活），
   再对 `rate_limited` 的条目**按退避重试这一步**（60→120→240s，最多 3 次，总预算 900s）；
4. 汇总轮拿到**权威状态**提示词（"完成/限速重试 N 次/超时/失败"），而不是凭频道碎片猜；
5. 步骤记录：`phase="delegated"`，`ok` 由 settle 后的真实状态决定（等不齐 = `timeout`，绝不假装完成）。

## 30. 第二十三轮：员工调工具**要刷新才显示**（2026-10-23，`0.10.36`）

owner 实测："**员工调用工具的时候，并没显示，得刷新一下才行**。"

根因：`WindowSession.append()` **只写库、不广播**；后端唯一的实时通道是
`window.stream`（助手**文本增量**）。于是 `tool`（工具调用）与 `system`
（`[限速暂停]`/`[越权拦截]`…）消息**从来不推**，界面只能刷新后重拉 `/messages`。

修法：

* `WindowSession` 增 `on_message` 回调（`append()` 末尾触发，异常一律吞掉——推送绝不能写坏会话）；
* `WindowManager._boot` 与 `AdminService.session_for` 把它接到事件总线：新事件
  **`window.message`**，载荷与 `/messages` 的 DTO **同形状**（`id/role/content/created_at/
  tokens/tool_name/tool_call_id/group_id/meta`），前端可以**直接塞进列表**；
* 前端 `views-main.js` 订阅 `window.message` → 只在"当前打开的窗口"上插列表（按 id 去重），
  保持"用户在看历史时不打断滚动"，助手正文落库时收掉半截流式气泡。

基线：680 passed / 4 skipped；`audit_ui --strict` exit 0。

---

## 31. 第二十四轮：P0「运行可见性与可控性」最小可用（2026-10-23，`0.10.37`）

按《方案-长任务可见性与可控性-2026-10-23.md》的**修订版 P0**（owner："简单开修"）落地。
逻辑复核发现的两条主链路（W1/W2/W3）一次补齐。

### 31.1 运行台账（schema 12 → 13）

新表 `runs` + `RunRegistry`（`services/run_registry.py`）：
`start / update / note_pause / finish / cancel / active / recent / get / summary`，
状态机 `queued → running → (paused) → done|failed|cancelled|timeout|interrupted`，
父子关系 `parent_run_id`（群组 → 成员步骤 → 组长派给组员的活），
每次变化发 `run.started/updated/finished` 事件（前端只订阅这三种）。

**启动清理**：`mark_orphans_interrupted()` 把上个进程遗留的 running/paused 标成
`interrupted` —— 今天为部署重启过 3 次，没有这一步，界面会永远挂着"运行中"的僵尸行。

### 31.2 取消（以前**完全没有入口**）

`TaskQueue`：每项跑在**自己的任务**里（`_current_handle`）+ `drop()` + `cancel_current()`；
队列循环捕获 `CancelledError` 时明确区分"这一项被取消"与"队列被关停"——
以前 runner 直接 inline 在循环任务里，取消它就等于把整个窗口队列杀掉。
`WindowManager.cancel_run()`：排队中 → 从队列拿掉；运行中 → 打断那一项；
`RunRegistry.cancel(cascade=True)` 级联取消子运行。**不删产物、不算失败**。

### 31.3 管理员终于有了运行入口（W1/W2/W3）

新增工具：`group_run`（跑群组任务并等结果）、`window_dispatch`（派给单个工位，后台）、
`run_list`、`run_status`、`run_cancel`。以前管理员**没有任何"启动运行"的工具**，
只能靠 `task_create` + `task_run_now` 绕（实测：整理工作区因此变成了"一个定时任务"）；
`progress_report` 也读不到群组运行 —— 群组跑着时问"进度怎么样"会答**"没有任务在跑"**，
现在它读运行台账（`## 正在跑（runs）` + `live_runs`）。

### 31.4 API + 前端指示器

`GET /api/runs?active=1`、`GET /api/runs/{id}`（含子运行）、`POST /api/runs/{id}/cancel`、
`POST /api/runs/{id}/retry`；`GET /api/status` 增加 `active_runs` / `run_summary`。
前端 `views-runs.js`：顶栏常驻「▶ N 个任务在跑（M 个限速暂停）」→ 抽屉列出
工位/群组 · 类型 · 阶段 · 状态 · 已跑多久 · 限速暂停次数，每行可**取消**；
SSE `run.*` 实时更新，断线时 15s 轮询兜底。

基线：688 passed / 4 skipped（新增 `tests/test_run_registry.py` 8 例）；`audit_ui --strict` exit 0。

---

## 32. 第二十五轮：缓存根因 / 终态诚实化 / 探测补强 / D1（2026-10-17，`0.10.38`）

起因是 owner 两条实测反馈："群组就相当于别人给员工发消息吧？"（确认机制口径）和
"LLM 有配额，就是慢，先优化"——顺着 10-17 的群组迭代实验（4/4 步被限速暂停、
零产出、白烧 52k tokens）把 token 去向照出来，逐条修。

### 32.1 缓存命中低的根因：滑动窗口打碎前缀（不是调用链写错，是结构问题）

对照实验（同 prompt 连发两次，稳定复现）：worker-1（95 条消息）缓存
**4096/25490 = 13.8%**；worker-3（56 条）**12544/316 = 97.5%**。根因：
`ContextBuilder.build()` 只取 `recent(60)`，会话一超过 60 条，每轮请求的窗口
就向前滑一条 → **消息列表头部位移 → 提供商前缀匹配只剩系统提示词那段**。
而压缩的触发条件是 token 阈值（0.8 × `max_context_tokens`），工位上限
1,048,576 → 阈值 84 万，worker-1 才 2.9 万，**压缩永远不可能触发**。

修法（`windows/compactor.py`）：新增**消息数触发维度**（`max_messages=48`，
与 token 阈值并列）。在 60 之前压缩（保留 12 条），窗口再也不滑动 → 前缀稳定 →
缓存恢复，上下文也封顶。三条回归：大 token 预算下计数维度必须触发、短会话不滥压、
持续追加时消息数峰值不超过触发线（窗口永不滑动）。

### 32.2 run 终态诚实化：`partial`（D-one：完成度不再藏在摘要里）

10-17 实验的教训：4/4 名成员全被限速暂停、零产出的群组运行，台账写的是
`done`——上级探测被误导，真相躲在 summary 的一行字里。现在：
`runs` 台账新增终态 **`partial`**；群组运行收尾按步骤完成度选终态
（全步 ok → `done`；有 ok 有未 ok → `partial`；一步都没成 → `failed`），
summary 前缀 `[完成 X/N 步]`，HTTP 响应带 `status/completed_steps/total_steps`。

### 32.3 探测补强：`window_status` 带最近运行 + `progress_report` 带 manual/group 台账

owner 问"上级探测员工是否完成任务的机制呢"——查完发现两处缺口：
`window_status` 只有一个 `last_output`（最近一次运行的摘要，连派三个任务时
前两个被覆盖）；`progress_report` 的 "Recent runs" 只是 cron 的 job_runs，
手动派的活和群组接力在另一本账里。现在前者附该窗口最近 3 次运行
（状态+摘要），后者新增 `## Recent runs (manual/group)` 段。

### 32.4 员工聊天页群组徽标

owner："是否可以显示在员工聊天记录里"——查证：群组消息**本来就在**成员自己的
消息列表里（群频道与成员会话是同一批消息的两份投影），缺的只是 DTO 不带
`group_id`、前端无法标记。现在 `recent_messages` 暴露 `group_id`，
`renderMsg`/`renderToolGroup` 给群组协作消息渲染「群组」徽标。

### 32.5 D1：循环体豁免过宽（Lead 验收报告 §3 的缺陷，本轮修掉）

0.10.20 为收敛误拦，把循环/条件体里的**整个动态类**都降级成"放行+记录"——
验收实测那是通用后门：`for i in 1; do sh -c 'cat /etc/passwd'; done`、
`eval`、`$VAR` 包一层 for 全放行，与模块文档"仍一律拒绝"自相矛盾。
现在动态判定**不分循环体内外**；只有他语言内联代码（python/perl/node/ruby/php
`-c`/`-e`）在任何位置降级为记录（它的内容本就不可分析，且 .py 文件执行同样放行）。
代价（知情决策）：圆桌里那条 `for c in …; do curl "…$c"; done` 探测循环会被拒
（单行错误码，同码同轮只详述一次）；工人可展开循环或申请 elevated。

基线：**701 passed / 4 skipped**（新增 15 条：压缩计数触发 3 / 终态 3 / 探测 5 /
D1 回归与调整 4）；`audit_ui --strict` exit 0；bundle 已重建。

---

## 33. 第二十六轮：能力栏空白 / 并发写保护 / 工作区跳转 / 目录打包下载（2026-10-18，`0.10.39`）

owner 五条反馈逐条落地（第 2 条「研究 dsh 多 agent 模式」因本机到 GitHub 的
网络不通被挂起，待 owner 提供文档）。

### 33.1 能力栏前端是空的：`api.js` 漏了 `capabilities()` 方法

后端一直是好的（`GET /api/capabilities` 返回 73 个工具 + 3 角色，生产实测过），
但前端 `api.js` 里**整好漏定义** `capabilities()`——`views-capabilities.js` 调
`A.capabilities()` 时同步抛 TypeError，`.catch` 接不住（throw 发生在 `.then`
挂上之前），路由也没包 try，页面整个空白。补方法 + 一条端到端接线回归
（API 方法存在 / 视图调用 / bundle 里有视图）；顺手全量扫描了一遍
`views-*.js` 的 `A.*` 调用 vs `api.js` 定义，无其他漏网。

### 33.2 并发写保护（owner：「有没有防止同时写入的机制」）

查明：**单工位串行队列 + cron 进程锁有，但跨工位对同一文件的写入没有任何保护**——
群组共享项目根后，`member_dispatch(wait=false)` 派活导致组长/组员并发写同一批文件。
两层机制（`tools/file_guard.py`，只覆盖 file 工具）：
1. **按路径的 asyncio 锁**（`write_guard`）：write_file/edit_file 的读-改-写全程持锁，
   同路径跨工位串行，杜绝交错写。按「事件循环 × 路径」分桶（WeakKeyDictionary），
   测试各自循环互不污染，生产单循环真正互斥。
2. **乐观并发**（`expect_sha`）：read_file 返回内容 sha；write_file/edit_file 可传
   `expect_sha`，不符即拒并说明"已被其他工位修改，请重新 read"——锁只能防"同时"，
   防丢失更新只能靠这个。不传时期望行为不变（opt-in，不破坏旧调用方）。

已知边界（知情决策）：`shell` 是任意命令执行，锁它必输（同 shell_guard 教训），
shell 写入的冲突由 checkpoint 快照兜底 + 组长派活时指定不同文件规避。

### 33.3 工作区跳转入口（owner：「挨个翻文件夹找成果太麻烦了」）

- 工位详情页新增「工作区」按钮 → 文件管理器直接落在该工位的 effective workspace；
- 群组详情页新增「打开共享工作区」（有挂项目时）→ 落在项目根；成员行新增文件夹
  图标 → 落在该成员自己的工作区（`GroupManager.members()` 因此带上 `workspace_path`）；
- 项目页新增「打开工作区」/「打包下载」；
- 文件管理器新增 `workspace` 状态（所有 `A.files.*` 调用透传），面包屑前显示
  当前工作区指示条——跳进来后一眼看到"在哪个工作区里翻"。

### 33.4 目录打包下载（owner：「项目文件夹目前不能打包一起下载」）

`GET /api/files/zip?path=&workspace=` → tar.gz 流（`FileService.zip_dir` +
`BackgroundTasks` 发完删临时文件）。排除 `.git`/`.venv`/`__pycache__`/`node_modules`
（与 list/tree 可见性口径一致）。前端：工具条「打包下载」+ 目录行的下载图标 +
项目页「打包下载」按钮。

基线：**714 passed / 4 skipped**（新增 13 条：能力接线 1 / 文件守卫 9 / 打包与跳转 3）；
`audit_ui --strict` exit 0；bundle 已重建；五条守卫变异全部仍被抓住。

---

## 34. 第二十七轮：异常停下后"唤醒未完成的任务"（2026-10-20，`0.10.40`）

owner：「要确保因为异常导致的循环停止后，管理员能够唤醒未完成的任务。」
复核发现四个硬缺口，逐条补：

| # | 缺口（实测/读码确认） | 修法 |
|---|---|---|
| 1 | **retry 从内存取 prompt**：`/api/runs/{id}/retry` 读 `windows._manual_last`——进程重启后清空，直接 400「请重新派单」。而"异常导致循环停止"最常见的场景恰恰是崩溃/重启 | **schema 14**：`runs.prompt` 落库（manual / group / coordinated 三处入口都写）。重启后照样能取回任务原文 |
| 2 | **管理员没有重试工具**（只有 run_list/run_status/run_cancel），对话里"把失败的活重跑"做不到 | 新工具 `run_retry`（登记 ADMIN_TOOLS + SYSTEM_TOOL_NAMES，仅管理员） |
| 3 | **群组运行完全没有重试路径** | 共享实现 `services/run_retry.py`：按 kind 分派——定时任务→`jobs.run_now`；群组→后台 `groups.run`（不阻塞管理员回合）；工位→`dispatch_manual` |
| 4 | **撞迭代上限被记成 done**——owner 以为活干完了（验收报告也点过"中断 vs 没进展不可区分"） | 台账终态抽出 `_run_terminal()`：`max_iterations → partial`（摘要前缀「撞迭代上限·未完成，可 run_retry 续跑」+ error_code）；timeout 如实记 timeout |

**语义**：唤醒 = **先停掉卡住的那次，再用原文重来一次**（活着的运行先 cancel，
不是叠一个新的）；0.10.40 之前的老运行没有原文 → 诚实拒绝并让 owner 重新派单
（不猜任务内容）。

配套：启动时 `mark_orphans_interrupted()` 的条数会**主动通知 owner**（"上次退出
时有 N 个运行被中断……run_retry 可唤醒"）；运行抽屉新增「最近结束（可唤醒）」
段，failed/interrupted/timeout/partial/cancelled/paused 行带「重试」按钮。

基线：**725 passed / 4 skipped**（新增 11 条：prompt 落库/重启后可重试/老数据拒绝/
活着的先取消/群组后台/定时任务/工具登记/终态映射）；`audit_ui --strict` exit 0；
五条守卫变异全部仍被抓住；schema 13 → 14。

---

## 35. 第二十八轮：上线后复查——6 个真 bug（2026-10-20 晚，`0.10.41`）

owner："再检查有什么bug"。对自己刚交付的两个批次做一次系统复查，**查出 6 个真问题**，
其中两个会造成实际损失（写错工作区、任务双跑）：

| # | bug | 后果 | 修法 |
|---|---|---|---|
| 1 | **跳转工作区后写操作打向默认根目录** — 0.10.39 只给读路径（list/tree/read/download/zip/image）加了 `workspace`；`upload/mkdir/rename/delete/write` 的 api.js 签名与 `/files/upload` 端点**都不认** workspace，调用点也一个都没传 | 在项目工作区里改文件 → **静默写到默认根目录的同名路径**（用户以为改了，实际没改） | api.js 五个写方法 + `/files/upload` 端点（Form 字段）都接受 workspace；filemanager 全部调用点透传；**换工作区时重置相对路径**（以前会停在上个工作区的同名子目录） |
| 2 | **限速续跑定时器不认取消** — `requeue_after_rate_limit` 的 `_later()` 无条件 `dispatch(prompt)`，且不带 run_id | 管理员取消/唤醒后 60 秒，同一任务**再跑一遍**（双烧 token、可能并发写同一批文件）；续跑的执行无台账，旧 run 永远停在 `paused`（顶栏一直显示限速暂停） | 开火前查原 run 是否已取消/结束（`window:requeue_skipped` 留痕）；续跑带原 run_id 并把台账拉回 running |
| 3 | `window_status` 的"最近运行"用 `recent(30)` 再筛 → 忙碌时该工位的记录被其他工位挤出前 30 条 | 探测假阴性（"没有最近运行"） | 新增 `RunRegistry.recent_for_window()` 按工位直接查 |
| 4 | `Run.as_dict()` 带**全文** prompt | `/api/runs`（50 条）与每个 SSE `run.*` 事件都扛整段任务文本，前端 15 秒轮询一次 | DTO 截断 500 字（DB 存全文供 run_retry） |
| 5 | `U.toast('ok', ...)` | `toast-ok` 没有样式/图标（一直是未样式化的灰条） | 改 `success` |
| 6 | 打包下载**无体积上限** | 一次误点就能把盒子磁盘写满（临时包与源数据同盘） | `MAX_ZIP_BYTES=1.5GB`，超限 400 + 明确提示"改打子目录" |

顺带：群组重试的后台任务补异常留痕（否则只在进程退出时一行"Task exception was
never retrieved"）；工作区指示条加 ✕ 退出（以前跳进去没有回默认根的入口）；
运行抽屉"最近结束"段与 SSE 同步、并排除仍在跑的（避免同一运行出现两次）。

基线：**734 passed / 4 skipped**（新增 9 条：续跑守卫 4 / DTO 截断与按工位查 2 /
上传认 workspace 与打包上限 2 / 写操作透传 1）；`audit_ui --strict` exit 0。

---

## 36. 第二十九轮：三员工流水线实测 —— 假 partial（2026-10-20 夜，`0.10.42`）

owner 要求清空聊天记录后做一次 3 员工群组测试：**方向（组长）/ 程序员 / 审查**，
流程 = 组长定方向派活 → 程序员实现 → 审查 PASS/FAIL → 不过打回重修 → 过了组长提
新需求 → 循环，直到项目完成（前端模板）。

**实测结果（生产真跑，68 分钟）**：两轮迭代全部走通 ——

| 轮 | 方向 | 实现 | 审查 |
|---|---|---|---|
| 1 | 新增根目录总览页 `index.html` + `styles/index.css`（修复 5 套模板 `../index.html` 死链） | 程序员 | **PASS** 一次通过 |
| 2 | 新增第 6 套风格 **Neo-Brutalism**（粗黑边框/硬阴影/高饱和）+ 接入总览页 | 程序员 | **FAIL**（对比度 3.68:1、`.switch-line` 特异性冲突）→ 打回修复 → **PASS** |

产物 4 个（`index.html` 5187B / `styles/index.css` 6866B / `styles/neobrutalism.html`
2636B / `.css` 7401B），频道 58 条消息，recap 共 1770 tokens。

**发现并修掉的 bug（假 partial）**：台账终态报 `partial`（完成 3/4 步），但四个
产物齐全、审查通过——**活干完了却说没干完**（与 0.10.38 修的"没干完却报 done"
是同一枚硬币的反面）。根因：组长把全流程都做在自己的 plan 步里，跑了 68 分钟，
而 `GroupManager` 给每步的等待预算是 `task_timeout`（默认 1800s）→ 30 分钟处判
"超时"，但该工位的执行**并没有停**，后台继续跑完了。

修法（`_reconcile_timed_out_steps`）：收尾前用 `runs` 台账对账——对每个超时步，
找该工位在**本步开始之后**启动且 `done` 的运行，找到就补回 `ok` 并标注
「超时后于后台完成」。runs 是权威源，"等得住多久"不是。审计记
`group:step_reconciled`。

顺带结论：**组长在一个回合里编排全流程会撞 30 分钟步预算**——这种"大包干"提示词
要么把 `task_timeout` 调到比预期总时长更长，要么让组长只做分工、把细节留给接力轮。

基线：**738 passed / 4 skipped**（新增 4 条对账回归：补回 ok / 更早的 done 不算 /
只认 done / 无台账时不动）；`audit_ui --strict` exit 0。

---

## 37. 第三十轮：owner 自查的 6 个界面/记账问题（2026-10-20 深夜，`0.10.43`）

owner 在真机上自查出 6 条，逐条定位并修（第 3 条"多工具/视觉"见文末，方案待定）：

### 37.1 群组里显示了整段页面代码，也在烧 token（真浪费）

**实测**：一条三员工流水线的群频道 58 条消息里 **33 条是 `role=tool`**，内容是
`read_file` 返回的整份 HTML/CSS（最大 4.7KB）。两个后果：① 群组页被人眼看成
"整段源码刷屏"；② recap 从频道读消息 → **每个后续步骤的提示词都被工具输出占满**
（3600 字符预算吃光，真正的成员产出反被挤掉）。

修法：`WindowSession.append` 里 **工具消息与空 content 的 assistant（工具调用载体）
不进共享频道**；`_channel_recap` 再滤一次历史遗留的 `role=tool`；群组页渲染也滤掉。
（assistant 带文字的照常进——那是发言。）

### 37.2 派活显示成"我"，其实是组长

派单链路（`dispatch` / `dispatch_pending` / `dispatch_and_wait` / `dispatch_manual`）
新增 `sender`，落进 `TaskItem.meta` → `ctx.extra["sender"]` → user 消息 meta →
DTO 暴露 `sender`；前端 `renderMsg` 用 sender 当头像字并加一行「方向 派发」。
`member_dispatch`（组长派活）传组长自己的名字；群组步骤提示词标「群组·模板流水线」。

### 37.3 缓存命中：改为**平均**，本轮命中放气泡下小字

以前用量条只显示**最后一次**调用（经常恰好是 0%，误导）。现在：每轮 LLM 调用的
`cache_hit/cache_miss` 记进 assistant 消息 meta（`_cache_ints` 兼容 DeepSeek 顶层与
OpenAI 嵌套两种形状）→ `db.cache_totals()` 求和 → `/usage` 返回
`cache_avg_hit_tokens/cache_avg_miss_tokens/cache_avg_ratio` → 用量条显示「平均缓存命中
x%（hit/total）」；单条气泡下显示「缓存 x%」。

### 37.4 空白气泡

工具调用轮的 assistant 消息 `content` 是空的、只有 `tool_calls`，以前照样渲染成空壳。
`renderMessages` 跳过空 assistant（工具本身已在下面分组渲染）。

### 37.5 日志审计：筛选不管用 + 只显示 id

根因：`/logs/audit` **只接受 `limit`**（前端只能拉 200 条在浏览器里过滤，更早的
永远筛不到）；且审计的 `actor` 从来只有 `worker`/`system`/`web`/`admin:*`——
**没有工位维度**，工位只出现在 detail 里。

修法：后端支持 `q` / `action` / `window` 三个筛选（默认拉 1000 条）+ 返回
`actor_label`（按 detail 里的窗口 id 反查工位名；`system→系统`、`admin→管理员`）；
前端审计表显示工位名（原始 actor 放 tooltip），工位筛选同时作用于审计与运行记录。

### 37.6 员工工具/视觉（第 3 条，方案待 owner 拍板）

实测环境：盒子有 **firefox**（可 `--headless --screenshot`），**没有** playwright /
selenium / PIL；CJK 字体 3 个。两条路可选：
① **截图工具**：`screenshot_page` 用 headless firefox 渲染工作区 HTML → PNG，
人眼可看、审查员可产出视觉产物——但当前模型（u2-flash）**不吃图片**，
要让模型"看图"还得接多模态（provider 层加 image parts + 换视觉模型）；
② **静态视觉检查**：`contrast_check`（WCAG 对比度，纯 Python，正好覆盖这轮审查员
手工算的 3.68:1）+ `html_lint`（标签/属性/溢出启发式）——不需要模型有眼睛，
投入产出比最高。

基线：**747 passed / 4 skipped**（新增 9 条：频道/recap 3、sender 2、缓存 3、审计 2
含前端接线）；`audit_ui --strict` exit 0；bundle 已重建。

---

## 38. 第三十一轮：群组定时任务（2026-10-20 深夜，`0.10.44`）

owner：「部署一下，然后继续让其完成前端模板任务。每隔 1 小时就触发一次。」

**缺口**：cron 任务只能指向**单个工位**——「方向/程序员/审查」这条流水线没有定时
入口（只能在对话里手动 `group_run`），所以"每小时自动跑一遍"做不到。

修法（schema 14 → 15）：
- `jobs.group_id` 列 + `Job.group_id`；`JobStore.create(..., group_id=)`；
  `JobManager.create`、`POST /api/jobs`（可只给 `group_id`，window_id 默认取组长）。
- `main._run_job`：`group_id` 非空 → `groups.run(gid, job.prompt)`，终态映射：
  `done`/`partial` → `ok`（partial 记 failed 会被调度器"连败 3 次自动停"，
  而 partial 实际是大部分干完了，摘要里已带「完成 X/N 步」）；
  只被限速 → `rate_limited`（暂停，不算失败）；其余 → `failed`；群组崩了也不炸调度。
- 管理工具 `task_create` 新增 `group` 参数（群组名或 id），可一句话让管理员
  把流水线挂上小时级定时。

基线：新增 5 条测试（group_id 落库/`every 1 hour` 解析/终态映射 done+partial→ok/
rate_limited 与 failed/群组崩溃不炸调度）；定向回归 34 passed。

---

## 39. 第三十二轮：验收后的 4 个问题（2026-10-21 凌晨，`0.10.46`）

owner 验收基本通过后报了 4 条，逐条定位：

| # | 现象 | 根因（读码 + 生产数据确认） | 修法 |
|---|---|---|---|
| 1 | 流式输出不即时 / 大延迟 | **群组路径根本没传 `on_delta`**：单工位有打字机效果，`GroupManager` 里 `loop.run(step_prompt, ctx)` 却漏了这个参数 → 一整步（几分钟）零输出，只能等整段落库。日志里 46 次 `stream failed mid-flight` 是 10-17/18 的 429 历史，不是现在 | 群组每步传 `on_delta` → `window.stream`（带 `group_id`/`window_name`）；**群组页新增实时直播条**（成员名 + 末尾 160 字，SSE 驱动） |
| 2 | 群组消息一进入要显示最新 | `renderChannel` 渲染完没滚到底 | 首次渲染/原本在底部 → 贴底；**用户正在翻历史时不被 30s 刷新拽走**（按 `scrollHeight - scrollTop - clientHeight` 判断） |
| 3 | 立即执行点了没反应 | 0.10.45 只是"拒绝"（怕误单派给组长），前端又永远弹"已触发执行" —— 两头都不对 | 新增 `JobManager.run_now_async`：群组任务**后台起整条流水线**（`asyncio.create_task(groups.run)`），普通任务照旧；路由改 async 返回 `{ok, mode, note}`，前端按真实结果提示 |
| 4 | 缓存命中率偏低 | 生产数据：同一工位 **90% 与 0% 交替**（平均 34%）。根因：压缩只在 **run 结束后**跑一次，而工具密集的运行里消息数会从 48 冲到 60+ → `recent(60)` 窗口**中途滑动** → 请求头部位移 → 前缀匹配不上 | `build_context` 之前（第 2 轮起）也调 `maybe_compact`：窗口不再跨过 60，前缀稳定。单轮运行不多付压缩成本 |

基线：**756 passed / 4 skipped**（新增 3 条运行中压缩回归 + 群组任务立即执行回归）；
`audit_ui --strict` exit 0；bundle 已重建。

---

## 40. 第三十三轮：管理员对话页的两条"假象"（2026-10-21 晚，`0.10.47`）

owner 报："管理员页面的流式输出还是不会自己刷新，得手动刷新；而且从前端看，管理员会发出莫名的空白气泡。"

**先证伪再改**（真浏览器 + 生产 SSE 实测，不是读码猜）：

| 观测 | 结果 | 结论 |
|---|---|---|
| `curl /api/events` + POST `/api/admin/chat` | 一次长回答收到 **54 帧 `admin.stream`**，4 秒内流完 | 后端流式没问题 |
| Playwright 打开生产控制台发消息 | 首帧 `+7399ms`、末帧 `+10189ms`，`#chat-log` 有 **20 次 DOM 变更** | 增量**是**实时渲染的，"不刷新"是观感 |
| 同上，POST 返回后再看 DOM | `#chat-stream-bubble` **一直存在**，内容 `管理员 / 正在输入… / 换肤。`（13 字） | **这才是"莫名的气泡"** |
| 生产库 `messages`（`admin:default`） | 有 4 条 assistant 消息 `content = "  "`（工具调用轮） | **这才是"空白气泡"** |

两条根因：

1. **尾巴帧把气泡重建出来，且无人收**。服务端 `_run_turn` 的 `finally` 里补发最后一帧，
   它常在本轮 POST 响应之后才到浏览器；而前端 `onStream` **自己**把 `stream.active = true`
   置起来了 → 于是收尾后又被建出一个"正在输入…"气泡，只含最后几个字（若尾巴是空白就是纯空壳），
   再没有第二次 render 去清它。**修法**：`onStream` 只认"本轮发送中"（`if (!stream.active) return;`），
   收尾统一走幂等的 `finishStreamTurn()`（成功/失败两条路径都调，顺手清计时器）。

2. **纯空白的历史消息被渲染成空气泡**。工位视图 0.10.43 已按 `content.trim()` 过滤，
   对话页当时漏了（`bubble()` 照旧渲染）。**修法**：`visibleMessages()` 统一过滤（非 user 且 trim 为空 → 不渲染）。

顺带（都在这条链上）：首帧实测要等 **7–90 秒**（模型先想再吐字），期间页面只有"思考中…"
——这就是人以为卡死、手动刷新的原因。新增等待计时气泡（`等待模型响应… Ns`，每秒一跳），
字一到就撤；`UI.relTime` 的"刚刚前"错字一并修掉（`刚刚` 不再缀前后）。

基线：**759 passed / 4 skipped**（新增 3 条：尾巴帧不许重建气泡 / 空白消息不渲染 / 等待计时可见）；
`audit_ui` exit 0（`.stream-wait` 仅 JS 选择器引用，样式复用 `.hint`）；bundle 与指纹已重建。

---

## 41. 第三十四轮：流水线跑了一整天的复盘（2026-10-22，`0.10.48`）

24 小时观测（0.10.47 单进程连续运行 25.6h，今天 0 条 ERROR、限速 0 次、10 轮流水线全 `ok`
4/4 步、产出第 14→23 套模板）暴露两个真问题：

| # | 现象 | 根因 | 修法 |
|---|---|---|---|
| 1 | 群组任务偶发**整轮报废，只跑 1.2 秒** | 摘要写 `LLM 调用失败（permanent）：[Errno -3] Temporary failure in name resolution` —— 消息自称 Temporary 却被判永久。`errors.classify` 只认系统 errno（110/111/104…），而 **DNS 的 errno 是另一套负数**：`EAI_AGAIN = -3` 不在集合里 → 落到兜底的 PERMANENT → loop 的 C1 瞬态续跑（3 次 ×10s）根本不触发。10-20 19:46、10-21 17:37、10-21 20:19 各丢一轮 | `socket.gaierror` 单独判：`-3`(EAI_AGAIN)/`-11`(EAI_SYSTEM) → TRANSIENT，其余（如 `-2` EAI_NONAME）仍 PERMANENT。容器里 DNS 抖动几十秒就自愈，续跑能扛过去 |
| 2 | 流水线"莫名其妙不跑了" | 13:24:51 任务被停用（`enabled=0`），但 `audit_log` 里**一条痕迹都没有**：create/update/remove/run_now 都记了，唯独 pause/resume 没记 → 只能去面板的 HTTP 访问日志翻 `POST /api/jobs/<id>/pause` | `JobManager.pause/resume` 补 `job:pause` / `job:resume` 审计，并带上停用前/启用后的 `next_run_at`（恢复时知道错过了哪几轮） |

顺带记录（不改代码，进待办）：每加一套模板要改 `index.html` 三处 meta + `index.css` + 前后两套的
导航链接，审查清单里已经出现"三处 meta 逐字一致""导航环闭环"这种**人肉 grep 核对**——23 套能撑，
50 套会崩，下一步应改成"按 `styles/` 目录生成总览与导航环"。

基线：**762 passed / 4 skipped**（新增 3 条：DNS 瞬态/永久分类、pause+resume 留痕、重复暂停也留痕）。

---

## 42. 第三十五轮：软件开发系列预设角色 + 页面体检（2026-10-22，`0.10.49`）

owner：「新建几个预设角色，软件开发系列的，比如测试员（可以用浏览器沙盒进行测试）等等。」

以前只有 3 个角色（管理员 / 主管 / 程序员），"审查"和"测试"只能拿程序员工位兼职 ——
**自己审自己**，结论不可信。新增 5 个：

| 角色 | 关键约束 | 工具集 |
|---|---|---|
| `worker_tester` 测试员 | **只读**（无 write/edit/checkpoint）；能跑测试套件 + `page_check` | 15 个 |
| `worker_frontend` 前端工程师 | programmer 全集 + `page_check`（改完自己体检） | 22 个 |
| `worker_backend` 后端工程师 | 同 programmer，提示词按「契约优先 / 迁移可回滚」收紧 | 21 个 |
| `worker_reviewer` 代码审查员 | **只读**，只出 `PASS` / `FAIL + 问题清单`，改代码一律打回 | 14 个 |
| `worker_architect` 架构师 | **只读 + 连 shell 都不给**（有 shell 就有一百种改文件的办法） | 14 个 |

新工具 `page_check`（`tools/page_check.py`）：静态页面体检 —— 标签闭合、本地 css/js/img
引用是否存在、`title`/`description`/`viewport`/`lang`、`img` 缺 alt、重复 id、内联颜色
对比度。**为什么不是真浏览器**：盒子上 `/usr/bin/firefox` 只是 snap 空壳
（`requires the firefox snap to be installed`），没有 chromium，也没有
playwright/selenium/weasyprint；纯文本模型读不懂截图像素，能读懂的信号是结构
（ROADMAP 37.6 的判断在这台机器上被实测确认）。工具如实说明"不做像素渲染"。

回归：`tests/test_preset_roles_software.py`（5 条）钉住两条不变量 —— 只读角色不许有写工具、
`page_check` 必须拒绝越界路径。顺带修掉 `_Audit` 把 `</head>/</body>` 误报成"多余关闭标签"。

同时新增 `docs/QQ接入指南.md`：把"扫码登录"这件事故障定位到 NapCat（DogBuddy 只是反向 WS
服务端，没有二维码、没有 QQ 协议实现），并写清"员工不能直连 QQ"的现状与改造方案。

基线：**767 passed / 4 skipped**。

---

## 43. 第三十六轮：P0 降级 + 自动备份 + QQ 只接管理员的打磨（2026-10-22，`0.10.50`）

owner 定调两件事：**QQ 只接管理员**（不做 QQ→工位绑定）；P0 走**方案 B**（不重做授权，
先把敞口降级）。这一轮把盘点出来的四项做完：

| # | 事项 | 做法 |
|---|---|---|
| 1 | **server_exec 每次都要人工确认**（P0-B） | `PermissionGate.check` 里 `tool_name == "server_exec"` 直接 `needs_confirm=True, irreversible=True`；`AdminService` 注入 `ask_user_fn` → 落 `pending_decision`（控制台「待决」页可见/可批）→ 等裁决（600s 超时）→ 批准后重放、拒绝则不执行。**没有 DecisionService = 直接拒绝**（fail-closed）。`irreversible=True` 保证托管代审不会自动放行 |
| 2 | **每日自动备份** | 新 `services/backup_service.py`：`wal_checkpoint(TRUNCATE)` → 把 `db / -wal / -shm` **三个文件一起**拷进 `data/backups/<时间戳>/`，保留 7 份，同秒撞目录自动加序号；失败只 WARNING（`last_error` 可见），状态挂 `/healthz.backups`。启动 60s 后按需补一次，之后每 24h |
| 3 | **群聊 @ 过滤 + 连发合并** | `OneBotV11Adapter`：群里只认 `at` 段命中 `self_id`（`mention_only`，默认开）；同一人 `merge_seconds`（默认 2s）内的连发拼成一段再跑一轮（以前发三句=跑三轮） |
| 4 | **控制台「网关状态」卡片** | 新 `GET /api/gateway/status`（只回状态、**绝不回 token**）+ 设置页「网关与回报」里显示：监听中/端口/客户端数/收·合并·按白名单丢弃·未 @ 丢弃/最近一条消息时间 |

顺带修：`test_router` 与 `test_security_boundary` 里两处"旧口径"的断言（前者要求适配器立刻出事件 →
适配器默认 `merge_seconds=0`，生产由配置注入 2.0；后者断言管理员可直接跑 server_exec → 改成
"未确认 = needs_confirm 且命令不到宿主机 / 确认后照常执行"）。

基线：**781 passed / 4 skipped**（新增 13 条：gate/确认通道/fail-closed/备份拷贝与保留/失败不抛/
@过滤/合并/状态不泄漏 token）。`audit_ui` 与 bundle 指纹校验通过。

---

## 44. 第三十七轮：前端两处体验（2026-10-22，`0.10.51`）

owner 两条反馈，都在前端：

| # | 反馈 | 根因 | 修法 |
|---|---|---|---|
| 1 | **管理员调用工具不是实时显示，且没有折叠选项** | 工具卡片只随整轮结束后的 `/api/admin/chat/messages` 返回——一轮 10~90 秒里界面像卡死；而工具消息是**一段段裸 JSON** 铺在对话流里，一轮 10+ 次调用能把整屏占满 | ① `AgentLoop._run_tool` 加 `on_tool` 钩子（挂在**统一执行点**：挂 registry 会漏子代理，挂各工具要改几十处）→ `AdminService` 发 SSE `admin.tool`（带参数摘要 + 输出前 1200 字）→ 前端边跑边显示；② 用**原生 `<details>/<summary>`** 折叠：实时那块默认展开（"正在调用工具 ×N"），跑完后由持久化的连续 `tool` 消息折成同一张卡片（默认收起，点开看参数与输出）。收尾时清空实时卡片，避免和持久化消息重复两份 |
| 2 | 群组左侧组员卡片"加入 3 分钟前"**太拥挤** | 一行里挤了 头像 / 名字+副标题 / 角色徽标 / 两个图标按钮，副标题复用全局 `.muted.small`，在窄侧栏被压到贴住名字 | 副标题改用专用 `.grp-member-meta`（独立行高、超长省略）；`.grp-member-info` 变纵向 flex（名字与副标题各占一行）；行内留白 8→10/12px、gap 10→12px；徽标与操作区 `flex: none` 不再挤压文字 |

基线：**787 passed / 4 skipped**（新增 6 条：`admin.tool` 事件载荷 / 无 bus 不注册 / loop 钩子确实被调用 / 钩子抛错不影响工具 / 前端折叠卡片与订阅 / 组员副标题专用类）。
`audit_ui` exit 0；bundle 与指纹已重建。

**`0.10.52` 补一刀**（浏览器实测发现的）：折叠卡片展开后工具名显示成 `tool` ——
`AdminService.history()` 的 DTO 里**没有 `tool_name` 列**，前端只能写死。补上该列
（从消息 meta 取），前端优先用 `m.tool_name`。顺带把这条钉进测试。

---

## 45. 第三十八轮：待决页整页按钮失灵（2026-10-24，`0.10.53`）

owner 实测："待决的前端，无论点击批准按钮还是手动打字回复之后，都没有反应。"

**真因不是样式、不是网络、也不是后端**：`views-decisions.js::card()` 的**普通分支漏了卡片根元素** ——

```js
// 改前（错）
var head = '<div class="dec-head">…</div>';        // 自带闭合
return head + '<div class="dec-question">…' + … + '</div>';   // 结尾那个 </div> 无处可闭合
```

`head` 自己就是闭合的，返回串里**从来没有** `<div class="dec-card" data-dec-id="…">`；
而 `bind()` 是 `U.$$('.dec-card').forEach(...)` 找人的 —— 一个都找不到，于是
**所有按钮都没有监听器**：点「回答」没反应、输入框回车没反应、「跳过」也没反应。
多余的那个 `</div>` 还把 `#dec-list` 提前闭合，后面卡片的结构跟着错位。
（`source === 'confirm'` 的分支是完整写的，所以只有高危卡那一支能点。）

顺手修掉同一处逻辑缺陷：**审批类判定太窄**。库里真实的待决是
`source: "ask_user"`（`shell` 危险命令，问题文本里写着"批准请回复「批准」"），
v0.10.50 的 `server_exec` 人工确认又是 `source: "server_exec"` —— 两者以前都落到
"普通提问卡"，选项 chip 点一下只是**把"批准"填进输入框**，用户以为点了批准，
其实什么都没提交。现在 `isApproval()` 按来源 + options 内容识别，统一渲染成
`批准 / 拒绝` 真按钮（点了立即提交）。

再加两道防线，避免同类问题再整页失灵：
* `bind()` 选择器兜底：`.dec-card` 找不到时退回 `[data-dec-id]`；没有 id 的卡片跳过。
* 回归测试用 **node 真跑 `card()`**（不只是 grep 源码）：五种分支都必须以
  `<div class="dec-card" data-dec-id>` 开头、`<div>` 开闭配平、审批类必须出真按钮、
  自定义选项仍保持 chip 填入。

基线：**802 passed / 4 skipped**（新增 14 条渲染回归）。`audit_ui` exit 0；bundle 已重建。

---

## 46. 第三十九轮：照遥测补三个洞（2026-10-24，`0.10.54`）

owner 问"从测试结果看还有什么问题"，翻了两天的生产遥测，三个真问题：

| # | 证据 | 根因 | 修法 |
|---|---|---|---|
| 1 | 近两天 **10 条待决全是清理命令**（`rm -rf games/__pycache__` ×7、`cd games && rm -rf …` ×2、`rm -f games/check_*` ×1），全部等人批 → 该步等掉 1800s → 9 条非 done 的 run 里 **4 条**是 `[超时] 该成员在 1800s 内没跑完` | `rm -rf` 一律命中 `IRREVERSIBLE_PATTERNS`（它**确实**是不可逆操作），但"删工作区里的 `__pycache__`"没有任何风险 | 新增 `is_benign_cleanup()`：只认 `rm -f/-rf/-fr(+-v)`、目标**全在工作区内**且名字是 `__pycache__`/`.pytest_cache`/`.mypy_cache`/`*.pyc/.pyo/.tmp`、允许 `&&/;/\\|\\|` 但每段必须是这种 rm 或 `echo/ls/wc/grep…` 只读命令；出现管道/重定向/反引号/`$(`/`cd` 一律不放行。命中则 gate 直接放行 |
| 2 | `Task exception was never retrieved` **×20 / 2 天**：`ReportService._push_pending_asks()` → `AttributeError: 'NoneType' object has no attribute 'payload'` | `_targets(None)` 里第一行就 `event.payload.get(...)`；崩在 `_remember()` **之前** → 待决汇总既没推送、也没进最近记录，**工位卡在等审批时没人被通知** | `_targets(event: Event \\| None)`：None → 返回全部渠道 |
| 3 | 两条 `LLM 调用失败（permanent）：。属于永久错误…` —— 冒号后面什么都没有 | `f"…：{e}。"`，`str(e)` 为空时什么都没写；判了永久还丢原因，排障无从下手 | `_detail = str(e).strip() or type(e).__name__` |

`10-23` 那天缓存命中只有 **11.5%**（miss 31.7 万），与"压缩 19 次退化成截断"同源（压缩=重写前缀=缓存失效）——这条单独排，属于 D 项治理。

基线：**824 passed / 4 skipped**（新增 22 条：清理白名单 17 条正反例 + gate 短路/真删除仍拦 + `_targets(None)` + `_push_pending_asks` 端到端 + 空错误兜底）。

---

## 47. 第四十轮：压成本，从"压缩太勤"下手（2026-10-24，`0.10.55`）

owner："可以，尝试降低成本。" 先把成本花在哪量清楚（生产库）：

| 观测 | 数字 | 含义 |
|---|---|---|
| 压缩次数（4 天，三个工位） | **94 次**（40 / 31 / 23），dropped 3918 条消息 | 平均每个工位每天 ~8 次 |
| 相邻压缩间隔 | p50 **76–154 分钟**，最快 **3 分钟** | 存在明显"连压"抖动 |
| 降级率 | **19 / 99 = 19%**，全是 `TimeoutError` | 五分之一压完成原文截断 |
| 单次压缩输入 | 旧代码固定 `conversation[:60000]` 字符 | 一次就是上万 token 的 prefill |
| 近 3 天 token | 154 万（10-24 单日 109 万） | 74% 来自流水线组长工位 |
| 缓存命中 | 10-23 仅 **11.5%**（miss 31.7 万） | 压缩=重写前缀=缓存全废 |

一次压缩的真实成本 = **一次摘要 LLM 调用（大输入）+ 上下文前缀重写（缓存作废）**。所以省成本的关键是**少压 + 压得便宜**：

| 改动 | 前 | 后 | 预期 |
|---|---|---|---|
| 消息数触发阈值 `max_messages` | 48 | **96** | 触发次数约减半 |
| 压缩节流 `min_interval_s` | 无 | **1800s**（用量 ≥95% 时豁免） | 干掉 3 分钟连压，前缀更稳 → 命中率回升 |
| 摘要输入切片 | 固定 60000 字符 | **30000**，失败再 **12000** 重试一次 | prefill 减半；19% 降级率靠"短切片重试"而不是直接截断 |
| 摘要超时 | 60s | **90s**，重试 45s | 少降级 |
| 成本可见 | 无 | 每次压缩写 `compaction:ok chars=… tokens=… slice=i/n`；`/healthz.compactions` 给 ok/degraded/skipped/最近一次 token | 第一次能量化"压缩花了多少" |

顺带：`skipped` 计数会出现在日志（`compaction skipped for <wid>: 1234s since last`），节流是否生效有据可查。

基线：**830 passed / 4 skipped**（新增 6 条：30k 切片 + 超时换短切片重试不降级 + 两次都失败才降级且计数 + 同窗口 30 分钟内不重复压且不烧 token + 95% 占用豁免节流 + 新默认值）。

---

## 48. 第四十一轮：纯聊天角色（2026-10-25，`0.10.56`）

owner：「员工加一个纯聊天的预设」，用来跑团 / 角色扮演 / 陪聊。

`worker_chat`（显示名**聊天员**），工具箱只有 5 个：

```
window_memory_read / window_memory_write / project_memory_read / notify_owner / ask_user
```

**故意连 `read_file` 和 `web_search` 都不给**：
* 跑团/陪聊不需要，给了只是白占 schema token；
* 更要紧的是——一个能改文件、能跑命令的"聊天员"就不是聊天员了，
  它会去"顺手查/顺手改"，而不是好好说话；
* 提示词里明确禁止"假装改了文件/跑了命令"（它没有任何工具能做到，
  这类幻觉在角色扮演里尤其容易破坏沉浸感）。

进测试的不变量：`FORBIDDEN`（read/write/edit/glob/grep/shell/server_exec/web_*/explore/
checkpoint/dispatch/schedule）与工具箱零交集，且工具箱**恰好**等于上面 5 个。

基线：**835 passed / 4 skipped**（新增 5 条纯聊天角色回归）。

---

## 49. 第四十二轮：模型目录导出 / 粘贴导入（2026-10-25，`0.10.57`）

owner：「加一个可以将模型列表导出的功能，这样下次导入可以直接粘贴 json 文本。**注意保护密钥**。」

| 能力 | 接口 | 关键约束 |
|---|---|---|
| 导出 | `GET /api/models/export` | 字段**白名单**（provider/model/base_url/display_name/note/capability/context_window/speed/cost/enabled/source）+ `has_api_key`；**绝不出现明文密钥**；若库里存的是 `env:VAR`/`${VAR}` 只导出**变量名** |
| 导入 | `POST /api/models/import-json {text, mode}` | 直接收整段 JSON（也接受裸数组）；`mode=merge`（默认，安全）/`replace`（删清单外条目，前端二次确认）；密钥三来源：明文 / `api_key_ref: env:VAR`（取不到只告警）/ 掩码（= 不改） |
| 控制台 | 「导出 JSON」= 复制到剪贴板 + 下载文件；「粘贴导入」= textarea + 预览校验 + 模式选择 | 按钮文案直接写「不含密钥」 |

**踩到一个真坑（值得记）**：`upsert()` 的条目身份 = **模型名 + 端点 + 密钥指纹**（0.10.23 为了支持"同端点两把 key 各存一条"）。而导出的 JSON **不带密钥** → 直接 upsert 会算出"新身份"，凭空多一条重复条目（第一次实现就是这样，测试里 `updated=0, created=1` 抓到了）。
所以导入前先 `_match_import_target()`：按"模型名 + 端点"放宽匹配，给了密钥就优先指纹相同的那条，只剩一条就用它，多条无法区分就挑唯一"没配 key"的，否则判歧义不写。**这样"导出的 JSON 原样导回去"不会冲掉密钥、也不会产生重复条目。**

密钥掩码口径沿用 `config.mask_secret`（`********3456`）；前端回传掩码 = "不改密钥"。审计只记 `mode/in/upd/del/need_key` 数量，不记密钥。

基线：**846 passed / 4 skipped**（新增 11 条：导出零明文、roundtrip 保留密钥、掩码不改、env 解析与缺失告警、新条目统计、replace 语义、空清单拒绝、审计不泄密、前端两个入口与二次确认）。

**`0.10.58` 补一刀（生产实测抓到的）**：`0.10.57` 上线后我做"导出→原样导回去"的实测，
结果是 `created=4 / updated=1` —— **凭空多出 4 条重复条目**。原因：生产目录里本来就有
"同模型 + 同端点、两把 key 各存一条"的条目（0.10.23 支持的能力），导出不带 key →
导回来无法判定更新哪一条，只能当新建。

两条修正：
1. **导出带上 `id`**。`id` 是条目身份（`provider_model` + 端点/密钥**指纹 hash 前缀**，
   不是密钥原文，安全）；带上它导入就能精确命中"同名同端点的另一条"。
2. 没有 `id` 又判不出是哪条时 → **跳过并告警**（"请在 JSON 里带上该条目的 id"），
   **绝不静默造重复条目**。0.10.57 的 `_match_import_target` 那时是直接返回 ""（=新建），
   正是这一步把重复条目放进来的。

基线：**848 passed / 4 skipped**（新增 2 条：带 id 精确往返、歧义时不重复造条目）。

---

## 50. 方向立项：工业 AI 流水线自动化（2026-10-25）

owner 定调：**后期开发偏向工业 AI 流水线自动化**（检测成本智能调度等），并可能延伸到
"让 AI 运营一个网站/项目"。两条线**共用同一底座**，不重复造轮子。

**设计基线见 [`docs/工业自动化设计.md`](工业自动化设计.md)**（数据模型、接口、算法、红线、
分期与验收口径都在那）。这里只记路线与当前状态。

一句话定位：**DogBuddy 不做产线控制，做"编排 + 成本/质量决策 + 可追溯"。**
边缘负责取图与动作，我们负责把流程拆成可续跑步骤、在预算与质量约束下决定"用哪个模型 /
要不要复核 / 要不要停"，并把钱、结果、人、证据全部留痕。

为什么第一步是"钱"而不是"调度算法"（有数据）：

| 观测（2026-10-22～24） | 数字 |
|---|---|
| 4 天压缩次数（3 工位） | 94 次（每次 = 摘要调用 + 前缀重写） |
| 压缩降级率 | 19 / 99 = 19% |
| 缓存命中（10-23） | 11.5% |
| 现有成本能力 | 只有 `messages.tokens` 求和 + 时间预算，**没有单价、没有逐任务归集** |

路线（每期独立可上线、有验收）：

| 版本 | 内容 | 工期 |
|---|---|---|
| **0.11.0** | schema 16：`cost_model` / `usage_ledger` / `budgets`；记账钩子（chat/stream/compaction，幂等）；单价表 API；`/healthz.costs`；控制台成本页（只读） | 3–5 天 |
| 0.11.x | 三级预算闸门（downgrade→queue→pause）+ 审计；**绝不绕过安全护栏** | 3–4 天 |
| 0.12.0 | 模型分级路由（cascade）+ 历史 `p_fail` 估计 | 4–5 天 |
| 0.12.x | DAG 编排 + step checkpoint + 幂等重跑 | 2–3 周 |
| 0.12.y | 抽检策略 v0 + 复核闭环（低置信度转 `pending_decisions`） | 1 周 |
| 0.13.0 | 工业接入：边缘取图/设备事件 + 本地 CV 服务适配 | 4–6 周 |
| 0.13.x | 数据闭环：难例回流 + 漂移监控 | 2–3 周 |

**红线（写进设计文档，也写进实现）**：不参与硬实时；LLM 不做像素级判定；图像不出厂；
花钱双闸门（预算 + 单笔审批）；全链路可追溯；**任何降级都不得静默**。

动工前要 owner 拍板的一件事：**单价表初始值**——按现有 5 个模型条目的 cost 档位生成占位价
（标注"待校准"，一周后按账单校准），还是先全填 0 只统计用量？

---

## 51. 工业自动化第一步：成本账本（2026-10-25，`0.11.0`）

owner："直接干到底"，按 0.11.0 的计划一次做完。**schema 15 → 16**。

| 交付 | 落点 | 说明 |
|---|---|---|
| 三张表 | `db.py::_migrate_v16` | `cost_model`（单价，改价不回算历史）/ `usage_ledger`（一次调用一行，`idem_key` 幂等）/ `budgets`（三级，0.11.x 才执行） |
| 口径层 | `services/cost_service.py` | 取价回退 `provider:model → model → 任意同名`；金额 = miss×in + hit×(in−cache) + out×out + images×in（**每 1K token**）；`record()` 幂等；`seed_from_models()` 按 `cost` 档位生成占位价 |
| 记账点 | `loop.py`（`on_usage` 钩子）+ `compactor.py` | 与 `on_tool` 同构：挂在**统一响应点**，群组步骤/子代理/续跑自动覆盖；压缩摘要（4 天 94 次）也入账 |
| 接口 | `web/routes/costs.py` | `/api/costs/summary · ledger · models(GET/PUT/DELETE) · models/seed · budgets`；非法输入 400，改价留 `cost:price` 审计 |
| 可见性 | `web/app.py` → `/healthz.costs` | 今日金额/调用/token、已配单价数、零价条数、以及"单价表是空的"提示 |
| 控制台 | `views-costs.js` + 导航「成本」 | 四个统计卡 + 按工位表 + 单价表（逐条改价，modal 校验负值）+ 「按目录生成占位价」 |

设计上刻意守住的三条：
1. **改价不回算**：账本行自带 `unit_price`/`amount`，历史永远忠实；
2. **幂等**：`run_retry`/群组步骤重放不会重复计费（同一 `idem_key` 第二次返回 `stored=False`）；
3. **不静默**：单价为 0 时页面与 `/healthz` 都明说"金额会是 0"，而不是显示 0 装作没事。

顺带修：`_execute_inner` 里新增的 `run_id` 变量起初漏了定义（`UnboundLocalError`，被
`test_batch7_projects` 抓到）——记账钩子需要它做幂等键。

基线：**867 passed / 4 skipped**（新增 19 条：账本换算/幂等/改价不回算/占位价分档/路由校验/
控制台接线/两个记账钩子存在）。回滚锚点：本地 tag `pre-industrial-0.11.0`、服务器 tag `pre-0.11.0`。

---

## 52. 工业自动化第二步：预算闸门（2026-10-25，`0.11.1`）

`0.11.0` 只是"看见钱"，这一版让系统**按钱办事**：超预算不再继续烧。

| 层 | 内容 |
|---|---|
| 判定 | `CostService.budget_state()`：作用域 global/job/group/window/run，**取比值最大**的那条（窗口超 120% 不会被宽松的全局预算掩盖）；≥80% 只 `warn`，≥100% 才 `exceeded` |
| 数据 | 全部来自 `usage_ledger`（`db.spend_since`）——**不另存计数**，两份数一定会对不上 |
| 动作 | `downgrade`：挑单价表里**输出单价更低**的模型，一轮只降一次（没有更便宜的 → 按暂停处理并说明）；`queue`/`pause`：直接停本轮 |
| 拦截点 | `AgentLoop.run()` 的**每轮开头、调模型之前**：`pause` 时 `llm.chat` 一次都不调；`stop_reason=budget` / `error_code=budget_exhausted`，写审计 `cost:paused` / `cost:downgrade` |
| 装配 | `AdminService._budget_check("admin:<对话>")`、`WindowManager._budget_check(window_id, run_id)`；服务缺失 → 返回 None，loop 跳过（老行为） |
| 可见 | `/healthz.costs.budget`（最紧的那条）、`/api/costs/summary.budgets`、`/api/costs/budgets` 带 `spent/ratio/level`；成本页新增「预算」卡片（进度条 ok/warn/err + 增删改） |

一条测试抓到的真 bug（记下来，别再犯）：`budget_state` 里把"作用域类型→值"的
`scope_ids` 和"账本列名→值"的 `ids` 混用了，导致**窗口/任务预算永远算成 0 花费**
（全局预算正常，所以肉眼看不出来）。单测 `test_worst_ratio_wins_over_loose_global`
直接把它钉住。

基线：**877 passed / 4 skipped**（新增 10 条：无预算=ok / 80% warn / 超 100% exceeded /
最紧的胜出 / 降档挑便宜模型 / 没有更便宜时按暂停 / 校验 / loop 暂停时零调用 + 审计 /
降档一次后继续 / 控制台与装配接线）。`audit_ui` exit 0；bundle 已重建。

---

## 53. 工业自动化第三步：模型分级路由（2026-10-25，`0.12.0`）

0.11.x 的预算闸门是**事后**的（钱花完了才降档/暂停）。这一版做**事前**选档：
大多数任务便宜档就够，只有翻车的才值得上贵档。**schema 17**。

| 层 | 内容 |
|---|---|
| 样本台账 | 新表 `model_route_stats`：按 `任务类型 × 模型` 存 `attempts/ok/failed/escalated`（只存聚合，不存逐次明细）。**为什么不用现有数据**：`usage_ledger` 只有用量没有成败，`runs` 有状态但没记"当时用的哪个模型" |
| 估计 | `p_fail = (failed + 0.15×8) / (attempts + 8)` —— Beta 平滑，零样本时 0.15 而不是 0，避免"跑一次成功就永远信任" |
| 决策 | `decide(current_model, task_class, budget)` → `stay / downroute / uproute`：升级优先（当前档失败率 >30% 且样本 ≥100）；预算 `warn` 时**主动降档**（这是省钱的主力）；否则等样本够了再降 |
| 三条硬规则 | ① **同端点**：候选必须与当前模型在 `models` 目录同一 endpoint（跨端点=换供应商/key，会 401/404）；② **冷启动只降不升**（样本 <100 不做升级判断，否则一次失败就上最贵档）；③ **预算不宽松时不许升级** |
| 拦截点 | `AgentLoop.run()` 第一轮、调模型之前决策**一次**（切模型会重写前缀、缓存全废，中途切纯亏）；切换写审计 `cost:route`（含 from/to/p_fail/samples/reason）；收尾按 `stop_reason==done` 记样本（暂停/限速不算模型失败） |
| 任务类型 | 工位用**角色名**（`worker_programmer` / `worker_chat`…），管理员用 `admin_chat`——"写代码"和"闲聊"的失败率混在一起统计会互相污染 |
| 可见 | `/api/costs/routes`（stats + health）、`/healthz.routing`（类数/模型数/样本数/门槛）、成本页「模型分级路由」卡（p_fail 进度条 + 被升级次数） |

一个单测抓到的逻辑漏洞：`decide` 里"没有更便宜的档"提前 return，把**升级**分支挡在门外
（当前档失败率 94% 也升不上去）。改成升级判定优先，且只在 `level=ok` 时允许升级。

基线：**893 passed / 4 skipped**（新增 14 条：平滑 p_fail / 冷启动不升级 / 预算 warn 降档 /
样本足够才降 / 便宜档失败率高则不降 / 跨端点从不选 / 失败率高才升级 / loop 只切一次 +
审计 + 记样本 / 路由抛错不影响任务 / 无 router 走老路 / 接口与控制台接线）。

---

## 54. 工业自动化第四步：流水线编排（2026-10-25，`0.12.1`）

`0.11/0.12.0` 解决了"花多少、用哪档"，这一版解决"**多步、有依赖、可续跑**"。
**schema 17 → 18**。

问题很具体：`runs` 是"一次员工回合"，没有步骤概念 —— 中途挂掉只能**整轮重跑**，
重跑会重复花钱、重复改文件。工业场景（取图 → 判定 → 复核 → 报告）必须能回答：
**哪步成了、产物在哪、下次从哪继续**。

| 层 | 实现 |
|---|---|
| 三张表 | `pipelines`（定义，spec 存 JSON）/ `pipeline_runs`（一次执行）/ `pipeline_steps`（**主键 `run_id|step_id`**，带 `idem_key`、`attempt`、`error`） |
| 校验（存前拦） | 重复 id / 未知 action / 缺依赖 / 自依赖 / **环**（Kahn 拓扑检测）一律 `PipelineError` → 400；**坏图不落库** |
| 动作 | `noop` / `write_file`（限工作区内，越界判失败）/ `window_run`（派给工位，用 `dispatch_and_wait`）/ `cv_detect`、`sensor_read`（0.13.0 装配） |
| 幂等 | 步骤 `idem_key = hash(run_id, step_id, params)`；`done` 且 idem 相同 → **跳过**，这是"续跑不重复花钱/不重复写文件"的唯一保证 |
| 续跑 | `resume`：把 `failed/running` 步骤拉回 `pending` 再 tick；**已 done 的不动**（靠 idem 跳过） |
| 失败语义 | 失败步骤记 `error` + 审计 `pipeline:step_failed`；依赖它的下游不跑，run 置 `failed`；标了 `continue_on_error` 的失败**不拦下游**（"抽检失败不该拦住报告"） |
| 接口 | `GET/PUT/DELETE /api/pipelines[/{id}]`、`POST /api/pipelines/{id}/run`（**立刻返回 run_id**，执行丢后台）、`GET /api/pipelines/runs[/{run_id}]`、`POST .../resume`；`/healthz.pipelines` |

两个测试抓到的逻辑漏洞（都写进了注释，防止回退）：
1. `ready` 里只排除 `satisfied` 没排除 `failed` → 失败步骤在**同一个 tick 里被重试 30 次**，
   run 永远停在 running。"重试"语义应属下一次 `resume`，不是立刻再来一遍。
2. `resume` 只把 run 置回 running 而不重置步骤 → 失败步骤仍是 `failed`，
   ready 永远为空，"续跑"变成"再判一次失败"。

基线：**912 passed / 4 skipped**（新增 19 条：6 类坏图 / 线性执行 / 依赖顺序 / 幂等不重跑 /
失败拦下游 + 审计 / continue_on_error 放行 / resume 只补失败步 / 写文件与越界 / 未装配报错 /
接口 400·404·200 / health）。

---

## 55. 工业自动化第五步：抽检策略与复核闭环（2026-10-25，`0.12.2`）

这一版是"检测成本智能调度"的核心杠杆：**不要求每件都花钱复判，而是按风险与预算抽样**。
**schema 18 → 19**。

| 环节 | 做法 |
|---|---|
| 抽几件 | `k = min(按风险算的 k, 抽样上限, 预算能买得起的件数)`；按风险算用二项式 `k = ceil(ln(target_miss) / ln(1 - p))`（p=先验缺陷率，默认 2%） |
| 为什么是它 | `plan()` 返回 `by_risk / by_ratio / by_budget` 三个候选 **+ 人话理由**（"先验缺陷率 2.0%、目标漏检 5.0% → 至少 149 件；预算只够 25 件"）——抽样数不能是玄学 |
| 复核 | `needs_review(confidence, 0.8)`：低置信度转人工（复用 `pending_decisions` 的通道）；`review()` 逐条落 `qc_reviews`（agree/reject/unknown） |
| 收批 | `close()`：`defect_rate = 缺陷/抽样`；`miss_estimate = defect_rate × (总量−抽样)/总量`（未抽部分按同缺陷率外推） |
| 编排放进流水线 | 新动作 `qc_plan`：流水线里可以直接算抽样（`open_batch=true` 时顺手落一个批次并回填 `batch_id`） |
| 可见 | `/api/qc/plan`（纯试算，不落库）、`/api/qc/batches`（开/查/复核/收批）、`/healthz.qc`（批次数、平均缺陷率、最近漏检估计） |

一条设计取舍：`plan` 里**再穷也要抽 1 件**（预算不够也保底 1）——
0 抽样等于"不复核"，那不是抽检，是放任。

基线：**924 passed / 4 skipped**（新增 12 条：公式与三个上限 / 上限封顶 / 零风险保底 1 /
预算极低仍抽 1 / 阈值判定 / 收批缺陷率与漏检外推 / 显式缺陷数 / 未知批次 / health 均值 /
`qc_plan` 步骤（含 open_batch）/ 未装配报错 / 接口 200·400·404）。

---

## 56. 工业自动化第六步：工业信号接入（2026-10-25，`0.13.0`）

这一版把"厂里的数字"接进来，**图像不出厂**。**schema 19 → 20**。

| 环节 | 做法 |
|---|---|
| 指标接入 | `POST /api/metrics/push {name,value,unit,source}` → `metrics` 表；**只收数字**，不收图、不收原始报文（设备协议留在边缘网关） |
| 指标取用 | 流水线步骤 `sensor_read`：取最新值 + **新鲜度校验**（`max_age_s` 超了就让这一步失败）。拿 3 小时前的温度去调参数比没数据更危险 |
| 视觉判定 | 流水线步骤 `cv_detect`：只传 `image_ref`（边缘本地引用，**从不传像素**），POST 到厂内 `/detect`；返回被规范成 `label/confidence/defects/defect_count/latency_ms`；`image_ref` 落库前截断；每次判定 `images=1` 进成本账本 |
| 事件接入 | `POST /api/ingress/events {pipeline_id, line, items[]}` → **立刻**建一次流水线运行并返回 `run_id`（`wait=true` 可同步等结果，仅调试用） |
| 可见 | 成本页新增「工业看板」：最新指标（超 1 小时标红＝数据可能断了）+ 最近抽检批次（缺陷率/漏检估计）+ 最近流水线运行；`/healthz.metrics`（含 `stale_over_1h`）、`/healthz.cv`（配没配 + 提示） |

三条边界写进代码注释，防止后人"顺手"越过：
1. **像素不出厂**：`CvAdapter` 只接受 `image_ref`；没有它直接报错，不给"顺手读本地文件"的口子。
2. **可测试**：`transport` 可注入，超时/错误响应/字段缺失都能在单测里复现（不依赖真视觉服务）。
3. **记账不影响判定**：`_record_cost` 失败只 debug 日志——判定结果不能因为记账挂了而丢。

基线：**941 passed / 4 skipped**（新增 16 条：push/最新值/校验/过长名 / 过期指标 health /
`sensor_read` 正常·缺失·过期·多指标 / CV 未配置·缺 ref·规范化·截断·记账 / 视觉步骤成功与失败 /
指标与事件接口 / 工业看板接线）。

---

## 57. 工业自动化第七步：数据闭环（2026-10-25，`0.13.1`）

0.12.2 只把"复核结论"记下来，这一版让结论**反过来改策略**。**schema 20 → 21**。
闭环：抽样 → 复核 →（驳回进难例池 / 回灌路由 p_fail / 漂移告警）→ 下一批用真实漏检算抽样。

| 环节 | 做法 |
|---|---|
| 难例池 | 新表 `hard_samples`：复核 `reject` 自动落一条（含样本引用、原判、模型、置信度、产线、任务类型）；`GET /api/qc/hard-samples` 可按批次/产线查，直接导出训练清单 |
| 路由回灌 | `qc_reviews` 新增 `model`；带模型的复核结论调 `routing.record_review()`，与 run 成败共用 `model_route_stats`。`p_fail` 同时反映"跑不完"和"判错了"，驳回必然抬高它 |
| 抽检自适应 | `plan(auto_risk=True)`（默认）：先验取最近 5 个已收批次的平均漏检，没有历史才退回 2%；返回 `risk_used/risk_source`，每次自适应都能解释 |
| 漂移监控 | 按「产线 × 模型」看最近 200 条复核的驳回率（默认至少 10 条、阈值 30%）；超阈值写审计 `qc:drift` + 事件 `qc.drift`；同一组合 1 小时去重，收批时主动检查 |
| 看板 | 工业看板新增「漂移告警」「最近难例」；`/healthz.qc` 增加 `hard_samples/drift_alerts`；health 只读不写告警，避免每次刷新都刷审计 |

边界：漂移是**统计信号**，不自动停线/换模型（仍需人工或预算/路由策略决定）；阈值和最小样本可调。
healthz 调 `drift(write_alert=False)`，杜绝"监控自己制造告警噪声"。

基线：**952 passed / 4 skipped**（新增 11 条：难例入库与过滤 / 路由回灌 / 无模型不串扰 /
真实漏检与默认先验 / 漂移分组·去重·小样本 / 收批触发 / health 不写 / 看板接线）。
`audit_ui` exit 0，bundle 已重建。

---

## 58. 运营回合（2026-10-26，`0.14.0`）

工业线的闭环是「批次 → 复核 → 策略」；运营线是「目标 → 回合 → 日志 → 实验」。
两者共用底座：执行走 `pipelines`、花钱走 `cost.budget_state`、度量走 `metrics`。
**schema 21 → 22**。

| 概念 | 表 | 关键约束 |
|---|---|---|
| 目标 | `ops_goals` | KPI 名/方向（up/down）/目标值/节奏/执行流水线；节奏只是标记，**不会自动开跑** |
| 实验 | `ops_experiments` | 一个变体一次实验；`keep` 放大同一变体，`adjust/stop` 判负并换新变体；达标才置 `won` |
| 回合 | `ops_journal` | 假设/动作/预期/实测/判定 + `metric_before/after/delta`；读不到指标记 `unknown`，**不拿 0 冒充** |

| 机制 | 做法 |
|---|---|
| 计划 | `plan_round()`：无指标→先补指标；有历史 keep→扩大样本；上次失败→换一个变体；给出验收口径（相对变化 >1%） |
| 执行 | `start_round()`：先过预算闸门 → 建实验/回合 → `pipelines.start(payload)`；跑完 `_execute_and_close` 立即结算 |
| 判分 | 相对变化小于 1% 视为噪声（`adjust`）；方向正确才 `keep`；达标把实验置 `won` |
| 参数注入 | 流水线步骤参数支持 `{goal_name}` / `{round_no}` / `{action}` 等简单占位；**不用 `str.format`**（提示词里的 JSON 花括号会炸） |
| 接口 | `/api/ops/goals`（CRUD/plan/rounds/journal）、`/api/ops/journal`、`/api/ops/experiments`、`/api/ops/tick`、`/healthz.ops` |
| 控制台 | 新「运营」页：目标表（计划/跑一轮/改/删）、回合日志、实验列表；读不到指标时明确显示 unknown |

三条克制（代码注释里也写了）：
1. **不自动开跑**：后台只收尾在跑的回合，绝不自己发起；开跑必须显式调用或人排定时任务。
2. **不猜指标**：没有指标就 `unknown` 并说明，绝不把 0 当数据喂给"优化"。
3. **不静默失败**：预算拦下 → `blocked`；没绑流水线 → `planned`；启动失败 → `failed`，都写 `notes`。

基线：**968 passed / 4 skipped**（新增 16 条：目标校验/CRUD、无指标诚实计划、变体切换、
噪声判负、keep 与达标、unknown、预算 blocked、无流水线 planned、参数注入、
手工收尾校验、失败回合、health、接口与控制台接线）。

---

## 59. 首个真实站点：新闻聚合站（2026-10-26，`0.15.0`）

owner："第一个真实目标是运营一个服务器站点，比如新闻网站，实时更新，本地服务器部署，
我来访问和检查。运营工位吧。"

**定位**：不是让 AI 编新闻，而是**真实来源聚合 + AI 编辑**：

| 环节 | 做法 |
|---|---|
| 来源 | Hacker News 公共 API（真实标题/热度/讨论数/原文链接）；正文不抓、不转载 |
| 编辑 | 工位 `worker_chat` 只做**中文标题 + 一句导读**，提示词明确"只能基于标题，不编造正文"；失败就降级用原始标题 |
| 站点 | 纯静态 `index.html` + `data/articles.json`，挂在 `/news/`（无需登录）；响应式卡片 + 置顶头条 + 60 秒自动刷新 |
| 幂等 | 按 HN `id` 去重，只新增；最多保留 120 条 |
| 失败 | 抓取失败**不覆盖**已有站点（宁可停上一版，也不给访客白页） |
| 指标 | 每轮推 `news.articles`（总数）与 `news.new_items`（本轮新增）→ 运营回合自动判定 |
| 实时更新 | 目标新增 `auto_interval_s`（**默认 0 = 永不自动**）；>0 才定时开跑，且仍走预算闸门、已有 running 回合不叠跑 |

新增 `news_update` 流水线动作；`/api/news/status` 只读；`/healthz.news` 暴露文章数与更新时间。
`0.14.0` 的"不自动开跑"没有被推翻——自动能力是**目标级显式字段**，不是全局默认。

基线：**978 passed / 4 skipped**（新增 10 条：真实标题/链接落站、id 幂等、抓取失败保旧站、
AI 翻译注入、AI 失败降级、状态、流水线动作、自动更新显式开启与间隔、接口与挂载）。

**`0.15.1` 上线即修**：首轮实测卡在抓取——HN 的 item 接口一条一个请求，串行遇到慢连接
会把一轮拖到十几分钟。改成 **6 条一批并发 + 最多扫描 40 条 + 单条 8 秒超时**；
宁可少发两条，也不能把运营回合卡死。

---

## 60. 站点改版：GitHub 项目推荐（2026-10-26，`0.16.0`）

owner 要求把新闻站改成 **GitHub 项目推荐**。同一个 `news_update` 动作增加 `source` 参数，
站点、指标、运营回合全部复用，不新增表。

| 环节 | 做法 |
|---|---|
| 来源 | GitHub Search API：`created:>=近 N 天 stars:>=门槛`，按星数排序；一轮**只发 1 个请求**（未登录 10 次/分钟，10 分钟一轮远低于限速） |
| 推荐口径 | 默认 **近 90 天新建 + ★≥50**，避免推荐来推荐去都是 `freeCodeCamp` 那几个超级仓库；`min_score/days` 可在流水线参数里调 |
| 去重 | 复用 HN 版的 `id` 幂等；已知条目多到一页放不下时自动翻页（`page = 1 + known//50`） |
| 换源 | store 记 `source_key`；从 HN 切到 GitHub 时**清空旧条目**，否则两种内容会混在一个站里 |
| 编辑 | 同一位运营工位，提示词换成"只能基于仓库描述与语言写推荐语/用途说明，不编造功能" |
| 站点 | 品牌变「开源雷达 / GITHUB PICKS」，卡片显示语言、★、forks；失败仍不覆盖旧站 |
| 更新频率 | 页面 60 秒自动刷新；**数据由 `auto_interval_s` 决定**，本站设为 600 秒（10 分钟） |

基线：**981 passed / 4 skipped**（新增 3 条：GitHub 解析与门槛 / 换源清旧 / 编辑提示词与渲染）。

---

## 61. 模型故障切换 + 站点每天 3 次（2026-10-26，`0.17.0`）

owner：站点改成 GitHub 推荐后**每天更新 3 次**；几天后会手动下线一个模型，
看系统能不能自动切到别的模型。这个能力要**设置页有开关**。

| 环节 | 做法 |
|---|---|
| 开关 | 设置页新增「模型故障切换」卡片（默认**关**），写 `routing.failover_enabled`；开/关都写审计 `routing:failover_toggle`；`/healthz.routing.failover_enabled` 可见 |
| 触发 | `AgentLoop` 捕获**永久错误**（模型下线/401/端点 404）或瞬态重试耗尽后，若开关开启，切备用模型并**再试一次**（每轮只切一次） |
| 候选 | 只选 `enabled=1` 且**自带 api_key** 的模型；优先同端点，没有同端点才跨端点；再按 `p_fail`、单价排序 |
| 边界 | 成本路由 `decide()` **仍然只走同端点**；故障切换允许跨端点是"总比整轮失败好"的兜底，不是常规降档 |
| 审计/可见 | `cost:failover`（from/to/cross/p_fail/reason）；会话里插一条 `[模型故障切换]` 系统消息 |
| 并发保护 | 同一运营目标**只允许一个 running 回合**（自动轮次与手动轮次并发会把站点新内容覆盖回旧版，实测踩过） |
| 频率 | 站点 `auto_interval_s=28800`（8 小时一轮 → **每天 3 次**）；页面仍 60 秒自动刷新 |
| GitHub 质量 | 查询加 `forks:>=5 fork:false archived:false`，且**无描述直接跳过**（刷星仓库不推荐）；排序/翻页复用原逻辑 |

基线：**新增测试**：故障切换开关关闭不切 / 同端点优先 / 同端点没了才跨端点 / 无 key 不选 /
loop 一轮只切一次 + 审计；同一目标并发回合被拒；设置页开关接线。

**`0.17.1` 上线修正**：GitHub 推荐实测出现「近 90 天新建 + 4~7 万星」的刷星仓库。
查询加上第二条边界 **`stars:50..5000`**（并保留 forks≥5、非 fork/归档、必须有描述）；
推荐的是上升项目，不是热搜搬运。site 数据清空后重跑。

---

## 62. 本体优化：缓存前缀稳定 + 临时 skill + 气泡空行（2026-10-31，`0.18.0`）

owner 实测三条：缓存命中低、员工建不了临时 skill、对话气泡多一行空行。

| 问题 | 根因 | 修法 |
|---|---|---|
| 缓存命中低 | `build_context` 默认只取最近 **60** 条，压缩器却要 **96** 条才触发；60~96 之间每轮丢掉最老一条 → 请求前缀整体位移，服务商只能命中系统提示（实测 90%/0% 交替） | 默认窗口改 **400**，与压缩器自己的 `recent(400)` 对齐；要么不裁，要么压缩一次重写前缀，不再逐轮滑动 |
| 员工无法创建 skill | `skills.py` 明确是 V1 stub（`load_skills` 返回 `[]`），也没有任何 skill 工具 | 新增窗口级临时 skill：`<data>/skills/<slug>/skill.json` + `SKILL.md`；`skill_create/list/delete` 工具；只认 `ctx.window_id`，下一轮注入该窗口 system prompt；程序员/前端/后端/主管可用，聊天/测试/审查/架构保持只读边界 |
| 气泡多一行空行 | 模型回复常以 `\n` 结尾，前端逐行转 `<br>` 后尾部多一行 | 管理员与员工两个视图都先 `replace(/\s+$/, '')` 再转行；流式最终消息同路径 |

skill 是“临时”的：只对创建它的工位可见，别的窗口拿不到；可随时 `skill_delete`；内容硬上限 8000 字符，注入总预算 6000 字符，避免一条大笔记挤掉对话。

基线：**993 passed / 4 skipped**（新增 6 条：窗口隔离/工具创建删除/注入/不滑动/工具注册/前端尾部裁剪）。

---

## 63. 管理员可改轮次上限（2026-10-31，`0.18.1`）

owner："询问轮次经常超上限，导致任务被终止，我们的管理员能改轮次上限吗？"

**能，但此前后端只做了一半**：`max_iterations` 是工位级参数（默认 25，范围 1~200），
控制台「工位参数」页和 `PATCH /api/windows/{id}` 都已支持；但 AI 管理员手里的
`window_update` 只暴露了 `compact_threshold` / `max_context_tokens`，所以管理员在对话里
改不了——这是接线缺口，不是权限设计。

修法：`window_create` / `window_update` 增加 `max_iterations`（1~200），与已有参数
**合并**而不是整包替换；越界由 `WindowManager._PARAM_RANGES` 拒绝并回人话。

边界：只影响**下一次任务**（运行中的任务仍用启动时的参数）；`max_iterations` 用尽时
run 标记为 `partial`，不是 `failed`，管理员可以调高后重试。别和项目层的
`iteration_service.max_rounds`（运营/迭代回合上限 20/50/100）混为一谈。

基线：**994 passed / 4 skipped**（新增：管理员创建/更新 `max_iterations`，并验证与
`compact_threshold` 合并不丢、999 越界被拒）。

---

## 64. 可靠任务内核 PR-1/2/3（2026-11-02，`0.19.0`）

owner：短期只用 Web，非 root 单独开关；按《问题报告与修改指南》把三个 PR 全做完。
**schema 23 → 24**，只增表/增列。

### PR-1 安全止血（Web-only）

- 网关默认 `127.0.0.1`；空白名单 fail-closed；`allow_all` 必须显式打开；
  token 用 `hmac.compare_digest`；非本机监听且无 token 直接拒绝启动。
- Web 非本机监听且 `auth_token/password` 都为空 → 拒绝启动。
- `_AdminGate` 不再无条件放行：`server_exec` 和不可逆 shell 命令逐次确认；
  `ToolRegistry` 的 `confirmed` 改为**一次重放后清除**，同一轮第二条危险命令仍需新审批。
- Shell 子进程 env 白名单（PATH/HOME/LANG/TERM 等），不再继承 `DOGBUDDY_*` 密钥。
- SSE 不再把长期 token 放 URL：`POST /api/events/ticket` 换 60 秒一次性 ticket，
  前端先换票再建 EventSource。

### PR-2 持久队列 / Outbox / 恢复

- 新表 `task_queue`、`outbox_events`；`runs` 增 `work_item_id/attempt/owner_pid/
  lease_until/heartbeat_at/dedupe_key`。
- `TaskQueue` 有界（默认 1000），`submit()` 返回 bool；入队先落库，启动恢复
  `queued`；出队标 running，完成/取消删除。
- EventBus 对 `job.* / worker.question / confirm.request / window.run_finished`
  等终态事件先写 Outbox 再投递；消费成功 ack，失败退避重试；启动 replay pending；
  关停先 drain 再取消。
- `RunRegistry` 启动只把 `running/paused/cancelling` 标 interrupted，`queued`
  不再一刀切；新增 `heartbeat()` 刷新租约。

### PR-3 Shadow 任务内核

- 新包 `dogbuddy/kernel/`：`store.py`（SQLite Repository）与 `intake.py`。
- 新表 `threads/triggers/work_items/mandates/subscriptions/resources`。
- Web 管理员消息进入旧路径前，先 best-effort 记 Trigger → Thread → WorkItem →
  Mandate → Subscription；**不接管执行、失败不影响回复**。
- `/healthz.kernel` 暴露 trigger/work item/queue/outbox 积压。
- 群组步骤补 `rt.session_lock`，不再绕过工位串行保护（report P1-07）。

**未在本次切换**：Router 真正接管路由、群组全面改走 `dispatch_run`、资源卡片/
`read_resource`、语义 Watchdog、GitHub/CI 主动 Trigger。这些是阶段 3-5 的后续，
当前 `kernel.shadow=true` 可随时回退到旧路径。

基线：**1003 passed / 4 skipped**（新增：网关/Web fail-closed、管理员危险门、
SSE ticket、shell env、Outbox 去重/ack、task_queue 恢复、trigger 去重、shadow
WorkItem/Mandate/Subscription、群组锁）。

---

## 65. 阶段 4：资源卡片 + 进展 Watchdog（2026-11-02，`0.20.0`）

owner：开始下一轮。短期仍只做 Web，非 root 保持单独开关。

### Resource 卡片（压缩不丢证据）

- schema 25：`resources` 增 `window_id/body`，`runs` 增 `last_tool/last_tool_ok/progress_at`。
- 压缩前 `Compactor._archive()` 把被丢弃的消息逐条写成卡片：
  `kind=message:role`、title=首行、summary=前 500 字、body=原文（单条上限 50k，单次最多 40 条）。
- `ContextBuilder` 只内联最近 8 张卡片的摘要，不把全文塞回 prompt；
  提示模型用 `read_resource(resource_id, offset)` 按需翻旧证据。
- 新工具 `read_resource`（只读、限本工位）：分页返回，带 `next_offset`。
- 程序员/前端/后端/主管/测试/审查/架构可用；聊天角色仍保持无文件工具边界。

### 进展 Watchdog（只看，不杀）

- `AgentLoop` 每次迭代前和每次工具调用后调 `ctx.extra["progress"]`；
  `WindowManager` 把它接到 `RunRegistry.progress()`，写
  `progress_at/last_tool/last_tool_ok/iterations`。
- `RunRegistry.stalled(300s)` 只读扫描 `running/paused` 的陈旧进展；
  `Watchdog` 每 60 秒跑一次，首次发现写审计 `watchdog:stalled` 并发
  `run.stalled` 事件；**不自动杀、不重试、不扩权**。
- `/healthz.watchdog` 暴露 `stalled/alerted`；群组按 `phase/step_no` 更新也算进展，
  避免长步骤被误报。

基线：**1008 passed / 4 skipped**（新增 5 条：资源窗口隔离/分页、压缩前归档、
上下文只注入摘要、run 进展与 stalled、Watchdog 只告警一次）。

---

## 66. 统一执行入口 dispatch_run（2026-11-02，`0.21.0`）

owner：继续。目标是把“人工/Cron/组长派活/主管指令”收到一个入口，先统一**执行语义**，
不激进收窄 Router。

- `kernel/domain.py`：`RunRequest`、`RunHandle`（status/cancel/wait）。
- `WindowManager.dispatch_run()`：校验工位 → 建 Run(queued) → 持久入队 → 返回 Handle；
  入队失败把 Run 收成 failed，杜绝“显示运行但没有执行者”。
- `dispatch_manual()`：改走 `dispatch_run()`；`POST /api/windows/{id}/dispatch`
  现在返回 `run_id/work_item_id`，队列满回 503（不再假装已排队）。
- `dispatch_and_wait()`（Cron/组长）与 `dispatch_pending()`（member 不等待）改走
  同一入口；删除重复的 `_child_run()`。
- `SupervisionService._dispatch()` 有统一入口就走，旧测试桩回退 `dispatch`。
- 仍未收口：`GroupManager` 的成员步骤仍是直接 `AgentLoop`（已持有 session_lock），
  Router 仍走旧管理员路径——下一轮再做 DAG/dispatch 化。

基线：**1010 passed / 4 skipped**（新增 2 条：dispatch_run 建 run+持久任务、未知工位拒绝）。

---

## 67. 群组步骤队列化（2026-11-04，`0.22.0`）

owner：继续。目标是不再让 `GroupManager` 直接启动 `AgentLoop`，成员步骤必须经过工位
队列/session_lock，同时保留成员 ctx、流式输出、超时和 step run 台账。

- `WindowManager.dispatch_group_step()`：把群组一步作为**队列内自定义执行体**投递；
  `TaskItem.meta["ephemeral"]=True`（闭包不能跨重启，不写 task_queue）；
  队列 worker 在 `session_lock` 内执行 factory，返回 future + RunHandle。
- `_execute_inner` 优先消费 `_custom_runners`，群组步骤不会再落进默认 PromptRunner。
- 群组只负责构建 `loop/ctx/step_prompt`；`workspace_override/channel_mute` 改为**拿到
  执行权后**再设置，避免等待期间污染前一个正常任务。
- 超时会 `RunHandle.cancel()` 真正停掉队列里的这一步，而不是只放弃等待。
- 每步有独立 run_id，写进 `steps[]`；`_report_manual_run` 跳过 group_step。
- `dispatch_group_step` 自动补起队列 worker；`_ensure_worker` 在 event loop 变化时
  重建 worker/Event（测试与嵌入方会换 loop，旧 worker 绑在关闭的 loop 上）。

服务器全量（不是本地）：**1012 passed / 2 skipped**（Linux 下 2 条平台跳过）。
仍未收口：Router 真正接管路由。

---

## 68. Router Fast Path（Shadow，2026-11-05，`0.23.0`）

按《下一步修改建议》的 M1 做**只记录、不接管**的一层，schema 26。

- schema 26：`router_decisions` 表；`work_items` 增
  `origin/review_required/review_status`；`runs` 增 `reviewed_run_id`。
- 历史 WorkItem 全部标 `origin='shadow'`；Router 的 `/continue` 只恢复
  `origin!='shadow'` 的开放任务，避免把历史闲聊当待恢复任务。
- `ShadowIntake` 只记 Trigger/Thread，**不再每条聊天都建 WorkItem**；
  WorkItem 由 Router 的 `/task` 决定。
- 新增 `KernelRouter` Fast Path（不调 LLM）：
  `/task` → create；`/continue` → resume；`/cancel` → cancel；
  `/status` → status；其他 → chat；空消息 → ignore。
- `router_decisions` 以 `trigger_id` 幂等；同一秒重复投递只一条 decision。
- Web `chat.py` 只调用 Router（Router 内部 intake），AdminService 去掉重复 intake。
- `kernel.route`：`off|shadow|explicit|auto`，默认 `off`；0.23.x 只有
  `shadow` 生效，`explicit/auto` 仍按 shadow 记录。
- 终态事实：`run.finished` 加入 Durable Topics；`window.run_finished` payload
  补 `run_id/work_item_id`。
- `/healthz.router` 暴露 `mode/decisions`。

服务器全量：**1018 passed / 2 skipped**（新增 7 条 Router 测试）。
仍未做：`/task` 真正 dispatch、Mandate 校验、Review 闭环、缓存诊断。

---

## 69. Router 显式任务接管（2026-11-05，`0.23.1`）

M2：只对明确命令真正执行；普通聊天仍走旧管理员路径。

- `kernel.route=explicit|auto` 时：
  - `/task <目标>`：选队列最短的非 admin/supervisor/chat 工位 → 建 WorkItem
    （origin=router）→ 建 active Mandate（workspace/read,write,exec）→
    `dispatch_run()`；立即返回 `work_item_id/run_id`；
  - `/continue [文本|wi-id]`：复用原 WorkItem 再派 Run；尾随文本作为追加说明，
    只有 `wi-/rd-` 前缀才当 ID；
  - `/cancel`：取消指定/任务当前 Run；
  - `/status`：返回 WorkItem/Run 状态；
  - 普通聊天：`handled=False`，继续旧路径。
- `kernel.route_conversations`：显式接管的 Web 会话白名单；空 = 全部。
- `dispatch_run(work_item_id=...)` 必须有 active Mandate，否则拒绝；
  管理员 `window_dispatch` 在 explicit/auto 下被拒绝（返回人话），不能绕过 WorkItem。
- Web chat 命中 handled 决策时**直接返回**，不再调用 AdminService，杜绝双执行。
- Shadow 仍只记录；没有工位时 Shadow 也保留候选 WorkItem，explicit 则明确要求先建工位。

服务器全量：**1025 passed / 2 skipped**（新增 7 条 explicit 测试）。
仍未做：自然语言路由、Review 闭环、缓存诊断。

---

## 70. Review Shadow + reviewer 硬只读（2026-11-05，`0.24.0`）

按建议工作流 B 先做“看见并记录”，不阻断交付。

- schema 27：`review_requests`（run_id UNIQUE 幂等）、`review_findings`。
- `ReviewService` 订阅 `run.finished`（已在 Durable Topics）：
  - 仅根 Run、`done/partial`、`review_required=1`、非 review/group_step；
  - 创建请求 → 没有 reviewer 工位则 `waiting_human`，**绝不默认 PASS**；
  - 配置了 `review.window_id` 则派一个 `origin=review` 的只读 Run；
  - reviewer Run 结束后解析 JSON verdict；PASS/FAIL/解析失败分别记录，
    **shadow 只改 `review_status`，不改 WorkItem 交付状态**。
- Router 的 `/task` 创建 WorkItem 时置 `review_required=1`。
- `worker_reviewer` 真正硬只读：移除 `shell/window_memory_write/todo写`，
  `default_mode=PLAN`；保留 read_file/glob/grep/web_fetch/run_status/read_resource。
- `/healthz.review` 暴露 mode/requests/waiting。
- 配置：`review.mode=off|shadow`、`review.window_id`、`review.reviewer_model`。

服务器全量：**1030 passed / 2 skipped**（新增 5 条 Review 测试）。
仍未做：enforce（FAIL 阻断/返工）、受限 run_tests、自然语言路由、缓存诊断。

---

## 71. Review enforce + 受限 run_tests（2026-11-05，`0.25.0`）

Review 从“只记录”升级到可选的强制闭环；生产仍默认 shadow。

- 新工具 `run_tests`：只执行 `review.test_commands` 白名单里的命令，
  `shlex` 拆参数、`create_subprocess_exec` 不走 shell、env 白名单；
  输出截尾 12k，超时上限 600s；未配置/越界一律失败。
- reviewer 角色加入 `run_tests`，仍然没有 `shell/write/edit`。
- `review.mode=enforce`：
  - PASS → WorkItem `done`、`review_status=passed`；
  - FAIL → `changes_requested`，把 blocking findings 回给原工位返工；
  - 同一 WorkItem 最多 `review.max_rework` 次（默认 1），超过转
    `waiting_human`，不无限返工；
  - reviewer 缺失/超时/JSON 解析失败 → `waiting_human`，绝不默认 PASS；
  - reviewer 的 FAIL 无 findings、PASS 带 blocking finding → 视为解析失败。
- shadow 行为保持不变：只改 `review_status`，不阻断交付。
- `review.test_commands` 默认空；先填例如 `["pytest -q"]` 再开 enforce。

服务器全量：**1034 passed / 2 skipped**（新增 4 条 enforce/run_tests 测试）。
仍未做：owner 人工放行入口、自然语言路由、缓存诊断。

---

## 72. Review 人工放行 + 记录 UI（2026-11-05，`0.25.1`）

- `ReviewService.override(review_id, actor, reason)`：只允许
  `failed/error/waiting_human` 的请求；必须填 reason；请求转 `overridden`，
  WorkItem `done` + `review_status=overridden`；写审计并发 `review.overridden`。
- 新 API：
  - `GET /api/reviews?status=&limit=`；
  - `GET /api/reviews/{id}`（含 findings/work_item）；
  - `POST /api/reviews/{id}/override` `{reason, actor}`。
- 运行抽屉新增“AI 审核待处理”分组：显示 failed/error/waiting_human，
  可点“人工放行”并填写原因；前端 API 封装 `A.reviews`。
- 不改变 enforce 语义：人工放行是显式兜底，不能替代不可逆操作审批。

服务器全量：**1035 passed / 2 skipped**（新增 1 条 override 测试）。
仍未做：自然语言路由、缓存诊断、Review 详情独立页面（当前在运行抽屉里）。

---

## 73. Router auto + 缓存请求形状诊断（2026-11-06，`0.26.0`）

### Router 慢路径

- `kernel.route=auto` 时，Fast Path 判为 `chat` 才调用一次 Router LLM；
- 输出结构化 action/confidence；`create_task` 置信度低于 0.75 一律转 `ask`，
  不猜、不建任务；
- `resume_task` 第一版只回“请用 /continue”，避免自然语言指错任务；
- 分类失败回退 chat；普通聊天仍走旧 AdminService。
- Web `/api/admin/chat` 改用 `route_web_async()`；非 auto 模式行为不变。

### 缓存诊断 + 稳定前缀

- schema 28：`cache_diagnostics`（system/dynamic/prefix/tool 哈希、model、
  cache 命中、reset_reason）。
- AgentLoop 每次 LLM 调用前调用 `ctx.extra["on_request_shape"]`；
  WindowManager 计算哈希并落库，不改变请求。
- `cache.runtime_snapshot=true` 时，ContextBuilder 把 global/window memory、
  skills、compaction facts、resources、workstation 从首个 system 拆到第二条
  RuntimeSnapshot；稳定角色提示保持在首个 system。
- 默认关闭；开启后角色前缀稳定，但历史部分仍可能因快照变化失效（下一阶段再做
  “快照只追加”）。
- `/healthz.kernel.cache_diag` 显示最近一条请求形状。

**测试暂缓**：按 owner 要求本轮不跑测试；先完成代码，下一轮统一服务器回归。
仍未做：Review 独立详情页、RuntimeSnapshot 只追加、QQ 并发、外部 Trigger。

### 73.1 已补回归（`0.26.1`）

- 服务器全量 **1040 passed / 2 skipped**；新增 auto/阈值、runtime snapshot、cache diag 测试。
- 线上 `auto` 实测发现：闲聊也调用 Router LLM，聊天 90s 超时；增加“任务样文本”门
  （帮我/修复/实现/测试/部署等关键词或 >80 字才进慢路径），闲聊直接走旧路径。
- `cache.runtime_snapshot=true` 与 `kernel.route=auto` 已在生产开启（仅 default 会话）。

### 73.2 Review 独立页（`0.26.2`）

- 左侧导航新增「审核」；`/api/reviews` 列表、状态、verdict、摘要；
- 待人工请求可直接填写原因人工放行；
- 运行抽屉里的审核分组保留作为快捷入口；
- 前端 bundle 重新生成，`audit_ui.py` 通过。

### 73.3 Review 全链路验证（`0.26.3`）

- 临时 workspace `/tmp/review-demo` + demo worker/reviewer，真实跑通
  `/task → Worker → run.finished → ReviewRequest → Reviewer`。
- 发现 reviewer 的 JSON 结论超过 `runs.summary` 的 2000 字上限，被截断后
  `parse_verdict` 无法解析，Review 落到 `error`。
- 修复：只对 `kind=review` 的 Run 放宽 summary 上限到 20000，普通运行仍 2000。
- 未改变“解析失败不 PASS”的原则。
- 第二次验证发现还有 `_execute` 的 800 字预截断；最终改为 review 任务 20000、
  普通任务 800，并把 `review_id` 放入 TaskItem.meta。

---

## 74. QQ 最小 ingress 适配（2026-11-07，`0.27.0`）

报告结论是“下一步不加功能，先修缓存/Router/Review 边界”；本次按 owner 要求
只做 QQ 的最小入口，不新增第二套执行链：

- `ShadowIntake.accept_message(source, external_id, kind, ...)`：Web / OneBot 共用
  Trigger/Thread 落库；`accept_web` 只是它的包装。
- `KernelRouter` 支持 `source/session_kind/title`；`route_conversations` 支持
  `qq:*` 这类前缀通配。
- Gateway `Router` 增加可选 `kernel_router`：QQ 消息优先走
  `route_web_async(conversation="qq:<session>")`，`/task` 等复用 WorkItem /
  `dispatch_run`；未命中或 Router 异常回退旧 AdminService。
- 每个 QQ session 一条串行队列，避免一个慢回合阻塞其他私聊/群；不引入
  mailbox 持久化、多账号或外部 Trigger。
- 默认不改变生产行为：`route_conversations` 仍只有 `default`；QQ 要用 Router
  需显式加入 `qq:*`。
- 未做：QQ 官方 API、多 Thread 并发、外部主动 Trigger；这些不在本轮。

### 74.1 `/api/gateway/status` 反映 QQ Router（`0.27.1`）

- 不再写死 `routing=admin_only`；返回 `kernel_route / qq_router`。
- 只有 KernelRouter 非 off 且 `qq:*` 命中时显示 `kernel+admin`，否则仍 `admin_only`。
- 生产 gateway 仍 disabled；需要 NapCat + `gateway.enabled=true` + `qq:*` 才实际接入。

---

## 75. 缓存诊断 P1（2026-11-07，`0.28.0`，schema 29）

按复核报告 PR-C1 先修测量，不改请求布局：

- `cache_diagnostics` 新增 `prev_id/request_hash/shared_prefix_messages/
  first_changed_index/first_changed_role/message_hashes/dynamic_parts_json`。
- 每次请求保存每条消息短哈希，与同工位上一次请求算**最长公共前缀**；
  `prefix_hash` 改为公共前缀哈希。
- `reset_reason` 自动归因：`memory_changed / skill_changed / compaction /
  resources_changed / model_switch / tool_order_changed / history_changed /
  history_rewritten / system_changed / first_request`。
- `system_hash` 只算稳定角色提示；`dynamic_hash` 单独算动态块；
  `dynamic_parts_json` 保存 memory/skills/compaction/resources/workstation 分项哈希。
- `cache.diagnostics=false` 真正关闭 shape hook。
- AgentLoop 响应后回填 `cache_hit/cache_miss`。
- `prune_history()` 清理 `cache_diagnostics`。

### 75.1 RuntimeSnapshot append-only（`0.29.0`，schema 30）

- 新增 `runtime_snapshots`：content_hash / content / before_message_id /
  superseded_by / created_at。
- 快照不再作为历史前的第二条 system；改为 user 消息，锚定在**当轮 user 消息之前**。
- 动态内容 hash 不变不追加；变化才追加一条，旧快照保留并标 `superseded_by`。
- 同一快照内容不重复；压缩后锚点丢失时退化为“最新快照在历史前”。
- `cache.runtime_snapshot=true` 才启用；无 snapshot_store 的单测/嵌入保留旧布局。
- 测试覆盖：同内容两轮只追加一次；memory 变化旧前缀不变、只多一条快照。

### 75.2 Router 边界 P1（`0.30.0`）

- `ShadowIntake` 只看 `kernel.enabled`，不再被 `kernel.shadow=false` 关掉；
  `shadow` 保留为废弃别名，接管行为由 `route` 决定。
- Router 候选工位必须可执行：
  - 显式排除 `worker_reviewer/worker_architect/worker_chat`；
  - 按角色 `can_deliver_alone` 或 `write_file/edit_file/shell` 判断；
  - 只有 reviewer 工位时 `/task` 返回“没有可用的员工工位”，不创建 WorkItem。
- 测试覆盖：`shadow=false` 仍启用 intake；reviewer-only 拒绝派活。

### 75.3 Review 可靠性（`0.31.0`）

- 状态门禁：reviewer run 不是 `done` 时，即使 summary 含 `PASS` 也只转
  `waiting_human`，绝不标记 done。
- 重启恢复：`start()` 扫描 `queued/running` review，统一转 `waiting_human`。
- wall-clock 超时：`review.timeout_s`（默认 1800）到点取消 reviewer run 并转人工。
- `run_tests` 超时改为杀进程组（复用 `_spawn_kwargs/_kill_process_group`），
  不再只杀父进程。
- 删除死配置 `review.reviewer_model`；DB 历史列保留兼容。

### 75.4 QC drift 冷启动（未发版，待批量发布）

- `_ALERTED` 不再用 `0.0` 表示“从未告警”；首次超阈值必须立即
  `new_alerts`，不会因 `monotonic() < cooldown` 被误判为冷却。
- 新增回归：monkeypatch `monotonic` 为 10 秒，第一次 drift 仍告警。
- 服务器全量 **1057 passed / 2 skipped**。
- 按 owner 要求，本轮不升版本、不部署；生产仍为 0.31.0。

### 75.5 缓存诊断查询 API（未发版，待批量发布）

- `GET /api/cache/diagnostics?window_id=&limit=`：最近请求形状 + reset_reason。
- `GET /api/cache/diagnostics/summary`：样本数、hit/miss、命中率、原因分布。
- 只读，不增加缓存写入；用于定位“为什么没命中”。
- 服务器全量 **1058 passed / 2 skipped**。


## 76. 可靠性 / 安全 / 桌面 Harness 大修（2026-12-14，`0.32.0`）

针对线上事故与三份独立审计（后端 / 前端 / QA-运维）的整合修复。不升 schema（仍为 30），
`__version__` 待发布时统一升到 `0.32.0`。

### 76.1 运行台账 / 群组步骤（线上 r-06ddaab1 泄漏）

- `_custom_runners` 提前 return 绕过 runs 终态收尾 → 终态统一移到 `_execute` 的
  正常/取消/异常三条路径（`_finish_task_run`）；步骤 Run 摘要回退 `AgentResult.content`、
  回写 iterations/last_tool。
- `RunRegistry.finish` 幂等；父运行结束时把仍 live 的子运行自动对账为
  `interrupted`（父 cancelled 则 `cancelled`）并写 `run:orphan_child` 审计。
- 新增 `RunRegistry.reap_stale()` + 60s 自愈循环：只收「租约过期且不在内存活跃集」
  的账面僵尸行（不杀正在跑的任务；内存活跃集里的长调用不受影响）。
- `_run_terminal` 读取 `RunnerResult.meta.stop_reason`：`max_iterations` → `partial`
  + `max_iterations_reached`（不再谎报 done）；`loop_detected` → failed。

### 76.2 AgentLoop 重复调用熔断（管理员空转 10 次 context_view）

- 同一工具签名 + 同一输出连续达到 `guard_threshold` 次 → 注入 `LOOP-GUARD`；
  第二次再触发 → 直接 `stop_reason=loop_detected` 收尾（不再烧到 max_iterations）。
- 新增 `tests/test_loop_repeat_guard.py`。

### 76.3 Router / 人工派单解耦

- 删除 `dispatch_manual` 的全局「Router 接管中」阻断：`route=auto/explicit` 只约束
  会话入口，管理员 `window_dispatch`、控制台派单、`run_retry` 始终可用。
- 运行时配置改为 `kernel.route=explicit` + `route_conversations=[]`：`/task` 在所有
  会话显式生效，普通对话仍走管理员，不再静默 auto 建任务。

### 76.4 Review 可用化

- `ReviewService` 始终订阅 `run.finished`：mode=off / 无需审核时也收口 WorkItem
  （done/failed/waiting_human），修复「永久 working」与 `/continue` 误恢复。
- 审查员必须 `role=worker_reviewer`、不是执行者本人、工作区一致，否则 waiting_human。
- shadow 模式下 WorkItem 也标记 done + review_status；enforce 派发失败转 waiting_human。
- `REVIEWER_SYSTEM_PROMPT` 与 review prompt 对齐为 JSON-only（移除不存在的 shell）。
- `review.waiting_human` → ReportService 通知管理员对话；reviewer/rework run 不再被
  `_report_manual_run` 误报为 JOB_COMPLETED。
- `run_tests` 跨平台命令解析（Windows 保留反斜杠、剥离成对引号）。

### 76.5 定时任务可信化

- `set_enabled(True)` 以**当前时间**重算下一次运行；过期 once 不重放（保持停用）。
- `mark_failure` 自动停用写 `job:auto_pause` 审计；once 失败 → `terminal_failed`
  → 强制触达用户；web/admin pause/resume 记录 actor 与 reason。
- `/api/overview.jobs[].last_status` 填真实最近运行状态。

### 76.6 安全

- 新增 `dogbuddy/redact.py`：配置密钥收集 + 通用凭据形状（YAML/JSON/query/header/sk-）；
  DB 消息 / 审计 / job_runs / compaction / kernel JSON / run prompt/summary、
  admin SSE 工具回执统一脱敏；日志 handler 与 uvicorn 日志挂过滤器。
- 安全响应头中间件：CSP（script-src 'self'，无 unsafe-eval）、X-Frame-Options DENY、
  nosniff、Referrer-Policy、Permissions-Policy；API `Cache-Control: no-store`。
- `/api/auth/status`；open mode（本地无 token）免登录；`/healthz` 增 mode/auth_required/
  llm_configured/features/mcp/hooks；`/api/overview` 增服务端可信统计（24h 成功率、
  今日运行、LLM 调用/成本、启用任务数、待决/审核数）。
- `scripts/scrub_secrets.py`：存量 DB + 日志脱敏（dry-run/--apply、先在线备份）。
- 脱敏脚本检测到 `dogbuddy.main` 运行中会拒绝 `--apply`（必须先停服务，避免
  在线批量改库与重启/恢复竞争；2026-12-14 部署时踩过一次 WAL 删除竞态）。
- 线上事故凭据（LLM key / web token / web password）已轮换；旧值作废并清理历史。
- `manage.py update` 增加版本防降级：目标版本低于当前时拒绝（需显式
  `--allow-downgrade`）；避免 GitHub 远端暂时落后时自动更新把线上降回旧版。
- AUTO 模式写入仍受工作区边界约束；WindowManager 模式枚举严格校验（BUILD/PLAN/AUTO）。

### 76.7 能力补齐

- **MCP 端到端**：新增管理员 `mcp_call` 工具（`ADMIN_TOOLS` + system 作用域），
  无工具时列出可用 MCP 工具；`McpConfig` 进 YAML，DB config 可覆盖；
  `/healthz.mcp` 暴露 servers/tools。
- **Hooks**：`dogbuddy/hooks.py` + `hooks` 配置（webhook / command，`event` 精确或
  `prefix.*`/`*`，超时、脱敏 payload、审计、子进程 env 过滤）；`/healthz.hooks`。
- **多模型 profiles**：新增 `cheap` 配置套（模型目录里的 sensenova 免费档）。

### 76.8 前端 Harness 重构

- 16 项导航收敛为 6 大区域 + 设置；旧 16 个 view id / section / TITLES / renderView
  全保留（子导航 + 命令面板 + `#/view?k=v` 深链 + 浏览器前进后退）。
- 新增 `harness.js` / `harness.css`：命令面板（Ctrl/⌘+K）、通知中心 + 桌面通知、
  总览 Hero（目标 → 对话草稿）、对话右侧上下文面板（用量/运行/待决）、
  本地工作区选择器、本地终端、运行环境菜单与服务器切换、PWA 安装引导。
- 修复：`views-runs.js` / `views-reviews.js` 误用 `global.U/A`（整页静默失效）；
  `.chat-tools` 工具栏/工具卡同名冲突（改 `.chat-toolbar`）；assistant 角色标签；
  中文 IME 回车误发；移动端 390px 横向溢出；总览数字口径；快速开始横幅传参反转。
- 可访问性：`--tx-3/--tx-4` 提对比度、`:focus-visible`、移动端 44px 触控目标、
  toast `aria-live`、顶栏移动端收敛。
- PWA：`manifest.webmanifest` + `sw.js`（根作用域、只缓存静态壳、API 永不缓存）+
  图标 192/512/maskable/apple-touch；`/sw.js` 带 `Service-Worker-Allowed: /`。
- 构建：`fingerprint.py` 按 LF 归一后算哈希（Windows/Linux 一致）；bundle/HTML 写回 LF；
  `audit_ui.py` 新增 `global.U/A` 门禁；`test_frontend_wiring.py` 新增指纹一致性、
  别名、工具栏/工具卡隔离断言。

### 76.9 部署 / 桌面

- `manage.py desktop`（--no-browser/--browser/--server）：启动本地服务 + `--app` 独立窗口；
  `manage.py` 启动时自动 re-exec 到 venv；`start-desktop.cmd` / `start-desktop.sh`。
- 修复 systemd `DOGBUDDY_CONFIG` 与 install.sh 路径不一致；Windows install.ps1 写
  Windows 默认路径 + local_terminal；README 增桌面/双形态说明与 `docs/DESKTOP.md`。
- 部署前运行 `scrub_secrets.py` 清理 3923/3657/502 等历史消息与访问日志；
  轮换 web token/password；恢复巡检任务（修复后的 resume 不再补跑）；创建
  `baipiao-reviewer`（worker_reviewer / /opt/baipiao / PLAN）并配置 review 测试命令。

## 77. 审批策略简化：自动审批 / 全部权限（2026-12-23，`0.33.0`）

### 77.1 问题（线上实测）

12-23 20:21–20:24 的 4 分钟里，管理员对话产生了 **23 次 `approval:approved`**，全部是
`server_exec`：每次 `ls` / `grep` / `curl` 都要在「待决」里点一次「批准」，人一离开就卡住
（`_AdminGate` 对 server_exec 一律 needs_confirm；worker 侧则每次走逐级审批/托管代审/待决）。
同时「设置 → 审批设置」卡片只写不读：`ConfigService.dump()` 只回 `report.default_strategy`，
`approval.allowlist` / `escalation_review` 保存后永远读不回来，用户只能靠猜或改库。

### 77.2 方案：一条显式策略，而不是维护清单/正则

新增 `approval.mode`（DB `approval.mode` 优先，YAML `approval:` 回退）：

| mode | 行为 |
|---|---|
| `manual`（默认） | 维持现状：危险/不可逆/宿主机命令 → 逐级审批/托管代审/待决人工点批准 |
| `auto`（自动审批） | 所有原本需要确认的操作自动放行并写 `approval:auto_approved` 审计（含不可逆、`server_exec`）；工作区边界、PLAN 只读、无人值守 AUTO 限制、ServerPanel 文件保护、作用域裁决不变 |
| `full`（全部权限） | = auto + shell 越界 + 文件工具（read/write/edit/glob/grep）越界 + 允许无人值守 AUTO；**仍**禁止改 ServerPanel 文件、越权作用域、绕过 PLAN 只读 |

实现：
- `PermissionGate`：`auto/full` 时把确认类操作统一返回 `needs_confirm`，由 `AgentLoop._approval_flow`
  **优先**自动放行并审计（不再进 router/reviewer/待决）；`full` 额外放开工作区外写（`confirmed` 重放）、
  无人值守 AUTO；ServerPanel 与 PLAN 红线前置。
- `_AdminGate` 保持"每次 server_exec 都要确认"的门；自动审批在 loop 侧放行并留痕，因此管理员
  与员工共用一套策略，不会误伤管理员手动模式的安全性。
- `approval_mode` 加入 `WINDOW_PARAM_KEYS` / `effective_params`（默认空 = 继承全局）；工位/项目可覆盖；
  `WindowManager.params_for` 注入解析后的值，`WindowManager._execute` 写入 `ctx.extra["approval_mode"]`。
- `AgentLoop._approval_flow`：`auto/full` 在逐级路由/托管代审/问 owner 之前自动重放，审计 detail 带 `mode=`。
- `shell_guard.is_elevated`：`trust=elevated` **或** `approval_mode=full` 才允许越界 shell；
  `file_ops` / `search_ops` 的 workspace resolver 仅在 `full` 放行越界（PLAN 写拦截在 gate 先发生）。
- `ConfigService.dump()` 暴露 `approval.mode / allowlist / escalation_review`（修复设置卡只写不读），
  未写 DB 时回退 YAML `approval:` 默认。
- 安全：`auto/full` 均留审计；`full` 需要 UI 二次确认；ServerPanel 文件、作用域、PLAN 只读仍是硬拒绝。

### 77.3 前端

- 设置 → 审批设置：顶部新增「审批策略」下拉（人工审批 / 自动审批 / 全部权限）+ 当前策略提示；
  放行清单与托管代审收进「高级（仅人工审批模式生效）」折叠区，不再让用户先填正则清单。
- 待决事项页：顶部新增策略快捷条（当前策略徽标 + 三个一键切换按钮），**待审批条目可一键
  「批准全部待审批（N）」**；切换 full 时弹二次确认；普通提问类待决不会被批量误批。
- 工位：新建工位表单新增「审批策略」；工位参数面板新增审批策略行（跟随全局/人工/自动/全部权限）；
  工位卡片与详情显示「自动审批」/「全部权限」徽标（effective_params 解析后）。
- 修复设置卡「只写不读」后，保存刷新仍能看到真实生效值。

### 77.4 测试

- 新增 `tests/test_approval_modes.py`（10 条）：配置解析/覆盖、dump、WindowManager 注入、
  gate 边界与红线、loop 自动审批审计、管理员 `_AdminGate` + auto、full shell/文件越界、
  auto 不放宽边界、PLAN/ServerPanel 保护。
- `tests/test_frontend_wiring.py` 新增审批 UI 接线断言。
- 既有 `test_approval*` / `test_server_exec_confirm` / `test_t74_trust_switch` 全部保持通过。
- 本地全量：**1104 passed / 4 skipped**；`audit_ui --strict`、`rebuild-bundles --check`、
  指纹测试通过；审批 UI（待决页快捷条 / 批量批准 / 设置卡 / 工位参数与徽标）本地 Playwright 通过。

### 77.5 上线（2026-12-23）

- 线上 `0.33.0` / build `809dd84`（server commit；tree `a158224…`；GitHub `main` `9aa3938` 同 tree）；schema 30。
- 线上 `approval.mode=auto`；3 个工位（tdshogi-admin/dev/reviewer）`effective_params.approval_mode=auto`；
  `pending=0`。`escalation_review` 仍为 true（仅 manual 生效，auto 下不参与）。
- 实测管理员对话「用 server_exec 执行 ls /opt」：**4.6s 返回**、未产生待决；
  审计：`approval:auto_approved`（`mode=auto`，irreversible=True）→ `tool:server_exec` executed。
- 线上 Playwright：总览工位卡/工位列表显示「自动审批」徽标，待决页快捷条 active=自动审批，
  设置页 `approval.mode=auto`，0 console error。
- 备份：`/var/lib/dogbuddy/backups/pre-033/`（config + online DB）；回滚需同时回退代码/配置/DB。
