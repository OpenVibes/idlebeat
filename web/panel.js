'use strict';
/* One session, running or earlier: its conversation, terminal and subagents, and what can be done with it.
   cur is {pid} for a running session, {key, item} for one from the history. */
const cur = {pid: 0, key: '', item: null, tab: 'chat', convo: null, mark: '', sub: '', subMark: '', timer: 0, screenTimer: 0, pending: []};
const isOpen = () => !!(cur.pid || cur.key);
const ref = () => cur.pid ? {pid: cur.pid} : {key: cur.key};
const refQuery = () => cur.pid ? 'pid=' + cur.pid : 'key=' + encodeURIComponent(cur.key);
/* What is known about the open session, whichever kind it is. */
function about() {
  const row = cur.pid ? rowByPid(cur.pid) : null, c = cur.convo || {}, s = row || cur.item || c;
  const now = cur.pid ? s : {...s, ...(c.provider ? {model: c.model, model_name: c.model_name, effort: c.effort, context: c.context} : {})};
  return {row, provider: s.provider || c.provider || '', cwd: s.cwd || c.cwd || '', title: s.title || c.title || '', model: now.model || '',
    model_name: now.model_name || '', effort: now.effort || '', context: now.context, item: cur.item};
}

/* ---------- text ---------- */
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
      let p = null, items = null;
      for (const line of para.split('\n')) {
        if (!line.trim()) continue;
        if (item.test(line)) {
          const ordered = /^\s*\d/.test(line);
          if (!items || (items.tagName === 'OL') !== ordered) { items = el(ordered ? 'ol' : 'ul'); out.append(items); }
          const li = el('li'); inline(line.replace(item, ''), li); items.append(li); p = null;
        } else if (/^#{1,4}\s/.test(line)) {
          const h = el('div', 'h'); inline(line.replace(/^#+\s*/, ''), h); out.append(h); p = items = null;
        } else {
          if (!p) { p = el('p'); out.append(p); } else p.append(el('br'));
          inline(line, p); items = null;
        }
      }
    }
  });
  return out;
}

function noteOf(m) {
  const cls = 'msg note' + (m.kind === 'limit' ? ' limit-note' : m.kind === 'error' ? ' error' : '');
  if (!m.summary) return el('div', cls, m.text);
  const box = el('details', 'msg summary'), text = el('div', 'reply');
  text.append(md(m.summary));
  box.append(el('summary', '', m.text), text);
  return box;
}
function renderMessages(box, convo, pending = []) {
  box.replaceChildren();
  const msgs = convo.messages || [], a = agent(convo.provider);
  if (convo.partial && !a.custom && !msgs.some(m => m.role === 'agent')) {
    box.append(el('p', 'partial', 'Only your prompts are shown: ' + a.name + ' hasn’t saved its side of this session.'));
  }
  if (a.custom && msgs.some(m => m.role === 'screen')) box.append(el('p', 'partial', 'Idlebeat can’t read ' + a.name + '’s own files, so this is what its terminal showed.'));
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
      if (m.at) b.append(el('time', '', (m.queued ? 'sent while busy · ' : '') + clock(m.at)));
      box.append(b);
    } else if (m.role === 'agent') {
      const b = el('div', 'msg reply'); b.append(md(m.text)); box.append(b);
    } else if (m.role === 'screen') box.append(el('pre', 'msg screen-msg', m.text));
    else box.append(noteOf(m));
  }
  for (const text of pending) box.append(el('div', 'msg user pending', text));
  if (!msgs.length && !pending.length && !convo.partial) box.append(el('p', 'chat-empty', convo.source === '' ? 'Idlebeat found no conversation for this session yet.' : 'Nothing said yet.'));
}

