/* S.A.N.T.O mobile core — the phone client.
   Served from /core.js by dashboard/server.py, same origin as the API,
   so no CORS exception is needed. JSON messages are versioned envelopes from
   dashboard/protocol.py; binary frames are PCM16 mono 16 kHz audio.

   The unified /ws/phone socket carries commands, status, logs, file events and
   assistant speech. /ws and /ws/phone-audio remain on the server for older
   installs, but this client does not need them. */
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

function _authHeader() { return { 'Authorization': `Bearer ${_authToken}` }; }

let _refreshing = null;
async function _refreshSession() {
  if (!_deviceToken) return false;
  if (!_refreshing) {
    _refreshing = (async () => {
      try {
        const r = await fetch('/api/device-login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ device_token: _deviceToken }),
        });
        if (!r.ok) return false;
        const d = await r.json();
        _authToken  = d.token;
        _sessionKey = d.key;
        sessionStorage.setItem('santo_token', _authToken);
        sessionStorage.setItem('santo_key', _sessionKey);
        await _initCrypto(_sessionKey);
        return true;
      } catch (_) { return false; }
    })().finally(() => { _refreshing = null; });
  }
  return _refreshing;
}

async function _authFetch(url, opts = {}) {
  opts.headers = Object.assign({}, opts.headers, _authHeader());
  let r = await fetch(url, opts);
  if (r.status === 401 && await _refreshSession()) {
    opts.headers = Object.assign({}, opts.headers, _authHeader());
    r = await fetch(url, opts);
  }
  return r;
}

// ── AES-256-GCM encryption (Web Crypto) ─────────────────────────────────────
// PBKDF2 at 200k rounds turns an eight-character pairing key into a real key.
// crypto.subtle only exists in a secure context; when it is absent the badge
// says NO ENC and commands fall back to plaintext on the local network.
const _AES_SALT   = 'SANTO-DASHBOARD-v1';
const _KDF_ROUNDS = 200000;
let _aesKey = null;

async function _initCrypto(key) {
  if (!window.crypto || !crypto.subtle) return false;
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
    // Fresh 12-byte nonce per message: reusing one breaks GCM.
    const nonce = crypto.getRandomValues(new Uint8Array(12));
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

const encBadge = document.getElementById('enc');
(async () => {
  const ok = _sessionKey ? await _initCrypto(_sessionKey) : false;
  encBadge.className = 'enc-badge ' + (ok ? 'on' : 'off');
  encBadge.textContent = ok ? 'AES-GCM' : 'NO ENC';
  if (!ok) {
    sys('Commands are unencrypted — use HTTPS for AES-GCM.');
  }
})();

// ── Chat rendering ──────────────────────────────────────────────────────────
const feed  = document.getElementById('feed');
const pill  = document.getElementById('pill');
const stTxt = document.getElementById('st');
const wake  = document.getElementById('wake');

function setStatus(s) {
  const labels = {
    active: 'Active', sleeping: 'Sleeping', connecting: 'Connecting',
    reconnecting: 'Reconnecting', offline: 'Offline',
  };
  const on = s === 'active';
  pill.className = 'pill' + (on ? ' on' : '');
  stTxt.textContent = labels[s] || s;
  if (s === 'sleeping' || s === 'active') wake.classList.toggle('show', !on);
}

function append(speaker, text) {
  const d = document.createElement('div');
  if (speaker === 'santo') {
    d.className = 'msg msg-j';
    d.innerHTML = `<div class="lbl">Santo</div>${esc(text)}`;
  } else {
    d.className = 'msg msg-u';
    d.innerHTML = `<div class="lbl">You</div>${esc(text)}`;
  }
  feed.appendChild(d);
  while (feed.children.length > 300) feed.removeChild(feed.firstChild);
  feed.scrollTop = feed.scrollHeight;
}

function sys(text) {
  const d = document.createElement('div');
  d.className = 'msg msg-sys'; d.textContent = text;
  feed.appendChild(d);
  while (feed.children.length > 300) feed.removeChild(feed.firstChild);
  feed.scrollTop = feed.scrollHeight;
}

function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;')
    .replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

let _toastTimer;
function toast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg; t.classList.add('show');
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => t.classList.remove('show'), 2800);
}

