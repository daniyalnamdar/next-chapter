/* Vacancy discovery is separate from confirmed applications. */
let jobRows=[], todayRows=[], newTodayRows=[], weekRows=[], newTodayError=false, weekError=false;
let jobMonitor=null, jobsLoading=false, jobsLoadedDay='', preparationQueue=[];
let jobTab='new-today', selectedJobId=null, previousJobVisit=null, jobVisitRecorded=false;
let postingObserver;
let manualSelection=null, manualEvaluation=null;
let runRequestPending=false;
let jobNotificationBaseline=null;
try{jobNotificationBaseline=JSON.parse(localStorage.getItem('job-notification-seen') || 'null');}catch{}
const jobWrite=(url,method,body)=>api(url,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});

// The two hints of the app that a job can hold. What a posting or the AI wrote never becomes a link into the app.
const settingsHints=['Choose your role in Settings first.','Set where you live in Settings first.'];
function hintText(node,text){
  if(settingsHints.includes(text))return linkSettings(node,text);
  node.textContent=text;return node;
}

function jobDate(value){
  if(/^\d{4}-\d{2}-\d{2}$/.test(value || ''))return new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'long',year:'numeric'}).format(new Date(value+'T12:00:00'))+' · time not provided';
  const date=new Date(value);
  if(!value || Number.isNaN(date.getTime()))return 'Publication date unavailable';
  return new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'long',year:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).format(date);
}
function postingDate(job){
  if(job.date_basis==='captured')return `Captured ${jobDate(job.published_at)} · publication unknown`;
  return jobDate(job.published_at)+(job.date_approximate?' · estimated from source update':'');
}
function jobAge(value){
  if(!value)return 'Date unavailable';
  const date=new Date(/^\d{4}-\d{2}-\d{2}$/.test(value)?value+'T12:00:00':value);
  if(Number.isNaN(date.getTime()))return 'Date unavailable';
  const delta=Math.round((Date.parse(localDay(Date.now()))-Date.parse(localDay(date)))/86400000);
  if(delta===0)return 'Today';
  if(delta===1)return '1 day ago';
  if(delta>1)return delta+' days ago';
  if(delta===-1)return 'Tomorrow';
  return 'In '+Math.abs(delta)+' days';
}
function localDay(value){
  if(!value)return '';
  const date=new Date(value);if(Number.isNaN(date.getTime()))return '';
  return [date.getFullYear(),date.getMonth()+1,date.getDate()].map(part=>String(part).padStart(2,'0')).join('-');
}
function plural(n,word){return n+' '+word+(n===1?'':'s');}
function evaluationFailure(){
  if(jobMonitor?.searching)return null;
  const item=jobMonitor?.sources?.find(source=>source.source==='AI evaluation');
  return item?.status==='error'&&jobMonitor.settings.last_run_day&&localDay(item.checked_at)===jobMonitor.settings.last_run_day?item:null;
}
// Home shows the set-up page until it is finished.
function waitingForSetup(node){
  const link=element('a','','finish the set-up');link.href='#dashboard';
  node.replaceChildren('The daily search starts when you ',link,'.');return node;
}
function updateRunStatus(){
  if(!jobMonitor)return;
  const searching=Boolean(jobMonitor.searching),failure=evaluationFailure();
  $('#jobs-search').disabled=searching||runRequestPending;
  document.querySelectorAll('[data-search-now],[data-search-retry]').forEach(button=>button.disabled=searching||runRequestPending);
  const runline=$('#runline-text'),pulse=$('#runline .pulse');
  pulse.classList.toggle('bad',Boolean(failure));
  const badge=$('#nav-jobs-count');
  badge.textContent=failure?'!':String(newTodayRows.length);
  badge.classList.toggle('danger',Boolean(failure));
  badge.setAttribute('aria-label',failure?'Matches: evaluation failed':'New today: '+plural(newTodayRows.length,'job'));
  if(searching){
    $('#jobs-monitor-status').textContent='Finding and ranking jobs…';
    runline.textContent='Running…';
  }
  if(!jobMonitor.settings)return;
  const lastDay=jobMonitor.settings.last_run_day;
  const recent=[...jobMonitor.sources].filter(s=>s.enabled&&s.checked_at&&(!lastDay||localDay(s.checked_at)===lastDay)).sort((a,b)=>Date.parse(b.checked_at)-Date.parse(a.checked_at))[0];
  const when=jobMonitor.last_result?.finished_at||recent?.checked_at;
  const time=when?new Date(when).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'}):'';
  const last=lastDay?(time?'Last run '+time:'Last run '+formatDate(lastDay)):'No run recorded';
  $('#home-last-run').textContent=last;
  if(searching)return;
  const enabled=jobMonitor.sources.filter(s=>s.enabled&&s.source!=='AI evaluation');
  const ok=enabled.filter(s=>['ok','imported'].includes(s.status)).length;
  const partial=enabled.length-ok;
  const checked=jobRows.filter(j=>j.evaluation&&!j.evaluation.stale).length;
  const evaluated=jobMonitor.last_result?.evaluated??checked;
  const shortlisted=todayRows.length;
  const sourceText=plural(ok,'source')+' OK'+(partial?' · '+partial+' partial':'');
  $('#jobs-monitor-status').replaceChildren(document.createTextNode(last+' · '+sourceText+' · '));
  const summary=element('span',failure?'jobs-evaluation-failed':'',evaluated+' evaluated, '+shortlisted+' shortlisted');
  $('#jobs-monitor-status').append(summary);
  if(failure)runline.textContent='Evaluation failed at '+(time||'unknown time');
  else if(!jobMonitor.settings.enabled)runline.textContent='Daily run paused';
  else if(jobMonitor.waiting_for_setup)waitingForSetup(runline);
  else runline.textContent='Next run '+(lastDay===localDay(new Date().toISOString())?'tomorrow':'today')+' '+jobMonitor.settings.daily_time;
}
function icon(name){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('class','i');svg.setAttribute('aria-hidden','true');
  const use=document.createElementNS('http://www.w3.org/2000/svg','use');use.setAttribute('href','#'+name);svg.append(use);return svg;
}
function scoreRing(score,large=false){
  const ring=element('span','ring '+(large?'lg ':'')+(score>=85?'score-ok':score>=70?'score-info':'score-warn'));
  ring.setAttribute('role','img');ring.setAttribute('aria-label','Score '+score+' out of 100');
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 36 36');
  for(const [klass,amount] of [['t',100],['b',Math.max(0,Math.min(100,score))]]){
    const circle=document.createElementNS('http://www.w3.org/2000/svg','circle');circle.setAttribute('class',klass);circle.setAttribute('cx','18');circle.setAttribute('cy','18');circle.setAttribute('r','15.9');
    if(klass==='b'){circle.setAttribute('pathLength','100');circle.setAttribute('stroke-dasharray',amount+' 100');}
    svg.append(circle);
  }
  ring.append(svg,element('b','',String(score)));return ring;
}
function renderJobNotifications(){
  const supported='Notification' in window;
  $('#jobs-notifications').textContent=supported && Notification.permission==='granted'?'Desktop notifications enabled':'Enable desktop notifications';
  $('#jobs-notifications').disabled=!supported || Notification.permission==='granted';
  $('#jobs-notification-status').textContent=!supported?'This browser does not support desktop notifications. New matches still appear as in-app alerts.':Notification.permission==='granted'?'Desktop alerts enabled. Keep this tracker tab open; browser/OS settings can suppress delivery.':Notification.permission==='denied'?'Notifications are blocked. Allow them in browser site settings if wanted. In-app alerts remain enabled.':'In-app alerts are enabled. Desktop alerts are optional and require permission. Keep this tracker tab open.';
}
function announceNewJobs(rows){
  const seen=new Set(Array.isArray(jobNotificationBaseline)?jobNotificationBaseline:[]);
  const newJobs=jobNotificationBaseline===null?[]:rows.filter(j=>!seen.has(j.id) && j.eligible && j.score>=60 && j.disposition==='new' && jobIsFresh(j,0));
  jobNotificationBaseline=rows.map(j=>j.id);
  try{localStorage.setItem('job-notification-seen',JSON.stringify(jobNotificationBaseline));}catch{}
  if(!newJobs.length)return;
  const message=newJobs.length+' new job match'+(newJobs.length===1?'':'es')+' · '+newJobs[0].title+' at '+newJobs[0].company;
  toast(message);
  if('Notification' in window && Notification.permission==='granted'){
    try{const notification=new Notification('New job matches',{body:message,tag:'job-matches'});notification.onclick=()=>{window.focus();location.hash='#jobs';notification.close();};}catch{}
  }
}

