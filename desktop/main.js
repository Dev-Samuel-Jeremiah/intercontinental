/*
 * desktop/main.js — the Intercontinental School desktop app (Windows, macOS, Linux).
 *
 * The app is a window onto the live school portal, exactly like the Android app:
 * every page, fix and new feature released on the website appears here at the next
 * page load, with nothing to reinstall. Only this shell (icon, window, menus) ever
 * needs a new installer, and the app says so when one is published.
 *
 * Written for two Electron versions from one file: the current Electron for
 * Windows 10/11, macOS 12+ and Linux, and Electron 22 (the last to run on
 * Windows 7, 8 and 8.1, and macOS 10.13–11). Keep to APIs both have, and to
 * JavaScript that Node 16 understands.
 */
'use strict';

const { app, BrowserWindow, Menu, Notification, dialog, net, session, shell, nativeTheme } = require('electron');
const fs = require('fs');
const path = require('path');

const PORTAL = 'https://intercontinentalschools.com.ng';
const START_URL = PORTAL + '/app/';
const CONFIG_URL = PORTAL + '/app/config/';
const DOWNLOADS_PAGE = PORTAL + '/download/';
// The portal treats requests carrying this token as the app (signed in between launches, see mobileapp/middleware.py)
const APP_TOKEN = 'IntercontinentalSchoolApp';
// Pages that open inside the app; everything else opens in the computer's own browser
const INSIDE_HOSTS = ['intercontinentalschools.com.ng', 'www.intercontinentalschools.com.ng'];
const PAYMENT_HOSTS = ['paystack.com', 'paystack.co'];
const BACKGROUND = '#081a3a';
const UPDATE_EVERY_MS = 6 * 60 * 60 * 1000;
const LEGACY = parseInt(process.versions.electron, 10) < 23;   // the Windows 7 / old macOS build

let mainWindow = null;

app.setAppUserModelId('ng.com.intercontinentalschools.portal');        // Windows notifications and taskbar

// ─────────────────────────────────────────────────────────────────────────────
// One copy of the app at a time
// ─────────────────────────────────────────────────────────────────────────────

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', function () {
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  });
  app.whenReady().then(start);
}

app.on('window-all-closed', function () {
  if (process.platform !== 'darwin') app.quit();
});

app.on('activate', function () {
  if (mainWindow) mainWindow.show();
  else if (app.isReady()) createWindow();
});

// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────

function hostOf(url) {
  try { return new URL(url).hostname.toLowerCase(); } catch (e) { return ''; }
}

function isInside(url) {
  return INSIDE_HOSTS.indexOf(hostOf(url)) > -1 && /^https:/i.test(url);
}

function isPayment(url) {
  var host = hostOf(url);
  return /^https:/i.test(url) && PAYMENT_HOSTS.some(function (h) { return host === h || host.endsWith('.' + h); });
}

function openOutside(url) {
  if (/^(https?|mailto|tel):/i.test(url)) shell.openExternal(url).catch(function () {});
}

function stateFile() {
  return path.join(app.getPath('userData'), 'window-state.json');
}

function readJSON(file, fallback) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch (e) { return fallback; }
}

function writeJSON(file, data) {
  try { fs.writeFileSync(file, JSON.stringify(data)); } catch (e) { /* not important enough to stop for */ }
}

function versionLess(a, b) {
  var x = String(a || '0').split('.'), y = String(b || '0').split('.');
  for (var i = 0; i < Math.max(x.length, y.length); i++) {
    var p = parseInt(x[i] || 0, 10), q = parseInt(y[i] || 0, 10);
    if (p !== q) return p < q;
  }
  return false;
}

function goBack(wc) {
  var h = wc.navigationHistory;
  if (h && h.canGoBack && h.canGoBack()) h.goBack();
  else if (!h && wc.canGoBack()) wc.goBack();
}

function goForward(wc) {
  var h = wc.navigationHistory;
  if (h && h.canGoForward && h.canGoForward()) h.goForward();
  else if (!h && wc.canGoForward()) wc.goForward();
}

