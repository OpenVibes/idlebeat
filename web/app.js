'use strict';
const $ = id => document.getElementById(id);
const bridge = window.webkit?.messageHandlers;
const local = location.protocol === 'file:' && !!bridge?.inventory;
const AGENTS = {
  claude: {name: 'Claude Code', short: 'Claude', color: 'var(--claude)', blurb: 'Anthropic'},
  codex: {name: 'Codex', short: 'Codex', color: 'var(--codex)', blurb: 'OpenAI'},
  gemini: {name: 'Gemini CLI', short: 'Gemini', color: 'var(--gemini)', blurb: 'Google'},
  agy: {name: 'Antigravity', short: 'agy', color: 'var(--agy)', blurb: 'Google, agy'},
};
const MODES = {interactive: 'Interactive', headless: 'One-shot run', ide: 'Editor session'};
const motion = !matchMedia('(prefers-reduced-motion: reduce)').matches;

let data = null, loading = false, epoch = 0, lastOk = 0, failed = false, firstPaint = true;
let agentFilter = localStorage.getItem('am.filter') || 'all';
let grouping = localStorage.getItem('am.group') || 'folder';
let token = local ? '' : sessionStorage.getItem('account') || localStorage.getItem('account') || '';
const rowEls = new Map();
const busySeen = new Map();  // pid -> last time it was over the CPU threshold
const HOLD = 20000;          // stay "Working" this long after the last busy sample, so the state doesn't flicker
function busy(r) { const t = busySeen.get(r.pid); return !!t && Date.now() - t < HOLD; }
let layoutKey = '';

/* ---------- helpers ---------- */
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
function set(e, text) { if (e.textContent !== text) e.textContent = text; }
function setNum(e, value, label) {
  if (!e.firstChild) e.append(el('span'), el('small', '', label));
  set(e.firstChild, value);
}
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
function ago(ms) {
  const s = Math.round((Date.now() - ms) / 1000);
  return s < 5 ? 'just now' : s < 60 ? s + 's ago' : Math.floor(s / 60) + 'm ago';
}
function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
function errorText(e) {
  const m = e?.message || String(e);
  return /load failed|failed to fetch|networkerror/i.test(m) ? "Can't reach the server. Check Tailscale and the Agent Manager service." : m;
}
function sameHost() { return data?.os === 'macos' ? 'this Mac' : (data?.host || 'this server'); }

let toastTimer;
function toast(text, opts = {}) {
  const t = $('toast');
  t.replaceChildren(el('span', '', text));
  t.className = 'toast' + (opts.error ? ' err' : '');
  if (opts.action) {
    const b = el('button', '', opts.action.label);
    b.type = 'button';
    b.onclick = () => { opts.action.run(); t.hidden = true; };
    t.append(b);
  }
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, opts.action ? 9000 : 3800);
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

/* ---------- networking ---------- */
async function request(path, payload) {
  const r = await fetch('/api/' + path, {method: payload ? 'POST' : 'GET', cache: 'no-store',
    headers: {Authorization: 'Bearer ' + token, 'Content-Type': 'application/json'},
    body: payload ? JSON.stringify(payload) : undefined});
  let body;
  try { body = await r.json(); } catch { body = r.statusText || 'Unexpected server reply (' + r.status + ')'; }
  if (r.status === 401) { disconnect(typeof body === 'string' ? body : 'Sign in again'); throw Error('signed-out'); }
  if (!r.ok) throw Error(typeof body === 'string' ? body : 'Request failed (' + r.status + ')');
  return body;
}

function disconnect(message) {
  epoch++;
  token = '';
  sessionStorage.removeItem('account');
  localStorage.removeItem('account');
  bridge?.account?.postMessage('').catch(() => {});
  data = null; failed = false; firstPaint = true; layoutKey = '';
  rowEls.clear();
  $('rows').replaceChildren();
  $('board').hidden = $('conn').hidden = $('me').hidden = true;
  $('login').hidden = false;
  $('loginError').textContent = message || '';
  setTimeout(() => $('key').focus(), 50);
}