// ── Assistant audio playback ────────────────────────────────────────────────
// The desktop plays on its own speakers too; this is the phone's copy. Audio
// frames arrive as binary messages on /ws/phone. A browser will not start an
// AudioContext without a gesture, so the first tap unlocks it and any frames
// received before that are buffered briefly.
let _audioMeta = { sample_rate: 16000, channels: 1, sample_width: 2, codec: 'pcm16' };
let _playCtx = null;
let _playQueue = [];
let _muted = localStorage.getItem('santo_muted') === '1';

function _ensurePlayCtx() {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  if (!_playCtx) {
    try { _playCtx = new AC(); } catch (_) { return null; }
  }
  if (_playCtx.state === 'suspended') _playCtx.resume().catch(() => {});
  return _playCtx;
}

function _playBuffer(ctx, data) {
  if (!data.length) return;
  const buf = ctx.createBuffer(1, data.length, ctx.sampleRate);
  buf.copyToChannel(data, 0);
  const src = ctx.createBufferSource();
  src.buffer = buf; src.connect(ctx.destination); src.start();
}

function _flushAudio() {
  const ctx = _playCtx;
  if (!ctx || ctx.state !== 'running') return;
  while (_playQueue.length) _playBuffer(ctx, _playQueue.shift());
}

function playAssistantAudio(buf) {
  if (_muted || !buf || buf.byteLength < 2) return;
  const ctx = _ensurePlayCtx();
  if (!ctx) return;
  const pcm  = new Int16Array(buf);
  const rate = _audioMeta.sample_rate || 16000;
  const out  = new Float32Array(Math.max(1, Math.round(pcm.length * ctx.sampleRate / rate)));
  for (let i = 0; i < out.length; i++) {
    const idx = Math.min(pcm.length - 1, Math.floor(i * rate / ctx.sampleRate));
    out[i] = pcm[idx] / 32768;
  }
  if (ctx.state !== 'running') {
    _playQueue.push(out);
    if (_playQueue.length > 60) _playQueue.shift();
    return;
  }
  _playBuffer(ctx, out);
}

['pointerdown', 'keydown', 'touchend'].forEach(ev =>
  window.addEventListener(ev, () => { _ensurePlayCtx(); _flushAudio(); },
    { passive: true }));

function _paintMute() {
  const b = document.getElementById('spk-btn');
  if (!b) return;
  b.textContent = _muted ? '🔇' : '🔊';
  b.title = _muted ? 'Unmute assistant voice' : 'Mute assistant voice';
  b.classList.toggle('recording', _muted);
}

function toggleMute() {
  _muted = !_muted;
  localStorage.setItem('santo_muted', _muted ? '1' : '0');
  _paintMute();
  if (_muted) _playQueue = [];
  if (sock && sock.readyState === 1) {
    sock.send(JSON.stringify({
      v: 1, type: 'control', device_id: _deviceId,
      action: _muted ? 'mute' : 'unmute',
    }));
  }
  toast(_muted ? 'Assistant voice muted on this device' : 'Assistant voice on');
}
_paintMute();

// ── Irreversible-action confirmation (mirrors the desktop HUD) ──────────────
// Shutdown, restart and Wi-Fi toggles still show a banner on the PC. The phone
// gets the same prompt so someone controlling the machine from the couch is not
// forced to walk over to the desktop to finish the action.
let _confirmEl = null;
let _confirmKey = '';
let _confirmTimer = null;

function _dismissConfirm() {
  clearTimeout(_confirmTimer);
  _confirmTimer = null;
  if (_confirmEl && _confirmEl.parentNode) _confirmEl.remove();
  _confirmEl = null;
  _confirmKey = '';
}

