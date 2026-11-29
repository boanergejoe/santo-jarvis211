/* S.A.N.T.O mobile core — the phone client.
   Served from /core.js by dashboard/server.py, same origin as the API,
   so no CORS exception is needed. JSON messages are versioned envelopes from
   dashboard/protocol.py; binary frames are PCM16 mono 16 kHz audio.

   There is ONE socket: /ws/phone. It carries commands/events as JSON and audio
   in both directions. The microphone is a track on that socket, never a second
   connection. /ws and /ws/phone-audio remain server-side for older installs. */
'use strict';

// ── Session and device identity ─────────────────────────────────────────────
// Tokens are mutable: a 401 refreshes them from the persistent device token,
// while device_id stays the same so mute/wake settings survive a refresh.
let _authToken  = sessionStorage.getItem('santo_token');
let _sessionKey = sessionStorage.getItem('santo_key');
const _deviceToken = localStorage.getItem('santo_device_token') || '';
let _deviceId   = localStorage.getItem('santo_device_id') || '';

if (!_deviceId) {
  try { _deviceId = 'd-' + crypto.randomUUID().slice(0, 12); }
  catch (_) { _deviceId = 'd-' + Math.random().toString(36).slice(2, 14); }
  localStorage.setItem('santo_device_id', _deviceId);
}
if (!_authToken) location.replace('/login');

const _localHost = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
const _secureOrigin = window.isSecureContext === true || _localHost;
// Unencrypted commands are refused by default on a remote HTTP page. A user
// can explicitly opt in for the current page only — nothing is persisted.
let _allowInsecure = false;
function _commandsAllowed() { return _secureOrigin || _allowInsecure; }

function _authHeader() { return { 'Authorization': `Bearer ${_authToken}` }; }
function _noStore() { return { 'Cache-Control': 'no-store' }; }

// Every network call has a deadline. A fetch that hangs forever on a sleeping
// computer or a half-connected network is indistinguishable from a frozen app;
// the deadline lets the caller show a real "not sent" state and offer a retry.
const _FETCH_TIMEOUT_MS = 10000;
const _DOWNLOAD_TIMEOUT_MS = 30000;

async function _timedRequest(url, opts = {}, read = 'response',
                             ms = _FETCH_TIMEOUT_MS) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), ms);
  try {
    const r = await fetch(url, Object.assign({}, opts, { signal: ctl.signal }));
    let data = null;
    if (read === 'json') {
      try { data = await r.json(); } catch (_) { data = null; }
    } else if (read === 'blob') {
      data = await r.blob();
    } else if (read === 'text') {
      data = await r.text();
    }
    return { response: r, data };
  } catch (_) {
    // Abort, DNS failure and offline all arrive here. Callers must surface it.
    return { response: null, data: null, failed: true };
  } finally {
    clearTimeout(timer);
  }
}

async function _authFetch(url, opts = {}, read = 'response',
                          ms = _FETCH_TIMEOUT_MS) {
  const send = () => _timedRequest(url, Object.assign({}, opts, {
    headers: Object.assign({}, _noStore(), opts.headers, _authHeader()),
  }), read, ms);
  let out = await send();
  if (out.response && out.response.status === 401 && await _refreshSession()) {
    out = await send();
  }
  return out;
}

let _refreshing = null;
async function _refreshSession() {
  if (!_deviceToken) return false;
  if (!_refreshing) {
    _refreshing = (async () => {
      const out = await _timedRequest('/api/device-login', {
        method: 'POST',
        headers: Object.assign({ 'Content-Type': 'application/json' }, _noStore()),
        body: JSON.stringify({ device_token: _deviceToken }),
      }, 'json', 8000);
      const r = out.response;
      const d = out.data;
      if (!r || !r.ok || !d || !d.ok || !d.token) return false;
      _authToken  = d.token;
      _sessionKey = d.key || _sessionKey;
      sessionStorage.setItem('santo_token', _authToken);
      sessionStorage.setItem('santo_key', _sessionKey);
      await _initCrypto(_sessionKey);
      // A renewed pairing key may fix encryption; repaint badge and notice.
      if (typeof _paintEncryptionNotice === 'function') _paintEncryptionNotice();
      return true;
    })().finally(() => { _refreshing = null; });
  }
  return _refreshing;
}

// ── AES-256-GCM encryption (Web Crypto) ─────────────────────────────────────
// PBKDF2 at 200k rounds turns an eight-character pairing key into a real key.
// crypto.subtle only exists in a secure context; when it is absent the badge
// says NO ENC and commands are blocked until the user opts in explicitly.
const _AES_SALT   = 'SANTO-DASHBOARD-v1';
const _KDF_ROUNDS = 200000;
let _aesKey = null;

async function _initCrypto(key) {
  if (!key || !window.crypto || !crypto.subtle) return false;
  try {
    const enc  = new TextEncoder();
    const base = await crypto.subtle.importKey(
      'raw', enc.encode(key), 'PBKDF2', false, ['deriveKey']);
    _aesKey = await crypto.subtle.deriveKey(
      { name: 'PBKDF2', salt: enc.encode(_AES_SALT),
        iterations: _KDF_ROUNDS, hash: 'SHA-256' },
      base, { name: 'AES-GCM', length: 256 }, false, ['encrypt']);
    return true;
  } catch (_) { return false; }
}

async function _encrypt(plaintext) {
  if (!_aesKey) return null;
  try {
    const nonce = crypto.getRandomValues(new Uint8Array(12)); // never reused
    const ct    = new Uint8Array(await crypto.subtle.encrypt(
      { name: 'AES-GCM', iv: nonce },
      _aesKey, new TextEncoder().encode(plaintext)));
    const out = new Uint8Array(nonce.length + ct.length);
    out.set(nonce, 0);
    out.set(ct, nonce.length);
    let bin = '';
    for (const b of out) bin += String.fromCharCode(b);
    return btoa(bin);
  } catch (_) { return null; }
}

// ── Layout primitives ───────────────────────────────────────────────────────
const feed  = document.getElementById('feed');
const pill  = document.getElementById('pill');
const stTxt = document.getElementById('st');
const wake  = document.getElementById('wake');
const inp   = document.getElementById('inp');
const sendBtn = document.getElementById('send-btn');
const avatar = window.SantoAvatar || null;
const panel = document.getElementById('assistant-panel');
const panelKind = document.getElementById('panel-kind');
const panelBody = document.getElementById('panel-body');

/* Browser chrome and the on-screen keyboard change the *visual* viewport on
   mobile without changing window.innerHeight. One CSS variable drives the
   shell height so the footer — input and send button — stays above the
   keyboard instead of being pushed off the bottom. */
const _vv = window.visualViewport || null;
function _syncViewport() {
  const h = _vv ? Math.min(_vv.height, window.innerHeight || _vv.height) : window.innerHeight;
  if (h > 0) document.documentElement.style.setProperty('--app-h', Math.round(h) + 'px');
}
_syncViewport();
if (_vv) {
  _vv.addEventListener('resize', _syncViewport, { passive: true });
  _vv.addEventListener('scroll', _syncViewport, { passive: true });
}
window.addEventListener('resize', _syncViewport, { passive: true });
window.addEventListener('orientationchange', () => setTimeout(_syncViewport, 120));
if (window.ResizeObserver && inp) {
  new ResizeObserver(() => _syncViewport()).observe(inp);
}

// ── Chat rendering ──────────────────────────────────────────────────────────
// `linkState` is the socket's condition; `remoteState` is what the desktop
// says it is doing. Both are shown in text, not only by a colour.
const _linkLabels = {
  active: 'Connected', connecting: 'Connecting', reconnecting: 'Reconnecting',
  offline: 'Offline', expired: 'Session expired',
  server_unavailable: 'Computer unreachable',
};
const _remoteLabels = {
  active: 'Active', sleeping: 'Sleeping', offline: 'Offline',
  listening: 'Listening', thinking: 'Thinking', speaking: 'Speaking',
  researching: 'Researching', engineering: 'Engineering',
  executing: 'Executing', error: 'Error'
};
const _asleepStates = ['sleeping', 'offline'];
let _linkState = 'connecting';
let _remoteState = 'active';

function _paintStatus() {
  const bad = ['offline', 'reconnecting', 'expired', 'server_unavailable'].includes(_linkState);
  const live = _linkState === 'active';
  const asleep = _asleepStates.includes(_remoteState);
  const text = live ? (_remoteLabels[_remoteState] || _remoteState)
                    : (_linkLabels[_linkState] || _linkState);
  pill.className = 'pill' + (live && !asleep ? ' on' : bad ? ' warn' : '');
  pill.setAttribute('aria-label', 'Connection status: ' + text);
  if (stTxt) stTxt.textContent = text;
  // WAKE is for the sleeping gate only — a tool being busy is not asleep.
  if (wake) wake.classList.toggle('show', live && asleep);
  if (avatar && avatar.setState) avatar.setState(live ? _remoteState : _linkState);
}
function setLink(s) { _linkState = s; _paintStatus(); }
function setStatus(s) {
  if (['connecting', 'reconnecting', 'offline'].includes(s)) setLink(s);
  else {
    _remoteState = s;
    if (s === 'active' || s === 'sleeping') setLink('active');
    else _paintStatus();
  }
}
_paintStatus();

function _trimFeed() {
  while (feed.children.length > 300) feed.removeChild(feed.firstChild);
}
function append(speaker, text) {
  const d = document.createElement('div');
  d.className = 'msg ' + (speaker === 'santo' ? 'msg-j' : 'msg-u');
  const lbl = document.createElement('div');
  lbl.className = 'lbl';
  lbl.textContent = speaker === 'santo' ? 'Santo' : 'You';
  d.appendChild(lbl);
  const body = document.createElement('div');
  body.textContent = String(text);
  d.appendChild(body);
  feed.appendChild(d);
  _trimFeed();
  feed.scrollTop = feed.scrollHeight;
  return d;
}
function sys(text) {
  const d = document.createElement('div');
  d.className = 'msg msg-sys'; d.textContent = text;
  feed.appendChild(d);
  _trimFeed();
  feed.scrollTop = feed.scrollHeight;
  return d;
}
function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;')
    .replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
let _toastTimer;
function toast(msg) {
  const t = document.getElementById('toast');
  if (!t) return;
  t.textContent = msg; t.classList.add('show');
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => t.classList.remove('show'), 2800);
}

// A persistent, actionable message used for insecure origins, unreachable
// servers, pending PWA updates and mic setup. Text carries the state — colour
// is never the only signal.
function notice(title, text, actionLabel, action) {
  const d = document.createElement('div');
  d.className = 'notice';
  const h = document.createElement('strong');
  h.textContent = title;
  const p = document.createElement('div');
  p.textContent = text;
  d.append(h, p);
  if (actionLabel) {
    const b = document.createElement('button');
    b.type = 'button'; b.textContent = actionLabel;
    b.onclick = () => { try { action(); } catch (_) {} };
    d.appendChild(b);
  }
  feed.appendChild(d);
  feed.scrollTop = feed.scrollHeight;
  return d;
}