async function refresh() {
  if (loading || (!local && !token)) return;
  loading = true;
  const current = epoch;
  if (!data) { $('dot').className = 'dot wait'; }
  try {
    const result = local ? await bridge.inventory.postMessage(null) : await request('sessions');
    if (current !== epoch) return;
    data = result;
    lastOk = Date.now(); failed = false;
    const pids = new Set();
    for (const r of data.sessions) { pids.add(r.pid); if (r.active) busySeen.set(r.pid, lastOk); }
    for (const pid of [...busySeen.keys()]) if (!pids.has(pid)) busySeen.delete(pid);
    if (!local) {
      if ($('remember').checked) {
        if (localStorage.getItem('account') !== token) bridge?.account?.postMessage(token).catch(() => {});
        localStorage.setItem('account', token);
      } else sessionStorage.setItem('account', token);
    }
    show();
  } catch (e) {
    if (current !== epoch || e.message === 'signed-out') return;
    failed = true;
    if (!data) {
      if (local) { $('login').hidden = true; $('board').hidden = false; toast(errorText(e), {error: true}); }
      else { $('login').hidden = false; $('loginError').textContent = errorText(e) + ' Retrying…'; }
    }
    if (data) {
      $('banner').textContent = errorText(e) + ' Showing what was there ' + ago(lastOk) + '.';
      $('banner').hidden = false;
    }
  } finally {
    loading = false;
    tick();
  }
}

function show() {
  $('login').hidden = true;
  $('board').hidden = $('conn').hidden = false;
  $('me').hidden = local;
  $('banner').hidden = true;
  set($('hostname'), local ? 'This Mac' : data.host);
  set($('identity'), data.account + ' · ' + (data.role === 'operator' ? 'operator' : 'view only'));
  set($('where'), local ? 'This Mac · ' + data.host : data.host);
  document.title = (data.sessions.length ? data.sessions.length + ' running · ' : '') + (local ? 'This Mac' : data.host) + ' · Agent Manager';
  $('start').hidden = !local && data.role !== 'operator';
  render();
}

function tick() {
  if (!data && !failed) return;
  $('dot').className = 'dot' + (failed ? ' off' : '');
  set($('updated'), failed ? 'offline' : 'updated ' + ago(lastOk));
}

/* ---------- rendering ---------- */
function visible() {
  const q = $('filter').value.trim().toLowerCase();
  return data.sessions.filter(r => (agentFilter === 'all' || r.provider === agentFilter) &&
    (!q || [r.pid, r.cwd, tilde(r.cwd), r.provider, AGENTS[r.provider]?.name, r.tmux, r.terminal, r.where, MODES[r.mode], r.sandboxed ? 'sandboxed' : '']
      .join(' ').toLowerCase().includes(q)));
}

let shownTotal = 0, tween;
function countTo(n) {
  const node = $('total');
  if (!motion || firstPaint) { shownTotal = n; set(node, String(n)); return; }
  cancelAnimationFrame(tween);
  const from = shownTotal, start = performance.now();
  const step = now => {
    const k = Math.min(1, (now - start) / 420), v = Math.round(from + (n - from) * (1 - Math.pow(1 - k, 3)));
    set(node, String(v));
    if (k < 1) tween = requestAnimationFrame(step); else shownTotal = n;
  };
  tween = requestAnimationFrame(step);
}

function renderChips() {
  const counts = {};
  for (const r of data.sessions) counts[r.provider] = (counts[r.provider] || 0) + 1;
  const chips = $('chips');
  const items = [['all', 'All', data.sessions.length, null], ...Object.keys(AGENTS).map(k => [k, AGENTS[k].short, counts[k] || 0, AGENTS[k].color])];
  if (chips.children.length !== items.length) {
    chips.replaceChildren(...items.map(([key, label, , color]) => {
      const b = el('button', 'chip'); b.type = 'button'; b.dataset.key = key;
      if (color) { const s = el('span', 'swatch'); s.style.setProperty('--c', color); b.append(s); }
      b.append(el('span', 'label', label), el('span', 'n'));
      b.onclick = () => { agentFilter = agentFilter === key ? 'all' : key; localStorage.setItem('am.filter', agentFilter); render(); };
      return b;
    }));
  }
  items.forEach(([key, , n], i) => {
    const b = chips.children[i];
    b.setAttribute('aria-pressed', String(agentFilter === key));
    b.classList.toggle('zero', key !== 'all' && !n);
    set(b.querySelector('.n'), String(n));
  });
}

