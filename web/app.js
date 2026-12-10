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
// Claude Code reports its own status (busy, idle, or waiting for you); the other CLIs are judged by CPU.
function needs(r) { return !!r.status && r.status !== 'busy' && r.status !== 'idle'; }
function busy(r) {
  if (r.status === 'busy') return true;
  if (r.status === 'idle' || needs(r)) return false;
  const t = busySeen.get(r.pid); return !!t && Date.now() - t < HOLD;
}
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
  return /load failed|failed to fetch|networkerror/i.test(m) ? "Can't reach the server. Check Tailscale and the Idlebeat service." : m;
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
  document.title = (data.sessions.length ? data.sessions.length + ' running · ' : '') + (local ? 'This Mac' : data.host) + ' · Idlebeat';
  $('start').hidden = !local && data.role !== 'operator';
  render();
  updateInbox();
  if (cur.pid) updatePanelHead();
  if (followTmux) { const r = data.sessions.find(x => x.tmux === followTmux); if (r) { followTmux = ''; openPanel(r.pid); } }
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
    const acts = el('div', 'acts'), prompt = el('div', 'prompt');
    row.append(agent, state, place, nums, acts, prompt);
    x = {row, sw, name, tags, state, stateText, pct, where, detail, age, mem, acts, prompt, actKey: '', pid: r.pid};
    row.onclick = e => { if (!e.target.closest('button') && canRead()) openPanel(x.pid); };
    row.onkeydown = e => { if (e.key === 'Enter' && e.target === row && canRead()) openPanel(x.pid); };
    rowEls.set(r.pid, x);
    x.fresh = true;
  }
  const a = AGENTS[r.provider] || {name: r.provider, color: 'var(--muted)'};
  x.sw.style.setProperty('--c', a.color);
  x.sw.style.background = a.color;
  set(x.name, a.name);
  const tagKey = [r.sandboxed, r.mode, r.subagents].join();
  if (x.tagKey !== tagKey) {
    x.tagKey = tagKey;
    x.tags.replaceChildren();
    if (r.sandboxed) { const t = el('span', 'tag jail', 'Sandboxed'); t.title = 'Runs inside agent-jail: it only sees the folders granted to it'; x.tags.append(t); }
    if (r.mode === 'headless') x.tags.append(el('span', 'tag', 'one-shot'));
    if (r.subagents) { const t = el('span', 'tag subn', plural(r.subagents, 'subagent', 'subagents')); t.title = 'Subagents running in this session'; x.tags.append(t); }
  }
  const readable = canRead();
  x.row.classList.toggle('openable', readable);
  x.row.tabIndex = readable ? 0 : -1;
  set(x.prompt, r.prompt || '');
  x.prompt.title = r.prompt || '';
  const on = busy(r);
  const wait = needs(r);
  x.state.classList.toggle('on', on);
  x.state.classList.toggle('wait', wait);
  set(x.stateText, on ? 'Working' : wait ? 'Needs you' : 'Idle');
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
    if (canRead()) list.push(['Open', () => openPanel(r.pid), 'Chat, terminal, subagents and hand-over']);
    x.acts.replaceChildren(...list.map(([label, run, title, cls]) => {
      const b = el('button', cls || '', label); b.type = 'button'; b.title = title; b.onclick = run; return b;
    }));
  }
  return x;
}