// ── Assistant audio playback ────────────────────────────────────────────────
// Binary frames arrive on /ws/phone. Frames are scheduled against the audio
// clock rather than fired immediately, so jitter does not make speech choppy.
// A bounded queue and a hard time limit stop a slow connection from building
// an ever-growing backlog or a permanent delay.
let _audioMeta = { sample_rate: 16000, channels: 1, sample_width: 2, codec: 'pcm16' };
let _playCtx = null;
let _playQueue = [];               // frames waiting for a running AudioContext
let _scheduled = [];               // { src, until } already on the timeline
let _nextPlayTime = 0;
let _muted = localStorage.getItem('santo_muted') === '1';
const AUDIO_MAX_BACKLOG_S = 0.9;

function _ensurePlayCtx() {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  if (!_playCtx) {
    try { _playCtx = new AC(); } catch (_) { return null; }
    _playCtx.addEventListener?.('statechange', () => {
      if (_playCtx && _playCtx.state === 'running') _flushAudio();
    });
  }
  if (_playCtx.state === 'suspended') _playCtx.resume().catch(() => {});
  return _playCtx;
}

function _resample(pcm, srcRate, dstRate) {
  if (srcRate === dstRate) {
    const out = new Float32Array(pcm.length);
    for (let i = 0; i < pcm.length; i++) out[i] = pcm[i] / 32768;
    return out;
  }
  const out = new Float32Array(Math.max(1, Math.round(pcm.length * dstRate / srcRate)));
  for (let i = 0; i < out.length; i++) {
    const idx = Math.min(pcm.length - 1, Math.floor(i * srcRate / dstRate));
    out[i] = pcm[idx] / 32768;
  }
  return out;
}

function _dropScheduled(ctx) {
  // Stop sources queued far into the future; already-playing audio is left
  // alone so a recovery does not click mid-word.
  const now = ctx.currentTime;
  for (const item of _scheduled) {
    if (item.until > now + 0.08) {
      try { item.src.stop(); } catch (_) {}
    }
  }
  _scheduled = _scheduled.filter(item => item.until <= now + 0.08);
  _nextPlayTime = now + 0.03;
}

function _schedule(ctx, data) {
  if (!data.length) return;
  const dur = data.length / ctx.sampleRate;
  const now = ctx.currentTime;
  if (_nextPlayTime < now) _nextPlayTime = now + 0.02;
  if (_nextPlayTime - now > AUDIO_MAX_BACKLOG_S) {
    _dropScheduled(ctx);
    sys('Audio was behind — skipping old speech.');
  }
  const buf = ctx.createBuffer(1, data.length, ctx.sampleRate);
  buf.copyToChannel(data, 0);
  const src = ctx.createBufferSource();
  src.buffer = buf;
  src.connect(ctx.destination);
  src.start(_nextPlayTime);
  _scheduled.push({ src, until: _nextPlayTime + dur });
  _nextPlayTime += dur;
  src.onended = () => {
    _scheduled = _scheduled.filter(item => item.src !== src);
  };
}

function _flushAudio() {
  const ctx = _playCtx;
  if (!ctx || ctx.state !== 'running') return;
  const frames = _playQueue;
  _playQueue = [];
  for (const frame of frames) _schedule(ctx, frame);
}

function playAssistantAudio(buf) {
  if (_muted || !buf || buf.byteLength < 2) return;
  const ctx = _ensurePlayCtx();
  if (!ctx) return;
  const pcm = new Int16Array(buf);
  // Drive the on-screen head from the same PCM that is about to be spoken.
  // A 20 ms frame at 16 kHz is small; sampling every 8th value is plenty for
  // a mouth-openness level and keeps this cheap on an older phone.
  let energy = 0, samples = 0;
  for (let i = 0; i < pcm.length; i += 8) {
    const v = pcm[i] / 32768;
    energy += v * v; samples++;
  }
  if (avatar && avatar.speak) {
    const level = samples ? Math.min(1, Math.sqrt(energy / samples) * 3.4) : 0;
    avatar.speak(level, 0.5 + level * 0.3);
  }
  const rate = Number(_audioMeta.sample_rate) || 16000;
  const out = _resample(pcm, rate, ctx.sampleRate);
  if (ctx.state !== 'running') {
    _playQueue.push(out);
    // Keep at most ~1 second buffered before the first user gesture.
    let queued = _playQueue.reduce((n, f) => n + f.length, 0) / ctx.sampleRate;
    while (queued > 1 && _playQueue.length > 1) {
      queued -= _playQueue.shift().length / ctx.sampleRate;
    }
    return;
  }
  _schedule(ctx, out);
}

['pointerdown', 'keydown', 'touchend'].forEach(ev =>
  window.addEventListener(ev, () => { _ensurePlayCtx(); _flushAudio(); },
    { passive: true }));

function _paintMute() {
  const b = document.getElementById('spk-btn');
  if (!b) return;
  b.textContent = _muted ? '🔇' : '🔊';
  b.title = _muted ? 'Unmute assistant voice on this phone' : 'Mute assistant voice on this phone';
  b.setAttribute('aria-label', b.title);
  b.setAttribute('aria-pressed', String(_muted));
  b.classList.toggle('recording', _muted);
}
function toggleMute() {
  _muted = !_muted;
  localStorage.setItem('santo_muted', _muted ? '1' : '0');
  _paintMute();
  if (_muted) {
    _playQueue = [];
    if (_playCtx) _dropScheduled(_playCtx);
  }
  const sent = _sendControl(_muted ? 'mute' : 'unmute');
  toast(_muted ? 'Assistant voice muted on this device' : 'Assistant voice on');
  if (!sent) sys('Mute saved on this phone — it will apply when connected.');
}
_paintMute();

// ── Irreversible-action confirmation (mirrors the desktop HUD) ──────────────
let _confirmEl = null;
let _confirmKey = '';
let _confirmTimer = null;
let _confirmState = null;
let _confirmRetry = null;
let _confirmAccepted = false;

function _dismissConfirm() {
  clearTimeout(_confirmTimer);
  _confirmTimer = null;
  if (_confirmEl && _confirmEl.parentNode) _confirmEl.remove();
  _confirmEl = null;
  _confirmKey = '';
  _confirmState = null;
  _confirmRetry = null;
}
function _confirmFailed() {
  if (!_confirmEl) return;
  if (_confirmState) {
    _confirmState.textContent = 'Not sent — no connection. Tap RETRY when connected.';
  }
  if (_confirmRetry) _confirmRetry.style.display = '';
}
function _answerConfirm(accepted) {
  const key = _confirmKey;
  if (!key) return;
  if (sock && sock.readyState === 1) {
    try {
      sock.send(JSON.stringify({ v: 1, type: 'confirm_response', key, accepted }));
      _dismissConfirm();
      return;
    } catch (_) { /* fall through to the visible retry state */ }
  }
  _confirmAccepted = !!accepted;
  _confirmFailed();
  sys('Connection lost — that confirmation could not be sent.');
}
function _showConfirm(m) {
  _dismissConfirm();
  const key = m.key || '';
  _confirmKey = key;
  const card = document.createElement('div');
  card.className = 'confirm-card';
  card.setAttribute('role', 'alertdialog');
  card.setAttribute('aria-label', m.title || 'Confirm action');
  const title = document.createElement('div');
  title.className = 'confirm-title';
  title.textContent = '⚠️ ' + (m.title || 'Confirm action');
  const detail = document.createElement('div');
  detail.className = 'confirm-detail';
  detail.textContent = m.detail || '';
  const state = document.createElement('div');
  state.className = 'confirm-state';
  const row = document.createElement('div');
  row.className = 'confirm-row';
  const no = document.createElement('button');
  no.className = 'confirm-btn'; no.type = 'button'; no.textContent = 'CANCEL';
  no.onclick = () => _answerConfirm(false);
  const yes = document.createElement('button');
  yes.className = 'confirm-btn confirm-yes'; yes.type = 'button'; yes.textContent = 'CONFIRM';
  yes.onclick = () => _answerConfirm(true);
  const retry = document.createElement('button');
  retry.className = 'confirm-btn confirm-retry'; retry.type = 'button';
  retry.textContent = 'RETRY'; retry.style.display = 'none';
  retry.onclick = () => _answerConfirm(_confirmAccepted);
  row.append(no, yes, retry);
  card.append(title, detail, state, row);
  feed.appendChild(card);
  feed.scrollTop = feed.scrollHeight;
  _confirmEl = card;
  _confirmState = state;
  _confirmRetry = retry;
  yes.focus({ preventScroll: true });
  const secs = Math.max(10, Number(m.timeout) || 90);
  _confirmTimer = setTimeout(() => {
    if (_confirmKey === key) { _dismissConfirm(); sys('Confirmation timed out.'); }
  }, secs * 1000);
}

// ── Rich assistant panels mirrored from the desktop board ───────────────────
// Plugins on the PC call player.show_content / show_review / show_quiz. Those
// signals now reach the phone too, so the APK is a full assistant console:
// voice, text, files, confirmation, rich output and quizzes — not just a mic.
let _quiz = null;

function _clear(node) {
  while (node && node.firstChild) node.removeChild(node.firstChild);
}
function _openPanel(kind) {
  if (!panel || !panelBody) return;
  panel.hidden = false;
  if (panelKind) panelKind.textContent = String(kind || 'assistant').toUpperCase();
  _clear(panelBody);
  if (avatar && avatar.glance) avatar.glance(0.0, -0.85, 1.3);
}
function closePanel() {
  if (panel) panel.hidden = true;
  _clear(panelBody);
  _quiz = null;
  sys('Assistant panel closed.');
}

function _renderContent(m) {
  _openPanel(m.kind || 'content');
  const title = document.createElement('div');
  title.className = 'panel-title'; title.textContent = m.title || 'S.A.N.T.O';
  const body = document.createElement('div');
  body.className = 'panel-body'; body.textContent = m.text || '';
  panelBody.append(title, body);
}

function _renderReview(m) {
  _openPanel(m.kind || 'review');
  const title = document.createElement('div');
  title.className = 'panel-title'; title.textContent = m.title || 'Review';
  const summary = document.createElement('div');
  summary.className = 'panel-body'; summary.textContent = m.summary || '';
  panelBody.append(title, summary);
  for (const f of (Array.isArray(m.findings) ? m.findings : [])) {
    const item = document.createElement('div');
    const sev = String((f && f.severity) || 'note').toLowerCase();
    item.className = 'panel-finding ' + (['serious', 'caution', 'note'].includes(sev) ? sev : 'note');
    const tag = document.createElement('div');
    tag.className = 'sev'; tag.textContent = sev;
    item.appendChild(tag);
    if (f && f.heading) {
      const h = document.createElement('div');
      h.className = 'panel-title'; h.textContent = f.heading;
      item.appendChild(h);
    }
    if (f && f.detail) {
      const d = document.createElement('div');
      d.className = 'panel-body'; d.textContent = f.detail;
      item.appendChild(d);
    }
    if (f && f.suggestion) {
      const s = document.createElement('div');
      s.className = 'panel-note'; s.textContent = '→ ' + f.suggestion;
      item.appendChild(s);
    }
    panelBody.appendChild(item);
  }
  const unclear = Array.isArray(m.unclear) ? m.unclear : [];
  if (unclear.length) {
    const u = document.createElement('div');
    u.className = 'panel-body';
    u.textContent = '\nUnclear: ' + unclear.map(String).join('; ');
    panelBody.appendChild(u);
  }
}

