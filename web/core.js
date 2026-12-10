'use strict';
/* What every other script here builds on: page helpers, formats, the server, and the agents it knows.
   The scripts are plain ones that share one scope, so they also load from a file inside the Mac app. */
const $ = id => document.getElementById(id);
const bridge = window.webkit?.messageHandlers;
const local = location.protocol === 'file:' && !!bridge?.api;   // the Mac app's own view of this Mac
const motion = !matchMedia('(prefers-reduced-motion: reduce)').matches;

let data = null;       // the newest answer of /api/sessions
let token = local ? '' : sessionStorage.getItem('account') || localStorage.getItem('account') || '';
let epoch = 0;         // goes up on sign-out, so answers to the old account are dropped

/* ---------- page ---------- */
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
function button(cls, text, run, title) {
  const b = el('button', cls, text);
  b.type = 'button';
  if (title) b.title = title;
  if (run) b.onclick = run;
  return b;
}
function option(value, text) { const o = el('option', '', text); o.value = value; return o; }
function swatch(color) { const s = el('span', 'swatch'); s.style.background = color; return s; }
function set(e, text) { if (e.textContent !== text) e.textContent = text; }

let toastTimer;
function toast(text, opts = {}) {
  const t = $('toast');
  t.replaceChildren(el('span', '', text));
  t.className = 'toast' + (opts.error ? ' err' : '');
  if (opts.action) t.append(button('', opts.action.label, () => { opts.action.run(); t.hidden = true; }));
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, opts.action ? 9000 : opts.error ? 6000 : 3800);
}
function failed(e) { if (e.message !== 'signed-out') toast(errorText(e), {error: true}); }

/* A dialog whose form does something that can fail: what went wrong shows inside it, and it stays open. */
function dialog(id, run) {
  const box = $(id), form = box.querySelector('form'), error = el('p', 'error');
  error.setAttribute('role', 'alert');
  form.querySelector('.actions').before(error);
  const cancel = form.querySelector('[value=cancel]');
  cancel.type = 'button';   // or Enter in a text field would press it
  cancel.onclick = () => box.close();
  form.onsubmit = async e => {
    e.preventDefault();
    const go = e.submitter || form.querySelector('.actions .primary, .actions .danger');
    error.textContent = '';
    go.disabled = true;
    try {
      if (await run(go) !== false) box.close();
    } catch (problem) {
      if (problem.message === 'signed-out') box.close();
      else { error.textContent = errorText(problem); error.scrollIntoView({block: 'nearest'}); }
    } finally { go.disabled = false; }
  };
  return () => { error.textContent = ''; if (!box.open) box.showModal(); box.scrollTop = 0; };
}

async function copy(text, label) {
  try {
    if (bridge?.copy) await bridge.copy.postMessage(text);
    else if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
    else {
      // Plain-HTTP pages (a tailnet IP) have no clipboard API.
      const area = el('textarea');
      area.value = text; area.setAttribute('readonly', ''); area.style.position = 'fixed'; area.style.opacity = '0';
      document.body.append(area); area.select();
      const ok = document.execCommand('copy');
      area.remove();
      if (!ok) throw Error('copy refused');
    }
    toast('Copied ' + (label || 'to clipboard'));
  } catch { toast('Copy failed: ' + text, {error: true}); }
}
function openLink(url, tab) {
  const a = el('a'); a.href = url; a.rel = 'noopener';
  if (tab) a.target = '_blank'; else a.download = '';
  document.body.append(a); a.click(); a.remove();
}

