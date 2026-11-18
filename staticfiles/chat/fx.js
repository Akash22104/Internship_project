/* Aurora theme interactions: cursor spotlight, 3D tilt on cards, click ripples.
   Pure progressive enhancement — the app works the same without this file. */
(() => {
  const root = document.documentElement;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const finePointer = matchMedia("(pointer: fine)").matches;
  const IMG = (document.currentScript && document.currentScript.src || "/static/chat/fx.js")
    .replace(/fx\.js.*$/, "img/");

  /* ---------- Floating 3D shapes with mouse parallax ---------- */
  const SHAPES = [
    { src: "shape-orb.svg",     x: 6,  y: 14, w: 90,  depth: 30, dur: 9 },
    { src: "shape-ring.svg",    x: 86, y: 10, w: 110, depth: 45, dur: 11 },
    { src: "shape-cube.svg",    x: 90, y: 66, w: 80,  depth: 25, dur: 10 },
    { src: "shape-pill.svg",    x: 10, y: 74, w: 120, depth: 40, dur: 12 },
    { src: "shape-pyramid.svg", x: 52, y: 88, w: 64,  depth: 20, dur: 8 },
  ];
  const decor = document.createElement("div");
  decor.className = "decor";
  decor.setAttribute("aria-hidden", "true");
  SHAPES.forEach((s, i) => {
    const wrap = document.createElement("div");
    wrap.className = "decor-shape";
    wrap.dataset.depth = s.depth;
    wrap.style.left = s.x + "%";
    wrap.style.top = s.y + "%";
    wrap.style.width = s.w + "px";
    const img = document.createElement("img");
    img.src = IMG + s.src;
    img.alt = "";
    img.draggable = false;
    img.style.animationDuration = s.dur + "s";
    img.style.animationDelay = -i * 1.7 + "s";
    wrap.appendChild(img);
    decor.appendChild(wrap);
  });
  document.body.appendChild(decor);

  if (!reduced && finePointer) {
    const shapes = [...decor.children];
    let tx = 0, ty = 0, cx = 0, cy = 0;
    addEventListener("pointermove", (e) => {
      tx = e.clientX / innerWidth - 0.5;
      ty = e.clientY / innerHeight - 0.5;
    }, { passive: true });
    (function loop() {
      requestAnimationFrame(loop);
      if (document.hidden) return;
      cx += (tx - cx) * 0.06;
      cy += (ty - cy) * 0.06;
      for (const el of shapes) {
        const d = +el.dataset.depth;
        el.style.transform = `translate3d(${(-cx * d).toFixed(1)}px, ${(-cy * d).toFixed(1)}px, 0)`;
      }
    })();
  }

  /* ---------- Wallpaper picker ---------- */
  const SCENES = [
    { id: "constellation", label: "Constellation", hint: "Linked particles" },
    { id: "galaxy", label: "Galaxy", hint: "Stars & comets" },
    { id: "waves", label: "Waves", hint: "Aurora ribbons" },
  ];
  if (document.getElementById("bg-canvas")) {
    const picker = document.createElement("div");
    picker.className = "wp-picker";
    picker.innerHTML = `
      <button type="button" class="icon-btn wp-btn" aria-haspopup="true" aria-expanded="false" title="Live wallpaper">
        <i class="ic ic-image"></i>
      </button>
      <div class="wp-menu" role="menu">
        <p class="wp-title">Live wallpaper</p>
        ${SCENES.map((s) => `
          <button type="button" role="menuitemradio" class="wp-opt" data-scene="${s.id}">
            <span class="wp-swatch wp-${s.id}"></span>
            <span class="wp-text"><strong>${s.label}</strong><small>${s.hint}</small></span>
          </button>`).join("")}
      </div>`;
    const themeBtn = document.getElementById("theme-toggle");
    if (themeBtn) {
      themeBtn.parentNode.insertBefore(picker, themeBtn);
    } else {
      picker.classList.add("wp-floating");
      document.body.appendChild(picker);
    }
    const btn = picker.querySelector(".wp-btn");
    const mark = () => {
      const cur = window.currentWallpaper ? window.currentWallpaper() : "constellation";
      picker.querySelectorAll(".wp-opt").forEach((o) => {
        o.setAttribute("aria-checked", String(o.dataset.scene === cur));
      });
    };
    const close = () => { picker.classList.remove("open"); btn.setAttribute("aria-expanded", "false"); };
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      mark();
      const open = picker.classList.toggle("open");
      btn.setAttribute("aria-expanded", String(open));
    });
    picker.querySelectorAll(".wp-opt").forEach((o) => o.addEventListener("click", () => {
      window.dispatchEvent(new CustomEvent("wallpaper-change", { detail: o.dataset.scene }));
      mark();
      setTimeout(close, 180);
    }));
    document.addEventListener("click", (e) => { if (!picker.contains(e.target)) close(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  }

  // Cursor spotlight (throttled to one update per frame)
  let pending = false;
  let px = 0;
  let py = 0;
  addEventListener("pointermove", (e) => {
    px = e.clientX;
    py = e.clientY;
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => {
      root.style.setProperty("--mx", px + "px");
      root.style.setProperty("--my", py + "px");
      pending = false;
    });
  }, { passive: true });

  // 3D tilt + moving shine on suggestion cards (delegated, so re-rendered cards work too)
  if (!reduced && finePointer) {
    document.addEventListener("pointermove", (e) => {
      const card = e.target.closest && e.target.closest(".suggestion-chip");
      if (!card) return;
      const r = card.getBoundingClientRect();
      const x = (e.clientX - r.left) / r.width;
      const y = (e.clientY - r.top) / r.height;
      card.style.setProperty("--ry", ((x - 0.5) * 14).toFixed(2) + "deg");
      card.style.setProperty("--rx", ((0.5 - y) * 14).toFixed(2) + "deg");
      card.style.setProperty("--sx", x * 100 + "%");
      card.style.setProperty("--sy", y * 100 + "%");
    });
    document.addEventListener("pointerout", (e) => {
      const card = e.target.closest && e.target.closest(".suggestion-chip");
      if (!card || card.contains(e.relatedTarget)) return;
      card.style.setProperty("--rx", "0deg");
      card.style.setProperty("--ry", "0deg");
    });
  }

  // Ripple on click for primary and secondary buttons
  const RIPPLE = ".new-chat-btn, .auth-submit, #send-btn, .upload-btn, .icon-btn, .suggestion-chip, .conv-title";
  document.addEventListener("pointerdown", (e) => {
    if (reduced) return;
    const target = e.target.closest && e.target.closest(RIPPLE);
    if (!target) return;
    const host = target.classList.contains("conv-title") ? target.parentElement : target;
    const r = host.getBoundingClientRect();
    const size = Math.max(r.width, r.height);
    const dot = document.createElement("span");
    dot.className = "ripple";
    dot.style.width = dot.style.height = size + "px";
    dot.style.left = e.clientX - r.left - size / 2 + "px";
    dot.style.top = e.clientY - r.top - size / 2 + "px";
    host.appendChild(dot);
    dot.addEventListener("animationend", () => dot.remove());
  });
})();
