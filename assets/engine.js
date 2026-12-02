/* Shared synthetic-transaction engine and stand-in Jev. Swap jevReading() for the real Jev call in production. */
let R=Math.random;const rnd=()=>R();
function seeded(s){return()=>{s|=0;s=s+0x6D2B79F5|0;let t=Math.imul(s^s>>>15,1|s);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296}}
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x)),sig=x=>1/(1+Math.exp(-x));
function gauss(){return Math.sqrt(-2*Math.log(1-rnd()))*Math.cos(6.2832*rnd())}
function poisson(l){let L=Math.exp(-l),k=0,p=1;do{k++;p*=rnd()}while(p>L);return k-1}
function argmax(p){let b=0;for(let i=1;i<p.length;i++)if(p[i]>p[b])b=i;return b}
function norm(a){const s=a.reduce((x,y)=>x+y,0);return a.map(v=>v/s)}
function confOf(p){const n=p.length;return clamp((p[argmax(p)]-1/n)/(1-1/n),0,1)}
const inr=n=>'₹'+Math.round(n).toLocaleString('en-IN');
const MED=2500,MAD=1200,H0=8,H1=21;
const KINDS=[['UPI payment',.46,6.2,.9],['Card purchase',.22,6.6,1],['Bill payment',.1,7.2,.6],['NEFT transfer',.1,8.6,1.1],['Salary credit',.04,10.8,.3],['Cash withdrawal',.08,7.9,.5]];
const PAYEES=['Grocery store','Fuel station','Electricity board','Restaurant','Online retailer','Mobile recharge','Landlord','Insurance premium'];
let seq=48200;
function makeTx(kind){
  kind=kind||'normal';
  if(kind!=='normal'){
    let amt,h,np=true,geo=false,k='UPI payment',who='New payee';
    if(kind==='testing'){amt=Math.ceil(rnd()*9);h=Math.floor(rnd()*24)}
    else if(kind==='takeover'){amt=Math.round((20000+rnd()*60000)/100)*100;h=Math.floor(1+rnd()*4);geo=rnd()<.8;k='NEFT transfer'}
    else{amt=Math.round((9000+rnd()*900)/10)*10;h=Math.floor(rnd()*24)}
    if(rnd()<.14){h=Math.floor(10+rnd()*9);geo=false;if(kind==='takeover')amt=Math.round((3000+rnd()*6000)/100)*100}  // stealthy attackers who copy normal behaviour
    return{id:'TX-'+(++seq),t:new Date(),k,amt,h,np,geo,cr:false,fraud:true,who}}
  let r=rnd(),k=KINDS[0];for(const x of KINDS){if(r<x[1]){k=x;break}r-=x[1]}
  const fraud=rnd()<.018,credit=k[0]==='Salary credit';
  let amt=Math.round(Math.exp(k[2]+k[3]*gauss())/10)*10;if(fraud)amt=Math.round(Math.exp(9.9+.9*gauss())/100)*100;amt=clamp(amt,10,500000);
  const now=new Date(),h=fraud&&rnd()<.6?Math.floor(rnd()*5):now.getHours();
  const np=!credit&&(rnd()<(fraud?.65:.07)),geo=rnd()<(fraud?.4:.02);
  return{id:'TX-'+(++seq),t:now,k:k[0],amt,h,np,geo,cr:credit,fraud,who:credit?'Employer':(np?'New payee':PAYEES[Math.floor(rnd()*PAYEES.length)])}}
function risk(a){const z=a.cr?0:Math.abs(a.amt-MED)/(1.4826*MAD),off=a.h<H0||a.h>H1;
  return{z,off,s:clamp(.55*clamp(z/8,0,1)+.2*(off?1:0)+.15*(a.np?1:0)+.1*(a.geo?1:0),0,1)}}
function jevReading(a){const R_=risk(a),raw=3*clamp(R_.z/8,0,1)+1.4*(R_.off?1:0)+1.2*(a.np?1:0)+.8*(a.geo?1:0),p=clamp(sig(-2.6+1.15*raw+.45*gauss()),.01,.99);
  let w=[Math.pow(1-p,1.5),1.8*p*(1-p),Math.pow(p,1.5),.04+(a.cr?0:.02)];
  w=norm(w.map(v=>v*(.85+.3*rnd())));const sh=.55+.25*rnd();w=norm(w.map(v=>Math.pow(v,1/(1+.5*(1-sh)))));
  return{w,s:R_.s}}
function decideW(rd,th){const ch=argmax(rd.w),c=confOf(rd.w),hi=rd.s>=th.an;let o;
  if(ch===3||c<th.cf)o='review';else if(ch===2)o=(hi&&c>=th.ca)?'block':'investigate';else if(ch===0)o=(!hi&&c>=th.ca)?'approve':'investigate';else o='investigate';
  return{o,c}}
function jev(a){const rd=jevReading(a),d=decideW(rd,CFG.th);return{o:d.o,c:d.c}}
const OUT=['approve','investigate','review','block'],NAME={approve:'Approved',investigate:'Investigated',review:'Sent to a person',block:'Blocked'},SH={approve:'#d4d4d8',investigate:'#a1a1aa',review:'#52525b',block:'#09090b'};
