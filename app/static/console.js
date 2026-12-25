// Ops console: plain JavaScript, no build step. Asks the API every 3 seconds while somebody is looking.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const words = (s) => String(s ?? '').toLowerCase().replaceAll('_', ' ');
const clock = (iso) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const day = (iso) => new Date(iso + 'T00:00').toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' });
const rupees = (n) => '₹' + Number(n).toLocaleString('en-IN');
function ago(iso) {
  const min = Math.round((Date.now() - new Date(iso)) / 60000);
  return min < 1 ? 'now' : min < 60 ? `${min} min` : min < 1440 ? `${Math.round(min / 60)} h` : `${Math.round(min / 1440)} d`;
}

// ---------------------------------------------------------------- plain words for what the server sends
const LANGUAGE = { en: 'English', hinglish: 'Hinglish', hi: 'Hindi', ta: 'Tamil' };
const REASON = { UNREACHABLE: 'Customer unreachable', ADDRESS: 'Address problem', NOT_ORDERED: 'Says not ordered', REFUSED: 'Refused at the door', NO_CASH: 'Cash not ready', LATER: 'Asked for a later day', OTHER: 'Other reason' };
const STATE = {  // text, colour
  RESOLVED: ['Rescued', '#1a7a48'], RTO_CONFIRMED: ['Return confirmed', '#b06a00'], WRITING_BACK: ['Updating the TMS', '#1b4f8f'], CONFIRMING: ['Waiting for a yes', '#5a8fd0'],
  COLLECTING: ['Talking', '#9dbfe6'], AWAITING_REPLY: ['No answer yet', '#aab4bd'], CLOSED_NO_REPLY: ['No reply', '#6f7b86'], OPTED_OUT: ['Opted out', '#7a4b8f'],
  CLOSED_ABUSE: ['Closed, abusive', '#b3261e'], SUPERSEDED: ['Replaced by a newer chat', '#dfe4e8'],
};
const ACTION = { reattempt: 'New delivery date', address_update: 'New address', prepaid_switch: 'Online payment', rto: 'Return to the brand', opt_out: 'Opt-out' };
const WINDOW = { morning: 'morning, 9 to 12', afternoon: 'afternoon, 12 to 4', evening: 'evening, 4 to 8' };
const PERSON = {  // why somebody should look at this chat
  ATTEMPT_DISPUTED: 'Says nobody came', COMPLAINT: 'Is angry', HUMAN_REQUESTED: 'Wants to talk to a person', ABUSE: 'Was abusive', NOT_UNDERSTOOD: 'Agent did not understand', PINCODE_IN_OTHER_REGION: 'New address is far away',
  NO_REPLY: 'Does not reply, please call', NO_DAY_AGREED: 'No day agreed yet', ADDRESS_SAID_TO_BE_CORRECT: 'Says the address is right', ADDRESS_NOT_GIVEN: 'Did not send the new address', SAYS_ALREADY_RECEIVED: 'Says it was delivered', SAYS_ALREADY_PAID: 'Says it is paid',
  QUESTION_FOR_TEAM: 'Asked a question', PARCEL_DAMAGED: 'Parcel damaged or wrong', WANTS_TO_COLLECT_IT: 'Wants to collect it', RETURN_NEEDS_A_PERSON: 'Wants to return it',
  ADDRESS_CHANGE_NEEDS_A_PERSON: 'Wants another address', TMS_WRITE_FAILED: 'TMS update failed', CHANGE_DURING_WRITE: 'Changed their mind', NOTE_AFTER_BOOKING: 'Note for the courier',
  WANTS_DELIVERY_AFTER_RETURN: 'Wants it after all', WROTE_AFTER_STOP: 'Wrote again after STOP',
};
const WROTE = {
  ask_date: 'asked for a day', ask_window: 'asked for a time', ask_address: 'asked for the address', ask_rest: 'asked for the rest of the address', ask_pincode: 'asked for the pincode', ask_change: 'asked what to change',
  ask_refusal_reason: 'asked why it was refused', not_ordered_check: 'asked whether they ordered it', offer_prepaid: 'offered online payment', no_location: 'asked to type the address',
  bad_pincode: 'said that this pincode doesn\'t look right', not_serviceable: 'said that we don\'t deliver to this pincode', today_not_possible: 'said that today is too late', no_sunday: 'said that we don\'t deliver on Sundays', date_too_far: 'said that this day is too far away',
  propose_slot: 'proposed a day', deliver_or_return: 'asked: deliver it or send it back?', line_payment_link: 'sent the payment link again',
  confirm: 'showed the plan and asked for a yes', confirm_rto: 'asked whether to send it back', ask_yes_no: 'asked for a yes again', no_hurry: 'said that there is no hurry',
  done: 'told the customer that it is booked', done_rto: 'told the customer that it goes back', already_done: 'repeated what is booked', already_rto: 'said that it is already cancelled', reminder: 'sent the reminder',
  writeback_pending: 'said that the update takes a moment', writeback_failed: 'said that the team will confirm', stopped: 'confirmed the opt-out', no_refunds: 'said that it can\'t promise refunds or discounts',
  answer_amount: 'told them the amount', answer_paid: 'said that it is paid already', answer_who: 'said who it is', answer_when: 'told them the earliest day', answer_address: 'explained which address we have', says_paid_noted: 'said that the team checks the payment',
  prepaid_not_available: 'said that online payment isn\'t possible', off_topic: 'did not understand, asked again', not_understood: 'did not understand twice, asked a person', abuse_close: 'ended the chat politely', welcome: 'said you\'re welcome',
  human_handoff: 'said that a person will get in touch', question_for_team: 'passed the question on to the team', note_for_team: 'passed the note on to the team', sorry_no_attempt: 'apologised, and reported it to the team',
  sorry_damaged: 'apologised, and reported the damaged parcel', received_noted: 'said that the team checks with the courier',
};
const HEARD = {
  yes: 'yes', no: 'no', later: 'not now', send_it: 'send it', refuse: 'does not want it', keep: 'keep the order', received: 'already has it', damaged: 'parcel damaged', pickup: 'wants to collect it',
  not_ordered: 'did not order it', ordered: 'it is their order', family_ordered: 'family ordered it', no_cash: 'had no cash', want_prepaid: 'wants to pay online', says_paid: 'has paid already',
  address_issue: 'another address', address_ok: 'address is right', no_attempt: 'nobody came', complaint: 'complains', human: 'wants a person', greeting: 'greeting', thanks: 'thanks', call_first: 'call first', stop: 'STOP', abuse: 'insult',
  refund_q: 'asks for a refund or discount', ask_amount: 'asks the amount', ask_who: 'asks who we are', ask_what: 'asks what it is', ask_when: 'asks when it comes', ask_address: 'asks about the address', location: 'wants to send a location',
  ask_team: 'has a question', date_today: 'today', any_day: 'any day', date_rejected: 'not that day', window_any: 'any time', window_rejected: 'not that time', same_pincode: 'same pincode',
};
const FOUND = { address_line: 'an address', pincode: 'a pincode', landmark: 'a landmark', alt_phone: 'a phone number', leave_with: 'who can take it' };
const READBACK = { applied: 'the change is there, so we don\'t send it again', unchanged: 'no change yet, so we may send it again' };
const HOW = { response: 'the TMS said so', readback: 'found by looking at the shipment', already_in_tms: 'it was there already, nothing sent' };

