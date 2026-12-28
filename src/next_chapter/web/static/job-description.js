/* Restore source structure without injecting HTML, summarizing or translating. */
function descriptionBlocks(value){
  const headings=['Main Responsibilities','Core Requirements','Bonus Points For','Tools You Will Use','What we offer','Responsibilities','Requirements','Qualifications','Benefits','About the role','About you','What you will do','What you bring','Your responsibilities','Zakres obowiązków','Wymagania obowiązkowe','Wymagania','Oferujemy','Responsabilidades','Requisitos principales','Compensaciones / Beneficios'];
  const escape=s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  let text=String(value||'').replace(/\r\n?/g,'\n');
  const underline=/^[-=_*]{3,}$/;
  text=text.split('\n').flatMap((line,index,lines)=>{
    const label=line.trim();
    if(underline.test(label))return [];
    if(label&&label.length<=80&&underline.test(lines[index+1]?.trim()||'')&&!/^#{1,6}\s/.test(label)){
      return '## '+label;
    }
    return line;
  }).join('\n');
  const names=headings.sort((a,b)=>b.length-a.length).map(escape).join('|');
  const pattern=new RegExp('(^[ \\t]*|[.!?][ \\t]+)(\\*{1,2})?('+names+'):?\\2(?::|(?=\\s|$))','gim');
  text=text.replace(pattern,(match,before,_emphasis,label)=>{
    if(/[.!?]/.test(before)&&!/^\p{Lu}/u.test(label))return match;
    return before+'\n## '+label+'\n';
  });
  text=text.replace(/\s+\*\s+/g,'\n• ').replace(/;\s*/g,';\n');
  const blocks=[];let list=null,underHeading=false;
  for(let line of text.split('\n')){
    line=line.trim();if(!line)continue;
    const heading=line.match(/^#{1,6}\s+(.+)/);
    if(heading){list=null;underHeading=true;blocks.push({kind:'heading',text:heading[1].replace(/:$/,'').trim()});continue;}
    const bullet=line.match(/^(?:[•*−-]|\d+[.)])\s+(.+)/);
    const cleaned=(bullet?bullet[1]:line).replace(/\*\*([^*]+)\*\*/g,'$1').replace(/\*([^*]+)\*/g,'$1');
    if(bullet || underHeading && /;\s*$/.test(line)){
      if(!list){list={kind:'list',items:[]};blocks.push(list);}
      list.items.push(cleaned.replace(/;$/,''));
    }else if(list && underHeading){list.items.push(cleaned);}
    else{
      list=null;
      // Long, unstructured introductions still get readable paragraph breaks.
      // Keep the original sentences; never manufacture a summary or translation.
      const sentences=cleaned.length>550?cleaned.split(/(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ\u0100-\u017F])/):[cleaned];
      let paragraph='';
      for(const sentence of sentences){
        if(paragraph && paragraph.length+sentence.length>500){blocks.push({kind:'paragraph',text:paragraph});paragraph='';}
        paragraph+=(paragraph?' ':'')+sentence;
      }
      if(paragraph)blocks.push({kind:'paragraph',text:paragraph});
    }
  }
  return blocks;
}
function renderJobDescription(container,value){
  container.replaceChildren();
  for(const block of descriptionBlocks(value)){
    if(block.kind==='list'){
      const list=document.createElement('ul');
      for(const item of block.items){const li=document.createElement('li');li.textContent=item;list.append(li);}container.append(list);
    }else{
      const node=document.createElement(block.kind==='heading'?'h4':'p');node.textContent=block.text;container.append(node);
    }
  }
}
if(typeof module!=='undefined')module.exports={descriptionBlocks};
