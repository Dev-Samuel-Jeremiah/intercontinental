/*
 * static/js/app-bridge.js — connects the portal to the phone when it runs inside
 * the school's Android / iPhone app (mobile/). Added to every page by
 * mobileapp.middleware.MobileAppMiddleware, and only for requests from the app.
 *
 * Because this file is served by the website, changing it here changes the app
 * for everyone at the next page load — no Play Store / App Store update.
 *
 *   - push notifications: asks permission once, registers the phone, opens the
 *     right page when a notification is tapped, shows a banner while the app is open
 *   - Android back button: goes back a page, or tucks the app away on the first page
 *   - downloads on iPhone: PDFs, Excel and CSV files open the share sheet
 *     (Save to Files, WhatsApp, Print...). Android downloads are handled natively.
 *   - Print buttons work (window.print → the phone's print dialog)
 *   - "Please update" when the installed app is older than APP_MIN_VERSION
 */
(function () {
  'use strict';
  var Cap = window.Capacitor;
  if (!Cap || !Cap.isNativePlatform || !Cap.isNativePlatform()) return;
  if (window.__appBridge) return;
  window.__appBridge = true;

  var P = Cap.Plugins || {};
  var platform = Cap.getPlatform();             // 'android' | 'ios'
  var CONFIG_URL = '/app/config/';
  document.documentElement.classList.add('in-app', 'in-app-' + platform);

  function store(kind) { try { return window[kind]; } catch (e) { return null; } }
  var session = store('sessionStorage');

  function csrf() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (m) return decodeURIComponent(m[1]);
    var input = document.querySelector('input[name=csrfmiddlewaretoken]');
    return input ? input.value : '';
  }

  function go(url) {
    if (!url) return;
    try {
      var u = new URL(url, location.href);
      if (u.origin === location.origin) { location.href = u.pathname + u.search + u.hash; return; }
    } catch (e) { /* fall through */ }
    location.href = url;
  }

  function versionLess(a, b) {
    var x = String(a || '0').split('.'), y = String(b || '0').split('.');
    for (var i = 0; i < Math.max(x.length, y.length); i++) {
      var p = parseInt(x[i] || 0, 10), q = parseInt(y[i] || 0, 10);
      if (p !== q) return p < q;
    }
    return false;
  }

  function getConfig() {
    return fetch(CONFIG_URL, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; });
  }

  // ── Small banner (foreground notifications, download progress) ──────────────
  function banner(title, body, onTap) {
    var el = document.createElement('div');
    el.setAttribute('role', 'status');
    el.style.cssText = 'position:fixed;left:12px;right:12px;top:calc(env(safe-area-inset-top) + 12px);' +
      'z-index:2147483647;background:#0f244b;color:#f2f5fb;border:1px solid rgba(244,210,31,.35);' +
      'border-radius:14px;padding:12px 14px;box-shadow:0 10px 30px rgba(0,0,0,.35);font:500 14px/1.35 ' +
      'system-ui,-apple-system,sans-serif;transition:opacity .25s,transform .25s;';
    var b = document.createElement('b');
    b.textContent = title || '';
    b.style.cssText = 'display:block;margin-bottom:2px;color:#ffe580';
    el.appendChild(b);
    if (body) { var s = document.createElement('span'); s.textContent = body; el.appendChild(s); }
    el.addEventListener('click', function () { el.remove(); if (onTap) onTap(); });
    document.body.appendChild(el);
    setTimeout(function () { el.style.opacity = '0'; el.style.transform = 'translateY(-8px)'; }, 5000);
    setTimeout(function () { el.remove(); }, 5400);
    return el;
  }

  // ── Update prompt ──────────────────────────────────────────────────────────
  function checkVersion(cfg) {
    if (!P.App || !cfg || !cfg.min_version) return;
    P.App.getInfo().then(function (info) {
      if (!versionLess(info.version, cfg.min_version)) return;
      var url = platform === 'ios' ? cfg.ios_url : cfg.android_url;
      var wrap = document.createElement('div');
      wrap.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:rgba(8,26,58,.96);color:#f2f5fb;' +
        'display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:32px;' +
        'font:400 16px/1.5 system-ui,-apple-system,sans-serif;';
      wrap.innerHTML = '<div style="font-size:22px;font-weight:700;margin-bottom:8px">Update needed</div>' +
        '<div style="opacity:.75;max-width:320px;margin-bottom:24px">A newer version of the app is available. ' +
        'Please update to keep using it.</div>';
      if (url) {
        var a = document.createElement('a');
        a.href = url;
        a.textContent = 'Update now';
        a.style.cssText = 'background:#f4d21f;color:#081a3a;font-weight:700;padding:12px 28px;border-radius:12px;' +
          'text-decoration:none';
        wrap.appendChild(a);
      }
      document.body.appendChild(wrap);
    });
  }

  // ── Push notifications ─────────────────────────────────────────────────────
  var FM = P.FirebaseMessaging;

  function listenForNotifications() {
    if (!FM) return;
    FM.addListener('notificationActionPerformed', function (event) {
      var data = (event && event.notification && event.notification.data) || {};
      go(data.url);
    });
    FM.addListener('notificationReceived', function (event) {
      var n = (event && event.notification) || {};
      var data = n.data || {};
      // iPhone shows its own banner while the app is open (presentationOptions); Android doesn't.
      if (platform === 'android') banner(n.title, n.body, function () { go(data.url); });
      // Let the page's own bell refresh itself if it listens for this.
      try { window.dispatchEvent(new CustomEvent('app:notification', { detail: n })); } catch (e) { /* old webview */ }
    });
  }

  function registerForPush(cfg) {
    if (!FM || !cfg || !cfg.push || !cfg.signed_in) return;
    if (session && session.getItem('appPushRegistered')) return;
    var setup = platform === 'android' && FM.createChannel
      ? FM.createChannel({ id: 'school', name: 'School notices', description: 'Notices from the school',
                           importance: 4, visibility: 1 }).catch(function () {})
      : Promise.resolve();
    setup.then(function () { return FM.checkPermissions(); })
      .then(function (p) { return p.receive === 'granted' ? p : FM.requestPermissions(); })
      .then(function (p) {
        if (p.receive !== 'granted') {
          if (session) session.setItem('appPushRegistered', 'no');
          throw new Error('not allowed');
        }
        return Promise.all([FM.getToken(), P.App ? P.App.getInfo() : Promise.resolve({}),
                            P.Device ? P.Device.getInfo().catch(function () { return {}; }) : Promise.resolve({})]);
      })
      .then(function (r) {
        var token = r[0] && r[0].token, info = r[1] || {}, dev = r[2] || {};
        if (!token) return;
        return fetch(cfg.register_url, {
          method: 'POST', credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
          body: JSON.stringify({ token: token, platform: platform, app_version: info.version || '',
                                 device_name: dev.model || '' })
        }).then(function (res) { if (res.ok && session) session.setItem('appPushRegistered', '1'); });
      })
      .catch(function () { /* permission refused or offline — try again next launch */ });
  }

  // A new sign-in on this phone should register the token for the new person.
  document.addEventListener('submit', function (e) {
    var action = (e.target && e.target.getAttribute('action')) || location.pathname;
    if (/login|logout/i.test(action) && session) session.removeItem('appPushRegistered');
  }, true);

  // ── Android back button ────────────────────────────────────────────────────
  if (platform === 'android' && P.App) {
    P.App.addListener('backButton', function (e) {
      if (e && e.canGoBack) history.back(); else P.App.minimizeApp();
    });
  }

  // ── Print buttons ──────────────────────────────────────────────────────────
  if (P.AppPrint) {
    window.print = function () { P.AppPrint.print({ name: document.title || 'Document' }); };
  }

  // ── Downloads on iPhone ────────────────────────────────────────────────────
  // iOS can't save a downloaded file from inside the app, so fetch it and open the share sheet.
  var FILE_LINK = /(\.(pdf|xlsx?|csv|docx?|zip|ics)(\?|#|$))|([?&](download|export|pdf|csv|format)=)|(\/(download|export|exports?|backup)s?[\/_-]?)/i;

  function filenameFrom(res, url) {
    var cd = res.headers.get('Content-Disposition') || '';
    var m = cd.match(/filename\*=UTF-8''([^;]+)/i) || cd.match(/filename="?([^";]+)"?/i);
    if (m) return decodeURIComponent(m[1]).replace(/[\/\\]/g, '_');
    var last = new URL(url, location.href).pathname.split('/').filter(Boolean).pop() || 'file';
    var type = (res.headers.get('Content-Type') || '').split(';')[0];
    var ext = { 'application/pdf': '.pdf', 'text/csv': '.csv', 'text/calendar': '.ics',
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': '.xlsx',
                'application/vnd.ms-excel': '.xls', 'application/zip': '.zip',
                'application/vnd.openxmlformats-officedocument.wordprocessingml.document': '.docx' }[type] || '';
    return /\.[a-z0-9]{2,4}$/i.test(last) ? last : last + ext;
  }

  function blobToBase64(blob) {
    return new Promise(function (resolve, reject) {
      var r = new FileReader();
      r.onload = function () { resolve(String(r.result).split(',')[1]); };
      r.onerror = reject;
      r.readAsDataURL(blob);
    });
  }

  function shareDownload(url) {
    var note = banner('Preparing file…', '');
    return fetch(url, { credentials: 'same-origin' }).then(function (res) {
      var type = res.headers.get('Content-Type') || '';
      var cd = res.headers.get('Content-Disposition') || '';
      if (!res.ok || (type.indexOf('text/html') === 0 && cd.indexOf('attachment') !== 0)) {
        note.remove();
        location.href = url;                     // an ordinary page after all
        return;
      }
      var name = filenameFrom(res, url);
      return res.blob().then(blobToBase64).then(function (data) {
        return P.Filesystem.writeFile({ path: name, data: data, directory: 'CACHE' });
      }).then(function (file) {
        note.remove();
        return P.Share.share({ title: name, files: [file.uri] });
      });
    }).catch(function (err) {
      note.remove();
      if (err && /cancel/i.test(String(err.message || err))) return;
      banner('Could not open the file', 'Please try again.');
    });
  }

  if (platform === 'ios' && P.Filesystem && P.Share) {
    document.addEventListener('click', function (e) {
      if (e.defaultPrevented || e.button !== 0) return;
      var a = e.target.closest && e.target.closest('a[href]');
      if (!a) return;
      var href = a.getAttribute('href');
      if (!href || href.charAt(0) === '#' || /^(javascript|mailto|tel|sms|whatsapp):/i.test(href)) return;
      var u;
      try { u = new URL(a.href, location.href); } catch (err) { return; }
      if (u.origin !== location.origin) return;
      if (a.hasAttribute('download') || FILE_LINK.test(u.pathname + u.search)) {
        e.preventDefault();
        shareDownload(u.href);
      } else if (a.target === '_blank') {
        e.preventDefault();                      // iOS ignores new tabs; open it here instead
        location.href = u.href;
      }
    }, false);
  }

  // ── Start ──────────────────────────────────────────────────────────────────
  listenForNotifications();
  var cached = session && session.getItem('appConfig');
  var settled = session && session.getItem('appPushRegistered');   // '1' done, 'no' refused, this launch
  (cached && settled ? Promise.resolve(JSON.parse(cached)) : getConfig()).then(function (cfg) {
    if (!cfg) return;
    if (session) session.setItem('appConfig', JSON.stringify(cfg));
    checkVersion(cfg);
    registerForPush(cfg);
  });
})();