function _renderQuiz(m) {
  const questions = Array.isArray(m.questions) ? m.questions : [];
  if (!questions.length) { sys('The quiz arrived with no questions.'); return; }
  _quiz = {
    topic: String(m.topic || 'quiz'),
    questions: questions, i: 0, results: [], answered: false,
  };
  _openPanel(m.kind || 'quiz');
  _quizRender();
}

function _quizRender() {
  if (!_quiz || !panelBody) return;
  const q = _quiz.questions[_quiz.i] || {};
  _quiz.answered = false;
  _clear(panelBody);
  const count = document.createElement('div');
  count.className = 'panel-count';
  count.textContent = _quiz.topic.toUpperCase() + '  ·  ' +
    (_quiz.i + 1) + ' / ' + _quiz.questions.length;
  const question = document.createElement('div');
  question.className = 'panel-q'; question.textContent = q.question || '';
  panelBody.append(count, question);

  const opts = Array.isArray(q.options) ? q.options : [];
  if (opts.length) {
    for (const text of opts) {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'panel-opt';
      b.textContent = String(text);
      b.onclick = () => _quizSubmit(String(text));
      panelBody.appendChild(b);
    }
  } else {
    const row = document.createElement('div');
    row.className = 'panel-typed';
    const field = document.createElement('input');
    field.type = 'text'; field.placeholder = 'your answer';
    field.setAttribute('aria-label', 'Your answer');
    const send = document.createElement('button');
    send.type = 'button'; send.textContent = 'ANSWER';
    send.onclick = () => _quizSubmit(field.value);
    field.addEventListener('keydown', e => {
      if (e.key === 'Enter') { e.preventDefault(); _quizSubmit(field.value); }
    });
    row.append(field, send);
    panelBody.appendChild(row);
    field.focus({ preventScroll: true });
  }
}

function _quizSubmit(givenRaw) {
  if (!_quiz || _quiz.answered) return;
  _quiz.answered = true;
  const q = _quiz.questions[_quiz.i] || {};
  const given = String(givenRaw == null ? '' : givenRaw).trim();
  const norm = s => String(s == null ? '' : s).trim().toLowerCase();
  const opts = Array.isArray(q.options) ? q.options : [];
  // Multiple choice can be marked here. Typed answers are sent to the
  // assistant for judgement — a phone-side string compare would be wrong.
  const verdict = opts.length ? norm(given) === norm(q.answer) : null;
  _quiz.results.push({
    question: String(q.question || ''), type: String(q.type || ''),
    given: given, answer: String(q.answer || ''), correct: verdict,
  });
  for (const el of panelBody.querySelectorAll('.panel-opt, .panel-typed input, .panel-typed button')) {
    el.disabled = true;
  }
  const note = document.createElement('div');
  note.className = 'panel-note';
  note.style.whiteSpace = 'pre-wrap';
  note.textContent = verdict === true ? '✓ correct'
    : verdict === false ? '✕ expected: ' + (q.answer || '')
    : '… noted — S.A.N.T.O will judge this one';
  if (q.note) note.textContent += '\n' + q.note;
  panelBody.appendChild(note);

  const next = document.createElement('button');
  next.type = 'button'; next.className = 'panel-opt';
  next.textContent = _quiz.i >= _quiz.questions.length - 1 ? 'FINISH  →' : 'NEXT  →';
  next.onclick = _quizNext;
  panelBody.appendChild(next);
}

function _quizNext() {
  if (!_quiz) return;
  if (_quiz.i >= _quiz.questions.length - 1) _quizFinish();
  else { _quiz.i += 1; _quizRender(); }
}

function _quizFinish() {
  if (!_quiz) return;
  const topic = _quiz.topic, results = _quiz.results;
  const right = results.filter(r => r.correct === true).length;
  const unsure = results.filter(r => r.correct === null).length;
  const lines = ['[QUIZ_DONE] topic=' + topic + ' | auto-marked ' +
    right + '/' + results.length + ' correct' +
    (unsure ? ', ' + unsure + ' still need your marking' : '')];
  results.forEach((r, i) => {
    const state = r.correct === true ? 'correct'
      : r.correct === false ? 'wrong' : 'NEEDS MARKING';
    lines.push((i + 1) + '. [' + r.type + '] ' + r.question +
      ' | they answered: ' + (r.given || '(blank)') +
      ' | expected: ' + r.answer + ' | ' + state);
  });
  lines.push('Mark every NEEDS MARKING answer yourself, then tell them how they ' +
    'did in their own language — score, what they got wrong and why.');
  const msg = lines.join('\n');
  closePanel();
  const card = append('user', 'Quiz results');
  _sendCommand(msg, card);   // same channel a desktop quiz result uses
}

// ── Unified socket: tickets, reconnect, heartbeat, protocol events ──────────
let sock = null;
let _retryTimer = null;
let _retryDelay = 1000;
let _connectFails = 0;
let _connecting = false;
let _lastPong = Date.now();
let _unreachableNotice = null;

function _sendControl(action) {
  if (sock && sock.readyState === 1) {
    try {
      sock.send(JSON.stringify({ v: 1, type: 'control', device_id: _deviceId, action }));
      return true;
    } catch (_) { /* the socket closed between check and send */ }
  }
  return false;
}

/* A short-lived, one-time ticket keeps the bearer token out of the WebSocket
   URL. Discovery is awaited BEFORE the first socket: it tells us whether this
   desktop is an older build that lacks ticket support. A current desktop that
   merely fails to issue a ticket must never cause the token to be placed in a
   URL — we retry the ticket instead. */
const _discoveryReady = (async () => {
  const out = await _timedRequest(
    '/api/discovery', { headers: _noStore() }, 'json', 3000);
  if (!out.response || !out.response.ok || !out.data) return null;
  const d = out.data;
  if (d.audio && d.audio.sample_rate) _audioMeta = d.audio;
  return d;
})();

let _ticketRouteMissing = false;
let _legacyWsWarned    = false;
let _ticketFailWarned  = false;

async function _wsTicket() {
  const out = await _authFetch('/api/ws-ticket', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
  }, 'json', 8000);
  const r = out.response;
  if (!r) return '';
  _ticketRouteMissing = (r.status === 404 || r.status === 405);
  if (!r.ok) return '';
  return (out.data && out.data.ticket) || '';
}
function _legacySocketAllowed(discovery) {
  return !!(discovery && discovery.features && discovery.features.ws_tickets === false)
    || _ticketRouteMissing;
}
function _socketUrl(ticket) {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  const auth = ticket
    ? `ticket=${encodeURIComponent(ticket)}`
    : `token=${encodeURIComponent(_authToken)}`;
  return `${proto}://${location.host}/ws/phone?${auth}&device_id=${encodeURIComponent(_deviceId)}`;
}

async function connect() {
  if (_connecting || (sock && (sock.readyState === 0 || sock.readyState === 1))) return;
  _connecting = true;
  clearTimeout(_retryTimer);
  setLink(navigator.onLine === false ? 'offline' : 'connecting');
  const discovery = await _discoveryReady;
  if (navigator.onLine === false) {
    // No network: stay visibly offline and wait for the browser's online event
    // instead of burning through ticket requests against a dead LAN.
    setLink('offline');
    _connecting = false;
    _scheduleReconnect();
    return;
  }
  const ticket = await _wsTicket();
  if (ticket) _ticketFailWarned = false;
  if (!ticket) {
    if (_legacySocketAllowed(discovery)) {
      if (!_legacyWsWarned) {
        _legacyWsWarned = true;
        sys('Legacy desktop detected — using the older socket session method. '
          + 'Update the desktop app for one-time tickets.');
      }
    } else {
      // Compatible server, transient ticket failure. Retrying is cheap;
      // leaking the bearer token into a URL is not.
      if (!_ticketFailWarned) {
        _ticketFailWarned = true;
        sys('Secure session ticket unavailable — retrying without the token in the URL.');
      }
      setLink(navigator.onLine === false ? 'offline' : 'reconnecting');
      _connecting = false;
      _scheduleReconnect();
      return;
    }
  }
  if (sock && (sock.readyState === 0 || sock.readyState === 1)) { _connecting = false; return; }
  let ws;
  try { ws = new WebSocket(_socketUrl(ticket)); }
  catch (_) { _connecting = false; _scheduleReconnect(); return; }
  sock = ws;
  ws.binaryType = 'arraybuffer';

  ws.onopen = () => {
    _connecting = false;
    _connectFails = 0;
    _retryDelay = 1000;
    _lastPong = Date.now();
    if (_unreachableNotice) { _unreachableNotice.remove(); _unreachableNotice = null; }
    setLink('active');
    sys('Remote session active.');
    ws.send(JSON.stringify({
      v: 1, type: 'hello', device_id: _deviceId,
      device_name: navigator.userAgent.includes('Android') ? 'Android' : 'Remote',
    }));
    // Mute is per-device on the desktop. A restarted desktop loses that
    // setting, so re-announce the phone's choice on every fresh session.
    _sendControl(_muted ? 'mute' : 'unmute');
    // The microphone is user intent, not a property of one socket. If it was
    // live when the old socket died, it is still capturing; tell the new
    // session about it instead of forcing the user to tap the button again.
    _resumeVoice('Voice resumed after reconnect.');
    toast('Connected to S.A.N.T.O');
  };

  ws.onclose = (e) => {
    if (sock !== ws) return;
    sock = null;
    _connecting = false;
    _confirmFailed(); // keep the answer card so it can be retried after reconnect
    // Keep the mic and its tracks alive across a drop. _micFrame already
    // ignores frames while there is no open socket, so audio is simply not
    // forwarded until the new session is ready; _resumeVoice() re-announces it.
    if (_voice.active || _voice.starting || _voice.wantActive) {
      _voice.paused = true;
      if (_voice.active) sys('Connection lost — voice will resume when reconnected.');
    }
    if (e.code === 4001 || e.code === 4003) {
      setLink('expired');
      sys('Session expired — renewing…');
      _refreshSession().then(ok => {
        if (!ok) {
          sys('Session could not be renewed. Pair again.');
          location.replace('/login');
          return;
        }
        connect();
      });
      return;
    }
    if (navigator.onLine === false) {
      setLink('offline');
      sys('Device offline. Commands will fail until the network returns.');
    } else {
      _connectFails += 1;
      if (_connectFails >= 3) {
        setLink('server_unavailable');
        if (!_unreachableNotice) {
          _unreachableNotice = notice(
            'Computer not reachable',
            'S.A.N.T.O may be asleep or closed. Start it on the computer, then retry.',
            'RETRY', () => { _connectFails = 0; connect(); });
        }
      } else {
        setLink('reconnecting');
        sys('Connection lost — retrying in a moment…');
      }
    }
    _scheduleReconnect();
  };

  ws.onerror = () => { if (sock === ws && ws.readyState < 2) { try { ws.close(); } catch (_) {} } };

  ws.onmessage = (e) => {
    if (typeof e.data !== 'string') { playAssistantAudio(e.data); return; }
    let m;
    try { m = JSON.parse(e.data); } catch (_) { return; }
    switch (m.type) {
      case 'log':            append(m.speaker, m.text); break;
      case 'status':         setStatus(m.state); break;
      case 'wake':           sys('Wake word detected — connecting…'); break;
      case 'sys':            sys(m.text); break;
      case 'pong':           _lastPong = Date.now(); break;
      case 'file_received':  if (m.device_id !== _deviceId) _onFileReceived(m); break;
      case 'audio_format':   _audioMeta = m; break;
      case 'hello':
        if (m.device_id) {
          _deviceId = m.device_id;
          localStorage.setItem('santo_device_id', _deviceId);
        }
        break;
      case 'confirm_request': _showConfirm(m); break;
      case 'confirm_clear':
        if (!m.key || m.key === _confirmKey) _dismissConfirm();
        break;
      case 'content':        _renderContent({ ...m, kind: 'content' }); break;
      case 'graph':          _renderContent({ title: 'Knowledge graph', text: m.text || '', kind: 'content' }); break;
      case 'insights':       _renderContent({ title: 'Predictions', text: m.text || '', kind: 'content' }); break;
      case 'review':         _renderReview({ ...m, kind: 'review' }); break;
      case 'quiz':           _renderQuiz({ ...m, kind: 'quiz' }); break;
      case 'quiz_clear':     closePanel(); break;
      case 'history_clear':
        feed.replaceChildren();
        sys(m.text || 'Chat history cleared');
        if (typeof _refreshConsole === 'function') _refreshConsole(true);
        break;
      case 'console_state':
        if (typeof _renderConsole === 'function') _renderConsole(m.state || {});
        break;
      case 'error':          sys(m.error || 'Remote error.'); break;
      default: break; // unknown future types are ignored, never fatal
    }
  };
}

