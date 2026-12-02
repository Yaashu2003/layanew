"""Packet journey canvas, styled like decision-stream-simulator.html.

Source -> Gate -> Laya -> Approve / Review / Block, with a live decision feed on the right.
One JS clock drives everything. Colour = meaning (green approve, amber review, red block, blue Laya,
grey neutral). Halo size = confidence. Dashed amber packet = Laya did not answer.
Follows the light/dark theme and prefers-reduced-motion.
"""
import json
import common as U

_CSS = """
body{padding:2px}
.bar{display:flex;gap:8px;align-items:center;margin:0 0 8px;flex-wrap:wrap}
.grid{display:grid;grid-template-columns:minmax(0,1fr) 270px;gap:12px}
@media (max-width:760px){.grid{grid-template-columns:minmax(0,1fr)}.side{display:none}}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;min-width:0}
.stage{background:var(--canvas);overflow:hidden}
canvas{display:block;width:100%}
.side{padding:12px;overflow:hidden}
h2{font-size:12px;margin:0 0 8px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:var(--mute)}
.feed{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}
.feed li{display:grid;grid-template-columns:64px minmax(0,1fr);gap:1px 8px;font-size:12.5px;border-top:1px solid var(--line);padding-top:6px;--c:var(--mute)}
.feed li:first-child{border-top:0;padding-top:0}
.feed .o{font-weight:600;color:var(--c);grid-row:span 2}
.feed .o::before{content:"";display:inline-block;width:8px;height:8px;border-radius:2px;background:var(--c);margin-right:6px}
.feed .m{color:var(--mute);font-size:11.5px;font-family:var(--mono)}
.feed .x{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.feed [data-o=a]{--c:var(--good)}.feed [data-o=r]{--c:var(--warn)}.feed [data-o=b]{--c:var(--crit)}
.empty{color:var(--mute);font-size:12.5px}
"""

_BODY = """
<div class="bar">
 <button class="btn" id="pp" aria-label="Play or pause">Pause</button>
 <button class="btn" id="rs" aria-label="Restart">Restart</button>
 <select class="btn" id="sp" aria-label="Playback speed"><option value="0.5">0.5×</option><option value="1" selected>1×</option><option value="2">2×</option><option value="4">4×</option></select>
 <span class="sp"></span><span class="clk" id="tm">0.0 s</span>
</div>
<div class="grid">
 <div class="card stage"><canvas id="cv" role="img" aria-label="Animated stream: event packets travel from a source through a gate into Laya, which sends each one to approve, review or block."></canvas></div>
 <aside class="card side"><h2>Decision feed</h2><ol class="feed" id="feed"><li class="empty">Waiting for the first decision…</li></ol></aside>
</div>
"""

