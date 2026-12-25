// The customer's chat. Asks for new messages every 3 seconds while somebody is looking.
const $ = (id) => document.getElementById(id);
const chat = '/api/chat/' + location.pathname.split('/').pop();
let lastId = 0, busy = false, info = {};

async function post(path, body) {
  const r = await fetch(chat + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error('not sent');
  return (await r.json()).messages.map((m) => m.text);
}

function show(m) {
  const bubble = document.createElement('div');
  bubble.className = m.direction === 'in' ? 'bubble mine' : 'bubble';  // "in" is what the customer wrote
  if (m.actor === 'ops') bubble.append(Object.assign(document.createElement('b'), { textContent: 'Support team' }));
  const time = new Date(m.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  bubble.append(m.text, Object.assign(document.createElement('small'), { textContent: m.direction === 'in' ? `${time} ✓✓` : time }));
  $('messages').append(bubble);
  $('messages').scrollTop = $('messages').scrollHeight;
}

/** The answers we suggest. A tap sends the text as if it had been typed. */
function suggest(box, texts, send) {
  box.replaceChildren(...texts.map((text) => Object.assign(document.createElement('button'), { textContent: text, onclick: () => send(text) })));
}

async function refresh() {
  const messages = await (await fetch(`${chat}/messages?after=${lastId}`)).json();
  for (const m of messages) { show(m); lastId = m.id; }
  if (messages.length) suggest($('replies'), messages.at(-1).buttons, send);
  info = await (await fetch(chat)).json();
  $('brand').textContent = info.brand;
  document.querySelectorAll('.avatar').forEach((a) => { a.textContent = info.brand[0].toUpperCase(); });
  $('status').textContent = info.mode === 'human' ? 'support team is here' : 'online';
  if (info.ringing) ring(); else notRinging();  // call.js
}

async function send(text) {
  if (!text || busy) return;
  busy = true;
  $('text').value = ''; $('typing').hidden = false; $('replies').replaceChildren();
  try { await post('/messages', { text }); } catch { $('text').value = text; $('status').textContent = 'Message not sent. Please try again.'; }
  $('typing').hidden = true;
  busy = false;
  await refresh().catch(() => {});
  $('text').focus();
}
$('form').onsubmit = (e) => { e.preventDefault(); send($('text').value.trim()); };

// Stop asking in a hidden tab, or 10 minutes after the last touch: the free database must be able to sleep.
let lastUsed = Date.now();
['pointerdown', 'keydown', 'visibilitychange', 'focus'].forEach((name) => addEventListener(name, () => { lastUsed = Date.now(); }, true));
setInterval(() => { if (!busy && !document.hidden && Date.now() - lastUsed < 10 * 60 * 1000) refresh().catch(() => {}); }, 3000);
addEventListener('load', () => refresh().catch(() => {}));
