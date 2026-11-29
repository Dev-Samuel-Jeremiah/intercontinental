(function () {
  var fab = document.getElementById('askmeFab'), panel = document.getElementById('askmePanel'),
      body = document.getElementById('askmeBody'), form = document.getElementById('askmeForm'),
      input = document.getElementById('askmeInput'), send = document.getElementById('askmeSend');
  if (!fab || !panel) return;
  var URLS = {start: panel.dataset.start, ask: panel.dataset.ask, feedback: panel.dataset.feedback};
  var CSRF = panel.dataset.csrf, KEY = 'askme:' + panel.dataset.user, busy = false, started = false, intro = null;
  var log = [];
  try { log = JSON.parse(sessionStorage.getItem(KEY) || '[]') || []; } catch (e) { log = []; }
  function keep() { try { sessionStorage.setItem(KEY, JSON.stringify(log.slice(-40))); } catch (e) {} }

  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]; }); }
  function inline(s) { return esc(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/`([^`]+)`/g, '<code>$1</code>'); }
  // A small, safe markdown: paragraphs, numbered and bullet lists, 💡 tips, **bold**
  function md(text) {
    var out = [], list = null;
    function close() { if (list) { out.push('</' + list + '>'); list = null; } }
    String(text || '').split(/\n/).forEach(function (line) {
      var t = line.trim(), m;
      if (!t) { close(); return; }
      if ((m = t.match(/^\d+[.)]\s+(.*)$/))) { if (list !== 'ol') { close(); out.push('<ol>'); list = 'ol'; } out.push('<li>' + inline(m[1]) + '</li>'); return; }
      if ((m = t.match(/^[-*•]\s+(.*)$/))) { if (list !== 'ul') { close(); out.push('<ul>'); list = 'ul'; } out.push('<li>' + inline(m[1]) + '</li>'); return; }
      close();
      if (t.indexOf('💡') === 0) out.push('<div class="askme-tip">' + inline(t) + '</div>');
      else out.push('<p>' + inline(t) + '</p>');
    });
    close();
    return out.join('');
  }

  function scroll() { body.scrollTop = body.scrollHeight; }
  function el(tag, cls, html) { var e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }

  function chips(list, icon) {
    if (!list || !list.length) return null;
    var box = el('div', 'askme-chips');
    list.forEach(function (q) {
      var b = el('button', 'askme-chip', '<i class="bi ' + (icon || 'bi-arrow-return-right') + '"></i>' + esc(q));
      b.type = 'button';
      b.addEventListener('click', function () { box.remove(); ask(q); });
      box.appendChild(b);
    });
    return box;
  }

  function drawMe(text) { body.appendChild(el('div', 'askme-msg me', esc(text))); }
  function drawBot(r, fresh) {
    var box = el('div', 'askme-msg bot' + (r.status === 'no_access' ? ' denied' : ''), md(r.text));
    if (r.links && r.links.length) {
      var l = el('div', 'askme-links');
      r.links.forEach(function (k) {
        var a = el('a', 'askme-link', '<i class="bi bi-box-arrow-up-right"></i>Open ' + esc(k.label));
        a.href = k.url; a.title = k.path; l.appendChild(a);
      });
      box.appendChild(l);
    }
    if (r.id) {
      var meta = el('div', 'askme-meta', '<span class="askme-src">' + (r.source === 'ai' ? '<i class="bi bi-stars"></i> AI answer from the school’s guides' : r.source === 'school' ? '<i class="bi bi-building"></i> From your school' : r.status === 'no_access' ? '<i class="bi bi-shield-lock"></i> Access check' : '<i class="bi bi-journal-check"></i> Step-by-step guide') + '</span>');
      [['up', 'bi-hand-thumbs-up', true, 'Helpful'], ['down', 'bi-hand-thumbs-down', false, 'Not helpful']].forEach(function (f) {
        var b = el('button', r.helpful === f[2] ? 'on' : '', '<i class="bi ' + f[1] + '"></i>');
        b.type = 'button'; b.title = f[3]; b.setAttribute('aria-label', f[3]);
        b.addEventListener('click', function () {
          r.helpful = r.helpful === f[2] ? null : f[2]; keep();
          meta.querySelectorAll('button').forEach(function (x) { x.classList.remove('on'); });
          if (r.helpful !== null) b.classList.add('on');
          post(URLS.feedback.replace('/0/', '/' + r.id + '/'), {helpful: r.helpful});
        });
        meta.appendChild(b);
      });
      box.appendChild(meta);
    }
    body.appendChild(box);
    if (fresh) { var c = chips(r.follow); if (c) body.appendChild(c); }
  }

  function post(url, data) {
    return fetch(url, {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-CSRFToken': CSRF, 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}, body: JSON.stringify(data)})
      .then(function (res) { return res.json().catch(function () { return {ok: false, message: 'Something went wrong. Please try again.'}; }); });
  }

  function history() {
    var out = [];
    log.forEach(function (m) { if (m.who === 'me') out.push({q: m.text, a: ''}); else if (out.length && m.r) out[out.length - 1].a = (m.r.text || '').slice(0, 400); });
    return out.slice(-3);
  }

  function ask(question, pageHelp) {
    if (busy) return;
    question = (question || '').trim();
    if (!question && !pageHelp) return;
    if (intro) { intro.remove(); intro = null; }
    body.querySelectorAll('.askme-chips').forEach(function (c) { c.remove(); });
    var shown = pageHelp ? 'Help with this page' : question;
    drawMe(shown); var hist = history(); log.push({who: 'me', text: shown}); keep();
    busy = true; send.disabled = true;
    var dots = el('div', 'askme-typing', '<span></span><span></span><span></span>'); body.appendChild(dots); scroll();
    post(URLS.ask, {question: question, page: location.pathname, page_help: !!pageHelp, history: hist})
      .then(function (r) {
        dots.remove();
        if (!r.ok) r = {status: 'unknown', text: r.message || 'Something went wrong. Please try again.'};
        log.push({who: 'bot', r: r}); keep(); drawBot(r, true); scroll();
      })
      .catch(function () { dots.remove(); drawBot({status: 'unknown', text: 'I could not reach the school just now. Check your connection and try again.'}, false); })
      .then(function () { busy = false; send.disabled = false; input.focus(); });
  }

  function welcome(d) {
    intro = el('div', '');
    intro.style.display = 'contents';
    var hi = el('div', 'askme-msg bot', md('Hi' + (d.name ? ' ' + d.name : '') + ' 👋 I am **Ask Me**. Ask how to do anything on the portal and I will take you through it step by step.\n\nI only show what your account (' + (d.role || 'user') + ') can do.'));
    intro.appendChild(hi);
    var c = chips(d.suggestions, 'bi-lightbulb'); if (c) intro.appendChild(c);
    body.appendChild(intro);
  }

  function begin() {
    if (started) return; started = true;
    log.forEach(function (m) { if (m.who === 'me') drawMe(m.text); else drawBot(m.r, false); });
    fetch(URLS.start, {credentials: 'same-origin', headers: {'Accept': 'application/json'}}).then(function (r) { return r.json(); }).then(function (d) {
      document.getElementById('askmeSub').textContent = 'Step-by-step help · ' + (d.role || '');
      if (d.insights) document.getElementById('askmeInsights').hidden = false;
      if (!log.length) welcome(d);
      else { var last = log[log.length - 1]; var c = chips(last.r && last.r.follow && last.r.follow.length ? last.r.follow : d.suggestions); if (c) body.appendChild(c); }
      scroll();
    }).catch(function () { if (!log.length) welcome({}); });
  }

  function open() {
    document.body.classList.add('askme-open'); panel.setAttribute('aria-hidden', 'false'); fab.setAttribute('aria-expanded', 'true');
    begin(); setTimeout(function () { scroll(); input.focus(); }, 60);
    try { localStorage.setItem('askme_seen', '1'); } catch (e) {}
  }
  function close() { document.body.classList.remove('askme-open'); panel.setAttribute('aria-hidden', 'true'); fab.setAttribute('aria-expanded', 'false'); fab.focus(); }

  try { if (localStorage.getItem('askme_seen')) fab.querySelector('.askme-ping').remove(); } catch (e) {}
  fab.addEventListener('click', open);
  document.getElementById('askmeClose').addEventListener('click', close);
  document.getElementById('askmePage').addEventListener('click', function () { ask('', true); });
  document.getElementById('askmeNew').addEventListener('click', function () {
    log = []; keep(); body.innerHTML = ''; intro = null; started = false; begin();
  });
  form.addEventListener('submit', function (e) { e.preventDefault(); var q = input.value; input.value = ''; input.style.height = ''; ask(q); });
  input.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit')); } });
  input.addEventListener('input', function () { input.style.height = ''; input.style.height = Math.min(120, input.scrollHeight) + 'px'; });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && document.body.classList.contains('askme-open')) close();
    if ((e.ctrlKey || e.metaKey) && e.key === '/') { e.preventDefault(); document.body.classList.contains('askme-open') ? close() : open(); }
  });
})();
