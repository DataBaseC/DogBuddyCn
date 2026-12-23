/* ============================================================
   DogBuddyCn 控制台 · views-approval.js
   审批设置（高危命令审批，ROADMAP T4 / v0.33.0）：
   —— 审批策略 approval.mode：manual（人工审批）/ auto（自动审批）/ full（全部权限）
   —— 放行清单 approval.allowlist（仅人工审批模式生效）
   —— 托管代审 approval.escalation_review（仅人工审批模式生效）
   以「设置卡片」形式挂进设置视图（同 views-profiles.js 的注入模式）。
   后端契约：
     GET  /api/config                → {config: {...}}（approval.* 已暴露）
     POST /api/config {key, value}   → 写单键（对应 ConfigService.set(key,value)）
   ============================================================ */
(function (global) {
  'use strict';
  var U = global.UI, A = global.API;
  global.DogBuddyViews = global.DogBuddyViews || {};

  var KEY_ALLOWLIST = 'approval.allowlist';
  var KEY_ESCALATION = 'approval.escalation_review';
  var KEY_MODE = 'approval.mode';
  var MODES = ['manual', 'auto', 'full'];

  var MODE_NAMES = {
    manual: '人工审批',
    auto: '自动审批',
    full: '全部权限'
  };

  var MODE_DESC = {
    manual: '默认。危险命令、不可逆命令、宿主机 server_exec 会进入「待决」，由你点批准/拒绝。',
    auto: '所有确认类操作自动放行（含不可逆命令与 server_exec），不再进入待决；工作区边界、PLAN 只读、ServerPanel 文件保护仍生效。每次自动放行都会写审批审计。',
    full: '自动审批 + 允许 shell/文件工具越界 + 允许无人值守 AUTO；PLAN 只读、ServerPanel 文件保护与作用域裁决仍然生效。请仅在完全信任该环境时使用。'
  };

  var Approval = {
    /** @type {Array<string>} 放行清单（仅 manual 生效） */
    allowlist: [],
    /** @type {boolean} 托管代审开关（仅 manual 生效） */
    escalationReview: false,
    /** @type {'manual'|'auto'|'full'} 审批策略 */
    mode: 'manual',
    /** @type {boolean} 配置是否已从后端读到（读不到保持默认值） */
    loaded: false,

    /* ---------------- 配置读取（多形状兼容） ---------------- */

    /**
     * 从 GET /api/config 的原始响应里取一个配置键。
     * 兼容形状：{config:{key:value,...}} / {values:{...}} / 平铺 / {keys:[{key,value}]}。
     * @param {*} raw
     * @param {string} key
     * @returns {*}
     */
    pick: function (raw, key) {
      if (!raw || typeof raw !== 'object') return undefined;
      var bags = [raw, raw.config, raw.values, raw.settings];
      for (var i = 0; i < bags.length; i++) {
        var bag = bags[i];
        if (bag && typeof bag === 'object' && key in bag) return bag[key];
      }
      if (Array.isArray(raw.keys)) {
        for (var j = 0; j < raw.keys.length; j++) {
          var item = raw.keys[j];
          if (item && item.key === key) return item.value;
        }
      }
      return undefined;
    },

    normList: function (v) {
      var arr = Array.isArray(v) ? v : (typeof v === 'string' ? v.split('\n') : []);
      return arr.map(function (s) { return String(s).trim(); })
        .filter(function (s) { return !!s; });
    },

    normMode: function (v) {
      var m = String(v || '').trim().toLowerCase();
      return MODES.indexOf(m) >= 0 ? m : 'manual';
    },

    modeName: function (m) {
      return MODE_NAMES[Approval.normMode(m)] || '人工审批';
    },

    /**
     * 拉取 approval.* 配置（失败静默用默认值，永不 reject）。
     * @returns {Promise<void>}
     */
    load: function () {
      return A.config.get().then(function (raw) {
        Approval.mode = Approval.normMode(Approval.pick(raw, KEY_MODE));
        Approval.allowlist = Approval.normList(Approval.pick(raw, KEY_ALLOWLIST));
        var esc = Approval.pick(raw, KEY_ESCALATION);
        Approval.escalationReview = esc === true || esc === 'true' || esc === 1;
        Approval.loaded = true;
      }).catch(function () {
        /* 后端 /api/config 未就绪：保持默认值，卡片照常展示 */
        Approval.loaded = false;
      });
    },

    /* ---------------- 卡片模板（由 views-settings.js 注入） ---------------- */

    /**
     * 审批设置卡片 HTML：审批策略 + 高级（放行清单 / 托管代审）。
     * @returns {string}
     */
    cardHTML: function () {
      var m = Approval.mode;
      return '<div class="card set-card" data-group="approval">' +
        '<div class="set-card-head"><span class="set-card-icon">' + U.icon('shield', 'sm') + '</span>' +
        '<div><h3>审批设置</h3><p>人工审批 / 自动审批 / 全部权限 · 放行清单 · 托管代审</p></div></div>' +
        '<div class="set-card-body">' +
        '<div class="field"><span class="field-label">审批策略（approval.mode）</span>' +
        '<select class="select" id="appr-mode">' +
        '<option value="manual"' + (m === 'manual' ? ' selected' : '') + '>人工审批（默认）</option>' +
        '<option value="auto"' + (m === 'auto' ? ' selected' : '') + '>自动审批（推荐：不再问，全部留审计）</option>' +
        '<option value="full"' + (m === 'full' ? ' selected' : '') + '>全部权限（自动审批 + 越界 + 无人值守 AUTO）</option>' +
        '</select>' +
        '<div class="hint" id="appr-mode-desc">' + U.esc(MODE_DESC[m] || MODE_DESC.manual) + '</div></div>' +
        '<div class="appr-warn" id="appr-warn">' +
        '<b>当前策略：' + U.esc(MODE_NAMES[m] || '人工审批') + '</b> · ' +
        (m === 'manual'
          ? '命中危险/不可逆/宿主机命令时进入「待决」，需要人工点批准。'
          : '不再进入待决，自动放行并写 <code>approval:auto_approved</code> 审计。' +
            (m === 'full' ? ' full 额外允许 shell/文件越界与无人值守 AUTO。' : '')) +
        '</div>' +
        '<details class="appr-adv"' + (m === 'manual' ? ' open' : '') + '>' +
        '<summary>高级：放行清单 / 托管代审（仅人工审批模式生效）</summary>' +
        '<div class="appr-adv-body">' +
        '<div class="field"><span class="field-label">放行清单（approval.allowlist）</span>' +
        '<textarea class="textarea mono" id="appr-allowlist" rows="4" ' +
        'placeholder="每行一条允许的 shell 命令前缀 / 模式，例如：&#10;git status&#10;ls&#10;npm run build"></textarea>' +
        '<div class="hint">仅 manual 模式生效：命中清单的命令免审批（需工位 trust=elevated）。' +
        'auto/full 模式已经自动放行，无需维护清单。</div></div>' +
        '<div class="set-row appr-esc-row">' +
        '<div><span class="field-label">托管代审（approval.escalation_review）</span>' +
        '<div class="hint">仅 manual 模式生效：非常规命令先由独立审查代理把关；不可逆命令仍需要你亲自批准。</div></div>' +
        '<label class="switch"><input type="checkbox" id="appr-esc"' +
        (Approval.escalationReview ? ' checked' : '') + '><i></i></label>' +
        '</div></div></details>' +
        (Approval.loaded ? '' :
          '<div class="hint appr-offline">⚠ 未读到后端 /api/config 当前值，展示的是默认值；保存后即按新值生效。</div>') +
        '</div>' +
        '<div class="set-card-foot"><div class="spacer"></div>' +
        '<button class="btn btn-primary btn-sm" id="appr-save">' + U.icon('save', 'sm') + '保存审批设置</button>' +
        '</div></div>';
    },

    /* ---------------- 交互 ---------------- */

    refreshHint: function () {
      var sel = document.getElementById('appr-mode');
      var desc = document.getElementById('appr-mode-desc');
      var warn = document.getElementById('appr-warn');
      if (!sel) return;
      var m = Approval.normMode(sel.value);
      if (desc) desc.textContent = MODE_DESC[m] || MODE_DESC.manual;
      if (warn) {
        warn.innerHTML = '<b>当前策略：' + U.esc(MODE_NAMES[m]) + '</b> · ' +
          (m === 'manual'
            ? '命中危险/不可逆/宿主机命令时进入「待决」，需要人工点批准。'
            : '不再进入待决，自动放行并写 <code>approval:auto_approved</code> 审计。' +
              (m === 'full' ? ' full 额外允许 shell/文件越界与无人值守 AUTO。' : ''));
      }
    },

    bind: function () {
      var ta = document.getElementById('appr-allowlist');
      if (ta) ta.value = Approval.allowlist.join('\n');
      var sel = document.getElementById('appr-mode');
      if (sel) {
        sel.value = Approval.mode;
        sel.addEventListener('change', Approval.refreshHint);
      }
      Approval.refreshHint();
      var btn = document.getElementById('appr-save');
      if (btn) btn.addEventListener('click', function () { Approval.save(btn); });
    },

    /** 写配置（逐键 POST /api/config），返回 Promise */
    _persist: function (mode, list, esc) {
      return A.config.set(KEY_MODE, mode).then(function () {
        return A.config.set(KEY_ALLOWLIST, list);
      }).then(function () {
        return A.config.set(KEY_ESCALATION, esc);
      });
    },

    save: function (btn) {
      var ta = document.getElementById('appr-allowlist');
      var sw = document.getElementById('appr-esc');
      var sel = document.getElementById('appr-mode');
      var list = Approval.normList(ta ? ta.value : '');
      var esc = !!(sw && sw.checked);
      var mode = Approval.normMode(sel ? sel.value : Approval.mode);
      var wasMode = Approval.mode;

      var doSave = function () {
        if (btn) { btn.disabled = true; btn.textContent = '保存中…'; }
        Approval._persist(mode, list, esc).then(function () {
          Approval.allowlist = list;
          Approval.escalationReview = esc;
          Approval.mode = mode;
          Approval.loaded = true;
          U.toast('success', '审批设置已保存：' + Approval.modeName(mode) +
            '（放行 ' + list.length + ' 条；仅 manual 生效）');
          var warn = document.getElementById('appr-warn');
          if (warn) Approval.refreshHint();
        }).catch(function (e) {
          U.toast('error', '保存失败：' + (e && e.message ? e.message : e));
        }).then(function () {
          if (btn) {
            btn.disabled = false;
            btn.innerHTML = U.icon('save', 'sm') + '保存审批设置';
          }
        });
      };

      if (mode === 'full' && wasMode !== 'full' && U.confirm) {
        U.confirm({
          title: '开启「全部权限」？',
          danger: true,
          okLabel: '确认开启',
          text: '开启后：危险/不可逆/宿主机命令自动放行，shell 与文件工具可越界，无人值守 AUTO 也可执行。' +
                '每次自动放行会写审计；PLAN 只读、ServerPanel 文件保护与作用域裁决仍然生效。'
        }).then(function (ok) { if (ok) doSave(); });
        return;
      }
      doSave();
    }
  };

  global.DogBuddyViews.Approval = Approval;
})(window);
