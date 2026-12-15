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