function rowFor(r) {
  let x = rowEls.get(r.pid);
  if (!x) {
    const row = el('article', 'row');
    const agent = el('div', 'agent'), sw = el('span', 'swatch'), name = el('b'), tags = el('span', 'tags'), who = el('div', 'who');
    who.append(name, tags);
    agent.append(sw, who);
    const state = el('div', 'state'), bars = el('span', 'bars'), stateText = el('span'), pct = el('span', 'pct');
    bars.append(el('i'), el('i'), el('i'));
    state.append(bars, stateText, pct);
    const place = el('div', 'place'), where = el('b'), detail = el('span');
    place.append(where, detail);
    const nums = el('div', 'nums'), age = el('div', 'num'), mem = el('div', 'num');
    nums.append(age, mem);
    const acts = el('div', 'acts');
    row.append(agent, state, place, nums, acts);
    x = {row, sw, name, tags, state, stateText, pct, where, detail, age, mem, acts, actKey: ''};
    rowEls.set(r.pid, x);
    x.fresh = true;
  }
  const a = AGENTS[r.provider] || {name: r.provider, color: 'var(--muted)'};
  x.sw.style.setProperty('--c', a.color);
  x.sw.style.background = a.color;
  set(x.name, a.name);
  const tagKey = [r.sandboxed, r.mode].join();
  if (x.tagKey !== tagKey) {
    x.tagKey = tagKey;
    x.tags.replaceChildren();
    if (r.sandboxed) { const t = el('span', 'tag jail', 'Sandboxed'); t.title = 'Runs inside agent-jail: it only sees the folders granted to it'; x.tags.append(t); }
    if (r.mode === 'headless') x.tags.append(el('span', 'tag', 'one-shot'));
  }
  const on = busy(r);
  x.state.classList.toggle('on', on);
  set(x.stateText, on ? 'Working' : 'Idle');
  set(x.pct, r.cpu >= 0.5 ? Math.round(r.cpu) + '%' : '');
  x.state.title = 'CPU of the agent and its child processes: ' + (r.cpu ?? 0) + '% (Working = over 5% in the last 20 s)';
  const place = r.tmux ? 'tmux · ' + r.tmux : r.where || (r.terminal ? 'Terminal' : 'Background process');
  set(x.where, place);
  const bits = [MODES[r.mode] || '', r.terminal ? r.terminal.replace('/dev/', '') : '', 'PID ' + r.pid].filter(Boolean);
  set(x.detail, bits.join(' · '));
  x.row.title = tilde(r.cwd) || 'Folder unavailable';
  setNum(x.age, duration(r.age), 'running');
  x.age.title = 'Running for ' + duration(r.age);
  setNum(x.mem, bytes(r.rss), 'memory');
  x.mem.title = 'Memory of the agent process';
  // actions: rebuild only when what they do changes
  const actKey = [r.tmux, r.managed, data.role, r.cwd].join('|');
  if (x.actKey !== actKey) {
    x.actKey = actKey;
    const list = [];
    if (local && r.cwd) list.push(['Open folder', () => bridge.reveal.postMessage(r.cwd), 'Show this folder in Finder']);
    if (r.tmux) list.push(['Attach', () => copy('tmux attach -t ' + r.tmux, 'the attach command'), 'Copy the command that opens this session on ' + sameHost()]);
    else if (r.cwd) list.push(['Copy path', () => copy(r.cwd, 'the folder path'), r.cwd]);
    if (r.managed && data.role === 'operator') list.push(['Stop', () => askStop(r), 'End this session', 'stop']);
    x.acts.replaceChildren(...list.map(([label, run, title, cls]) => {
      const b = el('button', cls || '', label); b.type = 'button'; b.title = title; b.onclick = run; return b;
    }));
  }
  return x;
}

