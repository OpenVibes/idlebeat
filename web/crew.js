'use strict';
/* The hierarchy: who started whom, on every computer that reports here, and how much of each one's limit is left. */
const STATES = {working: 'Working', waiting: 'Needs you', idle: 'Idle', starting: 'Starting', done: 'Done', ended: 'Ended', failed: 'Failed', down: 'Down', offline: 'Offline'};
const OVER = ['done', 'ended', 'failed', 'down'];
const FOLDED = 8;            // finished helpers of one agent that are shown before the rest is folded away

let crew = null, crewAt = 0, crewOpen = '', crewKey = '', crewError = '', crewBusy = false;
const cardEls = new Map();   // node id -> its card
const unfolded = new Set(), folded = new Set();

function forgetCrew() {
  crew = null; crewKey = crewOpen = crewError = ''; crewAt = 0;
  cardEls.clear(); unfolded.clear(); folded.clear(); forgetChart();
  $('teams').replaceChildren(); $('computers').replaceChildren();
}
async function loadCrew() {
  if (crewBusy) return;
  crewBusy = true;
  const current = epoch;
  try {
    const found = await request('crew');
    if (current !== epoch) return;
    crew = found; crewError = ''; crewAt = Date.now();
  } catch (e) {
    if (current !== epoch || e.message === 'signed-out') return;
    crewError = e.message === 'Unknown endpoint' ? 'This server runs an older Idlebeat. Update it to see the hierarchy.' : errorText(e);
  } finally { crewBusy = false; }
  if (view === 'crew') renderCrew();
}

/* ---------- reading the tree ---------- */
const nodeById = id => crew?.nodes.find(n => n.id === id);
const childrenOf = id => crew.nodes.filter(n => n.boss === id);
const deviceOf = n => crew.devices.find(d => d.id === n.device);
function below(n) { return childrenOf(n.id).flatMap(c => [c, ...below(c)]); }
/* Subagents live inside a session, so they don't make it a manager. */
function roleOf(n) {
  if (n.role) return n.role;
  if (n.kind === 'subagent') return 'Subagent';
  const leads = childrenOf(n.id).some(c => c.kind !== 'subagent');
  return leads ? (n.boss ? 'Lead' : 'Manager') : n.boss ? 'Worker' : '';
}
function titleOf(n) { return n.name || n.task || agent(n.agent).name; }
/* Out of its limit: it won't get further until the limit resets. */
function dry(n) { return !!n.limit && !n.limit.old && n.limit.left <= 0.5 && !OVER.includes(n.state) && n.state !== 'working'; }
function stateWords(n) { return dry(n) ? 'Out of limit' : n.kept && n.state === 'offline' ? 'No word' : STATES[n.state] || n.state; }
function until(at) {
  const m = Math.max(1, Math.round((at * 1000 - Date.now()) / 60000));
  return m < 60 ? 'in ' + m + ' min' : m < 1440 ? 'at ' + new Date(at * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}) : 'in ' + plural(Math.round(m / 1440), 'day', 'days');
}

/* ---------- a limit, as a glass ---------- */
const GLASS = 'M2.2 1.5h13.6l-1.7 19a1.6 1.6 0 0 1-1.6 1.5H5.5a1.6 1.6 0 0 1-1.6-1.5z';
let glassIds = 0;
function glass() {
  const id = 'gl' + ++glassIds, box = el('span', 'glass');
  box.innerHTML = '<svg viewBox="0 0 18 24" aria-hidden="true"><clipPath id="' + id + '"><path d="' + GLASS + '"/></clipPath><g clip-path="url(#' + id + ')"><rect class="juice" x="0" y="0" width="18" height="24"/></g><path class="rim" d="' + GLASS + '"/></svg>';
  return box;
}
function pour(box, limit, color) {
  const left = limit ? limit.left : 0;
  box.style.setProperty('--c', color);
  // The glass is 20.5 high from its rim; a drop stays visible until nothing is left.
  box.querySelector('.juice').style.transform = 'translateY(' + (1.5 + 20.5 * (1 - (left <= 0.5 ? 0 : Math.max(left, 6)) / 100)) + 'px)';
  box.classList.toggle('unknown', !limit);
  box.classList.toggle('out', !!limit && left <= 0.5);
  box.classList.toggle('low', !!limit && left > 0.5 && left < 20);
  box.classList.toggle('old', !!limit?.old);
}
const SOURCES = limit => limit.source === 'juice' ? 'From Juice' : limit.source === 'agent' ? 'Told by the agent' : 'From the CLI’s own files';
function limitTitle(limit) {
  if (!limit) return 'Nobody has told Idlebeat this account’s limit';
  return limit.windows.map(w => w.title + ': ' + Math.round(w.left) + '% left' + (w.resets_at ? ', resets ' + until(w.resets_at) : '')).join('\n') +
    '\n' + SOURCES(limit) + ', ' + (limit.at ? ago(limit.at * 1000) : 'some time ago');
}