/* ---------- formats ---------- */
function tilde(p) {
  const home = data?.home;
  if (!p) return '';
  if (home && (p === home || p.startsWith(home + '/'))) return '~' + p.slice(home.length);
  return p;
}
function base(p) { return p ? (p.replace(/\/+$/, '').split('/').pop() || '/') : 'Unknown folder'; }
function duration(s) {
  if (s < 60) return s + 's';
  const m = Math.floor(s / 60), h = Math.floor(m / 60), d = Math.floor(h / 24);
  if (d) return d + 'd ' + (h % 24) + 'h';
  if (h) return h + 'h ' + String(m % 60).padStart(2, '0') + 'm';
  return m + 'm';
}
function bytes(n) {
  if (!n) return '–';
  const mb = n / 1048576;
  return mb >= 1024 ? (mb / 1024).toFixed(1) + ' GB' : Math.round(mb) + ' MB';
}
function size(n) { return n < 1000 ? n + ' B' : n < 1e6 ? (n / 1e3).toFixed(1) + ' KB' : n < 1e9 ? (n / 1e6).toFixed(1) + ' MB' : (n / 1e9).toFixed(2) + ' GB'; }
function tokens(n) {
  if (n < 1000) return String(n);
  const k = n < 1e6, v = n / (k ? 1e3 : 1e6);
  return (v < 10 ? v.toFixed(1).replace(/\.0$/, '') : Math.round(v)) + (k ? 'k' : 'M');
}
function ago(ms) {
  const s = Math.round((Date.now() - ms) / 1000);
  if (s < 5) return 'just now';
  if (s < 60) return s + 's ago';
  if (s < 3600) return Math.floor(s / 60) + 'm ago';
  if (s < 86400) return Math.floor(s / 3600) + 'h ago';
  return Math.floor(s / 86400) + 'd ago';
}
function clock(t) {
  if (!t) return '';
  const at = new Date(t * 1000), time = {hour: '2-digit', minute: '2-digit'};
  return at.toDateString() === new Date().toDateString() ? at.toLocaleTimeString([], time) : at.toLocaleString([], {day: 'numeric', month: 'short', ...time});
}
function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
function list(words) { return words.length < 2 ? words.join('') : words.slice(0, -1).join(', ') + ' and ' + words[words.length - 1]; }
function errorText(e) {
  const m = e?.message || String(e);
  return /load failed|failed to fetch|networkerror/i.test(m) ? "Can't reach the server. Check Tailscale and the Idlebeat service." : m;
}
function sameHost() { return local ? 'this Mac' : (data?.host || 'this server'); }

/* ---------- the server ---------- */
async function request(path, payload) {
  if (local) {   // the same API, answered by the app's own helper
    const {status, data: answer} = JSON.parse(await bridge.api.postMessage(JSON.stringify({path: '/api/' + path, body: payload ?? null})));
    if (status !== 200) throw Error(typeof answer === 'string' ? answer : 'Request failed (' + status + ')');
    return answer;
  }
  const r = await fetch('/api/' + path, {method: payload ? 'POST' : 'GET', cache: 'no-store',
    headers: {Authorization: 'Bearer ' + token, 'Content-Type': 'application/json'},
    body: payload ? JSON.stringify(payload) : undefined});
  let body;
  try { body = await r.json(); } catch { body = r.statusText || 'Unexpected server reply (' + r.status + ')'; }
  if (r.status === 401) { disconnect(typeof body === 'string' ? body : 'Sign in again'); throw Error('signed-out'); }
  if (!r.ok) throw Error(typeof body === 'string' ? body : 'Request failed (' + r.status + ')');
  return body;
}
const operator = () => local || data?.role === 'operator';

/* ---------- agents ---------- */
let catalog = null, catalogAt = 0;   // /api/agents: the same agents, with their models and effort levels
async function loadCatalog(fresh) {
  if (!fresh && catalog && Date.now() - catalogAt < 60000 && !catalog.agents.some(a => a.asking)) return catalog;
  catalog = await request('agents');
  catalogAt = Date.now();
  return catalog;
}
function agents() { return data?.agents || []; }
function agent(id) {
  return agents().find(a => a.id === id) || {id, name: id || 'Agent', short: id || 'Agent', vendor: '', color: 'var(--muted)'};
}
function installed() { return agents().filter(a => a.installed); }
function modelsOf(id) { return catalog?.agents.find(a => a.id === id) || {models: [], efforts: [], default: {model: '', effort: ''}, asking: true}; }
function modelWords(x) { return [x?.model_name, x?.effort].filter(Boolean).join(' · '); }

/* ---------- the context window ---------- */
function contextWords(c) {
  if (!c?.used) return '';
  return c.window ? tokens(c.used) + ' of ' + tokens(c.window) + ' tokens' : tokens(c.used) + ' tokens';
}
function meter() { const m = el('span', 'meter'), bar = el('span', 'bar'); bar.append(el('i')); m.append(bar, el('b')); return m; }
function setMeter(m, c) {
  m.hidden = !c?.used;
  if (m.hidden) return;
  m.firstChild.hidden = !c.window;
  m.firstChild.firstChild.style.width = Math.max(3, c.percent) + '%';
  m.classList.toggle('warm', c.percent >= 70 && c.percent < 88);
  m.classList.toggle('hot', c.percent >= 88);
  set(m.lastChild, c.window ? c.percent + '%' : tokens(c.used));
  m.title = 'Context window: ' + contextWords(c) + ' in use';
}
