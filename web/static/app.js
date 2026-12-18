/* PART: dashboard script. All text from GitHub is untrusted, so it is only ever set
   with textContent (never innerHTML). */
const $ = (s, r = document) => r.querySelector(s);
const CSRF = $('meta[name=csrf]').content;
const BANDS = [['now', 'Fix now'], ['week', 'This week'], ['plan', 'Plan it'], ['later', 'Whenever']];
const TYPES = [['bug', 'Bug', 'b'], ['feature', 'Feature', 'f'], ['question', 'Question', 'q'], ['documentation', 'Docs', 'o']];
const state = { me: null, repoId: null, issues: [], band: null, query: '', sel: null };

function el(tag, cls, text, attrs) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  if (attrs) for (const k in attrs) e.setAttribute(k, attrs[k]);
  return e;
}
function button(label, onclick, cls = '') {
  const b = el('button', 'btn ' + cls, label, { type: 'button' });
  b.onclick = onclick;
  return b;
}
function toast(msg, bad) {
  const t = el('div', bad ? 'bad' : '', msg);
  $('#toast').append(t);
  setTimeout(() => t.remove(), 5000);
}
async function api(path, method = 'GET', data) {
  const opt = { method, headers: { 'X-CSRF-Token': CSRF } };
  if (data !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(data); }
  let r;
  try { r = await fetch('/api' + path, opt); } catch { throw new Error('No connection to the server.'); }
  if (r.status === 401) { location.href = '/login'; throw new Error('Signed out.'); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || 'Something went wrong.');
  return j;
}
const run = async (fn, ok) => {
  try { const r = await fn(); if (ok) toast(ok); return r; } catch (e) { toast(e.message, true); }
};
const ago = iso => {
  if (!iso) return 'never';
  const s = (Date.now() - new Date(iso)) / 1000;
  return s < 60 ? 'just now' : s < 3600 ? Math.round(s / 60) + ' min ago' : s < 86400 ? Math.round(s / 3600) + ' h ago' : Math.round(s / 86400) + ' d ago';
};

/* ---- left column ---- */
async function loadMe(keep) {
  state.me = await api('/me');
  const repos = state.me.repos;
  if (!keep || !repos.some(r => r.id === state.repoId)) state.repoId = repos.length ? repos[0].id : null;
  renderSide();
  $('#welcome').classList.toggle('hidden', repos.length > 0);
  if (!repos.length) renderWelcome();
  await loadIssues();
}
function renderSide() {
  const ul = $('#repos'); ul.replaceChildren();
  state.me.repos.forEach(r => {
    const li = el('li');
    const pick = el('button', 'btn pick', r.sample ? 'Sample issues' : r.name, { type: 'button', 'aria-current': r.id === state.repoId });
    pick.onclick = () => { state.repoId = r.id; state.band = null; renderSide(); loadIssues(); };
    const rm = el('button', 'btn danger', '✕', { type: 'button', 'aria-label': 'Remove ' + r.name, title: 'Remove this repository' });
    rm.onclick = async () => {
      if (!confirm('Remove ' + r.name + ' from Issue Triage? Labels already on GitHub stay.')) return;
      await run(() => api('/repos/' + r.id, 'DELETE'), 'Removed.');
      loadMe();
    };
    li.append(pick, rm); ul.append(li);
  });
  const gh = $('#gh'); gh.replaceChildren();
  if (state.me.github) {
    gh.append(el('p', '', 'Connected as ' + state.me.github + '.'));
    gh.append(button('Disconnect GitHub', async () => {
      if (!confirm('Forget the stored GitHub token? Automatic labelling will stop.')) return;
      await run(() => api('/github/token', 'DELETE'), 'Disconnected.'); loadMe(true);
    }, 'danger'));
  } else {
    gh.append(el('p', '', 'Not connected. You can still read public repositories.'));
    if (state.me.oauth) gh.append(Object.assign(el('a', 'btn dark wide', 'Connect with GitHub'), { href: '/auth/github' }));
    const f = el('form', 'stack');
    const inp = el('input', '', null, { type: 'password', placeholder: 'Paste a GitHub token', autocomplete: 'off', 'aria-label': 'GitHub token' });
    f.append(inp, el('button', 'btn primary', 'Save token', { type: 'submit' }));
    f.onsubmit = async e => {
      e.preventDefault();
      const r = await run(() => api('/github/token', 'POST', { token: inp.value }), 'GitHub connected.');
      if (r) loadMe(true);
    };
    gh.append(f, Object.assign(el('a', '', 'How do I get a token?'), { href: '/guide#3-connect-github', target: '_blank' }));
  }
}
function renderWelcome() {
  const w = $('#welcome'); w.replaceChildren();
  w.append(el('h1', '', 'Welcome, ' + state.me.name),
    el('p', '', 'Start in one of two ways:'),
    el('ol', '', null));
  const ol = w.lastChild;
  ol.append(el('li', '', 'Click "Try with real sample issues" on the left to see the results with no setup.'),
    el('li', '', 'Or add a repository as owner/name, for example pallets/flask.'));
  w.append(el('p', '', 'Tip: press ? at any time for keyboard shortcuts.'));
}