/* ---------- computers ---------- */
const OS = {mac: 'M3 3.5h10v6.5H3zM1.5 12.5h13', linux: 'M3 2.5h10v5H3zM3 8.5h10v5H3zM5 5h.01M5 11h.01'};
function osIcon(os) {
  const s = el('span', 'os');
  s.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="' + (OS[os] || OS.linux) + '"/></svg>';
  return s;
}
function computerCard(d) {
  const card = el('section', 'computer' + (d.online ? '' : ' away')), head = el('header'), shelf = el('div', 'shelf');
  const here = crew.nodes.filter(n => n.device === d.id && n.kind === 'session' && !OVER.includes(n.state));
  head.append(osIcon(d.os), el('b', '', d.name), el('span', '', d.online ? plural(here.length, 'agent', 'agents') : 'last seen ' + ago(d.seen * 1000)));
  for (const g of d.glasses) {
    const a = agent(g.agent), box = el('div', 'pot'), cup = glass(), words = el('div');
    pour(cup, g.windows.length ? g : null, a.color);
    words.append(el('b', '', g.windows.length ? Math.round(g.left) + '%' : '?'), el('span', '', a.short + (g.plan ? ' · ' + g.plan : '')));
    box.append(cup, words);
    box.title = [a.name, g.account, limitTitle(g.windows.length ? g : null)].filter(Boolean).join('\n');
    shelf.append(box);
  }
  if (!d.glasses.length) shelf.append(el('p', '', 'No limits known here yet'));
  card.append(head, shelf);
  return card;
}

/* ---------- agents ---------- */
function newCard(id) {
  const card = button('node'), top = el('span', 'n-top'), sw = el('span', 'swatch'), name = el('b'), state = el('span', 'state'), bars = el('span', 'bars'), word = el('span');
  const run = el('span', 'n-run'), role = el('span', 'tag'), model = el('span'), task = el('span', 'n-task');
  const foot = el('span', 'n-foot'), lines = el('span', 'n-lines'), place = el('span', 'n-place'), who = el('span', 'n-who'), cup = glass(), left = el('span', 'n-left');
  bars.append(el('i'), el('i'), el('i'));
  state.append(bars, word);
  top.append(sw, name, state);
  run.append(role, model);
  lines.append(place, who);
  foot.append(lines, left, cup);
  card.append(top, run, task, foot);
  card.onclick = () => openNode(id);
  return {card, sw, name, state, word, role, model, task, place, who, cup, left, foot};
}
function cardFor(n) {
  let x = cardEls.get(n.id);
  if (!x) cardEls.set(n.id, x = newCard(n.id));
  const a = agent(n.agent), d = deviceOf(n), sub = n.kind === 'subagent', role = roleOf(n);
  x.card.className = 'node ' + n.state + (dry(n) ? ' dry' : '') + (sub ? ' small' : '') + (crewOpen === n.id ? ' current' : '');
  x.sw.style.background = a.color;
  set(x.name, titleOf(n));
  crewState(x.state, x.word, n);
  set(x.role, role); x.role.hidden = !role || sub;
  set(x.model, [n.agent ? a.short : '', n.model, n.effort].filter(Boolean).join(' · ') || (n.kept ? 'Model not told' : 'Waiting for it to start'));
  const line = n.note || (n.task !== titleOf(n) ? n.task : '');
  set(x.task, line); x.task.hidden = !line || sub;
  x.foot.hidden = sub || !d;
  set(x.place, [d?.name, n.where].filter(Boolean).join(' · '));
  set(x.who, accountWords(n));
  pour(x.cup, n.limit, a.color);
  set(x.left, n.limit ? Math.round(n.limit.left) + '%' : '');
  x.cup.title = x.left.title = limitTitle(n.limit);
  x.card.title = '';
  return x.card;
}
function accountWords(n) {
  if (n.account.label) return n.account.label + (n.account.plan ? ' · ' + n.account.plan : '');
  return n.account.id ? 'Another account (' + n.account.id.slice(0, 4) + ')' : 'Account unknown';
}
function crewState(box, word, n) {
  box.classList.toggle('on', n.state === 'working');
  box.classList.toggle('wait', n.state === 'waiting' || dry(n));
  box.classList.toggle('bad', n.state === 'down' || n.state === 'failed');
  set(word, stateWords(n));
}

