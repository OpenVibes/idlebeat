'use strict';
/* Starting a session, carrying one on, changing its model, and compacting it. */

/* ---------- what happens after a start ---------- */
let followTmux = '';   // a session that is about to appear in the list, to be opened when it does
function openByTmux(name) {
  const r = data?.sessions.find(x => x.tmux === name);
  if (r) openPanel({pid: r.pid}); else followTmux = name;
}
function followed() {
  const r = followTmux && data.sessions.find(x => x.tmux === followTmux);
  if (r) { followTmux = ''; setView('now'); openPanel({pid: r.pid}); }
}
function started(res, id, open) {
  const name = agent(id).name;
  if (local) {
    if (res.copy) copy(res.copy, 'the first prompt: paste it into ' + name);
    else toast(name + ' opened in Terminal');
  } else {
    if (open) followTmux = res.name;
    toast(name + ' started in tmux ' + res.name, open ? {} : {action: {label: 'Open', run: () => openByTmux(res.name)}});
  }
  past.at = 0;
  setTimeout(refresh, 600);
}

/* ---------- a new session ---------- */
const launchModel = modelPicker($('launchModel'));
const folderKey = () => 'am.folder.' + (local ? 'mac' : data?.host);
const showLaunch = dialog('launch', async () => {
  const provider = picked($('agentPick')), choice = launchModel.value(), prompt = $('firstPrompt').value.trim();
  const cwd = $('folder').value.trim() || '~/Desktop';
  const res = await request('start', {provider, cwd, prompt, ...choice});
  localStorage.setItem('am.agent', provider);
  localStorage.setItem(folderKey(), cwd);
  remember(provider, choice);
  started(res, provider, !!prompt);
});
function openLaunch() {
  agentCards($('agentPick'), 'agent', localStorage.getItem('am.agent') || 'claude');
  syncLaunch();
  folderList();
  $('folder').value = localStorage.getItem(folderKey()) || '~/Desktop';
  $('launchHelp').textContent = local ? 'Opens the agent in a new Terminal window on this Mac.' : 'Starts the agent in a new tmux session on ' + sameHost() + '.';
  $('folderHint').textContent = local ? '' : 'Inside the home folder. Sandboxed agents only see ~/Desktop and folders granted to them.';
  $('firstPrompt').value = '';
  showLaunch();
}
function syncLaunch() {
  const id = picked($('agentPick'));
  $('launchGo').disabled = !id;
  if (id) launchModel.show(id, null, usual(id));
}
$('agentPick').onchange = syncLaunch;
$('start').onclick = openLaunch;
/* Folder suggestions: ~/Desktop, where the agents already work, and where they did lately. */
function fillFolders() {
  const home = data?.home || '', folders = new Set(['~/Desktop']);
  const used = [...(data?.sessions || []).map(r => r.cwd), ...(catalog?.folders || [])];
  for (const cwd of used) if (cwd && cwd.startsWith(home)) folders.add(tilde(cwd));
  $('folders').replaceChildren(...[...folders].map(f => option(f, '')));
}
function folderList() {
  fillFolders();
  loadCatalog().then(fillFolders).catch(() => {});
}