function _scheduleReconnect() {
  clearTimeout(_retryTimer);
  _retryTimer = setTimeout(connect, _retryDelay);
  _retryDelay = Math.min(Math.round(_retryDelay * 1.6), 30000);
}

setInterval(() => {
  if (!sock || sock.readyState !== 1) return;
  if (Date.now() - _lastPong > 90000) {
    sys('No heartbeat from the computer — reconnecting.');
    try { sock.close(); } catch (_) {}
    return;
  }
  try { sock.send(JSON.stringify({ v: 1, type: 'ping', device_id: _deviceId })); }
  catch (_) { try { sock.close(); } catch (_2) {} }
}, 25000);

window.addEventListener('online', () => {
  sys('Network back — reconnecting…');
  _connectFails = 0;
  if (!sock || sock.readyState > 1 || _linkState === 'offline') {
    clearTimeout(_retryTimer);
    _retryDelay = 1000;
    connect();
  }
});
window.addEventListener('offline', () => {
  setLink('offline');
  sys('Device offline. Commands will fail until the network returns.');
  // A browser can leave the WebSocket technically open while the network is
  // down. Close it so the online event actually starts a fresh session.
  if (sock && sock.readyState < 2) {
    try { sock.close(); } catch (_) {}
  }
});

let _encNotice = null;

function _dismissEncNotice() {
  if (_encNotice && _encNotice.parentNode) _encNotice.remove();
  _encNotice = null;
}

/* One source of truth for the badge and the warning. Every action removes the
   old notice and paints the new state, so opting in can never leave a stale
   "commands are blocked" message on screen. */
function _paintEncryptionNotice() {
  _dismissEncNotice();
  const encrypted = !!_aesKey;
  const badge = document.getElementById('enc');
  if (badge) {
    badge.className = 'enc-badge ' + (encrypted ? 'on' : 'off');
    badge.textContent = encrypted ? 'AES-GCM' : 'NO ENC';
    badge.title = encrypted ? 'Commands are encrypted' : 'Commands are not encrypted';
  }
  if (_secureOrigin && encrypted) return;

  if (!_secureOrigin && !_allowInsecure) {
    _encNotice = notice(
      'Encryption unavailable — commands blocked',
      'This page is not on HTTPS or localhost. Commands and files stay blocked '
      + 'until you explicitly allow unencrypted traffic on this network.',
      'ALLOW UNENCRYPTED',
      () => {
        _allowInsecure = true;
        sys('Unencrypted commands allowed for this page only.');
        _paintEncryptionNotice();
      }
    );
  } else if (!_secureOrigin && _allowInsecure) {
    _encNotice = notice(
      'Unencrypted mode',
      'You allowed unencrypted commands on this page. Anyone on this network '
      + 'may be able to read or change them. Use HTTPS for real security.',
      'GOT IT', () => _dismissEncNotice()
    );
  } else {
    _encNotice = notice(
      'Encryption unavailable',
      'The pairing key could not create an encryption key. Pair again from the desktop.',
      'GOT IT', () => _dismissEncNotice()
    );
  }
}

(async () => {
  if (_sessionKey) await _initCrypto(_sessionKey);
  _paintEncryptionNotice();
})();

connect();

// ── File helpers ────────────────────────────────────────────────────────────
function _fileIcon(name) {
  const ext = (name.split('.').pop() || '').toLowerCase();
  if (['jpg','jpeg','png','gif','webp','heic','heif','avif','bmp','svg'].includes(ext)) return '🖼️';
  if (['mp4','mov','avi','mkv','webm','m4v','3gp'].includes(ext))                       return '🎬';
  if (['mp3','m4a','wav','flac','aac','ogg','opus'].includes(ext))                      return '🎵';
  if (['pdf'].includes(ext))                                                             return '📋';
  if (['doc','docx','txt','md','rtf','odt'].includes(ext))                              return '📝';
  if (['xls','xlsx','csv','ods'].includes(ext))                                         return '📊';
  if (['ppt','pptx','odp'].includes(ext))                                               return '📑';
  if (['zip','rar','7z','tar','gz','bz2','xz'].includes(ext))                           return '📦';
  if (['apk','exe','dmg','deb','rpm','msi'].includes(ext))                              return '⚙️';
  return '📎';
}
function _fmtSize(bytes) {
  if (bytes < 1024)             return bytes + ' B';
  if (bytes < 1024 * 1024)     return (bytes / 1024).toFixed(1) + ' KB';
  if (bytes < 1024 ** 3)       return (bytes / 1024 / 1024).toFixed(1) + ' MB';
  return (bytes / 1024 ** 3).toFixed(2) + ' GB';
}

// Downloaded bytes go through an authenticated fetch → Blob → object URL.
// The bearer token is never placed in an href, history entry, or cache.
async function _download(name, btn) {
  if (!btn || btn.disabled) return;
  btn.disabled = true;
  btn.textContent = 'Downloading…';
  try {
    const out = await _authFetch(
      '/uploads/' + encodeURIComponent(name), {}, 'blob', _DOWNLOAD_TIMEOUT_MS);
    if (!out.response || !out.response.ok || !out.data) {
      throw new Error(out.response ? String(out.response.status) : 'offline');
    }
    const url = URL.createObjectURL(out.data);
    // The Android WebView wrapper saves blob downloads through its own bridge;
    // browsers keep the plain anchor path so nothing changes for the PWA.
    if (typeof window.__santoDownloadHook === 'function') {
      window.__santoDownloadHook(name, url);
    } else {
      const a = document.createElement('a');
      a.href = url; a.download = name; a.style.display = 'none';
      document.body.appendChild(a); a.click(); a.remove();
    }
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    btn.textContent = '⬇ Saved';
  } catch (_) {
    btn.textContent = 'Download failed — retry';
  } finally {
    btn.disabled = false;
  }
}

// ── File upload (phone → computer) ──────────────────────────────────────────
const _uploads = new Map();
function _uploadFile(file) {
  if (!_commandsAllowed()) {
    sys('File sending is blocked on an insecure page. Use HTTPS or allow unencrypted commands.');
    return;
  }
  if (file.size > 500 * 1024 * 1024) {
    sys(`${file.name} is over the 500 MB limit.`);
    return;
  }
  const id = 'fc_' + Date.now() + '_' + Math.random().toString(36).slice(2);
  const card = document.createElement('div');
  card.className = 'msg-file';
  card.id = id;
  card.innerHTML = `
    <div class="fc-icon">${_fileIcon(file.name)}</div>
    <div class="fc-meta">
      <div class="fc-lbl">Sending</div>
      <div class="fc-name">${esc(file.name)}</div>
      <div class="fc-size">${_fmtSize(file.size)}</div>
      <div class="fc-bar-wrap"><div class="fc-bar" id="${id}_bar"></div></div>
    </div>
    <div class="fc-status" id="${id}_st">0%</div>`;
  const cancel = document.createElement('button');
  cancel.type = 'button'; cancel.className = 'fc-cancel';
  cancel.textContent = 'Cancel';
  cancel.setAttribute('aria-label', `Cancel upload of ${file.name}`);
  card.appendChild(cancel);
  feed.appendChild(card);
  feed.scrollTop = feed.scrollHeight;

  const xhr = new XMLHttpRequest();
  let retried = false;              // one refresh + resend, never an infinite loop
  _uploads.set(id, xhr);
  xhr.open('POST', '/api/upload');
  xhr.setRequestHeader('Authorization', _authHeader().Authorization);
  xhr.setRequestHeader('Cache-Control', 'no-store');
  xhr.timeout = 600000;

  function finish() { _uploads.delete(id); cancel.remove(); }
  function failed(msg) {
    const bar = document.getElementById(`${id}_bar`);
    const st  = document.getElementById(`${id}_st`);
    const lbl = card.querySelector('.fc-lbl');
    if (bar) bar.style.background = '#f87171';
    if (st)  { st.textContent = 'ERR'; st.className = 'fc-status err'; }
    if (lbl) lbl.textContent = msg;
  }
  cancel.onclick = () => {
    try { xhr.abort(); } catch (_) {}
    failed('Cancelled');
    finish();
  };

  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable) return;
    const pct = Math.round(e.loaded / e.total * 100);
    const bar = document.getElementById(`${id}_bar`);
    const st  = document.getElementById(`${id}_st`);
    if (bar) bar.style.width = pct + '%';
    if (st)  st.textContent  = pct + '%';
  };
  xhr.onload = () => {
    if (xhr.status === 401 && !retried) {
      retried = true;
      const lbl = card.querySelector('.fc-lbl');
      if (lbl) lbl.textContent = 'Renewing session…';
      _refreshSession().then(ok => {
        if (!ok) { failed('Session expired — pair again'); finish(); return; }
        xhr.open('POST', '/api/upload');
        xhr.setRequestHeader('Authorization', _authHeader().Authorization);
        xhr.setRequestHeader('Cache-Control', 'no-store');
        xhr.send(_uploadBody(file));
      });
      return;
    }
    const bar  = document.getElementById(`${id}_bar`);
    const st   = document.getElementById(`${id}_st`);
    const meta = card.querySelector('.fc-meta');
    const lbl  = card.querySelector('.fc-lbl');
    if (xhr.status === 200) {
      let savedName = file.name;
      try { savedName = JSON.parse(xhr.responseText).name || file.name; } catch (_) {}
      if (bar)  { bar.style.width = '100%'; bar.style.background = 'var(--green)'; }
      if (st)   { st.textContent = '✓'; st.className = 'fc-status done'; }
      if (lbl)  lbl.textContent = 'Sent';
      if (meta) {
        const dl = document.createElement('button');
        dl.type = 'button'; dl.className = 'fc-dl';
        dl.textContent = '⬇ Download back';
        dl.setAttribute('aria-label', `Download ${savedName} back`);
        dl.onclick = () => _download(savedName, dl);
        meta.appendChild(dl);
      }
      toast('File sent!');
    } else {
      let errMsg = 'Upload failed';
      try { errMsg = JSON.parse(xhr.responseText).error || errMsg; } catch (_) {}
      failed(errMsg);
    }
    finish();
  };
  xhr.onerror = () => { failed('Connection error — try again'); finish(); };
  xhr.ontimeout = () => { failed('Upload timed out — try again'); finish(); };
  xhr.onabort = () => { failed('Cancelled'); finish(); };

  xhr.send(_uploadBody(file));
}
function _uploadBody(file) {
  const fd = new FormData();
  fd.append('file', file);
  return fd;
}
function _onFileReceived(m) {
  const card = document.createElement('div');
  card.className = 'msg-file received';
  card.innerHTML = `
    <div class="fc-icon">${_fileIcon(m.name)}</div>
    <div class="fc-meta">
      <div class="fc-lbl">Received</div>
      <div class="fc-name">${esc(m.name)}</div>
      <div class="fc-size">${_fmtSize(m.size)}</div>
    </div>
    <div class="fc-status done">✓</div>`;
  const dl = document.createElement('button');
  dl.type = 'button'; dl.className = 'fc-dl';
  dl.textContent = '⬇ Download';
  dl.setAttribute('aria-label', `Download ${m.name}`);
  dl.onclick = () => _download(m.name, dl);
  card.querySelector('.fc-meta').appendChild(dl);
  feed.appendChild(card);
  feed.scrollTop = feed.scrollHeight;
  toast('File received — tap to download');
}
const fileInp = document.getElementById('file-inp');
if (fileInp) fileInp.addEventListener('change', function () {
  Array.from(this.files).forEach(_uploadFile);
  this.value = '';
});

