// Run with: node guest.test.mjs
// Optional BOLT_GUEST_DIR points to the static directory containing all three guest files.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash, webcrypto } from 'node:crypto';
import { runInNewContext } from 'node:vm';
import { join } from 'node:path';
const directory=process.env.BOLT_GUEST_DIR || new URL('dist/', import.meta.url).pathname;
const read=name=>readFileSync(join(directory,name),'utf8');
const code=read('guest.js'),html=read('guest.html'),meta=read('guest-meta.js');
const real=JSON.parse(runInNewContext(meta+';JSON.stringify(guest)',{}, {timeout:500}));
const sum=b=>createHash('sha256').update(b).digest('hex');
const pieces=real.parts.map((_,i)=>Uint8Array.of(0,255,i,128,11,10,...Array(i%3).fill(i)));
const whole=Buffer.concat(pieces);
function fixture(mode='valid'){
  const ctx={mode,fetches:[],blobs:[],clicks:0,progress:[]};
  const guest={name:real.name,bytes:whole.length,sha256:sum(whole),parts:real.parts.map((p,i)=>({url:p.url,size:pieces[i].length,sha256:sum(pieces[i])}))};
  if(mode==='archive')guest.sha256='a'.repeat(64);
  if(mode==='length')guest.bytes++;
  if(mode==='order')guest.parts.reverse();
  let status,label='Download guest';
  const controls={
    get:{hidden:true,textContent:label,addEventListener(type,fn){assert.equal(type,'click');ctx.click=fn}},
    ready:{hidden:true,click(){ctx.clicks++}},
    note:{set textContent(t){ctx.progress.push(t);status=t},get textContent(){return status}}
  };
  Object.assign(ctx,controls,{label,guest});
  const digest=async(alg,b)=>{
    if(ctx.mode==='cancel-digest' && b.byteLength===whole.length) await ctx.click();
    return webcrypto.subtle.digest(alg,b);
  };
  const fetch=async(url,{mode,redirect,signal})=>{
    ctx.fetches.push({url,mode,redirect,signal});
    if(signal.aborted)throw signal.reason;
    const idx=real.parts.findIndex(p=>p.url===url);
    if(idx<0)throw Error('unregistered resource');
    if(idx===1 && ctx.mode==='stall')return new Promise((_,reject)=>signal.addEventListener('abort',()=>reject(signal.reason),{once:true}));
    if(idx===1 && ctx.mode==='network')throw Error('offline');
    const data=pieces[idx].slice();
    if(idx===1 && ctx.mode==='corrupt')data[0]^=1;
    return {ok:!(idx===1 && ctx.mode==='http'),arrayBuffer:async()=>idx===1 && ctx.mode==='short'?data.buffer.slice(1):data.buffer};
  };
  const sandbox={guest,window:{isSecureContext:mode!=='insecure'},document:{getElementById:id=>controls[id]},
    AbortController,crypto:mode==='nosubtle'?{}:{subtle:{digest}},fetch,Blob,
    URL:{createObjectURL(blob){ctx.blobs.push(blob);return 'blob:test'}}};
  if(mode==='legacy')sandbox.AbortController=class extends AbortController {
    constructor(){super();Object.defineProperty(this.signal,"throwIfAborted",{value:undefined});}
  };
  const missing={nocrypto:"crypto",noabort:"AbortController",nofetch:"fetch"}[mode];
  if(missing)delete sandbox[missing];
  runInNewContext(code,sandbox,{timeout:500,filename:'guest.js'});
  return ctx;
}
function blocked(c){
  assert.equal(c.clicks,0);
  assert.equal(c.blobs.length,0);
  assert.equal(c.ready.hidden,true);
  assert.equal(c.ready.href,undefined);
  assert.equal(c.get.textContent,c.label);
  assert.equal(c.get.hidden,false);
}
async function successful(c){
  assert.equal(c.clicks,1);
  assert.equal(c.blobs.length,1);
  assert.equal(c.blobs[0].type,'application/gzip');
  assert.deepEqual(Buffer.from(await c.blobs[0].arrayBuffer()),whole);
  assert.equal(c.get.hidden,true);
  assert.equal(c.ready.hidden,false);
  assert.equal(c.ready.href,'blob:test');
  assert.equal(c.ready.download,real.name);
  assert.match(c.note.textContent,/SHA-256 matched/);
}
test('valid parts yield exact bytes once, with a manual save link and same-origin fetches',async()=>{
  const c=fixture();
  assert.equal(c.get.hidden,false);
  assert.equal(c.fetches.length,0);
  await c.click();
  await successful(c);
  assert.deepEqual(c.fetches.map(f=>f.url),real.parts.map(p=>p.url));
  for (const record of c.fetches) {
    assert.equal(record.mode,'same-origin');
    assert.equal(record.redirect,'error');
    assert.equal(record.signal,c.fetches[0].signal);
    assert.equal(record.signal.aborted,false);
  }
  assert.ok(c.progress.some(t=>/Checking the complete archive/.test(t)));
  await c.click();
  assert.equal(c.clicks,2);
  assert.equal(c.blobs.length,1);
  assert.equal(c.fetches.length,real.parts.length);
});
for(const mode of ['corrupt','short','http','network','archive','order','length']){
 test('never offer a download after '+mode,async()=>{
   const c=fixture(mode);await c.click();blocked(c);
   assert.match(c.note.textContent,/failed.*Retry.*parts/);
   const early=['corrupt','short','http','network'].includes(mode);
   assert.equal(c.fetches.length,early?2:real.parts.length);
   if(early){
     c.mode='valid';await c.click();await successful(c);
     assert.equal(c.fetches.length,2+real.parts.length);
   }
 });
}
test('aborting during fetch is immediate and retry uses a new signal',{timeout:1000},async()=>{
  const c=fixture('stall'),running=c.click();
  for(let i=0;i<40 && c.fetches.length<2;i++)await new Promise(r=>setTimeout(r,2));
  assert.equal(c.fetches.length,2);assert.match(c.get.textContent,/Cancel/);
  await c.click();await running;blocked(c);
  assert.equal(c.fetches[1].signal.aborted,true);
  assert.equal(c.fetches.length,2);assert.match(c.note.textContent,/cancelled/);
  c.mode='valid';await c.click();await successful(c);
  assert.notEqual(c.fetches[1].signal,c.fetches[2].signal);
});
test('aborting during final checksum prevents save',async()=>{
  const c=fixture('cancel-digest');await c.click();blocked(c);
  assert.equal(c.fetches.length,real.parts.length);assert.match(c.note.textContent,/cancelled/);
});
test('download succeeds even without AbortSignal.throwIfAborted',async()=>{
  const c=fixture('legacy');await c.click();await successful(c);
});
for(const mode of ['insecure','nosubtle','nocrypto','noabort','nofetch']){
 test('manual fallback without requests for '+mode,()=>{
   const c=fixture(mode);
   assert.equal(c.click,undefined);
   assert.equal(c.fetches.length,0);assert.equal(c.get.hidden,true);
   assert.equal(c.ready.hidden,true);assert.match(c.note.textContent,/manual download/);
 });
}
test('real metadata, deferred scripts, accessible status, manual links and archive instructions agree',()=>{
 assert.match(html,/<script src="guest-meta.js" defer><\/script>\s*<script src="guest.js" defer><\/script>/);
 assert.match(html,/<button[^>]*hidden[^>]*id="get"/);
 assert.match(html,/<p id="note" role="status"/);
 assert.match(html,/<a[^>]*hidden[^>]*id="ready" download/);
 assert.ok(real.parts.length>1);
 assert.equal(real.bytes,real.parts.reduce((t,p)=>t+p.size,0));
 assert.ok(html.includes((real.bytes/1048576).toFixed(1)+' MiB'));
 assert.match(real.name,/^Bolt-[a-zA-Z0-9.-]+-preview-linux-guest\.tar\.gz$/);
 assert.match(real.sha256,/^[a-f0-9]{64}$/);
 assert.ok(html.includes(real.sha256));
 assert.ok(html.includes('Join them in numerical order, starting with Part 1.'));
 assert.ok(html.includes('<code>'+real.name+'</code>'));
 assert.doesNotMatch(html,/cat guest-|sha256sum |\.\/bh /);
 const links=[...html.matchAll(/href="(downloads\/guest-\d+.bin)" download>Part (\d+)<\/a>/g)];
 assert.equal(links.length,real.parts.length);
 real.parts.forEach((p,i)=>{
   assert.equal(p.url,'downloads/guest-'+String(i+1).padStart(2,'0')+'.bin');
   assert.equal(links[i][1],p.url);assert.equal(links[i][2],String(i+1));
   assert.ok(p.size>0&&p.size<=8*1024*1024);
   assert.match(p.sha256,/^[a-f0-9]{64}$/);
 });
});
