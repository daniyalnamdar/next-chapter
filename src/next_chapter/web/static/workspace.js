const views={dashboard:'Today',jobs:'Matches',applications:'Applications',connect:'Connect',prep:'Prep',report:'Weekly report',news:'News',settings:'Settings'};
let activities=[], tasks=[], dailyDate=null, activityEditing=null, activityKind=null;
let calendarPending=false, calendarStatus={};
let activityApplicationId=null;

function navigate(){
  if(location.hash==='#interviews'){location.replace('#applications');return;}
  if(['#networking','#applications/networking'].includes(location.hash)){location.replace('#connect');return;}
  const hash=location.hash.slice(1);
  const view=hash.startsWith('applications/')?'applications':hash.startsWith('prep/')?'prep':hash.startsWith('settings/')?'settings':hash in views?hash:'dashboard';
  // Settings opens its tab here, and shows the set-up page in place of Home until the set-up is finished.
  const page=typeof Settings==='undefined'?view:Settings.open(view,hash);
  document.querySelectorAll('.view').forEach(node=>node.hidden=node.id!==`view-${page}`);
  document.querySelectorAll('[data-view]').forEach(node=>{const active=node.dataset.view===view;node.classList.toggle('active',active);if(active)node.setAttribute('aria-current','page');else node.removeAttribute('aria-current');});
  const title=page==='setup'?'Set up':views[view];
  $('#breadcrumb').textContent=title;document.title=`Next Chapter · ${title}`;
  if(view==='report')loadReport();
  if(view==='news')loadNews();
  if(view==='jobs' && typeof loadJobs==='function')loadJobs();
  if(typeof Connect!=='undefined')Connect.navigate(view==='connect'?hash:null);
  if(typeof Prep!=='undefined')Prep.navigate(view==='prep'?hash:null);
}
window.addEventListener('hashchange',navigate);

let readingPending=false, readingAgain=false;
async function loadDaily(force=false){
  if(readingPending)return;readingPending=true;$('#reading-refresh').disabled=true;
  try{
    const result=await api(force?'/api/daily/refresh':'/api/daily',force?{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}:{});dailyDate=result.date;
    if(readingAgain)return;  // The verse was switched while this answer was on its way; the next one counts.
    $('#daily-quote').textContent=result.quote?.text || 'Your daily encouragement will return when the local quotes file is ready.';
    $('#quote-author').textContent=result.quote?.author || 'Daily encouragement';
    const fetched=result.quote?.provider==='ZenQuotes';  // A quote from content/quotes.json says nothing about fetching.
    $('#quote-source').hidden=$('#quote-dot').hidden=!fetched;
    const freshness=item=>item?.mode==='local fallback'?'Offline starter · online source unavailable':item?.fetched_date?`${item.stale?'Saved reading':'Fetched online'} · ${formatDate(item.fetched_date)}`:'Offline starter';
    $('#quote-freshness').textContent=fetched?freshness(result.quote):'';
    // The answer has a poem, also an empty one, only when the verse is switched on in Settings.
    $('#verse-card').hidden=result.poem===undefined;
    $('#daily-poem').textContent=result.poem?.text || 'شعر امروز در دسترس نیست.';
    $('#poem-credit').textContent=[result.poem?.author,result.poem?.work].filter(Boolean).join(' · ');
    const poemLink=isSafeLink(result.poem?.source)?result.poem.source:'';
    $('#poem-author').hidden=!poemLink;
    if(poemLink)$('#poem-author').href=poemLink;else $('#poem-author').removeAttribute('href');
    $('#poem-freshness').textContent=freshness(result.poem);
    errorAt('#daily-error',result.errors.join(' '));
  }catch(error){errorAt('#daily-error',`Daily reading could not be loaded. ${error.message}`);}
  finally{
    readingPending=false;$('#reading-refresh').disabled=false;
    if(readingAgain){readingAgain=false;loadDaily();}
  }
}
$('#reading-refresh').addEventListener('click',()=>loadDaily(true));
// Called by the switch in Settings: off takes the card away at once, and Home is read again without a reload.
function chooseVerse(on){
  if(!on)$('#verse-card').hidden=true;
  if(readingPending)readingAgain=true;else loadDaily();
}
function isSafeLink(value){try{const url=new URL(value);return ['https:','http:'].includes(url.protocol);}catch{return false;}}