function _answerConfirm(accepted) {
  const key = _confirmKey;
  if (!key) return;
  if (sock && sock.readyState === 1) {
    sock.send(JSON.stringify({ v: 1, type: 'confirm_response', key, accepted }));
  }
  _dismissConfirm();
}

function _showConfirm(m) {
  _dismissConfirm();
  const key = m.key || '';
  _confirmKey = key;
  const card = document.createElement('div');
  card.className = 'confirm-card';
  card.innerHTML =
    `<div class="confirm-title">⚠️ ${esc(m.title || 'Confirm action')}</div>` +
    `<div class="confirm-detail">${esc(m.detail || '')}</div>`;
  const row = document.createElement('div');
  row.className = 'confirm-row';
  const no = document.createElement('button');
  no.className = 'confirm-btn';
  no.textContent = 'CANCEL';
  no.onclick = () => _answerConfirm(false);
  const yes = document.createElement('button');
  yes.className = 'confirm-btn confirm-yes';
  yes.textContent = 'CONFIRM';
  yes.onclick = () => _answerConfirm(true);
  row.append(no, yes);
  card.appendChild(row);
  feed.appendChild(card);
  feed.scrollTop = feed.scrollHeight;
  _confirmEl = card;
  const secs = Math.max(10, Number(m.timeout) || 90);
  _confirmTimer = setTimeout(() => {
    if (_confirmKey === key) _dismissConfirm();
  }, secs * 1000);
}

// ── Unified socket: reconnect, heartbeat, protocol events ───────────────────
let sock = null;
let _retryTimer = null;
let _retryDelay = 1000;

function _socketUrl() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  return `${proto}://${location.host}/ws/phone?token=${encodeURIComponent(_authToken)}`
       + `&device_id=${encodeURIComponent(_deviceId)}`;
}

function connect() {
  if (sock && (sock.readyState === 0 || sock.readyState === 1)) return;
  clearTimeout(_retryTimer);
  setStatus(navigator.onLine ? 'connecting' : 'offline');
  sock = new WebSocket(_socketUrl());
  sock.binaryType = 'arraybuffer';

  sock.onopen = () => {
    _retryDelay = 1000;
    setStatus('active');
    sys('Remote session active.');
    sock.send(JSON.stringify({
      v: 1, type: 'hello', device_id: _deviceId,
      device_name: navigator.userAgent.includes('Android') ? 'Android' : 'Remote',
    }));
    toast('Connected to S.A.N.T.O');
  };

  sock.onclose = (e) => {
    sock = null;
    _dismissConfirm();   // an unanswered prompt cannot be answered on a dead socket
    if (e.code === 4001) {
      sys('Session expired — renewing…');
      _refreshSession().then(ok => {
        if (!ok) { location.replace('/login'); return; }
        connect();
      });
      return;
    }
    setStatus(navigator.onLine ? 'reconnecting' : 'offline');
    sys('Connection lost — retrying in a moment…');
    _retryTimer = setTimeout(connect, _retryDelay);
    _retryDelay = Math.min(Math.round(_retryDelay * 1.6), 30000);
  };

  sock.onerror = () => { if (sock) { try { sock.close(); } catch (_) {} } };
  sock.onmessage = (e) => {
    if (typeof e.data !== 'string') { playAssistantAudio(e.data); return; }
    let m;
    try { m = JSON.parse(e.data); } catch (_) { return; }
    switch (m.type) {
      case 'log':            append(m.speaker, m.text); break;
      case 'status':         setStatus(m.state); break;
      case 'wake':           sys('Wake word detected — connecting…'); break;
      case 'sys':            sys(m.text); break;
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
      case 'error':          sys(m.error || 'Remote error.'); break;
      default: break; // unknown future types are ignored, never fatal
    }
  };
}

setInterval(() => {
  if (sock && sock.readyState === 1) {
    sock.send(JSON.stringify({ v: 1, type: 'ping', device_id: _deviceId }));
  }
}, 25000);

window.addEventListener('online', () => {
  sys('Network back — reconnecting…');
  if (!sock || sock.readyState > 1) connect();
});
window.addEventListener('offline', () => {
  setStatus('offline');
  sys('Device offline. Commands will fail until the network returns.');
});