/* ---- issue list ---- */
async function loadIssues() {
  const list = $('#list');
  if (state.repoId == null) { state.issues = []; render(); return; }
  const r = await run(() => api('/repos/' + state.repoId + '/issues'));
  if (!r) return;
  state.issues = r.issues; state.repo = r.repo;
  const meSel = state.sel;
  render();
  if (meSel != null) select(meSel, false);
}
function visible() {
  const q = state.query.toLowerCase();
  return state.issues.filter(i => !i.done && (!state.band || i.urgency.band === state.band)
    && (!q || (i.title + ' #' + i.number).toLowerCase().includes(q)));
}
function render() {
  renderHead(); renderSummary();
  const list = $('#list'); list.replaceChildren();
  const rows = visible();
  if (!rows.length) list.append(el('p', 'card', state.repoId == null ? '' : 'No issues to show. Nothing waiting is a good sign.'));
  rows.forEach(i => {
    const row = el('div', 'row ' + i.urgency.band, null, { role: 'listitem', tabindex: '0', 'data-id': i.id, 'aria-selected': i.id === state.sel });
    const inner = el('div', 'in');
    inner.append(el('div', 't', '#' + i.number + '  ' + i.title));
    const m = el('div', 'm');
    m.append(el('span', 'pill ' + i.urgency.band, i.urgency.label), ' ',
      el('span', 'tag ' + i.type, i.type), ' ');
    if (i.is_new) m.append(el('span', 'tag', '● new'));
    if (i.duplicates.length) m.append(el('span', 'tag', '⧉ maybe duplicate of #' + i.duplicates[0].number));
    if (i.needs_review) m.append(el('span', 'tag', '? check type'));
    if (i.on_github) m.append(el('span', 'tag', '✓ on GitHub'));
    inner.append(m); row.append(el('div', 'bar'), inner);
    row.onclick = () => select(i.id, true);
    row.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); select(i.id, true); } };
    list.append(row);
  });
}
function renderHead() {
  const h = $('#repo-head'); h.replaceChildren();
  const r = state.repo;
  if (!r || r.id !== state.repoId) return;
  const box = el('div', 'card');
  box.append(el('h1', '', r.sample ? 'Sample issues' : r.name));
  const status = r.sample ? 'Real public issues from React, TensorFlow, VS Code, Bitcoin and OpenCV.'
    : 'Updated ' + ago(r.last_sync) + (r.webhook ? ' · instant updates on' : ' · checks every ' + Math.round(state.me.sync_seconds / 60) + ' min');
  box.append(el('p', 'm', status));
  if (r.error) box.append(el('p', 'notice bad', r.error, { role: 'alert' }));
  const acts = el('div', 'actions');
  if (!r.sample) acts.append(button('Refresh now', async () => {
    const x = await run(() => api('/repos/' + r.id + '/sync', 'POST'));
    if (x) { toast(x.added ? x.added + ' new issue(s).' : 'Up to date.'); } loadMe(true);
  }));
  box.append(acts);
  if (!r.sample) {
    for (const [key, label] of [['auto_label', 'Label new issues on GitHub automatically'], ['auto_comment', 'Also leave a comment explaining why']]) {
      const l = el('label', 'switch-row');
      const c = el('input', '', null, { type: 'checkbox' });
      c.checked = r[key]; c.disabled = key === 'auto_comment' && !r.auto_label;
      c.onchange = async () => {
        const body = { [key]: c.checked };
        if (key === 'auto_label' && !c.checked) body.auto_comment = false;
        if (!await run(() => api('/repos/' + r.id, 'PATCH', body))) c.checked = !c.checked;
        loadMe(true);
      };
      l.append(c, el('span', '', label)); box.append(l);
    }
  }
  h.append(box);
}
function renderSummary() {
  const s = $('#summary'); s.replaceChildren();
  if (state.repoId == null) return;
  const live = state.issues.filter(i => !i.done);
  const all = button('', () => { state.band = null; render(); }, state.band ? '' : 'on');
  all.append(el('b', '', live.length), 'All open');
  s.append(all);
  BANDS.forEach(([k, label]) => {
    const n = live.filter(i => i.urgency.band === k).length;
    const b = button('', () => { state.band = state.band === k ? null : k; render(); }, state.band === k ? 'on' : '');
    b.append(el('b', '', n), el('span', 'pill ' + k, label)); s.append(b);
  });
  const q = el('input', '', null, { id: 'search', type: 'search', placeholder: 'Search ( / )', 'aria-label': 'Search issues', value: state.query });
  q.style.maxWidth = '220px'; q.style.alignSelf = 'center';
  q.oninput = () => { state.query = q.value; const pos = q.selectionStart; render(); const n = $('#search'); n.focus(); n.setSelectionRange(pos, pos); };
  s.append(q);
}

