'use strict';
/* Files and notes the agents sent with Idlebeat's MCP tools. */
let inboxNewest = null;
function updateInbox() {
  const box = data?.inbox, shown = !local && operator();
  $('inboxBtn').hidden = !shown;
  if (!shown || !box) return;
  $('inboxBadge').hidden = !box.unseen;
  $('inboxBadge').textContent = box.unseen > 9 ? '9+' : String(box.unseen);
  const newest = box.newest;
  if (newest && inboxNewest !== null && newest.id !== inboxNewest && $('inboxPanel').hidden) {
    const who = newest.sender ? newest.sender + ': ' : '';
    toast(newest.kind === 'file' ? who + 'sent ' + newest.name : who + newest.note.slice(0, 80), {action: {label: 'Open', run: openInbox}});
  }
  inboxNewest = newest ? newest.id : '';
  if (!$('inboxPanel').hidden && newest && !$('inboxList').querySelector('[data-id="' + newest.id + '"]')) loadInbox();
}
async function loadInbox() {
  const box = $('inboxList');
  try {
    const res = await request('inbox');
    if (res.items.length) box.replaceChildren(...res.items.map(itemCard));
    else {
      const how = el('div', 'howto-box');
      how.append(el('b', '', 'Nothing here yet.'), el('p', '', 'Agents send files and notes here with Idlebeat’s MCP tools send_file and send_note. Set it up once on the server:'),
        el('code', '', 'python3 ~/.local/share/idlebeat/server/manager.py mcp-setup'),
        el('p', '', 'Then ask any session, for example “send me the report with Idlebeat”, or use Request a file in a session.'));
      box.replaceChildren(how);
    }
    if (res.items.some(i => !i.seen)) { request('inbox/seen', {}).catch(() => {}); $('inboxBadge').hidden = true; if (data?.inbox) data.inbox.unseen = 0; }
  } catch (e) { if (e.message !== 'signed-out') box.replaceChildren(el('p', 'chat-empty', errorText(e))); }
}
function itemCard(i) {
  const card = el('div', 'item' + (i.seen ? '' : ' new')); card.dataset.id = i.id;
  const thumb = el('div', 'thumb'), body = el('div'), acts = el('div', 'it-acts');
  const image = i.kind === 'file' && /^image\/(png|jpeg|gif|webp)$/.test(i.mime);
  if (image) { const img = el('img'); img.src = i.url + '?inline=1'; img.alt = ''; img.loading = 'lazy'; thumb.append(img); }
  else thumb.textContent = i.kind === 'note' ? '✉' : (i.name.split('.').pop() || 'file').slice(0, 4);
  const when = ago(i.created * 1000), from = i.sender ? 'from ' + i.sender : '';
  if (i.kind === 'file') {
    body.append(el('b', '', i.name));
    if (i.note) body.append(el('p', '', i.note));
    body.append(el('small', '', [size(i.size), tilde(i.source), from, when].filter(Boolean).join(' · ')));
    acts.append(button('small primary', 'Download', () => openLink(i.url)));
    if (image || /^(text\/plain|application\/pdf)$/.test(i.mime)) {
      acts.append(button('small ghost', 'Open', () => openLink(i.url + '?inline=1', true)));
    }
  } else body.append(el('p', '', i.note), el('small', '', [from, when].filter(Boolean).join(' · ')));
  acts.append(button('small ghost', 'Delete', async () => {
    try { await request('inbox/delete', {id: i.id}); card.remove(); } catch (e) { failed(e); }
  }));
  body.append(acts);
  card.append(thumb, body);
  return card;
}
function openInbox() {
  openSide('inboxPanel');
  $('inboxList').replaceChildren(el('p', 'chat-empty', 'Loading…'));
  loadInbox();
}
$('inboxBtn').onclick = () => $('inboxPanel').hidden ? openInbox() : closeSides();
$('iClose').onclick = closeSides;
