/* S.A.N.T.O remote avatar — software-rendered 3-D head for the phone PWA.
 *
 * The desktop draws the same measured head with QPainter; browsers do not have
 * QPainter, and adding WebGL/three.js to a remote client would be a needless
 * dependency. This is the same geometry (mobile/avatar-mesh.js, exported from
 * core/avatar_mesh.py), projected and shaded with Canvas2D. No network calls,
 * no tokens, no framework — the APK's WebView gets exactly the same head.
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
  const faceList = [];
  for (let f = 0; f < M.faces.length; f += 3) {
    faceList.push([M.faces[f], M.faces[f + 1], M.faces[f + 2],
      M.faceGroup[M.faces[f]] || 0]);
  }
  const edgeList = [];
  for (let e = 0; e < M.edges.length; e += 2) {
    edgeList.push([M.edges[e], M.edges[e + 1]]);
  }

  let W = 1, H = 1, dpr = 1;
  let state = 'active';
  let mouth = 0, targetMouth = 0, mouthWidth = 0.5, targetWidth = 0.5;
  let speakUntil = 0;
  let glanceX = 0, glanceY = 0, glanceUntil = 0;
  let blinkAt = performance.now() + 1800, blinkUntil = 0;
  let raf = null, lastDraw = 0;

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

  function drawFeatures(asleep) {
    const lm = M.landmarks || {};
    const bright = asleep ? 'rgba(148,163,184,0.55)' : 'rgba(196,205,255,0.78)';
    const blink = tNow < blinkUntil;
    ctx.lineWidth = Math.max(1, 1.1 * dpr);
    ctx.strokeStyle = bright;
    for (const key of ['eye_l', 'eye_r']) {
      if (blink) {
        const idx = lm[key] || [];
        if (idx.length >= 6) {
          const a = idx[0], b = idx[Math.floor(idx.length / 2)];
          ctx.beginPath();
          ctx.moveTo(projected[a * 2], projected[a * 2 + 1]);
          ctx.lineTo(projected[b * 2], projected[b * 2 + 1]);
          ctx.stroke();
        }
      } else {
        ring(lm[key], true);
      }
    }
    ctx.lineWidth = Math.max(1, 1.4 * dpr);
    ctx.strokeStyle = asleep ? 'rgba(148,163,184,0.4)' : 'rgba(129,140,248,0.7)';
    ring(lm.brow_l, false);
    ring(lm.brow_r, false);

    const outer = lm.lips_out || [];
    const inner = lm.lips_in || [];
    if (outer.length) {
      ctx.beginPath();
      ctx.moveTo(projected[outer[0] * 2], projected[outer[0] * 2 + 1]);
      for (let i = 1; i < outer.length; i++) {
        ctx.lineTo(projected[outer[i] * 2], projected[outer[i] * 2 + 1]);
      }
      ctx.closePath();
      ctx.fillStyle = asleep ? 'rgba(100,116,139,0.28)' : 'rgba(99,102,241,0.34)';
      ctx.fill();
    }
    if (inner.length && mouth > 0.02) {
      ctx.beginPath();
      ctx.moveTo(projected[inner[0] * 2], projected[inner[0] * 2 + 1]);
      for (let i = 1; i < inner.length; i++) {
        ctx.lineTo(projected[inner[i] * 2], projected[inner[i] * 2 + 1]);
      }
      ctx.closePath();
      ctx.fillStyle = asleep ? 'rgba(15,23,42,0.5)' : 'rgba(15,23,42,0.72)';
      ctx.fill();
    }
  }

  let tNow = 0;
  function draw(t) {
    tNow = t;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    const asleep = ['sleeping', 'offline', 'reconnecting', 'server_unavailable'].includes(state);
    const thinking = ['thinking', 'listening', 'processing'].includes(state);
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

    if (!tNow) project(t || performance.now());
    else project(tNow);

    for (const face of faceList) face[4] =
      (depth[face[0]] + depth[face[1]] + depth[face[2]]) / 3;
    faceList.sort((a, b) => a[3] - b[3] || a[4] - b[4]);

    const lx = -0.35, ly = 0.45, lz = 0.82;
    for (const face of faceList) {
      const a = face[0], b = face[1], c = face[2];
      const ax = transformed[a * 3], ay = transformed[a * 3 + 1], az = transformed[a * 3 + 2];
      const ux = transformed[b * 3] - ax, uy = transformed[b * 3 + 1] - ay, uz = transformed[b * 3 + 2] - az;
      const vx = transformed[c * 3] - ax, vy = transformed[c * 3 + 1] - ay, vz = transformed[c * 3 + 2] - az;
      let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      const len = Math.sqrt(nx * nx + ny * ny + nz * nz) || 1;
      nx /= len; ny /= len; nz /= len;
      if (face[3] === 1 && nz < -0.12) continue;   // hide the back of the head
      const light = Math.max(0.08, nx * lx + ny * ly + nz * lz);
      const alpha = asleep ? 0.05 + light * 0.10 : 0.055 + light * 0.17;
      const fill = asleep ? '100,116,139' : thinking ? '168,85,247' : '99,102,241';
      facePath(a, b, c);
      ctx.fillStyle = 'rgba(' + fill + ',' + alpha.toFixed(3) + ')';
      ctx.fill();
    }

    ctx.lineWidth = Math.max(0.6, 0.65 * dpr);
    ctx.strokeStyle = asleep ? 'rgba(148,163,184,0.10)' : 'rgba(165,180,252,0.16)';
    ctx.beginPath();
    for (const e of edgeList) {
      ctx.moveTo(projected[e[0] * 2], projected[e[0] * 2 + 1]);
      ctx.lineTo(projected[e[1] * 2], projected[e[1] * 2 + 1]);
    }
    ctx.stroke();

    if (tNow > blinkAt + 4800) blinkAt = tNow + 3200 + Math.random() * 4200;
    if (tNow > blinkAt && tNow < blinkAt + 130) blinkUntil = blinkAt + 110;
    else if (tNow >= blinkAt + 130) blinkUntil = 0;
    drawFeatures(asleep);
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
  };
})();