function metric(label,value,detail=''){const card=element('article','kpi');const amount=element('strong','',value);if(Number(value)===0||value==='0/0')amount.classList.add('zero');card.append(element('span','',label),amount,element('small','',detail));return card;}
function renderDashboard(){
  const total=state.rows.length;
  const today=localDate(), start=weekStart(today), endDate=new Date(weekStart(today)+'T12:00:00');
  endDate.setDate(endDate.getDate()+6);
  const end=[endDate.getFullYear(),String(endDate.getMonth()+1).padStart(2,'0'),String(endDate.getDate()).padStart(2,'0')].join('-');
  const shortDate=value=>new Date(value+'T12:00:00').toLocaleDateString('en-GB',{month:'short',day:'numeric'});
  const applied=state.rows.filter(row=>row.date_applied>=start&&row.date_applied<=end).length;
  const active=state.rows.filter(row=>['Applied','Screening','Interview'].includes(row.status)).length;
  $('#home-applied-count').textContent=applied;
  $('#home-week-range').textContent=shortDate(start)+' – '+shortDate(end);
  $('#home-active-count').textContent=active;
  $('#home-tracked-count').textContent='of '+total+' tracked';
  const groups=[
    ['Applied',state.rows.filter(row=>row.status==='Applied').length,'pipeline-applied'],
    ['Screening',state.rows.filter(row=>row.status==='Screening').length,'pipeline-screening'],
    ['Interview',state.rows.filter(row=>row.status==='Interview').length,'pipeline-interview'],
    ['No response',state.rows.filter(row=>row.status==='No response').length,'pipeline-no-response'],
    ['Offer',state.rows.filter(row=>row.status==='Offer').length,'pipeline-offer'],
    ['Rejected',state.rows.filter(row=>row.status==='Rejected').length,'pipeline-rejected'],
  ];
  $('#application-pipeline-total').textContent=total+' tracked';
  const bar=$('#application-pipeline-bar');
  bar.replaceChildren(...groups.filter(([,count])=>count).map(([,count,klass])=>{const piece=element('i',klass);piece.style.width=(total?count/total*100:0)+'%';return piece;}));
  $('#application-pipeline-legend').replaceChildren(...groups.map(([label,count,klass])=>{const item=element('span');item.append(element('i',klass),document.createTextNode(label),element('b',count?'':'zero',String(count)));return item;}));
}
document.addEventListener('applications-updated',renderDashboard);