/* Who is drawn below an agent: whoever is at work first, and helpers that are finished get folded away when there are many. */
function shownBelow(n) {
  const kids = childrenOf(n.id);
  if (folded.has(n.id)) {
    const all = below(n), busyOnes = all.filter(k => k.state === 'working').length;
    return {kids: [], more: all.length, words: plural(all.length, 'agent', 'agents') + (busyOnes ? ', ' + busyOnes + ' working' : ''), show: () => folded.delete(n.id)};
  }
  const over = kids.filter(k => OVER.includes(k.state) && !childrenOf(k.id).length), hide = over.length > FOLDED && !unfolded.has(n.id) ? new Set(over.slice(0, over.length - 2)) : new Set();
  return {kids: kids.filter(k => !hide.has(k)), more: hide.size, words: hide.size + ' more, finished', show: () => unfolded.add(n.id)};
}
/* An agent and everyone below it. */
function branch(n, depth) {
  const box = el('div', 'branch ' + n.state), kids = childrenOf(n.id);
  box.dataset.id = n.id;
  box.append(cardFor(n));
  if (!kids.length) return box;
  const list = el('div', 'kids'), shown = shownBelow(n);
  for (const k of shown.kids) list.append(branch(k, depth + 1));
  if (shown.more) list.append(foldButton(shown.words, shown.show));
  box.append(list);
  return box;
}
function foldButton(text, run) {
  const row = el('div', 'branch fold');
  row.append(button('ghost small', text, () => { run(); crewKey = ''; renderCrew(); }));
  return row;
}

/* ---------- the view ---------- */
function renderCrewHead() {
  const sub = $('sub');
  if (!crew) { countTo(data.sessions.length); set($('totalWord'), data.sessions.length === 1 ? 'agent' : 'agents'); set(sub, 'Finding out who works for whom…'); return; }
  const now = crew.nodes.filter(n => !OVER.includes(n.state) && n.state !== 'offline'), count = s => now.filter(n => n.state === s && !dry(n)).length;
  const working = count('working'), waiting = count('waiting'), out = now.filter(dry).length, down = crew.nodes.filter(n => n.state === 'down' || n.state === 'failed').length;
  const on = crew.devices.filter(d => now.some(n => n.device === d.id)).length;
  countTo(working);
  set($('totalWord'), working === 1 ? 'agent working' : 'agents working');
  sub.replaceChildren(plural(now.length, 'agent', 'agents') + ' on ' + plural(on, 'computer', 'computers'));
  if (waiting) sub.append(', ', el('span', 'needs', waiting + ' need' + (waiting === 1 ? 's' : '') + ' you'));
  if (out) sub.append(', ', el('span', 'needs', out + ' out of limit'));
  if (down) sub.append(', ', el('span', 'bad-words', down + ' down'));
  sub.append('.');
}
function renderCrew() {
  if (!data) return;
  renderCrewHead();
  const teams = crew ? crew.nodes.filter(n => !n.boss) : [];
  set($('crewCount'), crew ? String(crew.nodes.filter(n => n.kind === 'session' && !OVER.includes(n.state)).length) : '');
  const empty = $('crewEmpty');
  empty.hidden = !!teams.length;
  if (!teams.length) empty.replaceChildren(el('h3', '', crewError ? 'No hierarchy yet' : crew ? 'No agents running' : 'Loading…'),
    el('p', '', crewError || (crew ? 'Start one, and everyone it hands work to shows up below it.' : '')));
  if (!crew) return;
  $('computers').replaceChildren(...crew.devices.map(computerCard));
  renderSource();
  for (const id of [...cardEls.keys()]) if (!nodeById(id)) cardEls.delete(id);
  $('teams').classList.toggle('charts', crewLook === 'chart');
  if (crewLook === 'chart') renderChart(teams);
  else renderList(teams);
  if (crewOpen && !$('crewPanel').hidden) nodeById(crewOpen) ? renderNode() : closeSides();
}
function renderList(teams) {
  // Built again only when somebody comes, goes or moves. Else the cards change where they are.
  const key = JSON.stringify([crew.nodes.map(n => [n.id, n.boss, OVER.includes(n.state)]), [...folded], [...unfolded]]);
  if (key !== crewKey) {
    const seen = new Set([...document.querySelectorAll('#teams .branch')].map(b => b.dataset.id)), first = !crewKey;
    crewKey = key;
    const together = teams.filter(n => childrenOf(n.id).length), alone = teams.filter(n => !childrenOf(n.id).length);
    const out = together.map(n => { const t = el('section', 'team'); t.append(branch(n, 0)); return t; });
    if (alone.length) {
      const box = el('section', 'alone'), grid = el('div', 'grid');
      grid.append(...alone.map(n => branch(n, 0)));
      box.append(el('h2', '', 'Working alone'), grid);
      out.push(box);
    }
    $('teams').replaceChildren(...out);
    if (motion) [...document.querySelectorAll('#teams .branch')].filter(b => !first && !seen.has(b.dataset.id)).forEach(b => b.classList.add('new'));
  } else for (const b of document.querySelectorAll('#teams .branch[data-id]')) {
    const n = nodeById(b.dataset.id);
    cardFor(n);
    for (const s of Object.keys(STATES)) b.classList.toggle(s, s === n.state);
  }
}
function renderSource() {
  const j = crew.juice, over = crew.nodes.some(n => OVER.includes(n.state) && n.kind === 'session'), acts = $('crewActs');
  set($('crewSource'), j.connected ? (j.error ? j.error + '. Showing the last limits it sent.' : 'Limits from Juice.') : 'Limits are what each CLI last wrote down. Juice has live ones.');
  const key = [j.connected, over, local, bridge?.share && crew.devices.length].join();
  if (acts.dataset.key === key) return;
  acts.dataset.key = key;
  acts.replaceChildren(button('ghost small', j.connected ? 'Juice' : 'Connect Juice', openJuice));
  if (over) acts.prepend(button('ghost small', 'Clear finished', async () => {
    try { await request('crew/forget', {finished: true}); await loadCrew(); } catch (e) { failed(e); }
  }, 'Take everyone who is done, ended or down out of the tree'));
  if (!local && bridge?.share) acts.prepend(button('ghost small', 'This Mac', () => bridge.share.postMessage('ask').then(on => {
    toast(on ? 'This Mac shows up here in a moment' : 'This Mac isn’t shown here');
  }).catch(failed), 'Show what runs on this Mac in this hierarchy, or stop'));
}
const showJuice = dialog('juice', async go => {
  const off = go.value === 'off';
  const res = await request('crew/juice', {url: off ? '' : $('juiceUrl').value.trim(), key: off ? '' : $('juiceKey').value.trim()});
  $('juiceKey').value = '';
  toast(off ? 'Juice disconnected' : 'Connected to Juice: ' + (list(res.computers) || 'no computers report there yet'));
  loadCrew();
});
function openJuice() {
  $('juiceUrl').value = crew?.juice.url || '';
  $('juiceKey').value = '';
  $('juiceOff').hidden = !crew?.juice.connected;
  showJuice();
}