// Identify the desktop protocol/audio contract without exposing any secret.
fetch('/api/discovery').then(r => r.json()).then(d => {
  if (d && d.audio && d.audio.sample_rate) _audioMeta = d.audio;
}).catch(() => {});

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

// ── File upload (phone → computer) ──────────────────────────────────────────
function _uploadFile(file) {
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
  feed.appendChild(card);
  feed.scrollTop = feed.scrollHeight;

  const xhr = new XMLHttpRequest();
  xhr.open('POST', '/api/upload');
  xhr.setRequestHeader('Authorization', _authHeader().Authorization);
  xhr.timeout = 600000;

  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable) return;
    const pct = Math.round(e.loaded / e.total * 100);
    const bar = document.getElementById(`${id}_bar`);
    const st  = document.getElementById(`${id}_st`);
    if (bar) bar.style.width = pct + '%';
    if (st)  st.textContent  = pct + '%';
  };

  function failed(msg) {
    const bar = document.getElementById(`${id}_bar`);
    const st  = document.getElementById(`${id}_st`);
    const lbl = card.querySelector('.fc-lbl');
    if (bar) bar.style.background = '#f87171';
    if (st)  { st.textContent = 'ERR'; st.className = 'fc-status err'; }
    if (lbl) lbl.textContent = msg;
  }

  xhr.onload = () => {
    if (xhr.status === 401) {
      _refreshSession().then(ok => {
        if (ok) { xhr.open('POST', '/api/upload'); xhr.setRequestHeader('Authorization', _authHeader().Authorization); xhr.send(_uploadBody(file)); }
        else failed('Session expired');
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
      const dlUrl = `/uploads/${encodeURIComponent(savedName)}?token=${encodeURIComponent(_authToken)}`;
      if (bar)  { bar.style.width = '100%'; bar.style.background = 'var(--green)'; }
      if (st)   { st.textContent = '✓'; st.className = 'fc-status done'; }
      if (lbl)  lbl.textContent = 'Sent';
      if (meta) meta.insertAdjacentHTML('beforeend',
        `<a class="fc-dl" href="${dlUrl}" download="${esc(savedName)}">⬇ Download back</a>`);
      toast('File sent!');
    } else {
      let errMsg = 'Upload failed';
      try { errMsg = JSON.parse(xhr.responseText).error || errMsg; } catch (_) {}
      failed(errMsg);
    }
  };
  xhr.onerror = () => failed('Connection error');
  xhr.ontimeout = () => failed('Upload timed out');

  xhr.send(_uploadBody(file));
}

function _uploadBody(file) {
  const fd = new FormData();
  fd.append('file', file);
  return fd;
}

function _onFileReceived(m) {
  const dlUrl = `/uploads/${encodeURIComponent(m.name)}?token=${encodeURIComponent(_authToken)}`;
  const card  = document.createElement('div');
  card.className = 'msg-file';
  card.innerHTML = `
    <div class="fc-icon">${_fileIcon(m.name)}</div>
    <div class="fc-meta">
      <div class="fc-lbl">Received</div>
      <div class="fc-name">${esc(m.name)}</div>
      <div class="fc-size">${_fmtSize(m.size)}</div>
      <a class="fc-dl" href="${dlUrl}" download="${esc(m.name)}">⬇ Download</a>
    </div>
    <div class="fc-status done">✓</div>`;
  feed.appendChild(card);
  feed.scrollTop = feed.scrollHeight;
  toast('File received on computer!');
}

document.getElementById('file-inp').addEventListener('change', function () {
  Array.from(this.files).forEach(_uploadFile);
  this.value = '';
});

// ── Commands ────────────────────────────────────────────────────────────────
async function doSend() {
  const inp = document.getElementById('inp');
  const txt = inp.value.trim();
  if (!txt) return;
  inp.value = '';
  append('user', txt);
  try {
    const enc  = await _encrypt(txt);
    const r = await _authFetch('/api/command', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(enc ? { enc } : { text: txt }),
    });
    if (!r.ok) {
      let err = 'Command failed';
      try { err = (await r.json()).error || err; } catch (_) {}
      sys(err);
    }
  } catch (_) {
    sys('Command failed — no connection to the computer.');
  }
}

