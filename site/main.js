'use strict';
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const fine = matchMedia('(hover: hover) and (pointer: fine)').matches;
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];

/* ---------- reveal on scroll, staggered ---------- */
const seen = new IntersectionObserver(entries => {
  let i = 0;
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    e.target.style.transitionDelay = (reduce ? 0 : Math.min(i++, 6) * 70) + 'ms';
    e.target.classList.add('in');
    seen.unobserve(e.target);
  }
}, {rootMargin: '0px 0px -8% 0px'});
$$('.reveal').forEach(el => seen.observe(el));

/* ---------- the animated word ---------- */
const WORDS = [['Claude Code', 'var(--claude)'], ['Codex', 'var(--codex)'], ['Gemini CLI', 'var(--gemini)'], ['Antigravity', 'var(--agy)'], ['OpenCode', 'var(--opencode)']];
const swap = $('#swap');
const GLYPHS = 'abcdefghijklmnopqrstuvwxyz<>/_-+*';
let wi = 0;
function scramble(to, color) {
  swap.style.color = color;
  if (reduce) { swap.textContent = to; return; }
  const from = swap.textContent, len = Math.max(from.length, to.length), start = performance.now(), dur = 520;
  const step = now => {
    const k = Math.min(1, (now - start) / dur);
    let out = '';
    for (let i = 0; i < len; i++) {
      const settle = (i / len) * .7 + .3;
      if (k >= settle) out += to[i] || '';
      else out += k > settle - .45 ? GLYPHS[(Math.random() * GLYPHS.length) | 0] : (from[i] || '');
    }
    swap.textContent = out;
    if (k < 1) requestAnimationFrame(step); else swap.textContent = to;
  };
  requestAnimationFrame(step);
}
swap.style.color = WORDS[0][1];
setInterval(() => { if (document.hidden) return; wi = (wi + 1) % WORDS.length; scramble(...WORDS[wi]); }, 2600);

/* ---------- hero background: a dot field that lights up around the pointer and drifts ---------- */
(function field() {
  const c = $('#field'), ctx = c.getContext('2d');
  let w, h, dpr, mx = -999, my = -999, t = 0, running = true;
  const resize = () => {
    dpr = Math.min(2, devicePixelRatio || 1);
    w = c.clientWidth; h = c.clientHeight;
    c.width = w * dpr; c.height = h * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (reduce) draw();
  };
  const draw = () => {
    ctx.clearRect(0, 0, w, h);
    // two slow glows
    const g1x = w * (.3 + .12 * Math.sin(t * .00025)), g1y = h * (.28 + .08 * Math.cos(t * .0003));
    const g2x = w * (.72 + .1 * Math.cos(t * .0002)), g2y = h * (.42 + .1 * Math.sin(t * .00027));
    for (const [x, y, r, col] of [[g1x, g1y, w * .38, 'rgba(198,243,107,0.10)'], [g2x, g2y, w * .32, 'rgba(122,168,255,0.07)']]) {
      const g = ctx.createRadialGradient(x, y, 0, x, y, r);
      g.addColorStop(0, col); g.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);
    }
    const gap = 28;
    for (let y = gap / 2; y < h; y += gap) {
      for (let x = gap / 2; x < w; x += gap) {
        const d = Math.hypot(x - mx, y - my);
        const near = Math.max(0, 1 - d / 220);
        const wave = .5 + .5 * Math.sin(x * .012 + y * .018 - t * .0012);
        const a = .07 + wave * .07 + near * .55;
        ctx.fillStyle = near > .05 ? `rgba(198,243,107,${a})` : `rgba(242,243,245,${a})`;
        ctx.fillRect(x, y, 1.4 + near * 1.6, 1.4 + near * 1.6);
      }
    }
  };
  const loop = now => { t = now; if (running) { draw(); requestAnimationFrame(loop); } };
  addEventListener('resize', resize);
  if (fine) c.parentElement.addEventListener('pointermove', e => { const r = c.getBoundingClientRect(); mx = e.clientX - r.left; my = e.clientY - r.top; });
  c.parentElement.addEventListener('pointerleave', () => { mx = my = -999; });
  resize();
  if (!reduce) {
    new IntersectionObserver(([e]) => { const was = running; running = e.isIntersecting; if (running && !was) requestAnimationFrame(loop); }).observe(c);
    requestAnimationFrame(loop);
  }
})();