// ── Commands: preserve text until success, fail visibly, retry safely ──────
let _sending = false;

function _markCommand(card, state, message) {
  if (!card) return;
  card.classList.remove('msg-pending', 'msg-failed');
  const el = card.querySelector('.cmd-state');
  const retry = card.querySelector('.retry-btn');
  if (state === 'pending') {
    card.classList.add('msg-pending');
    if (el) { el.textContent = 'Sending…'; el.className = 'cmd-state'; }
    if (retry) retry.disabled = true;
  } else if (state === 'sent') {
    if (el) { el.textContent = 'Sent'; el.className = 'cmd-state'; }
    if (retry) retry.remove();
  } else {
    card.classList.add('msg-failed');
    if (el) { el.textContent = message || 'Failed'; el.className = 'cmd-state failed'; }
    if (retry) retry.disabled = false;
  }
}

async function _sendCommand(text, card) {
  if (_sending || !text) return false;
  if (!_commandsAllowed()) {
    _markCommand(card, 'failed', 'Blocked — use HTTPS or allow unencrypted commands');
    sys('Commands are blocked on this page. Open HTTPS or opt in explicitly.');
    return false;
  }
  if (navigator.onLine === false || !['active', 'sleeping'].includes(_linkState)) {
    _markCommand(card, 'failed', 'Not sent — computer is offline');
    sys('Command not sent. Nothing was queued; retry when connected.');
    return false;
  }
  _sending = true;
  if (sendBtn) sendBtn.disabled = true;
  if (avatar && avatar.setState) avatar.setState('thinking');
  _markCommand(card, 'pending');
  try {
    const enc = await _encrypt(text);
    const out = await _authFetch('/api/command', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(enc ? { enc } : { text }),
    }, 'json', 10000);
    const r = out.response;
    if (r && r.ok) {
      _markCommand(card, 'sent');
      if (inp.value.trim() === text) inp.value = '';
      inp.focus({ preventScroll: true });
      return true;
    }
    let err = r ? `Command failed (${r.status})` : 'Not sent — no connection';
    if (out.data && out.data.error) err = out.data.error;
    _markCommand(card, 'failed', err);
    sys(err);
    return false;
  } catch (_) {
    _markCommand(card, 'failed', 'Not sent — no connection');
    sys('Command not sent — no connection to the computer. Retry when connected.');
    return false;
  } finally {
    _sending = false;
    if (sendBtn) sendBtn.disabled = false;
    if (avatar && avatar.setState) avatar.setState(_remoteState);
  }
}

function doSend() {
  if (_sending) return;
  const txt = inp.value.trim();
  if (!txt) return;
  const card = append('user', txt);
  const state = document.createElement('div');
  state.className = 'cmd-state';
  state.textContent = 'Sending…';
  const retry = document.createElement('button');
  retry.type = 'button'; retry.className = 'retry-btn';
  retry.textContent = 'RETRY';
  retry.setAttribute('aria-label', 'Retry the failed command');
  retry.onclick = () => _sendCommand(txt, card);
  card.append(state, retry);
  card.classList.add('msg-pending');
  _sendCommand(txt, card);   // input is cleared only on success
}

let _wakeNotice = null;
function _wakeFailed(text) {
  if (_wakeNotice && _wakeNotice.parentNode) _wakeNotice.remove();
  _wakeNotice = notice('Wake signal failed', text, 'RETRY', () => {
    if (_wakeNotice && _wakeNotice.parentNode) _wakeNotice.remove();
    _wakeNotice = null;
    doWake();
  });
}
async function doWake() {
  if (!_commandsAllowed()) { sys('Wake blocked on an insecure page. Use HTTPS.'); return; }
  sys('Sending wake signal…');
  const out = await _authFetch('/api/wake', { method: 'POST' }, 'none', 8000);
  if (out.response && out.response.ok) {
    if (_wakeNotice && _wakeNotice.parentNode) _wakeNotice.remove();
    _wakeNotice = null;
    sys('Wake signal sent.');
    return;
  }
  _wakeFailed(out.response
    ? `The computer replied with ${out.response.status}. Start it and retry.`
    : 'The computer is not reachable. Nothing was queued; retry when it is back.');
}
if (inp) inp.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); doSend(); }
});

// Android "Share to S.A.N.T.O": prefill and let the user confirm. Support for
// PWA share targets varies by browser; this is a convenience, not a contract.
(function _handleShare() {
  const q = new URLSearchParams(location.search);
  const parts = [q.get('text'), q.get('title'), q.get('url')].filter(v => v && v.trim());
  if (parts.length) {
    inp.value = [...new Set(parts)].join(' ');
    inp.focus({ preventScroll: true });
    history.replaceState(null, '', location.pathname);
  } else if (q.get('voice') === '1') {
    toast('Tap 🎤 to start voice');
    history.replaceState(null, '', location.pathname);
  }
})();

// ── Microphone → the unified /ws/phone socket ───────────────────────────────
// One socket, binary frames up, JSON events down. No second connection and no
// token in a second URL. The send side is bounded: a slow link drops mic
// frames instead of growing a queue without limit.
const micBtn = document.getElementById('mic-btn');
const _voice = {
  // wantActive is the user's intent. It survives socket drops and tab hiding;
  // only an explicit stop, unload, permission denial or a browser that really
  // suspends the microphone clears it.
  wantActive: false, active: false, starting: false, paused: false,
  ctx: null, stream: null, node: null, src: null, sink: null,
  dropped: 0, suspendTimer: null,
};

/* Give the OS/headset a real media control for the live microphone. Browsers
   expose this differently; the try/catch keeps unsupported ones harmless. */
function _initMediaSession() {
  if (!('mediaSession' in navigator)) return;
  try {
    if (typeof MediaMetadata === 'function') {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: 'S.A.N.T.O voice', artist: 'Listening on this device',
        album: 'Remote control',
      });
    }
    navigator.mediaSession.setActionHandler('stop', () => {
      _stopVoice('Voice stopped from the device controls.');
    });
    navigator.mediaSession.setActionHandler('pause', () => {
      _stopVoice('Voice stopped from the device controls.');
    });
  } catch (_) { /* not all browsers implement these actions */ }
}
function _mediaPlaying(on) {
  if (!('mediaSession' in navigator)) return;
  try { navigator.mediaSession.playbackState = on ? 'playing' : 'paused'; }
  catch (_) {}
}
_initMediaSession();

/* A hidden tab or a locked phone can make the browser suspend the AudioContext.
   Give it a short grace period to come back on its own before tearing down the
   mic — an immediate stop would kill background capture on browsers that do
   allow it. Never touch a context we intentionally closed. */
function _recoverSuspendedAudio(ctx) {
  if (!ctx || !_voice.wantActive || _voice.ctx !== ctx) return;
  clearTimeout(_voice.suspendTimer);
  _voice.suspendTimer = setTimeout(async () => {
    if (!_voice.wantActive || _voice.ctx !== ctx) return;
    try { await ctx.resume(); } catch (_) {}
    if (ctx.state === 'running' || !_voice.wantActive || _voice.ctx !== ctx) return;
    try { await ctx.resume(); } catch (_) {}
    if (ctx.state !== 'running' && _voice.wantActive && _voice.ctx === ctx) {
      _stopVoice('Voice stopped — the browser suspended the microphone. Tap 🎤 to restart.');
    }
  }, 500);
}

/* Re-arm a live/intended mic after a reconnect or a return to the foreground.
   Only speaks when something actually had to be resumed, so normal tab
   switches do not fill the log with noise. */
function _resumeVoice(reason) {
  if (!_voice.wantActive) return;
  if (_voice.active || _voice.starting) {
    if (_voice.paused) {
      _voice.paused = false;
      _sendMicState(true);
      if (reason) sys(reason);
    }
    return;
  }
  if (reason) sys(reason);
  doMic({ resume: true });
}

