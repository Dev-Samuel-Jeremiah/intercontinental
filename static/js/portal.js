(function () {
  var sidebar   = document.getElementById('sidebar');
  var toggleBtn = document.getElementById('sidebarToggle');
  var mobileBtn = document.getElementById('mobileMenuBtn');
  var overlay   = document.getElementById('overlay');
  var body      = document.body;
  var T         = document.body.getAttribute('data-school') || '';
  var SKEY      = 'sb_open_' + T;          /* '1' = the person opened the sidebar; folded otherwise */
  function get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }

  /* Wrap each group's links so the open/close can animate height */
  document.querySelectorAll('.group-items').forEach(function (g) {
    var inner = document.createElement('div');
    inner.className = 'group-inner';
    while (g.firstChild) inner.appendChild(g.firstChild);
    g.appendChild(inner);
  });

  /* Light / dark mode, remembered on this browser */
  var themeBtn = document.getElementById('themeBtn'), root = document.documentElement;
  function showTheme() {
    var light = root.getAttribute('data-theme') === 'light', label = light ? 'Switch to dark mode' : 'Switch to light mode';
    if (!themeBtn) return;
    themeBtn.innerHTML = '<i class="bi ' + (light ? 'bi-moon-stars' : 'bi-sun') + '"></i>';
    themeBtn.title = label; themeBtn.setAttribute('aria-label', label);
    var meta = document.getElementById('themeColor'); if (meta) meta.content = light ? '#f3f5fa' : '#081a3a';
  }
  showTheme();
  if (themeBtn) themeBtn.addEventListener('click', function () {
    var light = root.getAttribute('data-theme') !== 'light';
    if (light) root.setAttribute('data-theme', 'light'); else root.removeAttribute('data-theme');
    set('portal_theme', light ? 'light' : 'dark');
    showTheme();
  });

  /* Sidebar collapse (desktop): folded by default; the toggle opens it and remembers that */
  if (toggleBtn) toggleBtn.addEventListener('click', function () {
    body.classList.toggle('sb-collapsed');
    set(SKEY, body.classList.contains('sb-collapsed') ? '0' : '1');
  });

  /* Mobile drawer */
  function closeMobile() { sidebar.classList.remove('visible'); overlay.classList.remove('active'); }
  if (mobileBtn) mobileBtn.addEventListener('click', function () { sidebar.classList.add('visible'); overlay.classList.add('active'); });
  overlay.addEventListener('click', closeMobile);
  window.addEventListener('resize', function () { if (window.innerWidth >= 992) closeMobile(); });

  /* Section groups: inside a module they start folded, like the modules themselves */
  window.toggleGroup = function (id) {
    var grp = document.getElementById(id);
    if (!grp) return;
    grp.classList.toggle('closed');
    set('grp_' + id + '_' + T, grp.classList.contains('closed') ? '0' : '1');
  };
  document.querySelectorAll('.nav-group').forEach(function (grp) {
    var saved = get('grp_' + grp.id + '_' + T), folds = grp.closest('.nav-module:not(.single)');
    if (saved === '0' || (folds && saved !== '1')) grp.classList.add('closed');
  });

  /* Modules (My Work, Academics, Administration…) */
  function openModule(mod, open, remember) {
    mod.classList.toggle('open', open);
    mod.querySelector('.mod-hdr').setAttribute('aria-expanded', open ? 'true' : 'false');
    if (remember) set('mod_' + mod.id + '_' + T, open ? '1' : '0');
  }
  window.toggleModule = function (id) {
    var mod = document.getElementById(id);
    if (!mod) return;
    if (body.classList.contains('sb-collapsed') && window.innerWidth >= 992) {   /* from the rail: open the sidebar on it */
      body.classList.remove('sb-collapsed');
      set(SKEY, '1');
      openModule(mod, true, true);
      return;
    }
    openModule(mod, !mod.classList.contains('open'), true);
  };
  window.collapseModules = function () {
    document.querySelectorAll('.nav-module').forEach(function (m) { openModule(m, false, true); });
  };
  document.querySelectorAll('.nav-module').forEach(function (mod) {
    if (!mod.querySelector('.nav-group')) { mod.remove(); return; }
    var saved = get('mod_' + mod.id + '_' + T);
    if (saved === '1' || (saved === null && mod.getAttribute('data-open') === '1')) openModule(mod, true, false);
  });

  /* Active item: longest matching href wins */
  var navScroll = document.querySelector('.nav-scroll');
  var SCROLL_KEY = 'sb_scroll_' + T;
  var path = window.location.pathname, best = null, bestLen = 0;
  document.querySelectorAll('.nav-item').forEach(function (a) {
    var href = a.getAttribute('href') || '';
    if (href && href !== '#' && href !== '/' && path.indexOf(href) === 0 && href.length > bestLen) { best = a; bestLen = href.length; }
    if (href === '/' && path === '/') { best = a; bestLen = 1; }
  });
  if (best) {
    best.classList.add('active');
    var g = best.closest('.nav-group');
    if (g) g.classList.remove('closed');
    var m = best.closest('.nav-module');
    if (m) { m.classList.add('has-active'); openModule(m, true, false); }
  }
  /* Breadcrumb: if the page didn't set one, show "Section / Page" from the menu */
  var crumbPage = document.getElementById('crumbPage'), crumbGroup = document.getElementById('crumbGroup');
  if (best && crumbPage && crumbPage.textContent.trim() === document.querySelector('.brand-name').textContent.trim()) {
    var grpLabel = best.closest('.nav-group') && best.closest('.nav-group').querySelector('.sec-label');
    crumbPage.textContent = (best.querySelector('.ni-label') || best).textContent.trim();
    if (grpLabel) crumbGroup.innerHTML = grpLabel.textContent.trim() + ' <span class="crumb-sep">/</span>';
  }
  var savedScroll = parseInt(get(SCROLL_KEY) || '0', 10);
  if (navScroll && savedScroll) navScroll.scrollTop = savedScroll;
  else if (best && navScroll) setTimeout(function () { navScroll.scrollTop = Math.max(0, best.offsetTop - navScroll.offsetHeight / 2); }, 60);
  document.querySelectorAll('.nav-item').forEach(function (a) {
    a.addEventListener('click', function () { if (navScroll) set(SCROLL_KEY, navScroll.scrollTop); });
  });
  document.querySelectorAll('a[href*="logout"]').forEach(function (a) {
    a.addEventListener('click', function () { try { localStorage.removeItem(SCROLL_KEY); } catch (e) {} });
  });

  /* Tooltips for the collapsed sidebar */
  var tip = document.getElementById('sbTip');
  document.querySelectorAll('.nav-item, .mod-hdr').forEach(function (a) {
    a.addEventListener('mouseenter', function () {
      if (!body.classList.contains('sb-collapsed') || window.innerWidth < 992) return;
      var r = a.getBoundingClientRect();
      tip.textContent = a.getAttribute('data-tooltip') || a.textContent.trim();
      tip.style.left = (r.right + 12) + 'px'; tip.style.top = (r.top + r.height / 2) + 'px';
      tip.classList.add('show');
    });
    a.addEventListener('mouseleave', function () { tip.classList.remove('show'); });
  });

  /* Sidebar search filter */
  var navSearch = document.getElementById('navSearch'), navEmpty = document.getElementById('navEmpty');
  if (navSearch) navSearch.addEventListener('input', function () {
    var q = navSearch.value.trim().toLowerCase(), any = false;
    navScroll.classList.toggle('searching', !!q);
    document.querySelectorAll('.nav-group').forEach(function (grp) {
      var hits = 0;
      grp.querySelectorAll('.nav-item').forEach(function (a) {
        var match = !q || a.textContent.toLowerCase().indexOf(q) > -1;
        a.classList.toggle('hidden-by-search', !match);
        if (match) hits++;
      });
      grp.classList.toggle('hidden-by-search', hits === 0);
      if (hits) any = true;
    });
    document.querySelectorAll('.nav-module').forEach(function (mod) {
      mod.classList.toggle('hidden-by-search', !mod.querySelector('.nav-group:not(.hidden-by-search)'));
    });
    navEmpty.style.display = any ? 'none' : 'block';
  });

  /* User dropdown */
  var userMenu = document.getElementById('userMenu'), userBtn = document.getElementById('userBtn');
  if (userBtn) {
    userBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      var open = userMenu.classList.toggle('open');
      userBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    document.addEventListener('click', function (e) {
      if (!userMenu.contains(e.target)) { userMenu.classList.remove('open'); userBtn.setAttribute('aria-expanded', 'false'); }
    });
  }

  /* Messages: dismiss + auto-hide successes */
  function dismiss(al) { al.classList.add('leaving'); setTimeout(function () { al.remove(); }, 420); }
  document.querySelectorAll('.dashboard-messages .alert').forEach(function (al) {
    var btn = al.querySelector('.alert-close');
    if (btn) btn.addEventListener('click', function () { dismiss(al); });
    if (al.classList.contains('alert-success') || al.classList.contains('alert-info')) {
      var t = document.createElement('span'); t.className = 'alert-timer'; al.appendChild(t);
      var timer = setTimeout(function () { dismiss(al); }, 6000);
      al.addEventListener('mouseenter', function () { clearTimeout(timer); t.style.animationPlayState = 'paused'; });
    }
  });

  /* Back to top */
  var toTop = document.getElementById('toTop');
  window.addEventListener('scroll', function () { toTop.classList.toggle('show', window.scrollY > 500); }, { passive: true });
  toTop.addEventListener('click', function () { window.scrollTo({ top: 0, behavior: 'smooth' }); });

  /* Page progress bar on navigation */
  var bar = document.getElementById('pageProgress');
  function startProgress() { bar.style.opacity = '1'; bar.style.width = '70%'; }
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[href]');
    if (!a || e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey || a.target === '_blank') return;
    var href = a.getAttribute('href');
    if (!href || href.charAt(0) === '#' || href.indexOf('javascript:') === 0 || href.indexOf('mailto:') === 0 || a.hasAttribute('download')) return;
    startProgress();
  });
  document.addEventListener('submit', function (e) { if (!e.defaultPrevented) startProgress(); });
  window.addEventListener('pageshow', function () { bar.style.width = '0'; bar.style.opacity = '0'; });

  /* Command palette */
  var cmdk = document.getElementById('cmdk'), cmdInput = document.getElementById('cmdkInput'),
      cmdList = document.getElementById('cmdkList'), trigger = document.getElementById('cmdTrigger'), sel = 0, shown = [];
  var isMac = /Mac|iPhone|iPad/.test(navigator.platform || '');
  document.getElementById('cmdKey').textContent = isMac ? '⌘ K' : 'Ctrl K';
  var pages = [];
  document.querySelectorAll('.nav-group').forEach(function (grp) {
    var label = (grp.querySelector('.sec-label') || {}).textContent || '';
    grp.querySelectorAll('.nav-item').forEach(function (a) {
      var ic = a.querySelector('i');
      pages.push({ group: label.trim(), label: (a.querySelector('.ni-label') || a).textContent.trim(), href: a.getAttribute('href'), icon: ic ? ic.className : 'bi bi-link-45deg' });
    });
  });
  function esc(s) { return s.replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function render() {
    var q = cmdInput.value.trim().toLowerCase();
    shown = pages.filter(function (p) { return !q || (p.label + ' ' + p.group).toLowerCase().indexOf(q) > -1; });
    if (!shown.length) { cmdList.innerHTML = '<div class="cmdk-empty">No pages match “' + esc(cmdInput.value) + '”</div>'; return; }
    sel = Math.min(sel, shown.length - 1);
    var html = '', last = null;
    shown.forEach(function (p, i) {
      if (p.group !== last) { html += '<div class="cmdk-group">' + esc(p.group) + '</div>'; last = p.group; }
      html += '<a class="cmdk-item' + (i === sel ? ' sel' : '') + '" data-i="' + i + '" href="' + esc(p.href) + '"><i class="' + esc(p.icon) + '"></i>' + esc(p.label) + '<span class="go bi bi-arrow-return-left"></span></a>';
    });
    cmdList.innerHTML = html;
    var s = cmdList.querySelector('.sel'); if (s) s.scrollIntoView({ block: 'nearest' });
  }
  function openCmd() { cmdk.classList.add('open'); cmdk.setAttribute('aria-hidden', 'false'); cmdInput.value = ''; sel = 0; render(); setTimeout(function () { cmdInput.focus(); }, 30); }
  function closeCmd() { cmdk.classList.remove('open'); cmdk.setAttribute('aria-hidden', 'true'); }
  trigger.addEventListener('click', openCmd);
  cmdk.addEventListener('click', function (e) { if (e.target === cmdk) closeCmd(); });
  cmdInput.addEventListener('input', function () { sel = 0; render(); });
  cmdList.addEventListener('mousemove', function (e) {
    var it = e.target.closest('.cmdk-item'); if (!it) return;
    var i = +it.getAttribute('data-i'); if (i !== sel) { sel = i; cmdList.querySelectorAll('.cmdk-item').forEach(function (x) { x.classList.toggle('sel', +x.getAttribute('data-i') === sel); }); }
  });
  document.addEventListener('keydown', function (e) {
    if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); cmdk.classList.contains('open') ? closeCmd() : openCmd(); return; }
    if (!cmdk.classList.contains('open')) return;
    if (e.key === 'Escape') { closeCmd(); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); sel = Math.min(sel + 1, shown.length - 1); render(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); sel = Math.max(sel - 1, 0); render(); }
    else if (e.key === 'Enter' && shown[sel]) { e.preventDefault(); startProgress(); window.location.href = shown[sel].href; }
  });
})();