/* ---------- the live mock dashboard ---------- */
(function mock() {
  const A = {claude: ['Claude Code', 'claude'], codex: ['Codex', 'codex'], gemini: ['Gemini CLI', 'gemini'], agy: ['agy', 'agy']};
  const rows = [
    {a: 'claude', on: true, where: 'tmux · claude-7c21e0', what: '~/projects/orbit-api', age: 11580},
    {a: 'codex', on: false, where: 'tmux · codex-19be44', what: '~/projects/orbit-api', age: 7520},
    {a: 'claude', on: false, where: 'VS Code', what: '~/projects/orbit-api', age: 2830},
    {a: 'gemini', on: true, where: 'Terminal', what: '~/projects/pixel-garden', age: 1510},
    {a: 'agy', on: false, where: 'tmux · agy-5d0a91', what: '~/projects/pixel-garden', age: 1090},
    {a: 'claude', on: true, where: 'SSH · one-shot', what: '~/notes', age: 95},
  ];
  const box = $('#mRows'), chips = $('#mChips'), count = $('#mCount'), sub = $('#mSub');
  const fmt = s => s < 60 ? s + 's' : s < 3600 ? Math.floor(s / 60) + 'm' : Math.floor(s / 3600) + 'h ' + String(Math.floor(s / 60) % 60).padStart(2, '0') + 'm';
  const els = rows.map(r => {
    const row = document.createElement('div');
    row.className = 'm-row';
    row.innerHTML = `<div class="m-agent"><i class="${A[r.a][1]}"></i>${A[r.a][0]}</div>
      <div class="m-state"><span class="bars"><i></i><i></i><i></i></span><span class="s"></span></div>
      <div class="m-place"><b>${r.where}</b><span>${r.what}</span></div><div class="m-age"></div>`;
    box.append(row);
    return row;
  });
  const paint = () => {
    rows.forEach((r, i) => {
      const st = els[i].querySelector('.m-state');
      st.classList.toggle('on', r.on);
      st.querySelector('.s').textContent = r.on ? 'Working' : 'Idle';
      els[i].querySelector('.m-age').textContent = fmt(r.age);
    });
    const on = rows.filter(r => r.on).length;
    sub.textContent = on + ' working right now, ' + (rows.length - on) + ' idle, in 3 folders';
    count.textContent = rows.length;
    const n = k => rows.filter(r => r.a === k).length;
    chips.innerHTML = `<span>All ${rows.length}</span>` + Object.keys(A).map(k => `<span><i class="${k}"></i>${A[k][0].split(' ')[0]} ${n(k)}</span>`).join('');
  };
  paint();
  if (reduce) return;
  setInterval(() => { if (!document.hidden) { rows.forEach(r => r.age++); paint(); } }, 1000);
  setInterval(() => {
    if (document.hidden) return;
    const i = (Math.random() * rows.length) | 0;
    rows[i].on = !rows[i].on;
    els[i].classList.add('flash');
    setTimeout(() => els[i].classList.remove('flash'), 500);
    paint();
  }, 1700);
})();

