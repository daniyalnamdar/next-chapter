/* Per-job drafts and immutable application snapshots; never auto-submit. */
let preparationJob=null, preparationPacket=null, preparationTimer=null;
const prepDialog=$('#preparation-dialog');
const preparationWorkspace=$('#preparation-workspace');
let preparationInline=false;
const preparationDrafts=new Map();
// Typed or chosen in "Needs your answer" and not saved yet, by job and question; and the form now on screen.
const preparationAnswers=new Map();
let preparationForm=null;
// Jobs whose stored description the user chose to replace and has not saved yet.
const preparationReplacing=new Set();
const prepWrite=(path,method,data)=>api(path,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
const preparationKinds={resume:'Résumé',cover_letter:'Cover letter',answer:'Application answer',packet:'Preparation packet'};
// "posting" is the tab "Job details".
const PREPARATION_TABS=['answers','ask','company','outreach','posting'];

function showPreparationTab(chosen){
  if(!PREPARATION_TABS.includes(chosen))chosen=PREPARATION_TABS[0];
  for(const id of PREPARATION_TABS){
    const tab=$('#preparation-tab-'+id);
    tab.classList.toggle('on',id===chosen);
    tab.setAttribute('aria-selected',String(id===chosen));
    $('#preparation-pane-'+id).hidden=id!==chosen;
  }
}
for(const id of PREPARATION_TABS)$('#preparation-tab-'+id).addEventListener('click',()=>showPreparationTab(id));

function rememberPreparationDraft(){
  if(!preparationJob || !preparationPacket)return;
  const domain=$('#preparation-company-domain').value;
  preparationDrafts.set(preparationJob,{description:$('#preparation-description').value,context:$('#preparation-context').value,domain:domain===preparationPacket.company_domain?undefined:domain,question:$('#preparation-question').value,words:$('#preparation-words').value});
}
// Called before the form is taken away, so that it can be filled again.
function keepPreparationAnswers(){
  if(!preparationForm)return;
  const {job,controls}=preparationForm,kept=preparationAnswers.get(job)||{};
  for(const [key,control] of Object.entries(controls))kept[key]=control.value;
  preparationAnswers.set(job,kept);preparationForm=null;
}
function parkPreparation(){
  if(preparationInline)prepDialog.append(preparationWorkspace);
}
function closeInlinePreparation(){
  if(!preparationInline)return;
  rememberPreparationDraft();parkPreparation();clearTimeout(preparationTimer);
  preparationInline=false;preparationJob=null;
}
function preparationVisible(){
  return preparationInline?location.hash==='#jobs' && preparationWorkspace.closest('#jobs-detail')!==null:prepDialog.open;
}
function mountPreparation(jobId,host){
  if(preparationJob===jobId && preparationInline){host.append(preparationWorkspace);return;}
  openPreparation(jobId,host);
}
// The error stands at the top; a button further down would otherwise fail out of sight.
function preparationError(message){
  errorAt('#preparation-error',message);
  if(message)$('#preparation-error').scrollIntoView?.({block:'nearest'});
}
async function openPreparation(jobId,inlineHost=null){
  rememberPreparationDraft();parkPreparation();
  if(prepDialog.open && inlineHost)prepDialog.close();
  preparationInline=Boolean(inlineHost);
  $('#preparation-overview').hidden=!preparationInline;
  preparationWorkspace.classList.toggle('is-inline',preparationInline);
  if(inlineHost)inlineHost.append(preparationWorkspace);else prepDialog.append(preparationWorkspace);
  preparationJob=jobId;preparationPacket=null;clearTimeout(preparationTimer);
  showPreparationTab(PREPARATION_TABS[0]);
  $('#preparation-answers-count').textContent='';$('#preparation-resume-fit').hidden=true;
  preparationError('');
  for(const id of ['preparation-packet','preparation-tasks','preparation-resume-latest','preparation-letter-latest','preparation-resume-text','preparation-letter-text','preparation-resume-sent','preparation-letter-sent','preparation-answer-latest','preparation-answer-earlier','preparation-pane-answers','preparation-pane-company','preparation-pane-outreach']){$('#'+id).replaceChildren();delete $('#'+id).dataset.signature;}
  for(const id of ['preparation-resume-text','preparation-letter-text','preparation-resume-sent','preparation-letter-sent','preparation-answer-earlier']){$('#'+id).hidden=true;delete $('#'+id).dataset.version;delete $('#'+id).dataset.open;}
  $('#preparation-description-field').hidden=true;$('#preparation-replace').hidden=true;
  $('#preparation-check-website').hidden=true;
  $('#preparation-save-answers').hidden=true;
  $('#preparation-description').value='';$('#preparation-context').value='';$('#preparation-company-domain').value='';
  $('#preparation-question').value='';$('#preparation-words').value='150';
  $('#preparation-state').textContent='Loading this job’s materials…';
  for(const id of ['preparation-resume','preparation-letter','preparation-answer','preparation-save'])$('#'+id).disabled=true;
  if(!inlineHost)prepDialog.showModal();
  await loadPreparation(true);
}

async function loadPreparation(fill=false){
  if(!preparationJob||!preparationVisible())return;
  const id=preparationJob;
  try{
    const packet=await api(`/api/jobs/${id}/preparation`);
    if(id!==preparationJob || !preparationVisible())return;
    const firstLoad=preparationPacket===null;
    preparationPacket=packet;
    $('#preparation-title').textContent=`${packet.job.company} · ${packet.job.title}`;
    if(fill || firstLoad){
      const draft=preparationDrafts.get(id);
      $('#preparation-description').value=draft?.description ?? packet.job.description ?? '';
      $('#preparation-context').value=draft?.context ?? packet.context ?? '';
      $('#preparation-company-domain').value=draft?.domain ?? packet.company_domain ?? '';
      $('#preparation-question').value=draft?.question ?? '';$('#preparation-words').value=draft?.words ?? '150';
    }
    renderPreparation(packet);
    clearTimeout(preparationTimer);
    if(packet.tasks.some(t=>['running','queued'].includes(t.status)))preparationTimer=setTimeout(()=>loadPreparation(),3000);
  }catch(e){if(id===preparationJob)preparationError(e.message);}
}

function renderPreparation(packet){
  const generator=packet.generator;
  $('#preparation-model').textContent=generator?`Model: ${generator.model} · ${generator.reasoning_effort} reasoning · ${generator.model_source}`:'';
  const busy=packet.tasks.some(t=>['running','queued'].includes(t.status));
  const resume=packet.revisions.find(r=>r.kind==='resume');
  showDescription(packet);
  $('#preparation-resume').disabled=busy;
  $('#preparation-kit').disabled=busy;
  $('#preparation-check-website').hidden=!packet.offer_company_domain;
  $('#preparation-check-website').disabled=busy;
  renderPacketDetails(packet,busy);
  $('#preparation-letter').disabled=busy||!resume;
  $('#preparation-answer').disabled=busy||!resume;
  $('#preparation-save').disabled=busy;
  $('#preparation-resume').textContent=resume?'Create new version':'Create résumé';
  $('#preparation-application').hidden=!isSafeLink(packet.job.url);
  if(isSafeLink(packet.job.url))$('#preparation-application').href=packet.job.url;
  $('#preparation-state').textContent=busy?'Generating & checking facts… You can browse other jobs and return.':packet.application_id?'Applied · Materials captured at submission stay unchanged.':'Review your materials, apply on the employer’s site, then mark this job applied.';
  $('#preparation-resume-status').textContent=resume?`Saved · version ${resume.id}${resume.reviewed_at?' · reviewed':''}`:'Tailored to this role';
  const letter=packet.revisions.find(r=>r.kind==='cover_letter');
  $('#preparation-letter-status').textContent=letter?`Saved · version ${letter.id}`:resume?'Ready to create':'Create a résumé first';
  $('#preparation-answer-status').textContent=resume?'Answers use this job and your saved résumé.':'Create a résumé first so answers use that exact version.';
  const assessment=resume?.body?.assessment,gaps=(assessment?.gaps||[]).slice(0,3),fit=$('#preparation-resume-fit');
  fit.hidden=!assessment;
  if(assessment)fit.replaceChildren(element('strong','',`Fit ${assessment.score}/100`),gaps.length?' · Gaps: '+gaps.join(', '):'');
  renderLatestMaterial(resume,$('#preparation-resume-latest'),$('#preparation-resume-text'));
  renderLatestMaterial(letter,$('#preparation-letter-latest'),$('#preparation-letter-text'),packet.revisions.find(r=>r.id===letter?.resume_revision_id));
  renderSent(packet,'resume',$('#preparation-resume-sent'));
  renderSent(packet,'cover_letter',$('#preparation-letter-sent'));
  renderLatestMaterial(packet.revisions.find(r=>r.kind==='answer'),$('#preparation-answer-latest'));
  renderEarlierAnswers(packet.revisions,$('#preparation-answer-earlier'));
  const blockers=resume?.body?.assessment?.blockers || [];
  $('#preparation-blockers').hidden=!blockers.length;
  $('#preparation-blockers').textContent=blockers.length?'Eligibility / screening review: '+blockers.join(' '):'';
  const tasks=$('#preparation-tasks');tasks.replaceChildren();
  const activeTask=packet.tasks.find(task=>['queued','running'].includes(task.status)) ||
    packet.tasks.find(task=>['failed','needs_info'].includes(task.status));
  for(const task of packet.tasks.filter(task=>task===activeTask)){
    const kind=preparationKinds[task.kind]||task.kind.replaceAll('_',' ');
    const status=task.status==='needs_info'?'needs your answer':task.status;
    const box=element('div','preparation-task');box.append(element('strong','',`${kind} · ${status}`));
    if(task.error)box.append(linkSettings(element('p','error'),task.error));
    if(/previous materials are preserved/i.test(task.error||''))box.append(element('p','subtle','This is a previous failed attempt. Retry uses the current AI settings; changing them does not erase task history.'));
    if(task.status==='failed' && !busy){
      if(task.resume_stage==='source_audit')box.append(element('p','subtle','Draft saved locally, awaiting source audit. Retry reuses it if the request and verified sources are unchanged today. No new PDF is published until the audit passes.'));
      if(/usage or rate limit reached/i.test(task.error || ''))box.append(element('p','subtle','The AI service reported a usage or temporary rate limit. Retry after the allowance resets. The next daily batch can retry shortlist packets.'));
      const retry=element('button','secondary',task.resume_stage==='source_audit'?'Resume source audit':task.resume_stage==='draft_correction'?'Resume correction':'Retry '+task.kind.replace('_',' '));
      retry.type='button';
      retry.addEventListener('click',async()=>{
        retry.disabled=true;
        try{
          await prepWrite(`/api/jobs/${packet.job_id}/preparation/retry`,'POST',{task_id:task.id});
          await loadPreparation();
        }catch(e){preparationError(e.message);retry.disabled=false;}
      });box.append(retry);
    }
    if(task.result?.questions?.length){box.append(element('p','','Information needed: '+task.result.questions.join(' ')),element('p','subtle','Add your factual answer in the Job details tab, save, and retry the requested action.'))}
    tasks.append(box);
  }
}

function pdfLink(url,label,className){
  const link=element('a',className,label);link.href=url;link.target='_blank';link.rel='noopener noreferrer';return link;
}
function copyButton(content,className){
  const copy=element('button',className,'Copy text');copy.type='button';
  copy.addEventListener('click',async()=>{try{await navigator.clipboard.writeText(content);toast('Copied.');}catch{toast('Select the text and copy it manually.');}});
  return copy;
}

// The button until you have reviewed a version, then when you did.
function reviewControl(revision){
  if(revision.reviewed_at)return element('p','subtle','Marked reviewed by you · '+formatTimestamp(revision.reviewed_at));
  const review=element('button','quiet','I reviewed the content'+(revision.file_path?' and PDF layout':''));review.type='button';
  review.addEventListener('click',async()=>{try{await prepWrite(`/api/materials/${revision.id}/review`,'POST',{});await loadPreparation();}catch(e){preparationError(e.message);}});
  return review;
}

// When a version was made, from which résumé, and whether it left with the application.
function versionLine(revision){
  return element('p','subtle',`${formatTimestamp(revision.created_at)} · ${revision.at_submission?'Available when you confirmed submission (upload not verified)':'Draft / not captured at submission'}${revision.resume_revision_id?' · based on resume version '+revision.resume_revision_id:''}`);
}

// The current résumé or cover letter as text, inside its own card.
function materialText(revision,base){
  const letter=revision.kind==='cover_letter';
  const content=letter?revision.body.letter:resumeText(revision.body.resume);
  const actions=element('div','preparation-actions');
  if(letter)actions.append(copyButton(content,'secondary'));
  actions.append(reviewControl(revision));
  const own=revision.body.assessment?.audit_notes;
  // Letters stored before this was fixed still hold a copy of their résumé's notes.
  const notes=letter&&JSON.stringify(own)===JSON.stringify(base?.body.assessment?.audit_notes)?null:own;
  return [versionLine(revision),element('p','preparation-text',content),
    ...(notes?.length?[element('h4','','Fact-check notes (not on the PDF)'),element('p','preparation-text',notes.join('\n'))]:[]),actions];
}

// What left with the application stays within reach when a newer draft takes its card.
function renderSent(packet,kind,line){
  const versions=packet.revisions.filter(revision=>revision.kind===kind);
  const sent=packet.submission&&versions.find(revision=>revision.at_submission);
  const signature=JSON.stringify([sent?.id,versions[0]?.id,packet.submission?.date_applied]);
  if(line.dataset.signature===signature)return;
  line.dataset.signature=signature;line.replaceChildren();line.hidden=!sent;
  if(!sent)return;
  const day=formatDate(packet.submission.date_applied);
  if(sent===versions[0]){line.append(`This is the version you sent on ${day}.`);return;}
  line.append(`Sent with your application on ${day}:`);
  if(sent.download_url)line.append(' ',pdfLink(sent.preview_url,'View PDF',''),' · ',pdfLink(sent.download_url,'Download',''));
}

// The questions asked before the newest one, each with its latest answer; one is open at a time.
function renderEarlierAnswers(revisions,box){
  const asked=new Set();
  const earlier=revisions.filter(revision=>{
    const question=(revision.question||'').trim();
    return revision.kind==='answer' && !asked.has(question) && asked.add(question);
  }).slice(1);
  const signature=JSON.stringify(earlier);
  if(box.dataset.signature===signature)return;
  box.dataset.signature=signature;box.replaceChildren();box.hidden=!earlier.length;
  if(!earlier.length)return;
  box.append(element('h4','','Earlier questions'));
  const rows=earlier.map(revision=>{
    const row=element('button','quiet preparation-earlier');row.type='button';
    row.append(element('span','',revision.question),element('span','subtle',formatTimestamp(revision.created_at)));
    const shown=element('div','preparation-material'),actions=element('div','preparation-actions');
    shown.id='preparation-earlier-'+revision.id;row.setAttribute('aria-controls',shown.id);
    actions.append(copyButton(revision.body.answer,'quiet'));
    shown.append(element('p','preparation-text',revision.body.answer),actions);
    box.append(row,shown);
    return [String(revision.id),row,shown];
  });
  const show=open=>{box.dataset.open=open;for(const [id,row,shown] of rows){shown.hidden=id!==open;row.setAttribute('aria-expanded',String(id===open));}};
  for(const [id,row] of rows)row.addEventListener('click',()=>show(box.dataset.open===id?'':id));
  show(box.dataset.open||'');
}

function renderLatestMaterial(revision,container,shown,base){
  const signature=revision?JSON.stringify(revision):'empty';
  if(container.dataset.signature===signature)return;
  container.dataset.signature=signature;container.replaceChildren();
  if(!revision)return;
  if(revision.download_url)container.append(pdfLink(revision.preview_url,'View PDF','secondary sm'),pdfLink(revision.download_url,'Download','secondary sm'));
  if(revision.kind==='answer'){
    container.append(element('h4','','Latest answer'),versionLine(revision));
    if(revision.question)container.append(element('strong','',revision.question));
    const actions=element('div','preparation-actions');
    actions.append(copyButton(revision.body.answer,'quiet'),reviewControl(revision));
    container.append(element('p','preparation-text',revision.body.answer),actions);
    return;
  }
  const read=element('button','quiet sm','Read the text');read.type='button';
  read.setAttribute('aria-controls',shown.id);
  // Open for one version: a redraw, as after the review, keeps it open, and a new version starts closed.
  const show=open=>{shown.hidden=!open;read.setAttribute('aria-expanded',String(open));shown.dataset.version=open?String(revision.id):'';};
  read.addEventListener('click',()=>show(shown.hidden));
  shown.replaceChildren(...materialText(revision,base));
  show(shown.dataset.version===String(revision.id));
  container.append(read);
}

// The box repairs a text that Prepare and Create would refuse (under 80 characters), or replaces a wrong one on request.
function showDescription(packet){
  const short=[...(packet.job.description||'').trim()].length<80;
  const replacing=!short&&preparationReplacing.has(preparationJob);
  $('#preparation-description-field').hidden=!short&&!replacing;
  $('#preparation-replace').hidden=short||replacing;
  $('#preparation-description-why').textContent=(replacing?'Change the stored text or paste the posting over it':'The job description is missing or too short to use. Paste the full posting here')+' (at least 80 characters), then save.';
}

function resumeText(resume){
  return [resume.headline,resume.summary,'TECHNICAL SKILLS',...resume.skills,'PROFESSIONAL EXPERIENCE',...resume.experience.flatMap(g=>[g.heading,g.context,...g.bullets.map(x=>'• '+x)]),'PROJECTS',...resume.projects.flatMap(g=>[g.heading,g.context,...g.bullets.map(x=>'• '+x)]),'EDUCATION',...resume.education,'LANGUAGES',...resume.languages].filter(Boolean).join('\n\n');
}

async function savePreparationContext(jobId=preparationJob){
  if(!jobId)return;
  // While its box is hidden the stored text goes back unchanged, never an older draft.
  const description=$('#preparation-description-field').hidden?preparationPacket?.job.description:$('#preparation-description').value;
  const data={description,context:$('#preparation-context').value};
  const domain=$('#preparation-company-domain').value.trim();
  if(domain!==preparationPacket?.company_domain)data.company_domain=domain;
  rememberPreparationDraft();
  await prepWrite(`/api/jobs/${jobId}/preparation`,'PUT',data);
  preparationReplacing.delete(jobId);
}
$('#preparation-replace').addEventListener('click',()=>{
  preparationReplacing.add(preparationJob);
  $('#preparation-description').value=preparationPacket.job.description;
  showDescription(preparationPacket);
  $('#preparation-description').focus();
});
$('#preparation-check-website').addEventListener('click',()=>{
  showPreparationTab('posting');
  $('#preparation-company-domain').focus();
});
$('#preparation-save').addEventListener('click',async()=>{try{await savePreparationContext();toast('Job context saved.');await loadPreparation();}catch(e){preparationError(e.message);}});
const PREPARATION_BUTTONS={resume:'preparation-resume',cover_letter:'preparation-letter',answer:'preparation-answer'};
async function startPreparation(kind){
  const jobId=preparationJob,question=$('#preparation-question').value,maxWords=Number($('#preparation-words').value);
  const button=$('#'+PREPARATION_BUTTONS[kind]);button.disabled=true;preparationError('');
  try{
    await savePreparationContext(jobId);
    await prepWrite(`/api/jobs/${jobId}/preparation/generate`,'POST',{kind,question,max_words:maxWords});
    toast('Preparation started. Your verified profile, job description and saved resume are used.');await loadPreparation();
    return true;
  }catch(e){if(jobId===preparationJob){preparationError(e.message);button.disabled=false;}else toast('Preparation could not start for the previous job: '+e.message);return false;}
}
for(const [kind,id] of Object.entries(PREPARATION_BUTTONS))$('#'+id).addEventListener('click',()=>startPreparation(kind));

$('#preparation-kit').addEventListener('click',async()=>{
  const jobId=preparationJob;
  if(!jobId)return;
  const button=$('#preparation-kit');button.disabled=true;
  try{
    await savePreparationContext(jobId);
    const result=await prepWrite('/api/jobs/'+jobId+'/preparation/packet','POST',{});
    if(result.busy)throw new Error('A preparation is already running.');
    await loadPreparation();
  }catch(e){preparationError(e.message);button.disabled=false;}
});

function renderPacketDetails(packet,busy){
  const target=$('#preparation-packet');
  const task=packet.tasks.find(item=>item.kind==='packet');
  const latest=packet.tasks[0];
  const recentResearch=packet.revisions.find(r=>r.body.company_research)?.body.company_research;
  const result=task?.result || (recentResearch?{research:recentResearch}:{});
  const pending={
    questions:[...(result.questions||[]),...(latest!==task?latest?.result?.questions||[]:[])],
    inputs:{...result.input_questions,...(latest!==task?latest?.result?.input_questions:{})},
    claims:(result.claim_questions?.length?result.claim_questions:latest?.result?.claim_questions||[])
      .filter(question=>!packet.decided_claims.includes(question.key))
  };
  const signature=JSON.stringify([packet.job_id,result,pending,busy,packet.inputs,packet.decided_claims]);
  if(target.dataset.signature===signature)return;
  keepPreparationAnswers();
  // What the server holds is no longer a draft.
  const kept=preparationAnswers.get(packet.job_id)||{};
  for(const key of Object.keys(kept))if(packet.inputs?.[key]||packet.decided_claims.includes(key))delete kept[key];
  target.dataset.signature=signature;target.replaceChildren();
  const facts=$('#preparation-pane-company'),outreach=$('#preparation-pane-outreach'),answers=$('#preparation-pane-answers');
  for(const pane of [facts,outreach,answers])pane.replaceChildren();
  const save=$('#preparation-save-answers');
  save.hidden=true;
  const link=(url,label)=>{
    const anchor=element('a','',label);anchor.href=url;anchor.target='_blank';anchor.rel='noopener noreferrer';return anchor;
  };
  if(result.research?.domain){
    for(const fact of result.research.facts || []){
      if(isSafeLink(fact.url))facts.append(element('blockquote','',fact.quote),link(fact.url,'Source'));
    }
    const support=packet.job.company_sponsorship;
    if(support && isSafeLink(support.url)){
      facts.append(element('h4','','Visa or relocation support'),element('blockquote','',support.quote),link(support.url,'Source'));
    }else if(result.research.domain)facts.append(element('p','subtle','No verified visa or relocation support found on the checked company pages.'));
  }
  const resume=packet.revisions.find(revision=>revision.id===result.resume_revision_id)?.body;
  const letter=packet.revisions.find(revision=>revision.id===result.cover_letter_revision_id)?.body;
  const language=(result.letter_language || letter?.language_review || '').replace(/^./,first=>first.toUpperCase());
  if(language)target.append(element('p','job-warning',`${language} posting · Review the ${language} draft before using it.`));
  for(const body of [resume,letter]){
    if(body?.echoes?.length)target.append(element('p','job-warning','Review wording repeated from the posting · '+body.echoes.join(' / ')));
  }
  if(resume){
    for(const [label,url] of Object.entries(packet.people_searches||{})){
      if(isSafeLink(url)){const row=element('p','');row.append(link(url,label+' on LinkedIn'));outreach.append(row);}
    }
    for(const [label,value] of [['Connection note',resume.connection_note],['Message',resume.outreach_message]]){
      if(value)outreach.append(element('h4','',label),element('p','',value));
    }
  }
  if(result.form_answers){
    for(const [label,value] of Object.entries(result.form_answers))answers.append(element('h4','',label),element('p','',value));
    for(const item of resume?.posting_questions||[])answers.append(element('h4','',item.question),element('p','',item.answer||'Needs your answer'));
  }
  const answered=result.form_answers?Object.keys(result.form_answers).length+(resume?.posting_questions||[]).filter(item=>item.answer).length:0;
  $('#preparation-answers-count').textContent=answered?String(answered):'';
  const notYet='Nothing yet. Prepare this job first.';
  if(!facts.children.length)facts.append(element('p','subtle',result.research&&!result.research.domain?'No company website is known for this job. Add its domain in the Job details tab, then prepare again.':notYet));
  for(const pane of [outreach,answers])if(!pane.children.length)pane.append(element('p','subtle',notYet));
  if(busy || !(pending.questions.length || Object.keys(pending.inputs).length || pending.claims.length))return;
  const form=element('form','preparation-material');
  form.id='preparation-answers-form';
  form.append(element('h3','','Needs your answer'));
  for(const question of pending.questions)form.append(element('p','',question));
  if(pending.questions.length)form.append(element('p','subtle','Use the Job details tab to supply the description or role information.'));
  const fields={}, decisions={}, controls={};
  for(const [key,question] of Object.entries(pending.inputs)){
    if(packet.inputs?.[key])continue;
    const label=element('label','',question);
    const input=element('input',''); input.maxLength=250;
    if(key==='years')input.inputMode='decimal';
    fields[key]=controls[key]=input;input.value=kept[key]||'';label.append(input);form.append(label);
  }
  for(const question of pending.claims){
    const item=element('fieldset','preparation-fact-check');
    item.append(element('legend','','Fact check'),element('p','',question.claim));
    const label=element('label','','Keep, soften or drop');
    const select=element('select','');
    select.append(new Option('Choose an action',''),new Option('Keep with verified evidence','keep'),
      new Option('Soften to verified wording','soften'),new Option('Drop','drop'));
    decisions[question.key]=[question.claim,select];controls[question.key]=select;select.value=kept[question.key]||'';
    label.append(select);item.append(label);form.append(item);
  }
  if(Object.keys(fields).length || Object.keys(decisions).length){
    save.hidden=false;
    form.addEventListener('submit',async event=>{
      event.preventDefault();
      try{
        const answers=Object.fromEntries(Object.entries(fields).filter(([,input])=>input.value.trim()).map(([key,input])=>[key,input.value]));
        const choices=Object.fromEntries(Object.entries(decisions).filter(([,entry])=>entry[1].value).map(([key,[claim,select]])=>[key,{claim,decision:select.value}]));
        const sent=Object.entries(controls).map(([key,control])=>[key,control.value]).filter(([,value])=>value.trim());
        await prepWrite('/api/jobs/preparation/answers','PUT',{answers,decisions:choices});
        // Forget only what was sent: a value changed since then is still a draft, on the screen and in memory.
        const shown=preparationForm?.job===packet.job_id?preparationForm.controls:{},held=preparationAnswers.get(packet.job_id)||{};
        for(const [key,value] of sent){
          if(shown[key]?.value===value)shown[key].value='';
          if(held[key]===value)delete held[key];
        }
        toast('Saved. Prepare this job again to use your answers.');
        await loadPreparation();
      }catch(e){preparationError(e.message);}
    });
  }
  preparationForm={job:packet.job_id,controls};
  target.append(form);
}

$('#preparation-close').addEventListener('click',()=>prepDialog.close());
prepDialog.addEventListener('close',()=>{if(preparationInline || prepDialog.open)return;rememberPreparationDraft();clearTimeout(preparationTimer);preparationJob=null;loadApplications();loadJobs();});
window.addEventListener('hashchange',()=>{
  if(preparationInline && location.hash!=='#jobs'){rememberPreparationDraft();clearTimeout(preparationTimer);}
  else if(preparationInline && location.hash==='#jobs')loadPreparation();
});

async function openApplicationMaterials(applicationId){
  try{
    const packet=await api(`/api/applications/${applicationId}/materials`);
    if(packet.job_id){await openPreparation(packet.job_id);return;}
    toast('No linked job materials. Open the original Job matches entry to prepare them.');
  }catch(e){errorAt('#page-error',e.message);}
}
