/* Export any table (F191): every .tbl table with a few rows gets small Excel/CSV and Print buttons.
   Pages with their own server-side export (class "exp") or tables marked data-no-export are left alone. */
(function () {
  if (document.querySelector('.exp')) return;
  // A cell's words without its buttons, tick-boxes and screen-reader-only labels (a copy button keeps its text)
  function cell(td) {
    var c = td.cloneNode(true);
    c.querySelectorAll('button,input,select,textarea,script,style,.visually-hidden,.sr-only,[data-no-export]').forEach(function (x) { x.remove(); });
    c.querySelectorAll('div,p,li,br,small,h1,h2,h3,h4,h5,h6').forEach(function (x) { x.after(' '); x.before(' '); });   // lines stay apart
    return (c.textContent || '').replace(/\s+/g, ' ').trim();
  }
  function rows(t) {
    var out = Array.prototype.map.call(t.querySelectorAll('tr'), function (tr) {
      return Array.prototype.map.call(tr.children, cell);
    }).filter(function (r) { return r.length > 1 && r.join('') !== ''; });   // not the one-cell "nothing here" row
    if (out.length < 2) return out;
    var keep = out[0].map(function (_, i) { return out.slice(1).some(function (r) { return (r[i] || '') !== ''; }); });
    return out.map(function (r) { return r.filter(function (_, i) { return keep[i]; }); });   // no all-empty columns
  }
  function save(name, mime, text) {
    var a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(['﻿' + text], {type: mime}));
    a.download = name; document.body.appendChild(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  }
  function csv(r) { return r.map(function (row) { return row.map(function (v) { return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; }).join(','); }).join('\r\n'); }
  function xls(r) {
    var esc = function (v) { return v.replace(/&/g, '&amp;').replace(/</g, '&lt;'); };
    return '<html><head><meta charset="utf-8"></head><body><table>' + r.map(function (row, i) {
      return '<tr>' + row.map(function (v) { return (i ? '<td>' : '<th>') + esc(v) + (i ? '</td>' : '</th>'); }).join('') + '</tr>';
    }).join('') + '</table></body></html>';
  }
  var title = (document.title || 'table').replace(/[^\w\- ]+/g, '').trim().replace(/\s+/g, '-').toLowerCase() || 'table';
  // A list split into pages (the pager tag): download and print the whole list, not just the page on screen
  var paged = !!document.querySelector('nav.pg');
  function everything() { var u = new URL(location.href); u.searchParams.set('all', '1'); return u; }
  function whole(n, use) {
    if (!paged) { use(rows(document.querySelectorAll('table.tbl')[n])); return; }
    fetch(everything(), {credentials: 'same-origin'}).then(function (r) { return r.text(); }).then(function (html) {
      var t = new DOMParser().parseFromString(html, 'text/html').querySelectorAll('table.tbl')[n];
      use(rows(t || document.querySelectorAll('table.tbl')[n]));
    }).catch(function () { use(rows(document.querySelectorAll('table.tbl')[n])); });
  }
  if (location.hash === '#print-all') setTimeout(function () { history.replaceState(null, '', location.pathname + location.search); window.print(); }, 400);
  document.querySelectorAll('table.tbl').forEach(function (t, n) {
    if (t.dataset.noExport !== undefined || t.querySelectorAll('tbody tr').length < 2) return;
    var bar = document.createElement('div');
    bar.style.cssText = 'display:flex;gap:.3rem;justify-content:flex-end;padding:.35rem .6rem 0';
    [['Excel', function () { whole(n, function (r) { save(title + (n ? '-' + n : '') + '.xls', 'application/vnd.ms-excel', xls(r)); }); }],
     ['CSV', function () { whole(n, function (r) { save(title + (n ? '-' + n : '') + '.csv', 'text/csv', csv(r)); }); }],
     ['Print', function () { if (paged) { var u = everything(); u.hash = 'print-all'; location.href = u; } else window.print(); }]].forEach(function (b) {
      var btn = document.createElement('button');
      btn.type = 'button'; btn.textContent = b[0]; btn.onclick = b[1];
      btn.style.cssText = 'font:inherit;font-size:.7rem;padding:.2rem .55rem;border-radius:7px;border:1px solid var(--rim2,#444);background:transparent;color:var(--slate2,#aaa);cursor:pointer';
      bar.appendChild(btn);
    });
    var box = t.closest('[style*="overflow"]') || t;
    box.parentNode.insertBefore(bar, box);
  });
})();