function timeText(value){const parsed=new Date(value);return Number.isNaN(parsed.getTime())?'':parsed.toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit',hourCycle:'h23'});}
function taskProgress(){const done=tasks.filter(t=>t.done).length;$('#task-count').textContent=`${done} / ${tasks.length} done`;$('#task-progress').style.width=`${tasks.length?done/tasks.length*100:0}%`;const track=$('.task-progress');track.setAttribute('aria-valuemin','0');track.setAttribute('aria-valuemax',String(tasks.length));track.setAttribute('aria-valuenow',String(done));}
function renderTasks(){
  const list=$('#today-tasks');list.replaceChildren();taskProgress();
    if(!tasks.length){const box=element('div','empty-message');box.append(element('h3','','No tasks for this date'),element('p','',calendarStatus.connected?'No events are scheduled. Refresh to check Google Calendar for changes.':'Connect Google Calendar to import checkable events.'));list.append(box);return;}
  const ordered=tasks.slice().sort((a,b)=>Number(!a.all_day)-Number(!b.all_day)||String(a.start).localeCompare(String(b.start)));
  let nowLineAdded=false;
  const addNowLine=()=>{if(!nowLineAdded){const line=element('div','now-line');line.append(element('span','','Now'));list.append(line);nowLineAdded=true;}};
  for(const task of ordered){
    const taskStart=new Date(task.start);
    if(selectedDashboardDate===localDate()&&!task.all_day&&!Number.isNaN(taskStart.getTime())&&taskStart.getTime()>Date.now())addNowLine();
    const row=element('article','task-row'+(task.done?' complete':''));const checkbox=element('input','task-check');checkbox.type='checkbox';checkbox.checked=task.done;checkbox.setAttribute('aria-label',`Mark ${task.title} complete`);
    checkbox.dataset.taskKey=task.key;checkbox.disabled=typeof taskWrites!=='undefined' && taskWrites.has(task.key);
    const detail=element('div','task-detail');const title=element('label','task-title',task.title);checkbox.id='task-'+task.key;title.htmlFor=checkbox.id;
    detail.append(title);row.append(element('time','task-clock',task.all_day?'All day':timeText(task.start)),checkbox,detail);
    const note=task.description?.trim();if(note)detail.append(element('p','task-description',note));
    list.append(row);
    checkbox.addEventListener('change',async()=>{
      try{await setTaskCompletion(task.key,checkbox.checked);errorAt('#task-error','');}
      catch(error){errorAt('#task-error',error.message);}
    });
  }
  if(selectedDashboardDate===localDate()&&!nowLineAdded)addNowLine();
}
function renderConnection(status){
  $('#calendar-connect').textContent=status.connected?'Update connection':'Connect Google Calendar';
  $('#calendar-connection-status').textContent=status.connected?(status.last_synced?'Google Calendar · read-only':'Google Calendar · awaiting first sync'):'Google Calendar not connected';
  $('#calendar-refresh').title=status.connected?'Refresh from Google':'Refresh calendar';
  $('#calendar-refresh').setAttribute('aria-label',$('#calendar-refresh').title);
}
async function refreshCalendar(force=true){
  if(calendarPending)return;calendarPending=true;$('#calendar-refresh').disabled=true;
  try{const result=await api('/api/calendar/refresh',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({force})});calendarStatus=result;renderConnection(result);await loadSelectedTasks();document.dispatchEvent(new Event('calendar-synced'));$('#calendar-warning').textContent=result.warning || '';$('#calendar-warning').hidden=!result.warning;$('#calendar-updated').textContent=result.last_synced?'Synced '+formatTimestamp(result.last_synced):result.updated_at?'Local snapshot '+formatTimestamp(result.updated_at):'No calendar sync recorded.';errorAt('#task-error','');}
  catch(error){errorAt('#task-error',error.message);}
  finally{calendarPending=false;$('#calendar-refresh').disabled=false;}
}
$('#calendar-refresh').addEventListener('click',()=>refreshCalendar(true));
$('#calendar-connect').addEventListener('click',()=>{$('#calendar-form').reset();errorAt('#calendar-form-error','');$('#calendar-dialog').showModal();$('#calendar-url').focus();});
$('#close-calendar').addEventListener('click',()=>$('#calendar-dialog').close());
$('#cancel-calendar').addEventListener('click',()=>$('#calendar-dialog').close());
$('#calendar-form').addEventListener('submit',async event=>{
  event.preventDefault();if($('#save-calendar').disabled)return;$('#save-calendar').disabled=true;errorAt('#calendar-form-error','');
  try{const result=await api('/api/calendar/connection',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:$('#calendar-url').value.trim()})});$('#calendar-form').reset();$('#calendar-dialog').close();renderConnection(result);toast('Private feed saved. Syncing your calendar…');await refreshCalendar(true);}
  catch(error){errorAt('#calendar-form-error',error.message);}
  finally{$('#save-calendar').disabled=false;}
});

