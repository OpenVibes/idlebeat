'use strict';
/* The agents this computer can run, and adding CLIs Idlebeat doesn't know. */
let presets = [], canAdd = false;
let editing = '', formSpec = {};   // the agent in the form: its id when it exists already, and what it started from

function openAgents() {
  openSide('agentsPanel');
  renderAgents();
  loadAgents();
}
async function loadAgents(path = 'agents') {
  try {
    const out = path === 'agents' ? await loadCatalog(true) : catalog = await request(path, {});
    catalogAt = Date.now();
    presets = out.presets || []; canAdd = out.can_add;
    renderAgents();
    if (out.agents.some(a => a.asking) && !$('agentsPanel').hidden) setTimeout(() => { if (!$('agentsPanel').hidden) loadAgents(); }, 4000);
  } catch (e) { failed(e); }
}

function agentLine(a) {
  const about = modelsOf(a.id), n = about.models.length, std = about.models.find(m => m.id === about.default?.model)?.name || about.default?.model;
  if (!a.installed) return 'Not installed';
  if (about.asking && !n) return 'Asking for its models…';
  return [n ? plural(n, 'model', 'models') : a.custom ? '' : 'Models unknown', std ? 'default ' + [std, about.default.effort].filter(Boolean).join(' · ') : '',
    a.custom ? about.spec?.command : ''].filter(Boolean).join(' · ') || a.vendor;
}
function agentCard(a) {
  const card = el('div', 'agent-card' + (a.installed ? '' : ' off')), words = el('div'), acts = el('div', 'it-acts');
  words.append(el('b', '', a.name), el('small', '', agentLine(a)));
  if (a.installed) acts.append(button('small ghost', 'Start', () => { localStorage.setItem('am.agent', a.id); openLaunch(); }));
  if (a.custom) {
    const spec = modelsOf(a.id).spec;
    if (spec && canAdd) acts.append(button('small ghost', 'Edit', () => openAgentForm(spec, a.id)));
    const what = 'It leaves the list of agents. Nothing is uninstalled, and you can add it again.';
    acts.append(button('small ghost', 'Remove', () => ask('Remove ' + a.name + '?', what, 'Remove', 'Keep it', async () => {
      await request('agents/delete', {id: a.id});
      toast(a.name + ' removed');
      await refresh();
      loadAgents();
    })));
  }
  card.append(swatch(a.color), words, acts);
  return card;
}
function renderAgents() {
  const box = $('agentsList'), add = el('section', 'add-agent');
  const here = [...agents()].sort((a, b) => Number(b.installed) - Number(a.installed));
  add.append(el('h3', '', 'Add an agent CLI'));
  if (!catalog) add.append(el('p', 'muted-small', 'Loading…'));
  else if (!canAdd) {
    add.append(el('p', '', 'Agents added here run commands on ' + sameHost() + ', so allow it once there:'),
      el('code', '', 'python3 ~/.local/share/idlebeat/server/manager.py custom-agents on'));
  } else {
    const row = el('div', 'chips');
    row.append(...presets.map(p => button('chip', p.name, () => openAgentForm(p))), button('chip', 'Something else', () => openAgentForm({})));
    add.append(el('p', '', 'Any CLI that runs in a terminal. Idlebeat starts it, shows its terminal, types into it and hands its work over.'), row);
  }
  box.replaceChildren(...here.map(agentCard), add);
}

const FIELDS = ['name', 'command', 'model_args', 'effort_args', 'prompt_args', 'models', 'efforts', 'compact', 'process'];
const field = key => $('af-' + key);
const showAgentForm = dialog('agentForm', async () => {
  const spec = {...formSpec};
  for (const key of FIELDS) spec[key] = field(key).value.trim();
  const res = await request('agents/save', {agent: spec, editing});
  toast(res.agent.name + (editing ? ' saved' : ' added') + (res.agent.installed ? '' : '. Its command isn’t installed on ' + sameHost() + ' yet'));
  await refresh();
  loadAgents();
});
function openAgentForm(spec, id = '') {
  editing = id; formSpec = spec;
  $('agentFormTitle').textContent = id ? 'Edit ' + spec.name : spec.name ? 'Add ' + spec.name : 'Add an agent CLI';
  for (const key of FIELDS) { const v = spec[key] || ''; field(key).value = Array.isArray(v) ? v.join(', ') : v; }
  $('agentMore').open = false;
  showAgentForm();
}
$('agentsBtn').onclick = () => $('agentsPanel').hidden ? openAgents() : closeSides();
$('aClose').onclick = closeSides;
$('aRefresh').onclick = () => { toast('Asking every CLI for its models…'); loadAgents('agents/refresh'); };