/* ---- detail panel ---- */
async function select(id, focus) {
  state.sel = id;
  document.querySelectorAll('.row').forEach(r => r.setAttribute('aria-selected', r.dataset.id == id));
  const i = state.issues.find(x => x.id === id);
  if (!i) return;
  const row = $('.row[data-id="' + id + '"]'); if (row) row.scrollIntoView({ block: 'nearest' });
  const d = $('#detail'); d.replaceChildren();
  const c = el('div', 'card');
  c.append(el('h3', '', '#' + i.number + '  ' + i.title));
  if (i.url) c.append(Object.assign(el('a', '', 'Open on GitHub ↗'), { href: i.url, target: '_blank', rel: 'noopener' }));
  const u = i.urgency;
  c.append(el('h2', '', 'Urgency'));
  const head = el('p'); head.append(el('span', 'pill ' + u.band, u.label), ' ' + u.score + '/100 · reply ' + u.respond + (u.manual ? ' · set by you' : ''));
  const meter = el('div', 'meter ' + u.band); const fill = el('i'); fill.style.width = u.score + '%'; meter.append(fill);
  c.append(head, meter);
  const fl = el('ul', 'factors');
  u.factors.forEach(f => { const li = el('li'); li.append(el('span', '', f.name), el('b', '', '+' + f.points)); fl.append(li); });
  c.append(fl);
  const step = el('div', 'step'); step.append(el('b', '', 'Next step: '), i.next_step); c.append(step);
  c.append(el('h2', '', 'Change urgency (keys 1 to 4)'));
  const ba = el('div', 'actions');
  BANDS.forEach(([k, label], n) => ba.append(button((n + 1) + ' ' + label, () => change(i, { band: k }), u.band === k ? 'on' : '')));
  c.append(ba);
  c.append(el('h2', '', 'Type: ' + i.type + (i.confidence ? ' (' + Math.round(i.confidence * 100) + '% sure)' : '')));
  if (i.evidence.length && i.type_source === 'model') c.append(el('p', 'm', 'Key words: ' + i.evidence.join(', ')));
  const ta = el('div', 'actions');
  TYPES.forEach(([k, label, key]) => ta.append(button(label + ' (' + key + ')', () => change(i, { type: k }), i.type === k ? 'on' : '')));
  c.append(ta);
  if (i.missing.length) c.append(el('p', '', 'Missing details: ' + i.missing.join(', ')));
  i.duplicates.forEach(x => c.append(el('p', '', 'Looks like #' + x.number + ': ' + x.title + ' (' + Math.round(x.similarity * 100) + '% similar)')));
  c.append(el('h2', '', 'Labels for GitHub'));
  const lab = el('p'); i.labels.forEach(l => lab.append(el('span', 'tag', l))); c.append(lab);
  const go = el('div', 'actions');
  if (!state.repo.sample) {
    go.append(button('Put labels on GitHub (a)', () => apply(i, false), 'primary'));
    go.append(button('Labels and comment', () => apply(i, true)));
  }
  go.append(button('Mark done (d)', () => change(i, { done: true })));
  c.append(go); d.append(c);
  if (focus) d.focus();
}
async function change(i, data) {
  const r = await run(() => api('/issues/' + i.id, 'PATCH', data), data.done ? 'Hidden from the list.' : 'Saved.');
  if (!r) return;
  Object.assign(i, r.issue);
  if (data.type && state.me) toast('Saved. Your model learns from this change.');
  state.issues.sort((a, b) => BANDS.findIndex(x => x[0] === a.urgency.band) - BANDS.findIndex(x => x[0] === b.urgency.band) || b.urgency.score - a.urgency.score || a.number - b.number);
  render(); select(i.id, false);
}
async function apply(i, comment) {
  const r = await run(() => api('/issues/' + i.id + '/apply', 'POST', { comment }), 'Labels are on GitHub.');
  if (r) { Object.assign(i, r.issue); render(); select(i.id, false); }
}