async function loadJobs(){
  if(jobsLoading)return;
  jobsLoading=true;
  const requestedDay=localDay(Date.now());
  try{
    const [jobs,monitor,today,newToday,week]=await Promise.all([
      api('/api/jobs'),api('/api/jobs/status'),api('/api/jobs/today'),
      api('/api/jobs/new-today').catch(()=>null),api('/api/jobs/week').catch(()=>null),
    ]);
    jobRows=jobs;jobMonitor=monitor;todayRows=today;
    newTodayRows=newToday??[];newTodayError=newToday===null;
    weekRows=week??[];weekError=week===null;jobsLoadedDay=requestedDay;
    updateRunStatus();
    $('#jobs-auto-prepare').checked=jobMonitor.settings.auto_prepare;
    $('#jobs-monitor-toggle').textContent=jobMonitor.settings.enabled?'Pause daily run':'Resume daily run';
    for(const [id,key] of [['jobs-daily-time','daily_time'],['jobs-ai-limit','evaluation_limit'],['jobs-today-limit','today_limit']]){
      const input=$('#'+id);if(document.activeElement!==input)input.value=jobMonitor.settings[key];
    }
    announceNewJobs(jobRows);renderJobNotifications();
    const active=$('#jobs-sources'),retired=$('#jobs-retired-sources'),evaluation=$('#jobs-evaluation-health'),focused=document.activeElement;
    active.replaceChildren();retired.replaceChildren();evaluation.replaceChildren();
    for(const source of jobMonitor.sources){
      const row=element('div','job-source-row');
      const homepage={Arbeitnow:'https://www.arbeitnow.com/',Himalayas:'https://himalayas.app/','Remote OK':'https://remoteok.com/'}[source.source];
      const name=element(homepage?'a':'strong','',source.source);
      if(homepage){name.href=homepage;name.target='_blank';name.rel='noopener noreferrer';}
      const state=source.status||'pending';
      const tone=['ok','imported'].includes(state)?'ok':state==='partial'?'warn':['blocked','error'].includes(state)?'danger':'mute';
      // This list is in Settings itself, so the hint does not have to say where a source was switched off.
      const detail=source.places?source.detail.replace(' in Settings',''):source.detail;
      const text=element('div');
      text.append(name,element('span','pill '+(source.enabled||!source.places?tone:'mute'),source.enabled||!source.places?state:'off'),
        element('p','subtle',[source.places,detail].filter(Boolean).join(' · ')));
      if(source.notice)text.append(element('p','subtle source-notice',source.notice));
      row.append(text);
      if(source.source==='AI evaluation')evaluation.append(row);
      else if(source.places){
        if(typeof Settings!=='undefined')row.append(Settings.sourceSwitch(source.source));
        active.append(row);
      }else retired.append(row);
    }
    if(active.contains?.(focused))focused.focus({preventScroll:true});
    $('#jobs-retired-group').hidden=!retired.childElementCount;
    renderPreparationCounts();renderJobs();loadPreparationQueue();errorAt('#jobs-error',jobMonitor.run_error||'');
    if(manualEvaluation){
      const job=jobRows.find(row=>row.id===manualEvaluation.id);
      const health=jobMonitor.sources.find(source=>source.source==='AI evaluation');
      if(job?.evaluation&&!job.evaluation.stale){
        $('#jobs-manual-status').textContent=todayRows.some(row=>row.id===job.id)
          ? 'Evaluated as '+job.evaluation.band+'. This job is in Top matches.'
          : 'Evaluated as '+job.evaluation.band+'. Find this job in '+manualEvaluation.place+'.';
        manualEvaluation=null;
      }else if(health?.status==='error'&&Date.parse(health.checked_at)>=manualEvaluation.started){
        $('#jobs-manual-status').textContent='Evaluation is unavailable. Find the saved job in '+manualEvaluation.place+'.';
        manualEvaluation=null;
      }
    }
  }catch(error){errorAt('#jobs-error',error.message);}
  finally{jobsLoading=false;}
}

let jobVerdictFilter='all', visibleRows=[];
const jobApplicationUrl=job=>job.application_url||job.url;
const isDiscoveryTab=()=>jobTab==='new-today'||jobTab==='week';
const hasCurrentEvaluation=job=>Boolean(job.evaluation&&!job.evaluation.stale);

function displayedVerdict(job){
  if(!hasCurrentEvaluation(job))return jobVerdict({...job,score:job.rule_score??job.score});
  const verdict=jobVerdict(job);
  const {band,score,reason}=job.evaluation;
  return {...verdict,key:band==='Apply'?'apply':'maybe',label:band,score,summary:reason};
}

