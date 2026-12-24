'use strict';
/* The sessions running now: asking the server for them, and the list. */
const MODES = {interactive: 'Interactive', headless: 'One-shot run', ide: 'Editor session'};
const HOLD = 20000;          // stay "Working" this long after the last busy sample, so the state doesn't flicker

let loading = false, lastOk = 0, offline = false, firstPaint = true, layoutKey = '';
let view = 'now';            // 'crew' (see crew.js) or 'past' (history.js)
let agentFilter = localStorage.getItem('am.filter') || 'all';
let grouping = localStorage.getItem('am.group') || 'folder';
const rowEls = new Map();
const busySeen = new Map();  // pid -> last time it was over the CPU threshold

/* Some CLIs say what they are doing (busy, idle, or waiting for you); the others are judged by CPU. */
function needs(r) { return !!r.status && r.status !== 'busy' && r.status !== 'idle'; }
function busy(r) {
  if (r.status === 'busy') return true;
  if (r.status === 'idle' || needs(r)) return false;
  const t = busySeen.get(r.pid); return !!t && Date.now() - t < HOLD;
}
function rowByPid(pid) { return data?.sessions.find(r => r.pid === pid); }

/* ---------- asking ---------- */
function disconnect(message) {
  epoch++;
  token = '';
  sessionStorage.removeItem('account');
  localStorage.removeItem('account');
  bridge?.account?.postMessage('').catch(() => {});
  data = catalog = null; offline = false; firstPaint = true; layoutKey = '';
  rowEls.clear();
  closeSides();
  forgetPast();
  forgetCrew();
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
  if (!data) $('dot').className = 'dot wait';
  try {
    const result = await request('sessions');
    if (current !== epoch) return;
    data = result;
    lastOk = Date.now(); offline = false;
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
    offline = true;
    if (!data) {
      if (local) { $('login').hidden = true; $('board').hidden = false; toast(errorText(e), {error: true}); }
      else { $('login').hidden = false; $('loginError').textContent = errorText(e) + ' Retrying…'; }
    } else {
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
  $('board').hidden = $('conn').hidden = $('me').hidden = false;
  $('logout').hidden = $('identity').hidden = local;
  $('banner').hidden = true;
  set($('hostname'), local ? 'This Mac' : data.host);
  set($('identity'), data.account + ' · ' + (data.role === 'operator' ? 'operator' : 'view only'));
  set($('where'), local ? 'This Mac · ' + data.host : data.host);
  document.title = (data.sessions.length ? data.sessions.length + ' running · ' : '') + (local ? 'This Mac' : data.host) + ' · Idlebeat';
  $('start').hidden = $('views').hidden = $('agentsBtn').hidden = !operator();
  if (!operator()) view = 'now';
  $('nowView').hidden = view !== 'now';
  $('pastView').hidden = view !== 'past';
  $('crewView').hidden = view !== 'crew';
  set($('nowCount'), String(data.sessions.length));
  for (const b of $('views').children) b.setAttribute('aria-selected', String(b.dataset.view === view));
  render();
  if (view === 'past') renderPastHead();
  if (view === 'crew') { renderCrewHead(); loadCrew(); }
  updateJobs();
  updateInbox();
  panelTick();
  followed();
}

function tick() {
  if (!data && !offline) return;
  $('dot').className = 'dot' + (offline ? ' off' : '');
  set($('updated'), offline ? 'offline' : 'updated ' + ago(lastOk));
}

/* ---------- the list ---------- */
function visible() {
  const q = $('filter').value.trim().toLowerCase();
  return data.sessions.filter(r => (agentFilter === 'all' || r.provider === agentFilter) &&
    (!q || [r.pid, r.cwd, tilde(r.cwd), r.provider, agent(r.provider).name, r.title, r.prompt, r.model_name, r.tmux, r.terminal, r.where, MODES[r.mode],
      r.sandboxed ? 'sandboxed' : ''].join(' ').toLowerCase().includes(q)));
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

/* Filter chips for the agents: used by both views. items: [id, label, count, color] */
function chipRow(box, items, on, pick) {
  const key = items.map(i => i[0]).join();
  if (box.dataset.key !== key) {
    box.dataset.key = key;
    box.replaceChildren(...items.map(([, label, , color]) => {
      const b = button('chip');
      if (color) b.append(swatch(color));
      b.append(el('span', 'label', label), el('span', 'n'));
      return b;
    }));
  }
  items.forEach(([id, , n], i) => {
    const b = box.children[i];
    b.onclick = () => pick(id);
    b.setAttribute('aria-pressed', String(on === id));
    b.classList.toggle('zero', i > 0 && !n);
    set(b.querySelector('.n'), String(n));
  });
}
function renderChips() {
  const counts = {};
  for (const r of data.sessions) counts[r.provider] = (counts[r.provider] || 0) + 1;
  const shown = agents().filter(a => a.installed || counts[a.id]);
  if (agentFilter !== 'all' && !shown.some(a => a.id === agentFilter)) agentFilter = 'all';
  chipRow($('chips'), [['all', 'All', data.sessions.length], ...shown.map(a => [a.id, a.short, counts[a.id] || 0, a.color])], agentFilter,
    id => { agentFilter = agentFilter === id ? 'all' : id; localStorage.setItem('am.filter', agentFilter); render(); });
}

function newRow(pid) {
  const row = el('article', 'row');
  const who = el('div', 'agent'), words = el('div', 'who'), sw = el('span', 'swatch'), name = el('b'), model = el('span', 'model'), tags = el('span', 'tags');
  words.append(name, model, tags);
  who.append(sw, words);
  const state = el('div', 'state'), bars = el('span', 'bars'), stateText = el('span'), pct = el('span', 'pct');
  bars.append(el('i'), el('i'), el('i'));
  state.append(bars, stateText, pct);
  const place = el('div', 'place'), where = el('b'), detail = el('span');
  place.append(where, detail);
  const ctx = el('div', 'ctx'), gauge = meter(), used = el('small');
  ctx.append(gauge, used);
  const nums = el('div', 'nums'), age = el('div', 'num'), mem = el('div', 'num');
  age.append(el('span'), el('small', '', 'running')); mem.append(el('span'), el('small', '', 'memory'));
  nums.append(ctx, age, mem);
  const acts = el('div', 'acts'), said = el('div', 'said'), title = el('b'), prompt = el('span');
  said.append(title, prompt);
  row.append(who, state, place, nums, acts, said);
  row.onclick = e => { if (!e.target.closest('button') && operator()) openPanel({pid}); };
  row.onkeydown = e => { if (e.key === 'Enter' && e.target === row && operator()) openPanel({pid}); };
  return {row, sw, name, model, tags, state, stateText, pct, where, detail, gauge, used, age: age.firstChild, mem: mem.firstChild, acts, title, prompt, fresh: true};
}
function tagsFor(r) {
  const out = [];
  const tag = (cls, text, title) => { const t = el('span', 'tag ' + cls, text); t.title = title || ''; out.push(t); };
  if (r.sandboxed) tag('jail', 'Sandboxed', 'Runs inside agent-jail: it only sees the folders granted to it');
  if (r.mode === 'headless') tag('', 'one-shot');
  if (r.subagents) tag('subn', plural(r.subagents, 'subagent', 'subagents'), 'Subagents running in this session');
  return out;
}
function actsFor(r) {
  const out = [];
  if (local && r.cwd) out.push(button('', 'Open folder', () => bridge.reveal.postMessage(r.cwd), 'Show this folder in Finder'));
  if (r.tmux) out.push(button('', 'Attach', () => copy('tmux attach -t ' + r.tmux, 'the attach command'), 'Copy the command that opens this session on ' + sameHost()));
  else if (r.cwd && !local) out.push(button('', 'Copy path', () => copy(r.cwd, 'the folder path'), r.cwd));
  if (r.managed && operator()) out.push(button('stop', 'Stop', () => askStop(r), 'End this session'));
  if (operator()) out.push(button('', 'Open', () => openPanel({pid: r.pid}), 'Chat, terminal, model, context and hand-over'));
  return out;
}
function setState(box, text, r) {
  const on = busy(r), wait = needs(r);
  box.classList.toggle('on', on);
  box.classList.toggle('wait', wait);
  set(text, on ? 'Working' : wait ? 'Needs you' : 'Idle');
}

function rowFor(r) {
  let x = rowEls.get(r.pid);
  if (!x) rowEls.set(r.pid, x = newRow(r.pid));
  const a = agent(r.provider);
  x.sw.style.background = a.color;
  set(x.name, a.name);
  set(x.model, modelWords(r));
  const tagKey = [r.sandboxed, r.mode, r.subagents].join();
  if (x.tagKey !== tagKey) { x.tagKey = tagKey; x.tags.replaceChildren(...tagsFor(r)); }
  x.row.classList.toggle('openable', operator());
  x.row.tabIndex = operator() ? 0 : -1;
  x.row.classList.toggle('current', cur.pid === r.pid);
  x.row.title = tilde(r.cwd) || 'Folder unavailable';
  set(x.title, r.title || '');
  set(x.prompt, r.prompt || '');
  x.prompt.title = r.prompt || '';
  setState(x.state, x.stateText, r);
  set(x.pct, r.cpu >= 0.5 ? Math.round(r.cpu) + '%' : '');
  x.state.title = 'CPU of the agent and its child processes: ' + (r.cpu ?? 0) + '%';
  set(x.where, r.tmux ? 'tmux · ' + r.tmux : r.where || (r.terminal ? 'Terminal' : 'Background process'));
  set(x.detail, [MODES[r.mode] || '', r.terminal ? r.terminal.replace('/dev/', '') : '', 'PID ' + r.pid].filter(Boolean).join(' · '));
  setMeter(x.gauge, r.context);
  set(x.used, r.context?.used ? (r.context.window ? tokens(r.context.used) + ' of ' + tokens(r.context.window) : 'context') : '');
  set(x.age, duration(r.age));
  set(x.mem, bytes(r.rss));
  const actKey = [r.tmux, r.managed, data.role, r.cwd].join('|');   // rebuilt only when what they do changes
  if (x.actKey !== actKey) { x.actKey = actKey; x.acts.replaceChildren(...actsFor(r)); }
  return x;
}

function heroNow() {
  const all = data.sessions, sub = $('sub');
  const working = all.filter(busy).length, waiting = all.filter(needs).length;
  countTo(all.length);
  set($('totalWord'), all.length === 1 ? 'agent running' : 'agents running');
  sub.replaceChildren();
  if (!all.length) { sub.textContent = 'Nothing is running on ' + sameHost() + ' right now.'; return; }
  const folders = ' in ' + plural(new Set(all.map(r => r.cwd)).size, 'folder', 'folders') + '.';
  if (!working && !waiting) { sub.textContent = (all.length === 1 ? 'Idle' : 'All idle') + ' right now,' + folders; return; }
  sub.append(el('b', '', working + ' working'), ' right now, ');
  if (waiting) sub.append(el('span', 'needs', waiting + ' need' + (waiting === 1 ? 's' : '') + ' you'), ', ');
  sub.append((all.length - working - waiting) + ' idle,' + folders);
}

function grouped(rows) {
  const groups = new Map();
  for (const r of rows) {
    const key = grouping === 'folder' ? r.cwd || '' : '';
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(r);
  }
  for (const items of groups.values()) items.sort((a, b) => a.age - b.age || a.pid - b.pid);
  // stable order (no jumping on every refresh): most sessions first, then name
  return [...groups].sort((a, b) => b[1].length - a[1].length || base(a[0]).localeCompare(base(b[0])) || a[0].localeCompare(b[0]));
}

function render() {
  if (!data) return;
  if (view === 'now') heroNow();
  renderChips();
  const rows = visible(), live = new Set(data.sessions.map(r => r.pid));
  for (const pid of [...rowEls.keys()]) if (!live.has(pid)) rowEls.delete(pid);
  const groups = grouped(rows).map(([folder, items]) => [folder, items.map(rowFor), items]);
  const key = grouping + '|' + groups.map(([folder, , items]) => folder + ':' + items.map(r => r.pid).join()).join('|');
  if (key !== layoutKey) {
    layoutKey = key;
    let i = 0;
    $('rows').replaceChildren(...groups.map(([folder, items]) => {
      const group = el('section', 'group'), card = el('div', 'card');
      if (grouping === 'folder') {
        const head = el('div', 'group-head');
        head.append(el('h2', '', base(folder)), el('span', 'path', tilde(folder)), el('span', 'n', plural(items.length, 'session', 'sessions')));
        group.append(head);
      }
      for (const x of items) {
        if (x.fresh) enter(x.row, i);
        x.fresh = false; i++;
        card.append(x.row);
      }
      group.append(card);
      return group;
    }));
  }
  firstPaint = false;
  renderEmpty(rows.length);
}
function enter(row, i) {
  if (!motion) return;
  row.classList.add('enter');
  row.style.setProperty('--i', String(Math.min(i, 12)));
  // WebKit pauses animations in windows that aren't on screen: never leave a row invisible waiting for one.
  setTimeout(() => row.classList.remove('enter'), 900);
}
function renderEmpty(shown) {
  const box = $('empty');
  box.hidden = shown > 0;
  const kind = shown ? '' : data.sessions.length ? 'filter' : 'none';
  if (!kind || box.dataset.kind === kind) return;
  box.dataset.kind = kind;
  box.replaceChildren();
  if (kind === 'filter') {
    box.append(el('h3', '', 'No matches'), el('p', '', 'No session matches this search or filter.'),
      button('ghost', 'Clear filters', () => { $('filter').value = ''; agentFilter = 'all'; localStorage.setItem('am.filter', 'all'); render(); }));
    return;
  }
  const names = installed().map(a => a.name);
  box.append(el('div', 'zz', 'z z z'), el('h3', '', 'No agents running'),
    el('p', '', (names.length ? list(names) + ' sessions' : 'Agent sessions') + ' on ' + sameHost() + ' show up here as soon as they start.'));
  if (operator()) {
    const both = el('div', 'empty-acts');
    both.append(button('primary', 'Start a session', openLaunch), button('ghost', 'Earlier sessions', () => setView('past')));
    box.append(both);
  }
}

function setView(to) {
  view = to;
  if (!data) return;
  show();
  if (to === 'past') openPast();
  if (to === 'crew') renderCrew();
  scrollTo({top: 0});
}

/* ---------- asking first ---------- */
let confirmed = null;
const showConfirm = dialog('confirm', () => confirmed());
function ask(title, text, yes, no, run) {
  $('confirmTitle').textContent = title;
  $('confirmText').textContent = text;
  $('confirmYes').textContent = yes;
  $('confirmNo').textContent = no;
  confirmed = run;
  showConfirm();
}
function askStop(r) {
  const text = 'This ends ' + agent(r.provider).name + ' in tmux session ' + r.tmux + ' (' + tilde(r.cwd) + '). You can open its conversation again later under Earlier.';
  ask('Stop this session?', text, 'Stop session', 'Keep running', async () => {
    await request('stop', {name: r.tmux});
    toast('Stopped ' + r.tmux);
    refresh();
  });
}
