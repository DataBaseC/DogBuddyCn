/* ============================================================
   DogBuddyCn Harness · harness.js (v0.32.0)
   桌面/服务器双形态外壳：
     · 环境识别（/healthz + /api/harness/info）与顶栏状态
     · 命令面板（Ctrl/⌘+K）：7 区域 / 16 视图 / 会话 / 工位 / 任务 / 命令
     · 通知中心 + 桌面通知（admin.notice / run.* / job.failed / review.* / decision.*）
     · 本地工作区选择 + 本地终端（仅 local/desktop，后端二次守卫）
     · 总览 Hero 输入框、对话右侧上下文面板
     · PWA 注册 / 安装提示 / 离线重连状态
   所有服务端能力都通过既有 /api 路径；无构建依赖（IIFE）。
   ============================================================ */
(function (global) {
  'use strict';
  var U = global.UI, A = global.API;
  if (!U || !A) return;

  var NOTICE_KEY = 'dogbuddy_notices_v1';
  var NOTIFY_PREF = 'dogbuddy_desktop_notify';
  var RECENT_KEY = 'dogbuddy_palette_recent';
  var CHAT_SENDER_KEY = 'dogbuddy_chat_sender';

  var H = {
    env: null,
    info: null,
    booted: false,
    notices: [],
    unread: 0,
    paletteOpen: false,
    paletteItems: [],
    paletteSel: 0,
    stalledSeen: {},
    deferredInstall: null,
    termHistory: [],
    termCwd: '',

    /* ---------------- 基础 ---------------- */
    secure: function () {
      try {
        return global.isSecureContext || location.protocol === 'https:' ||
          location.hostname === 'localhost' || location.hostname === '127.0.0.1';
      } catch (e) { return false; }
    },
    isLocal: function () {
      var e = H.env || {};
      return !!(e.local || e.desktop || (e.mode && e.mode !== 'server'));
    },
    terminalEnabled: function () {
      return !!(H.info && H.info.terminal_enabled);
    },

    init: function () {
      if (H.booted) return;
      H.booted = true;
      H.env = global.App && global.App.env ? global.App.env : H.env;
      H.loadNotices();
      H.bindTopbar();
      H.bindNotifications();
      H.bindSSE();
      H.bindGlobalKeys();
      H.initPWA();
      H.refreshEnv();
      H.refreshBadges();
      // 页面变为可见 / 网络恢复时刷新关键数据（离线兜底）
      document.addEventListener('visibilitychange', function () {
        if (!document.hidden) { H.refreshEnv(); H.refreshCtx(); }
      });
      global.addEventListener('online', function () { H.refreshEnv(); H.refreshCtx(); });
      global.addEventListener('offline', function () { H.setConn(false, '离线'); });
    },

    bindGlobalKeys: function () {
      document.addEventListener('keydown', function (e) {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
          e.preventDefault();
          H.openPalette();
        }
        if (e.key === 'Escape') {
          if (H.paletteOpen) { e.preventDefault(); H.closePalette(); }
          else {
            var np = document.getElementById('notif-panel');
            if (np && !np.classList.contains('hidden')) np.classList.add('hidden');
          }
        }
      });
    },

    /* ---------------- 环境 / 顶栏 ---------------- */
    refreshEnv: function () {
      return A.healthz().then(function (h) {
        H.env = h || H.env || {};
        var canAuth = (H.env.auth_required === false || A.getToken());
        var p = canAuth
          ? Promise.all([A.harness.info().catch(function () { return null; }),
                         A.status().catch(function () { return null; })])
          : Promise.resolve([null, null]);
        return p.then(function (res) {
          var info = res[0], st = res[1];
          if (info) H.info = info;
          if (st) H.env = Object.assign({}, H.env, st, {
            version: st.version || H.env.version, build: st.build || H.env.build
          });
          H.paintEnv();
          return H.env;
        });
      }).catch(function () { return H.env; });
    },

    paintEnv: function () {
      var e = H.env || {};
      var info = H.info || {};
      var mode = info.mode || e.mode || (H.isLocal() ? 'local' : 'server');
      var badge = document.getElementById('env-badge');
      var label = document.getElementById('env-label');
      var dot = document.getElementById('env-dot');
      var ver = document.getElementById('top-version');
      if (label) {
        label.textContent = mode === 'desktop' ? '本地桌面' : (mode === 'local' ? '本地' : '服务器');
      }
      if (badge) {
        badge.classList.toggle('is-local', mode !== 'server');
        badge.title = (mode === 'desktop' ? '本地桌面 Harness（manage.py desktop）'
          : (mode === 'local' ? '本地实例（loopback）' : '远程服务器控制台')) +
          (H.secure() ? ' · 安全上下文' : ' · HTTP 明文连接');
      }
      if (dot) dot.className = 'dot ' + (global.SSE && global.SSE.state && global.SSE.state.connected ? 'dot-run pulse' : 'dot-idle');
      if (ver && e.version) ver.textContent = 'v' + e.version + (e.build ? ' · ' + String(e.build).slice(0, 7) : '');
      if (ver && e.version) ver.classList.remove('hidden');
      var bw = document.getElementById('btn-workspace');
      var bt = document.getElementById('btn-terminal');
      if (bw) bw.classList.toggle('hidden', !H.terminalEnabled());
      if (bt) bt.classList.toggle('hidden', !H.terminalEnabled());
      try { document.body.setAttribute('data-mode', mode); } catch (err) { /* 忽略 */ }
      var heroMode = document.getElementById('hero-mode');
      if (heroMode) heroMode.textContent = mode === 'desktop' ? 'LOCAL DESKTOP' : (mode === 'local' ? 'LOCAL' : 'SERVER CONSOLE');
    },

    setConn: function (connected, why) {
      var dot = document.getElementById('env-dot');
      var label = document.getElementById('env-label');
      if (dot) dot.className = 'dot ' + (connected ? 'dot-run pulse' : 'dot-idle');
      if (label && !connected) label.textContent = '重连中…';
      if (label && connected) H.paintEnv();
    },

    bindTopbar: function () {
      var pal = document.getElementById('btn-palette');
      if (pal) pal.addEventListener('click', function () { H.openPalette(); });
      var np = document.getElementById('btn-notif');
      if (np) np.addEventListener('click', function (e) { e.stopPropagation(); H.toggleNotif(); });
      var bw = document.getElementById('btn-workspace');
      if (bw) bw.addEventListener('click', function () { H.openWorkspacePicker(); });
      var bt = document.getElementById('btn-terminal');
      if (bt) bt.addEventListener('click', function () { H.openTerminal(); });
      var env = document.getElementById('env-badge');
      if (env) env.addEventListener('click', function () { H.openEnvMenu(); });
      // 点击空白关闭通知面板
      document.addEventListener('click', function (e) {
        var panel = document.getElementById('notif-panel');
        if (panel && !panel.classList.contains('hidden') && !panel.contains(e.target) &&
            !(e.target.closest && e.target.closest('#btn-notif'))) {
          panel.classList.add('hidden');
        }
      });
    },

    /* ---------------- 路由钩子 ---------------- */
    onView: function (view, params) {
      if (view === 'overview') H.renderHero();
      if (view === 'chat') { H.refreshCtx(); }
      var ctx = document.getElementById('chat-ctx');
      if (ctx && view !== 'chat') ctx.classList.add('hidden');
      if (view === 'overview') {
        H.refreshHeroRuns();
        H.refreshEnv();
      }
      var panel = document.getElementById('notif-panel');
      if (panel) panel.classList.add('hidden');
      H.closePalette();
    },

    /* ---------------- 总览 Hero ---------------- */
    renderHero: function () {
      var host = document.getElementById('ov-hero');
      if (!host) return;
      var env = H.env || {};
      var configured = env.llm_configured !== false;
      var localCap = H.terminalEnabled();
      host.innerHTML =
        '<section class="hero-card">' +
          '<div class="hero-glow"></div>' +
          '<div class="hero-kicker"><span class="hero-dot"></span><span id="hero-mode">HARNESS</span>' +
            '<span class="hero-sep">/</span><span>管理员统一对接 · 员工工位执行 · 全程可见可停</span></div>' +
          '<h1>今天想让 DogBuddy 做什么？</h1>' +
          '<p class="hero-sub">写目标、问问题，或直接派给一个工位。需要动手时，管理员会拆任务、建工位/任务并汇报结果。</p>' +
          '<div class="hero-compose">' +
            '<textarea id="hero-input" rows="2" placeholder="例如：检查 /opt/baipiao 的巡检脚本是否正常，有问题就修好并汇报（Enter 发送，Shift+Enter 换行）"></textarea>' +
            '<button class="btn btn-primary" id="hero-send" type="button">' + U.icon('send', 'sm') + '开始对话</button>' +
          '</div>' +
          '<div class="hero-chips">' +
            '<button class="hero-chip" data-hero="new-chat" type="button">' + U.icon('plus', 'sm') + '新对话</button>' +
            '<button class="hero-chip" data-hero="new-job" type="button">' + U.icon('clock', 'sm') + '新建任务</button>' +
            '<button class="hero-chip" data-hero="new-window" type="button">' + U.icon('monitor', 'sm') + '新建工位</button>' +
            '<button class="hero-chip" data-hero="runs" type="button">' + U.icon('activity', 'sm') + '运行中心</button>' +
            (localCap
              ? '<button class="hero-chip" data-hero="workspace" type="button">' + U.icon('folder-open', 'sm') + '打开工作区</button>' +
                '<button class="hero-chip" data-hero="terminal" type="button">' + U.icon('terminal', 'sm') + '本地终端</button>'
              : '<button class="hero-chip" data-hero="workspace" type="button">' + U.icon('folder', 'sm') + '工作区文件</button>') +
          '</div>' +
          '<div class="hero-runs" id="hero-runs"></div>' +
          ((H.env && H.env.llm_configured === false) ? '<div class="hero-warn">' + U.icon('info', 'sm') + ' 还没配置 LLM：点右上角「设置」或用下方向导完成接入。</div>' : '') +
        '</section>';
      var input = document.getElementById('hero-input');
      var send = document.getElementById('hero-send');
      function submit() {
        var text = (input && input.value || '').trim();
        if (!text) { U.toast('warn', '先写一句目标吧'); if (input) input.focus(); return; }
        try { global.sessionStorage.setItem('dogbuddy_chat_draft', text); } catch (e) { /* 忽略 */ }
        input.value = '';
        global.App.go('chat');
      }
      if (send) send.addEventListener('click', submit);
      if (input) {
        input.addEventListener('keydown', function (e) {
          if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
            e.preventDefault(); submit();
          }
        });
      }
      host.querySelectorAll('[data-hero]').forEach(function (b) {
        b.addEventListener('click', function () { H.heroAction(b.getAttribute('data-hero')); });
      });
      H.refreshHeroRuns();
      H.paintEnv();
    },

    heroAction: function (action) {
      if (action === 'new-chat') { global.App.go('chat'); H.clickAfter('#chat-new', 60); return; }
      if (action === 'new-job') { H.clickAfter('#btn-new-job', 80, 'jobs'); return; }
      if (action === 'new-window') { H.clickAfter('#btn-new-window', 80, 'windows'); return; }
      if (action === 'runs') { H.openRunsDrawer(); return; }
      if (action === 'workspace') { H.openWorkspacePicker(); return; }
      if (action === 'terminal') { H.openTerminal(); return; }
    },

    clickAfter: function (selector, delay, view) {
      if (view) global.App.go(view);
      var tries = 0;
      var timer = setInterval(function () {
        tries++;
        var el = document.querySelector(selector);
        if (el) { clearInterval(timer); el.click(); }
        else if (tries > 40) { clearInterval(timer); U.toast('warn', '没找到入口：' + selector); }
      }, delay || 80);
    },

    openRunsDrawer: function () {
      var el = document.getElementById('top-runs');
      if (el) { el.click(); return; }
      global.App.go('jobs');
    },

    refreshHeroRuns: function () {
      var host = document.getElementById('hero-runs');
      if (!host) return;
      A.runs.list(true).then(function (r) {
        if (!document.getElementById('hero-runs')) return;
        var runs = (r && r.runs) || [];
        if (!runs.length) { host.innerHTML = '<span class="hero-idle">' + U.icon('check', 'sm') + ' 当前没有运行中的任务</span>'; return; }
        host.innerHTML = '<span class="hero-runs-label">运行中</span>' + runs.slice(0, 4).map(function (x) {
          return '<button class="hero-run-pill" data-open-runs type="button"><span class="dot dot-run pulse"></span>' +
            U.esc(x.window_name || x.group_name || x.id) + ' <em>' + U.esc(x.kind || 'run') + '</em></button>';
        }).join('') + (runs.length > 4 ? '<span class="hero-idle">+' + (runs.length - 4) + '</span>' : '');
        host.querySelectorAll('[data-open-runs]').forEach(function (b) {
          b.addEventListener('click', function () { H.openRunsDrawer(); });
        });
      }).catch(function () { host.innerHTML = ''; });
    },

    /* ---------------- 对话右侧上下文面板 ---------------- */
    refreshCtx: function () {
      var ctx = document.getElementById('chat-ctx');
      if (!ctx) return;
      if (global.App && global.App.view !== 'chat') { ctx.classList.add('hidden'); return; }
      ctx.classList.remove('hidden');
      var sender = 'default';
      try { sender = global.localStorage.getItem(CHAT_SENDER_KEY) || 'default'; } catch (e) { /* 忽略 */ }
      ctx.innerHTML = '<div class="hctx-head"><span class="hctx-title">上下文</span><span class="hctx-sub">' +
        U.esc(H.isLocal() ? '本地工作台' : '服务器工作台') + '</span></div>' +
        '<div class="hctx-sec" id="hctx-usage"><div class="hctx-empty">加载用量…</div></div>' +
        '<div class="hctx-sec"><div class="hctx-sec-head"><span>正在运行</span><button class="link-btn" data-hctx="runs" type="button">查看</button></div><div id="hctx-runs"><div class="hctx-empty">加载中…</div></div></div>' +
        '<div class="hctx-sec"><div class="hctx-sec-head"><span>待你决定</span><button class="link-btn" data-hctx="decisions" type="button">去处理</button></div><div id="hctx-decisions"><div class="hctx-empty">加载中…</div></div></div>' +
        '<div class="hctx-quick">' +
          '<button class="btn btn-soft btn-sm" data-hctx="new-window" type="button">' + U.icon('plus', 'sm') + '新建工位</button>' +
          '<button class="btn btn-soft btn-sm" data-hctx="new-job" type="button">' + U.icon('clock', 'sm') + '新建任务</button>' +
          '<button class="btn btn-soft btn-sm" data-hctx="files" type="button">' + U.icon('folder', 'sm') + '工作区文件</button>' +
        '</div>';
      ctx.querySelectorAll('[data-hctx]').forEach(function (b) {
        b.addEventListener('click', function () {
          var a = b.getAttribute('data-hctx');
          if (a === 'decisions') { global.App.go('decisions'); return; }
          if (a === 'new-window') { H.clickAfter('#btn-new-window', 80, 'windows'); return; }
          if (a === 'new-job') { H.clickAfter('#btn-new-job', 80, 'jobs'); return; }
          if (a === 'files') { global.App.go('files'); return; }
          if (a === 'runs') { H.openRunsDrawer(); return; }
        });
      });
      A.adminChatUsage(sender).then(function (u) {
        var host = document.getElementById('hctx-usage');
        if (!host) return;
        var ratio = Number(u && u.ratio || 0);
        var pct = Math.round(ratio * 100);
        host.innerHTML = '<div class="hctx-usage-top"><span>' + U.esc((u && u.model) || '模型') + '</span><span class="num">' +
          pct + '%</span></div>' +
          '<div class="hctx-bar"><div class="hctx-bar-fill' + (pct >= 80 ? ' warn' : '') + '" style="width:' + Math.min(100, pct) + '%"></div></div>' +
          '<div class="hctx-usage-foot"><span>' + U.esc(String((u && u.context_tokens) || 0)) + ' / ' + U.esc(String((u && u.max_context_tokens) || 0)) + ' tokens</span>' +
          '<span>缓存 ' + Math.round(Number(u && u.cache_avg_ratio || 0) * 100) + '%</span></div>';
      }).catch(function () {
        var host = document.getElementById('hctx-usage');
        if (host) host.innerHTML = '<div class="hctx-empty">用量暂不可用</div>';
      });
      A.runs.list(true).then(function (r) {
        var host = document.getElementById('hctx-runs');
        if (!host) return;
        var runs = (r && r.runs) || [];
        if (!runs.length) { host.innerHTML = '<div class="hctx-empty">' + U.icon('check', 'sm') + ' 没有运行中的任务</div>'; return; }
        host.innerHTML = runs.slice(0, 5).map(function (x) {
          return '<div class="hctx-run"><div class="hctx-run-main"><span class="dot dot-run pulse"></span><span class="hctx-run-name">' +
            U.esc(x.window_name || x.group_name || x.id) + '</span><span class="hctx-tag">' + U.esc(x.kind || 'run') + '</span></div>' +
            '<div class="hctx-run-prompt">' + U.esc(String(x.prompt || '').slice(0, 70)) + '</div>' +
            '<button class="btn btn-ghost btn-sm" data-hctx-cancel="' + U.esc(x.id) + '" type="button">' + U.icon('square', 'sm') + '停止</button></div>';
        }).join('');
        host.querySelectorAll('[data-hctx-cancel]').forEach(function (b) {
          b.addEventListener('click', function () {
            var rid = b.getAttribute('data-hctx-cancel');
            b.disabled = true;
            A.runs.cancel(rid).then(function () { U.toast('success', '已请求停止 ' + rid); H.refreshCtx(); })
              .catch(function (e) { b.disabled = false; U.toast('error', e.message || '取消失败'); });
          });
        });
      }).catch(function () {
        var host = document.getElementById('hctx-runs');
        if (host) host.innerHTML = '<div class="hctx-empty">运行台账暂不可用</div>';
      });
      A.decisions.list('pending', 5).then(function (r) {
        var host = document.getElementById('hctx-decisions');
        if (!host) return;
        var rows = (r && r.decisions) || [];
        if (!rows.length) { host.innerHTML = '<div class="hctx-empty">' + U.icon('check', 'sm') + ' 没有待决事项</div>'; return; }
        host.innerHTML = rows.slice(0, 3).map(function (d) {
          return '<div class="hctx-decision"><div class="hctx-decision-q">' + U.esc(String(d.question || '').slice(0, 120)) + '</div>' +
            '<div class="hctx-decision-meta">' + U.esc(d.window_id || '') + ' · ' + U.esc(U.relTime(d.created_at)) + '</div></div>';
        }).join('') + (rows.length > 3 ? '<div class="hctx-empty">还有 ' + (rows.length - 3) + ' 条…</div>' : '');
      }).catch(function () {
        var host = document.getElementById('hctx-decisions');
        if (host) host.innerHTML = '<div class="hctx-empty">待决暂不可用</div>';
      });
    },

    /* ---------------- 命令面板 ---------------- */
    paletteBase: function () {
      var items = [];
      var areaLabels = { home: '工作台', team: '工位与团队', tasks: '任务与运行', review: '审核与待决', workspace: '文件与终端', models: '模型与成本' };
      var TITLES = {
        overview: '总览', chat: '对话', decisions: '待决', windows: '工位', jobs: '任务',
        groups: '群组', reviews: '审核', capabilities: '能力', projects: '项目', models: '模型',
        ledger: '账本', costs: '成本', operations: '运营', files: '文件管理器', logs: '日志审计', settings: '设置'
      };
      var AREAS = [
        ['home', ['overview', 'chat']], ['team', ['windows', 'groups', 'projects', 'capabilities']],
        ['tasks', ['jobs', 'operations', 'logs']], ['review', ['decisions', 'reviews']],
        ['workspace', ['files']], ['models', ['models', 'costs', 'ledger']]
      ];
      var SYN = {
        overview: 'home 首页 总览 工作台 dashboard',
        chat: '对话 聊天 管理员 chat 会话',
        windows: '工位 员工 agent window 窗口',
        groups: '群组 团队 team group',
        projects: '项目 project',
        capabilities: '能力 工具 tool capability',
        jobs: '任务 定时 调度 计划 task job cron',
        operations: '运营 ops 目标 rounds',
        logs: '日志 审计 log audit',
        decisions: '待决 审批 决定 decision approval',
        reviews: '审核 审查 复核 review',
        files: '文件 工作区 文件夹 终端 files workspace terminal',
        models: '模型 目录 model',
        costs: '成本 费用 预算 cost budget',
        ledger: '账本 用量 token 用量 ledger usage',
        settings: '设置 配置 settings config'
      };
      AREAS.forEach(function (pair) {
        pair[1].forEach(function (v) {
          items.push({ group: '跳转 · ' + areaLabels[pair[0]], label: TITLES[v], hint: v,
            icon: pair[0] === 'home' ? 'grid' : (pair[0] === 'review' ? 'shield' : (pair[0] === 'workspace' ? 'folder' : 'layers')),
            keywords: v + ' ' + areaLabels[pair[0]] + ' ' + TITLES[v] + ' ' + (SYN[v] || ''),
            run: function () { global.App.go(v); } });
        });
      });
      items.push({ group: '跳转', label: '设置', hint: 'settings', icon: 'slider', keywords: 'settings 设置 配置', run: function () { global.App.go('settings'); } });
      items.push({ group: '命令', label: '新建对话', hint: 'Ctrl+Shift+O', icon: 'plus', keywords: 'new chat 新对话', run: function () { H.heroAction('new-chat'); } });
      items.push({ group: '命令', label: '新建任务', icon: 'clock', keywords: 'new job 新建任务 定时', run: function () { H.heroAction('new-job'); } });
      items.push({ group: '命令', label: '新建工位', icon: 'monitor', keywords: 'new window agent 新建工位 员工', run: function () { H.heroAction('new-window'); } });
      items.push({ group: '命令', label: '运行中心（正在跑 / 最近）', icon: 'activity', keywords: 'runs 运行中心 停止', run: function () { H.openRunsDrawer(); } });
      items.push({ group: '命令', label: '打开本地工作区…', icon: 'folder-open', keywords: 'workspace 工作区 文件夹 本地', run: function () { H.openWorkspacePicker(); } });
      items.push({ group: '命令', label: '打开本地终端', icon: 'terminal', keywords: 'terminal shell 终端 命令', run: function () { H.openTerminal(); } });
      items.push({ group: '命令', label: '通知中心 / 桌面通知', icon: 'bell', keywords: 'notify notification 通知', run: function () { H.toggleNotif(); } });
      items.push({ group: '命令', label: '运行环境与服务器切换', icon: 'server', keywords: 'env server 本地 远程 服务器 切换', run: function () { H.openEnvMenu(); } });
      items.push({ group: '命令', label: '安装为桌面应用（PWA）', icon: 'download', keywords: 'install pwa desktop 桌面 安装', run: function () { H.installApp(); } });
      items.push({ group: '命令', label: '刷新当前页', icon: 'refresh', keywords: 'refresh reload 刷新', run: function () { global.App.reloadView(); H.refreshEnv(); H.refreshCtx(); U.toast('info', '已刷新'); } });
      items.push({ group: '命令', label: '退出登录', icon: 'logout', keywords: 'logout 退出 登录', run: function () { global.App.logout(); } });
      return items;
    },

    openPalette: function () {
      if (H.paletteOpen) return;
      H.paletteOpen = true;
      var root = document.getElementById('palette-root');
      if (!root) return;
      root.innerHTML =
        '<div class="palette-mask" id="palette-mask">' +
          '<div class="palette" role="dialog" aria-modal="true" aria-label="命令面板">' +
            '<div class="palette-input-row">' + U.icon('search', 'sm') +
              '<input id="palette-input" class="palette-input" placeholder="跳转、搜索会话/工位/任务，或输入命令…" autocomplete="off" spellcheck="false">' +
              '<kbd>Esc</kbd></div>' +
            '<div class="palette-list" id="palette-list"></div>' +
            '<div class="palette-foot"><span>' + U.icon('chevron-d', 'sm') + ' 选择</span><span>Enter 执行</span><span>Ctrl/⌘ K 打开</span><span class="spacer"></span><span>DogBuddyCn Harness</span></div>' +
          '</div>' +
        '</div>';
      var mask = document.getElementById('palette-mask');
      var input = document.getElementById('palette-input');
      H.paletteItems = H.paletteBase();
      H.paletteSel = 0;
      function closeOnMask(e) { if (e.target === mask) H.closePalette(); }
      mask.addEventListener('mousedown', closeOnMask);
      if (input) {
        input.addEventListener('input', function () { H.paletteSel = 0; H.renderPalette(input.value); });
        input.addEventListener('keydown', function (e) {
          if (e.key === 'ArrowDown') { e.preventDefault(); H.movePalette(1); }
          else if (e.key === 'ArrowUp') { e.preventDefault(); H.movePalette(-1); }
          else if (e.key === 'Enter') { e.preventDefault(); H.runPaletteSel(); }
          else if (e.key === 'Escape') { e.preventDefault(); H.closePalette(); }
        });
        setTimeout(function () { input.focus(); }, 20);
      }
      H.renderPalette('');
      // 动态数据（会话 / 工位 / 任务）异步补进列表
      Promise.all([
        A.chatConversations().catch(function () { return {}; }),
        A.windows.list().catch(function () { return []; }),
        A.jobs.list().catch(function () { return []; })
      ]).then(function (res) {
        var convs = (res[0] && res[0].conversations) || [];
        var wins = res[1] || [];
        var jobs = res[2] || [];
        convs.slice(0, 12).forEach(function (c) {
          H.paletteItems.push({ group: '会话', label: c.title || c.id, hint: c.id, icon: 'chat',
            keywords: 'chat 会话 ' + (c.title || '') + ' ' + c.id,
            run: function () {
              try { global.localStorage.setItem(CHAT_SENDER_KEY, c.id); } catch (e) { /* 忽略 */ }
              global.App.go('chat');
              setTimeout(function () { if (global.DogBuddyViews && global.DogBuddyViews.Chat) global.DogBuddyViews.Chat.load(); }, 60);
            } });
        });
        wins.forEach(function (w) {
          H.paletteItems.push({ group: '工位', label: w.name, hint: (w.role || '') + ' · ' + (w.effective_workspace || w.workspace_path || ''),
            icon: 'monitor', keywords: 'window agent 工位 ' + w.name + ' ' + (w.role || ''),
            run: function () {
              if (global.DogBuddyViews && global.DogBuddyViews.Windows) global.DogBuddyViews.Windows.selectedId = w.id;
              global.App.go('windows', { win: w.id });
            } });
        });
        jobs.forEach(function (j) {
          H.paletteItems.push({ group: '任务', label: j.name, hint: (j.schedule_raw || j.schedule || '') + ' · ' + (j.enabled ? '启用' : '停用'),
            icon: 'clock', keywords: 'job task 任务 ' + j.name,
            run: function () { global.App.go('jobs'); } });
        });
        if (H.paletteOpen && input) H.renderPalette(input.value);
      });
    },

    closePalette: function () {
      H.paletteOpen = false;
      var root = document.getElementById('palette-root');
      if (root) root.innerHTML = '';
    },

    renderPalette: function (query) {
      var list = document.getElementById('palette-list');
      if (!list) return;
      var q = String(query || '').trim().toLowerCase();
      var all = H.paletteItems || [];
      var filtered = all.filter(function (it) {
        if (!q) return true;
        return (it.label + ' ' + (it.keywords || '') + ' ' + (it.hint || '')).toLowerCase().indexOf(q) >= 0;
      });
      // 空查询：最近使用优先
      var recent = [];
      try { recent = JSON.parse(global.localStorage.getItem(RECENT_KEY) || '[]') || []; } catch (e) { recent = []; }
      if (!q && recent.length) {
        var ordered = [];
        recent.forEach(function (key) {
          var hit = filtered.filter(function (it) { return (it.group + '|' + it.label) === key; })[0];
          if (hit) ordered.push(hit);
        });
        filtered = ordered.concat(filtered.filter(function (it) {
          return ordered.indexOf(it) < 0;
        }));
      }
      H._paletteView = filtered.slice(0, 18);
      if (H.paletteSel >= H._paletteView.length) H.paletteSel = 0;
      if (!H._paletteView.length) {
        list.innerHTML = '<div class="palette-empty">没有匹配项。试试「对话」「工位」「任务」「工作区」或「终端」。</div>';
        return;
      }
      var lastGroup = '';
      var html = '';
      H._paletteView.forEach(function (it, idx) {
        if (it.group !== lastGroup) {
          lastGroup = it.group;
          html += '<div class="palette-group">' + U.esc(it.group) + '</div>';
        }
        html += '<button type="button" class="palette-item' + (idx === H.paletteSel ? ' active' : '') +
          '" data-palette-idx="' + idx + '">' +
          '<span class="palette-ic">' + U.icon(it.icon || 'chevron-r', 'sm') + '</span>' +
          '<span class="palette-label">' + U.esc(it.label) + '</span>' +
          (it.hint ? '<span class="palette-hint mono">' + U.esc(it.hint) + '</span>' : '') +
          '</button>';
      });
      list.innerHTML = html;
      list.querySelectorAll('[data-palette-idx]').forEach(function (b) {
        b.addEventListener('mouseenter', function () {
          H.paletteSel = Number(b.getAttribute('data-palette-idx'));
          list.querySelectorAll('.palette-item').forEach(function (x) { x.classList.toggle('active', x === b); });
        });
        b.addEventListener('click', function () {
          H.paletteSel = Number(b.getAttribute('data-palette-idx'));
          H.runPaletteSel();
        });
      });
      var active = list.querySelector('.palette-item.active');
      if (active && active.scrollIntoView) active.scrollIntoView({ block: 'nearest' });
    },

    movePalette: function (delta) {
      var view = H._paletteView || [];
      if (!view.length) return;
      H.paletteSel = (H.paletteSel + delta + view.length) % view.length;
      var input = document.getElementById('palette-input');
      H.renderPalette(input ? input.value : '');
    },

    runPaletteSel: function () {
      var view = H._paletteView || [];
      var it = view[H.paletteSel];
      if (!it) return;
      try {
        var recent = JSON.parse(global.localStorage.getItem(RECENT_KEY) || '[]') || [];
        var key = it.group + '|' + it.label;
        recent = [key].concat(recent.filter(function (x) { return x !== key; })).slice(0, 8);
        global.localStorage.setItem(RECENT_KEY, JSON.stringify(recent));
      } catch (e) { /* 忽略 */ }
      H.closePalette();
      setTimeout(function () {
        try { it.run(); } catch (e) { U.toast('error', '命令执行失败：' + (e && e.message ? e.message : e)); }
      }, 20);
    },

    /* ---------------- 通知中心 ---------------- */
    loadNotices: function () {
      try {
        H.notices = JSON.parse(global.localStorage.getItem(NOTICE_KEY) || '[]') || [];
      } catch (e) { H.notices = []; }
      H.unread = H.notices.filter(function (n) { return !n.read; }).length;
      H.paintNotifCount();
    },
    saveNotices: function () {
      try { global.localStorage.setItem(NOTICE_KEY, JSON.stringify(H.notices.slice(0, 50))); } catch (e) { /* 忽略 */ }
    },
    paintNotifCount: function () {
      var el = document.getElementById('notif-count');
      if (!el) return;
      el.textContent = H.unread > 99 ? '99+' : String(H.unread);
      el.classList.toggle('hidden', !H.unread);
      var base = 'DogBuddyCn · Harness';
      try { document.title = H.unread ? ('(' + H.unread + ') ' + base) : base; } catch (e) { /* 忽略 */ }
    },
    pushNotice: function (opts) {
      opts = opts || {};
      var n = {
        id: 'n-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
        title: opts.title || '通知', text: String(opts.text || '').slice(0, 600),
        kind: opts.kind || 'info', link: opts.link || '', ts: Date.now(), read: false
      };
      H.notices.unshift(n);
      H.notices = H.notices.slice(0, 50);
      H.unread = H.notices.filter(function (x) { return !x.read; }).length;
      H.saveNotices();
      H.paintNotifCount();
      H.renderNotifPanel();
      U.toast(n.kind === 'error' ? 'error' : (n.kind === 'warn' ? 'warn' : 'info'), n.title + (n.text ? '：' + n.text.slice(0, 120) : ''));
      H.browserNotify(n);
      return n;
    },
    browserNotify: function (n) {
      try {
        if (global.localStorage.getItem(NOTIFY_PREF) !== '1') return;
        if (typeof global.Notification === 'undefined' || global.Notification.permission !== 'granted') return;
        var title = 'DogBuddy · ' + n.title;
        var note = new global.Notification(title, {
          body: n.text || '', icon: '/assets/icons/icon-192.png', tag: n.id,
          silent: false
        });
        note.onclick = function () {
          try { global.focus(); } catch (e) { /* 忽略 */ }
          H.openNoticeLink(n.link);
          note.close();
        };
      } catch (e) { /* 通知失败绝不影响页面 */ }
    },
    openNoticeLink: function (link) {
      if (!link) return;
      if (typeof link === 'string') {
        if (link.indexOf('#/') === 0) {
          var raw = link.slice(2).split('?');
          var params = {};
          if (raw[1]) {
            raw[1].split('&').forEach(function (kv) {
              var p = kv.split('=');
              if (p[0]) params[decodeURIComponent(p[0])] = decodeURIComponent(p[1] || '');
            });
          }
          if (raw[0] === 'runs') { H.openRunsDrawer(); return; }
          global.App.go(raw[0], params);
        }
        return;
      }
      if (link.view === 'runs') { H.openRunsDrawer(); return; }
      if (link.view === 'chat' && link.params && link.params.c) {
        try { global.localStorage.setItem(CHAT_SENDER_KEY, link.params.c); } catch (e) { /* 忽略 */ }
      }
      if (link.view) global.App.go(link.view, link.params || {});
      if (link.action === 'notif') H.toggleNotif();
    },
    toggleNotif: function () {
      var panel = document.getElementById('notif-panel');
      if (!panel) return;
      var open = panel.classList.contains('hidden');
      if (!open) { panel.classList.add('hidden'); return; }
      H.notices.forEach(function (n) { n.read = true; });
      H.unread = 0; H.saveNotices(); H.paintNotifCount();
      H.renderNotifPanel();
      panel.classList.remove('hidden');
    },
    renderNotifPanel: function () {
      var panel = document.getElementById('notif-panel');
      if (!panel) return;
      var perm = (typeof global.Notification !== 'undefined') ? global.Notification.permission : 'unsupported';
      var on = false;
      try { on = global.localStorage.getItem(NOTIFY_PREF) === '1'; } catch (e) { /* 忽略 */ }
      var items = H.notices.slice(0, 20).map(function (n) {
        return '<button type="button" class="notif-item notif-' + U.esc(n.kind) + '" data-notif-id="' + U.esc(n.id) + '">' +
          '<span class="notif-ic">' + U.icon(n.kind === 'error' || n.kind === 'warn' ? 'alert' : (n.kind === 'success' ? 'check' : 'bell'), 'sm') + '</span>' +
          '<span class="notif-body"><span class="notif-title">' + U.esc(n.title) + '</span>' +
          (n.text ? '<span class="notif-text">' + U.esc(n.text) + '</span>' : '') +
          '<span class="notif-time">' + U.esc(U.relTime(new Date(n.ts).toISOString())) + '</span></span></button>';
      }).join('');
      if (!items) items = '<div class="notif-empty">' + U.icon('bell', 'lg') + '<div>还没有通知</div><div class="dim">任务失败、审核转人工、待决事项、管理员汇报会出现在这里</div></div>';
      panel.innerHTML =
        '<div class="notif-head"><div><h3>通知中心</h3><div class="dim">管理员汇报 · 运行异常 · 审核/待决</div></div>' +
          '<button class="icon-btn" id="notif-close" type="button" aria-label="关闭">' + U.icon('x', 'sm') + '</button></div>' +
        '<div class="notif-list">' + items + '</div>' +
        '<div class="notif-foot">' +
          (H.secure() ? '<button class="btn btn-soft btn-sm" id="notif-perm" type="button">' +
            (perm === 'granted' ? (on ? '桌面通知已开启' : '开启桌面通知') : (perm === 'denied' ? '通知已被浏览器拒绝' : '允许桌面通知')) + '</button>' : '<span class="dim">远程 HTTP 下浏览器通知不可用（需 HTTPS）</span>') +
          '<button class="btn btn-ghost btn-sm" id="notif-clear" type="button">清空</button>' +
        '</div>';
      var close = document.getElementById('notif-close');
      if (close) close.addEventListener('click', function () { panel.classList.add('hidden'); });
      var clear = document.getElementById('notif-clear');
      if (clear) clear.addEventListener('click', function () { H.notices = []; H.unread = 0; H.saveNotices(); H.paintNotifCount(); H.renderNotifPanel(); });
      var permBtn = document.getElementById('notif-perm');
      if (permBtn) permBtn.addEventListener('click', function () { H.askNotify(); });
      panel.querySelectorAll('[data-notif-id]').forEach(function (b) {
        b.addEventListener('click', function () {
          var id = b.getAttribute('data-notif-id');
          var n = H.notices.filter(function (x) { return x.id === id; })[0];
          panel.classList.add('hidden');
          if (n) H.openNoticeLink(n.link);
        });
      });
    },
    askNotify: function () {
      if (!H.secure() || typeof global.Notification === 'undefined') { U.toast('info', '当前环境不支持桌面通知（需 HTTPS 或 localhost）'); return; }
      if (global.Notification.permission === 'granted') {
        try {
          var next = global.localStorage.getItem(NOTIFY_PREF) === '1' ? '0' : '1';
          global.localStorage.setItem(NOTIFY_PREF, next);
          U.toast('success', next === '1' ? '桌面通知已开启' : '桌面通知已关闭');
        } catch (e) { /* 忽略 */ }
        H.renderNotifPanel();
        return;
      }
      global.Notification.requestPermission().then(function (p) {
        if (p === 'granted') {
          try { global.localStorage.setItem(NOTIFY_PREF, '1'); } catch (e) { /* 忽略 */ }
          U.toast('success', '桌面通知已开启');
        } else { U.toast('warn', '未授权桌面通知'); }
        H.renderNotifPanel();
      }).catch(function () { U.toast('warn', '请求通知权限失败'); });
    },

    bindNotifications: function () {
      // 首次点击通知铃时绑定；renderNotifPanel 会重建内部按钮。
      H.renderNotifPanel();
    },

    /* ---------------- SSE 实时事件 ---------------- */
    bindSSE: function () {
      if (!global.SSE) return;
      global.SSE.on('sse.open', function () {
        H.setConn(true);
        H.refreshEnv();
        H.refreshCtx();
        var d = document.getElementById('run-drawer');
        if (global.Runs && global.Runs.active) H.refreshHeroRuns();
      });
      global.SSE.on('sse.down', function () {
        H.setConn(false, '重连中');
        H.refreshHeroRuns();
      });
      global.SSE.on('run.started', function () { H.refreshCtx(); H.refreshHeroRuns(); });
      global.SSE.on('run.updated', function () { H.refreshCtx(); });
      global.SSE.on('run.finished', function (p) {
        H.refreshCtx(); H.refreshHeroRuns();
        if (p && p.parent_run_id) return;
        var st = String((p && p.status) || '');
        if (st === 'failed' || st === 'partial' || st === 'timeout' || st === 'interrupted' || st === 'cancelled') {
          var kind = st === 'failed' ? 'error' : 'warn';
          H.pushNotice({ title: st === 'partial' ? '运行未完成（撞上限/部分完成）' : (st === 'cancelled' ? '运行已取消' : '运行异常结束'),
            text: (p.window_name || p.group_name || p.id || '') + ' · ' + st + (p.error_code ? ' · ' + p.error_code : '') + (p.summary ? '：' + String(p.summary).slice(0, 160) : ''),
            kind: kind, link: { view: 'runs' } });
        }
      });
      global.SSE.on('run.stalled', function (p) {
        var rid = (p && p.run_id) || '';
        if (!rid || H.stalledSeen[rid]) return;
        H.stalledSeen[rid] = true;
        H.pushNotice({ title: '运行可能卡住', text: (p.window_id || rid) + ' 已超过 ' + Math.round((p.stalled_after_s || 300) / 60) + ' 分钟没有进展。可打开运行中心查看/停止。', kind: 'warn', link: { view: 'runs' } });
      });
      global.SSE.on('job.failed', function (p) {
        H.pushNotice({ title: '任务失败', text: (p && p.name || p.job_id || '') + '：' + String((p && p.summary) || '').slice(0, 180), kind: 'error', link: { view: 'jobs' } });
      });
      global.SSE.on('admin.notice', function (p) {
        if (!p) return;
        var onChat = global.App && global.App.view === 'chat';
        if (!onChat || document.hidden) {
          H.pushNotice({ title: '管理员汇报', text: String(p.text || '').slice(0, 260), kind: 'info',
            link: { view: 'chat', params: p.conversation ? { c: p.conversation } : {} } });
        }
        H.refreshCtx();
      });
      global.SSE.on('decision.created', function (p) {
        H.refreshCtx(); H.refreshBadges();
        H.pushNotice({ title: '有新的待决事项', text: String((p && p.question) || '').slice(0, 200), kind: 'warn', link: { view: 'decisions' } });
      });
      global.SSE.on('review.waiting_human', function (p) {
        H.refreshCtx(); H.refreshBadges();
        H.pushNotice({ title: '审核需要人工处理', text: String((p && p.reason) || '').slice(0, 200), kind: 'warn', link: { view: 'reviews' } });
      });
      global.SSE.on('review.finished', function (p) {
        H.refreshBadges(); H.refreshCtx();
        if (p && String(p.verdict || '').toUpperCase() === 'FAIL') {
          H.pushNotice({ title: '审核未通过', text: '任务 ' + (p.work_item_id || '') + ' 被 reviewer 打回，查看 findings。', kind: 'warn', link: { view: 'reviews' } });
        }
      });
      global.SSE.on('decision.answered', function () { H.refreshCtx(); H.refreshBadges(); });
    },

    refreshBadges: function () {
      Promise.all([
        A.decisions.list('pending', 1).catch(function () { return {}; }),
        A.reviews.list('waiting_human', 1).catch(function () { return {}; })
      ]).then(function (res) {
        var pending = Number((res[0] && res[0].pending_count) || 0);
        var waiting = Number((res[1] && res[1].summary && res[1].summary.waiting) || 0);
        var total = pending + waiting;
        var badge = document.getElementById('nav-decisions-badge');
        if (badge) {
          badge.textContent = total ? String(total) : '';
          badge.classList.toggle('hidden', !total);
        }
        var areaBadge = document.querySelector('[data-area-badge="review"]');
        if (areaBadge) {
          areaBadge.textContent = total ? String(total) : '';
          areaBadge.classList.toggle('hidden', !total);
        }
      }).catch(function () { /* 角标失败不打扰 */ });
    },

    /* ---------------- 运行环境菜单 / 服务器切换 ---------------- */
    openEnvMenu: function () {
      var info = H.info || {};
      var env = H.env || {};
      var mode = info.mode || env.mode || (H.isLocal() ? 'local' : 'server');
      var html =
        '<div class="env-menu">' +
          '<div class="env-menu-card"><div class="env-menu-mode">' + (mode === 'desktop' ? '本地桌面 Harness' : (mode === 'local' ? '本地实例' : '远程服务器控制台')) + '</div>' +
          '<div class="env-menu-meta">版本 ' + U.esc(env.version || '?') + ' · ' + U.esc(env.build || '') + ' · ' + U.esc(mode) + '</div>' +
          '<div class="env-menu-meta">当前地址：<span class="mono">' + U.esc(location.origin) + '</span></div>' +
          (info.allowed_roots && info.allowed_roots.length ? '<div class="env-menu-meta">工作区根：<span class="mono">' + U.esc(info.allowed_roots.slice(0, 3).join(' · ')) + '</span></div>' : '') +
          '</div>' +
          '<div class="env-menu-actions">' +
            '<button class="btn btn-soft btn-sm" id="env-switch" type="button">' + U.icon('server', 'sm') + '切换服务器 / 本地</button>' +
            '<button class="btn btn-soft btn-sm" id="env-install" type="button">' + U.icon('download', 'sm') + '安装为桌面应用</button>' +
            '<button class="btn btn-soft btn-sm" id="env-workspace" type="button">' + U.icon('folder-open', 'sm') + '打开本地工作区</button>' +
            '<button class="btn btn-soft btn-sm" id="env-terminal" type="button">' + U.icon('terminal', 'sm') + '本地终端</button>' +
          '</div>' +
          '<div class="env-menu-hint">本地桌面：在项目目录运行 <code>python manage.py desktop</code>（会启动本地服务并用独立窗口打开）。<br>' +
          '远程 PWA/桌面通知需要 HTTPS 或 localhost；HTTP 远程仍可正常使用控制台全部功能。</div>' +
        '</div>';
      var m = U.modal({ title: '运行环境', body: html, buttons: [{ label: '关闭', cls: 'btn-ghost' }] });
      var sw = document.getElementById('env-switch'); if (sw) sw.addEventListener('click', function () { m.close(); H.switchServer(); });
      var ins = document.getElementById('env-install'); if (ins) ins.addEventListener('click', function () { m.close(); H.installApp(); });
      var ws = document.getElementById('env-workspace'); if (ws) ws.addEventListener('click', function () { m.close(); H.openWorkspacePicker(); });
      var tm = document.getElementById('env-terminal'); if (tm) tm.addEventListener('click', function () { m.close(); H.openTerminal(); });
    },

    switchServer: function () {
      var cur = location.origin;
      var recent = [];
      try { recent = JSON.parse(global.localStorage.getItem('dogbuddy_servers') || '[]') || []; } catch (e) { recent = []; }
      var html =
        '<div class="field"><span class="field-label">服务器地址</span>' +
        '<input class="input mono" id="srv-url" value="' + U.esc(cur) + '" placeholder="http://127.0.0.1:8100"></div>' +
        (recent.length ? '<div class="hint">最近：' + recent.map(function (u) {
          return '<button type="button" class="link-btn" data-srv="' + U.esc(u) + '">' + U.esc(u) + '</button>';
        }).join(' · ') + '</div>' : '') +
        '<div class="hint">切换会重新加载页面；Token 按来源保存在本机浏览器 localStorage。</div>';
      var m = U.modal({ title: '切换服务器 / 本地', body: html, buttons: [
        { label: '取消', cls: 'btn-ghost' },
        { label: '前往', cls: 'btn-primary', onClick: function (body) {
          var url = (body.querySelector('#srv-url').value || '').trim();
          if (!/^https?:\/\//i.test(url)) { U.toast('warn', '请输入以 http:// 或 https:// 开头的地址'); return false; }
          try {
            var u = new URL(url);
            if (recent.indexOf(u.origin) < 0) recent.unshift(u.origin);
            global.localStorage.setItem('dogbuddy_servers', JSON.stringify(recent.slice(0, 6)));
          } catch (e) { /* 忽略 */ }
          location.href = url;
          return false;
        } }
      ] });
      m.body.querySelectorAll('[data-srv]').forEach(function (b) {
        b.addEventListener('click', function () {
          m.body.querySelector('#srv-url').value = b.getAttribute('data-srv');
        });
      });
    },

    /* ---------------- 本地工作区选择 ---------------- */
    openWorkspacePicker: function () {
      if (!H.terminalEnabled()) {
        if (H.isLocal()) {
          U.toast('warn', '本地工作区接口未启用：请用 `python manage.py desktop` 启动或把 web.local_terminal 设为 true');
        } else {
          U.toast('info', '远程服务器模式不提供本地文件夹浏览；请在「文件与终端」里查看服务器工作区。');
          global.App.go('files');
        }
        return;
      }
      var html =
        '<div class="ws-picker">' +
          '<div class="ws-picker-bar">' +
            '<button class="btn btn-soft btn-sm" id="ws-up" type="button">' + U.icon('arrow-up', 'sm') + '上级</button>' +
            '<input class="input mono" id="ws-path" placeholder="输入或粘贴本地目录路径…" autocomplete="off">' +
            '<button class="btn btn-soft btn-sm" id="ws-go" type="button">进入</button>' +
          '</div>' +
          '<div class="ws-picker-meta" id="ws-meta">加载目录…</div>' +
          '<div class="ws-dir-list" id="ws-list"></div>' +
          '<div class="ws-picker-foot">' +
            '<button class="btn btn-primary" id="ws-pick" type="button">' + U.icon('folder-open', 'sm') + '在此工作区开始</button>' +
            '<span class="hint">会在控制台创建一个同名工位并打开文件视图</span>' +
          '</div>' +
        '</div>';
      var m = U.modal({ title: '打开本地工作区', wide: true, body: html, buttons: [{ label: '关闭', cls: 'btn-ghost' }] });
      var input = m.body.querySelector('#ws-path');
      var list = m.body.querySelector('#ws-list');
      var meta = m.body.querySelector('#ws-meta');
      var cur = '';
      var parent = '';
      function load(path) {
        meta.textContent = '加载中…';
        A.harness.dirs(path).then(function (d) {
          cur = d.path; parent = d.parent || ''; input.value = d.path;
          meta.textContent = d.path;
          var rows = d.dirs || [];
          if (!rows.length) { list.innerHTML = '<div class="ws-empty">这个目录下没有子目录</div>'; return; }
          list.innerHTML = rows.slice(0, 200).map(function (x, i) {
            return '<button type="button" class="ws-dir" data-ws-dir="' + U.esc(x.path) + '">' + U.icon('folder', 'sm') + '<span>' + U.esc(x.name) + '</span></button>';
          }).join('');
          list.querySelectorAll('[data-ws-dir]').forEach(function (b) {
            b.addEventListener('click', function () { load(b.getAttribute('data-ws-dir')); });
          });
        }).catch(function (e) {
          meta.textContent = '读取失败：' + (e.message || e);
          if (cur) input.value = cur;
        });
      }
      var up = m.body.querySelector('#ws-up');
      if (up) up.addEventListener('click', function () {
        if (parent) { load(parent); return; }
        var parts = cur.replace(/[\\/]+$/, '').split(/[\\/]/);
        if (parts.length > 1) { parts.pop(); load(parts.join('/') || '/'); }
      });
      var go = m.body.querySelector('#ws-go');
      if (go) go.addEventListener('click', function () { load(input.value.trim()); });
      if (input) input.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); load(input.value.trim()); } });
      var pick = m.body.querySelector('#ws-pick');
      if (pick) pick.addEventListener('click', function () {
        var target = (input.value || cur || '').trim();
        if (!target) { U.toast('warn', '请选择目录'); return; }
        pick.disabled = true; pick.textContent = '打开中…';
        A.harness.openWorkspace(target).then(function (r) {
          m.close();
          U.toast('success', (r.created ? '已创建工作区 ' : '已打开工作区 ') + (r.window && r.window.name || target));
          H.refreshEnv();
          var ws = r.workspace || target;
          global.App.go('files', { workspace: ws });
        }).catch(function (e) {
          pick.disabled = false; pick.textContent = '在此工作区开始';
          U.toast('error', '打开失败：' + (e.message || e));
        });
      });
      load(H.info && H.info.home || '');
    },

    /* ---------------- 本地终端 ---------------- */
    openTerminal: function () {
      if (!H.terminalEnabled()) {
        U.toast('info', '终端仅在本机桌面模式可用（python manage.py desktop / loopback 绑定）。');
        return;
      }
      var info = H.info || {};
      var roots = (info.allowed_roots || []);
      if (!roots.length) roots = [''];
      var cwd0 = roots[0];
      H.termCwd = cwd0;
      var html =
        '<div class="term-wrap">' +
          '<div class="term-bar">' +
            '<span class="term-dot r"></span><span class="term-dot y"></span><span class="term-dot g"></span>' +
            '<select class="select select-sm mono" id="term-cwd" title="工作目录">' +
              roots.map(function (r) { return '<option value="' + U.esc(r) + '">' + U.esc(r) + '</option>'; }).join('') +
            '</select>' +
            '<span class="spacer"></span><button class="btn btn-ghost btn-sm" id="term-clear" type="button">清屏</button>' +
          '</div>' +
          '<pre class="term-out" id="term-out" aria-live="polite">本地桌面终端 · 仅 loopback / desktop 模式可用\n' +
            '命令在当前工作区执行；输出上限 40KB，超时 120s。\n</pre>' +
          '<div class="term-input-row">' +
            '<span class="term-prompt">$</span>' +
            '<input class="term-cmd mono" id="term-cmd" placeholder="输入命令，Enter 运行；↑↓ 历史" autocomplete="off" spellcheck="false">' +
            '<button class="btn btn-primary btn-sm" id="term-run" type="button">' + U.icon('play', 'sm') + '运行</button>' +
          '</div>' +
          '<div class="hint">Windows 用 cmd.exe /c，POSIX 用 /bin/sh -c；不会继承 DOGBUDDY_* 密钥环境变量。</div>' +
        '</div>';
      var m = U.modal({ title: '本地终端', wide: true, body: html, buttons: [{ label: '关闭', cls: 'btn-ghost' }] });
      var out = m.body.querySelector('#term-out');
      var cmd = m.body.querySelector('#term-cmd');
      var runBtn = m.body.querySelector('#term-run');
      var cwdSel = m.body.querySelector('#term-cwd');
      var histIdx = -1;
      function append(text) {
        if (!out) return;
        out.textContent += text;
        out.scrollTop = out.scrollHeight;
      }
      function clear() { if (out) out.textContent = ''; }
      function run() {
        var c = (cmd && cmd.value || '').trim();
        if (!c) return;
        var cwd = cwdSel ? cwdSel.value : H.termCwd;
        H.termCwd = cwd;
        H.termHistory.push(c); histIdx = -1;
        append('\n$ ' + c + '\n');
        if (cmd) cmd.value = '';
        runBtn.disabled = true; runBtn.textContent = '运行中…';
        A.harness.exec(c, cwd, 60).then(function (r) {
          var body = '';
          if (r.stdout) body += r.stdout;
          if (r.stderr) body += (body ? '\n' : '') + r.stderr;
          append((body || '(无输出)') + '\n[exit ' + r.code + ' · ' + r.duration + 's' + (r.timed_out ? ' · 超时' : '') + ']\n');
        }).catch(function (e) {
          append('[错误] ' + (e.message || e) + '\n');
        }).then(function () {
          runBtn.disabled = false; runBtn.textContent = '运行';
          if (cmd) cmd.focus();
        });
      }
      if (runBtn) runBtn.addEventListener('click', run);
      if (cmd) {
        cmd.addEventListener('keydown', function (e) {
          if (e.key === 'Enter') { e.preventDefault(); run(); return; }
          if (e.key === 'ArrowUp' && H.termHistory.length) {
            e.preventDefault();
            if (histIdx < 0) histIdx = H.termHistory.length;
            histIdx = Math.max(0, histIdx - 1);
            cmd.value = H.termHistory[histIdx] || '';
          }
          if (e.key === 'ArrowDown' && H.termHistory.length) {
            e.preventDefault();
            if (histIdx >= 0) histIdx = Math.min(H.termHistory.length, histIdx + 1);
            cmd.value = histIdx >= H.termHistory.length ? '' : (H.termHistory[histIdx] || '');
          }
        });
      }
      var clr = m.body.querySelector('#term-clear');
      if (clr) clr.addEventListener('click', clear);
      if (cwdSel) cwdSel.addEventListener('change', function () { H.termCwd = cwdSel.value; cmd && cmd.focus(); });
      setTimeout(function () { if (cmd) cmd.focus(); }, 40);
    },

    /* ---------------- PWA / 安装 ---------------- */
    initPWA: function () {
      if (H.secure() && 'serviceWorker' in navigator) {
        navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () { /* 忽略 */ });
      }
      global.addEventListener('beforeinstallprompt', function (e) {
        e.preventDefault();
        H.deferredInstall = e;
        U.toast('info', '可以把 DogBuddyCn 安装为桌面应用（命令面板 → 安装为桌面应用）');
      });
      global.addEventListener('appinstalled', function () {
        H.deferredInstall = null;
        U.toast('success', '已安装为桌面应用');
      });
    },
    installApp: function () {
      if (H.deferredInstall) {
        var ev = H.deferredInstall;
        H.deferredInstall = null;
        ev.prompt();
        ev.userChoice.then(function (c) {
          if (c && c.outcome === 'accepted') U.toast('success', '已开始安装');
          else U.toast('info', '已取消安装');
        }).catch(function () { /* 忽略 */ });
        return;
      }
      var isLocal = H.isLocal();
      var html =
        '<div class="install-help">' +
          '<p>把控制台变成独立桌面窗口（无浏览器地址栏、可固定任务栏）：</p>' +
          '<ol>' +
            '<li><b>推荐：本地桌面 Harness</b> —— 在项目目录运行 <code>python manage.py desktop</code>；会自动启动本地服务并用 Edge/Chrome 的独立窗口打开。</li>' +
            '<li><b>浏览器安装（PWA）</b> —— 在 Chrome/Edge 地址栏右侧点「安装应用」；或菜单 → 应用 → 安装此站点。' +
              (H.secure() ? '' : '<br><span class="dim">当前是 HTTP 远程地址，浏览器不允许安装 PWA；请用 HTTPS 反代，或在本机运行 manage.py desktop。</span>') +
            '</li>' +
            '<li><b>远程服务器</b> —— 直接访问本页面即可；也可在本机执行 <code>python manage.py desktop --server ' + U.esc(location.origin) + '</code> 以独立窗口打开远程控制台。</li>' +
          '</ol>' +
          (isLocal ? '' : '<div class="hint">当前为服务器模式；本地工作区/终端属于本机能力，不会在远程开放。</div>') +
        '</div>';
      U.modal({ title: '安装为桌面应用', body: html, buttons: [{ label: '知道了', cls: 'btn-primary' }] });
    }
  };

  global.Harness = H;
})(window);
