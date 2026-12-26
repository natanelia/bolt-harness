// The always-available HTML controls own click, focus and navigation. The
// optional lens supplies only the optical layer. It never holds up an action.
(() => {
  "use strict";
  const host = document.querySelector(".header-inner");
  const pause = matchMedia("(prefers-reduced-motion: reduce), (prefers-reduced-transparency: reduce), (forced-colors: active)");
  if (!host || location.protocol === "file:" || !window.ResizeObserver ||
      !window.WebGL2RenderingContext || navigator.connection?.saveData) return;
  let stop, generation = 0;

  function attach({ getGlassEngine, DESIGN_HEIGHT }) {
    const engine = getGlassEngine();
    if (!engine) return;
    const canvas = document.createElement("canvas");
    canvas.className = "nav-glass";
    canvas.setAttribute("aria-hidden", "true");
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    let last;
    const view = {
      canvas, ctx, dirty: true, visible: true, parts: [],
      step: () => false,
      lens(refresh) {
        if (!refresh && last) return last;
        const rect = host.getBoundingClientRect();
        const { width, height } = rect;
        if (width === 0 || height === 0) return null;
        return last = {
          left: -host.clientLeft, top: -host.clientTop, width, height,
          cx: width/2, cy: height/2, hx: width/2, hy: height/2,
          radius: Math.min(height/2, parseFloat(getComputedStyle(host).borderRadius)),
          unit: height / DESIGN_HEIGHT, bodyX: 0, bevel: 14,
          shadow: 0, shadowOffset: 0, shadowSoftness: 20,
          strength: .78, color: [.014, .016, .018], surface: [.033, .04, .038],
          border: [.90, .97, 1], borderWidth: .82, borderAlpha: .30, edgeClear: .2,
          cursorLight: true, pointerLight: false,
          screenX: rect.left + width/2, screenY: rect.top + height/2
        };
      },
      lost() { canvas.remove(); }
    };
    const resize = new ResizeObserver(() => {
      view.dirty = true;
      engine.wake();
    });
    stop = () => {
      resize.disconnect();
      engine.remove(view);
      canvas.remove();
      stop = undefined;
    };
    host.prepend(canvas);
    resize.observe(host);
    engine.add(view);
  }

  function sync() {
    const token = ++generation;
    if (pause.matches) {
      stop?.();
      return;
    }
    if (stop) return;
    import("./assets/glass/engine.js").then(api => {
      if (generation === token) attach(api);
    }).catch(() => stop?.());
  }
  pause.addEventListener?.("change", sync);
  // Load after the hero is visible. Never animate content into visibility.
  if (document.readyState === "complete") sync();
  else window.addEventListener("load", sync, { once: true });
})();