function _micIdle() {
  if (!micBtn) return;
  micBtn.textContent = '🎤';
  micBtn.title = 'Voice — tap to speak';
  micBtn.setAttribute('aria-label', 'Start voice input');
  micBtn.classList.remove('recording');
}
function _f32toPcm16(f32, srcRate) {
  let s = f32;
  if (srcRate !== 16000) {
    const ratio = srcRate / 16000;
    const len   = Math.round(f32.length / ratio);
    s = new Float32Array(len);
    for (let i = 0; i < len; i++)
      s[i] = f32[Math.min(Math.round(i * ratio), f32.length - 1)];
  }
  const out = new Int16Array(s.length);
  for (let i = 0; i < s.length; i++)
    out[i] = Math.max(-32768, Math.min(32767, Math.round(s[i] * 32768)));
  return out;
}
function _sendMicState(active) {
  if (sock && sock.readyState === 1) {
    sock.send(JSON.stringify({ v: 1, type: 'mic_state', device_id: _deviceId, active }));
  }
}

// 20 ms frames at 16 kHz. Backpressure: never let bufferedAmount grow past
// ~256 KB; dropping a frame is preferable to stale speech arriving late.
let _micPbuf = [];
let _micPlen = 0;
const MIC_MAX_BUFFERED = 256 * 1024;
function _micFrame(chunk) {
  if (!_voice.active || !sock || sock.readyState !== 1) return;
  _micPbuf.push(chunk); _micPlen += chunk.length;
  while (_micPlen >= 320) {
    const out = new Int16Array(320);
    let off = 0, consumed = 0;
    while (off < 320 && _micPbuf.length) {
      const c = _micPbuf[0];
      const n = Math.min(320 - off, c.length);
      out.set(c.subarray(0, n), off);
      off += n; consumed += n;
      if (n === c.length) _micPbuf.shift();
      else _micPbuf[0] = c.subarray(n);
    }
    _micPlen -= consumed;
    if (sock.bufferedAmount > MIC_MAX_BUFFERED) {
      _voice.dropped += 1;
      if (_voice.dropped === 12) sys('Slow connection — dropping some mic frames.');
      continue;
    }
    try { sock.send(out.buffer); } catch (_) { _stopVoice('Voice stopped — send failed.'); return; }
  }
}

function _showVoiceSetup(reason) {
  if (document.getElementById('voice-setup')) return;
  const card = document.createElement('div');
  card.id = 'voice-setup';
  card.className = 'notice';
  const h = document.createElement('strong');
  h.textContent = '🎤 Voice needs a secure origin';
  const p = document.createElement('div');
  p.textContent = (reason || '') + ' Open S.A.N.T.O over HTTPS (a tunnel URL works) '
    + 'or on localhost, then allow microphone access. This page is at ' + location.origin + '.';
  card.append(h, p);
  const copy = document.createElement('button');
  copy.type = 'button'; copy.textContent = 'COPY ADDRESS';
  copy.onclick = () => {
    if (navigator.clipboard) navigator.clipboard.writeText(location.origin)
      .then(() => toast('URL copied!')).catch(() => {});
  };
  card.appendChild(copy);
  feed.appendChild(card);
  feed.scrollTop = feed.scrollHeight;
}

async function doMic(opts = {}) {
  const resume = !!opts.resume;
  if (!resume && (_voice.active || _voice.starting)) { _stopVoice('Voice stopped.'); return; }
  if (resume && (_voice.active || _voice.starting)) return;
  // Intent is set before awaiting getUserMedia so a drop/background event
  // during the permission prompt does not silently discard the request.
  _voice.wantActive = true;
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    _showVoiceSetup('This browser will not grant a microphone here.');
    return;
  }
  if (!sock || sock.readyState !== 1) {
    sys('Voice needs a live connection. Wait for Connected, then try again.');
    return;
  }
  _voice.starting = true;
  let stream = null, ctx = null;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
    try { ctx = new AudioContext({ sampleRate: 16000 }); }
    catch (_) { ctx = new AudioContext(); }
    if (ctx.state === 'suspended') await ctx.resume();
  } catch (e) {
    _voice.starting = false;
    _voice.wantActive = false;      // permission denied — do not retry forever
    if (stream) stream.getTracks().forEach(t => { try { t.stop(); } catch (_) {} });
    sys(e && e.name === 'NotAllowedError'
      ? 'Microphone denied — allow it in the browser site settings.'
      : 'Mic error: ' + ((e && (e.message || e.name)) || 'unknown'));
    return;
  }
  if (!sock || sock.readyState !== 1 || !_voice.starting) {
    try { ctx.close(); } catch (_) {}
    stream.getTracks().forEach(t => { try { t.stop(); } catch (_) {} });
    _voice.starting = false;
    // Keep wantActive: the reconnect handler will retry the capture for us.
    sys('Connection changed while starting voice — retrying when connected.');
    return;
  }

  _voice.ctx = ctx; _voice.stream = stream;
  _voice.paused = false;
  ctx.addEventListener?.('statechange', () => {
    if (_voice.ctx === ctx && ctx.state === 'suspended') _recoverSuspendedAudio(ctx);
  });
  stream.getTracks().forEach(t => {
    t.addEventListener?.('mute', () => {
      if (_voice.wantActive && _voice.ctx === ctx) _recoverSuspendedAudio(ctx);
    });
    t.addEventListener?.('unmute', () => { clearTimeout(_voice.suspendTimer); });
  });
  _voice.dropped = 0;
  _micPbuf = []; _micPlen = 0;
  const rate = ctx.sampleRate;
  const src = ctx.createMediaStreamSource(stream);
  const sink = ctx.createGain();
  sink.gain.value = 0;   // keeps the graph pulled without mic feedback
  sink.connect(ctx.destination);
  _voice.src = src; _voice.sink = sink;

  try {
    const wCode = 'class J extends AudioWorkletProcessor{process(i){const c=i[0]?.[0];if(c)this.port.postMessage(c.slice());return true;}}registerProcessor("j",J);';
    const burl = URL.createObjectURL(new Blob([wCode], { type: 'application/javascript' }));
    await ctx.audioWorklet.addModule(burl);
    URL.revokeObjectURL(burl);
    const nd = new AudioWorkletNode(ctx, 'j');
    nd.port.onmessage = e => _micFrame(_f32toPcm16(e.data, rate).buffer);
    src.connect(nd); nd.connect(sink);
    _voice.node = nd;
  } catch (_) {
    const sp = ctx.createScriptProcessor(4096, 1, 1);
    sp.onaudioprocess = e => _micFrame(_f32toPcm16(e.inputBuffer.getChannelData(0), rate).buffer);
    src.connect(sp); sp.connect(sink);
    _voice.node = sp;
  }

  _voice.starting = false;
  _voice.active = true;
  stream.getTracks().forEach(t => {
    t.addEventListener('ended', () => {
      if (_voice.wantActive) {
        _stopVoice('Voice stopped — the browser released the microphone. Tap 🎤 to restart.');
      }
    }, { once: true });
  });
  if (micBtn) {
    micBtn.textContent = '⏹';
    micBtn.title = 'Tap to stop voice';
    micBtn.setAttribute('aria-label', 'Stop voice input');
    micBtn.classList.add('recording');
  }
  sys('Voice live — speak now. Tap ⏹ when done.');
  toast('🎤 Live');
  _mediaPlaying(true);
  _sendMicState(true);
}

/* Every real exit path goes here: stop button, permission denial, unload or a
   track the browser ended. A socket drop or a tab hide is NOT an exit path —
   those preserve wantActive so the mic can resume by itself. */
function _stopVoice(reason, opts = {}) {
  const clearIntent = opts.clearIntent !== false;
  const wasActive = _voice.active || _voice.starting;
  clearTimeout(_voice.suspendTimer);
  _voice.suspendTimer = null;
  if (clearIntent) _voice.wantActive = false;
  _voice.active = false;
  _voice.starting = false;
  _voice.paused = false;
  _micPbuf = []; _micPlen = 0;
  if (wasActive) _sendMicState(false);
  if (_voice.node)  { try { _voice.node.disconnect(); } catch (_) {} _voice.node = null; }
  if (_voice.src)   { try { _voice.src.disconnect(); } catch (_) {} _voice.src = null; }
  if (_voice.sink)  { try { _voice.sink.disconnect(); } catch (_) {} _voice.sink = null; }
  if (_voice.ctx)   { try { _voice.ctx.close(); } catch (_) {} _voice.ctx = null; }
  if (_voice.stream) {
    _voice.stream.getTracks().forEach(t => { try { t.stop(); } catch (_) {} });
    _voice.stream = null;
  }
  _voice.dropped = 0;
  _micIdle();
  _mediaPlaying(false);
  if (reason && wasActive) sys(reason);
}
// Navigating away really does end capture; keep intent out of the next page.
window.addEventListener('pagehide', () => _stopVoice());
window.addEventListener('beforeunload', () => _stopVoice());
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') {
    // Best effort: keep capturing while the browser permits it. Browsers that
    // suspend background audio will fire statechange/mute; the grace period in
    // _recoverSuspendedAudio() stops the mic only after a real suspension.
    if (_voice.active) sys('Voice continues in the background where this browser allows it.');
    return;
  }
  _syncViewport();
  // A backgrounded tab may have missed a PWA update or a server restart.
  if ('serviceWorker' in navigator) navigator.serviceWorker.getRegistration()
    .then(reg => { if (reg) reg.update().catch(() => {}); }).catch(() => {});
  if (_voice.wantActive) {
    _resumeVoice('Voice resumed when the app returned.');
  } else if (!sock || sock.readyState > 1) {
    connect();
  }
});

// ── Installable app (PWA) ───────────────────────────────────────────────────
let _installPrompt = null;
let _swNoticed = false;
function _showInstall() {
  const b = document.getElementById('install');
  if (b) b.classList.add('show');
}
function _hideInstall() {
  const b = document.getElementById('install');
  if (b) b.classList.remove('show');
}
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').then(reg => {
      reg.addEventListener('updatefound', () => {
        const nw = reg.installing;
        if (!nw) return;
        nw.addEventListener('statechange', () => {
          if (nw.state === 'installed' && navigator.serviceWorker.controller) {
            notice('Update ready', 'A new S.A.N.T.O shell is installed. Apply it to continue.',
              'APPLY UPDATE', () => nw.postMessage({ type: 'SKIP_WAITING' }));
          }
        });
      });
      reg.update().catch(() => {});
    }).catch(() => {
      if (!_swNoticed) {
        _swNoticed = true;
        sys('Offline shell could not be installed. The app still works online.');
      }
    });
    let reloading = false;
    navigator.serviceWorker.addEventListener('controllerchange', () => {
      if (reloading) return;
      reloading = true;
      location.reload();
    });
  });
}
window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  _installPrompt = e;
  _showInstall();
});
window.addEventListener('appinstalled', () => {
  _installPrompt = null;
  _hideInstall();
  toast('S.A.N.T.O installed');
});
async function installApp() {
  if (!_installPrompt) {
    toast('Use your browser menu → Add to Home Screen');
    return;
  }
  try {
    _installPrompt.prompt();
    await _installPrompt.userChoice;
  } catch (_) {
    sys('Install prompt failed — use the browser menu → Add to Home Screen.');
  }
  _installPrompt = null;
  _hideInstall();
}

