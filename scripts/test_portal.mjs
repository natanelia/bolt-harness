// Exercise both art directions and the animation clock without a browser or GPU.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import vm from 'node:vm';
const source = readFileSync(new URL('../website/portal.js', import.meta.url), 'utf8');
for (const phone of [false, true]) {
  test(phone ? 'touch layout' : 'desktop layout', () => {
    let frame, time = 0, layer, strokes = 0, fills = 0, clips = 0, onScreen;
    const handlers = {};
    const media = matches => ({matches, addEventListener(_, listener) { this.change = listener; }});
    const tall = media(phone), quiet = media(false);
    const width = phone ? 941 : 1672, height = phone ? 1672 : 941;
    const art = {
      clientWidth: width,
      querySelector: name => name === 'img' ? {naturalWidth:width} : {media:'phone'},
      getBoundingClientRect: () => ({width, height, top:0, left:0}),
      append(canvas) { layer = canvas; }
    };
    const listen = (key, fn) => { handlers[key] = fn; };
    const ctx = {
      setTransform(){}, clearRect(){}, beginPath(){}, moveTo(){}, lineTo(){}, closePath(){},
      arc(...args) { assert.ok(args.every(Number.isFinite)); },
      clip(){ clips++; }, fill(){ fills++; }, stroke(){ strokes++; }
    };
    const document = {
      addEventListener: listen,
      querySelector: () => ({querySelector: () => art, addEventListener:listen}),
      createElement: () => ({style:{}, getContext: () => ctx, remove(){ layer = null; }})
    };
    class IntersectionObserver { constructor(callback) { onScreen = callback; } observe(){} }
    vm.runInNewContext(source, {
      document, devicePixelRatio:3, window:{IntersectionObserver}, IntersectionObserver,
      performance:{now:()=>time}, matchMedia: query => query === 'phone' ? tall : quiet,
      requestAnimationFrame(callback) { assert.ok(!frame); frame = callback; return 1; },
      cancelAnimationFrame() { frame = null; }
    });
    function settle() {
      let steps = 0;
      while (frame) {
        assert.ok(++steps < 65, 'should stop when idle');
        const next = frame; frame = null; time += 16; next(time);
      }
    }
    const point = {clientX: phone ? 397 : 1054, clientY: phone ? 1125 : 434, target:{closest:()=>null}};
    assert.ok(!layer && !frame);
    handlers.pointermove({...point, pointerType:'touch'});
    handlers.click({...point, target:{closest:()=>true}, type:'click'});
    handlers.pointermove({...point, clientX:0});
    assert.ok(!layer && !frame);
    handlers.click({...point, type:'click'});
    assert.ok(layer && layer.width <= 768 && layer.height <= 768);
    settle();
    assert.ok(fills && strokes && clips === 2);
    handlers.pointermove(point);
    handlers.pointermove({...point, clientX:point.clientX+30});
    settle();
    handlers.pointerleave();
    settle();
    handlers.click({...point, type:'click'});
    onScreen([{isIntersecting:false}]);
    assert.ok(!layer && !frame);
    quiet.matches = true;
    quiet.change();
    handlers.click({...point, type:'click'});
    handlers.pointermove(point);
    assert.ok(!layer && !frame);
  });
}