function jobIsFresh(job,cutoff){
  const time=Date.parse(job.published_at);
  const now=Date.now(), expiry=Date.parse(job.expires_at), windowStart=now-(job.freshness_days||7)*86400000;
  return Number.isFinite(time) && time>=Math.max(cutoff,windowStart) && time<=now+300000 &&
    (!Number.isFinite(expiry)||expiry>now);
}

function renderJobSummary(counts){
  const box=$('#jobs-summary');box.replaceChildren();
  const items=[['all','All',counts.all],['apply','Apply',counts.apply],['maybe','Maybe',counts.maybe]];
  if(counts.skip)items.push(['skip','Skip',counts.skip]);
  for(const [key,label,count] of items){
    const button=element('button','verdict-filter verdict-'+key);
    button.type='button';button.setAttribute('aria-pressed',String(jobVerdictFilter===key));
    button.append(element('span','verdict-filter-count',String(count)),element('span','',label));
    button.addEventListener('click',()=>{jobVerdictFilter=key;renderJobs();});
    box.append(button);
  }
}

function prepItem(job){
  const saved=job.preparation||todayRows.find(row=>row.id===job.id)?.preparation;
  const live=preparationQueue.find(item=>Number(item.job_id)===Number(job.id));
  return {...saved,status:live?.status??saved?.packet_status};
}
function prepLabel(job){
  const item=prepItem(job);
  if(item.status==='done')return ['Ready','ok'];
  if(item.status==='needs_info')return ['Answers needed','warn'];
  if(item.status==='failed')return ['Failed','danger'];
  if(item.status==='queued'||item.status==='running')return ['Preparing','mute'];
  if(item.resume)return ['Résumé saved','info'];
  if(item.cover_letter)return ['Cover letter saved','info'];
  return ['Not prepared','mute'];
}
function routePill(job){
  const tag=job.eligibility_tag||'';
  const labels={sponsorship:'Sponsorship',remote:'Remote',blocked:'Blocked',check_first:'Check first'};
  const kind={sponsorship:'info',remote:'ok',blocked:'danger',check_first:'warn'}[tag]||'mute';
  return element('span','pill '+kind,labels[tag]||(job.eligible?'No visa needed':'Route unknown'));
}
function dateAge(job){
  const age=element('span','',jobAge(job.published_at));
  age.title=postingDate(job);return age;
}
function jobLocation(job){
  const full=job.location||'Location unknown';
  const places=full.split(/[;|]/.test(full)?/[;|]/:',').map(place=>place.trim()).filter(Boolean);
  const span=element('span','job-location',places.length>3?places.slice(0,3).join(', ')+' +'+(places.length-3)+' more':full);
  span.title=full;
  return span;
}
// The order in which the server picks a job's link among its sources (job_search.ingest).
const linkOrder=['Himalayas','Remote OK','Company career pages','Manual','LinkedIn'];
// Every source that found a job, the one whose link the job opens first.
function jobSources(job){
  const opens=name=>job.source_urls?.[name]===job.url;
  const rank=name=>linkOrder.includes(name)?linkOrder.indexOf(name):linkOrder.length;
  return (job.sources||[job.source]).filter(Boolean).sort((a,b)=>opens(b)-opens(a)||rank(a)-rank(b));
}
function sourcePill(name,href){
  const linked=Boolean(href)&&isSafeLink(href),pill=element(linked?'a':'span','pill mute pill-source');
  pill.append(element('span','',name));pill.title=name;
  if(linked){pill.href=href;pill.target='_blank';pill.rel='noopener noreferrer';}
  return pill;
}
// A list row has room for one name: the others are counted, and named in the title and to a screen reader.
function appendRowSource(tags,job){
  const names=jobSources(job);if(!names.length)return;
  const pill=sourcePill(names[0]),all=names.join(', ');
  if(names.length>1)pill.append(element('span','',' +'+(names.length-1)));
  pill.title=all;pill.setAttribute('role','img');pill.setAttribute('aria-label',(names.length>1?'Sources: ':'Source: ')+all);
  tags.append(pill);
}
function employmentLabel(value){
  const labels={fulltime:'Full-time',parttime:'Part-time',contract:'Contract',internship:'Internship',temporary:'Temporary'};
  return labels[value.toLowerCase().replace(/[\s_-]/g,'')]||
    value.replace(/([a-z])([A-Z])/g,'$1 $2').replace(/[_-]+/g,' ').toLowerCase().replace(/\b\w/g,letter=>letter.toUpperCase());
}
function jobCard(job,verdict,newSinceVisit){
  const selected=selectedJobId===job.id;
  const item=element('button','row'+(selected?' on':''));item.type='button';item.dataset.jobId=String(job.id);item.setAttribute('aria-pressed',String(selected));
  item.append(scoreRing(verdict.score));
  const main=element('span','row-main');
  main.append(element('span','row-t',job.title));
  const meta=element('span','row-m');
  meta.append(document.createTextNode(job.company+' · '),jobLocation(job),document.createTextNode(' · '),dateAge(job));
  main.append(meta);
  const tags=element('span','row-tags');tags.append(routePill(job));
  if(job.level_tag==='stretch')tags.append(element('span','pill violet','Stretch'));
  if(jobTab==='new-today'&&!hasCurrentEvaluation(job))tags.append(element('span','pill plain mute','Not ranked yet'));
  const [prep,kind]=prepLabel(job);tags.append(element('span','pill '+kind,prep));
  if(newSinceVisit)tags.append(element('span','pill plain mute','New'));
  appendRowSource(tags,job);
  main.append(tags);item.append(main);
  item.addEventListener('click',()=>{
    selectedJobId=job.id;renderJobs();
    if(matchMedia('(max-width: 760px)').matches)$('#jobs-detail').scrollIntoView({behavior:'smooth',block:'start'});
  });
  return item;
}
function foundDayLabel(day){
  const today=localDay(Date.now()),yesterday=localDay(Date.now()-86400000);
  if(day===today)return 'Today';
  if(day===yesterday)return 'Yesterday';
  return new Date(day+'T12:00:00').toLocaleDateString('en-GB',{weekday:'short',day:'numeric',month:'short'});
}
function renderHomeMatches(){
  const list=$('#home-next-up');
  list.replaceChildren();
  const top=todayRows.slice(0,4);
  if(!top.length){list.append(element('p','subtle','No top matches yet. Open Matches to view the inbox.'));return;}
  for(const job of top){
    const score=job.evaluation?.score??job.score;
    const row=element('button','row');row.type='button';row.append(scoreRing(score));
    const main=element('span','row-main');main.append(element('span','row-t',job.title));
    const meta=element('span','row-m');meta.append(document.createTextNode(job.company+' · '),jobLocation(job),document.createTextNode(' · '),dateAge(job));main.append(meta);
    const [prep,kind]=prepLabel(job),tags=element('span','row-tags');tags.append(element('span','pill '+kind,prep));
    main.append(tags);row.append(main);
    row.addEventListener('click',()=>{selectJobTab('today',job.id);location.hash='#jobs';});
    list.append(row);
  }
}
function renderPreparationCounts(){
  const relevant=todayRows.map(prepItem);
  const ready=relevant.filter(item=>item.status==='done').length;
  const needs=relevant.filter(item=>item.status==='needs_info').length;
  const total=todayRows.length;
  const prepared=ready+needs;
  $('#jobs-prepared-count').textContent='Prepared '+prepared+'/'+total;
  $('#jobs-prepared-bar').style.width=(total?prepared/total*100:0)+'%';
  $('#jobs-prepare-all').hidden=!total||prepared>=total;
  $('#jobs-prepare-all').disabled=!total||preparationQueue.some(item=>['queued','running'].includes(item.status));
  $('#home-today-matches').textContent=String(total);
  $('#home-new-today').textContent=newTodayError?'Open New today':newTodayRows.length+' new today';
  $('#home-queue-summary').textContent=ready+' ready · '+needs+(needs===1?' needs':' need')+' your answers';
  const slot=$('#home-kpi-ring');slot.replaceChildren();
  const ring=element('span','ring');ring.setAttribute('aria-label',ready+' of '+total+' prepared');
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 36 36');
  const back=document.createElementNS('http://www.w3.org/2000/svg','circle');back.setAttribute('class','t');back.setAttribute('cx','18');back.setAttribute('cy','18');back.setAttribute('r','15.9');
  const arc=document.createElementNS('http://www.w3.org/2000/svg','circle');arc.setAttribute('class','b');arc.setAttribute('cx','18');arc.setAttribute('cy','18');arc.setAttribute('r','15.9');arc.setAttribute('pathLength','100');arc.setAttribute('stroke-dasharray',(total?Math.round(ready/total*100):0)+' 100');arc.style.stroke='var(--accent)';
  svg.append(back,arc);ring.append(svg,element('b','',ready+'/'+total));slot.append(ring);
  renderHomeMatches();
}
function renderNewTodayEmpty(empty){
  const settings=jobMonitor?.settings;
  if(newTodayError){
    empty.append(element('p','error','New today could not be loaded. Reload to try again.'));
  }else if(newTodayRows.length){
    empty.append(element('p','','No jobs match the current search or source.'));
  }else if(!settings){
    empty.append(element('p','','Loading new jobs…'));
  }else{
    const message=element('p');
    if(settings.last_run_day===localDay(Date.now())){
      message.textContent='No new jobs today. This week has the last 7 days.';
    }else if(!settings.enabled){
      message.textContent="Today's daily search is paused. Use Run now or open This week.";
    }else if(jobMonitor.waiting_for_setup){
      waitingForSetup(message);
    }else{
      message.textContent="Today's search runs at "+settings.daily_time+". Yesterday's jobs are in This week.";
    }
    const weekButton=element('button','btn sm','This week');
    weekButton.type='button';
    weekButton.addEventListener('click',()=>selectJobTab('week'));
    empty.append(message,weekButton);
  }
}
let listedSources='';
// The Source filter offers what the open tab holds. A source with no job left there goes back to All sources.
function fillSourceFilter(rows){
  const select=$('#jobs-source'),chosen=select.value,names=[...new Set(rows.flatMap(jobSources))].sort();
  // Rebuilt only when the names change, so that an open list stays open through a refresh.
  if(listedSources!==JSON.stringify(names)){
    listedSources=JSON.stringify(names);
    select.replaceChildren(...['',...names].map(name=>{const option=element('option','',name||'All sources');option.value=name;return option;}));
  }
  select.value=names.includes(chosen)?chosen:'';
}
function renderJobs(){
  const week=jobTab==='week',newToday=jobTab==='new-today',discovery=isDiscoveryTab();
  $('#jobs-week-note').hidden=!week;
  const topNote=$('#jobs-top-note'),windows=jobMonitor?.freshness_days;
  topNote.hidden=jobTab!=='today'||!windows;
  if(windows){
    const limit=jobMonitor.settings.today_limit;
    topNote.textContent='The best '+limit+' open '+(limit===1?'match':'matches')+' from postings in the last '+
      plural(windows.eligible,'day')+' ('+windows.check_first+' for check-first jobs). Jobs you can take from home come first.';
  }
  $('#jobs-list-order').textContent=week?'Newest discovery day first':newToday?'AI-ranked jobs first':'Highest fit first';
  $('#jobs-fit-label').hidden=discovery;
  $('#jobs-show-label').hidden=discovery;
  $('#jobs-prepare-today').hidden=jobTab!=='today';
  $('#jobs-prepare-progress').hidden=jobTab!=='today'||$('#jobs-prepared-count').getAttribute('aria-expanded')!=='true';
  const filter=$('#jobs-filter').value,min=Number($('#jobs-min-score').value),age=Number($('#jobs-age').value),cutoff=age?Date.now()-age*86400000:0;
  const query=$('#jobs-keyword').value.trim().toLocaleLowerCase();
  const shortlisted=jobTab==='today'&&filter==='inbox';
  const ranked=discovery||shortlisted;
  const tabRows=(week?weekRows:newToday?newTodayRows:shortlisted?todayRows:jobRows).filter(j=>{
    if(discovery)return true;
    if(filter==='ignored')return j.disposition==='ignored';
    if(filter==='review')return j.disposition==='new'&&(!j.eligible||!Number.isFinite(Date.parse(j.published_at)));
    if(shortlisted)return true;
    if(jobTab!=='new')return j.disposition===jobTab;
    return j.disposition==='new'&&j.eligible&&j.score>=min&&jobIsFresh(j,cutoff);
  });
  // A list that could not be loaded says nothing about its sources.
  if(!(newToday&&newTodayError||week&&weekError))fillSourceFilter(tabRows);
  updateFilterBadge();
  const source=$('#jobs-source').value;
  const baseRows=tabRows.filter(j=>(!source||jobSources(j).includes(source))&&
    (!query||[j.title,j.company,j.location,j.description].join(' ').toLocaleLowerCase().includes(query)));
  const counts=verdictCounts(baseRows);
  if(jobVerdictFilter!=='all'&&!counts[jobVerdictFilter])jobVerdictFilter='all';
  renderJobSummary(counts);
  $('#jobs-summary').hidden=true;
  $('#count-today').textContent=String(todayRows.length);
  $('#count-new-today').textContent=String(newTodayRows.length);
  $('#count-week').textContent=String(weekRows.length);
  $('#count-new').textContent=String(jobRows.filter(j=>j.disposition==='new'&&j.eligible&&j.score>=min&&jobIsFresh(j,cutoff)).length);
  $('#count-saved').textContent=String(jobRows.filter(j=>j.disposition==='saved').length);
  $('#count-applied').textContent=String(jobRows.filter(j=>j.disposition==='applied').length);
  for(const tab of document.querySelectorAll('[data-job-tab]')){
    const active=tab.dataset.jobTab===jobTab;tab.classList.toggle('on',active);tab.setAttribute('aria-pressed',String(active));
  }
  const rows=ranked?baseRows:baseRows.filter(j=>jobVerdictFilter==='all'||jobVerdict(j).key===jobVerdictFilter)
    .sort((a,b)=>(Date.parse(b.published_at)||0)-(Date.parse(a.published_at)||0)||Date.parse(b.first_seen)-Date.parse(a.first_seen));
  visibleRows=rows;
  const newSinceVisit=j=>previousJobVisit&&Date.parse(j.first_seen)>Date.parse(previousJobVisit);
  $('#jobs-age-label').hidden=filter!=='inbox'||jobTab!=='new';
  const list=$('#jobs-list'),scrollPosition=list.scrollTop,focusedId=document.activeElement?.dataset?.jobId;list.replaceChildren();
  const pinned=selectedJobId===manualSelection?jobRows.find(j=>j.id===manualSelection):null;
  if(!pinned&&!rows.some(j=>j.id===selectedJobId))selectedJobId=rows[0]?.id??null;
  const detail=rows.find(j=>j.id===selectedJobId)||pinned;
  const failure=evaluationFailure(),failedEmpty=Boolean(failure&&jobTab==='today'&&!rows.length&&!pinned);
  $('#jobs-evaluation-alert').hidden=!failure;
  $('#jobs-evaluation-message').textContent=failure?.detail||'Retry the search after fixing Claude sign-in.';
  $('#jobs-evaluation-empty').hidden=!failedEmpty;
  $('#jobs-workspace').hidden=failedEmpty;
  if(failedEmpty)$('#jobs-evaluation-empty-reason').textContent='The latest run found jobs but could not create an AI shortlist. '+(failure.detail||'Retry the search after checking Claude sign-in.');
  $('#jobs-detail').hidden=!detail;
  if(!rows.length&&!failedEmpty){
    const empty=element('div','empty-state');
    if(jobMonitor?.searching&&(newToday||jobTab==='today')){
      empty.append(element('p','','Searching sources and ranking jobs. This can take a few minutes.'));
    }else if(newToday){
      renderNewTodayEmpty(empty);
    }else if(week){
      const message=weekError?'This week could not be loaded. Reload to try again.':weekRows.length
        ?'No jobs match the current search or source.'
        :"No ranked jobs from the last 7 days yet. Today's finds are in New today.";
      empty.append(element('p',weekError?'error':'',message));
    }else if(shortlisted){
      empty.append(element('h3','','No top matches.'),element('p','','No jobs match the current shortlist. Use Run now or open All new.'));
    }else{
      empty.append(element('h3','','Nothing to show here.'),element('p','','Try a longer time window, a lower minimum fit, or choose another filter.'));
    }
    list.append(empty);
  }
  if(week){
    const groups=new Map();
    for(const job of rows){
      if(!groups.has(job.found_day))groups.set(job.found_day,[]);
      groups.get(job.found_day).push(job);
    }
    for(const [day,jobs] of groups){
      list.append(element('h3','jobs-ranked-day',foundDayLabel(day)+' · '+jobs.length));
      for(const job of jobs)list.append(jobCard(job,displayedVerdict(job),newSinceVisit(job)));
    }
  }else{
    for(const job of rows)list.append(jobCard(job,ranked?displayedVerdict(job):jobVerdict(job),newSinceVisit(job)));
  }
  list.scrollTop=scrollPosition;
  if(focusedId)list.querySelector('[data-job-id="'+Number(focusedId)+'"]')?.focus({preventScroll:true});
  if(detail)renderJobDetail(detail);
  else {
    postingObserver?.disconnect();
    if(typeof closeInlinePreparation==='function')closeInlinePreparation();
    $('#jobs-detail').replaceChildren();delete $('#jobs-detail').dataset.signature;
  }
}
async function setJobDisposition(job,value){
  const index=visibleRows.findIndex(j=>j.id===job.id);
  const next=visibleRows[index+1]||visibleRows[index-1];
  try{
    await jobWrite(`/api/jobs/${job.id}`,'PATCH',{disposition:value});
    if(job.id===manualSelection&&value==='ignored')manualSelection=null;
    if(selectedJobId===job.id && next)selectedJobId=next.id;
    await loadJobs();
    toast(value==='saved'?'Saved for later.':value==='ignored'?'Skipped.':'Moved back to New.');
  }catch(e){errorAt('#jobs-error',e.message);}
}

