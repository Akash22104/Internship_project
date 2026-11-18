/* Live wallpaper engine (Aurora theme). Three switchable scenes:
     constellation – multi-hued particles that link to each other and to the cursor
     galaxy        – a parallax starfield with nebulae and shooting stars
     waves         – flowing aurora ribbons that bend toward the cursor, with rising bubbles
   Every scene reacts to the pointer and bursts into sparks on click.
   The chosen scene is stored in localStorage("wallpaper"); other scripts switch it with
   window.dispatchEvent(new CustomEvent("wallpaper-change", { detail: "galaxy" })).
   Respects prefers-reduced-motion and pauses while the tab is hidden. */
(() => {
  const canvas = document.getElementById("bg-canvas");
  if (!canvas) return;

  const ctx = canvas.getContext("2d");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const PALETTE = [
    [6, 182, 212],   // cyan
    [139, 92, 246],  // violet
    [236, 72, 153],  // pink
    [245, 158, 11],  // amber
  ];
  const pick = () => PALETTE[Math.floor(Math.random() * PALETTE.length)];
  const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

  let W = 0;
  let H = 0;
  let dark = false;
  let time = 0;
  const mouse = { x: -1e4, y: -1e4, sx: 0, sy: 0 }; // sx/sy: smoothed, centred offset
  const sparks = [];

  const refreshTheme = () => { dark = document.documentElement.dataset.theme === "dark"; };
  new MutationObserver(refreshTheme).observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  refreshTheme();

  /* ------------------------------ Scenes ------------------------------ */

  const constellation = {
    init() {
      const count = Math.min(95, Math.floor(W / 15));
      this.p = Array.from({ length: count }, () => ({
        x: Math.random() * W,
        y: Math.random() * H,
        vx: (Math.random() - 0.5) * 0.6,
        vy: (Math.random() - 0.5) * 0.6,
        r: 1.3 + Math.random() * 2,
        c: pick(),
        t: Math.random() * 6.28,
      }));
    },
    burst(x, y) {
      for (const p of this.p) {
        const dx = p.x - x;
        const dy = p.y - y;
        const d = Math.hypot(dx, dy);
        if (d < 200 && d > 0.01) {
          p.vx += (dx / d) * 2.2 * (1 - d / 200);
          p.vy += (dy / d) * 2.2 * (1 - d / 200);
        }
      }
    },
    step() {
      for (const p of this.p) {
        const dx = p.x - mouse.x;
        const dy = p.y - mouse.y;
        const d2 = dx * dx + dy * dy;
        if (d2 < 170 * 170 && d2 > 0.01) {
          const d = Math.sqrt(d2);
          p.vx += (dx / d) * 0.03 + (-dy / d) * 0.02; // repel + swirl
          p.vy += (dy / d) * 0.03 + (dx / d) * 0.02;
        }
        p.vx = Math.max(-2.5, Math.min(2.5, p.vx * 0.985));
        p.vy = Math.max(-2.5, Math.min(2.5, p.vy * 0.985));
        if (Math.abs(p.vx) + Math.abs(p.vy) < 0.15) {
          p.vx += (Math.random() - 0.5) * 0.1;
          p.vy += (Math.random() - 0.5) * 0.1;
        }
        p.x += p.vx;
        p.y += p.vy;
        p.t += 0.03;
        if (p.x < -20) p.x = W + 20;
        if (p.x > W + 20) p.x = -20;
        if (p.y < -20) p.y = H + 20;
        if (p.y > H + 20) p.y = -20;
      }
    },
    draw() {
      const LINK = 130;
      const lineA = dark ? 0.22 : 0.16;
      const pts = this.p;
      for (let i = 0; i < pts.length; i++) {
        const a = pts[i];
        for (let j = i + 1; j < pts.length; j++) {
          const b = pts[j];
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          if (Math.abs(dx) > LINK || Math.abs(dy) > LINK) continue;
          const dist = Math.hypot(dx, dy);
          if (dist < LINK) {
            const k = lineA * (1 - dist / LINK);
            const g = ctx.createLinearGradient(a.x, a.y, b.x, b.y);
            g.addColorStop(0, rgba(a.c, k));
            g.addColorStop(1, rgba(b.c, k));
            ctx.strokeStyle = g;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            ctx.lineTo(b.x, b.y);
            ctx.stroke();
          }
        }
        const md = Math.hypot(a.x - mouse.x, a.y - mouse.y);
        if (md < 170) {
          ctx.strokeStyle = rgba(a.c, (dark ? 0.45 : 0.32) * (1 - md / 170));
          ctx.lineWidth = 1.2;
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(mouse.x, mouse.y);
          ctx.stroke();
        }
      }
      for (const p of pts) {
        ctx.fillStyle = rgba(p.c, dark ? 0.75 : 0.55);
        ctx.shadowColor = rgba(p.c, 0.8);
        ctx.shadowBlur = dark ? 10 : 6;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r * (1 + Math.sin(p.t) * 0.25), 0, 6.283);
        ctx.fill();
      }
      ctx.shadowBlur = 0;
    },
  };

  const galaxy = {
    init() {
      const count = Math.min(420, Math.floor((W * H) / 3500));
      this.stars = Array.from({ length: count }, () => ({
        x: Math.random() * W,
        y: Math.random() * H,
        z: 0.2 + Math.random() * 0.8, // depth: nearer stars move more
        r: 0.4 + Math.random() * 1.4,
        t: Math.random() * 6.28,
        c: Math.random() < 0.7 ? [255, 255, 255] : pick(),
      }));
      this.nebulae = Array.from({ length: 4 }, (_, i) => ({
        x: Math.random() * W,
        y: Math.random() * H,
        r: 220 + Math.random() * 260,
        c: PALETTE[i % PALETTE.length],
        vx: (Math.random() - 0.5) * 0.15,
        vy: (Math.random() - 0.5) * 0.15,
      }));
      this.shooting = [];
      this.nextShot = 60;
    },
    burst(x, y) {
      // a click launches a shooting star from the click point
      const a = Math.random() * 6.283;
      this.shooting.push({ x, y, vx: Math.cos(a) * 9, vy: Math.sin(a) * 9, life: 1, c: pick() });
    },
    step() {
      for (const s of this.stars) {
        s.x += 0.05 * s.z;
        s.t += 0.04;
        if (s.x > W + 5) s.x = -5;
      }
      for (const n of this.nebulae) {
        n.x += n.vx;
        n.y += n.vy;
        if (n.x < -n.r || n.x > W + n.r) n.vx *= -1;
        if (n.y < -n.r || n.y > H + n.r) n.vy *= -1;
      }
      if (--this.nextShot <= 0) {
        this.nextShot = 90 + Math.random() * 180;
        this.shooting.push({
          x: Math.random() * W * 0.8,
          y: Math.random() * H * 0.4,
          vx: 7 + Math.random() * 5,
          vy: 3 + Math.random() * 3,
          life: 1,
          c: pick(),
        });
      }
      for (let i = this.shooting.length - 1; i >= 0; i--) {
        const s = this.shooting[i];
        s.x += s.vx;
        s.y += s.vy;
        s.life -= 0.014;
        if (s.life <= 0) this.shooting.splice(i, 1);
      }
    },
    draw() {
      for (const n of this.nebulae) {
        const g = ctx.createRadialGradient(n.x, n.y, 0, n.x, n.y, n.r);
        g.addColorStop(0, rgba(n.c, dark ? 0.16 : 0.12));
        g.addColorStop(1, rgba(n.c, 0));
        ctx.fillStyle = g;
        ctx.fillRect(n.x - n.r, n.y - n.r, n.r * 2, n.r * 2);
      }
      for (const s of this.stars) {
        // parallax: nearer stars shift further against the cursor
        const x = s.x - mouse.sx * 40 * s.z;
        const y = s.y - mouse.sy * 40 * s.z;
        const tw = 0.55 + Math.sin(s.t) * 0.45;
        const col = dark ? s.c : (s.c[0] === 255 ? [99, 102, 241] : s.c);
        ctx.fillStyle = rgba(col, tw * (dark ? 0.95 : 0.55) * s.z);
        ctx.beginPath();
        ctx.arc(x, y, s.r * s.z * 1.4, 0, 6.283);
        ctx.fill();
        // cursor "gravity lens": brighten stars near the pointer
        const d = Math.hypot(x - mouse.x, y - mouse.y);
        if (d < 120) {
          ctx.fillStyle = rgba(s.c[0] === 255 ? PALETTE[1] : s.c, (1 - d / 120) * 0.5);
          ctx.beginPath();
          ctx.arc(x, y, s.r * 3, 0, 6.283);
          ctx.fill();
        }
      }
      for (const s of this.shooting) {
        const tail = ctx.createLinearGradient(s.x, s.y, s.x - s.vx * 12, s.y - s.vy * 12);
        tail.addColorStop(0, rgba(dark ? [255, 255, 255] : s.c, s.life));
        tail.addColorStop(0.3, rgba(s.c, s.life * 0.6));
        tail.addColorStop(1, rgba(s.c, 0));
        ctx.strokeStyle = tail;
        ctx.lineWidth = 2.2;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(s.x, s.y);
        ctx.lineTo(s.x - s.vx * 12, s.y - s.vy * 12);
        ctx.stroke();
      }
    },
  };

  const waves = {
    init() {
      this.ribbons = PALETTE.concat([PALETTE[1]]).map((c, i) => ({
        c,
        base: 0.45 + i * 0.1,
        amp: 30 + i * 12,
        len: 0.0028 + i * 0.0007,
        speed: 0.006 + i * 0.0025,
        phase: i * 1.7,
      }));
      this.bubbles = Array.from({ length: 26 }, () => this.newBubble(true));
    },
    newBubble(anywhere) {
      return {
        x: Math.random() * W,
        y: anywhere ? Math.random() * H : H + 20,
        r: 3 + Math.random() * 9,
        v: 0.3 + Math.random() * 0.7,
        w: Math.random() * 6.28,
        c: pick(),
      };
    },
    burst(x, y) {
      for (let i = 0; i < 6; i++) {
        const b = this.newBubble(false);
        b.x = x + (Math.random() - 0.5) * 40;
        b.y = y + (Math.random() - 0.5) * 40;
        b.v = 1 + Math.random() * 1.5;
        this.bubbles.push(b);
      }
      if (this.bubbles.length > 60) this.bubbles.splice(0, this.bubbles.length - 60);
    },
    step() {
      for (const b of this.bubbles) {
        b.y -= b.v;
        b.w += 0.03;
        b.x += Math.sin(b.w) * 0.4;
        if (b.y < -20) Object.assign(b, this.newBubble(false));
      }
    },
    yAt(r, x) {
      let y = H * r.base +
        Math.sin(x * r.len + time * r.speed * 60 + r.phase) * r.amp +
        Math.sin(x * r.len * 2.3 + time * r.speed * 35) * r.amp * 0.35;
      // ribbons lift toward the cursor like a magnet
      const dx = x - mouse.x;
      if (mouse.x > -1e3) y += (mouse.y - y) * 0.35 * Math.exp(-(dx * dx) / (2 * 160 * 160));
      return y;
    },
    draw() {
      for (const r of this.ribbons) {
        ctx.beginPath();
        ctx.moveTo(0, this.yAt(r, 0));
        for (let x = 0; x <= W + 16; x += 16) ctx.lineTo(x, this.yAt(r, x));
        ctx.lineTo(W, H);
        ctx.lineTo(0, H);
        ctx.closePath();
        const g = ctx.createLinearGradient(0, H * r.base - r.amp, 0, H);
        g.addColorStop(0, rgba(r.c, dark ? 0.2 : 0.14));
        g.addColorStop(1, rgba(r.c, 0));
        ctx.fillStyle = g;
        ctx.fill();

        ctx.beginPath();
        for (let x = 0; x <= W + 16; x += 16) {
          const y = this.yAt(r, x);
          if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = rgba(r.c, dark ? 0.6 : 0.45);
        ctx.lineWidth = 1.6;
        ctx.shadowColor = rgba(r.c, 0.9);
        ctx.shadowBlur = 12;
        ctx.stroke();
        ctx.shadowBlur = 0;
      }
      for (const b of this.bubbles) {
        const g = ctx.createRadialGradient(b.x - b.r * 0.3, b.y - b.r * 0.3, 0, b.x, b.y, b.r);
        g.addColorStop(0, `rgba(255,255,255,${dark ? 0.5 : 0.8})`);
        g.addColorStop(0.6, rgba(b.c, 0.25));
        g.addColorStop(1, rgba(b.c, 0.05));
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(b.x, b.y, b.r, 0, 6.283);
        ctx.fill();
        ctx.strokeStyle = rgba(b.c, 0.4);
        ctx.lineWidth = 1;
        ctx.stroke();
      }
    },
  };

  const SCENES = { constellation, galaxy, waves };
  let mode = "constellation";
  try {
    const saved = localStorage.getItem("wallpaper");
    if (saved in SCENES) mode = saved;
  } catch (_) { /* storage unavailable */ }
  let scene = SCENES[mode];

  function resize() {
    const dpr = Math.min(2, devicePixelRatio || 1);
    W = innerWidth;
    H = innerHeight;
    canvas.width = W * dpr;
    canvas.height = H * dpr;
    canvas.style.width = W + "px";
    canvas.style.height = H + "px";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    scene.init();
  }
  addEventListener("resize", resize);
  resize();

  function setMode(next) {
    if (!(next in SCENES) || next === mode) return;
    mode = next;
    scene = SCENES[mode];
    scene.init();
    try { localStorage.setItem("wallpaper", mode); } catch (_) { /* ignore */ }
    canvas.dataset.scene = mode;
    if (reducedMotion) render();
  }
  canvas.dataset.scene = mode;
  window.addEventListener("wallpaper-change", (e) => setMode(e.detail));
  window.wallpaperScenes = Object.keys(SCENES);
  window.currentWallpaper = () => mode;

  /* ------------------------------ Input ------------------------------ */

  addEventListener("pointermove", (e) => {
    mouse.x = e.clientX;
    mouse.y = e.clientY;
  }, { passive: true });
  document.addEventListener("pointerleave", () => {
    mouse.x = -1e4;
    mouse.y = -1e4;
  });

  addEventListener("pointerdown", (e) => {
    if (reducedMotion) return;
    for (let i = 0; i < 18; i++) {
      const a = (6.283 * i) / 18 + Math.random() * 0.3;
      const s = 1.5 + Math.random() * 2.5;
      sparks.push({ x: e.clientX, y: e.clientY, vx: Math.cos(a) * s, vy: Math.sin(a) * s, life: 1, c: PALETTE[i % 4] });
    }
    scene.burst(e.clientX, e.clientY);
  });

  let running = true;
  document.addEventListener("visibilitychange", () => { running = !document.hidden; });

  /* ------------------------------ Loop ------------------------------ */

  function render() {
    ctx.clearRect(0, 0, W, H);
    scene.draw();
    for (const s of sparks) {
      ctx.fillStyle = rgba(s.c, s.life);
      ctx.shadowColor = rgba(s.c, 1);
      ctx.shadowBlur = 12;
      ctx.beginPath();
      ctx.arc(s.x, s.y, 2.4 * s.life + 0.6, 0, 6.283);
      ctx.fill();
    }
    ctx.shadowBlur = 0;
  }

  function step() {
    time += 1 / 60;
    const tx = mouse.x > -1e3 ? mouse.x / W - 0.5 : 0;
    const ty = mouse.y > -1e3 ? mouse.y / H - 0.5 : 0;
    mouse.sx += (tx - mouse.sx) * 0.05;
    mouse.sy += (ty - mouse.sy) * 0.05;
    scene.step();
    for (let i = sparks.length - 1; i >= 0; i--) {
      const s = sparks[i];
      s.x += s.vx;
      s.y += s.vy;
      s.vx *= 0.94;
      s.vy *= 0.94;
      s.life -= 0.025;
      if (s.life <= 0) sparks.splice(i, 1);
    }
  }

  if (reducedMotion) {
    render(); // a still frame of the chosen scene
    return;
  }

  (function frame() {
    requestAnimationFrame(frame);
    if (!running) return;
    step();
    render();
  })();
})();
