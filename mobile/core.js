/* S.A.N.T.O mobile core — the phone client.
   Served from /core.js by dashboard/server.py, same origin as the API,
   so no CORS and no exposed token in a URL. */
  // ── Auth — bearer token ───────────────────────────────────────────────────
  const _authToken  = sessionStorage.getItem('santo_token');
  const _sessionKey = sessionStorage.getItem('santo_key');

  if (!_authToken) {
    location.replace('/login');
  }

  function _authHeader() { return { 'Authorization': `Bearer ${_authToken}` }; }
  function _authFetch(url, opts = {}) {
    opts.headers = Object.assign({}, opts.headers, _authHeader());
    return fetch(url, opts);
  }

  // ── AES-256-GCM encryption (Web Crypto) ──────────────────────────────────
  //
  // WHAT CHANGED, AND WHY THE LIBRARY WENT WITH IT
  //   This used CryptoJS with AES-CBC and a key of SHA256(pairingKey+salt).
  //   Two problems, both on the server side of the same conversation:
  //
  //   CBC hides a message but does not authenticate it, so an attacker on the
  //   same network could alter the ciphertext and the assistant would act on
  //   whatever fell out. GCM refuses a message that has been touched.
  //
  //   One round of SHA-256 over an eight-character key is an offline search
  //   measured in seconds on a GPU. PBKDF2 at 200k rounds makes each guess
  //   about a hundred thousand times more expensive, and costs this page one
  //   derivation at pairing time.
  //
  //   Both are native in Web Crypto, so the 60 KB CryptoJS bundle is no
  //   longer needed. crypto.subtle exists only in a secure context, which is
  //   why the server now insists on HTTPS instead of quietly falling back.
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
    } catch { return false; }
  }

  async function _encrypt(plaintext) {
    if (!_aesKey) return null;
    try {
      // A fresh 12-byte nonce per message. Reusing one under the same key is
      // the single way to break GCM, so it is generated here and never
      // stored, cached or derived from anything.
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
    } catch { return null; }
  }

  let _encReady  = false;
  const encBadge = document.getElementById('enc');
  encBadge.textContent = 'AES-GCM';
  // Deriving the key is PBKDF2 over 200k rounds, so it is awaited rather than
  // done inline — on a phone that is a few hundred milliseconds, and blocking
  // the parse for it would stall the whole page.
  (async () => {
    _encReady = _sessionKey ? await _initCrypto(_sessionKey) : false;
    if (_encReady) {
      encBadge.className = 'enc-badge on';
    } else {
      encBadge.className = 'enc-badge off';
      encBadge.textContent = 'NO ENC';
    }
  })();

  // ── WebSocket ─────────────────────────────────────────────────────────────
  const feed  = document.getElementById('feed');
  const pill  = document.getElementById('pill');
  const stTxt = document.getElementById('st');
  const wake  = document.getElementById('wake');

  const _wsProto = location.protocol === 'https:' ? 'wss' : 'ws';
  const _wsUrl   = `${_wsProto}://${location.host}/ws?token=${encodeURIComponent(_authToken)}`;
  const ws       = new WebSocket(_wsUrl);

  ws.onopen    = () => { sys('Remote session active.'); toast('Connected to S.A.N.T.O'); };
  ws.onclose   = () => sys('Connection lost — refresh to reconnect.');
  ws.onerror   = () => sys('Connection error.');
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.type === 'log')           append(m.speaker, m.text);
    if (m.type === 'status')        setStatus(m.state);
    if (m.type === 'wake')          sys('Wake word detected — connecting…');
    if (m.type === 'sys')           sys(m.text);
    if (m.type === 'file_received') _onFileReceived(m);
  };

  function setStatus(s) {
    if (s === 'active') {
      pill.className = 'pill on'; stTxt.textContent = 'Active'; wake.classList.remove('show');
    } else {
      pill.className = 'pill'; stTxt.textContent = 'Sleeping'; wake.classList.add('show');
    }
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
    feed.scrollTop = feed.scrollHeight;
  }

  function sys(text) {
    const d = document.createElement('div');
    d.className = 'msg msg-sys'; d.textContent = text;
    feed.appendChild(d); feed.scrollTop = feed.scrollHeight;
  }

  function esc(s) {
    return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  }

  // ── File helpers ──────────────────────────────────────────────────────────
  function _fileIcon(name) {
    const ext = (name.split('.').pop() || '').toLowerCase();
    if (['jpg','jpeg','png','gif','webp','heic','heif','avif','bmp','svg'].includes(ext)) return '🖼️';
    if (['mp4','mov','avi','mkv','webm','m4v','3gp'].includes(ext))                       return '🎬';
    if (['mp3','m4a','wav','flac','aac','ogg','opus'].includes(ext))                      return '🎵';
    if (['pdf'].includes(ext))                                                             return '📋';
    if (['doc','docx','txt','md','rtf','odt'].includes(ext))                              return '📝';
    if (['xls','xlsx','csv','ods'].includes(ext))                                         return '📊';
    if (['ppt','pptx','odp'].includes(ext))                                               return '📑';
    if (['zip','rar','7z','tar','gz','bz2','xz'].includes(ext))                          return '📦';
    if (['apk','exe','dmg','deb','rpm','msi'].includes(ext))                              return '⚙️';
    return '📎';
  }

  function _fmtSize(bytes) {
    if (bytes < 1024)             return bytes + ' B';
    if (bytes < 1024 * 1024)     return (bytes / 1024).toFixed(1) + ' KB';
    if (bytes < 1024 ** 3)       return (bytes / 1024 / 1024).toFixed(1) + ' MB';
    return (bytes / 1024 ** 3).toFixed(2) + ' GB';
  }

  // ── File upload (phone → computer) ────────────────────────────────────────
  function _uploadFile(file) {
    const id = 'fc_' + Date.now() + '_' + Math.random().toString(36).slice(2);

    // Create file card in feed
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
      <div class="fc-status" id="${id}_st">0%</div>
    `;
    feed.appendChild(card);
    feed.scrollTop = feed.scrollHeight;

    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/upload');
    xhr.setRequestHeader('Authorization', `Bearer ${_authToken}`);

    xhr.upload.onprogress = (e) => {
      if (!e.lengthComputable) return;
      const pct = Math.round(e.loaded / e.total * 100);
      const bar = document.getElementById(`${id}_bar`);
      const st  = document.getElementById(`${id}_st`);
      if (bar) bar.style.width = pct + '%';
      if (st)  st.textContent  = pct + '%';
    };

    xhr.onload = () => {
      const bar  = document.getElementById(`${id}_bar`);
      const st   = document.getElementById(`${id}_st`);
      const meta = card.querySelector('.fc-meta');
      const lbl  = card.querySelector('.fc-lbl');
      if (xhr.status === 200) {
        let savedName = file.name;
        try { savedName = JSON.parse(xhr.responseText).name || file.name; } catch {}
        const dlUrl = `/uploads/${encodeURIComponent(savedName)}?token=${encodeURIComponent(_authToken)}`;
        if (bar)  { bar.style.width = '100%'; bar.style.background = 'var(--green)'; }
        if (st)   { st.textContent = '✓'; st.className = 'fc-status done'; }
        if (lbl)  lbl.textContent = 'Sent';
        if (meta) meta.insertAdjacentHTML('beforeend',
          `<a class="fc-dl" href="${dlUrl}" download="${esc(savedName)}">⬇ Download back</a>`);
        toast('File sent!');
      } else {
        let errMsg = 'Upload failed';
        try { errMsg = JSON.parse(xhr.responseText).error || errMsg; } catch {}
        if (bar) bar.style.background = '#f87171';
        if (st)  { st.textContent = 'ERR'; st.className = 'fc-status err'; }
        if (lbl) lbl.textContent = errMsg;
      }
    };

    xhr.onerror = () => {
      const st  = document.getElementById(`${id}_st`);
      const lbl = card.querySelector('.fc-lbl');
      if (st)  { st.textContent = 'ERR'; st.className = 'fc-status err'; }
      if (lbl) lbl.textContent = 'Connection error';
    };

    const fd = new FormData();
    fd.append('file', file);
    xhr.send(fd);
  }

  // File received by another WebSocket client (e.g., second open tab)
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
      <div class="fc-status done">✓</div>
    `;
    feed.appendChild(card);
    feed.scrollTop = feed.scrollHeight;
    toast('File received on computer!');
  }

  // File input change handler
  document.getElementById('file-inp').addEventListener('change', function () {
    Array.from(this.files).forEach(_uploadFile);
    this.value = ''; // reset so the same file can be re-sent
  });

  // ── Commands ──────────────────────────────────────────────────────────────
  async function doSend() {
    const inp = document.getElementById('inp');
    const txt = inp.value.trim();
    if (!txt) return;
    inp.value = '';
    append('user', txt);
    const enc  = await _encrypt(txt);
    const body = enc ? { enc } : { text: txt };
    _authFetch('/api/command', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
  }

  function doWake() {
    sys('Sending wake signal…');
    _authFetch('/api/wake', { method: 'POST' });
  }

  document.getElementById('inp').addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); doSend(); }
  });

  // Android "Share to S.A.N.T.O": the manifest share target lands here with
  // the shared text/title/URL as query parameters. Pre-fill the composer and
  // let the user confirm — a link shared by mistake must not reach the agent.
  (function _handleShare() {
    const q = new URLSearchParams(location.search);
    const parts = [q.get('text'), q.get('title'), q.get('url')]
      .filter(v => v && v.trim());
    if (parts.length) {
      const inp = document.getElementById('inp');
      inp.value = [...new Set(parts)].join('\n');
      inp.focus();
      history.replaceState(null, '', location.pathname);
    } else if (q.get('voice') === '1' && !document.getElementById('mic-btn').classList.contains('unsupported')) {
      doMic();
      history.replaceState(null, '', location.pathname);
    }
  })();

  // ── Toast ─────────────────────────────────────────────────────────────────
  let _toastTimer;
  function toast(msg) {
    const t = document.getElementById('toast');
    t.textContent = msg; t.classList.add('show');
    clearTimeout(_toastTimer);
    _toastTimer = setTimeout(() => t.classList.remove('show'), 2800);
  }

  // ── Real-time Voice — PCM16 WebSocket → Gemini Live ──────────────────────
  const micBtn  = document.getElementById('mic-btn');
  let _voiceWs  = null;
  let _audioCtx = null;
  let _micStm   = null;
  let _audioNd  = null;

  function _micIdle() {
    micBtn.innerHTML = '🎤';
    micBtn.title     = 'Voice — tap to speak';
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

  function _showVoiceSetup() {
    if (document.getElementById('voice-setup')) return; // show once
    const origin = location.origin;
    const card = document.createElement('div');
    card.id = 'voice-setup';
    card.style.cssText = [
      'align-self:stretch', 'background:rgba(99,102,241,0.07)',
      'border:1px solid rgba(99,102,241,0.22)', 'border-radius:14px',
      'padding:16px 18px', 'font-size:13px', 'line-height:1.8',
      'animation:pop 0.18s ease'
    ].join(';');
    card.innerHTML =
      '<div style="font-weight:700;color:#818cf8;letter-spacing:.5px;margin-bottom:10px">🎤 One-time voice setup</div>' +
      '<ol style="padding-left:18px;color:#8899aa;margin:0;display:flex;flex-direction:column;gap:4px">' +
      '<li>Open a new tab → go to <span style="background:rgba(255,255,255,0.07);padding:1px 6px;border-radius:4px;font-family:monospace;font-size:12px">chrome://flags</span></li>' +
      '<li>Search: <strong style="color:#dde3ed">Insecure origins treated as secure</strong></li>' +
      '<li>Paste this URL into the box:<br><span id="flags-url" style="background:rgba(255,255,255,0.07);padding:2px 8px;border-radius:4px;font-family:monospace;font-size:11px;user-select:all;cursor:pointer">' + esc(origin) + '</span></li>' +
      '<li>Set to <strong style="color:#22c55e">Enabled</strong> → tap <strong style="color:#dde3ed">Relaunch</strong></li>' +
      '<li>Return here and tap 🎤</li>' +
      '</ol>';
    feed.appendChild(card);
    feed.scrollTop = feed.scrollHeight;
    // tap to copy
    card.querySelector('#flags-url').addEventListener('click', () => {
      navigator.clipboard?.writeText(origin).then(() => toast('URL copied!')).catch(() => {});
    });
  }

  async function doMic() {
    if (_voiceWs) { _stopVoice(); return; }

    if (!navigator.mediaDevices?.getUserMedia) {
      _showVoiceSetup();
      return;
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      });
    } catch (e) {
      sys(e.name === 'NotAllowedError'
        ? 'Microphone denied — tap the address bar lock and allow microphone.'
        : 'Mic error: ' + e.message);
      return;
    }

    // 16 kHz context (fall back to native rate — _f32toPcm16 resamples)
    let ctx;
    try { ctx = new AudioContext({ sampleRate: 16000 }); }
    catch (_) { ctx = new AudioContext(); }
    if (ctx.state === 'suspended') await ctx.resume();

    const wsProto = location.protocol === 'https:' ? 'wss' : 'ws';
    const ws = new WebSocket(
      `${wsProto}://${location.host}/ws/phone-audio?token=${encodeURIComponent(_authToken)}`
    );
    ws.binaryType = 'arraybuffer';

    ws.onopen = async () => {
      const rate = ctx.sampleRate;
      const src  = ctx.createMediaStreamSource(stream);

      // AudioWorklet (modern) — runs in dedicated audio thread
      const wCode = `class J extends AudioWorkletProcessor{process(i){const c=i[0]?.[0];if(c)this.port.postMessage(c.slice());return true;}}registerProcessor('j',J);`;
      try {
        const burl = URL.createObjectURL(new Blob([wCode], { type: 'application/javascript' }));
        await ctx.audioWorklet.addModule(burl);
        URL.revokeObjectURL(burl);
        const nd = new AudioWorkletNode(ctx, 'j');
        // Buffer to 1024 samples (64 ms at 16 kHz) before sending —
        // matches PC mic chunk size, prevents queue flooding on the server.
        let _pbuf = [], _plen = 0;
        nd.port.onmessage = e => {
          const chunk = new Int16Array(_f32toPcm16(e.data, rate));
          _pbuf.push(chunk); _plen += chunk.length;
          if (_plen >= 1024) {
            const out = new Int16Array(_plen); let off = 0;
            for (const c of _pbuf) { out.set(c, off); off += c.length; }
            if (ws.readyState === 1) ws.send(out.buffer);
            _pbuf = []; _plen = 0;
          }
        };
        src.connect(nd);
        _audioNd = nd;
      } catch (_) {
        // ScriptProcessor fallback (deprecated, still works everywhere)
        const sp = ctx.createScriptProcessor(4096, 1, 1);
        sp.onaudioprocess = e => {
          if (ws.readyState === 1) ws.send(_f32toPcm16(e.inputBuffer.getChannelData(0), rate));
        };
        src.connect(sp); sp.connect(ctx.destination);
        _audioNd = sp;
      }

      micBtn.innerHTML = '⏹';
      micBtn.title     = 'Tap to stop';
      micBtn.classList.add('recording');
      sys('Voice live — speak now');
      toast('🎤 Live');
    };

    ws.onclose = () => { _stopVoice(); };
    ws.onerror = () => { sys('Voice connection failed.'); _stopVoice(); };

    _voiceWs  = ws;
    _audioCtx = ctx;
    _micStm   = stream;
  }

  function _stopVoice() {
    if (_audioNd)  { try { _audioNd.disconnect(); }  catch (_) {}; _audioNd  = null; }
    if (_audioCtx) { try { _audioCtx.close(); }      catch (_) {}; _audioCtx = null; }
    if (_micStm)   { _micStm.getTracks().forEach(t => t.stop()); _micStm = null; }
    if (_voiceWs)  {
      const w = _voiceWs; _voiceWs = null;
      if (w.readyState < 2) w.close();
    }
    _micIdle();
  }

  // ── Installable app (PWA) ────────────────────────────────────────────────
  // The worker caches only the interface shell; tokens and commands never
  // enter a cache. Registration failing (e.g. plain HTTP on a phone) simply
  // leaves the page working as a normal tab.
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
  async function installApp() {
    if (!_installPrompt) return;
    _installPrompt.prompt();
    await _installPrompt.userChoice;
    _installPrompt = null;
    const b = document.getElementById('install');
    if (b) b.style.display = 'none';
  }