async function doWake() {
  sys('Sending wake signal…');
  try {
    const r = await _authFetch('/api/wake', { method: 'POST' });
    if (!r.ok) sys('Wake signal failed.');
  } catch (_) { sys('Wake signal failed — no connection.'); }
}

document.getElementById('inp').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); doSend(); }
});

// Android "Share to S.A.N.T.O": prefill and let the user confirm.
(function _handleShare() {
  const q = new URLSearchParams(location.search);
  const parts = [q.get('text'), q.get('title'), q.get('url')]
    .filter(v => v && v.trim());
  if (parts.length) {
    const inp = document.getElementById('inp');
    inp.value = [...new Set(parts)].join(' ');
    inp.focus();
    history.replaceState(null, '', location.pathname);
  } else if (q.get('voice') === '1') {
    // A PWA shortcut has no user activation in most browsers; asking for a tap
    // is more reliable than starting an AudioContext that stays suspended.
    toast('Tap 🎤 to start voice');
    history.replaceState(null, '', location.pathname);
  }
})();

// ── Real-time Voice — PCM16 WebSocket → Gemini Live ────────────────────────
const micBtn = document.getElementById('mic-btn');
let _voiceWs = null;
let _voiceCtx = null;
let _micStm = null;
let _audioNd = null;
let _voiceStarting = false;

function _micIdle() {
  micBtn.textContent = '🎤';
  micBtn.title = 'Voice — tap to speak';
  micBtn.classList.remove('recording');
}

// Float32 PCM → resample to 16 kHz + convert to Int16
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
  return out.buffer;
}

function _sendMicState(active) {
  if (sock && sock.readyState === 1) {
    sock.send(JSON.stringify({ v: 1, type: 'mic_state', device_id: _deviceId, active }));
  }
}

function _showVoiceSetup() {
  if (document.getElementById('voice-setup')) return;
  const origin = location.origin;
  const card = document.createElement('div');
  card.id = 'voice-setup';
  card.style.cssText = [
    'align-self:stretch', 'background:rgba(99,102,241,0.07)',
    'border:1px solid rgba(99,102,241,0.22)', 'border-radius:14px',
    'padding:16px 18px', 'font-size:13px', 'line-height:1.8',
  ].join(';');
  card.innerHTML =
    '<div style="font-weight:700;color:#818cf8;margin-bottom:10px">🎤 Voice needs a secure origin</div>' +
    '<div style="color:#8899aa">Open S.A.N.T.O over HTTPS (a tunnel URL works) or on localhost, ' +
    'then allow microphone access when the browser asks. This page is at ' +
    '<span id="flags-url" style="background:rgba(255,255,255,0.07);padding:2px 8px;border-radius:4px;user-select:all">' +
    esc(origin) + '</span></div>';
  feed.appendChild(card);
  feed.scrollTop = feed.scrollHeight;
  card.querySelector('#flags-url').addEventListener('click', () => {
    navigator.clipboard?.writeText(origin).then(() => toast('URL copied!')).catch(() => {});
  });
}

