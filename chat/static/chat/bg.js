/* Live interactive wallpaper: a drifting particle constellation that links nearby
   particles, gently flees the cursor, and recolors itself when the theme changes.
   Respects prefers-reduced-motion and pauses when the tab is hidden. */
(() => {
  const canvas = document.getElementById("bg-canvas");
  if (!canvas) return;

  const ctx = canvas.getContext("2d");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  let W = 0;
  let H = 0;
  let accent = { r: 99, g: 102, b: 241 };
  const mouse = { x: -1e4, y: -1e4 };

  const COUNT = Math.min(90, Math.floor(innerWidth / 16));
  const LINK_DIST = 130;
  const MOUSE_DIST = 140;
  const BASE_SPEED = 0.32;

  function refreshColor() {
    const raw = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim();
    const m = raw.match(/^#?([0-9a-f]{6})$/i);
    if (m) {
      const n = parseInt(m[1], 16);
      accent = { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
    }
  }
  new MutationObserver(refreshColor).observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  refreshColor();

  function resize() {
    W = canvas.width = innerWidth;
    H = canvas.height = innerHeight;
  }
  addEventListener("resize", resize);
  resize();

  const particles = Array.from({ length: COUNT }, () => ({
    x: Math.random() * W,
    y: Math.random() * H,
    vx: (Math.random() - 0.5) * BASE_SPEED * 2,
    vy: (Math.random() - 0.5) * BASE_SPEED * 2,
    r: 1.2 + Math.random() * 1.8,
  }));

  addEventListener("pointermove", (e) => {
    mouse.x = e.clientX;
    mouse.y = e.clientY;
  });
  document.addEventListener("pointerleave", () => {
    mouse.x = -1e4;
    mouse.y = -1e4;
  });

  let running = true;
  document.addEventListener("visibilitychange", () => {
    running = !document.hidden;
  });

  function step() {
    for (const p of particles) {
      // gentle repulsion from the cursor
      const dx = p.x - mouse.x;
      const dy = p.y - mouse.y;
      const d2 = dx * dx + dy * dy;
      if (d2 < MOUSE_DIST * MOUSE_DIST && d2 > 0.01) {
        const d = Math.sqrt(d2);
        p.vx += (dx / d) * 0.035;
        p.vy += (dy / d) * 0.035;
      }
      // clamp speed so nudges don't accumulate forever
      p.vx = Math.max(-0.9, Math.min(0.9, p.vx * 0.995));
      p.vy = Math.max(-0.9, Math.min(0.9, p.vy * 0.995));

      p.x += p.vx;
      p.y += p.vy;
      if (p.x < -20) p.x = W + 20;
      if (p.x > W + 20) p.x = -20;
      if (p.y < -20) p.y = H + 20;
      if (p.y > H + 20) p.y = -20;
    }
  }

  function draw() {
    ctx.clearRect(0, 0, W, H);
    const { r, g, b } = accent;

    for (let i = 0; i < particles.length; i++) {
      const a = particles[i];
      for (let j = i + 1; j < particles.length; j++) {
        const bp = particles[j];
        const dx = a.x - bp.x;
        const dy = a.y - bp.y;
        const dist = Math.hypot(dx, dy);
        if (dist < LINK_DIST) {
          ctx.strokeStyle = `rgba(${r},${g},${b},${0.16 * (1 - dist / LINK_DIST)})`;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(bp.x, bp.y);
          ctx.stroke();
        }
      }
    }

    for (const p of particles) {
      ctx.fillStyle = `rgba(${r},${g},${b},0.45)`;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  if (reducedMotion) {
    draw(); // static constellation, no animation
    return;
  }

  (function frame() {
    requestAnimationFrame(frame);
    if (!running) return;
    step();
    draw();
  })();
})();