function appendJobPosting(card,job,expanded){
  const section=element('section','d-sec job-posting');
  const preview=element('div','job-posting-preview');
  preview.id='job-posting-preview';
  const description=element('div','job-description');
  renderJobDescription(description,job.description||'Full description unavailable. Open the posting for details.');
  preview.append(description);

  const toggle=element('button','btn ghost sm posting-toggle');
  const label=element('span');
  toggle.type='button';
  toggle.dataset.section='about';
  toggle.setAttribute('aria-controls',preview.id);
  toggle.setAttribute('aria-expanded',String(expanded));
  toggle.append(label,icon('i-chev'));
  function updatePreview(){
    const limit=parseFloat(getComputedStyle(preview).getPropertyValue('--posting-preview-height'));
    const clipped=description.scrollHeight>limit;
    const open=toggle.getAttribute('aria-expanded')==='true';
    preview.classList.toggle('is-clipped',clipped&&!open);
    toggle.hidden=!clipped;
    label.textContent=open?'Show less':'Show full posting';
  }
  toggle.addEventListener('click',()=>{
    const open=toggle.getAttribute('aria-expanded')==='true';
    toggle.setAttribute('aria-expanded',String(!open));
    updatePreview();
    if(open)toggle.scrollIntoView({block:'nearest'});
  });

  const dateLabel=value=>value&&!Number.isNaN(Date.parse(value))?new Date(value).toLocaleDateString(
    'en-GB',{day:'numeric',month:'short'}):'';
  const published=dateLabel(job.published_at),found=dateLabel(job.first_seen);
  const posted=element('span','',!published?'Publication date unavailable':job.date_basis==='captured'
    ?'Captured '+published+' (publication unknown)':'Posted '+published+(job.date_approximate?' (estimated)':''));
  posted.title='Publication dates can reflect a repost or an aggregator update.';
  const metadata=element('p','job-posting-meta');
  metadata.append(posted);
  const ranking=hasCurrentEvaluation(job)?'ranked by Claude':'rule-based score only';
  for(const part of [found&&'found by your tracker '+found,jobSources(job).length&&'via '+jobSources(job).join(', '),ranking]){
    if(part)metadata.append(document.createTextNode(' · '+part));
  }
  section.append(element('h3','','The posting'),preview,toggle,metadata);
  card.append(section);

  postingObserver?.disconnect();
  updatePreview();
  if(typeof ResizeObserver==='function'){
    postingObserver=new ResizeObserver(updatePreview);
    postingObserver.observe(description);
  }
}