async function doMic() {
  if (_voiceWs || _voiceStarting) { _stopVoice(); return; }
  _voiceStarting = true;

  if (!navigator.mediaDevices?.getUserMedia || !window.isSecureContext) {
    _voiceStarting = false;
    _showVoiceSetup();
    return;
  }

  let stream, ctx, ws;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
    try { ctx = new AudioContext({ sampleRate: 16000 }); }
    catch (_) { ctx = new AudioContext(); }
    if (ctx.state === 'suspended') await ctx.resume();

    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    ws = new WebSocket(
      `${proto}://${location.host}/ws/phone-audio?token=${encodeURIComponent(_authToken)}`
    );
    ws.binaryType = 'arraybuffer';
    _voiceWs  = ws;          // set before the async onopen to stop double taps
    _voiceCtx = ctx;
    _micStm   = stream;
  } catch (e) {
    _voiceStarting = false;
    sys(e.name === 'NotAllowedError'
      ? 'Microphone denied — allow it in the browser site settings.'
      : 'Mic error: ' + (e.message || e.name));
    if (stream) stream.getTracks().forEach(t => t.stop());
    return;
  }

  ws.onopen = async () => {
    _voiceStarting = false;
    const rate = ctx.sampleRate;
    const src  = ctx.createMediaStreamSource(stream);

    const wCode = `class J extends AudioWorkletProcessor{process(i){const c=i[0]?.[0];if(c)this.port.postMessage(c.slice());return true;}}registerProcessor('j',J);`;
    try {
      const burl = URL.createObjectURL(new Blob([wCode], { type: 'application/javascript' }));
      await ctx.audioWorklet.addModule(burl);
      URL.revokeObjectURL(burl);
      const nd = new AudioWorkletNode(ctx, 'j');
      let pbuf = [], plen = 0;
      nd.port.onmessage = e => {
        const chunk = new Int16Array(_f32toPcm16(e.data, rate));
        pbuf.push(chunk); plen += chunk.length;
        if (plen >= 1024) {
          const out = new Int16Array(plen); let off = 0;
          for (const c of pbuf) { out.set(c, off); off += c.length; }
          if (ws.readyState === 1) ws.send(out.buffer);
          pbuf = []; plen = 0;
        }
      };
      // A worklet with no path to the destination can be silently not pulled.
      // Zero gain keeps the graph alive without playing the mic back locally.
      const sink = ctx.createGain();
      sink.gain.value = 0;
      src.connect(nd); nd.connect(sink); sink.connect(ctx.destination);
      _audioNd = nd;
    } catch (_) {
      const sp = ctx.createScriptProcessor(4096, 1, 1);
      sp.onaudioprocess = e => {
        if (ws.readyState === 1) ws.send(_f32toPcm16(e.inputBuffer.getChannelData(0), rate));
      };
      src.connect(sp); sp.connect(ctx.destination);
      _audioNd = sp;
    }

    micBtn.textContent = '⏹';
    micBtn.title = 'Tap to stop';
    micBtn.classList.add('recording');
    sys('Voice live — speak now. Tap ⏹ when done.');
    toast('🎤 Live');
    _sendMicState(true);
  };

  ws.onclose = () => { _voiceStarting = false; _stopVoice(); };
  ws.onerror = () => { sys('Voice connection failed.'); _stopVoice(); };
}

function _stopVoice() {
  _sendMicState(false);
  if (_voiceWs) {
    const w = _voiceWs; _voiceWs = null;
    if (w.readyState < 2) w.close();
  }
  if (_audioNd)  { try { _audioNd.disconnect(); } catch (_) {} _audioNd = null; }
  if (_voiceCtx) { try { _voiceCtx.close(); } catch (_) {} _voiceCtx = null; }
  if (_micStm)   { _micStm.getTracks().forEach(t => t.stop()); _micStm = null; }
  _voiceStarting = false;
  _micIdle();
}

window.addEventListener('pagehide', _stopVoice);

// ── Installable app (PWA) ───────────────────────────────────────────────────
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  });
}
let _installPrompt = null;
window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  _installPrompt = e;
  const b = document.getElementById('install');
  if (b) b.style.display = 'block';
});
window.addEventListener('appinstalled', () => {
  _installPrompt = null;
  const b = document.getElementById('install');
  if (b) b.style.display = 'none';
  toast('S.A.N.T.O installed');
});
async function installApp() {
  if (!_installPrompt) {
    toast('Use your browser menu → Add to Home Screen');
    return;
  }
  _installPrompt.prompt();
  await _installPrompt.userChoice;
  _installPrompt = null;
  const b = document.getElementById('install');
  if (b) b.style.display = 'none';
}
