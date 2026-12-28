const $ = (selector) => document.querySelector(selector);
const rejectionStages = {cv_screen:'CV screen',after_interview:'After interview',unknown:'Unknown'};
const state = { rows: [], status: '', query: '', sort: 'date_applied', direction: 'desc', editing: null, loading: false };
const expandedApplications = new Set();
const form = $('#application-form');
const dialog = $('#application-dialog');
const localDate = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`; };
const formatDate = value => value ? new Date(value+'T12:00:00').toLocaleDateString('en-GB', {month:'short', day:'numeric', year:'numeric'}) : '—';
// No time zone is named: the browser's own is the computer's, as on the server.
const formatTimestamp = value => new Date(value).toLocaleString('en-GB', {
  day:'numeric', month:'short', year:'numeric',
  hour:'2-digit', minute:'2-digit', hourCycle:'h23',
});
$('#today').textContent = new Date().toLocaleDateString('en-GB', {weekday:'short', month:'short', day:'numeric', year:'numeric'});

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Something went wrong. Please try again.');
  return data;
}
function element(tag, className, text) { const node=document.createElement(tag); if(className) node.className=className; if(text!==undefined) node.textContent=text; return node; }
// A hint that names Settings links to the tab it means. The address comes from this list, never from the message.
const settingsTabs = [[/your role/, 'role'], [/where you live/, 'where'], [/your profile/, 'you'], [/search criteria/, 'search']];
function linkSettings(node, message) {
  const [before, ...after]=String(message).split('in Settings');
  if(!after.length){node.textContent=message;return node;}
  const tab=settingsTabs.find(([words])=>words.test(message))?.[1], link=element('a','','Settings');
  link.href='#settings'+(tab?'/'+tab:'');
  node.replaceChildren(before+'in ',link,after.join('in Settings'));return node;
}
function errorAt(selector, message) { const node=linkSettings($(selector),message); node.hidden=!message; }
let toastTimer;
function toast(message) { $('#toast').textContent=message; $('#toast').hidden=false; clearTimeout(toastTimer); toastTimer=setTimeout(()=>$('#toast').hidden=true,3500); }

function applicationResponseRate(rows) {
  return rows.length ? `${Math.round(rows.filter(row=>['Screening','Interview','Offer'].includes(row.status)).length/rows.length*100)}%` : '—';
}

function render() {
  const total=state.rows.length;
  $('#total-stat').textContent=total;
  $('#nav-count').textContent=total;
  $('#active-stat').textContent=state.rows.filter(r=>['Applied','Screening','Interview'].includes(r.status)).length;
  $('#response-stat').textContent=applicationResponseRate(state.rows);
  $('#offer-stat').textContent=state.rows.filter(r=>r.status==='Offer').length;
  const query=state.query.toLocaleLowerCase();
  const rows=state.rows.filter(r=>(!state.status || r.status===state.status) && [r.company,r.role,r.note,r.rejection_reason||''].some(s=>s.toLocaleLowerCase().includes(query)));
  rows.sort((a,b)=>{
    const av=a[state.sort], bv=b[state.sort];
    if(av===null || av==='') return bv===null || bv==='' ? 0 : 1;
    if(bv===null || bv==='') return -1;
    const result=typeof av==='number' ? av-bv : av.localeCompare(bv,undefined,{sensitivity:'base'});
    return (state.direction==='asc' ? result : -result) || b.id-a.id;
  });
  $('#result-count').textContent=`${total} application${total===1?'':'s'}`;
  $('#showing').textContent=`Showing ${rows.length} of ${total} application${total===1?'':'s'}`;
  const body=$('#applications-body'); body.replaceChildren();
  for(const row of rows) {
    const tr=element('tr');
    const companyCell=element('td');
    const company=element('div','company-cell');
    company.append(element('span','company-icon',row.company.slice(0,1).toLocaleUpperCase()));
    const info=element('div','company-info');
    const name=element(row.job_url?'a':'span','company-name'+(row.job_url?' job-link':''),row.company);
    if(row.job_url){name.href=row.job_url;name.target='_blank';name.rel='noopener noreferrer';}
    name.title=row.company;
    info.append(name,element('span','company-role',row.role)); info.lastChild.title=row.role;
    if(row.source==='imported')info.append(element('span','subtle','Imported'));
    const expand=element('button','application-expand',expandedApplications.has(row.id)?'Hide details':'Show rounds & contacts');
    expand.setAttribute('aria-expanded',String(expandedApplications.has(row.id)));expand.setAttribute('aria-controls',`application-details-${row.id}`);
    expand.addEventListener('click',()=>{if(expandedApplications.has(row.id))expandedApplications.delete(row.id);else expandedApplications.add(row.id);render();document.querySelector(`[aria-controls="application-details-${row.id}"]`).focus();});
    info.append(expand);company.append(info);companyCell.append(company);tr.append(companyCell,element('td','',formatDate(row.date_applied)));
    const statusKey=row.status==='No response'?'no-response':row.status.toLowerCase();
    const statusCell=element('td'); statusCell.append(element('span','badge status-'+statusKey,row.status));tr.append(statusCell);
    const contact=element('td');contact.textContent=row.days_since_last_contact===null?'No contact yet':row.days_since_last_contact===0?'Today':`${row.days_since_last_contact} day${row.days_since_last_contact===1?'':'s'} ago`;
    if(row.last_contact_date)contact.append(element('span','contact-date',formatDate(row.last_contact_date)));tr.append(contact);
    const note=element('td'); const noteText=element('span','note-preview',row.note || '—');noteText.title=row.note;note.append(noteText);tr.append(note);
    if(row.status==='Rejected'){
      const rejection=[rejectionStages[row.rejection_stage] || 'Unknown',row.rejection_reason].filter(Boolean).join(' · ');
      const text=element('span','note-preview',rejection);text.title=rejection;note.append(text);
    }
    if(row.materials?.job_id){
      const materials=element('button','application-expand',`Materials: ${row.materials.resumes} resume · ${row.materials.letters} letter · ${row.materials.answers} answers`);
      materials.setAttribute('aria-label',`Open ${row.company} application materials`);
      materials.addEventListener('click',()=>openApplicationMaterials(row.id));note.append(materials);
    }
    const actions=element('td');const edit=element('button','edit-button','Edit');edit.setAttribute('aria-label',`Edit ${row.company} application`);edit.addEventListener('click',()=>openForm(row));actions.append(edit);tr.append(actions);body.append(tr);
    const detailRow=element('tr','application-detail-row');detailRow.hidden=!expandedApplications.has(row.id);
    const detailCell=element('td');detailCell.colSpan=6;const panel=element('div','application-details');panel.id=`application-details-${row.id}`;panel.dataset.applicationId=row.id;detailCell.append(panel);detailRow.append(detailCell);body.append(detailRow);
  }
  $('#empty-state').hidden=rows.length>0;
  $('#empty-state h3').textContent=total ? 'No matching applications.' : 'No applications yet.';
  $('#empty-state p').textContent=total ? 'Try another search or status.' : 'Add an application to track it here.';
  $('#empty-add').hidden=total>0;
  document.querySelectorAll('[data-sort]').forEach(button=>{
    const selected=button.dataset.sort===state.sort;
    button.parentElement.setAttribute('aria-sort',selected?(state.direction==='asc'?'ascending':'descending'):'none');
    button.querySelector('.sort-indicator').dataset.direction=selected?state.direction:'none';
  });
  document.dispatchEvent(new CustomEvent('applications-updated',{detail:state.rows}));
}

async function loadApplications() {
  if(state.loading)return;
  state.loading=true;$('#reload-button').disabled=true;
  try{state.rows=await api('/api/applications');errorAt('#page-error','');render();}
  catch(error){errorAt('#page-error',`Could not load applications. ${error.message}`);$('#showing').textContent='Unable to refresh. Try again.';}
  finally{state.loading=false;$('#reload-button').disabled=false;}
}
function showRejectionFields(){
  const rejected=form.elements.status.value==='Rejected';
  for(const name of ['rejection_stage','rejection_reason'])form.elements[name].closest('label').hidden=!rejected;
}
form.elements.status.addEventListener('change',showRejectionFields);

function openForm(row=null) {
  form.reset();state.editing=row?.id ?? null;errorAt('#form-error','');
  for(const name of ['date_applied','last_contact_date']) form.elements[name].max=localDate();
  if(row){for(const name of ['company','role','job_url','date_applied','status','last_contact_date','note','rejection_reason'])form.elements[name].value=row[name]||'';}
  else form.elements.date_applied.value=localDate();
  form.elements.rejection_stage.value=row?.rejection_stage || 'unknown';
  showRejectionFields();
  $('#dialog-title').textContent=row?'Edit application':'Add application';
  $('#save-button').textContent=row?'Save changes':'Save application';
  dialog.showModal();form.elements.company.focus();
}
$('#add-button').addEventListener('click',()=>openForm());
$('#empty-add').addEventListener('click',()=>openForm());
$('#close-dialog').addEventListener('click',()=>dialog.close());
$('#cancel-dialog').addEventListener('click',()=>dialog.close());
$('#reload-button').addEventListener('click',loadApplications);
$('#search').addEventListener('input',event=>{state.query=event.target.value.trim();render();});
document.querySelectorAll('[data-status]').forEach(button=>button.addEventListener('click',()=>{
  state.status=button.dataset.status;
  document.querySelectorAll('[data-status]').forEach(item=>{item.classList.toggle('selected',item===button);item.setAttribute('aria-pressed',String(item===button));});render();
}));
document.querySelectorAll('[data-sort]').forEach(button=>button.addEventListener('click',()=>{
  if(state.sort===button.dataset.sort)state.direction=state.direction==='asc'?'desc':'asc';else{state.sort=button.dataset.sort;state.direction='asc';}render();
}));
form.addEventListener('submit',async event=>{
  event.preventDefault();if($('#save-button').disabled)return;
  const data=Object.fromEntries(new FormData(form));
  const id=state.editing;$('#save-button').disabled=true;errorAt('#form-error','');
  try{
    const record=await api(`/api/applications${id?'/'+id:''}`,{method:id?'PUT':'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
    state.rows=id?state.rows.map(r=>r.id===id?record:r):[record,...state.rows];render();dialog.close();toast(id?'Application updated.':'Application saved.');
  }catch(error){errorAt('#form-error',error.message);}
  finally{$('#save-button').disabled=false;}
});
loadApplications();