/* ---------- carrying on ---------- */
const onwardModel = modelPicker($('onwardModel'));
let onwardOf = null;   // the session in question: {ref, ...about()}
const WAYS = {
  resume: ['Reopen it', a => 'The same conversation, in ' + a.name + '.'],
  fork: ['Fork it', a => 'A copy with everything said so far, in ' + a.name + '.'],
  handoff: ['Hand it over', a => 'A new ' + a.name + ' session that reads the whole conversation first.'],
};
function waysTo(id) {
  const a = agent(id), s = onwardOf, same = id === s.provider, known = !!(s.row ? cur.convo?.session || s.row.session : s.item);
  const out = [];
  if (same && !s.row && s.item?.resume) out.push('resume');
  if (same && a.fork && known && !s.item?.why) out.push('fork');
  return out.concat('handoff');
}
const showOnward = dialog('onward', async () => {
  const provider = picked($('onwardPick')), mode = $('onwardWays').querySelector('input:checked').value, choice = onwardModel.value();
  const body = {...onwardOf.ref, provider, mode, note: $('onwardNote').value.trim(), ...choice};
  if (mode === 'handoff') body.cwd = $('onwardFolder').value.trim();
  const res = await request('handoff', body);
  remember(provider, choice);
  started(res, provider, true);
});
function openOnward(to) {
  const s = onwardOf = {ref: ref(), limit: !!cur.convo?.limit, ...about()}, here = installed();
  // Out of usage? Suggest another CLI first; otherwise the same one.
  const other = here.find(a => a.id !== s.provider)?.id;
  const first = to === 'same' ? s.provider : to === 'other' || s.limit ? other || s.provider : s.provider;
  agentCards($('onwardPick'), 'onwardAgent', first, a => a.id === s.provider ? 'This session’s CLI' : a.vendor);
  $('onwardHelp').textContent = (s.title || agent(s.provider).name + ' session') + ' · ' + tilde(s.cwd) + (s.limit ? ' · it hit a usage limit' : '');
  $('onwardFolder').value = s.item?.why ? localStorage.getItem(folderKey()) || '~/Desktop' : tilde(s.cwd);
  $('onwardNote').value = '';
  folderList();
  syncOnward();
  showOnward();
}
function syncOnward() {
  const id = picked($('onwardPick')), ways = id ? waysTo(id) : [];
  $('onwardWays').replaceChildren($('onwardWays').firstElementChild, ...ways.map((way, i) => {
    const [title, text] = WAYS[way], lab = el('label', 'mode'), input = el('input'), words = el('span');
    input.type = 'radio'; input.name = 'way'; input.value = way;
    input.checked = onwardOf.limit ? way === 'handoff' || ways.length === 1 : i === 0;
    words.append(el('b', '', title), el('small', '', text(agent(id))));
    lab.append(input, words);
    return lab;
  }));
  $('onwardGo').disabled = !id;
  if (id) onwardModel.show(id, null, id === onwardOf.provider && onwardOf.model ? {model: onwardOf.model, model_name: onwardOf.model_name, effort: onwardOf.effort} : usual(id));
  syncWay();
}
function syncWay() {
  const way = $('onwardWays').querySelector('input:checked')?.value;
  $('onwardFolderField').hidden = way !== 'handoff';
  $('onwardNoteName').textContent = way === 'handoff' ? 'Anything to add' : 'First message';
  $('onwardNote').placeholder = way === 'handoff' ? 'For example: the tests in api/ still fail' : 'Leave it empty to pick up where it was';
  $('onwardGo').textContent = way === 'resume' ? 'Reopen session' : 'Start session';
}
$('onwardPick').onchange = syncOnward;
$('onwardWays').onchange = syncWay;
$('pOnward').onclick = () => openOnward();
$('pLimitGo').onclick = () => openOnward('other');
$('pReopen').onclick = () => openOnward('same');
$('pOther').onclick = () => openOnward('other');

/* ---------- the model and effort of a running session ---------- */
const switchModel = modelPicker($('switchModel'));
let switchRow = null;
const showSwitch = dialog('switch', async go => {
  const choice = switchModel.value();
  if (!('model' in choice) && !('effort' in choice)) return;   // nothing changed
  try {
    await request('switch', {pid: switchRow.pid, ...choice, force: go.value === 'force'});
  } catch (e) {
    if (/working right now/i.test(e.message)) {
      $('switchForce').hidden = false;
      throw Error('It’s working right now. Wait for it to finish, or switch anyway: that cuts it off.');
    }
    throw e;
  }
  toast('Switched. The conversation carries on.');
  cur.mark = '';
  setTimeout(refresh, 800);
});
$('pModel').onclick = () => {
  const s = about();
  if (!s.row) return openOnward('same');   // an earlier session: pick a model and reopen it
  if (!s.row.can_switch) {
    openOnward('same');
    $('onwardHelp').textContent = 'Idlebeat didn’t start this session, so it can’t change its model while it runs. It can carry on in a new one, with any model.';
    return;
  }
  switchRow = s.row;
  $('switchForce').hidden = true;
  $('switchHelp').textContent = agent(s.provider).name + ' reopens with the same conversation. Your usual default stays as it is.';
  switchModel.show(s.provider, {model: s.model, model_name: s.model_name, effort: s.effort});
  showSwitch();
};

