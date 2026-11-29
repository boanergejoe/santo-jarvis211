/* S.A.N.T.O remote avatar — software-rendered 3-D human hologram for the PWA.
 *
 * The desktop draws the same measured head with QPainter; browsers do not have
 * QPainter, and adding WebGL/three.js to a remote client would be a needless
 * dependency. This is the same geometry (mobile/avatar-mesh.js, exported from
 * core/avatar_mesh.js), projected and shaded with Canvas2D. No network calls,
 * no tokens, no framework — the APK's WebView gets exactly the same head.
 *
 * The old renderer painted a translucent cyan wire egg. This one keeps every
 * animation and state hook but lights the real geometry like a person: warm
 * skin tinted by the accent, a dark hair shell, sclera/iris/catchlight eyes,
 * a nose highlight and lips that still articulate from the audio level.
 */
(function () {
  'use strict';

  const M = window.SantoMesh;
  const stage = document.getElementById('avatar-stage');
  const canvas = document.getElementById('avatar');
  const fallback = {
    ready: false,
    setState: function () {},
    speak: function () {},
    glance: function () {},
    stop: function () {},
  };

  if (!M || !stage || !canvas) {
    window.SantoAvatar = fallback;
    return;
  }
  const ctx = canvas.getContext && canvas.getContext('2d');
  if (!ctx) {
    window.SantoAvatar = fallback;
    return;
  }

  const reduced = !!(window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  const count = M.verts.length / 3;
  const transformed = new Float32Array(M.verts.length);
  const projected = new Float32Array(count * 2);
  const depth = new Float32Array(count);
  const hairV = new Float32Array(count);
  const neckVerts = new Uint8Array(count);
  const fade = M.fade || null;
  const faceList = [];
  for (let f = 0; f < M.faces.length; f += 3) {
    const a = M.faces[f], b = M.faces[f + 1], c = M.faces[f + 2];
    const group = M.faceGroup[a] || 0;
    faceList.push([a, b, c, group]);
    if (group === 1) {
      neckVerts[a] = neckVerts[b] = neckVerts[c] = 1;
    }
  }
  const edgeList = [];
  for (let e = 0; e < M.edges.length; e += 2) {
    edgeList.push([M.edges[e], M.edges[e + 1]]);
  }

  // Hairline follows the cranium: high over the forehead, low at the back.
  for (let i = 0; i < count; i++) {
    const k = i * 3;
    const x = M.verts[k], y = M.verts[k + 1], z = M.verts[k + 2];
    const front = clamp01((z - 0.05) / 0.55);
    const line = 0.36 + 0.28 * front + 0.10 * Math.abs(x)
      - 0.16 * clamp01(-z);
    let w = clamp01((y - line) / 0.20);
    w *= clamp01((0.85 - z) / 0.55);
    if (neckVerts[i]) w = 0; // no hair on the neck stub
    hairV[i] = w;
  }

  let W = 1, H = 1, dpr = 1;
  let state = 'active';
  let mouth = 0, targetMouth = 0, mouthWidth = 0.5, targetWidth = 0.5;
  let speakUntil = 0;
  let glanceX = 0, glanceY = 0, glanceUntil = 0;
  let blinkAt = performance.now() + 1800, blinkUntil = 0;
  let raf = null, lastDraw = 0;

  function clamp01(v) {
    return Math.max(0, Math.min(1, v));
  }
  function mix(a, b, t) {
    return Math.round(a + (b - a) * clamp01(t));
  }
  function rgba(c, a) {
    return 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',' + Math.max(0, Math.min(1, a)).toFixed(3) + ')';
  }
  function brighten(c, k) {
    return [Math.min(255, Math.round(c[0] * k)),
      Math.min(255, Math.round(c[1] * k)),
      Math.min(255, Math.round(c[2] * k))];
  }

  function resize() {
    const r = stage.getBoundingClientRect();
    W = Math.max(1, r.width);
    H = Math.max(1, r.height);
    dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(1, Math.round(W * dpr));
    const h = Math.max(1, Math.round(H * dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    draw(performance.now());
  }
  if (window.ResizeObserver) new ResizeObserver(resize).observe(stage);
  window.addEventListener('resize', resize, { passive: true });

  function setState(s) {
    state = String(s || 'active').toLowerCase();
    if (state === 'offline' || state === 'sleeping') targetMouth = 0;
    draw(performance.now());
  }

  function speak(level, width) {
    const n = Number(level);
    targetMouth = Number.isFinite(n) ? Math.max(0, Math.min(1, n)) : 0;
    const w = Number(width);
    mouthWidth = targetWidth;
    targetWidth = Number.isFinite(w) ? Math.max(0, Math.min(1, w)) : 0.5;
    speakUntil = performance.now() + 260;
  }

  function glance(dx, dy, hold) {
    glanceX = Number(dx) || 0;
    glanceY = Number(dy) || 0;
    glanceUntil = performance.now() + (Math.max(0.2, Number(hold) || 1.2) * 1000);
  }

  function project(t) {
    const sec = t / 1000;
    const idle = reduced ? 0 : Math.sin(sec * 0.75) * 0.035;
    const gx = t < glanceUntil ? glanceX : 0;
    const gy = t < glanceUntil ? glanceY : 0;
    const yaw = idle + gx * 0.26;
    const pitch = (reduced ? 0 : Math.sin(sec * 0.5) * 0.012) + gy * 0.16;
    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    const cx = Math.cos(pitch), sx = Math.sin(pitch);
    const thinking = ['thinking', 'listening', 'processing'].includes(state);
    const asleep = ['sleeping', 'offline', 'reconnecting', 'server_unavailable'].includes(state);

    if (t >= speakUntil) {
      targetMouth = asleep ? 0 : (thinking ? 0.025 : 0.012);
      targetWidth = 0.5;
    }
    mouth += (targetMouth - mouth) * (reduced ? 1 : 0.22);
    mouthWidth += (targetWidth - mouthWidth) * (reduced ? 1 : 0.18);

    for (let i = 0; i < count; i++) {
      const k = i * 3;
      let x = M.verts[k], y = M.verts[k + 1], z = M.verts[k + 2];
      const jaw = M.jaw[i] || 0;
      if (jaw > 0 && mouth > 0.001) {
        y -= mouth * jaw * (asleep ? 0.02 : 0.105);
        z += mouth * jaw * 0.035;
      }
      const brow = M.brow[i] || 0;
      if (brow > 0) y += brow * (thinking ? 0.038 : asleep ? 0 : 0.012);
      const lip = M.lips[i] || 0;
      if (lip > 0) {
        const spread = (mouthWidth - 0.5) * 0.16;
        x += (x < 0 ? -1 : 1) * lip * spread;
        z += lip * mouth * 0.04;
      }
      const x1 = x * cy + z * sy;
      const z1 = -x * sy + z * cy;
      const y2 = y * cx - z1 * sx;
      const z2 = y * sx + z1 * cx;
      transformed[k] = x1 + (reduced ? 0 : Math.sin(sec * 0.6) * 0.012);
      transformed[k + 1] = y2 + (reduced ? 0 : Math.sin(sec * 0.9) * 0.008);
      transformed[k + 2] = z2;
    }

    const r = Math.min(W / 1.7, H / 2.2);
    const midX = W / 2, midY = H * 0.55;
    for (let i = 0; i < count; i++) {
      const k = i * 3;
      const z = transformed[k + 2];
      const p = (3.4 / (3.0 - z)) * r;
      projected[i * 2] = midX + transformed[k] * p;
      projected[i * 2 + 1] = midY - transformed[k + 1] * p * 0.96;
      depth[i] = z;
    }
  }

  function facePath(a, b, c) {
    ctx.beginPath();
    ctx.moveTo(projected[a * 2], projected[a * 2 + 1]);
    ctx.lineTo(projected[b * 2], projected[b * 2 + 1]);
    ctx.lineTo(projected[c * 2], projected[c * 2 + 1]);
    ctx.closePath();
  }

  function ring(indices, close) {
    if (!indices || !indices.length) return;
    ctx.beginPath();
    ctx.moveTo(projected[indices[0] * 2], projected[indices[0] * 2 + 1]);
    for (let i = 1; i < indices.length; i++) {
      ctx.lineTo(projected[indices[i] * 2], projected[indices[i] * 2 + 1]);
    }
    if (close) ctx.closePath();
    ctx.stroke();
  }

  function polygon(indices) {
    if (!indices || !indices.length) return;
    ctx.beginPath();
    ctx.moveTo(projected[indices[0] * 2], projected[indices[0] * 2 + 1]);
    for (let i = 1; i < indices.length; i++) {
      ctx.lineTo(projected[indices[i] * 2], projected[indices[i] * 2 + 1]);
    }
    ctx.closePath();
  }

  function bounds(indices) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const i of indices || []) {
      const x = projected[i * 2], y = projected[i * 2 + 1];
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
    }
    if (!isFinite(x0)) return { cx: 0, cy: 0, w: 0, h: 0 };
    return { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, w: x1 - x0, h: y1 - y0 };
  }

  function drawFeatures(asleep, thinking, accentRGB, skinRGB, hairRGB) {
    const lm = M.landmarks || {};
    const line = sleepingLine(asleep);
    const blink = tNow < blinkUntil;

    // Eyes: socket, sclera, graded iris, pupil, catchlight, then a soft lash
    // bed under a crisp lid. That stack is what makes the gaze feel human.
    for (const key of ['eye_l', 'eye_r']) {
      const idx = lm[key] || [];
      if (idx.length < 4) continue;
      polygon(idx);
      ctx.fillStyle = rgba(hairRGB, asleep ? 0.22 : 0.34);
      ctx.fill();
      if (!blink) {
        ctx.fillStyle = rgba(skinRGB, asleep ? 0.42 : 0.92);
        ctx.fill();
        const b = bounds(idx);
        const gx = b.cx + (tNow < glanceUntil ? glanceX : 0) * b.w * 0.16;
        const gy = b.cy + (tNow < glanceUntil ? glanceY : 0) * b.h * 0.20;
        const rad = Math.max(1.2, Math.min(b.h * 0.60, b.w * 0.19));
        const iris = ctx.createRadialGradient(gx, gy, 0, gx, gy, rad);
        iris.addColorStop(0, rgba(accentRGB, asleep ? 0.55 : 0.96));
        iris.addColorStop(0.62, rgba(accentRGB, asleep ? 0.32 : 0.66));
        iris.addColorStop(1, rgba([8, 12, 24], asleep ? 0.42 : 0.82));
        ctx.fillStyle = iris;
        ctx.beginPath();
        ctx.ellipse(gx, gy, rad, rad, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = rgba([3, 5, 10], asleep ? 0.52 : 0.92);
        ctx.beginPath();
        ctx.ellipse(gx, gy, rad * 0.38, rad * 0.38, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = rgba([255, 255, 255], asleep ? 0.28 : 0.86);
        ctx.beginPath();
        ctx.ellipse(gx - rad * 0.32, gy - rad * 0.34,
          Math.max(0.7, rad * 0.16), Math.max(0.7, rad * 0.13), 0, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.lineWidth = Math.max(1.4, 2.4 * dpr);
      ctx.strokeStyle = rgba(hairRGB, asleep ? 0.18 : 0.40);
      ring(idx, true);
      ctx.lineWidth = Math.max(0.9, 1.2 * dpr);
      ctx.strokeStyle = line;
      ring(idx, true);
    }

    // Brows: a hair-shadow pass under the accent line gives them depth.
    for (const key of ['brow_l', 'brow_r']) {
      ctx.lineWidth = Math.max(1.6, 3.0 * dpr);
      ctx.strokeStyle = rgba(hairRGB, asleep ? 0.20 : 0.52);
      ring(lm[key], false);
      ctx.lineWidth = Math.max(0.9, 1.4 * dpr);
      ctx.strokeStyle = rgba(accentRGB, asleep ? 0.34 : 0.78);
      ring(lm[key], false);
    }

    // Nose: one soft bridge highlight and two nostril shadows, from the real
    // MediaPipe landmarks that the desktop renderer also uses.
    const tipX = (projected[1 * 2] + projected[4 * 2]) / 2;
    const tipY = (projected[1 * 2 + 1] + projected[4 * 2 + 1]) / 2;
    ctx.lineWidth = Math.max(1, 1.6 * dpr);
    ctx.strokeStyle = rgba(skinRGB, asleep ? 0.18 : 0.44);
    ctx.beginPath();
    ctx.moveTo(projected[168 * 2], projected[168 * 2 + 1]);
    ctx.lineTo(tipX, tipY);
    ctx.stroke();
    ctx.fillStyle = rgba([24, 20, 26], asleep ? 0.20 : 0.46);
    for (const i of [98, 327]) {
      ctx.beginPath();
      ctx.ellipse(projected[i * 2], projected[i * 2 + 1],
        Math.max(1, 2.6 * dpr), Math.max(1, 1.6 * dpr), 0, 0, Math.PI * 2);
      ctx.fill();
    }

    // Lips keep the articulation but gain a tinted lip surface and highlight.
    const outer = lm.lips_out || [];
    const inner = lm.lips_in || [];
    if (outer.length) {
      polygon(outer);
      ctx.fillStyle = rgba(thinking
        ? [150, 110, 196] : asleep ? [110, 118, 132] : [224, 118, 126],
        asleep ? 0.22 : 0.62);
      ctx.fill();
    }
    if (inner.length && mouth > 0.02) {
      polygon(inner);
      ctx.fillStyle = rgba([12, 10, 18], asleep ? 0.45 : 0.82);
      ctx.fill();
      // Upper teeth, from the same lower→upper lip split as the desktop rig.
      const teeth = inner.slice(10).concat(inner.slice(0, 1));
      if (teeth.length >= 2) {
        ctx.beginPath();
        ctx.moveTo(projected[teeth[0] * 2], projected[teeth[0] * 2 + 1]);
        for (let i = 1; i < teeth.length; i++) {
          ctx.lineTo(projected[teeth[i] * 2], projected[teeth[i] * 2 + 1]);
        }
        const th = bounds(inner).h * 0.30;
        for (let i = teeth.length - 1; i >= 0; i--) {
          ctx.lineTo(projected[teeth[i] * 2], projected[teeth[i] * 2 + 1] + th);
        }
        ctx.closePath();
        ctx.fillStyle = rgba(skinRGB, asleep ? 0.30 : 0.88);
        ctx.fill();
      }
    }
    if (outer.length) {
      ctx.lineWidth = Math.max(0.8, 1.1 * dpr);
      ctx.strokeStyle = line;
      ring(outer, true);
      ctx.lineWidth = Math.max(0.7, 0.9 * dpr);
      ctx.strokeStyle = rgba(skinRGB, asleep ? 0.16 : 0.42);
      ring(outer.slice(0, 10), false);
    }
  }

  function sleepingLine(asleep) {
    return asleep ? 'rgba(148,163,184,0.55)' : 'rgba(196,205,255,0.86)';
  }

  let tNow = 0;
  function draw(t) {
    tNow = t;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    const asleep = ['sleeping', 'offline', 'reconnecting', 'server_unavailable'].includes(state);
    const thinking = ['thinking', 'listening', 'processing'].includes(state);
    const accentRGB = asleep ? [148, 163, 184]
      : thinking ? [168, 85, 247] : [99, 102, 241];
    const skinBase = asleep ? [196, 190, 180]
      : thinking ? [238, 190, 170] : [255, 214, 172];
    const skinRGB = [
      mix(skinBase[0], accentRGB[0], 0.18),
      mix(skinBase[1], accentRGB[1], 0.18),
      mix(skinBase[2], accentRGB[2], 0.18),
    ];
    const hairRGB = asleep ? [30, 41, 59]
      : thinking ? [76, 29, 149] : [40, 34, 48];

    const glow = ctx.createRadialGradient(W / 2, H * 0.53, 2,
      W / 2, H * 0.53, Math.max(36, H * 0.72));
    if (asleep) {
      glow.addColorStop(0, 'rgba(100,116,139,0.12)');
      glow.addColorStop(1, 'rgba(100,116,139,0)');
    } else if (thinking) {
      glow.addColorStop(0, 'rgba(168,85,247,0.16)');
      glow.addColorStop(1, 'rgba(168,85,247,0)');
    } else {
      glow.addColorStop(0, 'rgba(99,102,241,' + (0.14 + mouth * 0.10).toFixed(3) + ')');
      glow.addColorStop(1, 'rgba(99,102,241,0)');
    }
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, W, H);
    const warm = ctx.createRadialGradient(W / 2, H * 0.48, 1,
      W / 2, H * 0.48, Math.max(28, H * 0.42));
    warm.addColorStop(0, rgba(skinRGB, asleep ? 0.05 : 0.10 + mouth * 0.06));
    warm.addColorStop(1, rgba(skinRGB, 0));
    ctx.fillStyle = warm;
    ctx.fillRect(0, 0, W, H);

    project(tNow);

    for (const face of faceList) face[4] =
      (depth[face[0]] + depth[face[1]] + depth[face[2]]) / 3;
    faceList.sort((a, b) => a[3] - b[3] || a[4] - b[4]);

    const lx = -0.35, ly = 0.45, lz = 0.82;
    const hx = -0.30, hy = 0.34, hz = 0.89;
    for (const face of faceList) {
      const a = face[0], b = face[1], c = face[2];
      const ax = transformed[a * 3], ay = transformed[a * 3 + 1], az = transformed[a * 3 + 2];
      const ux = transformed[b * 3] - ax, uy = transformed[b * 3 + 1] - ay, uz = transformed[b * 3 + 2] - az;
      const vx = transformed[c * 3] - ax, vy = transformed[c * 3 + 1] - ay, vz = transformed[c * 3 + 2] - az;
      let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      const len = Math.sqrt(nx * nx + ny * ny + nz * nz) || 1;
      nx /= len; ny /= len; nz /= len;
      if (face[3] === 1 && nz < -0.12) continue;   // hide the back of the head
      const light = Math.max(0, nx * lx + ny * ly + nz * lz);
      const spec = Math.pow(Math.max(0, nx * hx + ny * hy + nz * hz), 24);
      const hair = (hairV[a] + hairV[b] + hairV[c]) / 3;
      const fadeVal = fade ? (fade[a] + fade[b] + fade[c]) / 3 : 1;
      const rgb = hair > 0.25 ? hairRGB : skinRGB;
      const shade = 0.58 + 0.52 * light + 0.18 * spec;
      const alpha = (asleep ? 0.18 + light * 0.26 : 0.46 + light * 0.42) * fadeVal;
      facePath(a, b, c);
      ctx.fillStyle = rgba(brighten(rgb, shade), alpha);
      ctx.fill();
    }

    // Structural wire stays, but at a lower opacity than the lit surface: it
    // reads as projection scaffolding, not as the face itself.
    ctx.lineWidth = Math.max(0.5, 0.55 * dpr);
    ctx.strokeStyle = rgba(accentRGB, asleep ? 0.08 : 0.13);
    ctx.beginPath();
    for (const e of edgeList) {
      if (hairV[e[0]] > 0.30 || hairV[e[1]] > 0.30) continue;
      ctx.moveTo(projected[e[0] * 2], projected[e[0] * 2 + 1]);
      ctx.lineTo(projected[e[1] * 2], projected[e[1] * 2 + 1]);
    }
    ctx.stroke();

    // A few hair strands keep the shell from reading as a helmet.
    ctx.lineWidth = Math.max(0.5, 0.65 * dpr);
    ctx.strokeStyle = rgba(brighten(hairRGB, asleep ? 1.4 : 2.0),
      asleep ? 0.10 : 0.18);
    ctx.beginPath();
    for (const e of edgeList) {
      if (hairV[e[0]] < 0.42 || hairV[e[1]] < 0.42) continue;
      ctx.moveTo(projected[e[0] * 2], projected[e[0] * 2 + 1]);
      ctx.lineTo(projected[e[1] * 2], projected[e[1] * 2 + 1]);
    }
    ctx.stroke();

    if (tNow > blinkAt + 4800) blinkAt = tNow + 3200 + Math.random() * 4200;
    if (tNow > blinkAt && tNow < blinkAt + 130) blinkUntil = blinkAt + 110;
    else if (tNow >= blinkAt + 130) blinkUntil = 0;
    drawFeatures(asleep, thinking, accentRGB, skinRGB, hairRGB);
  }

  function loop(t) {
    raf = requestAnimationFrame(loop);
    if (t - lastDraw < (reduced ? 1000 / 12 : 1000 / 24)) return;
    lastDraw = t;
    draw(t);
  }

  function stop() {
    if (raf) cancelAnimationFrame(raf);
    raf = null;
  }

  resize();
  raf = requestAnimationFrame(loop);
  window.addEventListener('pagehide', stop);

  window.SantoAvatar = {
    ready: true,
    setState: setState,
    getState: function () { return state; },
    speak: speak,
    glance: glance,
    stop: stop,
    // Exposed for tests only: the canvas must carry real painted pixels.
    _painted: function () {
      try {
        const d = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
        let on = 0;
        for (let i = 3; i < d.length; i += 4 * 37) if (d[i] > 0) on++;
        return on;
      } catch (_) { return 0; }
    },
    // Exposed for tests only: the face must stay warm under the active accent.
    _warmPixels: function () {
      try {
        const d = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
        let warm = 0;
        for (let i = 0; i < d.length; i += 4 * 37) {
          if (d[i + 3] > 80 && d[i] > d[i + 1] + 2 &&
              d[i + 1] >= d[i + 2] - 3 && d[i] > 60) warm++;
        }
        return warm;
      } catch (_) { return 0; }
    },
  };
})();