const EVENT = {  // text, look: good | bad | look | minor
  NDR_RECEIVED: (d) => [`Courier could not deliver: ${words(d.reason_code)}`],
  CONVERSATION_STARTED: (d) => [`Chat started in ${LANGUAGE[d.language] ?? d.language}`],
  STARTED_BY_OPS: () => ['Started from the console'],
  MSG_OUT: (d) => [`Agent ${WROTE[d.template] ?? (d.template?.startsWith('open_') ? 'sent the first message' : 'wrote')}`, 'minor'],
  MSG_IN: () => ['Customer wrote', 'minor'],
  OPS_MESSAGE: () => ['Support wrote', 'minor'],
  UNDERSTOOD: (d) => {
    const heard = [d.date && day(d.date), d.window, ...(d.found ?? []).map((k) => FOUND[k]), ...(d.signals ?? []).map((k) => HEARD[k])].filter(Boolean);
    return [`Understood: ${heard.join(', ') || 'nothing we can use'}${d.source === 'rules+llm' ? ' (language model helped)' : ''}`, 'minor'];
  },
  LANGUAGE_SWITCHED: (d) => [`Switched to ${LANGUAGE[d.to] ?? d.to}`],
  STATE_CHANGED: (d) => [`Now: ${STATE[d.to]?.[0] ?? words(d.to)}`, 'minor'],
  OUTCOME_CONFIRMED: (d) => [`Customer said yes to: ${(d.actions ?? []).map((a) => ACTION[a]).join(' + ')}`, 'good'],
  TMS_WRITE_QUEUED: (d) => [`${ACTION[d.action]}: stored before sending`, 'minor'],
  TMS_WRITE_SENT: (d) => [`${ACTION[d.action]}: sent to the TMS${d.send > 1 ? `, try ${d.send} with the same key` : ''}`],
  TMS_WRITE_AMBIGUOUS: (d) => [`No clear answer from the TMS (${d.error?.split(' -> ')[1] ?? 'timeout'}). It may have worked`, 'look'],
  TMS_READBACK: (d) => [`Looked at the shipment: ${READBACK[d.result] ?? d.result}`, 'look'],
  TMS_WRITE_CONFIRMED: (d) => [`${ACTION[d.action]} is in the TMS (${HOW[d.via] ?? d.via})`, 'good'],
  TMS_WRITE_FAILED: (d) => [`${ACTION[d.action]} failed: ${d.error}`, 'bad'],
  TMS_WRITE_SUPERSEDED: (d) => [`${ACTION[d.action]} dropped, the customer decided something newer`],
  RESOLVED: () => ['Finished', 'good'],
  HANDED_TO_OPS: () => ['Handed to a person', 'bad'],
  REMINDER_SENT: () => ['Reminder sent, the only one'],
  CLOSED_NO_REPLY: () => ['No reply, the desk takes over'],
  CALL_STARTED: () => ['Calling the customer'],
  CALL_ANSWERED: () => ['Customer picked up', 'good'],
  CALL_DECLINED: () => ['Customer declined the call'],
  CALL_MISSED: () => ['Nobody picked up'],
  CALL_ENDED: () => ['Call ended'],
  OPTED_OUT: () => ['Customer opted out, no more messages', 'look'],
  SEND_SKIPPED_OPTED_OUT: () => ['Message not sent, the customer has opted out', 'look'],
  SAFETY_BLOCK: (d) => [`Blocked a promise: ${d.matched}`, 'bad'],
  TAKEOVER: () => ['Took over from the agent', 'look'],
  HANDBACK: () => ['Handed back to the agent'],
  HANDLED: (d) => [`Marked as handled: ${PERSON[d.reason] ?? words(d.reason)}`, 'good'],
  REOPENED: () => ['Chat opened again'],
};
const eventText = (e) => EVENT[e.type]?.(e.data ?? {}) ?? (PERSON[e.type] ? [PERSON[e.type], 'look'] : [words(e.type)]);