const MARKS = {
  claude: ['#d97757', '#fffaf5', 'M4.709 15.955l4.72 -2.647 .08 -.23 -.08 -.128H9.2l-.79 -.048 -2.698 -.073 -2.339 -.097 -2.266 -.122 -.571 -.121L0 11.784l.055 -.352 .48 -.321 .686 .06 1.52 .103 2.278 .158 1.652 .097 2.449 .255h.389l.055 -.157 -.134 -.098 -.103 -.097 -2.358 -1.596 -2.552 -1.688 -1.336 -.972 -.724 -.491 -.364 -.462 -.158 -1.008 .656 -.722 .881 .06 .225 .061 .893 .686 1.908 1.476 2.491 1.833 .365 .304 .145 -.103 .019 -.073 -.164 -.274 -1.355 -2.446 -1.446 -2.49 -.644 -1.032 -.17 -.619a2.97 2.97 0 0 1 -.104 -.729L6.283 .134 6.696 0l.996 .134 .42 .364 .62 1.414 1.002 2.229 1.555 3.03 .456 .898 .243 .832 .091 .255h.158V9.01l.128 -1.706 .237 -2.095 .23 -2.695 .08 -.76 .376 -.91 .747 -.492 .584 .28 .48 .685 -.067 .444 -.286 1.851 -.559 2.903 -.364 1.942h.212l.243 -.242 .985 -1.306 1.652 -2.064 .73 -.82 .85 -.904 .547 -.431h1.033l.76 1.129 -.34 1.166 -1.064 1.347 -.881 1.142 -1.264 1.7 -.79 1.36 .073 .11 .188 -.02 2.856 -.606 1.543 -.28 1.841 -.315 .833 .388 .091 .395 -.328 .807 -1.969 .486 -2.309 .462 -3.439 .813 -.042 .03 .049 .061 1.549 .146 .662 .036h1.622l3.02 .225 .79 .522 .474 .638 -.079 .485 -1.215 .62 -1.64 -.389 -3.829 -.91 -1.312 -.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33 .127 .578 -.322 .455 -.34 -.049 -2.205 -1.657 -.851 -.747 -1.926 -1.62h-.128v.17l.444 .649 2.345 3.521 .122 1.08 -.17 .353 -.608 .213 -.668 -.122 -1.374 -1.925 -1.415 -2.167 -1.143 -1.943 -.14 .08 -.674 7.254 -.316 .37 -.729 .28 -.607 -.461 -.322 -.747 .322 -1.476 .389 -1.924 .315 -1.53 .286 -1.9 .17 -.632 -.012 -.042 -.14 .018 -1.434 1.967 -2.18 2.945 -1.726 1.845 -.414 .164 -.717 -.37 .067 -.662 .401 -.589 2.388 -3.036 1.44 -1.882 .93 -1.086 -.006 -.158h-.055L4.132 18.56l-1.13 .146 -.487 -.456 .061 -.746 .231 -.243 1.908 -1.312 -.006 .006z'],
  openai: ['#f4f4f2', '#0b0c0f', 'M9.205 8.658v-2.26c0 -.19 .072 -.333 .238 -.428l4.543 -2.616c.619 -.357 1.356 -.523 2.117 -.523 2.854 0 4.662 2.212 4.662 4.566 0 .167 0 .357 -.024 .547l-4.71 -2.759a.797 .797 0 0 0 -.856 0l-5.97 3.473zm10.609 8.8V12.06c0 -.333 -.143 -.57 -.429 -.737l-5.97 -3.473 1.95 -1.118a.433 .433 0 0 1 .476 0l4.543 2.617c1.309 .76 2.189 2.378 2.189 3.948 0 1.808 -1.07 3.473 -2.76 4.163zM7.802 12.703l-1.95 -1.142c-.167 -.095 -.239 -.238 -.239 -.428V5.899c0 -2.545 1.95 -4.472 4.591 -4.472 1 0 1.927 .333 2.712 .928L8.23 5.067c-.285 .166 -.428 .404 -.428 .737v6.898zM12 15.128l-2.795 -1.57v-3.33L12 8.658l2.795 1.57v3.33L12 15.128zm1.796 7.23c-1 0 -1.927 -.332 -2.712 -.927l4.686 -2.712c.285 -.166 .428 -.404 .428 -.737v-6.898l1.974 1.142c.167 .095 .238 .238 .238 .428v5.233c0 2.545 -1.974 4.472 -4.614 4.472zm-5.637 -5.303l-4.544 -2.617c-1.308 -.761 -2.188 -2.378 -2.188 -3.948A4.482 4.482 0 0 1 4.21 6.327v5.423c0 .333 .143 .571 .428 .738l5.947 3.449 -1.95 1.118a.432 .432 0 0 1 -.476 0zm-.262 3.9c-2.688 0 -4.662 -2.021 -4.662 -4.519 0 -.19 .024 -.38 .047 -.57l4.686 2.71c.286 .167 .571 .167 .856 0l5.97 -3.448v2.26c0 .19 -.07 .333 -.237 .428l-4.543 2.616c-.619 .357 -1.356 .523 -2.117 .523zm5.899 2.83a5.947 5.947 0 0 0 5.827 -4.756C22.287 18.339 24 15.84 24 13.296c0 -1.665 -.713 -3.282 -1.998 -4.448 .119 -.5 .19 -.999 .19 -1.498 0 -3.401 -2.759 -5.947 -5.946 -5.947 -.642 0 -1.26 .095 -1.88 .31A5.962 5.962 0 0 0 10.205 0a5.947 5.947 0 0 0 -5.827 4.757C1.713 5.447 0 7.945 0 10.49c0 1.666 .713 3.283 1.998 4.448 -.119 .5 -.19 1 -.19 1.499 0 3.401 2.759 5.946 5.946 5.946 .642 0 1.26 -.095 1.88 -.309a5.96 5.96 0 0 0 4.162 1.713z'],
  gemini: ['#16213d', '#7fb0ff', 'M20.616 10.835a14.147 14.147 0 0 1 -4.45 -3.001 14.111 14.111 0 0 1 -3.678 -6.452 .503 .503 0 0 0 -.975 0 14.134 14.134 0 0 1 -3.679 6.452 14.155 14.155 0 0 1 -4.45 3.001c-.65 .28 -1.318 .505 -2.002 .678a.502 .502 0 0 0 0 .975c.684 .172 1.35 .397 2.002 .677a14.147 14.147 0 0 1 4.45 3.001 14.112 14.112 0 0 1 3.679 6.453 .502 .502 0 0 0 .975 0c.172 -.685 .397 -1.351 .677 -2.003a14.145 14.145 0 0 1 3.001 -4.45 14.113 14.113 0 0 1 6.453 -3.678 .503 .503 0 0 0 0 -.975 13.245 13.245 0 0 1 -2.003 -.678z'],
};

