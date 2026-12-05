// Theme lives in a server cookie (works without JS). JS only tells the 🌙/☀️ toggle what "auto" looks like now.
document.addEventListener('DOMContentLoaded', function () {
  var dark = window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches;
  document.querySelectorAll('input[name="cur"]').forEach(function (i) {
    if (i.value === 'auto') i.value = dark ? 'dark' : 'light';
  });
});
// CRM table behaviour: select rows (bulk bar), select all, click a row to open it.
(function () {
  function update() {
    var boxes = document.querySelectorAll('tbody input[name="ids"]');
    var n = 0;
    boxes.forEach(function (b) { b.closest('tr').classList.toggle('sel', b.checked); if (b.checked) n++; });
    var bar = document.getElementById('bulk');
    if (bar) { bar.classList.toggle('show', n > 0); var c = bar.querySelector('[data-count]'); if (c) c.textContent = n; }
    var all = document.querySelector('[data-all]');
    if (all) { all.checked = n > 0 && n === boxes.length; all.indeterminate = n > 0 && n < boxes.length; }
  }
  document.addEventListener('change', function (e) {
    if (e.target.matches('[data-all]')) {
      document.querySelectorAll('tbody input[name="ids"]').forEach(function (b) { b.checked = e.target.checked; });
    }
    if (e.target.matches('input[type=checkbox]')) update();
  });
  document.addEventListener('click', function (e) {
    var tr = e.target.closest('tr[data-href]');
    if (!tr || e.target.closest('a,input,button,label,.cb')) return;
    if (window.getSelection && String(window.getSelection())) return;  // let people copy text
    if (tr.hasAttribute('data-ext')) { window.open(tr.getAttribute('data-href'), '_blank', 'noopener,noreferrer'); return; }
    window.location.href = tr.getAttribute('data-href');
  });
  document.addEventListener('DOMContentLoaded', update);
})();
// 🤖 AI chat: send without reloading, show the question at once and the answer when it comes.
(function () {
  function log() { return document.getElementById('chatlog'); }
  function bubble(cls, text) {
    var d = document.createElement('div');
    d.className = 'msg ' + cls;
    d.textContent = text;
    log().appendChild(d);
    d.scrollIntoView({ block: 'end', behavior: 'smooth' });
    return d;
  }
  var busy = false;
  document.addEventListener('submit', function (e) {
    var form = e.target.closest('form[data-chat]');
    if (!form || !log() || !window.fetch) return;
    e.preventDefault();
    if (busy) return;
    var data = new FormData(form);
    if (e.submitter && e.submitter.name) data.set(e.submitter.name, e.submitter.value);
    var q = String(data.get('q') || '').trim();
    if (!q) return;
    busy = true;
    document.querySelectorAll('form[data-chat] button, form[data-chat] textarea').forEach(function (x) { x.disabled = true; });
    bubble('user', q);
    var wait = bubble('ai wait', 'AI hujjatlarni o‘qib javob yozmoqda');
    var ta = document.querySelector('form.ask textarea');
    if (ta) { ta.value = ''; ta.style.height = ''; }
    fetch(form.action, { method: 'POST', body: data, credentials: 'same-origin',
                         headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json().catch(function () { return { ok: false, error: 'Server javobi tushunarsiz (' + r.status + ')' }; }); })
      .then(function (j) {
        if (j.ok) {
          var t = document.createElement('template');
          t.innerHTML = j.html;
          wait.replaceWith(t.content.firstChild);
        } else {
          wait.className = 'msg err';
          wait.textContent = j.error || 'Xato';
        }
      })
      .catch(function () { wait.className = 'msg err'; wait.textContent = 'Internet yoki server bilan aloqa uzildi.'; })
      .then(function () {
        busy = false;
        document.querySelectorAll('form[data-chat] button, form[data-chat] textarea').forEach(function (x) { x.disabled = false; });
        var last = log().lastElementChild;
        if (last) last.scrollIntoView({ block: 'end' });
        if (ta) ta.focus();
      });
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.target.matches('form.ask textarea')) {
      e.preventDefault();
      e.target.form.requestSubmit();
    }
  });
  document.addEventListener('DOMContentLoaded', function () {
    var l = log();
    if (l && l.lastElementChild) l.lastElementChild.scrollIntoView({ block: 'end' });
  });
})();
// Chat composer grows with its text (no resize grip).
document.addEventListener('input', function (e) {
  if (!e.target.matches('form.ask textarea')) return;
  e.target.style.height = 'auto';
  e.target.style.height = Math.min(e.target.scrollHeight + 2, 200) + 'px';
});
// 📋 «Qatnashaman» board: drag a card to another column (or pick the stage on the card) → POST the new stage.
(function () {
  function board() { return document.querySelector('.kanban'); }
  function recount() {
    document.querySelectorAll('.kcol').forEach(function (col) {
      var n = col.querySelectorAll('.kcard').length;
      col.querySelector('header .n').textContent = n;
      var empty = col.querySelector('.empty');
      if (n && empty) empty.remove();
      if (!n && !empty) {
        var d = document.createElement('div'); d.className = 'empty'; d.textContent = 'Kartani shu yerga sudrang';
        col.appendChild(d);
      }
    });
  }
  function save(card, stage) {
    var b = board(), fd = new FormData();
    fd.append('csrf', b.dataset.csrf);
    fd.append('stage', stage);
    return fetch(b.dataset.base + '/' + card.dataset.id + '/stage', {
      method: 'POST', body: fd, credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' }
    }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }
  function move(card, stage) {
    var col = document.querySelector('.kcol[data-stage="' + stage + '"]');
    var from = card.parentElement;
    if (!col || from === col) return;
    col.insertBefore(card, col.querySelector('.kcard'));
    card.querySelector('select[name=stage]').value = stage;
    recount();
    save(card, stage).catch(function () { from.appendChild(card); recount(); alert('Saqlanmadi — sahifani yangilang'); });
  }
  var dragged = null;
  document.addEventListener('dragstart', function (e) {
    var c = e.target.closest && e.target.closest('.kcard');
    if (!c) return;
    dragged = c; c.classList.add('dragging');
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', c.dataset.id);
  });
  document.addEventListener('dragend', function () {
    if (dragged) dragged.classList.remove('dragging');
    dragged = null;
    document.querySelectorAll('.kcol.over').forEach(function (c) { c.classList.remove('over'); });
  });
  document.addEventListener('dragover', function (e) {
    var col = dragged && e.target.closest && e.target.closest('.kcol');
    if (!col) return;
    e.preventDefault();
    document.querySelectorAll('.kcol.over').forEach(function (c) { if (c !== col) c.classList.remove('over'); });
    col.classList.add('over');
  });
  document.addEventListener('drop', function (e) {
    var col = dragged && e.target.closest && e.target.closest('.kcol');
    if (!col) return;
    e.preventDefault();
    col.classList.remove('over');
    move(dragged, col.dataset.stage);
  });
  document.addEventListener('change', function (e) {
    if (!e.target.matches('.kcard form.stagef select')) return;
    move(e.target.closest('.kcard'), e.target.value);
  });
})();