/* ---- keyboard ---- */
document.addEventListener('keydown', e => {
  const t = e.target.tagName;
  if (e.target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t)) { if (e.key === 'Escape') e.target.blur(); return; }
  if (e.ctrlKey || e.metaKey || e.altKey || $('#help').open) return;
  const rows = visible(), at = rows.findIndex(r => r.id === state.sel);
  const cur = state.issues.find(i => i.id === state.sel);
  const go = n => { const r = rows[Math.max(0, Math.min(rows.length - 1, n))]; if (r) select(r.id, false); };
  if (e.key === 'j') go(at + 1);
  else if (e.key === 'k') go(at < 0 ? 0 : at - 1);
  else if (e.key === '/') { e.preventDefault(); $('#search')?.focus(); }
  else if (e.key === '?') $('#help').showModal();
  else if (cur && '1234'.includes(e.key) && e.key) change(cur, { band: BANDS[+e.key - 1][0] });
  else if (cur && TYPES.some(x => x[2] === e.key)) change(cur, { type: TYPES.find(x => x[2] === e.key)[0] });
  else if (cur && e.key === 'd') change(cur, { done: true });
  else if (cur && e.key === 'a' && !state.repo.sample) apply(cur, false);
});

/* ---- start ---- */
$('#open-help').onclick = () => $('#help').showModal();
$('#close-help').onclick = () => $('#help').close();
$('#add-sample').onclick = async () => {
  const r = await run(() => api('/sample', 'POST'), 'Sample issues loaded.');
  if (r) { state.repoId = r.repo.id; await loadMe(true); }
};
$('#add-repo').onsubmit = async e => {
  e.preventDefault();
  const inp = $('#repo-name');
  const r = await run(() => api('/repos', 'POST', { name: inp.value }), 'Repository added.');
  if (r) { inp.value = ''; state.repoId = r.repo.id; await loadMe(true); }
};
loadMe();
// stay alive: refresh quietly while the tab is open and nothing is being typed
setInterval(async () => {
  if (document.hidden || !state.me || state.repoId == null || document.activeElement.tagName === 'INPUT') return;
  const r = await fetch('/api/repos/' + state.repoId + '/issues').then(x => x.ok ? x.json() : null).catch(() => null);
  if (!r) return;
  const before = state.issues.length;
  state.issues = r.issues; state.repo = r.repo; render();
  if (state.sel != null) select(state.sel, false);
  if (r.issues.length > before) toast((r.issues.length - before) + ' new issue(s) arrived.');
}, 30000);
