/* ============================================================
   DogBuddyCn 控制台 · app.js
   应用外壳：登录 / 路由 / 侧边栏 / 顶栏 / 状态轮询 / 快捷键 / 空状态动作
   ============================================================ */
(function (global) {
  'use strict';
  var U = global.UI, A = global.API;
  var V = global.DogBuddyViews;

  var TITLES = {
    overview: '总览', chat: '对话', decisions: '待决', windows: '工位', jobs: '任务',
    groups: '群组', reviews: '审核', capabilities: '能力', projects: '项目', models: '模型', ledger: '账本', costs: '成本', operations: '运营', files: '文件管理器',
    logs: '日志审计', settings: '设置'
  };

  /* v0.32.0：7 个主区域 + 子视图。旧 16 个 view id 全部保留（深链/测试/命令面板），
     侧栏只展示 7 个区域；子导航由渲染函数生成。 */
  var AREAS = [
    { id: 'home', label: '工作台', icon: 'grid', views: ['overview', 'chat'] },
    { id: 'team', label: '工位与团队', icon: 'monitor', views: ['windows', 'groups', 'projects', 'capabilities'] },
    { id: 'tasks', label: '任务与运行', icon: 'clock', views: ['jobs', 'operations', 'logs'] },
    { id: 'review', label: '审核与待决', icon: 'shield', views: ['decisions', 'reviews'] },
    { id: 'workspace', label: '文件与终端', icon: 'folder', views: ['files'] },
    { id: 'models', label: '模型与成本', icon: 'cpu', views: ['models', 'costs', 'ledger'] }
  ];
  var VIEW_AREA = {};
  AREAS.forEach(function (a) {
    a.views.forEach(function (v) { VIEW_AREA[v] = a.id; });
  });
  VIEW_AREA.settings = 'settings';

  var App = {
    view: 'overview',
    statusTimer: null,
    tickTimer: null,
    booted: false,

    /* ---------------- 登录层 ---------------- */
    loginMode: 'token',

    showLogin: function (msg) {
      var mask = document.getElementById('login-mask');
      var shell = document.getElementById('app-shell');
      if (mask) mask.classList.remove('hidden');
      if (shell) shell.classList.add('hidden');
      if (App.statusTimer) { clearInterval(App.statusTimer); App.statusTimer = null; }
      if (msg) {
        var err = document.getElementById('login-error');
        if (err) { err.textContent = msg; err.classList.remove('hidden'); }
      }
    },

    hideLogin: function () {
      var mask = document.getElementById('login-mask');
      var shell = document.getElementById('app-shell');
      if (mask) mask.classList.add('hidden');
      if (shell) shell.classList.remove('hidden');
    },

    logout: function () {
      if (global.SSE && global.SSE.stop) global.SSE.stop();
      A.clearToken();
      App.showLogin('已退出登录');
    },

    bindLogin: function () {
      var tabs = document.getElementById('login-tabs');
      if (tabs) {
        U.$$('.seg-btn', tabs).forEach(function (b) {
          b.addEventListener('click', function () {
            U.$$('.seg-btn', tabs).forEach(function (x) { x.classList.remove('active'); });
            b.classList.add('active');
            App.loginMode = b.getAttribute('data-mode');
            var label = document.getElementById('login-label');
            var input = document.getElementById('login-input');
            if (label) {
              label.textContent = App.loginMode === 'token'
                ? '访问令牌 (X-Auth-Token)' : '控制台密码';
            }
            if (input) {
              input.placeholder = App.loginMode === 'token' ? '粘贴 token' : '输入密码';
              input.value = '';
            }
          });
        });
      }
      var form = document.getElementById('login-form');
      if (form) {
        form.addEventListener('submit', function (e) {
          e.preventDefault();
          var input = document.getElementById('login-input');
          var btn = document.getElementById('btn-login');
          var errBox = document.getElementById('login-error');
          var value = (input && input.value || '').trim();
          if (!value) {
            if (errBox) { errBox.textContent = '请输入' + (App.loginMode === 'token' ? '访问令牌' : '密码'); errBox.classList.remove('hidden'); }
            return;
          }
          if (errBox) errBox.classList.add('hidden');
          if (btn) { btn.disabled = true; btn.textContent = '验证中…'; }
          var payload = App.loginMode === 'token' ? { token: value } : { password: value };
          A.login(payload).then(function (r) {
            if (r && r.token) A.setToken(r.token);
            else A.setToken(value); /* 兼容只返回 ok 的部署：直接用输入值作 token */
            if (btn) { btn.disabled = false; btn.textContent = '进入控制台'; }
            App.hideLogin();
            App.boot();
            U.toast('success', '欢迎回来');
          }).catch(function (e) {
            if (btn) { btn.disabled = false; btn.textContent = '进入控制台'; }
            if (errBox) {
              errBox.textContent = e.status === 401 ? '凭据错误，请重试' : (e.message || '登录失败');
              errBox.classList.remove('hidden');
            }
          });
        });
      }
    },

    /* ---------------- 路由 ---------------- */
    areaOf: function (view) {
      return VIEW_AREA[view] || '';
    },

    renderSubnav: function (areaId) {
      var host = document.getElementById('nav-sub');
      if (!host) return;
      var area = null;
      AREAS.forEach(function (a) { if (a.id === areaId) area = a; });
      if (!area) { host.innerHTML = ''; return; }
      host.innerHTML = area.views.map(function (v) {
        return '<button type="button" class="nav-sub-item' + (App.view === v ? ' active' : '') +
          '" data-view="' + v + '">' + U.esc(TITLES[v] || v) + '</button>';
      }).join('');
    },

    /* 解析 #/view?k=v 或 ?view=chat（PWA 快捷方式） */
    parseRoute: function () {
      var view = 'overview';
      var params = {};
      var raw = (global.location.hash || '').replace(/^#\/?/, '');
      if (!raw) {
        try {
          var q = new URLSearchParams(global.location.search || '');
          if (q.get('view')) raw = q.get('view');
        } catch (e) { /* 忽略 */ }
      }
      if (raw) {
        var parts = raw.split('?');
        var candidate = decodeURIComponent(parts[0] || '');
        if (TITLES[candidate]) view = candidate;
        if (parts[1]) {
          parts[1].split('&').forEach(function (kv) {
            if (!kv) return;
            var i = kv.indexOf('=');
            var k = decodeURIComponent(i >= 0 ? kv.slice(0, i) : kv);
            var v = decodeURIComponent(i >= 0 ? kv.slice(i + 1) : '');
            if (k) params[k] = v;
          });
        }
      }
      return { view: view, params: params };
    },

    syncUrl: function (view, params) {
      try {
        var q = [];
        Object.keys(params || {}).forEach(function (k) {
          if (params[k] !== undefined && params[k] !== null && params[k] !== '') {
            q.push(encodeURIComponent(k) + '=' + encodeURIComponent(params[k]));
          }
        });
        var next = '#/' + view + (q.length ? '?' + q.join('&') : '');
        if (global.location.hash !== next) {
          global.history.pushState({ view: view }, '', next);
        }
      } catch (e) { /* 忽略 */ }
    },

    applyRoute: function () {
      var r = App.parseRoute();
      App.go(r.view, r.params, { fromRoute: true });
    },

    goArea: function (areaId) {
      if (areaId === 'settings') { App.go('settings'); return; }
      var area = null;
      AREAS.forEach(function (a) { if (a.id === areaId) area = a; });
      if (!area) return;
      // 已在当前区域：保持当前子视图；否则进区域默认视图。
      if (App.areaOf(App.view) === areaId) { App.renderSubnav(areaId); return; }
      App.go(area.views[0]);
    },

    go: function (view, params, opts) {
      if (!TITLES[view]) view = 'overview';
      params = params || {};
      opts = opts || {};
      App.view = view;
      App.area = App.areaOf(view);
      U.$$('.view').forEach(function (v) {
        v.classList.toggle('active', v.id === 'view-' + view);
      });
      U.$$('#nav-main .nav-item').forEach(function (n) {
        if (n.hasAttribute('data-area')) {
          n.classList.toggle('active', n.getAttribute('data-area') === App.area);
        } else {
          n.classList.toggle('active', n.getAttribute('data-view') === view);
        }
      });
      App.renderSubnav(App.area);
      var title = document.getElementById('page-title');
      if (title) title.textContent = TITLES[view];
      var root = document.querySelector('.crumbs .crumb-root');
      if (root) {
        var areaObj = null;
        AREAS.forEach(function (a) { if (a.id === App.area) areaObj = a; });
        root.textContent = areaObj ? areaObj.label : '控制台';
      }
      var side = document.getElementById('sidebar');
      if (side) side.classList.remove('open');
      if (!opts.fromRoute) App.syncUrl(view, params);
      App.renderView(params);
      if (global.Harness && global.Harness.onView) global.Harness.onView(view, params);
    },

    renderView: function (params) {
      switch (App.view) {
        case 'overview':
          V.Overview.load();
          break;
        case 'chat':
          if (V.Chat) V.Chat.load();
          break;
        case 'windows':
          if (params && params.win) V.Windows.selectedId = params.win;
          V.Windows.load();
          break;
        case 'jobs':
          V.Jobs.load();
          break;
        case 'groups':
          if (V.Groups) V.Groups.load();
          break;
        case 'capabilities':
          if (V.Capabilities) V.Capabilities.load();
          break;
        case 'decisions':
          if (V.Decisions) V.Decisions.load();
          break;
        case 'reviews':
          if (V.Reviews) V.Reviews.load();
          break;
        case 'ledger':
          if (V.Ledger) V.Ledger.load();
          break;
        case 'costs':
          if (V.Costs) V.Costs.load();
          break;
        case 'operations':
          if (V.Operations) V.Operations.load();
          break;
        case 'projects':

          if (V.Projects) V.Projects.load();

          break;

        case 'models':
          if (V.Models) V.Models.load();
          break;
        case 'files':
          /* v0.10.39：App.go('files', {path, workspace}) —— 从工位/群组/项目页
             跳转时直接落到那个工作区（不用再手动翻目录） */
          global.FileMgr.load(params || {});
          break;
        case 'logs':
          V.Logs.load();
          break;
        case 'settings':
          V.Settings.load();
          break;
        default:
          break;
      }
    },

    reloadView: function () {
      App.renderView();
    },

    /* ---------------- 系统状态 ---------------- */
    llmModel: '',
    refreshStatus: function () {
      return A.status().then(function (st) {
        App.llmModel = st.llm_model || '';
        var dot = document.getElementById('sys-dot');
        var title = document.getElementById('sys-running');
        var rate = document.getElementById('sys-rate');
        var wins = document.getElementById('sys-wins');
        var jobs = document.getElementById('sys-jobs');
        if (dot) {
          dot.className = 'dot ' + (st.running ? 'dot-run pulse' : 'dot-idle');
        }
        /* v0.32.0：侧栏显示真实运行数；st.running 只是“服务存活”，不是任务状态。 */
        var live = (st.run_summary && st.run_summary.total_live) || 0;
        if (title) {
          title.textContent = st.running
            ? (live ? ('运行中 · ' + live + ' 个任务') : '空闲待命')
            : '已停止';
        }
        if (rate) {
          var waiting = st.rate_limit && st.rate_limit.waiting;
          rate.classList.toggle('hidden', !waiting);
          if (waiting) {
            rate.textContent = '限速等待' + (st.rate_limit.attempt ? ' · 第 ' + st.rate_limit.attempt + ' 次' : '');
          }
        }
        /* 顶栏限速徽标：SSE 实时置位，这里兜底清除（限速结束没有专门事件） */
        var topRate = document.getElementById('top-rate');
        if (topRate && !(st.rate_limit && st.rate_limit.waiting)) {
          topRate.classList.add('hidden');
        }
        if (wins) wins.textContent = st.windows || 0;
        if (jobs) jobs.textContent = st.jobs || 0;
        return st;
      }).catch(function () { return null; });
    },

    /* ---------------- 快捷键与全局交互 ---------------- */
    bindGlobal: function () {
      /* 导航 */
      U.$$('#nav-main .nav-area').forEach(function (n) {
        n.addEventListener('click', function () {
          App.goArea(n.getAttribute('data-area'));
        });
      });
      U.$$('#nav-main .nav-item[data-view]').forEach(function (n) {
        n.addEventListener('click', function () {
          var v = n.getAttribute('data-view');
          if (v) App.go(v);
        });
      });
      var navSub = document.getElementById('nav-sub');
      if (navSub) {
        navSub.addEventListener('click', function (e) {
          var b = e.target.closest && e.target.closest('[data-view]');
          if (b) App.go(b.getAttribute('data-view'));
        });
      }
      /* 浏览器前进/后退 / 手输 hash 深链 */
      global.addEventListener('popstate', function () { App.applyRoute(); });
      global.addEventListener('hashchange', function () {
        var r = App.parseRoute();
        if (r.view !== App.view) App.go(r.view, r.params, { fromRoute: true });
      });
      /* 顶栏 */
      var refresh = document.getElementById('btn-refresh');
      if (refresh) {
        refresh.addEventListener('click', function () {
          App.reloadView();
          App.refreshStatus();
          U.toast('info', '已刷新');
        });
      }
      var logout = document.getElementById('btn-logout');
      if (logout) {
        logout.addEventListener('click', function () {
          UI.confirm({ title: '退出登录', okLabel: '退出', text: '确定退出当前会话？' })
            .then(function (ok) { if (ok) App.logout(); });
        });
      }
      var toggle = document.getElementById('btn-sidebar-toggle');
      if (toggle) {
        toggle.addEventListener('click', function () {
          var side = document.getElementById('sidebar');
          if (side) side.classList.toggle('open');
        });
      }
      /* 全局搜索：改为打开命令面板（v0.32.0）；旧行为（跳工位过滤）交给面板搜索 */
      var search = document.getElementById('global-search');
      if (search) {
        search.addEventListener('focus', function () {
          search.blur();
          if (global.Harness && global.Harness.openPalette) global.Harness.openPalette();
        });
        search.addEventListener('click', function (e) {
          e.preventDefault();
          if (global.Harness && global.Harness.openPalette) global.Harness.openPalette();
        });
        search.addEventListener('keydown', function (e) {
          if (e.key === 'Enter') {
            e.preventDefault();
            if (global.Harness && global.Harness.openPalette) global.Harness.openPalette();
          }
        });
      }
      /* 视图内跳转按钮 */
      document.addEventListener('click', function (e) {
        var goto = e.target.closest && e.target.closest('[data-goto]');
        if (goto) {
          App.go(goto.getAttribute('data-goto'));
          return;
        }
        var act = e.target.closest && e.target.closest('[data-empty-action]');
        if (act) {
          var id = act.getAttribute('data-empty-action');
          if (id === 'new-window') V.Windows.openCreateModal();
          else if (id === 'new-job') V.Jobs.openForm(null);
          else if (id === 'new-group' && V.Groups) V.Groups.openCreate();
          else if (id === 'fm-upload') {
            var input = document.getElementById('fm-upload-input');
            if (input) input.click();
          }
        }
      });
      /* 工位搜索 */
      var winSearch = document.getElementById('win-search');
      if (winSearch) {
        winSearch.addEventListener('input', U.debounce(function () {
          V.Windows.keyword = winSearch.value;
          V.Windows.renderList();
        }, 150));
      }
      /* 账本天数切换（7 / 30 / 90） */
      var ledDays = document.getElementById('led-days');
      if (ledDays) {
        U.$$('.seg-btn', ledDays).forEach(function (b) {
          b.addEventListener('click', function () {
            if (V.Ledger) V.Ledger.switchDays(b.getAttribute('data-days'));
          });
        });
      }

      /* SSE：限速退避徽标（顶栏实时显示「限速等待中 第N次退避」） */
      if (global.SSE) {
        global.SSE.on('rate_limit.status', function (p) {
          var topRate = document.getElementById('top-rate');
          if (!topRate) return;
          var attempt = Number(p && p.attempt) || 0;
          topRate.textContent = '限速等待中 ' + (attempt ? '第' + attempt + '次退避' : '退避中');
          topRate.classList.remove('hidden');
        });
        /* P0（v0.10.37）：运行台账实时事件 —— 顶栏「N 个任务在跑」+ 抽屉
           （owner："你在哪跑呢，我咋没看见"：群组/API 触发的运行以前完全不可见） */
        if (global.Runs) {
          ['run.started', 'run.updated', 'run.finished'].forEach(function (t) {
            global.SSE.on(t, function (p) { global.Runs.onEvent(t, p); });
          });
          // 运行台账轮询放到 boot()：登录前不发起 /api/runs，避免 401 与登录态竞争。
        }
      }

      /* 新建按钮 */
      var nw = document.getElementById('btn-new-window');
      if (nw) nw.addEventListener('click', function () { V.Windows.openCreateModal(); });
      var nj = document.getElementById('btn-new-job');
      if (nj) nj.addEventListener('click', function () { V.Jobs.openForm(null); });
      var gn = document.getElementById('grp-new-btn');
      if (gn) gn.addEventListener('click', function () {
        if (V.Groups) V.Groups.openCreate();
      });

      /* 任务筛选 */
      var jf = document.getElementById('job-filter-window');
      if (jf) {
        jf.addEventListener('change', function () {
          V.Jobs.filterWindow = jf.value;
          V.Jobs.load();
        });
      }

      /* 日志 Tab / 过滤 */
      var logTabs = document.getElementById('log-tabs');
      if (logTabs) {
        U.$$('.tab', logTabs).forEach(function (t) {
          t.addEventListener('click', function () {
            V.Logs.switchTab(t.getAttribute('data-tab'));
          });
        });
      }
      var logFilter = document.getElementById('log-filter');
      if (logFilter) {
        logFilter.addEventListener('input', U.debounce(function () { V.Logs.render(); }, 150));
      }
      ['log-window-filter', 'log-status-filter'].forEach(function (id) {
        var n = document.getElementById(id);
        if (n) n.addEventListener('change', function () { V.Logs.render(); });
      });
      var logRefresh = document.getElementById('log-refresh');
      if (logRefresh) {
        logRefresh.addEventListener('click', function () {
          V.Logs.load();
          U.toast('info', '日志已刷新');
        });
      }
      var decRefresh = document.getElementById('dec-refresh');
      if (decRefresh) {
        decRefresh.addEventListener('click', function () {
          if (V.Decisions) V.Decisions.load();
        });
      }

      /* 键盘快捷键 */
      document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') {
          if (U.closeTopModal()) return;
          var wiz = document.getElementById('wizard-root');
          if (wiz && wiz.innerHTML) { V.Settings.closeWizard(); }
          return;
        }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
          e.preventDefault();
          if (global.Harness && global.Harness.openPalette) global.Harness.openPalette();
          else {
            var s = document.getElementById('global-search');
            if (s) s.focus();
          }
          return;
        }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
          /* 文件编辑器 Ctrl+S 由 filemanager 处理；这里仅兜底阻止默认保存 */
          var editor = document.getElementById('fmp-editor');
          if (editor) e.preventDefault();
        }
      });

      /* 倒计时刷新（任务页） */
      App.tickTimer = setInterval(function () {
        if (App.view !== 'jobs') return;
        U.$$('[data-countdown]').forEach(function (n) {
          n.textContent = U.countdown(n.getAttribute('data-countdown'));
        });
      }, 1000);
    },

    /* ---------------- 启动 ---------------- */
    boot: function () {
      /* 新 Harness 外壳：环境识别 / 命令面板 / 通知 / 本地工作区与终端 / PWA */
      if (global.Harness && global.Harness.init) global.Harness.init();
      /* SSE 实时事件接上（断线自动重连；退订/分发见 sse.js 与各视图钩子） */
      if (global.SSE) global.SSE.start();
      if (global.Runs) global.Runs.bind();
      /* 待决红点初值（后续由 SSE decision.* 实时增减） */
      if (V.Decisions) {
        A.decisions.list('pending', 1).then(function (r) {
          V.Decisions.updateBadge((r && r.pending_count) || 0);
        }).catch(function () { /* 忽略 */ });
      }
      App.refreshStatus().then(function (st) {
        if (st && st.llm_configured === false) {
          /* 首次设置：总览横幅 + 自动打开向导 */
          V.Overview.showBanner(false);
          if (!App.booted) V.Settings.openWizard();
        }
      }).catch(function () { /* 忽略 */ });
      App.statusTimer = setInterval(function () {
        App.refreshStatus();
      }, 15000);
      App.applyRoute();
      App.booted = true;
    },

    init: function () {
      App.bindLogin();
      App.bindGlobal();
      global.FileMgr.init();
      /* v0.32.0：本地 open mode（未配置 token/password）免登录直接进入；
         远程服务器仍先显示登录层。healthz 公开，不会泄露凭据。 */
      var go = function () { App.hideLogin(); App.boot(); };
      if (A.getToken()) { go(); return; }
      A.healthz().then(function (h) {
        App.env = h || {};
        if (h && h.auth_required === false) { go(); return; }
        return A.authStatus().then(function (st) {
          if (st && st.required === false) { go(); return; }
          App.showLogin();
        }).catch(function () { App.showLogin(); });
      }).catch(function () {
        A.authStatus().then(function (st) {
          if (st && st.required === false) go(); else App.showLogin();
        }).catch(function () { App.showLogin(); });
      });
    }
  };

  global.App = App;
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { App.init(); });
  } else {
    App.init();
  }
})(window);
