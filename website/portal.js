// The painted rim is the camera aperture. Only the stars and the light traveling
// through it are animated. Nothing here owns a click target or moves the page.
(() => {
  "use strict";
  const hero = document.querySelector(".hero");
  const art = hero?.querySelector(".journey");
  if (!art) return;
  const image = art.querySelector("img");
  const portrait = matchMedia(art.querySelector("source").media);
  const quiet = matchMedia("(prefers-reduced-motion: reduce), (forced-colors: active)");
  // Aperture in the two source images, plus the train roof in local coordinates.
  // Negative y points up. The train occludes light coming through the portal.
  const wide = { w:1672, h:941, x:1054, y:434, rx:229, ry:236,
    roof:[[-1, .89], [-.63, .75], [0, .57], [.48, .36], [1, .1]] };
  const tall = { w:941, h:1672, x:397, y:1125, rx:211, ry:235,
    roof:[[-1, .25], [-.73, .46], [-.27, .59], [.2, .61], [.68, .54], [1, .44]] };

  let lens, canvas, ctx, stars;
  let frame = 0, last = 0, pulse = -Infinity;
  let x = 0, y = 0, tx = 0, ty = 0, strength = 0, active = false;
  const tau = 2 * Math.PI;

  function prepare() {
    lens = portrait.matches ? tall : wide;
    canvas = document.createElement("canvas");
    const {w,h,x,y,rx,ry} = lens;
    const scale = Math.min(768 / (2 * ry), art.clientWidth / w * Math.min(devicePixelRatio, 2));
    canvas.width = Math.ceil(2 * rx * scale);
    canvas.height = Math.ceil(2 * ry * scale);
    Object.assign(canvas.style, {
      left: (x-rx)/w*100+"%", top: (y-ry)/h*100+"%",
      width: 2*rx/w*100+"%", height: 2*ry/h*100+"%"
    });
    ctx = canvas.getContext("2d");
    if (!ctx) return;
    art.append(canvas);
    const a = canvas.width / 2, b = canvas.height / 2;
    ctx.setTransform(a, 0, 0, b, a, b);
    ctx.beginPath();
    ctx.arc(0, 0, 1, 0, tau);
    ctx.clip();
    ctx.beginPath();
    ctx.moveTo(-1, -1);
    for (const [u,v] of lens.roof) ctx.lineTo(u, v);
    ctx.lineTo(1,-1);
    ctx.closePath();
    ctx.clip();
    // Stable star positions on a volume of concentric shells, in camera space.
    stars = Array.from({length: 106}, (_, i) => {
      const z = 1 + (i * 37 % 101) / 29;
      const r = Math.sqrt((i * 43 % 107 + 1) / 107) * z;
      const angle = i * 2.399963;
      return {u: Math.cos(angle)*r, v: Math.sin(angle)*r, z};
    });
  }

  function draw(now) {
    frame = 0;
    const dt = last ? Math.min(now-last, 64) : 17;
    last = now;
    const t = Math.min(1, (now-pulse)/760);
    const wave = Math.sin(Math.PI*t);
    const k = 1 - Math.exp(-dt/54);
    x += (tx-x)*k;
    y += (ty-y)*k;
    strength += (Number(active)-strength)*k;
    ctx.clearRect(-1,-1,2,2);
    if (!active && strength < .004 && t >= 1) {
      last = 0;
      return;
    }
    ctx.globalCompositeOperation = "lighter";
    ctx.fillStyle = "#cef6ff";
    for (const star of stars) {
      // Move the eye laterally, then dolly forward on activation. Near stars
      // move faster than the far field. The aperture itself remains stationary.
      const z = star.z - .6 * t * (1-t) * 4;
      const u = (star.u - x*.16)/z, v = (star.v - y*.16)/z;
      const d = u*u + v*v;
      if (d >= 1) continue;
      ctx.globalAlpha = Math.min(1, (.68*strength + wave) * Math.min(1, (1-d)*6));
      ctx.beginPath();
      ctx.arc(u, v, .0018 + .004/z, 0, tau);
      ctx.fill();
    }
    const azimuth = Math.atan2(y,x);
    ctx.globalAlpha = .85*strength;
    ctx.lineCap = "round";
    for (const [width, color] of [[.058,"#144468"],[.016,"#49baff"],[.006,"white"]]) {
      ctx.lineWidth = width;
      ctx.strokeStyle = color;
      ctx.beginPath();
      ctx.arc(0,0,.974,azimuth-.29,azimuth+.29);
      ctx.stroke();
    }
    if (t < 1) {
      // A luminous wavefront moves down the axis toward the viewer.
      const depth = 3.8 - 2.96*t;
      ctx.globalAlpha = wave * .6;
      ctx.lineWidth = .011/depth;
      ctx.strokeStyle = "#70efff";
      ctx.beginPath();
      ctx.arc(-x*.08/depth,-y*.08/depth,.96/depth,0,tau);
      ctx.stroke();
    }
    if (t < 1 || Math.abs(tx-x)+Math.abs(ty-y)+Math.abs(Number(active)-strength) > .003) {
      frame = requestAnimationFrame(draw);
    } else last = 0;
  }

  function wake() {
    if (ctx && !frame) frame = requestAnimationFrame(draw);
  }
  function leave() {
    if (!active) return;
    active = false;
    wake();
  }
  function point(event) {
    if (quiet.matches || !image.naturalWidth || event.isPrimary === false) return;
    const tap = event.type === "click";
    if (!tap && event.pointerType === "touch") return;
    if (event.target.closest("a,button,summary")) return leave();
    const box = art.getBoundingClientRect();
    const p = portrait.matches ? tall : wide;
    if (!box.width || !box.height || image.naturalWidth !== p.w) return leave();
    const u = ((event.clientX-box.left)*p.w/box.width-p.x)/p.rx;
    const v = ((event.clientY-box.top)*p.h/box.height-p.y)/p.ry;
    if (u*u+v*v > 1.2) return leave();
    if (!canvas) prepare();
    tx = u;
    ty = v;
    if (tap) pulse = performance.now();
    else active = true;
    wake();
  }
  function reset() {
    cancelAnimationFrame(frame);
    canvas?.remove();
    frame = last = strength = x = y = tx = ty = 0;
    pulse = -Infinity;
    active = false;
    ctx = canvas = stars = null;
  }
  hero.addEventListener("pointermove", point, {passive:true});
  hero.addEventListener("pointerleave", leave);
  hero.addEventListener("click", point);
  quiet.addEventListener("change", reset);
  portrait.addEventListener("change", reset);
  document.addEventListener("visibilitychange", reset);
  if ("IntersectionObserver" in window) {
    new IntersectionObserver(([entry]) => { if (!entry.isIntersecting) reset(); }).observe(hero);
  }
})();
