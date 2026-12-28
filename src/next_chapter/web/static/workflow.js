/* Fast entry points share the same records as the full editors and reports. */
function renderApplicationDetails(){
  document.querySelectorAll('[data-application-id]').forEach(panel=>{
    const id=Number(panel.dataset.applicationId);
    panel.replaceChildren();
    for(const kind of ['interview','networking']){
      const section=element('section','application-section');
      const heading=element('div','activity-card-heading');
      const rows=activities.filter(a=>a.kind===kind && a.application_id===id);
      heading.append(element('h3','',`${kind==='interview'?'Interview rounds':'Contacts'} · ${rows.length}`));
      const add=element('button','secondary',kind==='interview'?'Add interview round':'Add contact');
      add.addEventListener('click',()=>kind==='interview'?openActivity(kind,null,id):inlineContact(section,id,add));
      heading.append(add);
      if(kind==='interview'){
        const pack=element('button','secondary','Interview prep');
        pack.addEventListener('click',()=>openInterviewPacks(id));heading.append(pack);
      }
      section.append(heading);
      if(!rows.length)section.append(element('p','subtle',kind==='interview'?'Your conversations with this team will appear here.':'People connected to this application.'));
      for(const row of rows){
        const card=element('article','activity-card');const head=element('div','activity-card-heading');
        const edit=element('button','quiet','Edit');edit.setAttribute('aria-label',`Edit ${row.name}`);edit.addEventListener('click',()=>openActivity(kind,row));
        head.append(element('h4','',row.name),edit);card.append(head);
        card.append(element('p','activity-meta',[formatDate(row.date),row.time,row.platform].filter(Boolean).join(' · ')));
        for(const [label,key] of [['Note','note'],['Interviewer notes','notes'],['Reflection','reflection']])if(row[key])card.append(element('p','activity-note',`${label}: ${row[key]}`));
        section.append(card);
      }
      panel.append(section);
    }
  });
}
document.addEventListener('applications-updated',renderApplicationDetails);

function inlineContact(section,applicationId,add){
  if(section.querySelector('form')){section.querySelector('input').focus();return;}
  const form=element('form','inline-entry');
  const label=element('label','','Contact name');const input=element('input');input.required=true;input.maxLength=500;label.append(input);
  const save=element('button','primary','Save contact');save.type='submit';
  const cancel=element('button','quiet','Cancel');cancel.type='button';cancel.addEventListener('click',()=>{form.remove();add.focus();});
  const error=element('p','error');error.setAttribute('role','alert');
  form.append(label,save,cancel,error);section.insertBefore(form,section.children[1]);input.focus();
  form.addEventListener('submit',async event=>{
    event.preventDefault();if(save.disabled)return;save.disabled=true;
    try{await api('/api/activities',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:'networking',name:input.value,date:localDate(),application_id:applicationId})});await loadActivities();loadReport(true);toast('Contact saved. Add platform or notes with Edit.');}
    catch(err){error.textContent=err.message;save.disabled=false;}
  });
}

$('#log-gym').addEventListener('click',async()=>{
  const button=$('#log-gym');button.disabled=true;
  try{await api('/api/tasks/gym',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});await loadSelectedTasks();await loadAgenda();await loadReport(true);toast('Today’s gym session marked complete.');}
  catch(error){errorAt('#workspace-error',error.message);}finally{button.disabled=false;}
});

$('#theme-toggle').addEventListener('click',async()=>{
  const button=$('#theme-toggle');button.disabled=true;
  const before=document.documentElement.dataset.theme;
  const theme=before==='dark'?'light':'dark';
  function applyTheme(value){document.documentElement.dataset.theme=value;$('#theme-label').textContent=value==='dark'?'Light mode':'Dark mode';button.setAttribute('aria-pressed',String(value==='dark'));}
  applyTheme(theme);$('#theme-status').textContent='';
  try{await api('/api/preferences/theme',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({theme})});}
  catch(error){applyTheme(before);$('#theme-status').textContent='Theme not saved. Try again.';}
  finally{button.disabled=false;}
});
