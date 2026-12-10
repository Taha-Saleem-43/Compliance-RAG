'use strict';

const byId = id => document.getElementById(id);
if (location.hostname.endsWith('.github.io')) {
  const owner = location.hostname.split('.')[0];
  const project = location.pathname.split('/').filter(Boolean)[0];
  if (project) {
    const link = byId('repository');
    link.href = 'https://github.com/' + encodeURIComponent(owner) + '/' + encodeURIComponent(project);
    link.hidden = false;
  }
}
const element = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const percent = value => Number.isFinite(value) ? (value * 100).toLocaleString('en', {maximumFractionDigits: 2}) + '%' : '—';
const decimal = value => Number.isFinite(value) ? value.toLocaleString('en', {maximumFractionDigits: 2}) : '—';
async function request(path, format = 'json') {
  const response = await fetch(path, {cache: 'no-cache'});
  if (!response.ok) throw Error('HTTP ' + response.status);
  return response[format]();
}

const runs = [
  {id:'quality-generalized', name:'Generalized gateway', note:'Development evaluation on the public candidate corpus.'},
  {id:'quality-holdout', name:'Frozen-code diagnostic', ownQuestions:true, note:'AI authored these diagnostic questions separately on the same corpus. The questions were withheld from implementation. Human review and teacher sign-off are pending.'},
  {id:'quality-hosted-holdout', name:'Hosted diagnostic (open models)', ownQuestions:true, note:'Separate CPU-hosted generator and judge on the same frozen diagnostic questions.'},
  {id:'quality-hosted-candidate', name:'Hosted candidate (open models)', note:'Open-model evaluation on public candidate questions.'},
  {id:'quality-claims', name:'Historical · Claim and territory tuning', note:'Historical development tuning on the public candidate questions produced the recorded 66% strict accuracy. Those questions informed the implementation.'},
  {id:'quality-revised', name:'Historical · Comparison ranking', note:'Historical development run with revised comparison retrieval.'},
  {id:'quality-paced', name:'Historical · Initial paced gateway', note:'Historical gateway baseline on candidate questions.'},
  {id:'quality-local', name:'Historical · Local retrieval baseline', note:'Historical in-process evaluation with a different retrieval configuration.'}
];
const views = {
  overview:['Evaluation overview','Quality measurements for the insurance policy question-answering system.'],
  cases:['Case explorer','Inspect individual answers, source pages, grades and abstentions.'],
  performance:['Performance benchmarks','Explore throughput, latency and resource use across recorded load tests.'],
  operations:['Operations','Open monitoring and review the recorded reliability checks.']
};
const metrics = [['correctness','Answer correctness'],['faithfulness','Faithfulness'],['relevancy','Answer relevancy'],['context_precision','Context precision'],['recall','Context recall']];
const outcomes = [
  ['full','Full-credit answer','#246749'],['partial','Partial credit','#96b867'],['correct-abstention','Correct abstention','#5a8199'],
  ['abstained','Answerable abstention','#cf9c48'],['incorrect','Incorrect response','#aa5947'],['error','Service / grading error','#775b80']
];
const outcomeFor = row => {
  if ('error' in row) return 'error';
  if (row.correct_abstention === 1) return 'correct-abstention';
  if (row.abstained) return 'abstained';
  if (row.correctness === 1) return 'full';
  if (row.correctness > 0) return 'partial';
  return 'incorrect';
};
let current, activeRun, reference = new Map();
const publicDocuments = new Set();
const results = new Map();
function caption(text, value) {
  const wrap = element('div'); wrap.append(element('dt',text),element('dd',value)); return wrap;
}
function runView() {
  const hash = location.hash.slice(1);
  const view = Object.hasOwn(views,hash) ? hash : 'overview';
  document.querySelectorAll('.view').forEach(node => node.hidden = node.id !== view);
  document.querySelectorAll('nav a').forEach(link => {
    if (link.hash === '#' + view) link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  });
  byId('crumb').textContent = {overview:'Overview',cases:'Case explorer',performance:'Benchmarks',operations:'Operations'}[view];
  byId('title').textContent = views[view][0]; byId('subtitle').textContent = views[view][1];
  byId('run-control').hidden = !['overview','cases'].includes(view);
}
document.querySelector('.skip').addEventListener('click', event => {
  event.preventDefault();
  byId('main').focus();
});
window.addEventListener('hashchange', () => {
  runView();
  byId('title').tabIndex = -1;
  byId('title').focus({preventScroll:true});
  window.scrollTo(0,0);
});
runView();

