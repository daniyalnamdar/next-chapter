/* Follow-up drafts and interview study are local. */
const applicationPost=(path,data)=>api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
const interviewPackDialog=$('#interview-pack-dialog');
let packApplication=null, packTimer=null, dueTimer=null;
// The round and the tab on screen, so that a refresh keeps them.
let pickedPack=null, pickedPackTab=null;

function reviewButton(label,handler,style='secondary'){
  const button=element('button',style,label);button.type='button';
  button.addEventListener('click',handler);return button;
}

async function loadApplicationDue(){
  clearTimeout(dueTimer);
  if($('#view-dashboard').hidden)return;
  try{
    const rows=await api('/api/applications/due');
    const target=$('#application-due-list');target.replaceChildren();
    const grouped=new Map();
    for(const item of rows){if(!grouped.has(item.application_id))grouped.set(item.application_id,[]);grouped.get(item.application_id).push(item);}
    const count=grouped.size;
    $('#home-due-count').textContent=String(count);
    $('#home-due-heading-count').textContent=String(count);
    let followups=0,replies=0,packs=0;
    for(const items of grouped.values()){
      if(items.some(item=>item.kind==='followup'))followups++;
      else if(items.some(item=>item.kind==='no_response'))replies++;
      else if(items.some(item=>item.kind==='interview'))packs++;
    }
    const plural=(n,s)=>n+' '+s+(n===1?'':'s');
    $('#home-due-summary').textContent=[followups&&plural(followups,'follow-up'),replies&&plural(replies,'reply check'),packs&&plural(packs,'interview pack')].filter(Boolean).join(' · ')||'Nothing due today';
    if(!count)target.append(element('p','subtle','Nothing due today.'));
    for(const [applicationId,items] of grouped){
      const card=element('article','due-r');
      const first=items[0],info=element('div','due-info');
      const company=element('div','due-company',first.company);company.title=first.company;
      const role=element('div','due-role',first.role);role.title=first.role;
      info.append(company,role);
      const actions=element('div','due-actions');
      const drafts=[];
      for(const item of items){
        if(item.kind==='interview'){
          const label=item.status==='ready'?'Review prep':item.status==='failed'?'Retry prep':'Interview prep';
          const pill=element('span','pill '+(item.status==='failed'?'warn':'violet'),'Interview');
          actions.append(pill,reviewButton(label,()=>openInterviewPacks(applicationId,item.id),'btn sm'));
        }else if(item.kind==='followup'){
          const draft=element('div','followup-draft');
          draft.append(element('h3','','Follow-up '+item.sequence+' · '+item.words+' words'));
          const text=element('textarea','');text.readOnly=true;text.rows=6;text.value=item.draft;text.setAttribute('aria-label','Follow-up draft');
          draft.append(text,reviewButton('Copy draft',async()=>{
            try{await navigator.clipboard.writeText(item.draft);toast('Draft copied.');}
            catch{text.focus();text.select();}
          },'btn sm'),reviewButton('Mark sent',()=>saveFollowup(item,'sent'),'btn sm'));
          actions.append(element('span','pill info','Follow-up '+item.sequence));drafts.push(draft);
        }else{
          const button=reviewButton('Mark no response',()=>saveFollowup(item,'no_response'),'btn sm');
          actions.append(element('span','pill warn','No reply yet'),button);
        }
      }
      card.append(info,actions,...drafts);target.append(card);
    }
    errorAt('#application-due-error','');
    if(rows.some(item=>item.kind==='interview' && ['queued','running'].includes(item.status))){
      dueTimer=setTimeout(loadApplicationDue,4000);
    }
  }catch(error){errorAt('#application-due-error',error.message);}
}

async function saveFollowup(item,action){
  try{
    await applicationPost('/api/applications/'+item.application_id+'/followup',{action,sequence:item.sequence});
    await loadApplications();await loadApplicationDue();
  }catch(error){errorAt('#application-due-error',error.message);}
}

async function openInterviewPacks(applicationId,highlight=null){
  packApplication=applicationId;
  const application=state.rows.find(row=>row.id===applicationId);
  $('#interview-pack-title').textContent=application?'Interview prep · '+application.company:'Interview prep';
  const rounds=activities.filter(row=>row.kind==='interview' && row.application_id===applicationId);
  $('#interview-pack-round').replaceChildren(new Option('Current round',''),
    ...rounds.map(round=>new Option(round.name+' · '+formatDate(round.date),round.id)));
  $('#interview-packs').replaceChildren();delete $('#interview-packs').dataset.signature;
  pickedPack=highlight;pickedPackTab=null;
  errorAt('#interview-pack-error','');
  if(!interviewPackDialog.open)interviewPackDialog.showModal();
  await loadInterviewPacks();
}

function evidenceList(facts){
  const list=element('ul','');
  for(const fact of facts)list.append(element('li','','Master profile, line '+fact.line+' · '+fact.quote));
  return list;
}

