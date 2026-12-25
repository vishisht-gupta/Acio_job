// The voice call for customers who don't reply. The chat page rings, reads our messages out and listens.
// The browser does the speaking and the listening. No real phone is dialled: the numbers in the sandbox may
// belong to strangers. What the customer says goes the same way as a typed message.
const VOICE = { en: 'en-IN', hinglish: 'hi-IN', hi: 'hi-IN', ta: 'ta-IN' };
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const RINGS_FOR = 45000;
let inCall = false;
let turn = 0;            // goes up when somebody else starts to talk; whoever talked or listened before stops
let microphone = null;
let stopRinging = null;  // only set while it rings
speechSynthesis.getVoices();  // Chrome loads its voices when somebody asks for them the first time

const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const showStatus = (text) => { $('callStatus').textContent = text; };
const showButtons = (...ids) => ['decline', 'answer', 'hangUp', 'callForm'].forEach((id) => { $(id).hidden = !ids.includes(id); });

// ---------------------------------------------------------------- ringing, picking up, hanging up
function ring() {
  if (inCall) return;
  inCall = true;
  document.querySelector('.call h2').textContent = info.brand;
  $('call').hidden = false; $('call').classList.add('ringing');
  $('caption').textContent = ''; $('callReplies').replaceChildren();
  showStatus('is calling about your order');
  showButtons('decline', 'answer');
  const sound = new AudioContext(), beep = () => {
    const tone = sound.createOscillator(), volume = sound.createGain();
    volume.gain.value = 0.08;
    tone.connect(volume).connect(sound.destination);
    tone.start(); tone.stop(sound.currentTime + 0.9);
  };
  beep();
  const every = setInterval(beep, 2500), giveUp = setTimeout(() => hangUp('missed'), RINGS_FOR);
  stopRinging = () => { clearInterval(every); clearTimeout(giveUp); sound.close(); $('call').classList.remove('ringing'); stopRinging = null; };
}

/** The server says it doesn't ring any more, e.g. because the customer picked up in another tab. */
function notRinging() {
  if (stopRinging) { stopRinging(); $('call').hidden = true; inCall = false; }
}

async function hangUp(event) {
  turn++;
  stopRinging?.(); microphone?.abort(); speechSynthesis.cancel();
  $('call').hidden = true;
  await post('/call', { event }).catch(() => {});
  await refresh().catch(() => {});
  inCall = false;
}

$('decline').onclick = () => hangUp('declined');
$('hangUp').onclick = () => hangUp('ended');
$('answer').onclick = async () => {
  stopRinging();
  showButtons('hangUp', 'callForm');
  try { await talk(await post('/call', { event: 'answered' })); } catch { hangUp('ended'); }
};
$('callForm').onsubmit = (e) => { e.preventDefault(); const text = $('callText').value.trim(); if (text) answer(text); };

// ---------------------------------------------------------------- we talk, they answer, until it is settled
async function talk(texts) {
  const mine = ++turn;
  await refresh();  // the chat behind the call shows the same messages
  const lines = forTheEar(texts.join('\n'));
  $('caption').textContent = lines.join('\n');
  suggest($('callReplies'), [...$('replies').children].map((button) => button.textContent), answer);
  showStatus('is talking');
  const language = VOICE[info.language], voice = speechSynthesis.getVoices().find((v) => v.lang.replace('_', '-') === language);
  if (!voice && info.language !== 'en') {  // Chrome on Windows has no Tamil voice, for example
    showStatus('This browser has no voice for your language. Please read:');
    await wait(Math.min(8000, texts.join().length * 40));
  } else {
    for (const line of lines) if (mine === turn) await readOut(line, language, voice);
  }
  if (mine !== turn) return;
  if (info.mode === 'agent' && ['AWAITING_REPLY', 'COLLECTING', 'CONFIRMING'].includes(info.state)) return listen();
  await wait(1500);
  if (mine === turn) hangUp('ended');
}

/** Sentences without emoji and without "Reply STOP". Nobody can "reply YES" on the phone, so they "say YES". */
function forTheEar(text) {
  return text.replace(/\p{Extended_Pictographic}\uFE0F?|ORD-| \/ (YES|NO)/gu, '').replace(/Reply/g, 'Say').replace(/भेजें|लिखें/g, 'बोलें').replace(/அனுப்பு/g, 'சொல்லு')
    .split(/\n|(?<=[.?।])\s/).filter((line) => line.trim() && !line.includes('STOP'));
}

function readOut(line, lang, voice) {
  return new Promise((done) => {
    speechSynthesis.speak(Object.assign(new SpeechSynthesisUtterance(line), { lang, voice, onend: done, onerror: done }));
    setTimeout(done, 3000 + line.length * 150);  // some browsers forget to say that they have finished
  });
}

function listen(again = true) {
  if (!Recognition) return showStatus('Please type or tap your answer');
  const mine = turn;
  let heard = '';
  showStatus('is listening. Please speak');
  microphone = Object.assign(new Recognition(), { lang: VOICE[info.language], interimResults: true });
  microphone.onresult = (e) => { heard = [...e.results].map((r) => r[0].transcript).join(' '); $('callText').value = heard; };
  microphone.onerror = (e) => { if (e.error !== 'no-speech') again = false; };  // no microphone, or not allowed to use it
  microphone.onend = () => {
    if (mine !== turn) return;
    if (heard) answer(heard); else if (again) listen(false); else showStatus('I can\'t hear you. Please type or tap your answer');
  };
  microphone.start();
}

/** The customer said, typed or tapped something. */
async function answer(text) {
  turn++;
  microphone?.abort(); speechSynthesis.cancel();
  $('callText').value = ''; $('callReplies').replaceChildren(); $('caption').textContent = `"${text}"`;
  showStatus('One moment');
  try { await talk(await post('/messages', { text })); } catch { showStatus('That did not go through. Please try again'); }
}