/* ---------- the example team ---------- */
(function org() {
  const chart = $('#orgChart'), card = $('#orgCard');
  if (!chart) return;
  const H = 440, ROW = [18, 178, 332], SIZE = [70, 58, 50];
  const WORDS = {starting: 'Starting', working: 'Working', waiting: 'Needs you', done: 'Done', down: 'Down'};
  // name, whose model, its boss, depth, place from the left in %, what the card says
  const team = [
    ['Ship 2.0', 'claude', -1, 0, 50, 'Manager', 'Opus 5.6', 'Laptop · Claude app', 64, 'Plans the release, hands out the work'],
    ['API', 'claude', 0, 1, 20, 'Lead', 'Opus 5.6', 'Tower · tmux', 64, 'Rate limits and the new store'],
    ['Web app', 'claude', 0, 1, 56, 'Lead', 'Sonnet 5.6', 'Laptop · Terminal', 64, 'The list, the map, the settings'],
    ['Docs', 'openai', 0, 1, 89, 'Worker', 'GPT-6.2', 'Tower · tmux', 38, 'Every endpoint, with examples'],
    ['Tests', 'claude', 1, 2, 10, 'Subagent', 'Haiku 5.5', 'Tower · inside API', 64, 'Integration tests for the limiter'],
    ['Database', 'openai', 1, 2, 30, 'Worker', 'GPT-6.2', 'Tower · tmux', 38, 'Moves the store to Postgres'],
    ['Map', 'gemini', 2, 2, 50, 'Worker', 'Gemini 4', 'Tower · tmux', 82, 'Pan, zoom and labels'],
    ['Review', 'claude', 2, 2, 70, 'Reviewer', 'Sonnet 5.6', 'Laptop · Terminal', 64, 'Checks it with a screen reader'],
  ].map(([name, mark, boss, depth, x, role, model, place, left, task]) => ({name, mark, boss, depth, x, role, model, place, left, task, state: 'starting'}));
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('aria-hidden', 'true');
  chart.append(svg);
  let picked = 0, touched = false;
  for (const [i, n] of team.entries()) {
    const [tile, ink, d] = MARKS[n.mark], b = team[n.boss];
    if (b) for (const kind of ['line', 'dot']) {
      const p = document.createElementNS(svg.namespaceURI, 'path');
      p.setAttribute('pathLength', '100'); p.style.animationDelay = -i * .37 + 's';
      svg.append(n[kind] = p);
    }
    n.el = document.createElement('button');
    n.el.type = 'button';
    n.el.style.cssText = `left:${n.x}%;top:${ROW[n.depth]}px;--s:${SIZE[n.depth]}px`;
    n.el.innerHTML = `<span class="org-ring"><span class="org-mark" style="background:${tile};color:${ink}"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill-rule="evenodd" d="${d}"/></svg></span></span><b>${n.name}</b><small></small>`;
    n.el.addEventListener('click', () => { touched = true; pick(i); });
    chart.append(n.el);
  }
  new ResizeObserver(() => {
    const w = chart.clientWidth;
    svg.setAttribute('viewBox', `0 0 ${w} ${H}`);
    for (const n of team) if (n.line) {
      const b = team[n.boss];
      for (const p of [n.line, n.dot]) p.setAttribute('d', `M${b.x * w / 100} ${ROW[b.depth] + SIZE[b.depth] + 52}L${n.x * w / 100} ${ROW[n.depth] - 9}`);
    }
  }).observe(chart);
  function pick(i) {
    picked = i;
    const n = team[i], boss = team[n.boss];
    team.forEach((t, k) => t.el.setAttribute('aria-pressed', String(k === i)));
    card.innerHTML = `<div class="org-head"><b>${n.name}</b><span class="org-state ${n.state}">${WORDS[n.state]}</span></div><p>${n.task}</p>
      <dl><dt>Role</dt><dd>${n.role}</dd><dt>Model</dt><dd>${n.model}</dd><dt>Runs on</dt><dd>${n.place}</dd><dt>Reports to</dt><dd>${boss ? boss.name : 'You'}</dd></dl>
      <div class="org-limit"><span>Week</span><i><em style="width:${n.left}%"></em></i><span>${n.left}% left</span></div>`;
  }
  function to(i, state) {
    const n = team[i];
    n.state = state;
    n.el.className = state;
    n.el.querySelector('small').textContent = WORDS[state];
    if (n.line) { n.line.setAttribute('class', 'org-line ' + state); n.dot.setAttribute('class', 'org-dot ' + state); }
    if (!touched || picked === i) pick(i);
  }
  // One release, from the first agent to the last, round and round.
  const story = [[[0, 'working']], [[1, 'working'], [2, 'working']], [[3, 'working']], [[4, 'working'], [5, 'working']], [[7, 'starting'], [6, 'working']], [[4, 'done']],
    [[5, 'down']], [], [[5, 'working']], [[6, 'done']], [[7, 'working']], [[7, 'waiting']], [], [[7, 'working']], [[3, 'done']], [[5, 'done']], [[1, 'done']], [[7, 'done']], [[2, 'done']], [[0, 'done']], [], []];
  const start = () => team.forEach((n, i) => { if (i) to(i, 'starting'); });
  const still = () => { start(); [[4, 'done'], [1, 'working'], [2, 'working'], [3, 'working'], [5, 'down'], [6, 'working'], [7, 'waiting'], [0, 'working']].forEach(s => to(...s)); };
  if (reduce) return still();
  let at = 0, seenIt = false;
  start(); to(0, 'working');
  new IntersectionObserver(([e]) => { seenIt = e.isIntersecting; }, {threshold: .25}).observe(chart);
  setInterval(() => {
    if (!seenIt || document.hidden) return;
    if (at === story.length) { at = 0; start(); }
    story[at++].forEach(s => to(...s));
  }, 1300);
})();

