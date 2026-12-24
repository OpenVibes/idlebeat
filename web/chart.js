'use strict';
/* The hierarchy as a chart: every agent is the mark of the company behind its model, with its team below it. Tapping one shows the rest. */
const SLOT = 116, TIGHT = 94, DROP = 56, SMALL = .84;   // room for one agent, at least; room for the lines; how small a wide team may get before it scrolls
const faces = new Map();                      // node id -> its icon
let crewLook = localStorage.getItem('am.crew') === 'list' ? 'list' : 'chart', chartKey = '';

function forgetChart() { faces.clear(); chartKey = ''; }

/* Whose model it runs: by the model's name, else by the CLI. */
const CLI_MARK = {claude: 'claude', codex: 'openai', gemini: 'gemini', agy: 'gemini', opencode: 'opencode'};
function makerOf(n) { return MARKS[Object.keys(MARKS).find(k => n.model && MARKS[k].models.test(n.model)) || CLI_MARK[n.agent]] || null; }
function markOf(n) {
  const mark = makerOf(n), tile = el('span', 'mark'), a = agent(n.agent);
  tile.style.background = mark ? mark.tile : a.color;
  tile.style.color = mark ? mark.ink : 'var(--accent-ink)';
  if (mark) tile.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill-rule="evenodd" d="' + mark.d + '"/></svg>';
  else tile.textContent = (a.name || '?').slice(0, 1).toUpperCase();   // an agent added by hand
  tile.dataset.mark = mark ? mark.name : a.name;
  return tile;
}

/* ---------- one agent ---------- */
function rankOf(n) { return n.kind === 'subagent' ? 'r-sub' : childrenOf(n.id).some(k => k.kind === 'session') ? (n.boss ? 'r-lead' : 'r-top') : ''; }
function newFace(id) {
  const face = button('face'), icon = el('span', 'disc'), name = el('b'), word = el('span', 'word'), cup = glass();
  icon.append(el('span', 'mark'), cup);
  face.append(icon, name, word);
  face.onclick = () => openNode(id);
  return {face, icon, name, word, cup};
}
function faceFor(n) {
  let x = faces.get(n.id);
  if (!x) faces.set(n.id, x = newFace(n.id));
  const a = agent(n.agent), d = deviceOf(n), mark = markOf(n), old = x.icon.firstChild;
  if (old.dataset.mark !== mark.dataset.mark) old.replaceWith(mark);
  const kind = [...x.face.classList].filter(c => c === 'new');
  x.face.className = ['face', rankOf(n), n.state, dry(n) ? 'dry' : '', crewOpen === n.id ? 'current' : '', ...kind].filter(Boolean).join(' ');
  set(x.name, titleOf(n));
  set(x.word, stateWords(n));
  x.cup.hidden = n.kind === 'subagent' || !n.limit || OVER.includes(n.state);
  pour(x.cup, n.limit, a.color);
  const about = [[roleOf(n), a.name, n.model, n.effort].filter(Boolean).join(' · '), [d?.name, n.where].filter(Boolean).join(' · '),
    n.kind === 'subagent' ? '' : accountWords(n), n.limit ? Math.round(n.limit.left) + '% of its limit left' : ''].filter(Boolean);
  x.face.title = [titleOf(n), ...about].join('\n');
  x.face.setAttribute('aria-label', [titleOf(n), stateWords(n), ...about].join(', '));
  return x.face;
}
function moreFace(n, shown) {
  const face = button('face more', '', () => { shown.show(); renderCrew(); }, shown.words), icon = el('span', 'disc');
  icon.append(el('span', 'mark', '+' + shown.more));
  face.append(icon, el('b', '', folded.has(n.id) ? 'Folded' : 'Finished'));
  face.setAttribute('aria-label', 'Show ' + shown.words);
  return face;
}