function render() {
  if (!data) return;
  const all = data.sessions, rows = visible();
  const working = all.filter(busy).length;
  countTo(all.length);
  set($('totalWord'), all.length === 1 ? 'agent running' : 'agents running');
  const sub = $('sub');
  sub.replaceChildren();
  if (all.length) {
    const folders = new Set(all.map(r => r.cwd)).size, inFolders = ' in ' + plural(folders, 'folder', 'folders') + '.';
    if (working) sub.append(el('b', '', working + ' working'), document.createTextNode(' right now, ' + (all.length - working) + ' idle,' + inFolders));
    else sub.textContent = (all.length === 1 ? 'Idle' : 'All idle') + ' right now,' + inFolders;
  } else sub.textContent = 'Nothing is running on ' + sameHost() + ' right now.';
  renderChips();

  const live = new Set(all.map(r => r.pid));
  for (const pid of [...rowEls.keys()]) if (!live.has(pid)) rowEls.delete(pid);

  // group
  const groups = new Map();
  for (const r of rows) {
    const key = grouping === 'folder' ? r.cwd || '' : '';
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(r);
  }
  if (grouping === 'folder') {
    // stable order (no jumping on every refresh): most sessions first, then name
    const order = [...groups.entries()].sort((a, b) => b[1].length - a[1].length || base(a[0]).localeCompare(base(b[0])) || a[0].localeCompare(b[0]));
    groups.clear(); for (const [k, v] of order) groups.set(k, v);
  }
  for (const list of groups.values()) list.sort((a, b) => a.age - b.age || a.pid - b.pid);

  const entries = [...groups.entries()];
  const key = grouping + '|' + entries.map(([k, v]) => k + ':' + v.map(r => r.pid).join(',')).join('|');
  const xs = entries.map(([k, v]) => [k, v.map(rowFor)]);
  if (key !== layoutKey) {
    layoutKey = key;
    let i = 0;
    $('rows').replaceChildren(...xs.map(([folder, items]) => {
      const group = el('section', 'group');
      if (grouping === 'folder') {
        const head = el('div', 'group-head');
        head.append(el('h2', '', base(folder)), el('span', 'path', tilde(folder)), el('span', 'n', plural(items.length, 'session', 'sessions')));
        head.querySelector('.path').title = folder;
        group.append(head);
      }
      const card = el('div', 'card');
      for (const x of items) {
        if (x.fresh && motion) { x.row.classList.add('enter'); x.row.style.setProperty('--i', String(Math.min(i, 12))); x.row.addEventListener('animationend', () => x.row.classList.remove('enter'), {once: true}); }
        x.fresh = false; i++;
        card.append(x.row);
      }
      group.append(card);
      return group;
    }));
  }
  firstPaint = false;

  const empty = $('empty');
  empty.hidden = rows.length > 0;
  if (!rows.length) {
    empty.replaceChildren();
    if (all.length) {
      empty.append(el('h3', '', 'No matches'), el('p', '', 'No session matches this search or filter.'));
      const b = el('button', 'ghost', 'Clear filters'); b.type = 'button';
      b.onclick = () => { $('filter').value = ''; agentFilter = 'all'; localStorage.setItem('am.filter', 'all'); render(); };
      empty.append(b);
    } else {
      empty.append(el('div', 'zz', 'z z z'), el('h3', '', 'No agents running'),
        el('p', '', 'Claude Code, Codex, Gemini CLI and agy sessions on ' + sameHost() + ' show up here as soon as they start.'));
      if (!$('start').hidden) { const b = el('button', 'primary', 'Start a session'); b.type = 'button'; b.onclick = openLaunch; empty.append(b); }
    }
  }
}

/* ---------- launching and stopping ---------- */
function openLaunch() {
  const tools = local ? Object.keys(AGENTS) : (data?.tools || Object.keys(AGENTS));
  const pick = $('agentPick');
  pick.querySelectorAll('.pick').forEach(n => n.remove());
  const last = localStorage.getItem('am.agent') || 'claude';
  let chosen = false;
  for (const [k, a] of Object.entries(AGENTS)) {
    const lab = el('label', 'pick'); lab.style.setProperty('--c', a.color);
    const input = el('input'); input.type = 'radio'; input.name = 'agent'; input.value = k;
    input.disabled = !tools.includes(k);
    if (!input.disabled && (k === last || !chosen)) { input.checked = true; chosen = k === last || chosen; }
    const sw = el('span', 'swatch'); sw.style.background = a.color;
    const text = el('span'); text.append(el('b', '', a.name), el('small', '', input.disabled ? 'Not installed' : a.blurb));
    lab.append(input, sw, text);
    pick.append(lab);
  }
  $('launchGo').disabled = !pick.querySelector('input:checked');
  // folder suggestions: ~/Desktop plus folders agents already work in
  const home = data?.home || '';
  const folders = new Set(['~/Desktop']);
  for (const r of data?.sessions || []) if (r.cwd && (!home || r.cwd.startsWith(home))) folders.add(tilde(r.cwd));
  $('folders').replaceChildren(...[...folders].map(f => { const o = el('option'); o.value = f; return o; }));
  $('folder').value = localStorage.getItem('am.folder.' + (local ? 'mac' : data?.host)) || '~/Desktop';
  $('launchHelp').textContent = local ? 'Opens the agent in a new Terminal window on this Mac.' : 'Starts the agent in a new tmux session on ' + sameHost() + '.';
  $('folderHint').textContent = local ? '' : 'Must be inside the home folder. Sandboxed agents only see ~/Desktop and folders granted to them.';
  $('launch').showModal();
}

