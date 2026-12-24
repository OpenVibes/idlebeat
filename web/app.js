'use strict';
/* Putting it together: sign-in, the toolbar, the keyboard, and the clock that keeps everything fresh. */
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
$('refresh').onclick = () => {
  $('refresh').animate?.([{transform: 'rotate(0)'}, {transform: 'rotate(360deg)'}], {duration: motion ? 450 : 1, easing: 'ease'});
  refresh();
};
document.querySelectorAll('.seg [data-group]').forEach(b => {
  b.setAttribute('aria-pressed', String(b.dataset.group === grouping));
  b.onclick = () => {
    grouping = b.dataset.group; localStorage.setItem('am.group', grouping);
    document.querySelectorAll('.seg [data-group]').forEach(o => o.setAttribute('aria-pressed', String(o === b)));
    render();
  };
});
document.addEventListener('keydown', e => {
  if (e.metaKey || e.ctrlKey || e.altKey || document.querySelector('dialog[open]')) return;
  const at = document.activeElement, search = view === 'past' ? $('pastQuery') : $('filter');
  if (e.key === 'Escape' && at === search) { search.value = ''; search.dispatchEvent(new Event('input')); search.blur(); return; }
  if (e.key === 'Escape' && sideOpen()) { if (at !== $('msg') || !$('msg').value) closeSides(); return; }
  if (/^(INPUT|TEXTAREA|SELECT)$/.test(at?.tagName) || $('board').hidden) return;
  if (e.key === '/') { e.preventDefault(); search.focus(); }
  else if (e.key === 'r') { refresh(); if (view === 'past') loadPast(); }
  else if (e.key === 'n' && operator()) { e.preventDefault(); openLaunch(); }
  else if (e.key === 'h' && operator()) setView(view === 'past' ? 'now' : 'past');
  else if (e.key === 't' && operator()) setView(view === 'crew' ? 'now' : 'crew');
});
document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });

$('remember').checked = !!localStorage.getItem('account') || !sessionStorage.getItem('account');
if (local) $('login').hidden = true;
else if (!token) { $('login').hidden = false; $('key').focus(); }
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 7000);
setInterval(tick, 1000);
