'use strict';
const $=id=>document.getElementById(id);
const fmt=(n,d=2)=>n==null?'—':Number(n).toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d});
const signed=n=>(n>0?'+':'')+fmt(n);
const pct=(n,d)=>d?fmt(100*n/d,1)+'%':'—';
const ist=(ts,sec=false)=>new Date((ts+19800)*1000).toISOString().slice(11,sec?19:16);
const date=ts=>new Date(ts*1000).toLocaleString('en-GB',{timeZone:'Asia/Kolkata',day:'numeric',month:'short'});
const text=(k,v)=>{$(k).textContent=v};
function color(id,n){$(id).classList.toggle('green',n>0);$(id).classList.toggle('red',n<0)}
let data,received=0,filter='all',page=0,offline=false,view='overview',lastStart=0;
function show(name){
 view=name; $('overview').hidden=name!=='overview'; $('journal').hidden=name!=='journal';
 document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===name));
 if(data) draw(); window.scrollTo(0,0);
}
document.querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>show(b.dataset.page));
$('showall').onclick=()=>show('journal');
for(const btn of document.querySelectorAll('#guide,.info'))btn.onclick=()=>$('method').showModal();
$('close').onclick=()=>$('method').close();
$('method').onclick=e=>{if(e.target===$('method')&&e.clientX<$('method').getBoundingClientRect().left)$('method').close()};
document.querySelectorAll('[data-filter]').forEach(b=>b.onclick=()=>{
 filter=b.dataset.filter;page=0;document.querySelectorAll('[data-filter]').forEach(t=>t.classList.toggle('active',b===t));journal()
});
$('prev').onclick=()=>{page--;journal()};$('next').onclick=()=>{page++;journal()};
function journal(){
 if(!data)return;
 const s=data.summary,n=s.scored;
 text('accuracy',pct(s.correct,n));text('hits',s.correct+' of '+n+' correct · '+s.ties+' flat');
 text('balance',fmt(data.capital+s.net));text('profit',signed(s.net));color('profit',s.net);
 text('costs','Win +'+fmt(data.size,0)+' · loss −'+fmt(data.size,0)+' per call');text('winrate',pct(s.wins,s.total));text('wins',s.wins+' of '+s.total+' closed trades');
 text('gross',signed(s.gross));color('gross',s.gross);text('upAcc',pct(s.up,n));text('momentum',pct(s.momentum,n));
 let ci='—';if(n){const z=1.96,p=s.correct/n,m=(p+z*z/(2*n))/(1+z*z/n),w=z*Math.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n);ci=Math.round((m-w)*100)+'–'+Math.round((m+w)*100)+'%'}text('ci',ci);
 const bets=data.rows.map(r=>({...r,skip:false})),skips=(data.skips||[]).map(r=>({...r,skip:true,side:0,net:null}));
 const all=[...bets,...skips].sort((a,b)=>b.start-a.start);
 const rows=all.filter(r=>r.start<=marketTime()&&(filter==='all'||(filter==='skipped'?r.skip:!r.skip&&(filter==='active'?r.actual===null:filter==='right'?r.side===r.actual:r.actual===-r.side))));
 const pages=Math.max(1,Math.ceil(rows.length/12));page=Math.max(0,Math.min(page,pages-1));
 const vs=data.by_version||[];$('versions').hidden=vs.length<2;$('versions').replaceChildren();
 for(const v of vs){
  const a=document.createElement('article'),t=document.createElement('div'),b=document.createElement('strong'),m=document.createElement('small');
  t.textContent=v.version+' · since '+date(v.first);b.textContent=pct(v.correct,v.bets);
  m.textContent=v.correct+' of '+v.bets+' right · '+signed(v.net)+' USDT';m.className=v.net>0?'green':v.net<0?'red':'';
  a.append(t,b,m);$('versions').append(a);
 }
 const ks=data.skip_summary||{total:0,lean_right:0};
 text('coverage',rows.length+' shown · '+s.total+' bets settled · '+ks.total+' skipped'+(ks.total?' (lean would have won '+ks.lean_right+' of '+ks.total+')':''));
 $('paging').hidden=pages===1;text('pages',(page+1)+' / '+pages);$('prev').disabled=!page;$('next').disabled=page>=pages-1;
 $('empty').hidden=!!rows.length;text('empty',filter==='all'?'Your first prediction will appear when its window opens.':'No matching calls.');
 $('history').replaceChildren();
 for(const r of rows.slice(page*12,page*12+12)){
  const tr=document.createElement('tr');
  const lean=r.prob>=.5?1:-1;
  const outcome=r.skip?(r.actual===null?'Skipped · pending':'Skipped · went '+(r.actual>0?'UP':'DOWN')+(r.actual===lean?' (lean right)':' (lean wrong)')):r.actual===null?'Pending':r.actual===0?'Flat':r.actual===r.side?'Correct':'Incorrect';
  const items=[date(r.start)+' · '+ist(r.start)+'–'+ist(r.start+300),r.skip?'– SKIP '+(lean>0?'(↑)':'(↓)'):r.side>0?'↑ UP':'↓ DOWN',pct(Math.max(r.prob,1-r.prob),1),fmt(r.entry),fmt(r.exit),outcome,r.skip?'0.00':r.net===null?'—':signed(r.net)];
  if(r.skip)tr.className='muted';
  tr.title=(r.skip?'Skipped at ':'Locked ')+ist(r.locked,true)+' IST · '+r.samples+' training windows · '+r.version;
  items.forEach((value,i)=>{const td=document.createElement('td');td.textContent=value;
   const sign=i===1?r.side:i===5?r.actual*r.side:i===6?r.net:0;if(sign)td.className=sign>0?'green':'red';tr.append(td)});
  $('history').append(tr)
 }
}
function lastBet(){
 const x=data.rows.find(row=>row.actual!==null);if(!x)return '';
 return ' · last bet '+ist(x.start)+' '+(x.side>0?'UP':'DOWN')+' '+(x.actual===0?'flat':x.actual===x.side?'won':'lost')+' '+signed(x.net);
}
const marketTime=()=>data.now+(Date.now()-received)/1000;
function timer(){
 if(!data)return;
 const t=marketTime(),start=Math.floor(t/300)*300,remain=Math.max(0,Math.ceil(start+300-t));
 const r=data.rows.find(row=>row.start===start);
 const stale=offline||!!data.error||t-data.updated>16||Date.now()-received>14000;
 $('feed').innerHTML='<i></i>'+(stale?'Delayed':'Live');$('feed').className=stale?'muted':'green';
 $('warning').hidden=!stale;
 text('warning',offline?'Tracker disconnected. Showing the last saved data.':data.error||'Price feed delayed. Waiting for a fresh Binance quote.');
 text('clock',ist(t,true)+' IST');
 text('window',ist(start)+' – '+ist(start+300)+' IST');
 const duration=String(Math.floor(remain/60)).padStart(2,'0')+':'+String(remain%60).padStart(2,'0');
 text('count',duration);text('countLabel',r||(data.skips||[]).some(row=>row.start===start)?'Time left':'Next window');
 $('arc').setAttribute('stroke-dasharray',Math.max(0,start+300-t)+' 300');
 const side=r?r.side:0;
 $('hero').className='hero '+(side>0?'up':side<0?'down':'idle');
 const label=r?(side>0?'UP':'DOWN'):(data.skipped&&data.skipped[start]!=null)?'Skip':'Waiting';
 if($('call').textContent!==label)text('call',label);
 const skipRow=(data.skips||[]).find(row=>row.start===start);text('entry',fmt(r?r.entry:skipRow?.entry));text('price',fmt(data.usd??data.price));
 const sk=data.skipped&&data.skipped[start];
 text('lock',r?'Locked at '+ist(r.locked,true)+' IST · 5 min':sk!=null?'No bet this window · model '+fmt(100*Math.max(sk,1-sk),1)+'% (needs '+fmt(50+100*data.skip,0)+'%) · P&L unchanged'+lastBet():'No pre-open call for this window');
 if(lastStart!==start){lastStart=start;if(view==='journal')journal()}
}
function draw(){
 timer();const s=data.summary;
 text('quickAcc',pct(s.correct,s.scored));text('quickHits',s.correct+' / '+s.scored);
 text('quickPL',signed(s.net)+' USDT');color('quickPL',s.net);
 const points=data.candles.slice(-30).map(r=>r[4]);
 if(points.length>1){
  const lo=Math.min(...points),hi=Math.max(...points),y=v=>44-40*(v-lo)/Math.max(hi-lo,.01);
  const path=points.map((v,i)=>(i?'L':'M')+(i*256/(points.length-1)+2).toFixed(2)+' '+y(v).toFixed(2)).join(' ');
  $('spark').innerHTML='<title>BTC/USDT · Last 30 minutes</title><path d="'+path+'" vector-effect="non-scaling-stroke"/><circle cx="258" cy="'+y(points.at(-1))+'" r="2" fill="currentColor"/>';
 }
 if(view==='journal')journal()
}
async function refresh(){
 try{
  const res=await fetch('/api/state',{cache:'no-store',signal:AbortSignal.timeout(5500)});
  if(!res.ok)throw Error('HTTP '+res.status);
  data=await res.json();received=Date.now();offline=false;draw();
 }catch(e){offline=true;$('warning').hidden=false;text('warning','Tracker disconnected. Retrying automatically.');console.warn(e.message)}
 setTimeout(refresh,4000)
}
setInterval(timer,250);refresh();
