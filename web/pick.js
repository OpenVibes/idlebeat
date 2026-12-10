'use strict';
/* Choosing an agent, a model and an effort level: the same controls in every dialog. */

/* Cards for the agents, in a fieldset. `about(a)` is the small line under each name. */
function agentCards(box, name, chosen, about) {
  box.querySelectorAll('.pick').forEach(n => n.remove());
  const here = [...agents()].sort((a, b) => Number(b.installed) - Number(a.installed));
  const first = here.find(a => a.id === chosen && a.installed) || here.find(a => a.installed);
  for (const a of here) {
    const card = el('label', 'pick'), input = el('input'), words = el('span');
    card.style.setProperty('--c', a.color);
    input.type = 'radio'; input.name = name; input.value = a.id;
    input.disabled = !a.installed; input.checked = a === first;
    words.append(el('b', '', a.name), el('small', '', !a.installed ? 'Not installed' : about?.(a) || a.vendor));
    card.append(input, swatch(a.color), words);
    box.append(card);
  }
}
function picked(box) { return box.querySelector('input:checked')?.value || ''; }

/* A drop-down of agents, for the second choice in a dialog. */
function agentSelect(select, chosen, allowed = () => true) {
  const here = installed().filter(allowed);
  select.replaceChildren(...here.map(a => option(a.id, a.name)));
  select.value = here.some(a => a.id === chosen) ? chosen : here[0]?.id || '';
}

/* Model and effort for one agent. show(agent, now) fills it in: `now` is what the session being changed uses,
   so "leave it as it is" can be a choice. value() leaves out what should stay as it is. */
const OTHER = '\0other', KEEP = '\0keep';
function modelPicker(box) {
  const field = el('label', 'field'), find = el('input', 'find'), select = el('select'), other = el('input');
  const hint = el('p', 'hint'), levels = el('fieldset', 'efforts');
  let id = '', now = null, first = {}, effort = KEEP, touched = false;
  field.append(el('span', '', 'Model'), find, select, other);
  find.type = 'search'; find.placeholder = 'Find a model…'; find.autocomplete = 'off'; find.spellcheck = false;
  other.placeholder = 'Model name, as the CLI spells it'; other.autocomplete = 'off'; other.spellcheck = false;
  levels.append(el('legend', '', 'Effort'));
  box.classList.add('model-pick');
  box.replaceChildren(field, hint, levels);

  function fill() {
    const about = modelsOf(id), was = select.value, words = find.value.trim().toLowerCase();
    const std = about.models.find(m => m.id === about.default?.model), stdName = std?.name || about.default?.model;
    const groups = new Map();
    for (const m of about.models) {
      if (words && !(m.name + ' ' + m.id + ' ' + m.note).toLowerCase().includes(words)) continue;
      const group = m.id.includes('/') ? m.id.split('/')[0] : '';
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push(option(m.id, m.name));
    }
    const head = [];
    if (now) head.push(option(KEEP, 'Keep ' + (now.model_name || 'the current one')));
    head.push(option('', stdName ? 'Default (' + stdName + ')' : 'Default'));
    // A model that isn't in the list, such as the exact one a session ran with.
    if (first.model && !about.models.some(m => m.id === first.model)) head.push(option(first.model, first.model_name || first.model));
    select.replaceChildren(...head);
    for (const [name, items] of groups) {
      if (!name) { select.append(...items); continue; }
      const g = el('optgroup'); g.label = name; g.append(...items); select.append(g);
    }
    select.append(option(OTHER, about.asking && !about.models.length ? 'Loading models… or type a name' : 'Another model…'));
    if ([...select.options].some(o => o.value === was)) select.value = was;
    else if (words && groups.size) select.value = [...groups.values()][0][0].value;
    find.hidden = about.models.length < 20;
    sync();
  }
  function sync() {
    const about = modelsOf(id), typed = select.value === OTHER;
    const model = about.models.find(m => m.id === (select.value === KEEP ? now?.model : select.value || about.default?.model));
    other.hidden = !typed;
    hint.textContent = [model?.note, model?.window ? tokens(model.window) + ' context' : ''].filter(Boolean).join(' · ');
    const offered = model ? model.efforts : about.efforts;
    const usual = (model && model.id === about.default?.model && about.default.effort) || model?.default_effort || '';
    const choices = [];
    if (now && !now.effort) choices.push([KEEP, 'As it is']);
    choices.push(['', usual ? 'Default (' + usual + ')' : 'Default'], ...offered.map(e => [e === now?.effort ? KEEP : e, e]));
    if (offered.length && !choices.some(([v]) => v === effort)) effort = '';
    levels.hidden = !offered.length;
    levels.replaceChildren(levels.firstChild, ...choices.map(([value, text]) => {
      const b = button('', text, () => { effort = value; touched = true; sync(); });
      b.setAttribute('aria-pressed', String(value === effort));
      return b;
    }));
  }
  select.onchange = () => { sync(); if (select.value === OTHER) other.focus(); };
  find.oninput = fill;

  return {
    show(agentId, current = null, usual = {}) {
      id = agentId; now = current; first = current ? {} : usual; touched = false; find.value = ''; other.value = '';
      effort = current ? KEEP : usual.effort || '';
      fill();
      const start = current ? KEEP : usual.model || '';
      if ([...select.options].some(o => o.value === start)) select.value = start;
      sync();
      loadCatalog().then(() => {
        if (id !== agentId) return;
        const at = select.value;
        fill();
        if (!touched) effort = current ? KEEP : usual.effort || '';
        if (!current && !at && [...select.options].some(o => o.value === usual.model)) select.value = usual.model;
        sync();
        if (modelsOf(id).asking) setTimeout(() => { if (id === agentId && box.closest('dialog')?.open) loadCatalog(true).then(fill).catch(() => {}); }, 4000);
      }).catch(() => {});
    },
    value() {
      const out = {}, model = select.value === OTHER ? other.value.trim() : select.value;
      if (model !== KEEP) out.model = model;
      if (!levels.hidden && effort !== KEEP) out.effort = effort;
      else if (levels.hidden && !now) out.effort = '';
      else if (levels.hidden && model !== KEEP) out.effort = '';
      return out;
    },
  };
}

/* The last model and effort used with an agent on this computer, offered again next time. */
const usualKey = id => 'ib.model.' + (local ? 'mac' : data?.host) + '.' + id;
function usual(id) { try { return JSON.parse(localStorage.getItem(usualKey(id))) || {}; } catch { return {}; } }
function remember(id, choice) { localStorage.setItem(usualKey(id), JSON.stringify({model: choice.model || '', effort: choice.effort || ''})); }
