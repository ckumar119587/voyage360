'use strict';
const SCENARIOS=[
 ['healthy','Healthy sync','All intended updates and the deletion are committed correctly.'],
 ['apply','Apply error despite successful ACK','The apply step writes the wrong G01 amount.'],
 ['late','Post-ACK drift','An unrelated G04 amount changes after ACK; a touched-key check misses it.'],
 ['missing','Missing touched record','G02 disappears despite a successful ACK.'],
 ['unexpected','Unexpected ship record','G07 appears outside the change batch. A full inventory sweep is needed.'],
 ['same','Shared business-rule error','Both sides agree on a negative settlement. Hash equality is not business correctness.'],
 ['lag','Replication still in flight','Target watermark is behind; defer the comparison until aligned.']
];
const TOUCHED=['G01','G02','G03'];
const ordinary=v=>JSON.parse(JSON.stringify(v));
function canonical(record){return JSON.stringify(Object.fromEntries(Object.entries(record).sort(([a],[b])=>a<b?-1:a>b?1:0)))}
async function makeHasher(){
 if(!globalThis.crypto?.subtle)throw Error('Web Crypto unavailable. Open in modern Edge/Chrome from a file or serve via localhost.');
 const enc=new TextEncoder(),key=await crypto.subtle.importKey('raw',enc.encode('VOYAGE360-synthetic-demo-key-not-for-production'),{name:'HMAC',hash:'SHA-256'},false,['sign']);
 return async record=>record===undefined?'—':Array.from(new Uint8Array(await crypto.subtle.sign('HMAC',key,enc.encode(canonical(record)))),x=>x.toString(16).padStart(2,'0')).join('');
}
function makeFixture(id){
 if(!SCENARIOS.some(x=>x[0]===id))throw Error('Unsupported scenario');
 const initial=Object.fromEntries(Array.from({length:6},(_,i)=>['G0'+(i+1),{amount_minor:(i+1)*1000,version:1,status:'READY'}]));
 const shore=ordinary(initial),ship=ordinary(initial);
 const batch=[{op:'upsert',key:'G01',record:{amount_minor:1250,version:2,status:'READY'}},{op:'upsert',key:'G02',record:{amount_minor:2200,version:2,status:'READY'}},{op:'delete',key:'G03'}];
 for(const event of batch){
  if(event.op==='delete'){delete shore[event.key];delete ship[event.key]}
  else {shore[event.key]=ordinary(event.record);ship[event.key]=ordinary(event.record)}
 }
 if(id==='apply')ship.G01.amount_minor=1200;
 if(id==='late')ship.G04.amount_minor=4100;
 if(id==='missing')delete ship.G02;
 if(id==='unexpected')ship.G07={amount_minor:7000,version:1,status:'READY'};
 if(id==='same')shore.G01.amount_minor=ship.G01.amount_minor=-100;
 if(id==='lag')ship.G01=ordinary(initial.G01);
 return {shore,ship,batch,aligned:id!=='lag'};
}
async function evaluate(id){
 const f=makeFixture(id),hash=await makeHasher();
 const keys=[...new Set([...Object.keys(f.shore),...Object.keys(f.ship),...TOUCHED])].sort();
 const rows=await Promise.all(keys.map(async key=>{const s=f.shore[key],t=f.ship[key],hs=await hash(s),ht=await hash(t);return {key,touched:TOUCHED.includes(key),s,t,hs,ht,issue:hs===ht?null:s===undefined?'Unexpected on ship':t===undefined?'Missing on ship':'Fingerprint mismatch'}}));
 const faults=rows.filter(r=>r.issue);
 return {...f,rows,touched:f.aligned?faults.filter(r=>r.touched):[],sweep:f.aligned?faults:[],domain:f.aligned?Object.keys(f.ship).filter(k=>f.ship[k].amount_minor<0):[]};
}
function transferModel(mb,kbps,budget){
 if(![mb,kbps,budget].every(x=>Number.isFinite(x)&&x>0))return null;
 const time=mb*8000/kbps,capacity=kbps*budget/8000;
 return {time,capacity,reduction:Math.max(0,1-capacity/mb)*100,within:time<=budget};
}
if(typeof module!=='undefined')module.exports={SCENARIOS,makeFixture,evaluate,transferModel};
if(typeof document!=='undefined'){
const $=id=>document.getElementById(id);
function show(tab){for(const t of ['a','b','c','d'])$(t).hidden=t!==tab;document.querySelectorAll('nav button').forEach(b=>b.setAttribute('aria-selected',String(b.dataset.tab===tab)))}
document.querySelectorAll('nav button').forEach(b=>b.addEventListener('click',()=>show(b.dataset.tab)));
function redrawA(){const m=transferModel(+$('mb').value,+$('kbps').value,+$('budget').value);$('rawtime').textContent=m?m.time.toLocaleString(undefined,{maximumFractionDigits:1})+' s':'—';$('cap').textContent=m?m.capacity.toFixed(2)+' MB':'—';$('required').textContent=m?m.reduction.toFixed(1)+'%':'—';$('budgetstatus').textContent=m?(m.within?'Within budget':'Exceeds budget'):'Invalid input';$('budgetstatus').className=m?(m.within?'good':'bad'):'warn'}
for(const id of ['mb','kbps','budget'])$(id).addEventListener('input',redrawA);redrawA();
for(const [id,name] of SCENARIOS){const o=document.createElement('option');o.value=id;o.textContent=name;$('scenario').append(o)}
function metric(label,title,note,kind){const d=document.createElement('div');d.className='metric';const a=document.createElement('span');a.textContent=label;const b=document.createElement('strong');b.className=kind;b.textContent=title;const c=document.createElement('span');c.className='muted';c.textContent=note;d.append(a,b,c);return d}
function result(label,items,aligned,note){return metric(label,!aligned?'PENDING':items.length?items.length+' exception'+(items.length===1?'':'s'):'No difference',!aligned?'Watermark behind; no clean decision.':items.length?items.map(x=>x.key+': '+x.issue).join('; '):note,!aligned?'warn':items.length?'bad':'good')}
function value(x){return x===undefined?'Absent':'$'+(x.amount_minor/100).toFixed(2)+' / v'+x.version}
let seq=0;
async function run(){const token=++seq,id=$('scenario').value,startedAt=performance.now();$('run').disabled=true;$('next').disabled=true;$('progress').textContent='Computing committed-state digests…';$('scenario-desc').textContent=SCENARIOS.find(x=>x[0]===id)[2];$('rows').replaceChildren();$('results').replaceChildren();$('explanation').textContent='';
 try{const r=await evaluate(id);if(token!==seq)return;
 $('results').append(metric('Sync ACK only',r.aligned?'Success ACK':'In flight','Delivery status is not independent verification.','warn'),result('B: touched-key read-back',r.touched,r.aligned,'No mismatch in touched keys.'),result('B: periodic full sweep',r.sweep,r.aligned,'No mismatch in full inventory.'),result('C: equivalent observation (toy)',r.sweep,r.aligned,'Same scope, separate observer.'));
 for(const row of r.rows){const tr=document.createElement('tr');if(row.issue)tr.className='diff';for(const v of [row.key,row.touched?'Yes':'No',value(row.s),value(row.t),row.hs.slice(0,12),row.ht.slice(0,12),!r.aligned?'Deferred':row.issue??'Match']){const td=document.createElement('td');td.textContent=v;tr.append(td)}$('rows').append(tr)}
 $('explanation').textContent=!r.aligned?'Freshness guard: wait for an aligned committed-state boundary. Pending is neither clean nor a confirmed permanent defect.':r.domain.length?'Business validation flags '+r.domain.join(', ')+' (negative settlement), even though both hashes match.':r.sweep.length>r.touched.length?'An out-of-batch mismatch is found by periodic full coverage. Integrated sweep and independent edge assurance give equivalent results in this fixture.':'The integrated checker can catch this fault if it recomputes committed target data. Select B or C based on proven engine access, risk and cost.';
 $('progress').textContent='Run #'+token+' completed | '+(performance.now()-startedAt).toFixed(1)+' ms | '+new Date().toLocaleTimeString();
 }catch(e){if(token===seq){$('progress').textContent=e.message;$('explanation').textContent='No result produced. Use a modern browser with Web Crypto enabled.'}}
 finally{if(token===seq){$('run').disabled=false;$('next').disabled=false}}
}
$('run').addEventListener('click',run);$('scenario').addEventListener('change',run);$('next').addEventListener('click',()=>{$('scenario').selectedIndex=($('scenario').selectedIndex+1)%SCENARIOS.length;run()});run();
$('port').addEventListener('input',()=>{const p=+$('port').value;if(Number.isInteger(p)&&p>=1&&p<=65535)$('live').href='http://127.0.0.1:'+p+'/#laboratory';else $('live').href='http://127.0.0.1:8092/#laboratory'});
const gates=['Current engine limitations and replacement scope approved','Data authority and mappings verified; privacy/security gates passed','Shadow replication and replay/deletes validated','Matched full and incremental comparison; representative load and recovery tested','Cutover window, rollback thresholds and accountable approval agreed'];
for(const label of gates){const l=document.createElement('label');l.className='check';const x=document.createElement('input');x.type='checkbox';x.addEventListener('change',redrawD);const t=document.createElement('span');t.textContent=label;l.append(x,t);$('gates').append(l)}
function redrawD(){const n=$('gates').querySelectorAll('input:checked').length;$('bar').style.width=100*n/gates.length+'%';$('gate-status').textContent=n+'/'+gates.length+' modeled gates satisfied — '+(n===gates.length?'Eligible for human review (not authorized to cut over).':'HOLD; unresolved gates.')}
$('reset-gates').addEventListener('click',()=>{$('gates').querySelectorAll('input').forEach(x=>x.checked=false);redrawD()});redrawD();
}