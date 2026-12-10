'use strict';
/* Earlier sessions: every conversation the agents have kept on this computer. */
const past = {agent: '', query: '', oneShot: false, items: [], total: 0, counts: {}, hidden: 0, more: false, ask: 0, at: 0, error: ''};

function forgetPast() {
  Object.assign(past, {agent: '', query: '', items: [], total: 0, counts: {}, hidden: 0, more: false, at: 0, error: ''});
  past.ask++;
  view = 'now';
  $('pastQuery').value = '';
}
function openPast() {
  if (Date.now() - past.at > 5000) loadPast();
  else renderPast();
}

async function loadPast(more) {
  const ask = ++past.ask, offset = more ? past.items.length : 0;
  const q = new URLSearchParams({offset, limit: 40});
  if (past.agent) q.set('agent', past.agent);
  if (past.query) q.set('q', past.query);
  if (past.oneShot) q.set('one_shot', '1');
  $('pastRows').classList.toggle('loading', !more);
  try {
    const out = await request('history?' + q);
    if (ask !== past.ask) return;
    const items = more ? past.items.concat(out.items.filter(i => !past.items.some(p => p.key === i.key))) : out.items;
    Object.assign(past, {items, total: out.total, counts: out.counts, hidden: out.hidden, more: out.more, at: Date.now(), error: ''});
  } catch (e) {
    if (ask !== past.ask || e.message === 'signed-out') return;
    past.error = /unknown endpoint/i.test(e.message) ? 'Update Idlebeat on ' + sameHost() + ' to see its earlier sessions.' : errorText(e);
  }
  $('pastRows').classList.remove('loading');
  renderPast();
}

function renderPastHead() {
  const n = Object.values(past.counts).reduce((a, b) => a + b, 0);
  set($('total'), String(n));
  set($('totalWord'), n === 1 ? 'earlier session' : 'earlier sessions');
  set($('sub'), 'Open one to read it, or to carry on in any agent.');
  const shown = agents().filter(a => past.counts[a.id] || a.id === past.agent);
  chipRow($('pastChips'), [['', 'All', n], ...shown.map(a => [a.id, a.short, past.counts[a.id] || 0, a.color])], past.agent,
    id => { past.agent = past.agent === id ? '' : id; loadPast(); });
}

function dayOf(t) {
  const d = new Date(t * 1000), today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Math.ceil((today - d) / 86400000);
  if (days <= 0) return 'Today';
  if (days === 1) return 'Yesterday';
  if (days < 7) return d.toLocaleDateString([], {weekday: 'long'});
  return d.toLocaleDateString([], {month: 'long', year: 'numeric'});
}
function pastRow(s) {
  const row = el('article', 'past'), a = agent(s.provider), words = el('div', 'past-words'), side = el('div', 'past-side'), gauge = meter();
  const head = el('b', '', s.title || s.prompt || a.name + ' session');
  const line = el('span', '', [a.name, modelWords(s), base(s.cwd)].filter(Boolean).join(' · '));
  words.append(head, line);
  if (s.prompt && s.prompt !== s.title) words.append(el('small', '', s.prompt));
  setMeter(gauge, s.context);
  if (s.pid) side.append(el('span', 'tag subn', 'Running'));
  else if (s.one_shot) side.append(el('span', 'tag', 'one-shot'));
  side.append(gauge, el('time', '', Date.now() / 1000 - s.updated < 86400 ? ago(s.updated * 1000)
    : new Date(s.updated * 1000).toLocaleDateString([], {day: 'numeric', month: 'short'})));
  row.append(swatch(a.color), words, side);
  row.tabIndex = 0;
  row.title = tilde(s.cwd);
  row.dataset.key = s.key;
  row.classList.toggle('current', cur.key === s.key);
  row.onclick = () => openPanel(s.pid && rowByPid(s.pid) ? {pid: s.pid} : {key: s.key, item: s});
  row.onkeydown = e => { if (e.key === 'Enter') row.onclick(); };
  return row;
}
function renderPast() {
  if (view !== 'past') return;
  renderPastHead();
  const box = $('pastRows');
  box.replaceChildren();
  let day = '', card = null;
  for (const s of past.items) {
    if (dayOf(s.updated) !== day) {
      day = dayOf(s.updated);
      const group = el('section', 'group'), head = el('div', 'group-head');
      card = el('div', 'card');
      head.append(el('h2', '', day));
      group.append(head, card);
      box.append(group);
    }
    card.append(pastRow(s));
  }
  if (!past.items.length) {
    const none = el('div', 'empty');
    none.append(el('h3', '', past.error ? 'No answer' : past.query || past.agent ? 'No matches' : 'Nothing here yet'),
      el('p', '', past.error || (past.query || past.agent ? 'No earlier session matches.' : 'Sessions show up here once an agent has said something.')));
    box.append(none);
  }
  $('pastMore').hidden = !past.more;
  set($('pastMore'), 'Show more (' + (past.total - past.items.length) + ' left)');
  $('oneShotRow').hidden = !past.hidden && !past.oneShot;
  set($('oneShotWords'), past.oneShot ? 'One-shot runs shown' : 'Show ' + plural(past.hidden, 'one-shot run', 'one-shot runs'));
}

let pastTimer;
$('pastQuery').oninput = () => {
  clearTimeout(pastTimer);
  pastTimer = setTimeout(() => { past.query = $('pastQuery').value.trim(); loadPast(); }, 220);
};
$('pastMore').onclick = () => loadPast(true);
$('oneShot').onchange = () => { past.oneShot = $('oneShot').checked; loadPast(); };
$('views').onclick = e => { const b = e.target.closest('button'); if (b) setView(b.dataset.view); };