/* ---------- opening and closing ---------- */
const SIDES = ['panel', 'inboxPanel', 'agentsPanel', 'crewPanel'];
function openSide(panel) {
  if (panel !== 'crewPanel') { crewOpen = ''; markCrew(); }
  for (const id of SIDES) $(id).hidden = id !== panel;
  if (panel !== 'panel') leavePanel();
  $('scrim').hidden = false;   // only drawn where the panel covers the list
  document.body.classList.add('panel-open');
}
function closeSides() {
  leavePanel();
  for (const id of [...SIDES, 'scrim']) $(id).hidden = true;
  crewOpen = '';
  markCrew();
  document.body.classList.remove('panel-open');
}
const sideOpen = () => SIDES.some(id => !$(id).hidden);
function leavePanel() {
  clearInterval(cur.timer); clearInterval(cur.screenTimer);
  Object.assign(cur, {pid: 0, key: '', item: null, convo: null, mark: '', pending: []});
  markOpen();
}
function markOpen() {
  for (const [pid, x] of rowEls) x.row.classList.toggle('current', cur.pid === pid);
  for (const row of document.querySelectorAll('#pastRows .past')) row.classList.toggle('current', !!cur.key && row.dataset.key === cur.key);
}

function openPanel({pid = 0, key = '', item = null}) {
  if (!operator() || (pid && !rowByPid(pid))) return;
  const same = pid ? cur.pid === pid : cur.key === key;
  if (!same) Object.assign(cur, {pid, key, item, convo: null, mark: '', sub: '', subMark: '', pending: [], tab: 'chat'});
  openSide('panel');
  markOpen();
  if (!same) { $('chat').replaceChildren(el('p', 'chat-empty', 'Loading…')); $('pLimit').hidden = true; $('subCount').textContent = ''; $('msg').value = ''; growMsg(); }
  renderPanel();
  showTab(cur.tab);
  loadConvo(true);
  clearInterval(cur.timer);
  cur.timer = setInterval(() => { if (!document.hidden) loadConvo(); }, cur.pid ? 3000 : 15000);
}