function interviewPackBody(body){
  const section=element('div','');
  section.append(element('p','subtle',body.material_ids.length?
    'Uses the versions recorded when you confirmed submission.':'No materials were recorded at submission.'));
  const questions=[];
  for(const [heading,items] of [['Likely questions',body.likely_questions],['Questions to ask',body.questions_to_ask]]){
    const list=element('ul','');for(const item of items)list.append(element('li','',item));
    questions.push(element('h4','',heading),list);
  }
  // A box for each story, gap, claim and source, so that the space between them does not part their lines.
  const box=(...children)=>{const node=element('div','');node.append(...children);return node;};
  const stories=body.stories.map(story=>box(element('h4','',story.title),
    ...['situation','task','action','result'].map(field=>element('p','',field[0].toUpperCase()+field.slice(1)+' · '+story[field])),
    evidenceList(story.evidence)));
  const gaps=body.gaps.map(item=>box(element('strong','',item.question),element('p','',item.answer),evidenceList(item.evidence)));
  const claims=body.claims.map(item=>box(element('p','',item.claim),evidenceList(item.evidence),element('p','subtle',item.note)));
  const sources=body.company_facts.map(fact=>{
    const source=box(element('p','',fact.quote));
    if(isSafeLink(fact.url)){
      const link=element('a','','Source');link.href=fact.url;link.target='_blank';link.rel='noopener noreferrer';source.append(link);
    }
    return source;
  });
  const parts=[['questions','Questions',questions],['stories','STAR stories',stories]];
  if(gaps.length)parts.push(['gaps','Gaps',[element('h4','','Answering gaps'),...gaps]]);
  parts.push(['claims','Claims',claims,claims.length]);
  if(sources.length)parts.push(['company','Company sources',sources]);
  section.append(...packTabs(parts));
  return section;
}

// A pack without the picked tab shows its first one, and the pick stays for the next pack.
function packTabs(parts){
  const row=element('div','seg pack-tabs');row.setAttribute('role','tablist');row.setAttribute('aria-label','Inside this pack');
  const tabs=parts.map(([key,label,content,count])=>{
    const tab=element('button','',label);tab.type='button';tab.id='pack-tab-'+key;
    tab.setAttribute('role','tab');tab.setAttribute('aria-controls','pack-pane-'+key);
    if(count!==undefined)tab.append(element('span','tab-count',count));
    const pane=element('div','pack-pane');pane.id='pack-pane-'+key;
    pane.setAttribute('role','tabpanel');pane.setAttribute('aria-labelledby',tab.id);
    pane.append(...content);
    return {key,tab,pane};
  });
  const show=chosen=>{
    for(const {key,tab,pane} of tabs){tab.classList.toggle('on',key===chosen);tab.setAttribute('aria-selected',String(key===chosen));pane.hidden=key!==chosen;}
  };
  for(const {key,tab} of tabs){tab.addEventListener('click',()=>{pickedPackTab=key;show(key);});row.append(tab);}
  show(tabs.some(({key})=>key===pickedPackTab)?pickedPackTab:tabs[0].key);
  return [row,...tabs.map(({pane})=>pane)];
}

function packCard(pack){
  const card=element('section','activity-card pack-shown');
  if(pack.error)card.append(element('p','error',pack.error));
  if(pack.body){
    card.append(interviewPackBody(pack.body));
    if(!pack.reviewed_at)card.append(reviewButton('Mark reviewed',async()=>{
      try{await applicationPost('/api/interview-packs/'+pack.id+'/review',{});await loadInterviewPacks();loadApplicationDue();}
      catch(error){errorAt('#interview-pack-error',error.message);}
    }));
  }
  if(!['queued','running'].includes(pack.status))card.append(reviewButton(pack.body?'Replace pack':'Retry pack',()=>{
    if(pack.body && !window.confirm('Replace the saved interview pack for this round?'))return;
    generateInterviewPack(pack.round_key,Boolean(pack.body));
  }));
  return card;
}

// One button for each round, and the picked round under them.
function packRounds(packs){
  const row=element('div','pack-rounds'),shown=element('div','');
  const show=pack=>{
    pickedPack=pack.id;
    for(const pick of row.children)pick.setAttribute('aria-pressed',String(pick.dataset.pack===String(pack.id)));
    shown.replaceChildren(packCard(pack));
  };
  for(const pack of packs){
    const pick=element('button','btn sm pack-round',pack.round_name+' · '+pack.status);
    pick.type='button';pick.dataset.pack=String(pack.id);
    pick.addEventListener('click',()=>show(pack));
    row.append(pick);
  }
  show(packs.find(pack=>pack.id===pickedPack)||packs[0]);
  return [row,shown];
}

async function loadInterviewPacks(){
  clearTimeout(packTimer);
  const id=packApplication;
  try{
    const packs=await api('/api/applications/'+id+'/interview-packs');
    if(packApplication!==id || !interviewPackDialog.open)return;
    const target=$('#interview-packs'),signature=JSON.stringify(packs);
    // Drawn again only when a pack changes, so the refresh keeps the focus and the selected text.
    if(target.dataset.signature!==signature){
      target.dataset.signature=signature;
      target.replaceChildren(...(packs.length?packRounds(packs):[element('p','subtle','Prepare for a round to see its study pack.')]));
    }
    if(packs.some(pack=>['queued','running'].includes(pack.status)))packTimer=setTimeout(loadInterviewPacks,3000);
  }catch(error){if(packApplication===id && interviewPackDialog.open)errorAt('#interview-pack-error',error.message);}
}

async function generateInterviewPack(round,replace=false){
  const id=packApplication;
  const data={replace};
  if(round!=='' && round!==null)data.round_id=Number(round);
  try{
    const result=await applicationPost('/api/applications/'+id+'/interview-packs',data);
    if(packApplication===id){pickedPack=result.id;delete $('#interview-packs').dataset.signature;await loadInterviewPacks();}
    loadApplicationDue();
  }catch(error){if(packApplication===id && interviewPackDialog.open)errorAt('#interview-pack-error',error.message);}
}

$('#close-interview-packs').addEventListener('click',()=>interviewPackDialog.close());
interviewPackDialog.addEventListener('close',()=>{clearTimeout(packTimer);});
$('#generate-interview-pack').addEventListener('click',()=>generateInterviewPack($('#interview-pack-round').value));
$('#refresh-application-due').addEventListener('click',loadApplicationDue);
document.addEventListener('applications-updated',loadApplicationDue);

window.addEventListener('hashchange',loadApplicationDue);
loadApplicationDue();
