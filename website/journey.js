// Reconstruct the two views in camera space. At the rest pose each vertex
// projects onto the point the painter chose. The original painting supplies the
// material. Distances increase away from the eye.
(() => {
  "use strict";
  const tau = 2 * Math.PI;
  const desktop = {
    w:1672, h:941, gate:[1054,434,229,236],
    // Cross sections along the track: x, roof, undercarriage, camera distance.
    cars:[[908,616,637,4.7],[918,610,647,4.1],[948,601,655,3.55],
      [979,595,661,3.14],[1025,580,672,2.78],[1063,565,678,2.5],
      [1117,545,692,2.18],[1166,521,702,1.96],[1230,491,715,1.75],
      [1278,466,726,1.57],[1314,449,735,1.46],[1347,441,739,1.37],
      [1389,437,736,1.31],[1420,441,733,1.26],[1440,446,732,1.24],
      [1460,454,731,1.22],[1480,469,729,1.20],[1500,491,728,1.18],
      [1520,516,727,1.165],[1540,546,725,1.16],[1555,571,721,1.16],
      [1566,593,694,1.17],[1575,617,673,1.19],[1580,636,650,1.20]],
    // Deck sections: back and front deck edges, vault spring line, distance.
    deck:[[786,669,678,798,3.86],[859,672,686,843,3.54],
      [940,671,691,897,3.06],[1020,676,703,913,2.61],
      [1122,683,719,945,2.18],[1230,699,748,950,1.76],
      [1350,717,801,955,1.39],[1500,716,888,966,1.14],[1672,743,969,977,.95]],
    arches:[[798,854,696],[862,937,708],[952,1044,734],[1061,1171,764],[1195,1338,816]],
    // The ridgeline breaks the depth gradient at the sky.
    ridge:[[0,663],[95,656],[187,655],[256,643],[339,629],[422,619],
      [507,633],[605,625],[700,609],[774,593],[1000,540],[1240,478],
      [1375,427],[1460,417],[1520,417],[1622,410],[1672,388]],
    shore:[[0,687],[120,680],[220,675],[365,676],[450,644],[541,655],
      [633,634],[704,612],[850,616],[1000,578],[1210,566],[1382,423],
      [1551,415],[1672,389]],
    meadow:[[0,849],[89,858],[160,871],[236,866],[324,882],[435,864],
      [511,901],[607,910],[700,883],[811,890],[898,877],[954,865],
      [1036,857],[1125,826],[1182,837],[1258,816],[1330,844],[1417,874],[1518,947],[1672,948]]
  };
  const phone = {
    w:941, h:1672, gate:[397,1125,211,235],
    cars:[[235,1210,1225,5.5],[254,1238,1261,4.7],[288,1252,1297,4.05],
      [330,1263,1322,3.56],[384,1268,1344,3.02],[432,1266,1354,2.58],
      [508,1259,1365,2.20],[538,1251,1373,1.97],[612,1237,1387,1.67],
      [665,1219,1400,1.47],[693,1210,1404,1.39],[715,1207,1407,1.32],
      [739,1208,1411,1.26],[760,1212,1409,1.22],[781,1221,1408,1.20],
      [803,1240,1408,1.17],[824,1263,1407,1.16],[840,1289,1406,1.17],
      [851,1308,1395,1.18],[861,1330,1377,1.20],[865,1346,1361,1.22]],
    deck:[[228,1341,1359,1450,3.83],[313,1352,1371,1493,3.36],
      [404,1352,1377,1535,2.77],[502,1358,1387,1574,2.28],
      [621,1370,1420,1638,1.74],[728,1396,1481,1680,1.38],
      [846,1402,1569,1690,1.13],[941,1421,1642,1700,.96]],
    arches:[[307,363,1385],[370,432,1399],[443,519,1413],[537,628,1445],[651,768,1508],[800,922,1600]],
    ridge:[[0,1308],[94,1292],[190,1299],[321,1294],[531,1225],
      [600,1240],[741,1205],[820,1193],[941,1180]],
    shore:[[0,1447],[65,1420],[158,1414],[236,1382],[297,1350],
      [430,1336],[630,1248],[758,1221],[858,1192],[941,1182]],
    meadow:[[0,1574],[84,1565],[160,1580],[248,1558],[336,1573],
      [454,1577],[570,1563],[706,1522],[795,1517],[883,1548],[941,1584]]
  };

  function build(view) {
    const {w,h,ridge,shore,deck,cars,arches,meadow,gate} = view;
    const vertices = [], indices = [];
    // Place each point on the ray from the neutral eye through its texel.
    function point(x,y,z,u=x,v=y,light=0) {
      vertices.push((x/w-.5)*z, (y/h-.5)*z, z, u/w, v/h, light);
      return vertices.length/6 - 1;
    }
    function strip(a,b) {
      for (let i=1;i<a.length;i++)
        indices.push(a[i-1],b[i-1],a[i], a[i],b[i-1],b[i]);
    }
    function loft(columns,sections) {
      let last;
      for (const column of columns) {
        const next = sections(...column);
        if (last) strip(last,next);
        last = next;
      }
    }
    // Cast a ray through a point in the painting. Connect a new foreground
    // object to the actual surface behind its contour, even where the train
    // crosses the rim. Work in projected coordinates, interpolating 1/z.
    const columns=Array.from({length:65},()=>[]);
    let indexed=0;
    function contact(x,y) {
      // Most triangles are narrow strips. Bin once along the track to keep
      // the number of intersections per ray small on a cold first frame.
      for (;indexed<indices.length;indexed+=3) {
        const a=vertices[indices[indexed]*6+3]*64;
        const b=vertices[indices[indexed+1]*6+3]*64;
        const c=vertices[indices[indexed+2]*6+3]*64;
        const end=Math.max(a,b,c);
        for (let i=Math.min(a,b,c)|0;i<=end;i++) columns[i].push(indexed);
      }
      const u=x/w, v=y/h, bin=columns[u*64|0];
      for (let n=bin.length-1;n>=0;n--) {
        const i=bin[n];
        const a=indices[i]*6, b=indices[i+1]*6, c=indices[i+2]*6;
        const ax=vertices[a+3], ay=vertices[a+4];
        const bx=vertices[b+3]-ax, by=vertices[b+4]-ay;
        const cx=vertices[c+3]-ax, cy=vertices[c+4]-ay;
        const det=bx*cy-by*cx;
        if (!det) continue;
        const j=((u-ax)*cy-(v-ay)*cx)/det;
        if (j<-.00001 || j>1.00001) continue;
        const k=((v-ay)*bx-(u-ax)*by)/det;
        if (k>=-.00001 && j+k<=1.00001)
          return 1/((1-j-k)/vertices[a+2]+j/vertices[b+2]+k/vertices[c+2]);
      }
      return 5;
    }
    // The distant cloud bank, folded mountain ridges and receding water.
    loft(ridge, (x,y) => [
      point(x,0,24), point(x,y*.69,20), point(x,y-12,15),
      point(x,y,10), point(x,y+36,8), point(x,h,5)
    ]);
    loft(shore, (x,y) => {
      const d = 7.8-3.7*x/w;
      return [point(x,y-12,8),point(x,y,d),point(x,y+(h-y)*.28,d*.83),point(x,h,3)];
    });

    // Stone lintel and mammoth stand proud of the ridge. Project their
    // volume into the scene before placing the ring in front of the hill.
    const ancient = view===desktop
      ? [[1345,409,446],[1368,371,442],[1378,346,433],[1403,339,430],
         [1456,328,423],[1469,327,421],[1482,369,420],[1504,388,418],
         [1523,345,416],[1542,310,416],[1561,302,417],[1579,309,417],
         [1598,326,417],[1618,336,418],[1639,372,415],[1650,404,408]]
      : [[22,1482,1517],[43,1446,1521],[63,1410,1525],[125,1401,1530],
         [150,1404,1531],[160,1437,1534],[208,1434,1537],[245,1429,1542],
         [268,1441,1540],[299,1460,1533],[322,1501,1528]];
    loft(ancient,(x,y,base)=>{
      const d=view===desktop ? 4.3 : 2.7;
      return [point(x,y-20,15),point(x,y,d),point(x,(y+base)*.5,d-.25),
              point(x,base,d),point(x,base+24,d+.15)];
    });
    // A recessed aperture, beveled limestone ring and the orbital city inside.
    // Both faces of the lip meet the wall along shared sight lines.
    const [gx,gy,rx,ry] = gate;
    const radii = Array.from({length:129},(_,i)=>[i*tau/128]);
    const surround = radii.map(([angle])=>{
      const dx=Math.cos(angle), dy=Math.sin(angle);
      const r=(view===desktop ? 1.205-.04*dx : 1.18+.025*dx)+.14;
      return [angle,r,contact(gx+dx*rx*r,gy+dy*ry*r)];
    });
    loft(surround, (angle,r,back) => {
      const dx = Math.cos(angle), dy = Math.sin(angle);
      const outer = r-.14;
      const lip = 3.25 - dx*.15 + dy*.09;
      const at = (r,z,uv=r,light=0) =>
        point(gx+dx*rx*r,gy+dy*ry*r,z,gx+dx*rx*uv,gy+dy*ry*uv,light);
      return [at(r,back),at(outer+.027,lip+.42),
        at(outer,lip),at(1.05,lip-.042),at(1,lip,1,-.5),at(.97,lip+.3,.97,-.6),
        at(.91,9,.91,-1),at(.78,10,.78,-1),at(.46,8,.46,-1),at(0,8,0,-1)];
    });
    // A stone deck that bends out of the portal. Generate each bay from its
    // own spring points, then recess the vault and the hillside behind it.
    const sections = [];
    for (let i=1;i<deck.length;i++) {
      const prev=deck[i-1], next=deck[i];
      const count=Math.ceil((next[0]-prev[0])/6);
      for(let j=0;j<count;j++) sections.push(prev.map((v,k)=>v+(next[k]-v)*j/count));
    }
    sections.push(deck.at(-1));
    const bed = sections.map(([x,rail,edge,base,z])=>
      [x,rail,edge,base,z,contact(x,rail-24),contact(x,Math.min(h,base))]);
    loft(bed,(x,rail,edge,base,z,back,below)=>{
      let vault=base;
      for (const [a,b,top] of arches) if (a<x && x<b) {
        const r=(b-a)/2;
        vault = top+r*(1-Math.sqrt(1-((x-a)/r-1)**2));
      }
      vault=Math.max(edge+1,vault);
      return [point(x,rail-24,back),point(x,rail,z+.16),
        point(x,edge,z),point(x,vault,z+.025),point(x,Math.min(base,vault+22),z+.55),
        point(x,base,below)];
    });
    // Longitudinal carriage sections model the roof roll, window band,
    // shoulder and underframe. The rounded cab projects ahead of its sides.
    // A collar of adjacent terrain continues behind the silhouette. Draw it
    // before the surface of the cab, including when looking back at its nose.
    const contour=cars.map(([x,top,,z])=>[x,top,z+.13])
      .concat(cars.map(([x,,bottom,z])=>[x,bottom,z+.04]).reverse());
    const rim=[];
    contour.forEach(([x,y,z],i)=>{
      const previous=contour[(i+contour.length-1)%contour.length];
      const next=contour[(i+1)%contour.length];
      const left=Math.atan2(y-previous[1],x-previous[0]);
      const right=Math.atan2(next[1]-y,next[0]-x);
      const dx=(Math.sin(left)+Math.sin(right))*.5;
      const dy=-(Math.cos(left)+Math.cos(right))*.5;
      rim.push([x,y,z,dx,dy]);
    });
    const join=[];
    rim.forEach((p,i)=>{
      const q=rim[(i+1)%rim.length];
      const count=Math.ceil(Math.hypot(q[0]-p[0],q[1]-p[1])/5);
      for (let k=0;k<count;k++) {
        const [x,y,,dx,dy]=p.map((n,j)=>n+(q[j]-n)*k/count);
        const z=count/((count-k)/p[2]+k/q[2]);
        const d=7+15*Math.max(0,dx);
        const X=x+d*dx, Y=y+d*dy;
        join.push([x,y,z,X,Y,contact(X,Y)]);
      }
    });
    join.push(join[0]);
    loft(join,(x,y,z,X,Y,back)=>[point(X,Y,back), point(x,y,z)]);
    loft(cars,(x,top,bottom,z)=>{
      const on = (t,offset,light=0)=>{
        const y=top+(bottom-top)*t;
        return point(x,y,z+offset,x,y,light);
      };
      return [on(0,.13),on(.04,.07),on(.12,0),on(.22,-.03,.65),
        on(.405,-.06,1),on(.505,-.068,.06),on(.725,-.055),on(.86,0),on(1,.04)];
    });
    // Near grass, wildflowers and the last few metres of the track.
    const verge=[];
    for (let i=1;i<meadow.length;i++) {
      const [a,b]=meadow[i-1], [c,d]=meadow[i];
      const count=Math.ceil((c-a)/7);
      for (let k=i===1?0:1;k<=count;k++) {
        const x=a+(c-a)*k/count, y=Math.min(h,b+(d-b)*k/count);
        verge.push([x,y,contact(x,y-35)]);
      }
    }
    loft(verge,(x,y,back)=>{
      const d=1.33+.09*Math.sin(x*.015);
      const t=Math.min(1,(h-y)/68);
      return [point(x,y-35,back),point(x,y,back+(d-back)*t),
        point(x,(y+h)/2,back+(1.07-back)*t),point(x,h,back+(.88-back)*t)];
    });
    return {vertices:new Float32Array(vertices), indices:new Uint16Array(indices)};
  }

  // Off-axis perspective keeps the portal in focus. Moving the eye to the
  // opposite side reveals the cab and flowers faster than distant scenery.
  const vertex = `
    attribute vec3 position;
    attribute vec3 material;
    uniform vec3 pose;
    varying vec4 paint;
    void main() {
      float z = position.z;
      vec2 eye = pose.xy * vec2(.021, .019);
      vec2 p = (position.xy + eye * (1.0 - z / 3.3)) * (1.0 + .046 * pose.z);
      gl_Position = vec4(2.0*p.x, -2.0*p.y, z-1.0, z);
      paint = vec4(material.xy*z, z, material.z);
    }`;
  const fragment = `
    precision highp float;
    varying vec4 paint;
    uniform sampler2D illustration;
    uniform vec3 pose;
    uniform vec4 lens;
    uniform float pulse;

    float stars(vec2 p) {
      vec2 cell = floor(p);
      float seed = fract(52.982 * fract(dot(cell,vec2(.06711,.00583))));
      vec2 delta = fract(p) - vec2(.25+.5*seed, .3+.4*fract(seed*30.0));
      return smoothstep(.78,1.,seed) * (1.-smoothstep(.012,.13,length(delta)));
    }
    void main() {
      vec2 uv = paint.xy / paint.z;
      vec3 c = texture2D(illustration, uv).rgb;
      if (paint.w < -.05) {
        vec2 p = (uv - lens.xy) / lens.zw;
        float r = length(p);
        float wave = sin(3.14159*pulse);
        float front = 1.0 - smoothstep(0.,.07,abs(r - .15 - pulse*.93));
        float edge = 1.0 - smoothstep(.0,.085,abs(r-.965));
        float facing = max(0.,dot(p,pose.xy));
        vec2 field = p*(1.0-.36*wave);
        float glint = stars(field*14.+pose.xy*1.7) + .48*stars(field*26.+pose.xy*.6);
        c += vec3(.15,.72,1.) * (-paint.w) *
          (edge*(.21*pose.z+.6*facing) + .48*wave*front +
           glint*.67*pose.z*(1.0-smoothstep(.8,.96,r)));
      } else if (paint.w > .0) {
        // Reflected daylight travels across the curved windshield.
        float glint = 1.0-smoothstep(.0,.029,abs(uv.x+uv.y*.17-.935-pose.x*.059));
        c += vec3(.13,.18,.22) * paint.w * glint * pose.z;
      }
      gl_FragColor = vec4(c,1.);
    }`;

  function renderer(canvas, image, view) {
    const gl = canvas.getContext("webgl", {alpha:false, depth:false, antialias:false,
      stencil:false, powerPreference:"low-power"});
    if (!gl) return null;
    const program = gl.createProgram();
    const shaders=[];
    for (const [type,src] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]) {
      const shader=gl.createShader(type);
      gl.shaderSource(shader,src);
      gl.compileShader(shader);
      gl.attachShader(program,shader);
      shaders.push(shader);
    }
    gl.linkProgram(program);
    for (const shader of shaders) gl.deleteShader(shader);
    if (!gl.getProgramParameter(program,gl.LINK_STATUS)) {
      gl.deleteProgram(program);
      return null;
    }
    gl.useProgram(program);
    const {w,h,gate:[cx,cy,rx,ry]}=view;
    const {vertices,indices}=build(view);
    const buffers=[];
    for (const [target,data] of [[gl.ARRAY_BUFFER,vertices],[gl.ELEMENT_ARRAY_BUFFER,indices]]) {
      const buffer=gl.createBuffer();
      buffers.push(buffer);
      gl.bindBuffer(target,buffer);
      gl.bufferData(target,data,gl.STATIC_DRAW);
    }
    for (const [name,offset] of [["position",0],["material",12]]) {
      const loc=gl.getAttribLocation(program,name);
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc,3,gl.FLOAT,false,24,offset);
    }
    const texture=gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D,texture);
    for (const axis of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])
      gl.texParameteri(gl.TEXTURE_2D,axis,gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGB,gl.RGB,gl.UNSIGNED_BYTE,image);
    const pose=gl.getUniformLocation(program,"pose");
    const pulse=gl.getUniformLocation(program,"pulse");
    gl.uniform4f(gl.getUniformLocation(program,"lens"),cx/w,cy/h,rx/w,ry/h);
    if (gl.getError() !== gl.NO_ERROR) {
      gl.deleteTexture(texture);
      for (const buffer of buffers) gl.deleteBuffer(buffer);
      gl.deleteProgram(program);
      return null;
    }
    return {
      draw(x,y,focus,t) {
        gl.uniform3f(pose,x,y,focus);
        gl.uniform1f(pulse,t);
        // Nested surfaces are emitted from back to front. No per-pixel depth
        // or multisample buffers are needed for this bounded camera travel.
        gl.drawElements(gl.TRIANGLES,indices.length,gl.UNSIGNED_SHORT,0);
      },
      dispose() {
        gl.deleteTexture(texture);
        for (const b of buffers) gl.deleteBuffer(b);
        gl.deleteProgram(program);
        canvas.width=canvas.height=1;
      }
    };
  }

  // Devices without WebGL can still view the same scene. The scan converter
  // draws the same indexed surfaces with a smaller pixel budget. Camera motion
  // parallel to the sensor preserves affine texture gradients within each face.
  function software(canvas, image, view) {
    const {w,h} = view;
    const max = Math.sqrt(850000/(canvas.width*canvas.height));
    if (max < 1) {
      canvas.width = Math.round(canvas.width*max);
      canvas.height = Math.round(canvas.height*max);
    }
    const ctx = canvas.getContext("2d",{alpha:false,willReadFrequently:true});
    if (!ctx) return null;
    const W=canvas.width, H=canvas.height;
    ctx.drawImage(image,0,0,W,H);
    const src=new Uint32Array(ctx.getImageData(0,0,W,H).data.buffer);
    const pixels=ctx.createImageData(W,H), dest=new Uint32Array(pixels.data.buffer);
    const {vertices,indices}=build(view);
    const points=new Float32Array(vertices.length/6*4);
    const clamp=(n,max)=>Math.max(0,Math.min(max,n));
    function triangle(a,b,c) {
      const p=points;
      if (p[a+1]>p[b+1]) { const temp=a; a=b; b=temp; }
      if (p[b+1]>p[c+1]) { const temp=b; b=c; c=temp; }
      if (p[a+1]>p[b+1]) { const temp=a; a=b; b=temp; }
      const ax=p[a], ay=p[a+1];
      const bx=p[b]-ax, by=p[b+1]-ay, cx=p[c]-ax, cy=p[c+1]-ay;
      const det=bx*cy-cx*by;
      if (Math.abs(det)<.0001) return;
      const y0=Math.max(0,Math.ceil(ay)), y1=Math.min(H,Math.ceil(p[c+1]));
      const bu=p[b+2]-p[a+2], cu=p[c+2]-p[a+2], bv=p[b+3]-p[a+3], cv=p[c+3]-p[a+3];
      const ux=(bu*cy-cu*by)/det, uy=(cu*bx-bu*cx)/det;
      const vx=(bv*cy-cv*by)/det, vy=(cv*bx-bv*cx)/det;
      for (let y=y0;y<y1;y++) {
        const dy=y-ay, l=ax+cx*dy/cy;
        const r=dy<by ? ax+bx*dy/by : p[b]+(cx-bx)*(dy-by)/(cy-by);
        const start=Math.max(0,Math.ceil(Math.min(l,r))), end=Math.min(W,Math.ceil(Math.max(l,r)));
        let u=p[a+2]+ux*(start-ax)+uy*dy, v=p[a+3]+vx*(start-ax)+vy*dy;
        let offset=y*W+start;
        for (let i=start;i<end;i++,u+=ux,v+=vx)
          dest[offset++]=src[clamp(v|0,H-1)*W+clamp(u|0,W-1)];
      }
    }
    return {
      draw(x,y,focus,t) {
        const scale=1+.046*focus;
        for (let k=0,j=0;k<vertices.length;k+=6,j+=4) {
          const z=vertices[k+2], offset=1-z/3.3;
          points[j]=W*(.5+scale*(vertices[k]+.021*x*offset)/z)-.5;
          points[j+1]=H*(.5+scale*(vertices[k+1]+.019*y*offset)/z)-.5;
          points[j+2]=W*vertices[k+3];
          points[j+3]=H*vertices[k+4];
        }
        for(let i=0;i<indices.length;i+=3) triangle(indices[i]*4,indices[i+1]*4,indices[i+2]*4);
        ctx.putImageData(pixels,0,0);
        if (t < 1) {
          const [gx,gy,rx,ry]=view.gate;
          ctx.beginPath();
          ctx.ellipse(gx*W/w,gy*H/h,rx*W/w*(.1+t),ry*H/h*(.1+t),0,Math.PI, tau);
          ctx.strokeStyle="rgba(150,244,255,"+Math.sin(t*Math.PI)*.54+")";
          ctx.stroke();
        }
      },
      dispose() { canvas.width=canvas.height=1; }
    };
  }

  function mount(hero) {
    const art=hero.querySelector(".journey"), image=art.querySelector("img");
    const tall=matchMedia(art.querySelector("source").media);
    const quiet=matchMedia("(prefers-reduced-motion: reduce), (forced-colors: active)");
    let frame=0, last=0, pulse=-Infinity, tx=0, ty=0, x=0, y=0, focus=0;
    let release;
    let canvas, scene, active=false, visible=true, failed=false;
    function reset() {
      cancelAnimationFrame(frame);
      clearTimeout(release);
      art.style.removeProperty("--cab-pose");
      canvas?.remove();
      scene?.dispose();
      frame=last=tx=ty=focus=x=y=0;
      pulse=-Infinity;
      active=failed=false;
      canvas=scene=null;
    }
    function prepare(view) {
      if (!image.complete || image.naturalWidth!==view.w || !art.clientWidth) return;
      const factor=Math.min(1,art.clientWidth/view.w*Math.min(devicePixelRatio,2));
      const make=()=>{
        const surface=document.createElement("canvas");
        surface.width=Math.round(view.w*factor);
        surface.height=Math.round(view.h*factor);
        return surface;
      };
      try {
        canvas=make();
        scene=renderer(canvas,image,view);
        if (!scene) {
          canvas=make();
          scene=software(canvas,image,view);
        }
        if (!scene) { failed=true; return; }
        canvas.addEventListener("webglcontextlost",event=>{
          if (event.target===canvas) reset();
        },{once:true});
      } catch {
        // A lost GPU or a non-origin-clean local file leaves the poster intact.
        reset();
        failed=true;
      }
    }
    function draw(now) {
      frame=0;
      if (failed || !visible || quiet.matches || document.hidden) return;
      if (!scene && !active && pulse===-Infinity) return;
      if (!scene) prepare(tall.matches ? phone : desktop);
      if (!scene) return;
      const dt=last ? Math.min(now-last,72) : 17;
      last=now;
      const t=Math.min(1,Math.max(0,(now-pulse)/720));
      const wave=Math.sin(Math.PI*t);
      const k=1-Math.exp(-dt/60);
      x+=(tx-x)*k;
      y+=(ty-y)*k;
      focus+=(Number(active)-focus)*k;
      if (!active && focus<.003 && t===1) {
        last=0;
        x=y=focus=0;
        art.style.removeProperty("--cab-pose");
        canvas.remove();
        // Reuse the context on a quick re-entry, then release the backing
        // buffers even if the top of the page stays visible.
        release=setTimeout(reset,8000);
        return;
      }
      const f=Math.max(wave,focus);
      scene.draw(x*f,y*f,f,t);
      // Project the vector badge at the depth of the cab's curved front.
      const parallax = f * (1 / (tall.matches ? 1.10 : 1.12) - 1 / 3.3);
      art.style.setProperty("--cab-pose",
        `scale(${1 + .046*f}) translate(${2.1*x*parallax}%, ${1.9*y*parallax}%)`);
      if (!canvas.isConnected) art.append(canvas);
      if (t<1 || Math.abs(tx-x)+Math.abs(ty-y)+Math.abs(Number(active)-focus)>.002)
        frame=requestAnimationFrame(draw);
      else last=0;
    }
    function wake() {
      clearTimeout(release);
      if (!frame && !failed) frame=requestAnimationFrame(draw);
    }
    function leave() {
      if (!active) return;
      active=false;
      wake();
    }
    function point(event) {
      if (!visible || quiet.matches || event.isPrimary===false || failed) return;
      const tap=event.type==="click";
      if (!tap && event.pointerType==="touch") return;
      if (tap && (event.target.closest("a,button,summary") || event.detail===0)) return;
      const box=hero.getBoundingClientRect();
      if (!box.width || !box.height) return;
      const axis=n=>Math.min(1,Math.max(-1,n*2-1));
      tx=axis((event.clientX-box.left)/box.width);
      ty=axis((event.clientY-box.top)/box.height);
      if (tap) pulse=performance.now();
      else active=true;
      wake();
    }
    hero.addEventListener("pointermove",point,{passive:true});
    hero.addEventListener("pointerleave",leave);
    hero.addEventListener("pointercancel",leave);
    hero.addEventListener("click",point);
    quiet.addEventListener("change",reset);
    tall.addEventListener("change",reset);
    image.addEventListener("load",()=>{
      if (active && !scene) wake();
      else reset();
    });
    document.addEventListener("visibilitychange",reset);
    window.addEventListener("blur",leave);
    if ("IntersectionObserver" in window)
      new IntersectionObserver(([entry])=>{
        visible=entry.isIntersecting;
        if (!visible) reset();
      }).observe(hero);
  }
  if (typeof document==="undefined") return {desktop,phone,build,mount,software};
  const hero=document.querySelector(".hero");
  if (hero) mount(hero);
})();