/* ---------- tilt + spotlight on cards and the mock window ---------- */
if (fine && !reduce) {
  for (const el of $$('.tilt')) {
    const max = el.id === 'mock' ? 5 : 7;
    el.addEventListener('pointermove', e => {
      const r = el.getBoundingClientRect(), px = (e.clientX - r.left) / r.width, py = (e.clientY - r.top) / r.height;
      el.style.transform = `rotateX(${(.5 - py) * max}deg) rotateY(${(px - .5) * max}deg)`;
      el.style.setProperty('--mx', px * 100 + '%'); el.style.setProperty('--my', py * 100 + '%');
    });
    el.addEventListener('pointerleave', () => { el.style.transform = ''; });
  }
  for (const b of $$('.magnetic')) {
    b.addEventListener('pointermove', e => {
      const r = b.getBoundingClientRect();
      b.style.transform = `translate(${(e.clientX - r.left - r.width / 2) * .16}px, ${(e.clientY - r.top - r.height / 2) * .22}px)`;
    });
    b.addEventListener('pointerleave', () => { b.style.transform = ''; });
  }
}

/* ---------- screens filter ---------- */
for (const tab of $$('.filter button')) {
  tab.addEventListener('click', () => {
    $$('.filter button').forEach(t => t.setAttribute('aria-selected', String(t === tab)));
    $$('.shot').forEach(s => s.classList.toggle('show', s.dataset.shot === tab.dataset.shot));
  });
}