// ─────────────────────────────────────────────────────────────────────────────
// Start-up
// ─────────────────────────────────────────────────────────────────────────────

function start() {
  nativeTheme.themeSource = 'dark';
  var ses = session.defaultSession;
  var platform = { win32: 'Windows', darwin: 'macOS', linux: 'Linux' }[process.platform] || process.platform;
  // Chrome's own user agent plus the app's token: sites see an ordinary up-to-date browser
  var ua = ses.getUserAgent().replace(/\s(Electron|intercontinental-school-desktop|Intercontinental School)\/\S+/gi, '');
  ses.setUserAgent(ua + ' ' + APP_TOKEN + '/' + app.getVersion() + ' (Desktop; ' + platform + (LEGACY ? '; legacy' : '') + ')');

  // Camera (photos, clock-in selfies), notifications and the clipboard, for the school's own pages only
  var allowed = ['notifications', 'media', 'clipboard-sanitized-write', 'fullscreen', 'pointerLock'];
  ses.setPermissionRequestHandler(function (wc, permission, callback, details) {
    var url = (details && (details.requestingUrl || details.securityOrigin)) || (wc && wc.getURL()) || '';
    callback(allowed.indexOf(permission) > -1 && isInside(url));
  });
  if (ses.setPermissionCheckHandler) {
    ses.setPermissionCheckHandler(function (wc, permission, origin) {
      return allowed.indexOf(permission) > -1 && isInside(origin || '');
    });
  }
  ses.on('will-download', onDownload);

  buildMenu();
  createWindow();
  checkForUpdate(false);
  setInterval(function () { checkForUpdate(false); }, UPDATE_EVERY_MS);
}

function createWindow() {
  var saved = readJSON(stateFile(), {});
  mainWindow = new BrowserWindow({
    width: saved.width || 1280,
    height: saved.height || 820,
    x: saved.x,
    y: saved.y,
    minWidth: 420,
    minHeight: 500,
    show: false,
    title: 'Intercontinental School',
    backgroundColor: BACKGROUND,
    autoHideMenuBar: true,
    icon: path.join(__dirname, 'assets', 'icon-256.png'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: true,
    },
  });
  if (saved.maximized) mainWindow.maximize();
  mainWindow.once('ready-to-show', function () { mainWindow.show(); });
  ['resize', 'move', 'close'].forEach(function (ev) {
    mainWindow.on(ev, function () {
      if (!mainWindow || mainWindow.isMinimized() || mainWindow.isFullScreen()) return;
      var b = mainWindow.getNormalBounds ? mainWindow.getNormalBounds() : mainWindow.getBounds();
      writeJSON(stateFile(), { x: b.x, y: b.y, width: b.width, height: b.height, maximized: mainWindow.isMaximized() });
    });
  });
  mainWindow.on('closed', function () { mainWindow = null; });
  wire(mainWindow.webContents);
  mainWindow.loadURL(START_URL);
}

// ─────────────────────────────────────────────────────────────────────────────
// Each page: where links go, failures, the right-click menu
// ─────────────────────────────────────────────────────────────────────────────