_JS = r"""
const EV=__EV__,BL=__BL__,DUR=__DUR__,CH=__H__;
const NM={a:'approve',r:'review',b:'block'},LB={a:'Approve',r:'Review',b:'Block'};
const css={};function readCss(){const cs=getComputedStyle(document.documentElement);['panel','canvas','ink','mute','line','jev','good','warn','crit'].forEach(k=>css[k]=cs.getPropertyValue('--'+k).trim())}
readCss();matchMedia('(prefers-color-scheme: dark)').addEventListener('change',readCss);
const OC=o=>o==='a'?css.good:o==='b'?css.crit:css.warn;
const IC={check:new Path2D('M5 12.5l4.5 4.5L19 7.5'),shield:new Path2D('M12 3l7 2.5v6c0 4.5-3 7.8-7 9.5-4-1.7-7-5-7-9.5v-6z M9 9.5l6 6M15 9.5l-6 6'),
 person:new Path2D('M10 4.8a3.2 3.2 0 1 0 0 6.4a3.2 3.2 0 1 0 0-6.4z M3.5 20c.8-4 3.2-6 6.5-6s5.7 2 6.5 6 M17 12.5a3 3 0 1 0 0 6a3 3 0 1 0 0-6z M19.2 18.7l2.3 2.3'),
 bolt:new Path2D('M13 2L5 13.5h5.5L9.5 22 19 9.5h-5.8z'),db:new Path2D('M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6 M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3'),
 funnel:new Path2D('M3 4h18l-7 8.5V20l-4-2v-5.5z')};
const reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
const cv=document.getElementById('cv'),ctx=cv.getContext('2d'),feed=document.getElementById('feed');
const DPR=Math.min(2,window.devicePixelRatio||1);
let W=0,H=CH,T=0,playing=!reduce,last=performance.now(),speed=1,feedSig='';
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v)),ease=t=>reduce?clamp(t,0,1):(t=clamp(t,0,1),t*t*(3-2*t));
function size(){W=Math.max(300,cv.parentElement.clientWidth);cv.width=Math.round(W*DPR);cv.height=Math.round(H*DPR);cv.style.height=H+'px'}
size();new ResizeObserver(size).observe(cv.parentElement);
function icon(p,x,y,sz,col,fill){ctx.save();ctx.translate(x-sz/2,y-sz/2);const s=sz/24;ctx.scale(s,s);ctx.lineWidth=1.8;ctx.lineJoin='round';ctx.lineCap='round';ctx.strokeStyle=col;if(fill){ctx.fillStyle=col;ctx.fill(p)}else ctx.stroke(p);ctx.restore()}
function txt(s,x,y,font,col,al){ctx.font=font;ctx.fillStyle=col;ctx.textAlign=al||'center';ctx.textBaseline='alphabetic';ctx.fillText(s,x,y)}
function rr(x,y,w,h,r){ctx.beginPath();ctx.moveTo(x+r,y);ctx.arcTo(x+w,y,x+w,y+h,r);ctx.arcTo(x+w,y+h,x,y+h,r);ctx.arcTo(x,y+h,x,y,r);ctx.arcTo(x,y,x+w,y,r);ctx.closePath()}
function along(p,u){u=clamp(u,0,1);let tot=0;const sg=[];for(let i=1;i<p.length;i++){const d=Math.hypot(p[i].x-p[i-1].x,p[i].y-p[i-1].y);sg.push(d);tot+=d}
 let d2=u*tot;for(let i=0;i<sg.length;i++){if(d2<=sg[i]||i===sg.length-1){const f=sg[i]?d2/sg[i]:0;return{x:p[i].x+(p[i+1].x-p[i].x)*f,y:p[i].y+(p[i+1].y-p[i].y)*f}}d2-=sg[i]}return p[p.length-1]}
function line(p,col,w,dash){ctx.save();ctx.strokeStyle=col;ctx.lineWidth=w;ctx.setLineDash(dash||[]);ctx.beginPath();ctx.moveTo(p[0].x,p[0].y);for(let i=1;i<p.length;i++)ctx.lineTo(p[i].x,p[i].y);ctx.stroke();ctx.restore()}
function packet(x,y,s,col,halo,dash,alpha){ctx.save();const al=alpha==null?1:alpha;
 if(halo){ctx.globalAlpha=.2*al;ctx.fillStyle=col;ctx.beginPath();ctx.arc(x,y,halo,0,6.3);ctx.fill()}
 ctx.globalAlpha=al;rr(x-11*s,y-7.5*s,22*s,15*s,3.5*s);ctx.fillStyle=css.panel;ctx.fill();ctx.lineWidth=1.6;ctx.strokeStyle=col;ctx.setLineDash(dash?[3,2]:[]);ctx.stroke();
 ctx.setLineDash([]);ctx.lineWidth=1.2;ctx.beginPath();ctx.moveTo(x-6*s,y-2*s);ctx.lineTo(x+6*s,y-2*s);ctx.moveTo(x-6*s,y+2.5*s);ctx.lineTo(x+2*s,y+2.5*s);ctx.stroke();ctx.restore()}
const proc=e=>Math.max(.3,e.ms/1000*4),tDec=e=>e.t+1.5+proc(e),tEnd=e=>tDec(e)+.9;

function draw(){
  const ff=getComputedStyle(document.body).fontFamily,mono=getComputedStyle(document.documentElement).getPropertyValue('--mono');
  ctx.setTransform(DPR,0,0,DPR,0,0);ctx.fillStyle=css.canvas;ctx.fillRect(0,0,W,H);
  ctx.fillStyle=css.line;ctx.globalAlpha=.55;for(let gx=14;gx<W;gx+=24)for(let gy=14;gy<H;gy+=24)ctx.fillRect(gx,gy,1.4,1.4);ctx.globalAlpha=1;
  const fs=W<560?11:12.5,s=W<560?.85:1;
  const src={x:Math.max(34,W*.075),y:H*.5},gate={x:W*.27,y:H*.5},core={x:W*.5,y:H*.5,r:clamp(Math.min(W,H)*.11,26,44)};
  const bw=clamp(W*.21,98,150),bh=clamp(H*.2,54,74),bx=W-bw-12,by=[H*.2,H*.5,H*.8],midX=(core.x+core.r+bx)/2,coreL={x:core.x-core.r-4,y:core.y},keys=['a','r','b'];
  const leg=k=>[{x:core.x+core.r,y:core.y},{x:midX,y:core.y},{x:midX,y:by[k]},{x:bx+16,y:by[k]}];
  line([src,gate,coreL],css.line,1.6,[5,5]);for(let k=0;k<3;k++)line(leg(k),css.line,1.6);
  icon(IC.db,src.x,src.y,40*s,css.mute);txt('Source',src.x,src.y+34*s,'600 '+fs+'px '+ff,css.ink);
  /* packets */
  const P=[];let thinking=0,silent=false,waiting=0,ap=0,rv=0,bl=0,lastDec=null;
  for(const e of EV){
    if(T>=tEnd(e)){if(e.o==='a')ap++;else if(e.o==='r')rv++;else bl++}
    if(T>=tDec(e)&&(!lastDec||tDec(e)>=tDec(lastDec)))lastDec=e;
    const a=T-e.t;if(a<0||a>tEnd(e)-e.t+.6)continue;
    let pos,col=css.mute,halo=0,dash=false,al=1;
    if(a<.7)pos=along([src,gate],ease(a/.7));
    else if(a<1.5){const u=(a-.7)/.8;pos=u<.15?{x:gate.x,y:gate.y+((e.i%3)-1)*11*s}:along([gate,coreL],ease((u-.15)/.85));if(u<.15)waiting++}
    else if(a<tDec(e)-e.t){const ang=a*2.4+e.i*1.7,r0=core.r+11*s;pos={x:core.x+Math.cos(ang)*r0,y:core.y+Math.sin(ang)*r0};thinking++;
      if(e.x){dash=true;silent=true;col=css.warn}else{col=css.jev;halo=7+e.c*11}}
    else{const u=(a-(tDec(e)-e.t))/.9,k=keys.indexOf(e.o);pos=along(leg(k),ease(u));col=e.x?css.warn:OC(e.o);dash=!!e.x;halo=e.x?0:7+e.c*11;
      if(u>=1&&e.o==='a')al=clamp(1-(a-(tEnd(e)-e.t))/.6,0,1)}
    P.push([pos,col,halo,dash,al]);
  }
  /* Laya core */
  if(thinking&&!silent&&!reduce){const ph=(T*1.6)%1;ctx.save();ctx.globalAlpha=.4*(1-ph);ctx.strokeStyle=css.jev;ctx.lineWidth=2;ctx.beginPath();ctx.arc(core.x,core.y,core.r+ph*16,0,6.3);ctx.stroke();ctx.restore()}
  const cc=silent?css.warn:css.jev;
  ctx.save();ctx.fillStyle=cc;ctx.globalAlpha=.12;ctx.beginPath();ctx.arc(core.x,core.y,core.r,0,6.3);ctx.fill();ctx.globalAlpha=1;ctx.strokeStyle=cc;ctx.lineWidth=2;ctx.setLineDash(silent?[5,4]:[]);ctx.beginPath();ctx.arc(core.x,core.y,core.r,0,6.3);ctx.stroke();ctx.restore();
  icon(IC.bolt,core.x,core.y,core.r*.9,cc,true);
  txt('Laya',core.x,core.y+core.r+18*s,'600 '+(fs+1)+'px '+ff,css.ink);
  txt(silent?'no response':(lastDec&&!lastDec.x?Math.round(lastDec.ms)+' ms':'ready'),core.x,core.y+core.r+33*s,'500 '+(fs-1)+'px '+mono,silent?css.warn:css.mute);
  /* gate */
  icon(IC.funnel,gate.x,gate.y,34*s,css.mute);txt('Gate',gate.x,gate.y+34*s,'600 '+fs+'px '+ff,css.ink);
  if(waiting)txt(waiting+' waiting',gate.x,gate.y+48*s,'400 '+(fs-1)+'px '+ff,css.mute);
  /* bins */
  const cnt=[ap,rv,bl],ico=[IC.check,IC.person,IC.shield],lab=['Approve','Review','Block'],back=BL[Math.min(BL.length-1,Math.floor(T))]||0;
  for(let k=0;k<3;k++){const col2=OC(keys[k]),y0=by[k]-bh/2;
    ctx.save();rr(bx,y0,bw,bh,9);ctx.globalAlpha=.1;ctx.fillStyle=col2;ctx.fill();ctx.globalAlpha=1;ctx.lineWidth=1.5;ctx.strokeStyle=col2;ctx.stroke();ctx.restore();
    icon(ico[k],bx+24,by[k]-(k===1?8:0),24*s+2,col2);
    txt(lab[k],bx+42,by[k]-4,'600 '+fs+'px '+ff,css.ink,'left');txt(String(cnt[k]),bx+42,by[k]+16,'500 '+(fs+4)+'px '+mono,col2,'left');
    if(k===1){const nn=Math.min(12,Math.max(0,back)),tw=(bw-20)/12;for(let q=0;q<12;q++){ctx.globalAlpha=q<nn?1:.18;ctx.fillStyle=col2;ctx.fillRect(bx+10+q*tw,y0+bh-9,tw-2,4)}ctx.globalAlpha=1;
      txt('backlog '+back,bx+bw-8,by[k]+16,'400 '+(fs-1)+'px '+ff,css.mute,'right')}}
  for(const q of P)packet(q[0].x,q[0].y,s,q[1],q[2],q[3],q[4]);
  /* feed (only touched when it changes) */
  const done=EV.filter(e=>T>=tDec(e)).sort((a,b)=>tDec(b)-tDec(a)).slice(0,7),sig=done.map(e=>e.i).join(',');
  if(sig!==feedSig){feedSig=sig;feed.innerHTML='';
    if(!done.length){const li=document.createElement('li');li.className='empty';li.textContent='Waiting for the first decision…';feed.appendChild(li)}
    for(const e of done){const li=document.createElement('li');li.dataset.o=e.o;
      const o=document.createElement('span');o.className='o';o.textContent=LB[e.o];const x=document.createElement('span');x.className='x';x.textContent=e.text||'';x.title=e.text||'';
      const m=document.createElement('span');m.className='m';m.textContent=e.x?'no answer · timed out':'conf '+e.c.toFixed(2)+' · '+e.ms+' ms';li.append(o,x,m);feed.appendChild(li)}}
  document.getElementById('tm').textContent='t '+T.toFixed(1)+' s of '+DUR+' s';
}
function frame(now){const dt=Math.min(.1,(now-last)/1000);last=now;if(playing){T+=dt*speed;if(T>DUR+4)T=0}draw();requestAnimationFrame(frame)}
const pp=document.getElementById('pp');pp.textContent=playing?'Pause':'Play';
pp.onclick=()=>{playing=!playing;pp.textContent=playing?'Pause':'Play'};
document.getElementById('rs').onclick=()=>{T=0;feedSig=''};
document.getElementById('sp').onchange=e=>{speed=+e.target.value};
if(document.fonts&&document.fonts.ready)document.fonts.ready.then(draw);
requestAnimationFrame(frame);
"""


def html(events, backlog, duration, timeout=False, height=340):
    """Same signature as before. Embed with components.html(..., height=height + 90)."""
    ev = [dict(i=i, t=e["sim_t"], o=e["outcome"][0], c=e["dec_conf"], ms=round(float(e["ms"])), x=int(bool(e["timed_out"])),
               text=str(e.get("text", ""))[:90]) for i, e in enumerate(events)]
    js = (_JS.replace("__EV__", U._json(ev)).replace("__BL__", U._json(backlog))
          .replace("__DUR__", str(duration)).replace("__H__", str(height)))
    return U._page(_BODY, _CSS, js, U._theme())
