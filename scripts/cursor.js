// Injected visual cursor, click ripple, highlight ring, smooth scroll & zoom.
// Easing curves and ripple styling adapted from Stageshow (MIT, Copyright (c) 2026 Benji Taylor).
(() => {
  if (window.__pdv && window.__pdv.ready) return;

  const EASE = {
    house: [0.65, 0, 0.1, 1],
    trip: [0.78, 0, 0.17, 1],
    settle: [0.05, 0.85, 0.3, 1],
    camera: [0.45, 0, 0.1, 1],
  };

  function makeBezier([x1, y1, x2, y2]) {
    const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
    const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
    const sx = (u) => ((ax * u + bx) * u + cx) * u;
    const dx = (u) => (3 * ax * u + 2 * bx) * u + cx;
    return (t) => {
      if (t <= 0) return 0;
      if (t >= 1) return 1;
      let u = t;
      for (let i = 0; i < 8; i++) {
        const d = dx(u);
        if (Math.abs(d) < 1e-6) break;
        const n = u - (sx(u) - t) / d;
        if (n < 0 || n > 1) break;
        u = n;
      }
      if (Math.abs(sx(u) - t) > 1e-6) {
        let lo = 0, hi = 1;
        for (let i = 0; i < 32; i++) {
          u = (lo + hi) / 2;
          if (sx(u) < t) lo = u;
          else hi = u;
        }
      }
      return ((ay * u + by) * u + cy) * u;
    };
  }

  const STYLES = `
    #__pdv-layer {
      position: fixed;
      inset: 0;
      pointer-events: none;
      z-index: 2147483640;
      overflow: hidden;
    }
    #__pdv-cursor {
      position: fixed;
      top: 0;
      left: 0;
      width: 28px;
      height: 28px;
      pointer-events: none;
      z-index: 2147483647;
      transform: translate3d(-100px, -100px, 0);
      transition: opacity 0.22s ease;
      will-change: transform, opacity;
      filter: drop-shadow(0 2px 5px rgba(0,0,0,0.45));
    }
    #__pdv-cursor.hidden { opacity: 0; }
    #__pdv-cursor-inner {
      transform-origin: 4px 3px;
      transition: transform 0.14s cubic-bezier(0.22, 1, 0.36, 1);
    }
    #__pdv-cursor.pressed #__pdv-cursor-inner {
      transform: scale(0.84);
      transition-duration: 0.07s;
    }
    .__pdv-ripple {
      position: fixed;
      width: 44px;
      height: 44px;
      margin: -22px 0 0 -22px;
      border-radius: 50%;
      border: 2.5px solid var(--pdv-accent, #38bdf8);
      background: rgba(56, 189, 248, 0.18);
      pointer-events: none;
      z-index: 2147483645;
      animation: __pdv-ripple-anim 0.55s cubic-bezier(0.25, 0.8, 0.25, 1) forwards;
    }
    @keyframes __pdv-ripple-anim {
      from { transform: scale(0.25); opacity: 1; }
      to { transform: scale(1.35); opacity: 0; }
    }
    .__pdv-highlight {
      position: fixed;
      border: 2.5px solid var(--pdv-accent, #38bdf8);
      border-radius: 10px;
      box-shadow: 0 0 0 4px rgba(56, 189, 248, 0.20), 0 8px 30px rgba(0, 0, 0, 0.28);
      background: rgba(56, 189, 248, 0.06);
      pointer-events: none;
      z-index: 2147483642;
      transition: opacity 0.22s ease, transform 0.22s ease;
    }
    .__pdv-label {
      position: fixed;
      background: #0f172a;
      color: #f8fafc;
      border: 1px solid var(--pdv-accent, #38bdf8);
      border-radius: 999px;
      font: 600 13px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, sans-serif;
      padding: 6px 12px;
      box-shadow: 0 6px 20px rgba(0,0,0,0.35);
      pointer-events: none;
      z-index: 2147483644;
      white-space: nowrap;
    }
  `;

  function ensureLayer(accent) {
    if (!document.getElementById('__pdv-style')) {
      const style = document.createElement('style');
      style.id = '__pdv-style';
      style.textContent = STYLES;
      (document.head || document.documentElement).appendChild(style);
    }
    if (accent) {
      document.documentElement.style.setProperty('--pdv-accent', accent);
    }
    let layer = document.getElementById('__pdv-layer');
    if (!layer) {
      layer = document.createElement('div');
      layer.id = '__pdv-layer';
      (document.body || document.documentElement).appendChild(layer);
    }
    let cur = document.getElementById('__pdv-cursor');
    if (!cur) {
      cur = document.createElement('div');
      cur.id = '__pdv-cursor';
      cur.className = 'hidden';
      cur.innerHTML = `<div id="__pdv-cursor-inner">
        <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true">
          <path d="M4 3 L4 21 L9.2 16.2 L12.8 23.2 L15.9 21.6 L12.3 14.8 L19.2 14.4 Z"
                fill="#0f172a" stroke="#ffffff" stroke-width="2" stroke-linejoin="round"/>
        </svg>
      </div>`;
      layer.appendChild(cur);
    }
    return { layer, cur };
  }

  let state = { x: 80, y: 80, visible: false, accent: '#38bdf8' };

  function place(x, y) {
    const { cur } = ensureLayer(state.accent);
    state.x = x;
    state.y = y;
    cur.style.transform = `translate3d(${x - 4}px, ${y - 3}px, 0)`;
    if (!state.visible) {
      cur.classList.remove('hidden');
      state.visible = true;
    }
  }

  function moveTo(x, y, durationMs = 550, curveName = 'house') {
    ensureLayer(state.accent);
    const startX = state.x;
    const startY = state.y;
    if (!state.visible) {
      place(startX, startY);
    }
    const ease = makeBezier(EASE[curveName] || EASE.house);
    const dur = Math.max(80, durationMs);
    return new Promise((resolve) => {
      const t0 = performance.now();
      function step(now) {
        const p = Math.min(1, (now - t0) / dur);
        const k = ease(p);
        place(startX + (x - startX) * k, startY + (y - startY) * k);
        if (p < 1) requestAnimationFrame(step);
        else resolve({ x, y });
      }
      requestAnimationFrame(step);
    });
  }

  function ripple(x, y) {
    const { layer } = ensureLayer(state.accent);
    const r = document.createElement('div');
    r.className = '__pdv-ripple';
    r.style.left = `${x}px`;
    r.style.top = `${y}px`;
    layer.appendChild(r);
    setTimeout(() => r.remove(), 600);
  }

  function press(down) {
    const { cur } = ensureLayer(state.accent);
    cur.classList.toggle('pressed', !!down);
  }

  function hideCursor() {
    const { cur } = ensureLayer(state.accent);
    cur.classList.add('hidden');
    state.visible = false;
  }

  function showCursor() {
    place(state.x, state.y);
  }

  function clearHighlights() {
    document.querySelectorAll('.__pdv-highlight, .__pdv-label').forEach((n) => n.remove());
  }

  function highlightRect(rect, label) {
    const { layer } = ensureLayer(state.accent);
    const pad = 6;
    const box = document.createElement('div');
    box.className = '__pdv-highlight';
    box.style.left = `${Math.max(2, rect.left - pad)}px`;
    box.style.top = `${Math.max(2, rect.top - pad)}px`;
    box.style.width = `${Math.max(12, rect.width + pad * 2)}px`;
    box.style.height = `${Math.max(12, rect.height + pad * 2)}px`;
    layer.appendChild(box);
    if (label) {
      const pill = document.createElement('div');
      pill.className = '__pdv-label';
      pill.textContent = label;
      const top = rect.top - 36 > 8 ? rect.top - 36 : rect.bottom + 12;
      pill.style.left = `${Math.max(8, Math.min(window.innerWidth - 220, rect.left))}px`;
      pill.style.top = `${Math.max(8, Math.min(window.innerHeight - 36, top))}px`;
      layer.appendChild(pill);
    }
    return box;
  }

  function findScrollableContainer() {
    if (document.documentElement.scrollHeight > window.innerHeight + 40) return window;
    let best = null;
    let bestScore = 0;
    const nodes = document.querySelectorAll('main *, main, [role="main"] *, body *');
    for (const n of nodes) {
      if (n.id === '__pdv-layer') continue;
      const st = getComputedStyle(n);
      if (st.overflowY !== 'auto' && st.overflowY !== 'scroll') continue;
      const delta = n.scrollHeight - n.clientHeight;
      if (delta <= 40) continue;
      const rect = n.getBoundingClientRect();
      if (rect.width < 200 || rect.height < 180) continue;
      const score = rect.width * rect.height;
      if (score > bestScore) {
        bestScore = score;
        best = n;
      }
    }
    return best || window;
  }

  function smoothScroll(el, deltaY, absolute, durationMs = 750) {
    const target = el || findScrollableContainer();
    const isWin = target === window;
    const start = isWin ? window.scrollY : target.scrollTop;
    const maxY = isWin
      ? Math.max(0, document.documentElement.scrollHeight - window.innerHeight)
      : Math.max(0, target.scrollHeight - target.clientHeight);
    const end = Math.max(0, Math.min(maxY, absolute ? deltaY : start + deltaY));
    const ease = makeBezier(EASE.house);
    const dur = Math.max(100, durationMs);
    return new Promise((resolve) => {
      const t0 = performance.now();
      function step(now) {
        const p = Math.min(1, (now - t0) / dur);
        const y = start + (end - start) * ease(p);
        if (isWin) window.scrollTo(0, y);
        else target.scrollTop = y;
        if (p < 1) requestAnimationFrame(step);
        else resolve(end);
      }
      requestAnimationFrame(step);
    });
  }

  function zoomTo(rect, scale = 1.18, durationMs = 700) {
    const body = document.body;
    if (!body) return;
    const cx = rect.left + rect.width / 2;
    const cy = rect.top + rect.height / 2;
    body.style.transformOrigin = `${cx}px ${cy}px`;
    body.style.transition = `transform ${durationMs}ms cubic-bezier(0.45, 0, 0.1, 1)`;
    body.style.transform = `scale(${scale})`;
  }

  function resetZoom(durationMs = 600) {
    const body = document.body;
    if (!body) return;
    body.style.transition = `transform ${durationMs}ms cubic-bezier(0.45, 0, 0.1, 1)`;
    body.style.transform = 'scale(1)';
  }

  window.__pdv = {
    ready: true,
    init(accent) {
      if (accent) state.accent = accent;
      ensureLayer(state.accent);
    },
    place,
    moveTo,
    ripple,
    press,
    hideCursor,
    showCursor,
    clearHighlights,
    highlightRect,
    smoothScroll,
    zoomTo,
    resetZoom,
  };
})();