function wire(wc) {
  wc.setWindowOpenHandler(function (details) {
    var url = details.url;
    if (isInside(url) || isPayment(url)) {
      // Reports, receipts and documents that the portal opens in a new tab open in a new app window
      return {
        action: 'allow',
        overrideBrowserWindowOptions: {
          width: 1100, height: 800, backgroundColor: '#ffffff', autoHideMenuBar: true,
          icon: path.join(__dirname, 'assets', 'icon-256.png'),
          webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true,
                            preload: path.join(__dirname, 'preload.js') },
        },
      };
    }
    openOutside(url);
    return { action: 'deny' };
  });

  wc.on('did-create-window', function (child) { wire(child.webContents); });

  wc.on('will-navigate', function (event, url) {
    if (url.indexOf('file:') === 0 || isInside(url) || isPayment(url)) return;
    event.preventDefault();
    openOutside(url);
  });

  wc.on('did-fail-load', function (event, code, description, url, isMainFrame) {
    // -3: the load was replaced by another one (not a failure)
    if (!isMainFrame || code === -3 || !isInside(url)) return;
    wc.loadFile(path.join(__dirname, 'offline.html'), { query: { back: url, reason: description || '' } });
  });

  wc.on('context-menu', function (event, params) {
    var items = [];
    if (params.misspelledWord && params.dictionarySuggestions) {
      params.dictionarySuggestions.slice(0, 5).forEach(function (s) {
        items.push({ label: s, click: function () { wc.replaceMisspelling(s); } });
      });
      if (items.length) items.push({ type: 'separator' });
    }
    if (params.linkURL) {
      items.push({ label: 'Open link in browser', click: function () { openOutside(params.linkURL); } });
      items.push({ label: 'Copy link address', click: function () { require('electron').clipboard.writeText(params.linkURL); } });
      items.push({ type: 'separator' });
    }
    if (params.isEditable) {
      items.push({ role: 'undo' }, { role: 'redo' }, { type: 'separator' }, { role: 'cut' }, { role: 'copy' },
                 { role: 'paste' }, { role: 'selectAll' });
    } else if (params.selectionText) {
      items.push({ role: 'copy' });
    }
    if (params.mediaType === 'image' && params.srcURL) {
      items.push({ label: 'Save image as…', click: function () { wc.downloadURL(params.srcURL); } });
    }
    if (!items.length || items[items.length - 1].type !== 'separator') items.push({ type: 'separator' });
    items.push({ label: 'Back', enabled: canBack(wc), click: function () { goBack(wc); } },
               { label: 'Reload', click: function () { wc.reload(); } },
               { label: 'Print…', click: function () { wc.print(); } });
    Menu.buildFromTemplate(items).popup();
  });

  wc.on('before-input-event', function (event, input) {
    if (input.type !== 'keyDown') return;
    if (input.alt && input.key === 'ArrowLeft') { goBack(wc); event.preventDefault(); }
    else if (input.alt && input.key === 'ArrowRight') { goForward(wc); event.preventDefault(); }
    else if (input.key === 'F5') { wc.reload(); event.preventDefault(); }
  });
}

function canBack(wc) {
  var h = wc.navigationHistory;
  return h && h.canGoBack ? h.canGoBack() : wc.canGoBack();
}

// ─────────────────────────────────────────────────────────────────────────────
// Downloads (report cards, receipts, spreadsheets…): the computer's Save dialog, then a notice
// ─────────────────────────────────────────────────────────────────────────────