function renderJobDetail(job){
  const card=$('#jobs-detail');
  const prep=prepItem(job);
  const ranked=isDiscoveryTab()||(jobTab==='today'&&$('#jobs-filter').value==='inbox');
  const verdict=ranked?displayedVerdict(job):jobVerdict(job);
  const signature=JSON.stringify({...job,last_seen:undefined,tab:jobTab,filter:$('#jobs-filter').value,prep});
  if(card.dataset.signature===signature)return;
  const sameJob=card.dataset.jobId===String(job.id),scrollPosition=sameJob?card.scrollTop:0;
  const expanded=sameJob?new Set([...card.querySelectorAll('[data-section][open],[data-section][aria-expanded="true"]')].map(node=>node.dataset.section)):new Set();
  card.dataset.signature=signature;card.dataset.jobId=String(job.id);
  card.className='detail job-detail verdict-'+verdict.key;card.replaceChildren();
  const head=element('div','d-head');
  const score=verdict.score??job.score;
  head.append(scoreRing(score,true));
  const title=element('div','');
  const meta=element('p','');
  meta.append(document.createTextNode(job.company+' · '),jobLocation(job),document.createTextNode(' · '),dateAge(job));
  title.append(element('h2','',job.title),meta);head.append(title);card.append(head);
  const tags=element('div','d-tags');tags.append(routePill(job));
  if(job.level_tag==='stretch')tags.append(element('span','pill violet','Stretch'));
  const [prepText,prepTone]=prepLabel(job);tags.append(element('span','pill '+prepTone,prepText));
  if(job.seniority)tags.append(element('span','pill mute',job.seniority));
  if(job.employment_type)tags.append(element('span','pill mute',employmentLabel(job.employment_type)));
  for(const name of jobSources(job))tags.append(sourcePill(name,job.source_urls?.[name]));
  card.append(tags);
  const reason=job.eligibility_reason||job.level_reason||verdict.summary||'The posting passed the current eligibility rules.';
  card.append(hintText(element('p','reason'),reason));
  if(job.eligibility_tag==='sponsorship'&&job.company_sponsorship&&isSafeLink(job.company_sponsorship.url)){
    const support=element('section','d-sec');support.append(element('h3','','Company visa evidence'),element('blockquote','',job.company_sponsorship.quote));
    const source=element('a','',job.company_sponsorship.url);source.href=job.company_sponsorship.url;source.target='_blank';source.rel='noopener noreferrer';support.append(source);card.append(support);
  }
  const matches=element('section','d-sec');matches.append(element('h3','','Why it fits'));
  if(verdict.matches.length){const chips=element('div','chips');for(const match of verdict.matches)chips.append(element('span','chip ok',match));matches.append(chips);}
  else matches.append(element('p','subtle','No matching profile terms were found in this posting.'));
  card.append(matches);
  const evaluation=job.evaluation&&!job.evaluation.stale?job.evaluation:null;
  const gaps=(evaluation?.gaps||[]).concat(verdict.notes.filter(note=>note.level==='gap').map(note=>note.text));
  const gapSection=element('section','d-sec');gapSection.append(element('h3','','Gaps'));
  if(gaps.length){const chips=element('div','chips');for(const gap of [...new Set(gaps)])chips.append(hintText(element('span','chip warn'),gap));gapSection.append(chips);}
  else gapSection.append(element('p','subtle','No gaps flagged by the current rules.'));
  card.append(gapSection);
  const warningMap=new Map();
  for(const warning of [...(job.warnings||[]).map(text=>({text,level:'check'})),...verdict.notes.filter(note=>['check','blocker'].includes(note.level))]){
    const key=warning.text.trim();
    if(!warningMap.has(key)||warning.level==='blocker')warningMap.set(key,warning);
  }
  const warnings=[...warningMap.values()];
  const check=element('section','d-sec');check.append(element('h3','','Check'));
  if(warnings.length){const list=element('ul','note-list');for(const warning of warnings){const item=element('li','note note-'+warning.level);item.append(hintText(element('span'),warning.text));list.append(item);}check.append(list);}
  else check.append(element('p','subtle','Nothing flagged by the current rules.'));
  card.append(check);
  const materials=element('section','d-sec');materials.append(element('h3','','Materials'));
  const checks=element('ul','checks');
  const isReady=prep.status==='done',needsInfo=prep.status==='needs_info',working=['queued','running'].includes(prep.status);
  const materialRows=[
    ['Tailored CV',prep.resume],
    ['Cover letter',prep.cover_letter],
    ['Outreach note and message',isReady&&prep.resume],
    ['Form answers',isReady],
  ];
  for(const [label,done] of materialRows){const li=element('li',done?'okc':'');li.append(icon(done?'i-check':'i-dot'),document.createTextNode(label));checks.append(li);}
  materials.append(checks);
  if(needsInfo&&prep.needs)materials.append(element('p','subtle',plural(prep.needs,'open item')+' to review.'));
  if(working)materials.append(element('p','subtle','Preparation is running in the background.'));
  if(prep?.status==='failed')materials.append(element('p','error','The last preparation attempt failed. Open materials to retry.'));
  card.append(materials);
  const actions=element('div','d-actions');
  const prepare=element('button','btn primary',prep.status||prep.resume||prep.cover_letter?'Open materials':'Prepare');
  prepare.type='button';prepare.addEventListener('click',()=>openPreparation(job.id));actions.append(prepare);
  const posting=element('a','btn','Posting');posting.append(icon('i-ext'));
  if(isSafeLink(jobApplicationUrl(job))){posting.href=jobApplicationUrl(job);posting.target='_blank';posting.rel='noopener noreferrer';}
  else posting.setAttribute('aria-disabled','true');
  actions.append(posting);
  if(!job.application_id){
    for(const [value,label] of [['saved','Save'],['ignored','Skip']]){
      if(job.disposition===value)continue;
      const button=element('button','btn ghost',label);button.type='button';button.addEventListener('click',()=>setJobDisposition(job,value));actions.append(button);
    }
    const mark=element('details','job-confirm');const summary=element('summary','btn ghost','Mark applied');mark.dataset.section='applied';mark.open=expanded.has('applied');
    const label=element('label','','Submission date '),dateInput=element('input','');dateInput.type='date';dateInput.value=localDate();dateInput.max=localDate();label.append(dateInput);
    const submitted=element('button','btn sm primary','Confirm submission');submitted.type='button';submitted.addEventListener('click',async()=>{submitted.disabled=true;try{await jobWrite('/api/jobs/'+job.id+'/applied','POST',{date_applied:dateInput.value});await loadJobs();await loadApplications();toast('Application added to your pipeline.');}catch(e){errorAt('#jobs-error',e.message);submitted.disabled=false;}});
    mark.append(summary,label,submitted);actions.append(mark);
  }else{
    const tracked=element('a','btn ghost','View application');tracked.href='#applications';actions.append(tracked);
  }
  card.append(actions);
  appendJobPosting(card,job,expanded.has('about'));
  card.scrollTop=scrollPosition;
}

