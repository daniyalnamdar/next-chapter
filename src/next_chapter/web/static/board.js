let selectedDashboardDate=localDate();
let displayedMonth=new Date(selectedDashboardDate+'T12:00:00');
displayedMonth.setDate(1);
let noteBusy=false,dayLoading=false,dayRequest=0,noteItems=[];
const noteDrafts=new Map();
let noteDone=false;

function calendarDate(day){return `${displayedMonth.getFullYear()}-${String(displayedMonth.getMonth()+1).padStart(2,'0')}-${String(day).padStart(2,'0')}`;}
function renderMonth(){
  $('#month-label').textContent=displayedMonth.toLocaleDateString('en-GB',{month:'long',year:'numeric'});
  const grid=$('#month-days');grid.replaceChildren();
  const offset=(displayedMonth.getDay()+6)%7;
  for(let i=0;i<offset;i++)grid.append(element('span'));
  const count=new Date(displayedMonth.getFullYear(),displayedMonth.getMonth()+1,0).getDate();
  for(let day=1;day<=count;day++){
    const value=calendarDate(day),button=element('button',value===localDate()?'today':'',day);
    button.type='button';button.setAttribute('aria-label',formatDate(value));button.setAttribute('aria-pressed',String(value===selectedDashboardDate));
    if(value===localDate())button.setAttribute('aria-current','date');
    button.addEventListener('click',()=>selectDashboardDate(value));grid.append(button);
  }
}
async function loadSelectedTasks(){
  const day=selectedDashboardDate;
  const result=await api('/api/tasks?date='+day);
  if(day!==selectedDashboardDate)return;
  tasks=result.tasks;renderTasks();
  const heading=$('.today-panel h2');heading.firstChild.textContent=day===localDate()?'Today ':formatDate(day)+' ';
  if(!tasks.length)$('#today-tasks').replaceChildren(element('p','empty-message','No saved schedule for this date. Refresh Google Calendar to import available events.'));
}
function lockNotes(locked){
  $('#note-add-text').disabled=locked;$('#note-add-button').disabled=locked;$('#daily-note-done').disabled=locked;
  document.querySelectorAll('#daily-note-items button, #daily-note-items input').forEach(node=>node.disabled=locked);
}
function renderNoteItems(){
  const list=$('#daily-note-items');list.replaceChildren();
  if(!noteItems.length)list.append(element('p','subtle note-empty','No notes for this date.'));
  for(const item of noteItems){
    const row=element('div','note-item'+(item.done?' complete':''));
    const checkbox=element('input','task-check');checkbox.type='checkbox';checkbox.checked=item.done;checkbox.id='note-item-'+item.id;
    const label=element('label','note-item-text',item.text);label.htmlFor=checkbox.id;
    const remove=element('button','note-delete');remove.type='button';remove.title='Delete note';remove.setAttribute('aria-label','Delete note: '+item.text);const addIcon=()=>remove.append(icon('i-close'));if(typeof icon==='function')addIcon();else document.addEventListener('DOMContentLoaded',addIcon,{once:true});
    checkbox.addEventListener('change',()=>changeNote(item,{done:checkbox.checked}));
    remove.addEventListener('click',()=>changeNote(item,null));
    row.append(checkbox,label,remove);list.append(row);
  }
}
async function changeNote(item,change){
  if(noteBusy||dayLoading)return;noteBusy=true;lockNotes(true);
  try{
    const result=await api('/api/daily-notes/'+selectedDashboardDate+'/items/'+item.id,{method:change?'PATCH':'DELETE',headers:{'Content-Type':'application/json'},body:JSON.stringify(change||{})});
    noteItems=change?noteItems.map(row=>row.id===item.id?result:row):noteItems.filter(row=>row.id!==item.id);
    $('#daily-note-status').textContent=change?'Saved locally':'Note removed';
  }catch(error){$('#daily-note-status').textContent='Not saved: '+error.message;}
  finally{noteBusy=false;renderNoteItems();lockNotes(false);}
}
async function selectDashboardDate(day){
  if(noteBusy||dayLoading)return;
  selectedDashboardDate=day;
  displayedMonth=new Date(day.slice(0,7)+'-01T12:00:00');
  renderMonth();
  syncAgendaDate(day);
  await loadDashboardDay();
}
async function loadDashboardDay(){
  const sequence=++dayRequest;dayLoading=true;lockNotes(true);$('#daily-note-done').checked=false;
  $('#note-date').textContent=formatDate(selectedDashboardDate);$('#daily-note-status').textContent='Loading…';
  $('#note-add-text').value=noteDrafts.get(selectedDashboardDate)||'';noteItems=[];renderNoteItems();
  try{
    const [note,result]=await Promise.all([api('/api/daily-notes/'+selectedDashboardDate),api('/api/daily-notes/'+selectedDashboardDate+'/items'),loadSelectedTasks()]);
    if(sequence!==dayRequest)return;
    noteItems=result.items;renderNoteItems();noteDone=note.done;$('#daily-note-done').checked=noteDone;
    $('#daily-note-status').textContent=noteDrafts.get(selectedDashboardDate)?'Draft kept for this date · Enter to add':'Saved on this computer';
    lockNotes(false);
  }catch(error){$('#daily-note-status').textContent='Could not load this day. Select its date to retry.';errorAt('#task-error',error.message);}
  finally{if(sequence===dayRequest)dayLoading=false;}
}
$('#note-add-text').addEventListener('input',()=>{noteDrafts.set(selectedDashboardDate,$('#note-add-text').value);$('#daily-note-status').textContent='Press Enter to add';});
$('#note-add-form').addEventListener('submit',async event=>{
  event.preventDefault();const text=$('#note-add-text').value.trim();if(!text||noteBusy||dayLoading)return;
  noteBusy=true;lockNotes(true);
  try{
    const item=await api('/api/daily-notes/'+selectedDashboardDate+'/items',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text})});
    noteItems.push(item);noteDrafts.delete(selectedDashboardDate);$('#note-add-text').value='';renderNoteItems();$('#daily-note-status').textContent='Note added';
  }catch(error){$('#daily-note-status').textContent='Not saved: '+error.message;}
  finally{noteBusy=false;lockNotes(false);$('#note-add-text').focus();}
});
$('#daily-note-done').addEventListener('change',async()=>{
  const checkbox=$('#daily-note-done');
  if(noteBusy||dayLoading){checkbox.checked=noteDone;return;}
  noteBusy=true;lockNotes(true);
  try{await api('/api/daily-notes/'+selectedDashboardDate,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({done:checkbox.checked})});noteDone=checkbox.checked;$('#daily-note-status').textContent='Reflection saved';}
  catch(error){checkbox.checked=noteDone;$('#daily-note-status').textContent='Not saved: '+error.message;}
  finally{noteBusy=false;lockNotes(false);}
});
window.addEventListener('beforeunload',event=>{if([...noteDrafts.values()].some(value=>value.trim())){event.preventDefault();event.returnValue='';}});
for(const [id,direction] of [['month-prev',-1],['month-next',1]])$('#'+id).addEventListener('click',()=>{displayedMonth.setMonth(displayedMonth.getMonth()+direction);renderMonth();});
$('#select-today').addEventListener('click',()=>selectDashboardDate(localDate()));
renderMonth();loadDashboardDay();