/* ---------- count-up stats ---------- */
const counter = new IntersectionObserver(entries => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    counter.unobserve(e.target);
    const end = +e.target.dataset.count;
    if (reduce || !end) { e.target.textContent = end; continue; }
    const start = performance.now();
    const step = now => {
      const k = Math.min(1, (now - start) / 600);
      e.target.textContent = Math.round(end * (1 - Math.pow(1 - k, 3)));
      if (k < 1) requestAnimationFrame(step);
    };
    e.target.textContent = 0;
    requestAnimationFrame(step);
  }
}, {threshold: .6});
$$('[data-count]').forEach(el => counter.observe(el));

/* ---------- copy buttons ---------- */
for (const b of $$('.copy')) {
  b.addEventListener('click', async () => {
    const text = b.dataset.copy;
    try { await navigator.clipboard.writeText(text); }
    catch {
      const t = document.createElement('textarea'); t.value = text; document.body.append(t); t.select(); document.execCommand('copy'); t.remove();
    }
    b.textContent = 'Copied'; b.classList.add('done');
    setTimeout(() => { b.textContent = 'Copy'; b.classList.remove('done'); }, 1400);
  });
}

/* ---------- launch film ---------- */
(function film() {
  const stage = $('#film-stage'), video = $('#film-video'), play = $('#film-play'), err = $('#film-err');
  if (!stage || !video || !play) return;
  const fail = () => { stage.classList.remove('playing'); if (err) err.hidden = false; };
  play.addEventListener('click', () => {
    if (err) err.hidden = true;
    const p = video.play();
    if (p && p.catch) p.catch(fail);
  });
  video.addEventListener('play', () => stage.classList.add('playing'));
  video.addEventListener('ended', () => stage.classList.remove('playing'));
  video.addEventListener('error', fail);
  video.querySelector('source')?.addEventListener('error', fail);
})();