document.addEventListener('keydown',event=>{
  if(location.hash!=='#jobs' || event.metaKey || event.ctrlKey || event.altKey || document.querySelector('dialog[open]'))return;
  if(event.target.closest?.('input,textarea,select,[contenteditable="true"]'))return;
  const index=visibleRows.findIndex(j=>j.id===selectedJobId),job=visibleRows[index];
  const key=event.key.toLowerCase();
  if(key==='arrowdown'||key==='j'||key==='arrowup'||key==='k'){
    const step=key==='arrowdown'||key==='j'?1:-1,next=visibleRows[index+step];
    if(!next)return;
    event.preventDefault();selectedJobId=next.id;renderJobs();
    $('#jobs-list').querySelector(`[data-job-id="${next.id}"]`)?.scrollIntoView({block:'nearest'});
  }else if(job && key==='s' && job.disposition!=='saved' && !job.application_id){event.preventDefault();setJobDisposition(job,'saved');}
  else if(job && key==='x' && job.disposition!=='ignored' && !job.application_id){event.preventDefault();setJobDisposition(job,'ignored');}
  else if(job && key==='o' && isSafeLink(jobApplicationUrl(job))){event.preventDefault();window.open(jobApplicationUrl(job),'_blank','noopener,noreferrer');}
});
$('#jobs-keyword').addEventListener('input',renderJobs);
function selectJobTab(tab,jobId=null){
  manualSelection=null;
  jobTab=tab;selectedJobId=jobId??selectedJobId;$('#jobs-filter').value='inbox';
  renderJobs();
}
for(const tab of document.querySelectorAll('[data-job-tab]'))tab.addEventListener('click',()=>selectJobTab(tab.dataset.jobTab));
$('#home-new-today').addEventListener('click',()=>selectJobTab('new-today'));
async function recordJobVisit(){
  if(location.hash!=='#jobs'||jobVisitRecorded)return;
  jobVisitRecorded=true;
  try{const visit=await jobWrite('/api/jobs/visit','POST',{});previousJobVisit=visit.previous_visit;renderJobs();}catch{jobVisitRecorded=false;}
}
window.addEventListener('hashchange',()=>{recordJobVisit();if(location.hash==='#jobs')renderJobs();});recordJobVisit();
$('#jobs-refresh').addEventListener('click',loadJobs);
async function runJobSearch(){
  runRequestPending=true;
  const buttons=[$('#jobs-search'),...document.querySelectorAll('[data-search-now],[data-search-retry]')];
  buttons.forEach(button=>button.disabled=true);
  try{
    const result=await jobWrite('/api/jobs/search','POST',{});
    jobMonitor={...jobMonitor,searching:true};
    toast(result.busy?'A job search is already running.':'Job search and evaluation started.');
  }
  catch(e){errorAt('#jobs-error',e.message);}
  finally{
    runRequestPending=false;
    if(jobMonitor){updateRunStatus();renderJobs();}
    else buttons.forEach(button=>button.disabled=false);
  }
}
$('#jobs-search').addEventListener('click',runJobSearch);
for(const button of document.querySelectorAll('[data-search-now],[data-search-retry]'))button.addEventListener('click',runJobSearch);
const linkedinDialog=$('#linkedin-dialog'),pasteDialog=$('#jobs-paste-dialog');
$('#jobs-linkedin-open').addEventListener('click',()=>{linkedinDialog.showModal();loadLinkedInSearches();});
$('#close-linkedin').addEventListener('click',()=>linkedinDialog.close());
for(const button of document.querySelectorAll('[data-open-paste]'))button.addEventListener('click',()=>{pasteDialog.showModal();pasteDialog.querySelector('input[name="url"]').focus();});
$('#close-paste').addEventListener('click',()=>pasteDialog.close());
$('#jobs-filters-toggle').addEventListener('click',()=>{
  const panel=$('#jobs-more-filters');panel.open=!panel.open;
  $('#jobs-filters-toggle').setAttribute('aria-expanded',String(panel.open));
});
$('#jobs-more-filters').addEventListener('toggle',event=>$('#jobs-filters-toggle').setAttribute('aria-expanded',String(event.currentTarget.open)));
function updateFilterBadge(){
  const changed=$('#jobs-source').value!==''||(!isDiscoveryTab()&&(
    $('#jobs-age').value!=='0'||$('#jobs-min-score').value!=='60'||$('#jobs-filter').value!=='inbox'));
  $('#jobs-filter-badge').hidden=!changed;
}
for(const id of ['jobs-filter','jobs-min-score','jobs-age','jobs-source'])$('#'+id).addEventListener('change',()=>{updateFilterBadge();renderJobs();});
updateFilterBadge();
async function saveMonitor(change){
  errorAt('#jobs-settings-error','');
  try{await jobWrite('/api/jobs/settings','PUT',change);await loadJobs();}catch(e){errorAt('#jobs-settings-error',e.message);}
}
$('#jobs-monitor-toggle').addEventListener('click',()=>{if(jobMonitor)saveMonitor({enabled:!jobMonitor.settings.enabled});});
for(const [id,key] of [['jobs-daily-time','daily_time'],['jobs-ai-limit','evaluation_limit'],['jobs-today-limit','today_limit']]){
  $('#'+id).addEventListener('change',event=>{
    const {value}=event.target;
    saveMonitor({[key]:key==='daily_time'?value:Number(value)});
  });
}
$('#jobs-import-button').addEventListener('click',async()=>{errorAt('#jobs-import-error','');try{const data=JSON.parse($('#jobs-import-json').value);const result=await jobWrite('/api/jobs/import','POST',data);toast(`${result.added} new · ${result.updated} updated · ${result.invalid} invalid`);await loadJobs();}catch(e){errorAt('#jobs-import-error',e.message);}});
const linkedInLinks=$('#jobs-linkedin-links');
let linkedInOpening=0;
// Every opening of the window asks again, and an answer is written only while that opening is still on the screen.
async function loadLinkedInSearches(){
  const opening=++linkedInOpening,current=()=>opening===linkedInOpening&&linkedinDialog.open;
  linkedInLinks.replaceChildren();
  try{
    const searches=await api('/api/jobs/linkedin-searches');
    if(!current())return;
    const groups=[];
    for(const [group,name] of [['P1','Best fit'],['P2','Wider'],['P3','Second technology']]){
      const list=element('ul','');
      for(const search of searches.filter(item=>item.group===group)){
        const place=search.location+(search.work_mode?' · '+search.work_mode:'');
        const li=element('li',''),words=element('span','',search.keywords+' '),link=element('a','btn sm','Open');
        words.append(element('span','subtle','· '+place));
        link.href=search.url;link.target='_blank';link.rel='noopener noreferrer';
        link.setAttribute('aria-label',`Open ${search.keywords} · ${place} on LinkedIn`);
        li.append(words,link);list.append(li);
      }
      if(list.childElementCount)groups.push(element('h3','',name),list);
    }
    linkedInLinks.replaceChildren(...groups.length?groups:[element('p','','No searches yet. Set your role and your places first.')]);
  }catch(e){if(current())linkedInLinks.textContent=e.message;}
}
$('#jobs-manual-form').addEventListener('submit',async event=>{
  event.preventDefault();
  const form=event.currentTarget,button=form.querySelector('button[type="submit"]'),status=$('#jobs-manual-status');
  const submittedAt=Date.now();
  button.disabled=true;
  try{
    const result=await jobWrite('/api/jobs/manual','POST',Object.fromEntries(new FormData(form)));
    const place={saved:'the Saved tab',applied:'the Applied tab',ignored:'the Skipped filter'}[result.job.disposition]||'the All new tab';
    const evaluation=result.queued?' Claude is evaluating it in the background. Top matches shows the highest-ranked jobs.':
      (result.warnings[0]?` ${result.warnings[0]}`:'');
    status.textContent=`Find this job in ${place}.${evaluation}`;
    manualEvaluation=result.queued?{id:result.id,place,started:submittedAt}:null;
    jobRows=[result.job,...jobRows.filter(job=>job.id!==result.id)];
    selectedJobId=manualSelection=result.id;
    form.reset();pasteDialog.close();location.hash='#jobs';renderJobs();
    if(matchMedia('(max-width: 850px)').matches)$('#jobs-detail').scrollIntoView({behavior:'smooth',block:'start'});
    await loadJobs();
  }catch(e){status.textContent=e.message;}
  finally{button.disabled=false;}
});
$('#jobs-notifications').addEventListener('click',async()=>{
  if(!('Notification' in window))return;
  try{await Notification.requestPermission();}catch{}
  renderJobNotifications();
});
let statusPollBusy=false;
async function pollRunStatus(){
  if(statusPollBusy||jobsLoading||runRequestPending)return;
  statusPollBusy=true;
  try{
    const previous=jobMonitor;
    const status=await api('/api/jobs/status');
    if(jobsLoading||runRequestPending||jobMonitor!==previous)return;
    if(!status.searching&&(!previous||previous.searching||(jobsLoadedDay&&jobsLoadedDay!==localDay(Date.now()))||
        status.waiting_for_setup!==previous.waiting_for_setup||status.last_result?.finished_at!==previous.last_result?.finished_at)){
      await loadJobs();
    }else if(status.searching&&!previous?.searching){
      jobMonitor=status;
      updateRunStatus();
      renderJobs();
    }
  }catch{}
  finally{statusPollBusy=false;}
}
setInterval(pollRunStatus,5000);
setInterval(()=>{if(location.hash==='#jobs'&&!jobMonitor?.searching&&!runRequestPending)loadJobs();},30000);
loadJobs();
document.addEventListener('settings-saved',loadJobs);

