let agendaWeek=weekStart(localDate()),agendaTasks=[],agendaRequest=0,agendaView='week';
const taskWrites=new Set();
function offsetDate(day,offset){const date=new Date(day+'T12:00:00');date.setDate(date.getDate()+offset);return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;}
function gymTask(task){return task.category==='gym'||/\b(gym|workout|fitness)\b|باشگاه|ورزش/i.test(task.title);}
function markAgendaDate(){
  document.querySelectorAll('[data-agenda-date]').forEach(heading=>{
    const picked=heading.dataset.agendaDate===selectedDashboardDate;
    heading.setAttribute('aria-pressed',String(picked));
    heading.parentElement.classList.toggle('is-selected',picked);
  });
}
function renderAgenda(){
  $('#agenda-range').textContent=`${formatDate(agendaWeek)} – ${formatDate(offsetDate(agendaWeek,6))}`;
  const grid=$('#agenda-days');grid.replaceChildren();
  const today=localDate();
  for(let offset=0;offset<7;offset++){
    const day=offsetDate(agendaWeek,offset),rows=agendaTasks.filter(task=>task.day===day),done=rows.filter(task=>task.done).length;
    const column=element('section','agenda-day'+(day===today?' is-today':''));
    const heading=element('button','agenda-day-heading',new Date(day+'T12:00:00').toLocaleDateString('en-GB',{weekday:'long',day:'numeric'}));
    heading.type='button';
    heading.dataset.agendaDate=day;
    heading.setAttribute('aria-label',formatDate(day));
    if(day===today){
      heading.setAttribute('aria-current','date');
      heading.append(element('span','agenda-today','Today'));
    }
    heading.addEventListener('click',()=>selectDashboardDate(day));

    const events=element('div','agenda-events');
    if(!rows.length)events.append(element('p','agenda-empty','No saved events'));
    for(const task of rows){
      const row=element('article','agenda-event'+(task.done?' complete':'')+(gymTask(task)?' gym-event':''));
      const checkbox=element('input','task-check');
      checkbox.type='checkbox';
      checkbox.checked=task.done;
      checkbox.disabled=taskWrites.has(task.key);
      checkbox.dataset.taskKey=task.key;
      checkbox.id='agenda-task-'+task.key;
      checkbox.setAttribute('aria-label',`Mark ${task.title} complete on ${formatDate(day)}`);
      checkbox.addEventListener('change',async()=>{
        try{await setTaskCompletion(task.key,checkbox.checked);errorAt('#agenda-error','');}
        catch(error){errorAt('#agenda-error',error.message);}
      });
      const detail=element('div');
      const label=element('label','',task.title);
      label.htmlFor=checkbox.id;
      const time=task.all_day?'All day':`${timeText(task.start)} – ${timeText(task.end)}`;
      detail.append(label,element('p','agenda-event-time',time));
      row.append(checkbox,detail);
      events.append(row);
    }
    const summary=element('p','agenda-count',`${rows.length} task${rows.length===1?'':'s'} · ${done} done`);
    column.append(heading,events,summary);
    grid.append(column);
  }
  markAgendaDate();
}
function showAgendaWeek(week){
  agendaWeek=week;
  agendaTasks=[];
  renderAgenda();
  return loadAgenda();
}
function syncAgendaDate(day){
  const week=weekStart(day);
  if(week!==agendaWeek)showAgendaWeek(week);
  else markAgendaDate();
}
async function loadAgenda(){
  const sequence=++agendaRequest,requested=agendaWeek;
  $('#agenda-days').setAttribute('aria-busy','true');
  try{const result=await api('/api/tasks/week?date='+requested);if(sequence!==agendaRequest)return;agendaTasks=result.tasks;renderAgenda();errorAt('#agenda-error','');}
  catch(error){if(sequence===agendaRequest)errorAt('#agenda-error',error.message);}
  finally{if(sequence===agendaRequest)$('#agenda-days').removeAttribute('aria-busy');}
}
function showAgendaView(view){
  agendaView=view;
  $('#agenda-week-view').hidden=view!=='week';$('#agenda-month-view').hidden=view!=='month';
  document.querySelectorAll('[data-agenda-view]').forEach(button=>{const active=button.dataset.agendaView===view;button.classList.toggle('on',active);button.setAttribute('aria-pressed',String(active));});
}
async function setTaskCompletion(key,done){
  if(taskWrites.has(key))return;
  taskWrites.add(key);
  document.querySelectorAll('[data-task-key]').forEach(input=>{if(input.dataset.taskKey===key)input.disabled=true;});
  try{
    const record=await api('/api/tasks/'+key,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({done})});
    tasks=tasks.map(task=>task.key===key?record:task);agendaTasks=agendaTasks.map(task=>task.key===key?record:task);
    loadReport(true);
  }finally{
    taskWrites.delete(key);renderTasks();renderAgenda();
  }
}
for(const [id,offset] of [['agenda-prev',-7],['agenda-next',7]])$('#'+id).addEventListener('click',()=>showAgendaWeek(offsetDate(agendaWeek,offset)));
$('#agenda-current').addEventListener('click',()=>showAgendaWeek(weekStart(localDate())));
document.querySelectorAll('[data-agenda-view]').forEach(button=>button.addEventListener('click',()=>showAgendaView(button.dataset.agendaView)));
document.addEventListener('calendar-synced',loadAgenda);
showAgendaView(agendaView);renderAgenda();loadAgenda();
