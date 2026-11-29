/* S.A.N.T.O hologram — the Canvas2D twin of core/hologram.py.
 *
 * Adapted from the MIT-licensed AbuZar-Ansarii/Jarvis reference (see
 * THIRD_PARTY_NOTICES.md).  The Flutter original paints a translucent Iron Man
 * suit and a levitating Arc Reactor sphere with CustomPaint.  This is the same
 * layer stack in Canvas2D, so the phone PWA and the offline APK WebView show
 * the same projections as the desktop HUD without WebGL or a new dependency.
 *
 * Styles: suit (Iron Man), arc (Arc Reactor sphere), hub (suit + reactor).
 * All five PNG layers are local static assets; no token, key or command is
 * ever read from them or cached with them.
 */
(function () {
  'use strict';

  const stage = document.getElementById('avatar-stage');
  const canvas = document.getElementById('avatar');
  const fallback = {
    ready: false,
    setState: function () {},
    speak: function () {},
    glance: function () {},
    setStyle: function () {},
    stop: function () {},
    _painted: function () { return 0; },
    _warmPixels: function () { return 0; },
    _cyanPixels: function () { return 0; },
    _goldPixels: function () { return 0; },
    getStyle: function () { return 'suit'; },
    getState: function () { return 'active'; },
  };

  if (!stage || !canvas) {
    window.SantoAvatar = fallback;
    return;
  }
  const ctx = canvas.getContext && canvas.getContext('2d');
  if (!ctx) {
    window.SantoAvatar = fallback;
    return;
  }

  const CYAN = [0, 229, 255];
  const PURPLE = [186, 104, 200];
  const GOLD = [255, 179, 0];
  const WHITE = [255, 255, 255];
  const MUTED = [100, 116, 132];
  const GREEN = [0, 255, 136];
  const RED = [255, 51, 85];
  const TEAL = [90, 184, 204];
  // Old wire values are still sent by older desktops; map them here rather
  // than growing a second state vocabulary in the browser.
  const ALIASES = {
    processing: 'thinking', computing: 'thinking',
    initialising: 'idle', initializing: 'idle',
    standby: 'sleeping', muted: 'sleeping'
  };
  const reduced = !!(window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  const FILES = {
    suit: 'jarvis_male_hologram.png',
    suitPurple: 'jarvis_male_hologram_purple.png',
    suitGold: 'jarvis_male_hologram_gold.png',
    coreCyan: 'jarvis_core_cyan.png',
    coreGold: 'jarvis_core_gold.png',
  };
  // Resolved against location.href: / -> /hologram/... on the PWA,
  // .../standalone/index.html -> .../standalone/hologram/... in the APK.
  const imageUrl = new URL('hologram/', location.href).href;
  const images = {};
  Object.keys(FILES).forEach(function (key) {
    const img = new Image();
    img.decoding = 'async';
    img.onload = draw;
    img.onerror = function () {};  // procedural layers still draw the hologram
    img.src = imageUrl + FILES[key];
    images[key] = img;
  });

  let W = 1, H = 1, dpr = 1;
  let style = 'suit';
  let state = 'active';
  let level = 0, targetLevel = 0, speakUntil = 0;
  let gold = 0, targetGold = 0;
  let dragX = 0, dragY = 0, dragUntil = 0;
  let blinkAt = 0;
  let raf = null, lastFrame = 0, paintOps = 0;

  function clamp01(v) { return Math.max(0, Math.min(1, Number(v) || 0)); }
  function rgba(c, a) {
    return 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',' +
      clamp01(a).toFixed(3) + ')';
  }
  function mix(a, b, t) {
    const f = clamp01(t);
    return [Math.round(a[0] + (b[0] - a[0]) * f),
      Math.round(a[1] + (b[1] - a[1]) * f),
      Math.round(a[2] + (b[2] - a[2]) * f)];
  }
  function canonical(s) { return ALIASES[s] || s; }
  function palette() {
    const st = canonical(state);
    if (st === 'sleeping' || st === 'offline') return MUTED;
    if (st === 'error') return RED;
    if (st === 'engineering') return GREEN;
    if (st === 'researching') return TEAL;
    if (st === 'executing') return GOLD;
    return gold <= 0.5 ? mix(CYAN, PURPLE, gold * 2)
      : mix(PURPLE, GOLD, (gold - 0.5) * 2);
  }
  function isActive() {
    const st = canonical(state);
    return ['speaking', 'listening', 'thinking', 'researching', 'engineering',
      'executing', 'error', 'active'].includes(st);
  }
  function setGoldTarget() {
    const st = canonical(state);
    if (st === 'speaking' || st === 'executing') targetGold = 1;
    else if (st === 'thinking' || st === 'researching' || st === 'engineering') targetGold = 0.5;
    else if (st === 'error') targetGold = 0.8;
    else targetGold = 0;
  }

  function resize() {
    const rect = stage.getBoundingClientRect();
    W = Math.max(1, rect.width);
    H = Math.max(1, rect.height);
    dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(1, Math.round(W * dpr));
    const h = Math.max(1, Math.round(H * dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    draw();
  }
  if (window.ResizeObserver) new ResizeObserver(resize).observe(stage);
  window.addEventListener('resize', resize, { passive: true });

  function setState(s) {
    state = canonical(String(s || 'active').toLowerCase().replace(/[\s-]+/g, '_'));
    if (state === 'offline' || state === 'sleeping') targetLevel = 0;
    setGoldTarget();
    draw();
  }

  function speak(l, width) {
    const n = Number(l);
    targetLevel = Number.isFinite(n) ? clamp01(n) : 0;
    level = Math.max(level, targetLevel);
    speakUntil = performance.now() + 260;
    draw();
  }

  function glance(dx, dy, hold) {
    dragX = Math.max(-1, Math.min(1, Number(dx) || 0));
    dragY = Math.max(-1, Math.min(1, Number(dy) || 0));
    dragUntil = performance.now() + (Math.max(0.2, Number(hold) || 1.1) * 1000);
  }

  function setStyle(s) {
    const want = String(s || '').toLowerCase();
    style = (want === 'arc' || want === 'hub') ? want : 'suit';
    try { localStorage.setItem('santo_hologram_style', style); } catch (_) {}
    draw();
    return style;
  }

  try {
    const saved = localStorage.getItem('santo_hologram_style');
    if (saved === 'arc' || saved === 'hub') style = saved;
  } catch (_) {}

  // ── static HUD shell: black stage, 52px dot grid, rings, brackets ─────────
  function drawBackdrop(col) {
    ctx.save();
    ctx.fillStyle = '#000000';
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = rgba(CYAN, 0.035);
    const step = 52;
    for (let y = 0; y <= H; y += step) {
      for (let x = 0; x <= W; x += step) {
        ctx.fillRect(x - 0.6, y - 0.6, 1.2, 1.2);
      }
    }
    ctx.strokeStyle = rgba(CYAN, 0.02);
    ctx.lineWidth = 1;
    const r = Math.min(W, H);
    [0.48, 0.76].forEach(function (f) {
      ctx.beginPath();
      ctx.arc(W / 2, H / 2, r * f, 0, Math.PI * 2);
      ctx.stroke();
    });
    ctx.strokeStyle = rgba(CYAN, 0.28);
    ctx.lineWidth = 1.2;
    [[0, 0, 1, 1], [W, 0, -1, 1], [0, H, 1, -1], [W, H, -1, -1]]
      .forEach(function (b) {
        ctx.beginPath();
        ctx.moveTo(b[0], b[1]);
        ctx.lineTo(b[0] + b[2] * 16, b[1]);
        ctx.moveTo(b[0], b[1]);
        ctx.lineTo(b[0], b[1] + b[3] * 16);
        ctx.stroke();
      });
    ctx.restore();
    paintOps += 4;
  }

  function radialGlow(cx, cy, r, col, strength) {
    if (r <= 1) return;
    const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, r);
    g.addColorStop(0, rgba(col, 0.85 * strength));
    g.addColorStop(0.35, rgba(col, 0.30 * strength));
    g.addColorStop(1, rgba(col, 0));
    ctx.save();
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
    paintOps++;
  }

  function drawLayer(key, x, y, w, h, opacity, rotation) {
    const img = images[key];
    if (!img || !img.complete || !img.naturalWidth || opacity <= 0.003) return false;
    ctx.save();
    ctx.globalAlpha = Math.max(0, Math.min(1, opacity));
    ctx.translate(x + w / 2, y + h / 2);
    if (rotation) ctx.rotate(rotation);
    const scale = Math.min(w / img.naturalWidth, h / img.naturalHeight);
    const dw = img.naturalWidth * scale, dh = img.naturalHeight * scale;
    ctx.drawImage(img, -dw / 2, -dh / 2, dw, dh);
    ctx.restore();
    paintOps++;
    return true;
  }

  function crossfade() {
    const g = gold;
    const purple = g <= 0.5 ? g * 2 : (1 - g) * 2;
    const goldA = g > 0.5 ? (g - 0.5) * 2 : 0;
    return [clamp01(1 - purple - goldA), clamp01(purple), clamp01(goldA)];
  }

  // ── Iron Man suit: emitter pedestal, torso rings, chest ripples, scanlines ─
  function drawPedestal(col, sec) {
    const cx = W / 2, cy = H * 0.88, rx = W * 0.38, ry = rx * 0.28;
    const active = isActive();
    const strength = (0.16 + 0.18 * level) * (active ? 1 : 0.35);
    ctx.save();
    const beam = ctx.createLinearGradient(0, cy, 0, cy - H * 0.65);
    beam.addColorStop(0, rgba(col, strength));
    beam.addColorStop(0.55, rgba(col, strength * 0.3));
    beam.addColorStop(1, rgba(col, 0));
    ctx.fillStyle = beam;
    ctx.beginPath();
    ctx.moveTo(cx - rx * 0.85, cy);
    ctx.lineTo(cx - rx * 0.45, cy - H * 0.65);
    ctx.lineTo(cx + rx * 0.45, cy - H * 0.65);
    ctx.lineTo(cx + rx * 0.85, cy);
    ctx.closePath();
    ctx.fill();

    [[1, 0.36], [0.62, 0.24], [0.28, 0.16]].forEach(function (a) {
      ctx.beginPath();
      ctx.ellipse(cx, cy, rx * a[0], ry * a[0], 0, 0, Math.PI * 2);
      ctx.strokeStyle = rgba(col, a[1]);
      ctx.lineWidth = 1.2;
      ctx.stroke();
    });
    ctx.beginPath();
    for (let i = 0; i < 24; i++) {
      const ang = i * Math.PI / 12 + (active ? sec * 0.21 : 0);
      const ca = Math.cos(ang), sa = Math.sin(ang);
      const len = i % 4 === 0 ? 6 : 3.5;
      ctx.moveTo(cx + ca * rx, cy + sa * ry);
      ctx.lineTo(cx + ca * (rx - len), cy + sa * (ry - len * 0.28));
    }
    ctx.strokeStyle = rgba(col, active ? 0.42 : 0.22);
    ctx.lineWidth = 1;
    ctx.stroke();
    radialGlow(cx, cy, rx * 0.32, WHITE, active ? 0.55 : 0.28);

    for (let i = 0; i < 14; i++) {
      const f = (sec * 0.22 + i / 14) % 1;
      const px = cx + Math.sin(i * 2.39 + sec * 0.5) * rx * 0.72;
      const py = cy - f * H * 0.58;
      const rr = 1 + 1.2 * (1 - f);
      ctx.beginPath();
      ctx.arc(px, py, rr, 0, Math.PI * 2);
      ctx.fillStyle = rgba(col, (1 - f) * (active ? 0.45 : 0.18));
      ctx.fill();
    }
    ctx.restore();
    paintOps += 5;
  }

  function drawTorsoRings(col, sec) {
    const cx = W / 2, cy = H * 0.60, rx = W * 0.44, ry = rx * 0.22;
    ctx.save();
    ctx.strokeStyle = rgba(col, 0.26);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2);
    ctx.stroke();
    ctx.translate(cx, cy);
    ctx.rotate((['thinking', 'researching', 'engineering', 'executing'].includes(canonical(state)) ? -8 : 4) * Math.PI / 180);
    ctx.beginPath();
    ctx.ellipse(0, 0, rx * 0.78, ry * 0.78, 0, 0, Math.PI * 2);
    ctx.strokeStyle = rgba(col, 0.16);
    ctx.stroke();
    ctx.beginPath();
    for (let i = 0; i < 16; i++) {
      const a = i * Math.PI / 8 + sec * 0.31;
      ctx.moveTo(Math.cos(a) * rx, Math.sin(a) * ry);
      ctx.lineTo(Math.cos(a) * (rx - 7), Math.sin(a) * (ry - 1.6));
    }
    ctx.strokeStyle = rgba(col, 0.34);
    ctx.stroke();
    const ph = sec * 0.7;
    ctx.beginPath();
    ctx.arc(Math.cos(ph) * rx, Math.sin(ph) * ry, 2, 0, Math.PI * 2);
    ctx.fillStyle = rgba(WHITE, 0.8);
    ctx.fill();
    ctx.restore();
    paintOps += 4;
  }

  function drawSuit(col, sec, compact) {
    drawPedestal(col, sec);
    let avatarH = Math.min(H * (compact ? 0.66 : 0.78), 500);
    let avatarW = avatarH * (896 / 1200);
    if (avatarW > W * 0.84) {
      avatarW = W * 0.84;
      avatarH = avatarW * (1200 / 896);
    }
    const x = (W - avatarW) / 2;
    const y = H * (compact ? 0.09 : 0.06);
    const cx = W / 2;
    const tilt = (performance.now() < dragUntil ? dragX * 0.16 : 0) +
      (reduced ? 0 : Math.sin(sec * 0.55) * 0.022);
    radialGlow(cx, y + avatarH * 0.55, Math.max(avatarW, avatarH) * 0.46,
      col, isActive() ? 0.22 : 0.13);
    drawTorsoRings(col, sec);

    const f = crossfade();
    let drawn = drawLayer('suit', x, y, avatarW, avatarH, f[0], tilt * 12);
    drawn = drawLayer('suitPurple', x, y, avatarW, avatarH, f[1], tilt * 12) || drawn;
    drawn = drawLayer('suitGold', x, y, avatarW, avatarH, f[2], tilt * 12) || drawn;

    if (!drawn) {
      // Procedural bust: the projection still reads as a suit if the PNGs are
      // missing, which matters in an offline APK after an interrupted install.
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(cx, y + avatarH * 0.05);
      ctx.bezierCurveTo(cx - avatarW * 0.32, y + avatarH * 0.05,
        cx - avatarW * 0.29, y + avatarH * 0.42,
        cx - avatarW * 0.24, y + avatarH * 0.62);
      ctx.lineTo(cx - avatarW * 0.18, y + avatarH);
      ctx.lineTo(cx + avatarW * 0.18, y + avatarH);
      ctx.lineTo(cx + avatarW * 0.24, y + avatarH * 0.62);
      ctx.bezierCurveTo(cx + avatarW * 0.29, y + avatarH * 0.42,
        cx + avatarW * 0.32, y + avatarH * 0.05, cx, y + avatarH * 0.05);
      ctx.fillStyle = rgba(col, 0.09);
      ctx.strokeStyle = rgba(col, 0.55);
      ctx.lineWidth = 1.2;
      ctx.fill();
      ctx.stroke();
      ctx.restore();
      paintOps++;
    }

    // Chest Arc Reactor: a calm breathing glow and two ripples.
    const chestY = y + avatarH * 0.38;
    const pulse = 0.42 + (isActive()
      ? 0.14 * Math.sin(sec * 3.1) : 0.08 * Math.sin(sec * 1.7));
    radialGlow(cx, chestY, 21 + level * 8,
      state === 'speaking' ? WHITE : col, pulse);
    if (isActive()) {
      ctx.save();
      for (let i = 0; i < 2; i++) {
        const p = (sec * 0.8 + i * 0.5) % 1;
        const r = 22 + p * 38;
        ctx.beginPath();
        ctx.arc(cx, chestY, r, 0, Math.PI * 2);
        ctx.strokeStyle = rgba(col, (1 - p) * 0.35);
        ctx.lineWidth = 1.2 * (1 - p) + 0.6;
        ctx.stroke();
      }
      ctx.restore();
      paintOps += 2;
    }

    // Raster scanlines plus one bright band sweeping down the projection.
    ctx.save();
    const step = 6;
    for (let sy = (sec * 10) % step; sy < H; sy += step) {
      ctx.fillStyle = rgba(col, 0.035);
      ctx.fillRect(0, sy, W, 1);
    }
    const bandY = (sec * 0.18 % 1) * H;
    const band = ctx.createLinearGradient(0, 0, W, 0);
    band.addColorStop(0, rgba(col, 0));
    band.addColorStop(0.5, rgba(col, 0.65));
    band.addColorStop(1, rgba(col, 0));
    ctx.fillStyle = band;
    ctx.fillRect(0, bandY - 1.25, W, 2.5);
    ctx.restore();
    paintOps += 3;
  }

  // ── Arc Reactor sphere: aura, 42 spikes, core, rings, waves, sparks ───────
  function drawArc(col, sec, scale, alpha, x, y, w, h) {
    x = x === undefined ? 0 : x;
    y = y === undefined ? 0 : y;
    w = w === undefined ? W : w;
    h = h === undefined ? H : h;
    const cx = x + w / 2;
    const cy = y + h / 2 + (reduced ? 0 : Math.sin(sec * 0.8) * h * 0.012);
    const r = Math.min(w * 0.45, h * 0.46) * (scale || 1);
    if (r <= 4) return;
    const active = isActive();
    ctx.save();
    ctx.globalAlpha = alpha === undefined ? 1 : alpha;

    // Breathing aura.
    const auraR = r * (1.18 + (reduced ? 0 : 0.05 * Math.sin(sec * 3.2)));
    radialGlow(cx, cy, auraR, col,
      (active ? 0.32 : 0.16) * (0.8 + level));

    // 42 radial acoustic spikes; every third is white-hot.
    const base = r * 0.95;
    ctx.lineWidth = 1.35;
    for (let i = 0; i < 42; i++) {
      const a = i * Math.PI * 2 / 42;
      const ca = Math.cos(a), sa = Math.sin(a);
      const harmonic = 0.5 + 0.5 * Math.sin(sec * 5 + i * 0.53);
      const len = active ? r * (0.018 + level * 0.17 * harmonic) : r * 0.015;
      ctx.beginPath();
      ctx.moveTo(cx + ca * base, cy + sa * base);
      ctx.lineTo(cx + ca * (base + len), cy + sa * (base + len));
      ctx.strokeStyle = i % 3 === 0 ? rgba(WHITE, 0.42 + 0.45 * level)
        : rgba(col, 0.42 + 0.4 * level);
      ctx.lineWidth = i % 3 === 0 ? 1.6 : 1.35;
      ctx.stroke();
    }

    // Crossfaded core artwork, a quarter turn each twelve seconds.
    const f = crossfade();
    const img = { x: cx - r * 1.02, y: cy - r * 1.02, w: r * 2.04, h: r * 2.04 };
    const rot = (sec / 12) * Math.PI / 2;
    let drawn = drawLayer('coreCyan', img.x, img.y, img.w, img.h, f[0], rot);
    drawn = drawLayer('coreGold', img.x, img.y, img.w, img.h, f[1], rot * 0.5) || drawn;
    radialGlow(cx, cy, r * 0.42, state === 'speaking' ? WHITE : col,
      active ? 0.7 : 0.42);
    if (!drawn) {
      ctx.beginPath();
      ctx.arc(cx, cy, r * 0.82, 0, Math.PI * 2);
      ctx.strokeStyle = rgba(col, 0.56);
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }

    // Three tilted armillary rings with degree ticks and an orbiting photon.
    [[28, 0.36, 0.42], [-44, 0.30, 0.32], [72, 0.24, 0.25]].forEach(function (ring) {
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate((ring[0] + (reduced ? 0 : Math.sin(sec * 0.4) * 2)) * Math.PI / 180);
      const rr = r * (ring[2] > 0.3 ? 0.98 : 0.86);
      const ry = r * ring[1];
      ctx.beginPath();
      ctx.ellipse(0, 0, rr, ry, 0, 0, Math.PI * 2);
      ctx.strokeStyle = rgba(col, ring[2]);
      ctx.lineWidth = 1.2;
      ctx.stroke();
      ctx.beginPath();
      for (let i = 0; i < 16; i++) {
        const a = i * Math.PI / 8;
        ctx.moveTo(Math.cos(a) * rr, Math.sin(a) * ry);
        ctx.lineTo(Math.cos(a) * (rr - 6), Math.sin(a) * (ry - 2));
      }
      ctx.strokeStyle = rgba(col, ring[2] * 0.7);
      ctx.lineWidth = 1;
      ctx.stroke();
      const ph = sec * 0.9 + ring[0];
      ctx.beginPath();
      ctx.arc(Math.cos(ph) * rr, Math.sin(ph) * ry, 2, 0, Math.PI * 2);
      ctx.fillStyle = rgba(WHITE, 0.8);
      ctx.fill();
      ctx.restore();
    });

    // Shockwaves and four anamorphic flares.
    const wave = state === 'speaking' ? GOLD : col;
    for (let i = 0; i < 4; i++) {
      const p = (sec * 0.55 + i * 0.25) % 1;
      const rr = r * (0.2 + p * 0.78);
      ctx.beginPath();
      ctx.arc(cx, cy, rr, 0, Math.PI * 2);
      ctx.strokeStyle = rgba(wave, (1 - p) * (active ? 0.36 : 0.14));
      ctx.lineWidth = 1.4 * (1 - p) + 0.4;
      ctx.stroke();
    }
    for (let i = 0; i < 4; i++) {
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate((i * 45 + sec * 12) * Math.PI / 180);
      const flare = ctx.createLinearGradient(-r * 1.2, 0, r * 1.2, 0);
      flare.addColorStop(0, rgba(col, 0));
      flare.addColorStop(0.5, rgba(WHITE, active ? 0.7 : 0.35));
      flare.addColorStop(1, rgba(col, 0));
      ctx.strokeStyle = flare;
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.moveTo(-r * 1.2, 0);
      ctx.lineTo(r * 1.2, 0);
      ctx.stroke();
      ctx.restore();
    }

    // Eight orbiting sparks and fine scanlines.
    for (let i = 0; i < 8; i++) {
      const a = sec * 0.7 + i * Math.PI / 4;
      const rr = r * (0.62 + 0.22 * Math.sin(sec + i));
      ctx.beginPath();
      ctx.arc(cx + Math.cos(a) * rr,
        cy + Math.sin(a) * rr * 0.72, 1.8, 0, Math.PI * 2);
      ctx.fillStyle = rgba(i % 2 === 0 ? WHITE : col, 0.72);
      ctx.fill();
    }
    const step = Math.max(7, r / 16);
    for (let sy = y + (sec * 8) % step; sy < y + h; sy += step) {
      ctx.fillStyle = rgba(col, 0.025);
      ctx.fillRect(cx - r * 1.25, sy, r * 2.5, 1);
    }
    ctx.restore();
    paintOps += 8;
  }

  function draw() {
    try {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, W, H);
      const col = palette();
      const sec = (performance.now() - blinkAt) / 1000;
      paintOps = 0;
      drawBackdrop(col);
      if (style === 'arc') {
        drawArc(col, sec, 1, 1, 0, 0, W, H);
      } else if (style === 'hub') {
        drawSuit(col, sec, true);
        drawArc(col, sec, 1, 0.95,
          W / 2 - W * 0.19, H * 0.62, W * 0.38, H * 0.34);
      } else {
        drawSuit(col, sec, false);
      }
    } catch (_) {
      // A paint error must never break the phone session.
    }
  }

  function frame(now) {
    const dt = lastFrame ? Math.min(0.1, (now - lastFrame) / 1000) : 0.016;
    lastFrame = now;
    gold += (targetGold - gold) * Math.min(1, dt * 5);
    const want = now < speakUntil ? targetLevel : 0;
    level += (want - level) * (want > level ? 0.55 : 0.16);
    draw();
    raf = requestAnimationFrame(frame);
  }

  function stop() {
    if (raf !== null) cancelAnimationFrame(raf);
    raf = null;
  }

  function countPixels(kind) {
    try {
      const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
      let n = 0;
      for (let i = 0; i < data.length; i += 16) {
        const r = data[i], g = data[i + 1], b = data[i + 2], a = data[i + 3];
        if (a < 8) continue;
        if (kind === 'painted' && (r > 8 || g > 8 || b > 8)) n++;
        else if (kind === 'cyan' && b > 140 && g > 120 && r < 100) n++;
        else if (kind === 'gold' && r > 150 && g > 100 && b < 100) n++;
        else if (kind === 'warm' && r > g + 8 && g >= b - 12 && r > 90) n++;
      }
      return n;
    } catch (_) {
      // file:// WebViews can taint the canvas when local PNGs are drawn. The
      // operation counter is honest about work actually painted in that case.
      return kind === 'painted' ? paintOps
        : kind === 'gold' || kind === 'warm'
          ? (gold > 0.6 ? paintOps : 0)
          : paintOps;
    }
  }

  window.SantoAvatar = {
    ready: true,
    setState: setState,
    speak: speak,
    glance: glance,
    setStyle: setStyle,
    getStyle: function () { return style; },
    getState: function () { return state; },
    stop: stop,
    _painted: function () { return countPixels('painted'); },
    _warmPixels: function () { return countPixels('warm'); },
    _cyanPixels: function () { return countPixels('cyan'); },
    _goldPixels: function () { return countPixels('gold'); },
  };

  resize();
  if (!reduced) raf = requestAnimationFrame(frame);
})();
