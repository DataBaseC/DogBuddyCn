# 本地桌面 Harness（Local Desktop）

同一套代码、同一个前端，有两种形态：

| 形态 | 启动方式 | 适用 | 终端/本地目录 |
|---|---|---|---|
| **服务器控制台** | `manage.py start` / 面板托管（`web.host=0.0.0.0`） | 远程多人/定时任务/群组 | 默认关闭 |
| **本地桌面 Harness** | `python manage.py desktop`（或 `start-desktop.cmd` / `start-desktop.sh`） | 本机工作区、个人 Agent 工作台 | 自动开启（loopback） |

## 1. 一键进入桌面

```bash
# 项目根目录；会自动检测 .venv / %LOCALAPPDATA%\dogbuddy\venv 并 re-exec
python manage.py desktop

# 只启动本地服务，不开窗口
python manage.py desktop --no-browser

# 用独立窗口打开远程控制台（不要求本机跑服务）
python manage.py desktop --server http://<your-server>:9999

# 指定浏览器：edge | chrome | brave（默认自动探测 Chromium 系）
python manage.py desktop --browser edge
```

Windows 可直接双击项目根目录的 `start-desktop.cmd`。行为：

1. 读取配置；若本地服务未运行则按 `manage.py start` 拉起并等待 `/healthz`；
2. 用 Edge/Chrome 的 `--app=<url>` 打开独立窗口（独立 `--user-data-dir`，像桌面应用）；
   Chromium 浏览器都不存在时退回默认浏览器；
3. 服务进程与现有 `manage.py start/stop/logs/status` 完全一致；关闭窗口不会停服务。

> 没有配置 `web.auth_token` / `web.password` 且监听 loopback 时，控制台**免登录**直接进入；
> 远程服务器仍会先显示登录层。

## 2. 本地能力（仅 local / desktop 生效）

服务端按 `web.host` 与 `DOGBUDDY_DESKTOP` 判定形态，接口再做一次守卫：

| 接口 | 作用 | 远程服务器 |
|---|---|---|
| `GET /api/harness/info` | 形态、版本、允许的工作区根、终端开关 | 可读（只读信息） |
| `GET /api/harness/dirs?path=` | 本地目录选择器 | 403 |
| `POST /api/harness/open-workspace` | 选一个本地目录 → 复用/创建同名工位 | 403 |
| `POST /api/harness/exec` | 本地终端：在工作区根内执行命令（超时 120s、输出 40KB） | 默认 403 |

要点：

- 终端/目录选择仅在 **loopback 绑定**（`web.host=127.0.0.1`/`localhost`/`::1`）、
  `DOGBUDDY_DESKTOP=1` 或配置 `web.local_terminal: true` 时开启；
- `exec` 的 `cwd` 必须位于已登记的工位/项目/数据目录之内；子进程环境经白名单过滤，
  **不会继承 `DOGBUDDY_*` 密钥**；每次执行写审计；
- 远程服务器若确实要开终端，在 `config.yaml` 显式设置 `web.local_terminal: true`（有风险，自担）。

## 3. 前端 Harness 外壳

- **7 个主区域**：工作台 / 工位与团队 / 任务与运行 / 审核与待决 / 文件与终端 / 模型与成本 / 设置；
  16 个旧视图保留在子导航、命令面板与深链中（`#/chat`、`#/windows`、`#/files?workspace=...`）。
- **命令面板**：`Ctrl/⌘ + K` 或点顶栏搜索框。可跳转视图、切换会话/工位，或执行新建工位/任务、
  运行中心、打开工作区、本地终端、通知中心、切换服务器、安装桌面应用、刷新、退出登录。
- **通知中心**：顶栏铃铛 + 桌面通知（需 HTTPS 或 localhost 授权）。覆盖管理员汇报、
  运行失败/部分完成/卡住、任务失败、审核转人工、待决事项。
- **总览 Hero**：直接写目标 → 自动填入对话输入框（不自动发送）。
- **对话右侧上下文面板**：上下文用量、正在运行（可停止）、待决事项、快捷操作。
- **本地工作区**：顶栏文件夹按钮或 Hero 入口；选目录会创建同名工位并跳到文件视图。
- **本地终端**：顶栏终端按钮；支持历史、清屏、工作目录选择。
- **PWA**：`manifest.webmanifest` + `sw.js`（只缓存静态壳，`/api` 永不缓存）。可安装为独立应用；
  HTTP 远程地址不是安全上下文，浏览器不会提供安装/通知，此时请用 `manage.py desktop --server ...`。

## 4. 安全注意事项

- 服务器形态（公网）**不要**打开 `web.local_terminal`；服务器面板/终端能力应由 ServerPanel 控制。
- 本地桌面默认监听 `127.0.0.1`；不要把本地配置的 `web.host` 改成 `0.0.0.0` 后直接暴露公网。
- 长期凭据不要进仓库/文档/聊天：`config.yaml`、`_tmp_*`、`.env` 已在 `.gitignore`；
  消息/审计/日志写入前会做密钥脱敏（`dogbuddy/redact.py`），历史数据可用
  `python scripts/scrub_secrets.py --config /etc/dogbuddy/config.yaml --apply` 清理。
- 浏览器访问远程控制台应走 HTTPS 反代（或 VPN/SSH 隧道）；HTTP 明文下登录口令与 token 可被链路窃听。