// ── Settings drawer (desktop mirror, no secrets cached) ─────────────────────
const _SETTINGS_STYLE_KEY = 'santo_hologram_style';
const _HOLO_STYLES = ['suit', 'arc', 'hub'];

function _getHologramStyle() {
  try {
    const v = localStorage.getItem(_SETTINGS_STYLE_KEY);
    return _HOLO_STYLES.includes(v) ? v : 'suit';
  } catch (_) { return 'suit'; }
}

function _applyHologramStyle(style) {
  const v = _HOLO_STYLES.includes(style) ? style : 'suit';
  try { localStorage.setItem(_SETTINGS_STYLE_KEY, v); } catch (_) {}
  const api = window.SantoAvatar || avatar;
  if (api && typeof api.setStyle === 'function') {
    try { api.setStyle(v); } catch (_) {}
  }
  document.querySelectorAll('[data-holo-style]').forEach(btn => {
    const on = btn.getAttribute('data-holo-style') === v;
    btn.setAttribute('aria-pressed', String(on));
  });
  return v;
}

function _fmtSettingValue(value) {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'boolean') return value ? 'On' : 'Off';
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : '—';
  if (typeof value === 'string') return value.trim() ? value : '—';
  if (Array.isArray(value)) return value.length ? value.join(', ') : '—';
  if (typeof value === 'object') {
    try { return JSON.stringify(value); } catch (_) { return '—'; }
  }
  return String(value);
}

function _getSettingPath(obj, path) {
  return String(path || '').split('.').reduce((cur, key) => {
    if (cur && typeof cur === 'object' && key in cur) return cur[key];
    return undefined;
  }, obj);
}

function _renderSettings(data) {
  document.querySelectorAll('[data-setting]').forEach(el => {
    const path = el.getAttribute('data-setting') || '';
    const value = _getSettingPath(data, path);
    if (path === 'plugins.items') {
      const items = Array.isArray(value) ? value : [];
      if (!items.length) { el.textContent = 'No plugins reported.'; return; }
      el.textContent = items.map(p => {
        const name = p && p.name ? String(p.name) : 'plugin';
        const on = p && p.enabled ? 'on' : 'off';
        return `${name}: ${on}`;
      }).join(' • ');
      return;
    }
    if (path === 'devices.labels') {
      const labels = Array.isArray(value) ? value.filter(v => String(v || '').trim()) : [];
      el.textContent = labels.length ? labels.map(v => String(v)).join(', ') : 'No labeled devices.';
      return;
    }
    if (path === 'security.policy.rules_list') {
      const rules = Array.isArray(value) ? value : [];
      if (!rules.length) { el.textContent = 'No rules; defaults apply.'; return; }
      el.textContent = rules.map(r => {
        const rule = r && typeof r === 'object' ? r : {};
        return `${rule.source || '*'} → ${rule.tool || '*'} (${rule.action || '*'}) = ${rule.decision || '?'}`;
      }).join(' • ');
      return;
    }
    if (path === 'security.credentials.items') {
      const items = Array.isArray(value) ? value : [];
      if (!items.length) { el.textContent = 'No credentials configured.'; return; }
      el.textContent = items.map(item => {
        const entry = item && typeof item === 'object' ? item : {};
        return `${entry.name || 'entry'}: ${entry.configured ? 'configured' : 'empty'}`;
      }).join(' • ');
      return;
    }
    if (path === 'controls.turn_tuning') {
      const t = value && typeof value === 'object' ? value : {};
      const enabled = !!t.enabled;
      el.textContent = enabled
        ? `On (${t.silence_ms ?? '?'}ms silence, ${t.prefix_ms ?? '?'}ms prefix, end=${t.end_sensitivity ?? '?'}, start=${t.start_sensitivity ?? '?'})`
        : 'Off';
      return;
    }
    el.textContent = _fmtSettingValue(value);
  });
}

async function _refreshSettings() {
  const status = document.getElementById('settings-status');
  if (status) { status.textContent = 'Loading desktop settings…'; status.className = 'settings-status'; }
  const out = await _authFetch('/api/desktop-settings', {
    method: 'GET',
    headers: Object.assign({}, _noStore()),
  }, 'json', _FETCH_TIMEOUT_MS);
  const r = out.response;
  if (r && r.ok && out.data && typeof out.data === 'object') {
    _renderSettings(out.data);
    if (status) { status.textContent = 'Desktop-managed values are read-only on mobile.'; status.className = 'settings-status'; }
    return true;
  }
  if (status) {
    const msg = !r ? 'Cannot load desktop settings while offline or unreachable.'
      : (r.status === 401 ? 'Unauthorized — pair this device again to view settings.'
      : `Could not load desktop settings (${r.status}).`);
    status.textContent = msg;
    status.className = 'settings-status error';
  }
  return false;
}

function _openSettings() {
  const drawer = document.getElementById('settings-drawer');
  if (!drawer) return;
  drawer.hidden = false;
  drawer.classList.add('open');
  _applyHologramStyle(_getHologramStyle());
  _refreshSettings();
  const close = document.getElementById('settings-close');
  if (close) close.focus({ preventScroll: true });
}

function _closeSettings() {
  const drawer = document.getElementById('settings-drawer');
  if (!drawer) return;
  drawer.classList.remove('open');
  drawer.hidden = true;
  const btn = document.getElementById('settings-btn');
  if (btn) btn.focus({ preventScroll: true });
}

document.getElementById('settings-btn')?.addEventListener('click', _openSettings);
document.getElementById('settings-close')?.addEventListener('click', _closeSettings);
document.getElementById('settings-drawer')?.addEventListener('click', (e) => {
  if (e.target && e.target.id === 'settings-drawer') _closeSettings();
});
document.querySelectorAll('[data-holo-style]').forEach(btn => {
  btn.addEventListener('click', () => {
    const style = btn.getAttribute('data-holo-style') || 'suit';
    _applyHologramStyle(style);
  });
});

// ── Stark Console ────────────────────────────────────────────────────────────
// The phone reads and writes the same console the desktop shows. Every change
// is a small authenticated API call; the desktop broadcasts `console_state`
// afterwards, so a second phone sees it without polling. Live actions (clear
// chat, gestures, research) go through /api/console/action, which the desktop
// owns. No widget or UI thread is involved on this side.
let _consoleState = null;
let _consoleBusy = false;

function _consoleOpen() {
  const d = document.getElementById('console-drawer');
  return !!(d && !d.hidden && d.classList.contains('open'));
}
function _consoleStatus(text, error) {
  const el = document.getElementById('console-status');
  if (!el) return;
  el.textContent = text || '';
  el.className = 'settings-status' + (error ? ' error' : '');
}
function _consoleVal(id) {
  const el = document.getElementById('console-' + id);
  return el ? String(el.value || '').trim() : '';
}
function _consoleChecked(id) {
  const el = document.getElementById('console-gesture-' + id);
  return !!(el && el.checked);
}
function _consoleButton(label, action, id) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'console-btn';
  b.textContent = label;
  b.setAttribute('data-console-action', action);
  if (id) b.setAttribute('data-id', String(id));
  return b;
}
function _consoleList(containerId, rows, empty, title, detail, buttons) {
  const list = document.getElementById('console-' + containerId);
  if (!list) return;
  list.replaceChildren();
  if (!rows.length) {
    const e = document.createElement('div');
    e.className = 'console-empty';
    e.textContent = empty;
    list.appendChild(e);
    return;
  }
  rows.forEach(row => {
    const item = document.createElement('div');
    item.className = 'console-item';
    const text = document.createElement('div');
    text.className = 'console-item-text';
    const t = document.createElement('div');
    t.className = 'console-item-title';
    t.textContent = String(title(row) || 'Untitled').slice(0, 160);
    const d = document.createElement('div');
    d.className = 'console-item-detail';
    d.textContent = String(detail(row) || '').slice(0, 240);
    text.appendChild(t);
    text.appendChild(d);
    item.appendChild(text);
    buttons(row).forEach(b => item.appendChild(b));
    list.appendChild(item);
  });
}

function _renderConsole(state) {
  _consoleState = state && typeof state === 'object' ? state : {};
  const settings = _consoleState.settings || {};
  const tasks = _consoleState.daily_tasks || [];
  const todos = _consoleState.todos || [];
  const notes = _consoleState.notes || [];
  const reminders = _consoleState.reminders || [];
  const sessions = _consoleState.sessions || [];
  const artifacts = _consoleState.artifacts || [];
  const work = _consoleState.work_log || [];

  document.querySelectorAll('#console-drawer [data-console-action="mode"]').forEach(b => {
    b.setAttribute('aria-pressed', String(b.getAttribute('data-value') === _consoleState.mode));
  });
  document.querySelectorAll('#console-drawer [data-console-action="style"]').forEach(b => {
    b.setAttribute('aria-pressed', String(b.getAttribute('data-value') === settings.hud_style));
  });
  const summary = document.getElementById('console-summary');
  if (summary) {
    const open = todos.filter(t => !t.done).length;
    summary.textContent = `${tasks.length} daily assignments · ${open} open to-dos · `
      + `${notes.length} notes · ${sessions.length} saved chats · ${work.length} work entries`;
  }
  const g = _consoleState.gestures || {};
  const gestureLabel = document.getElementById('console-gesture-state');
  if (gestureLabel) {
    gestureLabel.textContent = `Camera: ${g.camera || 'off'} · Proximity: ${g.proximity || 'off'}`
      + ` · Last: ${g.last || 'none'} · ${Number(g.count || 0)} recognised`;
  }
  const camera = document.getElementById('console-gesture-camera');
  if (camera) camera.checked = settings.gesture_camera !== false;
  const proximity = document.getElementById('console-gesture-proximity');
  if (proximity) proximity.checked = settings.gesture_proximity !== false;
  const voice = document.getElementById('console-gesture-voice');
  if (voice) voice.checked = settings.gesture_voice_feedback !== false;
  const sensitivity = document.getElementById('console-gesture-sensitivity');
  if (sensitivity) {
    const n = Number(settings.gesture_sensitivity);
    sensitivity.value = String(Math.round((Number.isFinite(n) ? n : 0.5) * 100));
  }
  const actions = settings.gesture_actions || {};
  ['wave', 'swipe_left', 'swipe_right', 'palm_hover', 'double_wave'].forEach(name => {
    const el = document.getElementById('console-gesture-' + name);
    if (!el) return;
    const want = String(actions[name] || 'none');
    Array.from(el.options).some(o => { if (o.value === want) { el.value = want; return true; } return false; });
  });

  _consoleList('tasks', tasks, 'No daily assignments yet.',
    t => t.goal || t.name || 'Task',
    t => `${t.time || '--:--'} daily · ${t.agent || 'general'} · ${t.minutes || 10} min`
      + ` · ${t.enabled === false ? 'OFF' : 'ON'}`,
    t => [
      _consoleButton(t.enabled === false ? 'ON' : 'OFF', 'task-toggle', t.id),
      _consoleButton('RUN', 'task-run', t.id),
      _consoleButton('DELETE', 'task-delete', t.id),
    ]);
  _consoleList('todos', todos, 'Nothing on the list.',
    t => t.text || 'To-do', t => t.done ? 'Done' : 'Open',
    t => [_consoleButton(t.done ? 'UNDONE' : 'DONE', 'todo-toggle', t.id),
          _consoleButton('DELETE', 'todo-delete', t.id)]);
  _consoleList('reminders', reminders, 'No reminders set.',
    r => r.text || 'Reminder', r => `${r.time || '--:--'} daily`,
    r => [_consoleButton('DELETE', 'reminder-delete', r.id)]);
  _consoleList('notes', notes, 'No notes saved.',
    n => n.title || 'Untitled note',
    n => `${String(n.text || '').replace(/\s+/g, ' ').slice(0, 100)}`
      + `${(n.tags || []).length ? ' [' + n.tags.join(', ') + ']' : ''}`,
    n => [_consoleButton('DELETE', 'note-delete', n.id)]);
  _consoleList('chats', sessions, 'No saved chats.',
    s => s.title || 'Conversation', s => s.preview || '',
    s => [_consoleButton('DELETE', 'chat-delete', s.id)]);
  _consoleList('artifacts', artifacts, 'No reports or downloads yet.',
    a => a.title || 'Research result',
    a => `${a.kind || ''} · ${a.path || ''}`,
    a => [_consoleButton('DELETE', 'artifact-delete', a.id)]);
  _consoleList('work-log', work, 'No work recorded yet.',
    w => `${w.title || 'Task'} · ${w.status || 'done'}`,
    w => {
      const steps = Array.isArray(w.steps) ? w.steps.slice(0, 3).join(' → ') : '';
      const detail = [w.detail || '', steps, w.result ? 'Result: ' + w.result : '']
        .filter(Boolean).join(' · ');
      return String(detail).replace(/\s+/g, ' ');
    },
    () => []);
}