function render() {
  if (!data) return;
  const all = data.sessions, rows = visible();
  const working = all.filter(busy).length, waiting = all.filter(needs).length;
  countTo(all.length);
  set($('totalWord'), all.length === 1 ? 'agent running' : 'agents running');
  const sub = $('sub');
  sub.replaceChildren();
  if (all.length) {
    const folders = new Set(all.map(r => r.cwd)).size, inFolders = ' in ' + plural(folders, 'folder', 'folders') + '.';
    if (working || waiting) {
      sub.append(el('b', '', working + ' working'), document.createTextNode(' right now, '));
      if (waiting) sub.append(el('span', 'needs', waiting + ' need' + (waiting === 1 ? 's' : '') + ' you'), document.createTextNode(', '));
      sub.append(document.createTextNode((all.length - working - waiting) + ' idle,' + inFolders));
    } else sub.textContent = (all.length === 1 ? 'Idle' : 'All idle') + ' right now,' + inFolders;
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
        if (x.fresh && motion) { x.row.classList.add('enter'); x.row.style.setProperty('--i', String(Math.min(i, 12))); x.row.addEventListener('animationend', () => x.row.classList.remove('enter'), {once: true});
          // WebKit pauses animations in windows that aren't on screen: never leave a row invisible waiting for one.
          setTimeout(() => x.row.classList.remove('enter'), 900); }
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
  $('firstPrompt').value = '';
  $('launch').showModal();
}

async function launch(provider, cwd, prompt) {
  localStorage.setItem('am.agent', provider);
  localStorage.setItem('am.folder.' + (local ? 'mac' : data?.host), cwd);
  try {
    if (local) {
      await bridge.startAgent.postMessage({provider, cwd, prompt});
      toast(AGENTS[provider].name + ' opened in Terminal');
    } else {
      const res = await request('start', {provider, cwd, prompt});
      toast(AGENTS[provider].name + ' started in tmux ' + res.name, {action: {label: 'Open', run: () => openByTmux(res.name)}});
      if (prompt) followTmux = res.name;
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

/* ---------- one session: chat, terminal, subagents ---------- */
const canRead = () => local ? !!bridge?.conversation : data?.role === 'operator';
const cur = {pid: 0, tab: 'chat', convo: null, key: '', sub: '', subKey: '', timer: 0, screenTimer: 0, pending: []};
function rowByPid(pid) { return data?.sessions.find(r => r.pid === pid); }
function stamp(t) { return t ? new Date(t * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}) : ''; }

function inline(text, into) {
  for (const part of text.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/)) {
    if (!part) continue;
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) into.append(el('code', '', part.slice(1, -1)));
    else if (part.startsWith('**') && part.endsWith('**') && part.length > 4) into.append(el('b', '', part.slice(2, -2)));
    else into.append(document.createTextNode(part));
  }
}
function md(text) {
  // Just enough Markdown for agent replies: code blocks, lists, headings, `code`, **bold**. All as text nodes.
  const out = document.createDocumentFragment();
  const item = /^\s*([-*•]|\d+[.)])\s+/;
  text.split(/```[^\n]*\n?/).forEach((block, i) => {
    if (i % 2) { const pre = el('pre'); pre.append(el('code', '', block.replace(/\n$/, ''))); out.append(pre); return; }
    for (const para of block.split(/\n{2,}/)) {
      let p = null, list = null;
      for (const line of para.split('\n')) {
        if (!line.trim()) continue;
        if (item.test(line)) {
          const ordered = /^\s*\d/.test(line);
          if (!list || (list.tagName === 'OL') !== ordered) { list = el(ordered ? 'ol' : 'ul'); out.append(list); }
          const li = el('li'); inline(line.replace(item, ''), li); list.append(li); p = null;
        } else if (/^#{1,4}\s/.test(line)) {
          const h = el('div', 'h'); inline(line.replace(/^#+\s*/, ''), h); out.append(h); p = list = null;
        } else {
          if (!p) { p = el('p'); out.append(p); } else p.append(el('br'));
          inline(line, p); list = null;
        }
      }
    }
  });
  return out;
}

function renderMessages(box, convo, {pending = []} = {}) {
  box.replaceChildren();
  const msgs = convo.messages || [];
  if (convo.partial) box.append(el('p', 'partial', convo.provider === 'agy'
    ? 'agy keeps its replies in its own binary store, so only your prompts to this session are shown.'
    : 'Only your prompts are shown: this Gemini CLI session has no saved chat yet.'));
  if (convo.total > msgs.length) box.append(el('p', 'partial', 'Showing the newest ' + msgs.length + ' of ' + convo.total + ' entries. Export has them all.'));
  let steps = null;
  for (const m of msgs) {
    if (m.role === 'tool') {
      if (!steps) { steps = el('details', 'steps'); steps.append(el('summary'), el('ol')); box.append(steps); }
      const li = el('li', m.subagent ? 'sub' : '', m.text); li.title = m.text;
      steps.lastChild.append(li);
      const n = steps.lastChild.children.length;
      steps.firstChild.textContent = n === 1 ? m.text : n + ' steps';
      continue;
    }
    steps = null;
    if (m.role === 'user') {
      const b = el('div', 'msg user', m.text);
      if (m.at) b.append(el('time', '', (m.queued ? 'sent while busy · ' : '') + stamp(m.at)));
      box.append(b);
    } else if (m.role === 'agent') {
      const b = el('div', 'msg reply'); b.append(md(m.text)); box.append(b);
    } else box.append(el('div', 'msg note' + (m.kind === 'limit' ? ' limit-note' : m.kind === 'error' ? ' error' : ''), m.text));
  }
  for (const text of pending) box.append(el('div', 'msg user pending', text));
  if (!msgs.length && !pending.length && !convo.partial) box.append(el('p', 'chat-empty', convo.source === '' ? 'Idlebeat found no conversation file for this session yet.' : 'Nothing said yet.'));
}

async function getConvo(row, subagent) {
  if (local) return bridge.conversation.postMessage({row, subagent: subagent || ''});
  return request('conversation?pid=' + row.pid + (subagent ? '&subagent=' + encodeURIComponent(subagent) : ''));
}

function openPanel(pid) {
  const row = rowByPid(pid);
  if (!row || !canRead()) return;
  const same = cur.pid === pid;
  Object.assign(cur, {pid, convo: same ? cur.convo : null, key: same ? cur.key : '', sub: '', pending: same ? cur.pending : []});
  $('panel').hidden = false; $('scrim').hidden = matchMedia('(min-width: 1180px)').matches;
  $('inboxPanel').hidden = true;
  document.body.classList.add('panel-open');
  const a = AGENTS[row.provider] || {name: row.provider, color: 'var(--muted)'};
  $('pSwatch').style.background = a.color;
  $('pTitle').textContent = a.name;
  $('msg').placeholder = 'Message ' + a.name + '…';
  const canType = !local && !!row.tmux && data.role === 'operator';
  $('composer').hidden = !canType;
  $('readonly').hidden = canType;
  $('readonly').textContent = local
    ? "Sessions on this Mac run in Terminal or an editor, so Idlebeat shows them without typing into them. Continue elsewhere starts a new Terminal session."
    : 'This session runs in ' + (row.where || 'a terminal') + ", so Idlebeat can't type into it. Use Continue elsewhere to carry on in a new tmux session.";
  $('tabScreen').hidden = !canType;
  if (!canType && cur.tab === 'screen') cur.tab = 'chat';
  if (!same) $('chat').replaceChildren(el('p', 'chat-empty', 'Loading…'));
  for (const x of rowEls.values()) x.row.classList.remove('current');
  rowEls.get(pid)?.row.classList.add('current');
  updatePanelHead();
  showTab(cur.tab);
  loadConvo(true);
  clearInterval(cur.timer);
  cur.timer = setInterval(() => { if (!document.hidden) loadConvo(); }, 3000);
}

function closePanel() {
  clearInterval(cur.timer); clearInterval(cur.screenTimer);
  cur.pid = 0; cur.convo = null; cur.key = ''; cur.pending = [];
  $('panel').hidden = true; $('scrim').hidden = true;
  if ($('inboxPanel').hidden) document.body.classList.remove('panel-open');
  for (const x of rowEls.values()) x.row.classList.remove('current');
}

function updatePanelHead() {
  const row = rowByPid(cur.pid);
  if (!row) return;
  $('pSub').textContent = tilde(row.cwd) + ' · ' + (row.tmux ? 'tmux ' + row.tmux : row.where || MODES[row.mode] || '');
  const on = busy(row), wait = needs(row);
  $('pState').classList.toggle('on', on);
  $('pState').classList.toggle('wait', wait);
  $('pState').lastChild.textContent = on ? 'Working' : wait ? 'Needs you' : 'Idle';
}

function showTab(tab) {
  cur.tab = tab;
  document.querySelectorAll('#panel .tabs button').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tab === tab)));
  $('chat').hidden = tab !== 'chat'; $('screenTab').hidden = tab !== 'screen'; $('subs').hidden = tab !== 'subs';
  clearInterval(cur.screenTimer);
  if (tab === 'screen') { loadScreen(); cur.screenTimer = setInterval(() => { if (!document.hidden) loadScreen(); }, 1500); }
  if (tab === 'subs') renderSubs();
  if (tab === 'chat') $('pBody').scrollTop = $('pBody').scrollHeight;
}

async function loadConvo(first) {
  const row = rowByPid(cur.pid), pid = cur.pid;
  if (!row) { if (cur.pid && data) { $('chat').append(el('div', 'msg note', 'This session has ended.')); clearInterval(cur.timer); } return; }
  try {
    const convo = await getConvo(row);
    if (pid !== cur.pid) return;
    cur.convo = convo;
    const last = convo.messages?.[convo.messages.length - 1];
    const key = convo.total + '|' + (last ? last.role + last.text.length : '') + '|' + (convo.subagents || []).map(s => s.id + s.status + s.size).join();
    // Drop optimistic bubbles once the transcript has them.
    const said = new Set((convo.messages || []).filter(m => m.role === 'user').slice(-8).map(m => m.text.trim()));
    const before = cur.pending.length;
    cur.pending = cur.pending.filter(t => !said.has(t.trim()));
    if (key === cur.key && before === cur.pending.length && !first) return;
    cur.key = key;
    const body = $('pBody'), stick = first || body.scrollHeight - body.scrollTop - body.clientHeight < 120;
    renderMessages($('chat'), convo, {pending: cur.pending});
    const subs = convo.subagents || [], running = subs.filter(s => s.status === 'running').length;
    $('subCount').textContent = subs.length ? (running ? running + '/' : '') + subs.length : '';
    $('tabSubs').hidden = !subs.length && row.provider !== 'claude';
    $('pLimit').hidden = !convo.limit;
    $('pLimitText').textContent = convo.limit ? (AGENTS[row.provider]?.name || 'The agent') + ' hit a limit: ' + convo.limit : '';
    $('pHandoff').hidden = false;
    if (cur.tab === 'subs') renderSubs();
    if (stick && cur.tab === 'chat') body.scrollTop = body.scrollHeight;
  } catch (e) {
    if (e.message !== 'signed-out' && first) $('chat').replaceChildren(el('p', 'chat-empty', errorText(e)));
  }
}

async function loadScreen() {
  const row = rowByPid(cur.pid);
  if (!row || local) return;
  try {
    const res = await request('screen?pid=' + row.pid);
    const pre = $('screen'), stick = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 60;
    if (pre.textContent !== res.text) { pre.textContent = res.text; if (stick) pre.scrollTop = pre.scrollHeight; }
  } catch (e) { if (e.message !== 'signed-out') $('screen').textContent = errorText(e); }
}

const KEYS = [['esc', 'Esc', 'Interrupt the agent'], ['enter', 'Enter'], ['up', '↑'], ['down', '↓'], ['tab', 'Tab'],
  ['shift-tab', '⇧Tab', 'Claude Code: switch mode'], ['1', '1'], ['2', '2'], ['3', '3'], ['y', 'y'], ['n', 'n'], ['ctrl-c', 'Ctrl-C', 'Cancel']];
$('keys').replaceChildren(...KEYS.map(([key, label, title]) => {
  const b = el('button', '', label); b.type = 'button'; if (title) b.title = title;
  b.onclick = async () => {
    try { await request('keys', {pid: cur.pid, key}); setTimeout(loadScreen, 250); }
    catch (e) { if (e.message !== 'signed-out') toast(errorText(e), {error: true}); }
  };
  return b;
}));

function subAge(s) { const t = s.last || s.at; return t ? ago(t * 1000).replace('just now', 'now') : ''; }
async function renderSubs() {
  const box = $('subs'), row = rowByPid(cur.pid), subs = cur.convo?.subagents || [];
  if (cur.sub) {
    const s = subs.find(x => x.id === cur.sub) || {id: cur.sub, description: 'Subagent', status: ''};
    if (box.dataset.view !== s.id) {
      box.dataset.view = s.id;
      const head = el('div', 'sub-head'), back = el('button', 'ghost small', '← All subagents');
      back.type = 'button'; back.onclick = () => { cur.sub = ''; cur.subKey = ''; renderSubs(); };
      const acts = el('div', 'sub-acts');
      head.append(back, el('h3', '', s.description), acts);
      box.replaceChildren(head, el('div', 'chat'));
    }
    const acts = box.querySelector('.sub-acts');
    acts.replaceChildren();
    if (s.status === 'running' && !local && row?.tmux && data.role === 'operator') {
      const stop = el('button', 'ghost small', 'Ask to stop');
      stop.type = 'button'; stop.title = 'Ask ' + (AGENTS[row.provider]?.name || 'the agent') + ' to stop this subagent';
      stop.onclick = () => send('Stop the background subagent "' + s.description + '" (id ' + s.id + ') now, and tell me what it had done so far.');
      acts.append(stop);
    }
    try {
      const convo = await getConvo(row, s.id);
      const last = convo.messages?.[convo.messages.length - 1];
      const key = convo.total + '|' + (last ? last.text.length : '');
      if (key !== cur.subKey) { cur.subKey = key; renderMessages(box.querySelector('.chat'), convo); }
    } catch (e) { if (e.message !== 'signed-out') box.querySelector('.chat').replaceChildren(el('p', 'chat-empty', errorText(e))); }
    return;
  }
  box.dataset.view = '';
  if (!subs.length) {
    box.replaceChildren(el('p', 'chat-empty', row?.provider === 'claude' ? 'No subagents in this session yet. They show up here when the agent starts one.' : 'Subagents are shown for Claude Code sessions.'));
    return;
  }
  box.replaceChildren(...[...subs].reverse().map(s => {
    const b = el('button', 'sub-card'); b.type = 'button';
    const st = el('span', 'st ' + s.status); st.append(el('span', 'pulse'), document.createTextNode(s.status === 'running' ? 'Running' : s.status === 'stalled' ? 'No word for 30 min' : 'Done'));
    b.append(st, el('b', '', s.description), el('span', 'muted-small', subAge(s)),
      el('small', '', [s.type, s.model, s.background ? 'background' : ''].filter(Boolean).join(' · ') + (s.prompt ? ' — ' + s.prompt.replace(/\s+/g, ' ') : '')));
    b.onclick = () => { cur.sub = s.id; cur.subKey = ''; renderSubs(); };
    return b;
  }));
}

/* sending */
async function send(text) {
  text = text.trim();
  if (!text) return;
  cur.pending.push(text);
  if (cur.convo) renderMessages($('chat'), cur.convo, {pending: cur.pending});
  showTab('chat');
  try {
    await request('send', {pid: cur.pid, text});
    setTimeout(() => loadConvo(), 900);
  } catch (e) {
    cur.pending = cur.pending.filter(t => t !== text);
    if (cur.convo) renderMessages($('chat'), cur.convo, {pending: cur.pending});
    if (e.message !== 'signed-out') toast(errorText(e), {error: true});
    $('msg').value = text;
  }
}
function growMsg() { const m = $('msg'); m.style.height = 'auto'; m.style.height = Math.min(m.scrollHeight + 2, innerHeight * .4) + 'px'; }
$('msg').oninput = growMsg;
$('msg').onkeydown = e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('composer').requestSubmit(); }
};
$('composer').onsubmit = e => { e.preventDefault(); const t = $('msg').value; $('msg').value = ''; growMsg(); send(t); };
$('askFile').onclick = () => {
  const blank = 'the file';
  const text = 'Send me ' + blank + ' with the Idlebeat send_file tool.';
  $('msg').value = text; growMsg(); $('msg').focus();
  $('msg').setSelectionRange(text.indexOf(blank), text.indexOf(blank) + blank.length);
};
document.querySelectorAll('#panel .tabs button').forEach(b => { b.onclick = () => { if (b.dataset.tab === 'subs') cur.sub = ''; showTab(b.dataset.tab); }; });
$('pClose').onclick = closePanel;
$('scrim').onclick = () => { closePanel(); closeInbox(); };

/* export and continue elsewhere */
function openLink(url) {
  const a = el('a'); a.href = url; a.download = ''; a.rel = 'noopener';
  document.body.append(a); a.click(); a.remove();
}
$('pExport').onclick = async () => {
  const row = rowByPid(cur.pid);
  if (!row) return;
  try {
    if (local) { const res = await bridge.exportConvo.postMessage({row}); toast('Saved to Downloads: ' + base(res)); }
    else { const res = await request('export?pid=' + row.pid); openLink(res.url); }
  } catch (e) { if (e.message !== 'signed-out') toast(errorText(e), {error: true}); }
};
function openHandoff() {
  const row = rowByPid(cur.pid);
  if (!row) return;
  const tools = local ? Object.keys(AGENTS) : (data?.tools || Object.keys(AGENTS));
  const pick = $('hoPick');
  pick.querySelectorAll('.pick').forEach(n => n.remove());
  const limit = !!cur.convo?.limit;
  // Out of usage? Suggest another CLI first; otherwise the same one.
  const order = Object.keys(AGENTS).filter(k => tools.includes(k));
  const preferred = limit ? order.find(k => k !== row.provider) || row.provider : row.provider;
  for (const [k, a] of Object.entries(AGENTS)) {
    const lab = el('label', 'pick'); lab.style.setProperty('--c', a.color);
    const input = el('input'); input.type = 'radio'; input.name = 'hoAgent'; input.value = k;
    input.disabled = !tools.includes(k); input.checked = k === preferred;
    const sw = el('span', 'swatch'); sw.style.background = a.color;
    const text = el('span'); text.append(el('b', '', a.name), el('small', '', input.disabled ? 'Not installed' : k === row.provider ? 'Same CLI' : a.blurb));
    lab.append(input, sw, text);
    pick.append(lab);
  }
  $('hoHelp').textContent = 'Starts a new ' + (local ? 'Terminal' : 'tmux') + ' session in ' + tilde(row.cwd) + ' that picks up where this ' + (AGENTS[row.provider]?.name || '') + ' session is' + (limit ? ', which hit a usage limit.' : '.');
  $('hoNote').value = '';
  syncModes();
  $('handoff').showModal();
}
function syncModes() {
  const row = rowByPid(cur.pid), picked = $('hoPick').querySelector('input:checked')?.value;
  const fork = $('hoFork').querySelector('input');
  const forkable = !!row && picked === row.provider && ['claude', 'codex'].includes(picked) && !!cur.convo?.session;
  fork.disabled = !forkable;
  $('hoForkHelp').textContent = forkable ? (picked === 'claude' ? 'claude --resume --fork-session: a new session with everything so far.' : 'codex fork: a new session with everything so far.')
    : 'Only for Claude Code or Codex, continuing in the same CLI.';
  if (!forkable && fork.checked) $('hoModes').querySelector('input[value=handoff]').checked = true;
  if (forkable && !cur.convo?.limit) fork.checked = true;
  $('hoGo').disabled = !picked;
}
$('hoPick').onchange = syncModes;
$('pHandoff').onclick = openHandoff;
$('pLimitGo').onclick = openHandoff;
$('handoff').onclose = async () => {
  if ($('handoff').returnValue !== 'go') return;
  $('handoff').returnValue = '';
  const row = rowByPid(cur.pid), provider = $('hoPick').querySelector('input:checked')?.value;
  const mode = $('hoModes').querySelector('input:checked')?.value || 'handoff', note = $('hoNote').value.trim();
  if (!row || !provider) return;
  try {
    if (local) {
      await bridge.handoff.postMessage({row, provider, mode, note});
      toast(AGENTS[provider].name + ' opened in Terminal with this conversation');
    } else {
      const res = await request('handoff', {pid: row.pid, provider, mode, note});
      toast(AGENTS[provider].name + ' started in tmux ' + res.name, {action: {label: 'Open', run: () => openByTmux(res.name)}});
      followTmux = res.name;
    }
    setTimeout(refresh, 700);
  } catch (e) { if (e.message !== 'signed-out') toast(errorText(e), {error: true}); }
};
let followTmux = '';
function openByTmux(name) { const r = data?.sessions.find(x => x.tmux === name); if (r) openPanel(r.pid); else followTmux = name; }

/* ---------- files and notes from agents ---------- */
let inboxNewest = null;
function updateInbox() {
  const box = data?.inbox;
  const show = !local && data?.role === 'operator';
  $('inboxBtn').hidden = !show;
  if (!show || !box) return;
  $('inboxBadge').hidden = !box.unseen;
  $('inboxBadge').textContent = box.unseen > 9 ? '9+' : String(box.unseen);
  const newest = box.newest;
  if (newest && inboxNewest !== null && newest.id !== inboxNewest && $('inboxPanel').hidden) {
    const who = newest.sender ? newest.sender + ': ' : '';
    toast(newest.kind === 'file' ? who + 'sent ' + newest.name : who + newest.note.slice(0, 80), {action: {label: 'Open', run: openInbox}});
  }
  inboxNewest = newest ? newest.id : '';
  if (!$('inboxPanel').hidden && newest && !$('inboxList').querySelector('[data-id="' + newest.id + '"]')) loadInbox();
}
function size(n) { return n < 1000 ? n + ' B' : n < 1e6 ? (n / 1e3).toFixed(1) + ' KB' : n < 1e9 ? (n / 1e6).toFixed(1) + ' MB' : (n / 1e9).toFixed(2) + ' GB'; }
async function loadInbox() {
  const list = $('inboxList');
  try {
    const res = await request('inbox');
    if (!res.items.length) {
      const box = el('div', 'howto-box');
      box.append(el('b', '', 'Nothing here yet.'), el('p', '', 'Agents send files and notes here with Idlebeat’s MCP tools send_file and send_note. Set it up once on the server:'),
        el('code', '', 'python3 ~/.local/share/idlebeat/server/manager.py mcp-setup'),
        el('p', '', 'Then ask any session, for example “send me the report with Idlebeat”, or use Request a file in a session.'));
      list.replaceChildren(box);
    } else list.replaceChildren(...res.items.map(itemCard));
    if (res.items.some(i => !i.seen)) { request('inbox/seen', {}).catch(() => {}); $('inboxBadge').hidden = true; if (data?.inbox) data.inbox.unseen = 0; }
  } catch (e) { if (e.message !== 'signed-out') list.replaceChildren(el('p', 'chat-empty', errorText(e))); }
}
function itemCard(i) {
  const card = el('div', 'item' + (i.seen ? '' : ' new')); card.dataset.id = i.id;
  const thumb = el('div', 'thumb'), body = el('div');
  const image = i.kind === 'file' && /^image\/(png|jpeg|gif|webp)$/.test(i.mime);
  if (image) { const img = el('img'); img.src = i.url + '?inline=1'; img.alt = ''; img.loading = 'lazy'; thumb.append(img); }
  else thumb.textContent = i.kind === 'note' ? '✉' : (i.name.split('.').pop() || 'file').slice(0, 4);
  const when = ago(i.created * 1000), from = i.sender ? 'from ' + i.sender : '';
  if (i.kind === 'file') {
    body.append(el('b', '', i.name));
    if (i.note) body.append(el('p', '', i.note));
    body.append(el('small', '', [size(i.size), tilde(i.source), from, when].filter(Boolean).join(' · ')));
  } else {
    body.append(el('p', '', i.note), el('small', '', [from, when].filter(Boolean).join(' · ')));
  }
  const acts = el('div', 'it-acts');
  if (i.kind === 'file') {
    const dl = el('button', 'small primary', 'Download'); dl.type = 'button'; dl.onclick = () => openLink(i.url); acts.append(dl);
    if (/^(text\/plain|application\/pdf)$/.test(i.mime) || image) {
      const view = el('button', 'small ghost', 'Open'); view.type = 'button';
      view.onclick = () => { const w = window.open(i.url + '?inline=1', '_blank', 'noopener'); if (!w) openLink(i.url); };
      acts.append(view);
    }
  }
  const del = el('button', 'small ghost', 'Delete'); del.type = 'button';
  del.onclick = async () => { try { await request('inbox/delete', {id: i.id}); card.remove(); } catch (e) { if (e.message !== 'signed-out') toast(errorText(e), {error: true}); } };
  acts.append(del);
  body.append(acts);
  card.append(thumb, body);
  return card;
}
function openInbox() {
  closePanel();
  $('inboxPanel').hidden = false; $('scrim').hidden = matchMedia('(min-width: 1180px)').matches;
  document.body.classList.add('panel-open');
  $('inboxList').replaceChildren(el('p', 'chat-empty', 'Loading…'));
  loadInbox();
}
function closeInbox() { $('inboxPanel').hidden = true; if ($('panel').hidden) { $('scrim').hidden = true; document.body.classList.remove('panel-open'); } }
$('inboxBtn').onclick = () => $('inboxPanel').hidden ? openInbox() : closeInbox();
$('iClose').onclick = closeInbox;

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
    if (picked) launch(picked.value, $('folder').value.trim() || '~/Desktop', $('firstPrompt').value.trim());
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
  if (e.key === 'Escape' && (!$('panel').hidden || !$('inboxPanel').hidden) && document.activeElement !== $('filter')) {
    if (document.activeElement === $('msg') && $('msg').value) return;
    closePanel(); closeInbox(); return;
  }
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