/* ---------- the frame around the conversation ---------- */
function renderPanel() {
  const s = about(), a = agent(s.provider), row = s.row;
  const canType = !local && !!row?.tmux;
  $('pSwatch').style.background = a.color;
  $('msg').placeholder = 'Message ' + a.name + '…';
  $('tabScreen').hidden = !canType;
  if (!canType && cur.tab === 'screen') showTab('chat');
  $('composer').hidden = !canType;
  $('pReopen').hidden = !!cur.pid || !s.item?.resume;
  $('pActions').hidden = !!cur.pid;
  $('pStop').hidden = !row?.managed;
  $('pOnward').hidden = !cur.pid;   // the buttons at the bottom say the same
  $('pState').firstElementChild.hidden = !cur.pid;
  $('readonly').hidden = canType || (!cur.pid && !s.item?.why);
  $('readonly').textContent = !cur.pid ? s.item?.why || ''
    : local ? 'Sessions on this Mac run in Terminal or an editor, so Idlebeat shows them without typing into them.'
    : 'This session runs in ' + (row?.where || 'a terminal') + ', so Idlebeat can’t type into it. Continue it in a new tmux session instead.';
  panelTick();
}
function panelTick() {
  if (!isOpen()) return;
  const s = about(), a = agent(s.provider), row = s.row;
  if (cur.pid && !row) return panelEnded();
  set($('pTitle'), s.title || a.name);
  set($('pSub'), [s.title ? a.name : '', tilde(s.cwd), row ? (row.tmux ? 'tmux ' + row.tmux : row.where || MODES[row.mode] || '') : ''].filter(Boolean).join(' · '));
  $('pState').hidden = !row && !cur.item;
  if (row) setState($('pState'), $('pStateWords'), row);
  else { $('pState').classList.remove('on', 'wait'); set($('pStateWords'), 'Ended ' + ago((cur.item?.updated || 0) * 1000)); }
  set($('pModelWords'), modelWords(s) || 'Model');
  $('pModel').disabled = !!row && !installed().length;
  setMeter($('pMeter'), s.context);
  set($('pContextWords'), contextWords(s.context) || 'Context');
}
/* The open session has just ended: keep showing it, as an earlier one. */
function panelEnded() {
  const c = cur.convo, pid = cur.pid;
  if (!c?.key) { cur.pid = 0; clearInterval(cur.timer); $('composer').hidden = true; $('chat').append(el('div', 'msg note', 'This session has ended.')); return; }
  const a = agent(c.provider);
  openPanel({key: c.key, item: {key: c.key, provider: c.provider, session: c.session, cwd: c.cwd, title: c.title, updated: Date.now() / 1000,
    model: c.model, model_name: c.model_name, effort: c.effort, context: c.context, resume: !!a.resume, fork: !!a.fork, why: '', was: pid}});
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

/* ---------- the conversation ---------- */
async function loadConvo(first) {
  if (!isOpen()) return;
  const asked = refQuery();
  try {
    const convo = await request('conversation?' + asked);
    if (!isOpen() || asked !== refQuery()) return;
    cur.convo = convo;
    if (cur.key && convo.pid && rowByPid(convo.pid)) return openPanel({pid: convo.pid});   // it was reopened
    panelTick();
    const msgs = convo.messages || [], last = msgs[msgs.length - 1], subs = convo.subagents || [];
    const mark = [convo.total, last ? last.role + last.text.length : '', subs.map(s => s.id + s.status + s.size).join()].join('|');
    // Drop optimistic bubbles once the transcript has them.
    const said = new Set(msgs.filter(m => m.role === 'user').slice(-8).map(m => m.text.trim())), before = cur.pending.length;
    cur.pending = cur.pending.filter(t => !said.has(t.trim()));
    if (mark === cur.mark && before === cur.pending.length && !first) return;
    cur.mark = mark;
    const body = $('pBody'), stick = first || body.scrollHeight - body.scrollTop - body.clientHeight < 120;
    renderMessages($('chat'), convo, cur.pending);
    const running = subs.filter(s => s.status === 'running').length;
    $('subCount').textContent = subs.length ? (running ? running + '/' : '') + subs.length : '';
    $('tabSubs').hidden = !subs.length;
    if (!subs.length && cur.tab === 'subs') showTab('chat');
    $('pLimit').hidden = !convo.limit;
    $('pLimitText').textContent = convo.limit ? agent(convo.provider).name + ' hit a limit: ' + convo.limit : '';
    if (cur.tab === 'subs') renderSubs();
    if (stick && cur.tab === 'chat') body.scrollTop = body.scrollHeight;
  } catch (e) {
    if (e.message === 'signed-out' || asked !== refQuery()) return;
    if (first) $('chat').replaceChildren(el('p', 'chat-empty', errorText(e)));
  }
}

async function loadScreen() {
  if (!cur.pid || local) return;
  try {
    const res = await request('screen?' + refQuery()), pre = $('screen');
    const stick = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 60;
    if (pre.textContent !== res.text) { pre.textContent = res.text; if (stick) pre.scrollTop = pre.scrollHeight; }
  } catch (e) { if (e.message !== 'signed-out') $('screen').textContent = errorText(e); }
}
const KEYS = [['esc', 'Esc', 'Interrupt the agent'], ['enter', 'Enter'], ['up', '↑'], ['down', '↓'], ['tab', 'Tab'],
  ['shift-tab', '⇧Tab', 'Claude Code: switch mode'], ['1', '1'], ['2', '2'], ['3', '3'], ['y', 'y'], ['n', 'n'], ['ctrl-c', 'Ctrl-C', 'Cancel']];
$('keys').replaceChildren(...KEYS.map(([key, label, title]) => button('', label, async () => {
  try { await request('keys', {pid: cur.pid, key}); setTimeout(loadScreen, 250); } catch (e) { failed(e); }
}, title)));

/* ---------- subagents ---------- */
async function renderSubs() {
  const box = $('subs'), subs = cur.convo?.subagents || [], row = about().row;
  if (!cur.sub) {
    box.dataset.view = '';
    if (!subs.length) box.replaceChildren(el('p', 'chat-empty', 'No subagents in this session yet. They show up here when the agent starts one.'));
    else box.replaceChildren(...[...subs].reverse().map(subCard));
    return;
  }
  const s = subs.find(x => x.id === cur.sub) || {id: cur.sub, description: 'Subagent', status: ''};
  if (box.dataset.view !== s.id) {
    box.dataset.view = s.id;
    const head = el('div', 'sub-head');
    head.append(button('ghost small', '← All subagents', () => { cur.sub = ''; cur.subMark = ''; renderSubs(); }), el('h3', '', s.description), el('div', 'sub-acts'));
    box.replaceChildren(head, el('div', 'chat'));
  }
  const acts = box.querySelector('.sub-acts');
  acts.replaceChildren();
  if (s.status === 'running' && !local && row?.tmux) {
    acts.append(button('ghost small', 'Ask to stop',
      () => send('Stop the background subagent "' + s.description + '" (id ' + s.id + ') now, and tell me what it had done so far.'),
      'Ask ' + agent(row.provider).name + ' to stop this subagent'));
  }
  try {
    const convo = await request('conversation?' + refQuery() + '&subagent=' + encodeURIComponent(s.id));
    const last = convo.messages?.[convo.messages.length - 1], mark = convo.total + '|' + (last ? last.text.length : '');
    if (mark !== cur.subMark) { cur.subMark = mark; renderMessages(box.querySelector('.chat'), convo); }
  } catch (e) { if (e.message !== 'signed-out') box.querySelector('.chat')?.replaceChildren(el('p', 'chat-empty', errorText(e))); }
}
function subCard(s) {
  const b = button('sub-card', '', () => { cur.sub = s.id; cur.subMark = ''; renderSubs(); }), st = el('span', 'st ' + s.status), t = s.last || s.at;
  st.append(el('span', 'pulse'), s.status === 'running' ? 'Running' : s.status === 'stalled' ? 'No word for 30 min' : 'Done');
  b.append(st, el('b', '', s.description), el('span', 'muted-small', t ? ago(t * 1000).replace('just now', 'now') : ''),
    el('small', '', [s.type, s.model, s.background ? 'background' : ''].filter(Boolean).join(' · ') + (s.prompt ? ' — ' + s.prompt.replace(/\s+/g, ' ') : '')));
  return b;
}

/* ---------- sending ---------- */
async function send(text) {
  text = text.trim();
  if (!text) return;
  const to = cur.pid;
  cur.pending.push(text);
  if (cur.convo) renderMessages($('chat'), cur.convo, cur.pending);
  showTab('chat');
  try {
    await request('send', {pid: to, text});
    setTimeout(() => loadConvo(), 900);
  } catch (e) {
    failed(e);
    if (cur.pid !== to) return;
    cur.pending = cur.pending.filter(t => t !== text);
    if (cur.convo) renderMessages($('chat'), cur.convo, cur.pending);
    $('msg').value = text; growMsg();
  }
}
function growMsg() { const m = $('msg'); m.style.height = 'auto'; m.style.height = Math.min(m.scrollHeight + 2, innerHeight * .4) + 'px'; }
$('msg').oninput = growMsg;
$('msg').onkeydown = e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('composer').requestSubmit(); }
};
$('composer').onsubmit = e => { e.preventDefault(); const t = $('msg').value; $('msg').value = ''; growMsg(); send(t); };
$('askFile').onclick = () => {
  const blank = 'the file', text = 'Send me ' + blank + ' with the Idlebeat send_file tool.';
  $('msg').value = text; growMsg(); $('msg').focus();
  $('msg').setSelectionRange(text.indexOf(blank), text.indexOf(blank) + blank.length);
};
document.querySelectorAll('#panel .tabs button').forEach(b => { b.onclick = () => { if (b.dataset.tab === 'subs') cur.sub = ''; showTab(b.dataset.tab); }; });
$('pStop').onclick = () => { const row = about().row; if (row) askStop(row); };
$('pClose').onclick = closeSides;
$('scrim').onclick = closeSides;
$('pExport').onclick = async () => {
  try {
    const res = await request('export?' + refQuery());
    if (local) toast('Saved to Downloads: ' + base(res.path)); else openLink(res.url);
  } catch (e) { failed(e); }
};