function drawOverview() {
  const {summary:s, rows, configuration:cfg = {}} = current;
  const counts = Object.fromEntries(outcomes.map(([key]) => [key,0]));
  rows.forEach(row => counts[outcomeFor(row)]++);
  const full = counts.full + counts['correct-abstention'];
  const cards = [
    ['Strict accuracy',percent(rows.length ? full/rows.length : null),full + ' of ' + rows.length + ' full credit'],
    ['Mean correctness',percent(s.correctness),'Graded answerable cases'],
    ['Faithfulness',percent(s.faithfulness),'Support in retrieved text'],
    ['Mean latency',decimal(s.latency) + (Number.isFinite(s.latency)?' s':''),'Completed, graded queries']
  ];
  byId('kpis').replaceChildren(...cards.map(([label,val,hint],index) => {
    const node = element('article',undefined,'kpi'+(index===0?' primary':''));
    node.append(element('h2',label),element('strong',val,'number'),element('p',hint)); return node;
  }));
  byId('metrics').replaceChildren(...metrics.map(([key,label])=>{
    const wrap=element('div'), title=element('div',undefined,'metric-head'), track=element('div',undefined,'track'), fill=element('div',undefined,'fill');
    title.append(element('span',label),element('strong',percent(s[key]))); fill.style.width=percent(s[key])==='—'?'0%':percent(s[key]); track.append(fill);
    wrap.append(title,track);return wrap;
  }));
  const stack=element('div',undefined,'stack');stack.setAttribute('aria-hidden','true');
  const lines=[];
  for(const [key,label,color] of outcomes){
    const n=counts[key];
    if(n){const slice=element('span');slice.style.flex=n;slice.style.background=color;stack.append(slice);}
    const line=element('button',undefined,'outcome-row'),name=element('span',undefined,'outcome-label'),dot=element('i',undefined,'dot');
    line.type='button';dot.style.setProperty('--color',color); name.append(dot,element('span',label));line.append(name,element('b',String(n)));
    line.onclick=()=>{byId('outcome').value=key;byId('category').value='';byId('search').value='';drawCases();location.hash='cases';};
    lines.push(line);
  }
  byId('outcomes').replaceChildren(stack,...lines);byId('total-label').textContent=rows.length+' cases';
  byId('facts').replaceChildren(...[
    ['Generator',cfg.generator || 'Unrecorded'],['Judge',cfg.judge || 'Unrecorded'],['Retrieved per query',s.top_k ?? 'Unrecorded'],
    ['Provider / grading errors',counts.error],['Unanswerable abstention',percent(s.unanswerable_abstention)],['Irrelevant abstention',percent(s.irrelevant_abstention)],
    ['Estimated mean cost per query',Number.isFinite(s.cost_usd)?'$'+s.cost_usd.toFixed(6):'Unrecorded']
  ].map(([k,v])=>caption(k,v)));
  byId('run-note').textContent=activeRun.note+' Strict accuracy counts errors and partial answers as zero. Semantic means exclude errored cases.';
  const download=byId('download');download.href='results/'+activeRun.id+'.json';download.hidden=false;download.download=activeRun.id+'.json';
}
function caseReference(r) {return activeRun.ownQuestions ? r : {...reference.get(r.id),...r};}
function drawCases() {
  if(!current) return;
  const needle=byId('search').value.trim().toLowerCase();
  const rows=current.rows.filter(r=>{
    const match=[r.id,caseReference(r).question,r.answer,...(r.citations||[]).map(c=>c.source),...(r.retrieved||[]).map(c=>c.source)].join(' ').toLowerCase();
    return (!byId('category').value || r.category===byId('category').value) && (!byId('outcome').value || outcomeFor(r)===byId('outcome').value) && match.includes(needle);
  });
  byId('case-count').textContent=rows.length+' of '+current.rows.length+' cases';
  byId('case-list').replaceChildren(...(rows.length?rows.map(caseCard):[element('p','No cases match these filters.','note')]));
}
function caseCard(row) {
  const ref=caseReference(row), wrapper=element('details',undefined,'case'), head=element('summary'),out=outcomes.find(([key])=>key===outcomeFor(row));
  const badge=element('span',out[1],'badge');badge.style.borderLeft='3px solid '+out[2];
  head.append(element('span',row.id,'case-id'),element('strong',ref.question || row.category || 'Case'),badge);wrapper.append(head);
  wrapper.addEventListener('toggle',()=>{
    if(!wrapper.open || wrapper.children.length>1)return;
    const body=element('div',undefined,'case-body');
    const add=(title,text)=>{if(text!=null && text!=='')body.append(element('h3',title),element('p',String(text)));};
    add('Recorded answer',row.answer);add('Reference answer',ref.reference_answer);add('Error',row.error);add('Abstention reason',row.abstention_reason);
    const scores=element('div',undefined,'scores');
    for(const [k,label] of metrics)if(Number.isFinite(row[k]))scores.append(element('span',label+' '+percent(row[k])));
    if(scores.children.length)body.append(element('h3','Judge scores'),scores);
    function passages(title,items) {
      if(!items?.length)return;
      const list=element('ul');items.forEach(c=>{
        const li=element('li',c.number?'['+c.number+'] ':'');
        const name=(c.source||'Unknown source')+(c.page!=null?' · p. '+c.page:'');
        if(!activeRun.ownQuestions && publicDocuments.has(c.source)){
          const link=element('a',name);
          link.href='sources/'+encodeURIComponent(c.source);
          li.append(link);
        }else li.append(document.createTextNode(name));
        if(c.section)li.append(document.createTextNode(' · '+c.section));
        if(Array.isArray(c.quotes))for(const q of c.quotes)li.append(element('blockquote',q));
        list.append(li);
      });body.append(element('h3',title),list);
    }
    passages('Answer citations',row.citations);passages('Retrieved passages',row.retrieved);
    const meta=element('dl',undefined,'facts');meta.append(caption('Category',row.category || 'Unrecorded'));
    if(Number.isFinite(row.latency))meta.append(caption('Application latency',decimal(row.latency)+' s'));
    if(row.request_id)meta.append(caption('Request ID',row.request_id));
    body.append(meta);wrapper.append(body);
  });return wrapper;
}
function activate(run) {
  activeRun=run;current=results.get(run.id);
  byId('category').replaceChildren(new Option('All categories',''),...Array.from(new Set(current.rows.map(r=>r.category).filter(Boolean))).sort().map(v=>new Option(v,v)));
  byId('outcome').value='';byId('search').value='';drawOverview();drawCases();
}
async function init() {
  byId('outcome').append(...outcomes.map(([k,v])=>new Option(v,k)));
  await Promise.all(runs.map(async run=>{
    try{const data=await request('results/'+run.id+'.json');if(Array.isArray(data.rows)&&data.summary)results.set(run.id,data);}catch{}
  }));
  const available=runs.filter(r=>results.has(r.id)),select=byId('run');
  if(!available.length){byId('status').textContent='Evaluation files are unavailable. Open the repository results or try again later.';select.replaceChildren(new Option('No results available'));return;}
  select.replaceChildren(...available.map(r=>new Option(r.name,r.id)));
  select.disabled=false;select.onchange=()=>activate(available.find(r=>r.id===select.value));byId('status').textContent='';activate(available[0]);
}
request('questions.jsonl','text').then(t=>{
  const records=t.trim().split(/\r?\n/).filter(Boolean).map(l=>JSON.parse(l));
  reference=new Map(records.map(q=>[q.id,q]));
  records.forEach(q=>(q.sources||[]).forEach(c=>publicDocuments.add(c.source)));
  drawCases();
}).catch(()=>{});
['category','outcome'].forEach(id=>byId(id).addEventListener('change',drawCases));byId('search').addEventListener('input',drawCases);
init();