async function launch(provider, cwd) {
  localStorage.setItem('am.agent', provider);
  localStorage.setItem('am.folder.' + (local ? 'mac' : data?.host), cwd);
  try {
    if (local) {
      await bridge.startAgent.postMessage({provider, cwd});
      toast(AGENTS[provider].name + ' opened in Terminal');
    } else {
      const res = await request('start', {provider, cwd});
      toast(AGENTS[provider].name + ' started in tmux ' + res.name, {action: {label: 'Copy attach', run: () => copy('tmux attach -t ' + res.name, 'the attach command')}});
    }
    setTimeout(refresh, 600);
  } catch (e) { if (e.message !== 'signed-out') toast(errorText(e), {error: true}); }
}

let pendingStop = null;
function askStop(r) {
  pendingStop = r;
  $('target').textContent = 'This ends ' + (AGENTS[r.provider]?.name || r.provider) + ' in tmux session ' + r.tmux + ' (' + tilde(r.cwd) + '). Unsaved work in that session is lost.';
  $('confirm').showModal();
}

/* ---------- events ---------- */
$('login').onsubmit = e => {
  e.preventDefault();
  token = $('key').value.trim();
  if (!token) return;
  $('key').value = '';
  $('loginError').textContent = '';
  refresh();
};
$('logout').onclick = () => disconnect('');
$('filter').oninput = render;
$('refresh').onclick = () => { $('refresh').animate?.([{transform: 'rotate(0)'}, {transform: 'rotate(360deg)'}], {duration: motion ? 450 : 1, easing: 'ease'}); refresh(); };
$('start').onclick = openLaunch;
$('agentPick').onchange = () => { $('launchGo').disabled = !$('agentPick').querySelector('input:checked'); };
$('launch').onclose = () => {
  if ($('launch').returnValue === 'start') {
    const picked = $('agentPick').querySelector('input:checked');
    if (picked) launch(picked.value, $('folder').value.trim() || '~/Desktop');
  }
  $('launch').returnValue = '';
};
$('confirm').onclose = async () => {
  if ($('confirm').returnValue === 'stop' && pendingStop) {
    const r = pendingStop;
    try { await request('stop', {name: r.tmux}); toast('Stopped ' + r.tmux); await refresh(); }
    catch (e) { if (e.message !== 'signed-out') toast(errorText(e), {error: true}); }
  }
  pendingStop = null;
  $('confirm').returnValue = '';
};
document.querySelectorAll('.seg button').forEach(b => {
  b.setAttribute('aria-pressed', String(b.dataset.group === grouping));
  b.onclick = () => {
    grouping = b.dataset.group; localStorage.setItem('am.group', grouping);
    document.querySelectorAll('.seg button').forEach(o => o.setAttribute('aria-pressed', String(o === b)));
    render();
  };
});
document.addEventListener('keydown', e => {
  if (e.metaKey || e.ctrlKey || e.altKey || document.querySelector('dialog[open]')) return;
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
  if (e.key === 'Escape' && document.activeElement === $('filter')) { $('filter').value = ''; render(); $('filter').blur(); return; }
  if (typing || $('board').hidden) return;
  if (e.key === '/') { e.preventDefault(); $('filter').focus(); }
  else if (e.key === 'r') refresh();
  else if (e.key === 'n' && !$('start').hidden) { e.preventDefault(); openLaunch(); }
});
document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });

/* ---------- start ---------- */
$('remember').checked = !!localStorage.getItem('account') || !sessionStorage.getItem('account');
if (local) { $('login').hidden = true; }
else if (!token) { $('login').hidden = false; $('key').focus(); }
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 7000);
setInterval(tick, 1000);