/* ---------- a team ---------- */
/* Everyone gets a slot, and a boss stands above the middle of the team. */
function slotsOf(n) { const s = shownBelow(n); return Math.max(1, s.kids.reduce((sum, k) => sum + slotsOf(k), s.more ? 1 : 0)); }
function place(n, left, depth, out, slot) {
  const shown = shownBelow(n), me = {id: n.id, node: n, face: faceFor(n), depth}, from = left;
  out.push(me);
  const kids = [];
  for (const k of shown.kids) { const kid = place(k, left, depth + 1, out, slot); kids.push(kid); left += kid.width; }
  if (shown.more) {
    const more = {id: n.id + '+', face: moreFace(n, shown), depth: depth + 1, x: left + slot / 2, width: slot, boss: me};
    out.push(more); kids.push(more); left += slot;
  }
  for (const k of kids) k.boss = me;
  me.width = Math.max(slot, left - from);
  me.x = kids.length ? (kids[0].x + kids[kids.length - 1].x) / 2 : from + slot / 2;
  return me;
}
function drawTeam(n, box, first) {
  const room = $('teams').clientWidth, slot = Math.max(TIGHT, Math.min(SLOT, room / slotsOf(n)));
  const all = [], top = place(n, 0, 0, all, slot), chart = box.querySelector('.chart');
  chart.style.setProperty('--slot', slot + 'px');
  chart.style.width = top.width + 'px';
  chart.append(...all.filter(p => p.face.parentNode !== chart).map(p => p.face));
  for (const old of [...chart.querySelectorAll('.face')]) if (!all.some(p => p.face === old)) old.remove();
  // How far down each row starts depends on the longest name in the row above.
  const tall = [];
  for (const p of all) { p.high = p.face.offsetHeight; tall[p.depth] = Math.max(tall[p.depth] || 0, p.high); }
  const rows = tall.map((_, i) => tall.slice(0, i).reduce((sum, h) => sum + h + DROP, 6));
  const high = rows[rows.length - 1] + tall[tall.length - 1];
  for (const p of all) {
    p.y = rows[p.depth];
    const was = p.face.style.transform, to = 'translate(' + (p.x - slot / 2) + 'px, ' + p.y + 'px)';
    if (was === to) continue;
    p.face.style.transform = to;
    if (was && motion && !document.hidden) p.face.animate([{transform: was}, {transform: to}], {duration: 450, easing: 'cubic-bezier(.2, .8, .2, 1)'});   // the team changed
  }
  const wires = chart.querySelector('.wires');
  wires.setAttribute('viewBox', '0 0 ' + top.width + ' ' + high);
  wires.style.width = top.width + 'px'; wires.style.height = high + 'px';
  wires.innerHTML = all.filter(p => p.boss).map(p => {
    const line = 'M' + p.boss.x + ' ' + (p.boss.y + p.boss.high + 5) + 'L' + p.x + ' ' + (p.y - 9), state = p.node?.state || '';
    return '<path class="' + state + '" d="' + line + '"/>' + (state === 'working' ? '<path class="flow" pathLength="100" d="' + line + '"/>' : '');
  }).join('');
  // Wide teams close up, then get smaller, down to a size that can still be read. After that they scroll, starting at the boss.
  const scale = Math.min(1, Math.max(SMALL, room / top.width));
  chart.style.transform = scale < 1 ? 'scale(' + scale + ')' : '';
  chart.parentNode.style.width = top.width * scale + 'px';
  chart.parentNode.style.height = high * scale + 6 + 'px';
  box.classList.toggle('wide', top.width * scale > room + 1);
  if (first) box.scrollLeft = top.x * scale - room / 2;
}
function newTeam(id) {
  const box = el('section', 'team chart-box'), size = el('div', 'chart-size'), chart = el('div', 'chart');
  box.dataset.id = id;
  chart.innerHTML = '<svg class="wires" aria-hidden="true"></svg>';
  size.append(chart); box.append(size);
  return box;
}
function renderChart(teams) {
  const box = $('teams'), together = teams.filter(n => childrenOf(n.id).length), alone = teams.filter(n => !childrenOf(n.id).length);
  const known = new Set(faces.keys()), fresh = !chartKey;
  for (const id of [...faces.keys()]) if (!nodeById(id)) faces.delete(id);
  const key = JSON.stringify([together.map(n => n.id), !!alone.length]);
  if (key !== chartKey) {
    const old = new Map([...box.querySelectorAll('.chart-box')].map(b => [b.dataset.id, b]));
    chartKey = key;
    const loners = el('section', 'alone');
    loners.append(el('h2', '', 'Working alone'), el('div', 'loners'));
    box.replaceChildren(...together.map(n => old.get(n.id) || newTeam(n.id)), ...(alone.length ? [loners] : []));
    crewKey = '';
  }
  for (const n of together) {
    const team = box.querySelector('.chart-box[data-id="' + CSS.escape(n.id) + '"]');
    drawTeam(n, team, !team.dataset.drawn);
    team.dataset.drawn = '1';
  }
  if (alone.length) {
    const row = box.querySelector('.loners'), list = alone.map(n => { const f = faceFor(n); f.style.transform = ''; return f; });
    if (list.length !== row.children.length || list.some((f, i) => row.children[i] !== f)) row.replaceChildren(...list);
  }
  if (motion && !fresh) for (const [id, x] of faces) if (!known.has(id)) x.face.classList.add('new');
}
function setLook(to) {
  crewLook = to;
  localStorage.setItem('am.crew', to);
  for (const b of $('crewLook').children) b.setAttribute('aria-pressed', b.dataset.look === to);
  crewKey = chartKey = '';
  $('teams').replaceChildren();
  renderCrew();
}
$('crewLook').onclick = e => { const b = e.target.closest('button'); if (b && b.dataset.look !== crewLook) setLook(b.dataset.look); };
for (const b of $('crewLook').children) b.setAttribute('aria-pressed', b.dataset.look === crewLook);
let roomWas = 0;
new ResizeObserver(() => {
  const room = $('teams').clientWidth;
  if (room && room !== roomWas && crew && view === 'crew' && crewLook === 'chart') renderCrew();
  roomWas = room;
}).observe($('teams'));