function table(root,cols,rows) {
  const t=element('table'),thead=element('thead'),tbody=element('tbody'),h=element('tr');
  const label=root.closest('article')?.querySelector('h2')?.textContent;
  if(label)t.setAttribute('aria-label',label);
  cols.forEach(col=>{const th=element('th',col);th.scope='col';h.append(th);});thead.append(h);
  rows.forEach(values=>{const tr=element('tr');values.forEach(val=>tr.append(element('td',val)));tbody.append(tr);});
  t.append(thead,tbody);root.replaceChildren(t);
}
const measures=[
  ['successful_rps','Successful requests/s'],['throughput','All requests/s'],['p95_ms','P95 latency (ms)'],['avg_ms','Mean latency (ms)'],
  ['error_rate','Error rate'],['cpu_cores','CPU (cores)'],['memory_mib','Memory (MiB)']
];
const colors=['#245c47','#b68535','#597b98','#775b80'];
byId('measure').append(...measures.map(([k,v])=>new Option(v,k)));
let requestSequence=0;
const loadFiles=new Map();
async function benchmark(){
  const seq=++requestSequence,scope=byId('scope').value,base='results/'+scope+'/',metric=byId('measure').value;
  const fmt=v=>metric==='error_rate'?percent(v):decimal(v);
  byId('csv-download').href=base+'summary.csv';
  try{
    const raw=loadFiles.get(scope) ?? await request(base+'summary.csv','text');
    if(seq!==requestSequence)return;
    loadFiles.set(scope,raw);
    const [header,...lines]=raw.trim().split(/\r?\n/).map(line=>line.split(','));
    const rows=lines.map(values=>Object.fromEntries(header.map((k,i)=>[k,values[i]])));
    const valid=rows.filter(r=>r[metric]?.trim() && Number.isFinite(Number(r[metric])));
    byId('load-note').textContent=(scope==='load-simulated-max4'?'Hosted runner':'Historical development host')+
      ' · Simulated generator with real embedding and retrieval. '+valid.length+' measured cells for this metric. Successful throughput excludes failed requests.';
    const users=[...new Set(valid.map(r=>Number(r.users)))].sort((a,b)=>a-b);
    const replicas=[...new Set(valid.map(r=>Number(r.replicas)))].sort((a,b)=>a-b);
    const color=n=>colors[replicas.indexOf(n)%colors.length];
    const max=Math.max(...valid.map(r=>Number(r[metric])),.001);
    const chart=element('div',undefined,'chart'),legend=element('div',undefined,'legend');
    replicas.forEach(n=>{const li=element('span'),dot=element('i',undefined,'dot');dot.style.setProperty('--color',color(n));li.append(dot,document.createTextNode(n+' replica'+(n===1?'':'s')));legend.append(li);});
    for(const u of users){
      const group=element('div',undefined,'chart-group'),series=element('div',undefined,'series');group.append(element('strong',u+' users'),series);
      valid.filter(r=>Number(r.users)===u).forEach(r=>{const line=element('div',undefined,'bar-row'),bar=element('span',undefined,'bar');
        bar.style.setProperty('--color',color(Number(r.replicas)));bar.style.width='calc((100% - 56px) * '+(Number(r[metric])/max)+')';line.append(bar,element('span',fmt(Number(r[metric]))));line.title=r.replicas+' replicas · '+fmt(Number(r[metric]));series.append(line);});
      chart.append(group);
    }
    byId('bars').replaceChildren(legend,chart);chart.setAttribute('aria-hidden','true');
    table(byId('load-table'),['Replicas','Concurrent users',measures.find(([k])=>k===metric)[1]],valid.map(r=>[r.replicas,r.users,fmt(Number(r[metric]))]));
  }catch{if(seq===requestSequence){byId('bars').textContent='Benchmark data unavailable.';byId('load-table').replaceChildren();}}
}
byId('scope').onchange=benchmark;byId('measure').onchange=benchmark;benchmark();
request('results/load-simulated-max4/summary.csv','text').then(raw=>{
  const [header,...rows]=raw.trim().split(/\r?\n/);
  if(!header.split(',').includes('replicas')||!header.split(',').includes('users')||!rows.length)return;
  loadFiles.set('load-simulated-max4',raw);
  byId('scope').append(new Option('Hosted • entire online path','load-simulated-max4'));
}).catch(()=>{});
request('results/generalized-parameter-study.json').then(d=>{
  if(!Array.isArray(d.runs) || !d.runs.length)return;
  const eligible=d.configuration?.questions?.length;
  byId('general-study-note').textContent='Local exact cosine index, production reranker and external grading. The graded column shows completed cases'+(eligible?' out of '+eligible+' selected questions per configuration.':'.');
  table(byId('general-study-table'),['Chunk tokens','Overlap','Top-k','Graded','Errors','Correctness','Faithfulness','Context recall','Mean latency (s)'],
    d.runs.map(run=>{
      const p=run.parameters||{},s=run.summary||{},rows=run.rows||[];
      const errors=rows.filter(r=>'error' in r).length;
      return [p.chunk_size,percent(p.overlap),p.top_k,(rows.length-errors)+(eligible?'/'+eligible:''),errors,percent(s.correctness),percent(s.faithfulness),percent(s.recall),decimal(s.latency)];
    }));
  byId('general-study').hidden=false;
}).catch(()=>{});
request('results/retrieval-study.json').then(rows=>table(byId('retrieval'),['Chunk tokens','Overlap','Top-k','Page recall','Page precision'],rows.map(r=>[r.chunk_size,percent(r.overlap),r.top_k,percent(r.mean_page_recall),percent(r.mean_chunk_page_precision)]))).catch(()=>byId('retrieval').textContent='Retrieval study unavailable.');
request('live.json').then(d=>{
  if(new URL(d.dashboard).protocol!=='https:')return;
  for(const id of ['grafana','grafana-ops']){const a=byId(id);a.href=d.dashboard;a.hidden=false;}
}).catch(()=>{});