async function _refreshConsole(quiet) {
  const out = await _authFetch('/api/console', { headers: _noStore() }, 'json', _FETCH_TIMEOUT_MS);
  const r = out.response;
  const d = out.data;
  if (r && r.ok && d && typeof d === 'object' && !d.error) {
    _renderConsole(d);
    if (_consoleOpen() && !quiet) _consoleStatus('Synced at ' + new Date().toLocaleTimeString());
    return true;
  }
  if (_consoleOpen()) {
    _consoleStatus(!r ? 'Cannot reach the computer.'
      : r.status === 401 ? 'Unauthorized — pair this phone again.'
      : `Could not load the console (${(d && d.error) || r.status}).`, true);
  }
  return false;
}

async function _consoleWrite(path, body, method) {
  if (_consoleBusy) { toast('Still saving the last change…'); return null; }
  _consoleBusy = true;
  _consoleStatus('Saving…');
  try {
    const opts = { method: method || 'POST', headers: { 'Content-Type': 'application/json' } };
    if (body !== null && body !== undefined) opts.body = JSON.stringify(body);
    const out = await _authFetch(path, opts, 'json', _FETCH_TIMEOUT_MS);
    const r = out.response;
    const d = out.data;
    if (!r || !r.ok || !d || d.error) {
      const reason = !r ? 'Cannot reach the computer.'
        : r.status === 401 ? 'Unauthorized — pair this phone again.'
        : (d && d.error) || `Request failed (${r.status}).`;
      _consoleStatus(reason, true);
      toast(reason);
      return null;
    }
    let message = '';
    if (typeof d.result === 'string') message = d.result;
    else if (d.result && typeof d.result === 'object') {
      message = d.result.message || d.result.error || '';
    }
    // A clear_chat reply must not re-add a line after the history_clear
    // broadcast has emptied the feed; the visible history stays cleared.
    const clearingChat = path === '/api/console/action' && body && body.action === 'clear_chat';
    if (message) {
      toast(String(message));
      if (!clearingChat) sys('S.A.N.T.O: ' + String(message));
    }
    await _refreshConsole(true);
    if (_consoleOpen()) _consoleStatus('Saved.');
    return d;
  } finally {
    _consoleBusy = false;
  }
}

async function _consoleAction(action, payload) {
  const body = Object.assign({ action: action }, payload || {});
  return _consoleWrite('/api/console/action', body);
}

async function _saveConsoleSettings() {
  const payload = {
    gesture_camera: _consoleChecked('camera'),
    gesture_proximity: _consoleChecked('proximity'),
    gesture_voice_feedback: _consoleChecked('voice'),
    gesture_sensitivity: Number(document.getElementById('console-gesture-sensitivity')?.value || 50) / 100,
    gesture_actions: {
      wave: _consoleVal('gesture-wave'),
      swipe_left: _consoleVal('gesture-swipe_left'),
      swipe_right: _consoleVal('gesture-swipe_right'),
      palm_hover: _consoleVal('gesture-palm_hover'),
      double_wave: _consoleVal('gesture-double_wave'),
    },
  };
  return _consoleWrite('/api/console/settings', payload);
}

function _openConsole() {
  const drawer = document.getElementById('console-drawer');
  if (!drawer) return;
  drawer.hidden = false;
  drawer.classList.add('open');
  const close = document.getElementById('console-close');
  if (close) close.focus({ preventScroll: true });
  _refreshConsole();
}
function _closeConsole() {
  const drawer = document.getElementById('console-drawer');
  if (!drawer) return;
  drawer.classList.remove('open');
  drawer.hidden = true;
  const btn = document.getElementById('console-btn');
  if (btn) btn.focus({ preventScroll: true });
}

async function _consoleClick(button) {
  const action = button.getAttribute('data-console-action') || '';
  const id = button.getAttribute('data-id') || '';
  const value = button.getAttribute('data-value') || '';
  if (action === 'mode') return _consoleWrite('/api/console/settings', { mode: value });
  if (action === 'style') return _consoleWrite('/api/console/settings', { hud_style: value });
  if (action === 'task-add') {
    const goal = _consoleVal('task-goal');
    if (!goal) { toast('Write the daily goal first.'); return null; }
    const time = _consoleVal('task-time') || '08:30';
    const out = await _consoleWrite('/api/console/tasks', {
      goal: goal, time: time, agent: _consoleVal('task-agent') || 'general',
      minutes: Number(_consoleVal('task-minutes') || 10),
      deliver: _consoleVal('task-deliver') || 'silent',
    });
    if (out) { const el = document.getElementById('console-task-goal'); if (el) el.value = ''; }
    return out;
  }
  if (action === 'todo-add') {
    const text = _consoleVal('todo-text');
    if (!text) return null;
    const out = await _consoleWrite('/api/console/todos', { text: text });
    if (out) { const el = document.getElementById('console-todo-text'); if (el) el.value = ''; }
    return out;
  }
  if (action === 'reminder-add') {
    const text = _consoleVal('reminder-text');
    if (!text) return null;
    const out = await _consoleWrite('/api/console/reminders', { text: text, time: _consoleVal('reminder-time') });
    if (out) { const el = document.getElementById('console-reminder-text'); if (el) el.value = ''; }
    return out;
  }
  if (action === 'note-add') {
    const title = _consoleVal('note-title');
    const text = document.getElementById('console-note-text')?.value.trim() || '';
    if (!title && !text) return null;
    const out = await _consoleWrite('/api/console/notes', {
      title: title, text: text,
      tags: _consoleVal('note-tags').split(',').map(t => t.trim()).filter(Boolean),
    });
    if (out) {
      ['console-note-title', 'console-note-text', 'console-note-tags'].forEach(i => {
        const el = document.getElementById(i); if (el) el.value = '';
      });
    }
    return out;
  }
  if (action === 'research') {
    const text = document.getElementById('console-research-text')?.value.trim() || '';
    if (!text) { toast('Write what should be researched first.'); return null; }
    const out = await _consoleAction('research', { text: text });
    if (out) { const el = document.getElementById('console-research-text'); if (el) el.value = ''; }
    return out;
  }
  if (action === 'work-clear') return _consoleWrite('/api/console/work-log', null, 'DELETE');
  if (action === 'chat-import') return _consoleWrite('/api/console/sessions/import', {});
  if (action === 'clear_chat') return _consoleAction(action, { forget_saved: true });
  if (['new_chat', 'gesture_start', 'gesture_stop', 'gesture_test'].includes(action)) {
    return _consoleAction(action, {});
  }
  if (action === 'task-toggle') {
    const task = ((_consoleState || {}).daily_tasks || []).find(t => t.id === id) || {};
    return _consoleWrite('/api/console/tasks/' + encodeURIComponent(id), { enabled: task.enabled === false });
  }
  if (action === 'task-run') return _consoleWrite('/api/console/tasks/' + encodeURIComponent(id) + '/run', {});
  if (action === 'task-delete') return _consoleWrite('/api/console/tasks/' + encodeURIComponent(id), null, 'DELETE');
  if (action === 'todo-toggle') {
    const todo = ((_consoleState || {}).todos || []).find(t => t.id === id) || {};
    return _consoleWrite('/api/console/todos/' + encodeURIComponent(id), { done: !todo.done });
  }
  if (action === 'todo-delete') return _consoleWrite('/api/console/todos/' + encodeURIComponent(id), null, 'DELETE');
  if (action === 'reminder-delete') return _consoleWrite('/api/console/reminders/' + encodeURIComponent(id), null, 'DELETE');
  if (action === 'note-delete') return _consoleWrite('/api/console/notes/' + encodeURIComponent(id), null, 'DELETE');
  if (action === 'chat-delete') return _consoleWrite('/api/console/sessions/' + encodeURIComponent(id), null, 'DELETE');
  if (action === 'artifact-delete') return _consoleWrite('/api/console/artifacts/' + encodeURIComponent(id), null, 'DELETE');
  return null;
}

document.getElementById('console-btn')?.addEventListener('click', _openConsole);
document.getElementById('console-close')?.addEventListener('click', _closeConsole);
document.getElementById('console-drawer')?.addEventListener('click', (e) => {
  const drawer = e.currentTarget;
  if (e.target === drawer) { _closeConsole(); return; }
  const button = e.target.closest('[data-console-action]');
  if (!button || !drawer.contains(button)) return;
  e.preventDefault();
  _consoleClick(button);
});
document.getElementById('console-drawer')?.addEventListener('change', (e) => {
  if (e.target && String(e.target.id || '').startsWith('console-gesture-')) _saveConsoleSettings();
});

window.SantoConsole = {
  open: _openConsole,
  close: _closeConsole,
  refresh: _refreshConsole,
  render: _renderConsole,
  state: () => _consoleState,
};

window.SantoSettings = {
  open: _openSettings,
  close: _closeSettings,
  refresh: _refreshSettings,
  getHologramStyle: _getHologramStyle,
};

document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  if (_consoleOpen()) _closeConsole();
  else {
    const drawer = document.getElementById('settings-drawer');
    if (drawer && !drawer.hidden) _closeSettings();
  }
});

_applyHologramStyle(_getHologramStyle());
