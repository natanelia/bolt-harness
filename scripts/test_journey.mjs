// Verify the calibrated camera without needing a GPU or image decoder.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../website/journey.js', import.meta.url), 'utf8');
const {desktop,phone,build,software} = vm.runInThisContext(source);
function sensor(width,height) {
  let pixels;
  const context = {
    drawImage(){},
    createImageData(w,h) { return {data:new Uint8ClampedArray(w*h*4)}; },
    getImageData(x,y,w,h) {
      const data = this.createImageData(w,h);
      const grid = new Uint32Array(data.data.buffer);
      for (let i=0;i<grid.length;i++) grid[i]=i+1;
      return data;
    },
    putImageData(data) { pixels=new Uint32Array(data.data.buffer); },
    beginPath(){}, ellipse(){}, stroke(){}
  };
  return {width,height, getContext:name=>name==='2d'?context:null, read:()=>pixels};
}

for (const view of [desktop,phone]) {
  const name = view===desktop?'desktop':'portrait';
  test(name+' preserves the painted pose and covers every pixel at extreme angles',()=>{
    const {vertices,indices}=build(view);
    assert.ok(vertices.length/6<65536 && vertices.every(Number.isFinite));
    assert.ok(indices.every(i=>i<vertices.length/6));
    const canvas=sensor(Math.ceil(view.w/2),Math.ceil(view.h/2));
    const camera=software(canvas,null,view);
    camera.draw(0,0,0,1);
    const frame=canvas.read();
    assert.equal(frame.findIndex((id,i)=>id!==i+1),-1);
    for (const x of [-1,1]) for (const y of [-1,1]) {
      frame.fill(0);
      camera.draw(x,y,1,1);
      assert.equal(frame.indexOf(0),-1);
    }
    camera.dispose();
    assert.equal(canvas.width,1);
  });
  test(name+' moves the cab, carriages, ring, sky and grass at different depths',()=>{
    // The calibration texture encodes a unique ID for each original texel.
    // Project a small sample from each feature into both eyes, then measure
    // disparity in original painting pixels, independent of the cover zoom.
    const canvas=sensor(Math.ceil(view.w/2),Math.ceil(view.h/2));
    const camera=software(canvas,null,view);
    const {width,height}=canvas;
    function scan(x) {
      camera.draw(x,0,1,1);
      const frame=canvas.read();
      const positions=new Float32Array(frame.length);
      for (let i=0;i<frame.length;i++) positions[frame[i]-1]=(i%width)+.5;
      return positions;
    }
    const left=scan(-1),right=scan(1);
    function disparity(x,y) {
      const id=Math.floor(y*height/view.h)*width+Math.floor(x*width/view.w);
      const values=[];
      for(let dy=-3;dy<=3;dy++) for(let dx=-3;dx<=3;dx++) {
        const j=id+dy*width+dx;
        if(left[j] && right[j]) values.push((right[j]-left[j])/width);
      }
      assert.ok(values.length>20,'reference sample out of view');
      return values.sort((a,b)=>a-b)[Math.floor(values.length/2)];
    }
    const cab=disparity(...(view===desktop?[1450,590]:[780,1320]));
    const car=disparity(...(view===desktop?[1046,614]:[475,1300]));
    const ring=disparity(view.gate[0],view.gate[1]-view.gate[3]*1.1);
    const sky=disparity(view.w*.4,view.h*.09);
    const grass=disparity(view.w*.17,view.h*.971);
    assert.ok(grass>cab && cab>car+.01 && car>ring && ring>sky+.006,
      JSON.stringify({grass,cab,car,ring,sky}));
  });
}

test('the full hero accepts input, stays idle at rest and releases resources',()=>{
  let frame,clock=0,layer,timeout,intersect,created=0;
  const listeners={};
  const listen=(key,fn)=>{ listeners[key]=fn; };
  function media() { return {matches:false,addEventListener(_,fn){this.changed=fn;}}; }
  const tall=media(),quiet=media();
  const image={complete:true,naturalWidth:desktop.w,addEventListener:listen};
  const art={
    clientWidth:192, querySelector:q=>q==='img'?image:{media:'phone'},
    append(el) { layer=el; el.isConnected=true; }
  };
  const hero={querySelector:()=>art,addEventListener:listen,
    getBoundingClientRect:()=>({width:192,height:109,left:0,top:0})};
  const document={
    querySelector:()=>hero,addEventListener:listen,createElement:()=>{
      created++;
      return {...sensor(0,0),addEventListener:listen,
        remove() { this.isConnected=false; layer=null; }};
    }
  };
  class IntersectionObserver { constructor(fn) { intersect=fn; } observe(){} }
  vm.runInNewContext(source,{
    document,Math,devicePixelRatio:1,IntersectionObserver,
    window:{addEventListener:listen,IntersectionObserver},
    performance:{now:()=>clock},matchMedia:q=>q==='phone'?tall:quiet,
    requestAnimationFrame(fn){ assert.ok(!frame); frame=fn; return 1; },
    cancelAnimationFrame(){ frame=null; },
    setTimeout(fn){timeout=fn;return 1;},clearTimeout(){timeout=null;}
  });
  function settle() {
    let steps=0;
    while(frame) {
      assert.ok(++steps<45,'camera should be idle by now');
      const fn=frame; frame=null; clock+=40;fn(clock);
    }
  }
  const pointer={type:'pointermove',clientX:10,clientY:18,target:{closest:()=>null}};
  const tap={...pointer,type:'click',detail:1};
  listeners.pointermove({...pointer,pointerType:'touch'});
  listeners.click({...tap,target:{closest:()=>true}});
  listeners.pointermove({...pointer,isPrimary:false});
  assert.ok(!created && !frame);
  listeners.pointermove(pointer);
  listeners.pointermove({...pointer,clientX:40});
  settle();
  assert.ok(layer && !frame);
  const first=layer;
  listeners.pointerleave();
  settle();
  assert.ok(!layer && timeout);
  listeners.pointermove(pointer);
  settle();
  assert.ok(layer===first && !timeout);
  intersect([{isIntersecting:false}]);
  assert.ok(!layer && !frame && first.width===1);
  listeners.pointermove(pointer);
  assert.ok(!frame);
  intersect([{isIntersecting:true}]);
  listeners.click(tap);
  settle();
  assert.ok(!layer && timeout);
  timeout();
  quiet.matches=true;
  quiet.changed();
  listeners.pointermove(pointer);
  listeners.click(tap);
  assert.ok(!layer && !frame);
});