// ---------------------------------------------------------------- server
async function api(path, method = 'GET', body = undefined) {
  const r = await fetch('/api/ops' + path, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
  const answer = await r.json().catch(() => ({}));
  if (r.status === 401 && path !== '/login') showLogin();
  if (!r.ok) throw new Error(answer.detail || `The server answered ${r.status}`);
  return answer;
}
/** Run a button's action, then show the new state. Errors are shown next to where they happened. */
const act = (fn) => async (event) => {
  event?.preventDefault();
  try { await fn(event); await refresh(); } catch (err) { alert(err.message); }
};

let me = {};
function showLogin() { $('login').hidden = false; $('app').hidden = true; }
async function showApp() {
  const [who, brands] = await Promise.all([api('/me'), api('/brands')]);
  me = who;
  $('login').hidden = true; $('app').hidden = false;
  $('fBrand').innerHTML = '<option value="">Every brand</option>' + brands.map((b) => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join('');
  offerParcels(Object.entries(me.demo_parcels));
  refresh();
}
const CODES = { CUSTOMER_NOT_REACHABLE: 'Customer unreachable', ADDRESS_ISSUE: 'Address problem', COD_NOT_READY: 'Cash not ready', CUSTOMER_REFUSED: 'Refused at the door', FUTURE_DELIVERY_REQUESTED: 'Asked for a later day' };
/** Before a chat is picked: parcels for everybody who wants to play the customer. */
function offerParcels(parcels) {
  $('awbs').innerHTML = me.only_demo ? parcels.map(([awb, about]) => `<option value="${awb}">${esc(about)}</option>`).join('') : '';
  if (selected || !(parcels.length || me.sandbox)) return;
  $('detail').innerHTML = `<div class="try"><h2>Play the customer</h2>
    <p>Start a chat here, press “Open customer chat” and answer in English, Hinglish, Hindi or Tamil. This window shows what the agent does with it.</p>
    ${me.sandbox ? `<form id="testParcel"><select name="reason_code" aria-label="Why the delivery failed">${options(CODES)}</select>
      <select name="language" aria-label="Language of the first message"><option value="">Language unknown</option><option value="en">English</option><option value="hi">Hindi</option><option value="ta">Tamil</option></select>
      <button class="primary">New parcel in the sandbox</button></form>
      ${parcels.length ? '<p>Or take a demo parcel. These use a small TMS inside this app.</p>' : ''}` : ''}
    ${parcels.map(([awb, about]) => `<button data-awb="${awb}"><b>${awb}</b>${esc(about)}</button>`).join('')}</div>`;
  document.querySelectorAll('[data-awb]').forEach((button) => { button.onclick = act(() => startChat(button.dataset.awb, 'demo')); });
  if (me.sandbox) $('testParcel').onsubmit = act(async (event) => {
    const { awb } = await api('/test-parcel', 'POST', Object.fromEntries([...new FormData(event.target)].filter(([, v]) => v)));
    await startChat(awb);
  });
}
$('loginForm').onsubmit = async (e) => {
  e.preventDefault();
  try { await api('/login', 'POST', { username: $('user').value, password: $('password').value }); $('loginError').textContent = ''; showApp(); }
  catch (err) { $('loginError').textContent = err.message; }
};
$('logout').onclick = async () => { await api('/logout', 'POST'); showLogin(); };

// ---------------------------------------------------------------- results
async function loadResults() {
  const m = await api('/metrics');
  const minutes = (v) => (v == null ? 'none yet' : v < 1 ? 'under 1 min' : `${v} min`);
  const figures = [
    ['Contacted', m.contacted], ['Replied', m.replied, `${m.reply_rate_pct}%`], ['Resolved', m.resolved], ['Rescued', m.rescued, `${m.rescued_pct}%`],
    ['Time to resolve', minutes(m.time_to_resolve_median_min), m.time_to_resolve_p90_min == null ? '' : `9 of 10 in ${minutes(m.time_to_resolve_p90_min)}`],
    ['Cost per rescue', m.cost_per_rescued_inr == null ? 'none yet' : rupees(m.cost_per_rescued_inr)],
    ['Return cost at stake', m.rto_cost_at_stake_inr.map(rupees).join(' to '), 'if the rescued ones arrive'],
  ];
  $('figures').innerHTML = figures.map(([k, v, more]) => `<div><dt>${k}</dt><dd>${esc(v)} <small>${esc(more ?? '')}</small></dd></div>`).join('');
  const states = Object.entries(STATE).map(([s, [text, colour]]) => [text, colour, m.by_state[s] ?? 0]).filter(([, , n]) => n);
  $('bar').innerHTML = states.map(([, colour, n]) => `<i style="flex:${n};background:${colour}"></i>`).join('');
  $('bar').ariaLabel = states.map(([text, , n]) => `${text}: ${n}`).join(', ');
  $('legend').innerHTML = states.map(([text, colour, n]) => `<li><span class="swatch" style="background:${colour}"></span>${text} <b>${n}</b></li>`).join('')
    + `<li>Voice calls <b>${m.calls}</b>, answered <b>${m.calls_answered}</b></li><li>Taken over by a person <b>${m.human_takeovers}</b></li><li>Say nobody came <b>${m.attempts_disputed}</b></li><li>Sent STOP <b>${m.opted_out}</b></li>
       <li>TMS updates waiting <b>${m.writeback_pending}</b>, failed <b>${m.writeback_failed}</b></li>`;
  $('personCount').textContent = m.needs_attention;
  $('tms').className = 'tms' + (m.tms.down ? ' down' : '');
  $('tms').textContent = m.tms.down ? 'TMS is down. Updates are stored and will be sent later' : `${me.only_demo ? 'Demo TMS' : 'TMS'} ok, ${m.tms.calls_last_minute} calls in the last minute (${m.tms.limit} allowed)`;
}

// ---------------------------------------------------------------- list
const options = (names) => Object.entries(names).map(([k, v]) => `<option value="${k}">${Array.isArray(v) ? v[0] : v}</option>`).join('');
$('fState').innerHTML += options(STATE); $('fReason').innerHTML += options(REASON); $('fLang').innerHTML += options(LANGUAGE);
let selected = null;

async function loadList() {
  const filters = { q: $('q').value, state: $('fState').value, reason: $('fReason').value, language: $('fLang').value, brand: $('fBrand').value, days: $('fDays').value,
    attention: $('fPerson').ariaPressed === 'true' ? 'true' : '' };
  const rows = await api('/conversations?' + new URLSearchParams(Object.entries(filters).filter(([, v]) => v)));
  $('rows').innerHTML = rows.map((c) => `
    <button class="row ${c.needs_attention ? 'person' : ''}" data-id="${c.id}" aria-current="${c.id === selected}">
      <span><strong>${esc(c.awb)}</strong><time>${ago(c.last_activity)}</time></span>
      <span>${esc(c.customer || 'Unknown name')}<small>${LANGUAGE[c.language] ?? ''}</small></span>
      <span><small>${REASON[c.reason] ?? ''}</small><span class="state" style="--c:${STATE[c.state]?.[1]}">${STATE[c.state]?.[0] ?? c.state}</span></span>
      ${c.needs_attention ? `<mark>${PERSON[c.attention_reason] ?? 'Needs a person'}</mark>` : ''}${c.mode === 'human' ? ' <small>with a person</small>' : ''}
    </button>`).join('') || '<p class="empty">No chat matches these filters.</p>';
}
$('rows').onclick = (e) => { const row = e.target.closest('.row'); if (row) { selected = row.dataset.id; refresh(); } };
['q', 'fState', 'fReason', 'fLang', 'fBrand', 'fDays'].forEach((id) => { $(id).oninput = loadList; });
$('fPerson').onclick = () => { $('fPerson').ariaPressed = String($('fPerson').ariaPressed !== 'true'); loadList(); };

// ---------------------------------------------------------------- one parcel
/** Black and white stripes that belong to this AWB. Decoration, not a scannable code. */
function barcode(awb) {
  let x = 0;
  const bars = [...awb].flatMap((ch) => [...ch.charCodeAt(0).toString(2)]).map((bit) => { const from = x; x += bit === '1' ? 3 : 1.5; return `#000 ${from}px ${from + (bit === '1' ? 1.8 : .8)}px, #fff ${from + (bit === '1' ? 1.8 : .8)}px ${x}px`; });
  return `background:linear-gradient(90deg, ${bars.join(',')}) no-repeat`;
}

let drawn = {};
async function loadDetail() {
  if (!selected) return;
  const c = await api('/conversations/' + selected);
  const fresh = JSON.stringify(c);
  if (fresh === drawn.json) return;
  if (c.id !== drawn.id || c.mode !== drawn.mode || c.state !== drawn.state || c.needs_attention !== drawn.attention || c.payment_mode !== drawn.payment) drawFrame(c);  // the reply box stays untouched while somebody types
  drawContent(c);
  drawn = { id: c.id, mode: c.mode, state: c.state, attention: c.needs_attention, payment: c.payment_mode, json: fresh };
}

function drawFrame(c) {
  const human = c.mode === 'human', open = ['AWAITING_REPLY', 'COLLECTING', 'CONFIRMING'].includes(c.state), draft = $('opsText')?.value ?? '';
  $('detail').innerHTML = `
    <div class="label">
      <div><div class="barcode" style="${barcode(c.awb)}"></div><div class="awb">${esc(c.awb)}</div></div>
      <div><b>${esc(c.customer || 'Unknown name')}</b><small>${esc(c.phone)}${c.demo ? ', demo parcel' : ''}</small><small>${esc(c.brand_id)}, ${esc(c.item || 'unknown item')}</small></div>
      <div><small>${{ PREPAID: 'Paid online', PREPAID_PENDING: 'Payment link sent' }[c.payment_mode] ?? 'Cash on delivery'}</small><span class="cod">${c.cod_amount ? rupees(c.cod_amount) : 'none'}</span></div>
      <div><b>${REASON[c.reason] ?? ''}</b><small class="state" style="--c:${STATE[c.state]?.[1]}">${STATE[c.state]?.[0] ?? c.state}</small>${c.needs_attention ? `<mark style="background:var(--tape)">${PERSON[c.attention_reason] ?? 'Needs a person'}</mark>` : ''}</div>
      <div class="actions">
        ${c.needs_attention ? '<button data-do="handled">Mark as handled</button>' : ''}
        ${open && !human ? '<button data-do="call">Call customer</button>' : ''}
        <button data-do="chat">Open customer chat</button>
        <button data-do="${human ? 'handback' : 'takeover'}" class="primary">${human ? 'Hand back to the agent' : 'Take over'}</button>
      </div>
    </div>
    <div class="columns">
      <div class="chat"><div id="messages"></div>
        ${human ? '<form class="reply" id="reply"><input id="opsText" placeholder="Write as the support team" autocomplete="off"><button class="primary">Send</button></form>' : '<p class="reply quiet">The agent answers this chat. Take over to write yourself.</p>'}
      </div>
      <div class="side"><h3>Agreed with the customer</h3><dl id="plan" class="plan"></dl><h3>Updates in the TMS</h3><div id="writes"></div><h3>Everything that happened to this parcel</h3><ol id="track" class="track"></ol></div>
    </div>`;
  document.querySelectorAll('[data-do]').forEach((button) => {
    // the customer's chat gets a window of its own, as big as a phone, next to the console
    button.onclick = button.dataset.do === 'chat' ? () => window.open(c.chat_link, 'customer', 'popup,width=430,height=860') : act(() => api(`/conversations/${c.id}/${button.dataset.do}`, 'POST'));
  });
  if (human) {
    $('opsText').value = draft;
    $('reply').onsubmit = act(async () => { const text = $('opsText').value.trim(); if (text) { await api(`/conversations/${c.id}/messages`, 'POST', { text }); $('opsText').value = ''; } });
  }
}

function drawContent(c) {
  const s = c.slots, box = $('messages'), atBottom = c.id !== drawn.id || box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  box.innerHTML = c.messages.map((m) => `<div class="bubble ${m.direction} ${m.actor.startsWith('ops') ? 'ops' : ''}"><small>${m.actor === 'customer' ? 'Customer' : m.actor === 'agent' ? 'Agent' : esc(m.actor.replace('ops:', ''))}, ${clock(m.at)}</small>${esc(m.text)}</div>`).join('');
  if (atBottom) box.scrollTop = box.scrollHeight;

  const plan = s.goal === 'return' ? [['Decision', 'Send it back'], ['Because', words(s.return_reason)]] : [
    ['Day', s.date && day(s.date) + (c.day_is_open ? ' (proposed, no answer yet)' : '')], ['Time', s.window && WINDOW[s.window] + (s.proposed ? ' (our suggestion)' : '')], ['New address', s.address_line], ['Pincode', s.pincode], ['Landmark', s.landmark ?? (s.address_line && c.address?.landmark)],
    ['Payment', (s.prepaid || c.payment_mode === 'PREPAID_PENDING') && 'online instead of cash'], ['New phone', s.alt_phone], ['May hand it to', s.leave_with], ['Courier', s.call_first && 'call before coming']];
  $('plan').innerHTML = plan.filter(([, v]) => v).map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join('') || '<dd class="quiet">Nothing yet</dd>';

  const status = { confirmed: 'done', failed: 'failed', pending: 'waiting', in_flight: 'being sent', superseded: 'replaced' };
  $('writes').innerHTML = c.writebacks.length ? `<table class="writes">${c.writebacks.map((w) => `<tr><td>${ACTION[w.action]}</td><td class="${w.status}">${status[w.status]}</td>
    <td title="Every try has the same key ${esc(w.idempotency_key)}, and we look at the shipment before we send again">${w.sends === 0 ? 'nothing sent' : w.sends === 1 ? 'sent once' : `${w.sends} tries, same key`}</td></tr>
    ${w.last_error ? `<tr><td colspan="3" class="error">${esc(w.last_error)}</td></tr>` : ''}`).join('')}</table>` : '<p class="quiet">Nothing is written before the customer says yes.</p>';

  $('track').innerHTML = c.timeline.map((e) => { const [text, look = ''] = eventText(e); return `<li class="${look}" title="${esc(e.type)}"><time>${clock(e.at)}</time>${esc(text)}${e.actor.startsWith('ops:') ? ` <span class="quiet">by ${esc(e.actor.slice(4))}</span>` : ''}</li>`; }).join('');
}

// ---------------------------------------------------------------- buttons at the top
const startChat = async (awb, tms_api_key) => { selected = (await api('/start', 'POST', { awb, tms_api_key })).conversation_id; };
$('startForm').onsubmit = act(async () => { await startChat($('startAwb').value.trim()); $('startAwb').value = ''; });
$('sync').onclick = act(() => api('/tick', 'POST'));
$('remind').onclick = act(async () => { const r = await api('/tick?force_reminders=true', 'POST'); alert(r.reminders_sent ? `${r.reminders_sent} reminders sent` : 'Nobody is waiting for a reminder'); });

// ---------------------------------------------------------------- brands
let brands = [];
const form = $('brandForm');
function fillBrand() {
  const { config } = brands.find((b) => b.id === $('brandPick').value);
  for (const field of form.elements) {
    if (!field.name) continue;
    if (field.type === 'checkbox') field.checked = field.name === 'voice_call' ? config.voice_call : config[field.name].includes(field.value);
    else field.value = config[field.name];
  }
  $('brandMessage').textContent = '';
}
$('brands').onclick = async () => {
  brands = await api('/brands');
  $('brandPick').innerHTML = brands.map((b) => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join('');
  fillBrand(); $('brandsDialog').showModal();
};
$('brandPick').onchange = fillBrand;
$('brandClose').onclick = () => $('brandsDialog').close();
form.onsubmit = async (e) => {
  e.preventDefault();
  const picked = new FormData(form), brand = brands.find((b) => b.id === $('brandPick').value);
  const config = { ...brand.config, tone: picked.get('tone'), default_language: picked.get('default_language'), default_window: picked.get('default_window'),
    allowed_actions: picked.getAll('allowed_actions'), languages: picked.getAll('languages'), voice_call: picked.has('voice_call') };
  try { await api('/brands/' + encodeURIComponent(brand.id), 'PUT', { config }); brand.config = config; $('brandMessage').className = ''; $('brandMessage').textContent = 'Brand saved. It counts from the next message.'; }
  catch (err) { $('brandMessage').className = 'error'; $('brandMessage').textContent = err.message; }
};

// ---------------------------------------------------------------- keep it live
let running = false, lastUsed = Date.now();
async function refresh() {
  if (running) return;
  running = true;
  try { await Promise.all([loadResults(), loadList(), loadDetail()]); } catch (err) { console.warn(err.message); } finally { running = false; }
}
// After 10 minutes without a click or a key, or in a hidden tab, stop asking: the free database must be able to sleep.
['pointerdown', 'keydown', 'visibilitychange', 'focus'].forEach((name) => addEventListener(name, () => { lastUsed = Date.now(); }, true));
setInterval(() => {
  if ($('app').hidden) return;
  if (!document.hidden && Date.now() - lastUsed < 10 * 60 * 1000) refresh();
  else { $('tms').className = 'tms paused'; $('tms').textContent = 'Paused. Click anywhere to go on'; }
}, 3000);

api('/me').then(showApp).catch(showLogin);