function onDownload(event, item) {
  item.on('updated', function (e, state) {
    if (!mainWindow || state !== 'progressing') return;
    var total = item.getTotalBytes();
    mainWindow.setProgressBar(total ? item.getReceivedBytes() / total : 2);
  });
  item.once('done', function (e, state) {
    if (mainWindow) mainWindow.setProgressBar(-1);
    if (state !== 'completed') return;
    var file = item.getSavePath();
    if (Notification.isSupported()) {
      var note = new Notification({ title: 'Download complete', body: path.basename(file) + ' — click to open it',
                                    icon: path.join(__dirname, 'assets', 'icon-256.png') });
      note.on('click', function () { shell.openPath(file); });
      note.show();
    }
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// Menu
// ─────────────────────────────────────────────────────────────────────────────

function current() {
  return BrowserWindow.getFocusedWindow() || mainWindow;
}

function buildMenu() {
  var mac = process.platform === 'darwin';
  var template = [];
  if (mac) template.push({ role: 'appMenu' });
  template.push({
    label: 'File',
    submenu: [
      { label: 'Home', accelerator: 'CmdOrCtrl+Shift+H', click: function () { if (mainWindow) mainWindow.loadURL(START_URL); } },
      { label: 'Print…', accelerator: 'CmdOrCtrl+P', click: function () { var w = current(); if (w) w.webContents.print(); } },
      { type: 'separator' },
      mac ? { role: 'close' } : { role: 'quit', label: 'Exit' },
    ],
  });
  template.push({ role: 'editMenu' });
  template.push({
    label: 'View',
    submenu: [
      { label: 'Back', accelerator: mac ? 'Cmd+[' : 'Alt+Left', click: function () { var w = current(); if (w) goBack(w.webContents); } },
      { label: 'Forward', accelerator: mac ? 'Cmd+]' : 'Alt+Right', click: function () { var w = current(); if (w) goForward(w.webContents); } },
      { role: 'reload' },
      { type: 'separator' },
      { role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' },
      { type: 'separator' },
      { role: 'togglefullscreen' },
    ],
  });
  template.push({ role: 'windowMenu' });
  template.push({
    label: 'Help',
    submenu: [
      { label: 'Open the website in my browser', click: function () { openOutside(PORTAL + '/'); } },
      { label: 'Check for a new version', click: function () { checkForUpdate(true); } },
      { type: 'separator' },
      { label: 'About Intercontinental School', click: about },
    ],
  });
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function about() {
  dialog.showMessageBox(mainWindow, {
    type: 'info',
    title: 'About',
    message: 'Intercontinental School ' + app.getVersion(),
    detail: 'The school portal for staff, students and parents.\n\n' +
            'Everything you see comes straight from the school\'s website, so new features and fixes ' +
            'appear here as soon as the school releases them.\n\n' +
            (LEGACY ? 'Edition for Windows 7, 8 and 8.1 and older Macs.\n' : '') +
            'Electron ' + process.versions.electron + ' · Chromium ' + process.versions.chrome,
    buttons: ['OK'],
  }).catch(function () {});
}

// ─────────────────────────────────────────────────────────────────────────────
// A newer installer: the website says which version is current (/app/config/)
// ─────────────────────────────────────────────────────────────────────────────

function fetchConfig() {
  return new Promise(function (resolve) {
    var request;
    try {
      request = net.request({ url: CONFIG_URL, method: 'GET' });
    } catch (e) { resolve(null); return; }
    var body = '';
    request.on('response', function (response) {
      if (response.statusCode !== 200) { resolve(null); return; }
      response.on('data', function (chunk) { body += chunk; });
      response.on('end', function () { try { resolve(JSON.parse(body)); } catch (e) { resolve(null); } });
      response.on('error', function () { resolve(null); });
    });
    request.on('error', function () { resolve(null); });
    request.end();
  });
}

function checkForUpdate(asked) {
  fetchConfig().then(function (cfg) {
    var latest = cfg && cfg.desktop_latest_version;
    var mine = app.getVersion();
    var prefs = readJSON(path.join(app.getPath('userData'), 'prefs.json'), {});
    if (!latest || !versionLess(mine, latest)) {
      if (asked) {
        dialog.showMessageBox(mainWindow, { type: 'info', title: 'Up to date', buttons: ['OK'],
          message: cfg ? 'You have the latest version (' + mine + ').' : 'Could not check right now.',
          detail: cfg ? 'Pages and features update by themselves from the website.' : 'Check your internet connection and try again.' })
          .catch(function () {});
      }
      return;
    }
    var required = cfg.desktop_min_version && versionLess(mine, cfg.desktop_min_version);
    if (!asked && !required && prefs.skipped === latest) return;
    dialog.showMessageBox(mainWindow, {
      type: 'info',
      title: 'New version available',
      message: 'Version ' + latest + ' of the Intercontinental School app is available.',
      detail: 'You have ' + mine + '. Download the new installer and run it — your sign-in is kept.' +
              (required ? '\n\nThis update is needed for the app to keep working properly.' : ''),
      buttons: required ? ['Download now', 'Later'] : ['Download now', 'Later', 'Skip this version'],
      defaultId: 0, cancelId: 1,
    }).then(function (r) {
      if (r.response === 0) openOutside(cfg.downloads_page || DOWNLOADS_PAGE);
      else if (r.response === 2) { prefs.skipped = latest; writeJSON(path.join(app.getPath('userData'), 'prefs.json'), prefs); }
    }).catch(function () {});
  });
}