/* ---------- one agent ---------- */
function markCrew() {
  for (const [id, x] of cardEls) x.card.classList.toggle('current', id === crewOpen);
  for (const [id, x] of faces) x.face.classList.toggle('current', id === crewOpen);
}
function openNode(id) {
  if (!nodeById(id)) return;
  crewOpen = id;
  openSide('crewPanel');
  markCrew();
  $('crewAbout').dataset.key = '';
  renderNode();
}
function fact(name, value, extra) {
  const row = el('div', 'fact');
  row.append(el('span', '', name));
  const v = value instanceof Node ? value : el('b', '', value);
  row.append(v);
  if (extra) row.append(extra);
  return row;
}
function renderNode() {
  const n = nodeById(crewOpen), a = agent(n.agent), d = deviceOf(n), box = $('crewAbout');
  $('cMark').replaceChildren(markOf(n));
  set($('cTitle'), titleOf(n));
  set($('cSub'), [roleOf(n), d?.name].filter(Boolean).join(' · '));
  crewState($('cState'), $('cStateWords'), n);
  // Don't rebuild under somebody who is choosing or typing.
  const key = JSON.stringify([n, crew.nodes.length]);
  if (box.dataset.key === key || (box.dataset.key && box.contains(document.activeElement) && /^(SELECT|INPUT)$/.test(document.activeElement.tagName))) return;
  box.dataset.key = key;
  const words = el('div', 'about-words'), facts = el('div', 'facts'), out = [];
  if (n.task) words.append(el('p', '', n.task));
  if (n.note) words.append(el('p', 'note-line', n.note));
  if (words.children.length) out.push(words);
  facts.append(fact('Agent', [a.name, n.model, n.effort].filter(Boolean).join(' · ')));
  if (d) facts.append(fact('Computer', d.name + (d.online ? '' : ', offline')), fact('App', [n.where || (n.kept ? 'Not told' : 'Background process'), n.tmux].filter(Boolean).join(' · ')));
  if (n.cwd) facts.append(fact('Folder', n.local ? tilde(n.cwd) : n.cwd));
  if (d) facts.append(fact('Account', accountWords(n), n.account.id && !n.account.label ? nameAccount(n) : null));
  facts.append(fact(n.ended ? 'Ended' : 'Started', n.ended ? ago(n.ended * 1000) : duration(Math.max(0, Math.round(Date.now() / 1000 - n.started))) + ' ago'));
  if (n.kept && !n.ended) facts.append(fact('Last word', ago(n.heard * 1000)));
  if (n.kind === 'session') facts.append(fact('Reports to', bossPick(n)));
  const team = below(n);
  if (team.length) facts.append(fact('Team', plural(team.length, 'agent', 'agents') + ', ' + team.filter(k => k.state === 'working').length + ' working'));
  out.push(facts);
  if (d) out.push(limitBlock(n, a));
  box.replaceChildren(...out);
  nodeActions(n);
}
function limitBlock(n, a) {
  const box = el('div', 'limits');
  box.append(el('h3', '', 'Usage limit'));
  if (!n.limit) {
    box.append(el('p', '', n.account.id && !n.account.label ? 'This session runs on another account than the one the CLI is signed in with, so its limit isn’t known. Give the account its e-mail above, and Idlebeat uses that account’s limit from any computer that reports it.'
      : crew.juice.connected ? 'Juice doesn’t report this account.' : 'Not known yet. ' + a.name + ' writes it down when it is used, or connect Juice for live limits.'));
    return box;
  }
  for (const w of n.limit.windows) {
    const row = el('div', 'window'), bar = el('span', 'level'), fill = el('i');
    fill.style.width = Math.max(w.left, w.left > 0.5 ? 2 : 0) + '%';
    fill.style.background = w.left < 20 ? 'var(--danger)' : a.color;
    bar.append(fill);
    row.append(el('span', '', w.title), bar, el('b', '', Math.round(w.left) + '% left'), el('small', '', w.resets_at ? 'resets ' + until(w.resets_at) : ''));
    box.append(row);
  }
  box.append(el('small', '', SOURCES(n.limit) + ', ' + (n.limit.at ? ago(n.limit.at * 1000) : 'some time ago')));
  return box;
}
function nameAccount(n) {
  const form = el('form', 'name-account'), input = el('input');
  input.placeholder = 'Its e-mail'; input.setAttribute('aria-label', 'The e-mail of this account'); input.maxLength = 120; input.autocomplete = 'off';
  const save = el('button', 'small ghost', 'Save');
  form.append(input, save);
  form.onsubmit = async e => {
    e.preventDefault();
    if (!input.value.trim()) return;
    try { await request('crew/account', {id: n.account.id, label: input.value.trim()}); input.blur(); $('crewAbout').dataset.key = ''; loadCrew(); } catch (x) { failed(x); }
  };
  return form;
}
function bossPick(n) {
  const pick = el('select'), team = new Set([n.id, ...below(n).map(k => k.id)]);
  pick.setAttribute('aria-label', 'Reports to');
  pick.append(option('', 'Nobody'), ...crew.nodes.filter(k => k.kind === 'session' && !team.has(k.id)).map(k => option(k.id, titleOf(k) + ' · ' + (deviceOf(k)?.name || ''))));
  pick.value = n.boss;
  pick.onchange = async () => {
    try { await request('crew/move', {ref: n.id, boss: pick.value}); pick.blur(); await loadCrew(); } catch (e) { pick.value = n.boss; failed(e); }
  };
  return pick;
}
function nodeActions(n) {
  const acts = [], row = n.local && n.pid ? rowByPid(n.pid) : null, kids = childrenOf(n.id).length;
  if (kids) acts.push(button('ghost', folded.has(n.id) ? 'Unfold team' : 'Fold team', () => { folded.has(n.id) ? folded.delete(n.id) : folded.add(n.id); renderCrew(); nodeActions(n); }));
  if ((OVER.includes(n.state) || n.kept) && n.kind === 'session') acts.push(button('ghost', 'Remove', async () => {
    try { await request('crew/forget', {ref: n.id}); closeSides(); loadCrew(); } catch (e) { failed(e); }
  }, n.kept && !n.ended ? 'Take it out of the tree. This doesn’t stop the agent' : 'Take it out of the tree'));
  if (row?.managed) acts.push(button('ghost', 'Stop', () => askStop(row)));
  if (row) acts.push(button('primary', 'Open conversation', () => {
    openPanel({pid: n.pid});
    if (n.kind === 'subagent') { cur.sub = n.sub; showTab('subs'); }
  }));
  $('cActions').hidden = !acts.length;
  $('cActions').replaceChildren(...acts);
}
$('cClose').onclick = closeSides;