$('#jobs-auto-prepare').addEventListener('change',async event=>{
  errorAt('#jobs-settings-error','');
  try{await jobWrite('/api/jobs/settings','PUT',{auto_prepare:event.target.checked});}
  catch(e){errorAt('#jobs-settings-error',e.message);await loadJobs();}
});

let preparationQueueTimer=null;
let preparationQueueWasActive=false;
async function loadPreparationQueue(){
  clearTimeout(preparationQueueTimer);
  try{
    const queue=await api('/api/jobs/preparation/queue');
    preparationQueue=queue;
    const progress=$('#jobs-prepare-progress');
    const active=queue.some(item=>['queued','running'].includes(item.status));
    const labels={queued:'Queued',running:'Working',done:'Ready to review',failed:'Failed',needs_info:'Needs your answer'};
    progress.replaceChildren(...queue.map(item=>element('li','',
      [item.company+' · '+item.title,labels[item.status],item.stage].filter(Boolean).join(' · '))));
    const toggle=$('#jobs-prepared-count'),expanded=toggle.getAttribute('aria-expanded')==='true';
    toggle.disabled=!queue.length;
    toggle.setAttribute('aria-expanded',String(expanded&&queue.length>0));
    renderPreparationCounts();renderJobs();
    if(active)preparationQueueTimer=setTimeout(loadPreparationQueue,3000);
    if(!active && preparationQueueWasActive)loadJobs();
    preparationQueueWasActive=active;
  }catch(e){errorAt('#jobs-error',e.message);}
}
$('#jobs-prepared-count').addEventListener('click',event=>{
  const expanded=event.currentTarget.getAttribute('aria-expanded')!=='true';
  event.currentTarget.setAttribute('aria-expanded',String(expanded));
  $('#jobs-prepare-progress').hidden=!expanded;
});
$('#jobs-prepare-all').addEventListener('click',async()=>{
  const button=$('#jobs-prepare-all');button.disabled=true;
  try{
    const result=await jobWrite('/api/jobs/preparation/queue','POST',{});
    if(result.busy)toast('A preparation is already running.');
    await loadPreparationQueue();
    if(typeof loadPreparation==='function')loadPreparation();
  }catch(e){errorAt('#jobs-error',e.message);button.disabled=false;}
});