/* ---------- compacting ---------- */
const writerModel = modelPicker($('writerModel')), readerModel = modelPicker($('readerModel'));
let compactOf = null;
const showCompact = dialog('compact', async () => {
  const s = compactOf, note = $('compactNote').value.trim();
  if ($('compactWays').querySelector('input:checked').value === 'here') {
    await request('compact', {...s.ref, here: true, note});
    toast(agent(s.provider).name + ' is compacting its context');
    setTimeout(() => loadConvo(), 1500);
    return;
  }
  const into = {provider: $('reader').value, ...readerModel.value()};
  const res = await request('compact', {...s.ref, provider: $('writer').value, ...writerModel.value(), note, into,
    stop: !$('compactStopRow').hidden && $('compactStop').checked, cwd: s.item?.why ? '~/Desktop' : ''});
  myJobs.add(res.job.id);
  toast('Compacting. This takes a minute or two; you can carry on meanwhile.');
  refresh();
});
$('pContext').onclick = () => {
  const s = compactOf = {ref: ref(), ...about()}, a = agent(s.provider), inputs = $('compactWays').querySelectorAll('input');
  setMeter($('compactMeter').firstChild || $('compactMeter').appendChild(meter()), s.context);
  $('compactWords').textContent = s.context?.used ? contextWords(s.context) + ' in use' : 'Idlebeat can’t tell how full its context is';
  inputs[0].disabled = !s.row?.can_compact;
  inputs[0].closest('label').hidden = !s.row;
  $('compactHereWords').textContent = s.row?.can_compact ? a.name + '’s own compact command, in this session.'
    : !s.row?.tmux ? 'Only for sessions that run in tmux.' : a.name + ' has no compact command that Idlebeat knows.';
  inputs[0].checked = !!s.row?.can_compact;
  inputs[1].checked = !s.row?.can_compact;
  agentSelect($('writer'), s.provider, x => x.summarise);
  agentSelect($('reader'), s.provider);
  writerModel.show($('writer').value, null, {});
  readerModel.show($('reader').value, null, s.model && $('reader').value === s.provider ? {model: s.model, model_name: s.model_name, effort: s.effort} : usual($('reader').value));
  $('compactStopRow').hidden = !s.row?.managed;
  $('compactStop').checked = !!s.row && !busy(s.row);   // ending one in the middle of something should be a choice
  $('compactNote').value = '';
  syncCompact();
  showCompact();
};
function syncCompact() {
  const here = $('compactWays').querySelector('input:checked').value === 'here';
  $('compactNew').hidden = here;
  $('compactNoteField').hidden = here && !agent(compactOf.provider).compact_notes;
}
$('compactWays').onchange = syncCompact;
$('writer').onchange = () => writerModel.show($('writer').value, null, {});
$('reader').onchange = () => readerModel.show($('reader').value, null, usual($('reader').value));

/* Compactions run on the server as jobs. */
const myJobs = new Set();   // the ones seen running, so their end can be told
let jobTimer;
function updateJobs() {
  const jobs = data.jobs || [];
  for (const j of jobs) myJobs.add(j.id);
  $('jobs').hidden = !jobs.length;
  $('jobs').replaceChildren(...jobs.map(j => {
    const line = el('div', 'job'), bars = el('span', 'state on'), b = el('span', 'bars');
    b.append(el('i'), el('i'), el('i')); bars.append(b);
    line.append(bars, el('b', '', 'Compacting ' + (j.title || agent(j.provider).name + ' session')), el('span', '', j.stage),
      el('time', '', duration(Math.max(0, Math.round(Date.now() / 1000 - j.started)))));
    return line;
  }));
  const over = [...myJobs].filter(id => !jobs.some(j => j.id === id));
  if (over.length) { for (const id of over) myJobs.delete(id); jobsOver(over); }
  clearTimeout(jobTimer);
  if (jobs.length) jobTimer = setTimeout(refresh, 2500);
}
async function jobsOver(ids) {
  try {
    for (const j of (await request('jobs')).jobs) {
      if (!ids.includes(j.id)) continue;
      past.at = 0;
      const from = j.before ? ' from ' + tokens(j.before) + ' tokens' : '';
      if (j.status === 'failed') toast('Compacting failed: ' + j.error, {error: true});
      else if (local) toast('Compacted' + from + '. ' + agent(j.into).name + ' opened in Terminal.');
      else toast('Compacted' + from + ' into a new ' + agent(j.into).name + ' session', {action: {label: 'Open', run: () => openByTmux(j.name)}});
    }
  } catch { /* signed out or offline: nothing to tell */ }
}