const activityLabels={interview:'interview round',leetcode:'problem',system_design:'topic',networking:'contact'};
async function loadActivities(){
  try{const data=await api('/api/activities');activities=data.items;document.dispatchEvent(new Event('news-activities-loaded'));renderApplicationDetails();renderDashboard();if(typeof Prep!=='undefined')Prep.setActivities(activities);errorAt('#workspace-error','');}
  catch(error){errorAt('#workspace-error',`Could not load activity logs. ${error.message}`);}
}
function field(label,name,{type='text',required=false,value='',options=null,full=false}={}){
  const wrapper=element('label',full?'full':'',label+(required?' *':''));
  const input=element(options?'select':type==='textarea'?'textarea':'input');input.name=name;
  if(options){for(const option of options){const item=element('option','',typeof option==='object'?option.label:option);item.value=typeof option==='object'?option.value:option;input.append(item);}}
  else if(type==='textarea'){input.rows=3;input.maxLength=20000;}
  else{input.type=type;if(type==='text')input.maxLength=500;}
  input.required=required;
  if(type==='checkbox'){input.checked=Boolean(value);wrapper.classList.add('checkbox-label');}else input.value=value;
  wrapper.append(input);$('#activity-fields').append(wrapper);return input;
}
function openActivity(kind,row=null,applicationId=null){
  activityApplicationId=row?.application_id ?? applicationId;
  activityKind=kind;activityEditing=row?.id??null;$('#activity-fields').replaceChildren();errorAt('#activity-error','');
  $('#activity-title').textContent=`${row?'Edit':'Add'} ${activityLabels[kind]}`;
  if(activityApplicationId){const application=state.rows.find(a=>a.id===activityApplicationId);$('#activity-fields').append(element('p','full subtle',`${application?.company || ''} · ${application?.role || ''}`));}
  field({interview:'Round (phone screen, technical, onsite…)',networking:'Person / company',leetcode:'Problem name',system_design:'Topic'}[kind],'name',{required:true,value:row?.name||'',full:true});
  const dateField=field(kind==='interview'?'Interview date':'Date','date',{required:true,type:'date',value:row?.date||localDate()});
  if(kind!=='interview')dateField.max=localDate();
  if(kind==='interview'){field('Time (optional)','time',{type:'time',value:row?.time||''});field('Interviewer notes','notes',{type:'textarea',full:true,value:row?.notes||''});field('Post-interview reflection','reflection',{type:'textarea',full:true,value:row?.reflection||''});}
  if(kind==='networking'){field('Platform','platform',{value:row?.platform||''});field('Note','note',{type:'textarea',full:true,value:row?.note||''});}
  if(kind==='leetcode'){field('Topic tag (optional)','topic',{value:row?.topic||''});field('Difficulty (optional)','difficulty',{options:[{label:'Add later',value:''},'Easy','Medium','Hard'],value:row?.difficulty||''});field('Problem link','problem_url',{type:'url',full:true,value:row?.problem_url||''});field('Solution / notes link','solution_url',{type:'url',full:true,value:row?.solution_url||''});field('Needs review','needs_review',{type:'checkbox',value:row?.needs_review||false});}
  if(kind==='system_design'){field('Confidence (optional)','confidence',{options:[{label:'Add later',value:''},'1','2','3','4','5'],value:row?.confidence||''});field('Resource link','resource_url',{type:'url',full:true,value:row?.resource_url||''});field('Notes / resources','notes',{type:'textarea',full:true,value:row?.notes||''});}
  $('#activity-dialog').showModal();$('#activity-fields input, #activity-fields select').focus();
}
document.querySelectorAll('[data-add-activity]').forEach(button=>button.addEventListener('click',()=>openActivity(button.dataset.addActivity)));
$('#close-activity').addEventListener('click',()=>$('#activity-dialog').close());$('#cancel-activity').addEventListener('click',()=>$('#activity-dialog').close());
$('#activity-form').addEventListener('submit',async event=>{
  event.preventDefault();const button=$('#save-activity');if(button.disabled)return;button.disabled=true;errorAt('#activity-error','');
  const payload={...Object.fromEntries(new FormData(event.target)),kind:activityKind};
  if(['interview','networking'].includes(activityKind))payload.application_id=activityApplicationId;
  if(activityKind==='system_design')payload.confidence=payload.confidence?Number(payload.confidence):null;
  if(activityKind==='leetcode')payload.needs_review=event.target.elements.needs_review.checked;
  try{const record=await api(`/api/activities${activityEditing?'/'+activityEditing:''}`,{method:activityEditing?'PUT':'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});$('#activity-dialog').close();toast(`${activityLabels[activityKind][0].toUpperCase()+activityLabels[activityKind].slice(1)} saved.`);await loadActivities();loadReport(true);}
  catch(error){errorAt('#activity-error',error.message);}finally{button.disabled=false;}
});

function weekStart(day){const d=new Date(day+'T12:00:00');d.setDate(d.getDate()-((d.getDay()+6)%7));return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;}

async function rollover(){if(dailyDate && dailyDate!==localDate()){$('#today').textContent=new Date().toLocaleDateString('en-GB',{weekday:'short',month:'short',day:'numeric',year:'numeric'});loadDaily();refreshCalendar();loadNews();loadApplications();loadActivities();loadReport(true);}}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)rollover();});setInterval(rollover,60000);
navigate();loadDaily();loadActivities();refreshCalendar(false);loadReport(true);loadNews();
