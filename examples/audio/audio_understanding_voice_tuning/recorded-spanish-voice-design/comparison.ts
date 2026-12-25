'use strict';
const data=JSON.parse(document.getElementById('comparison-data').textContent);
const tabs=Array.from(document.querySelectorAll<HTMLElement>('[role="tab"]'));
const audios=Array.from(document.querySelectorAll('audio'));
let selected=0;
const pending=new Map();
const time=n=>Math.floor(n/60)+':'+String(Math.floor(n%60)).padStart(2,'0');
function seek(i,seconds){
  const target=Math.max(0,Math.min(seconds,data.candidates[i].duration));
  if(audios[i].readyState>=1){audios[i].currentTime=target;pending.delete(i);}else pending.set(i,target);
}
function pauseAll(){audios.forEach(audio=>audio.pause());}
function textElement(tag,text){
  const node=document.createElement(tag);
  node.textContent=text;
  return node;
}
function renderTable(){
  const rows=data.dimensions.map(([key,label],rowIndex)=>{
    const row=document.createElement('tr');
    row.className='score-row';
    const heading=textElement('th',label);
    heading.id='criterion-'+rowIndex;
    heading.scope='row';
    row.append(heading);
    data.candidates.forEach((candidate,i)=>{
      const scores=candidate.windows.map(w=>w.review[key].score);
      const mean=scores.reduce((sum,score)=>sum+score,0)/scores.length;
      const cell=textElement('td',mean.toFixed(1));
      cell.dataset.candidate=i;
      cell.headers=heading.id+' candidate-'+i;
      cell.append(textElement('small','/5'));
      row.append(cell);
    });
    return row;
  });
  document.getElementById('comparison-scores').replaceChildren(...rows);
}
function updateSelectedColumn(){
  document.querySelectorAll<HTMLElement>('[data-candidate]').forEach(cell=>cell.classList.toggle('chosen-column',Number(cell.dataset.candidate)===selected));
  document.querySelectorAll('.candidate-header').forEach((header,i)=>header.setAttribute('aria-current',String(i===selected)));
}
function renderReasoning(){
  const c=data.candidates[selected];
  document.getElementById('reasoning-title').textContent='View the model’s reasoning and evidence';
  const sections=data.dimensions.map(([key,label])=>{
    const section=document.createElement('section');
    section.className='criterion-explanation';
    section.append(textElement('h4',label),textElement('p',c.reasoningSummary[key]));
    return section;
  });
  document.getElementById('criterion-explanations').replaceChildren(...sections);
}
function updateWaveform(){
  const audio=audios[selected],duration=data.candidates[selected].duration;
  const bars=document.querySelectorAll('.waveform i');
  bars.forEach((bar,i)=>bar.classList.toggle('played',i/bars.length<audio.currentTime/duration));
}
function renderEvidence(){
  const c=data.candidates[selected];
  const buttons=c.windows.flatMap(w=>w.review.evidence.map(e=>{
    const seconds=Math.max(w.start,Math.min(w.end,w.start+e.seconds));
    const button=document.createElement('button');
    button.type='button';
    button.dataset.seek=String(seconds);
    button.setAttribute('aria-label','Go to '+time(seconds)+' in voice '+(selected+1)+': '+e.quote);
    const timestamp=textElement('span',time(seconds));
    timestamp.className='time';
    const description=document.createElement('span');
    const quote=textElement('strong','“'+e.quote+'”');
    quote.lang='es';
    description.append(quote,textElement('span',e.observation));
    const arrow=textElement('span','↗');
    arrow.setAttribute('aria-hidden','true');
    button.append(timestamp,description,arrow);
    button.onclick=()=>{
      pauseAll();seek(selected,seconds);updateWaveform();
      audios[selected].focus({preventScroll:true});
      document.getElementById('player').scrollIntoView({block:'start'});
      document.getElementById('status').textContent='Recording positioned at '+time(seconds)+'. Press play in the audio player to listen.';
    };
    return button;
  }));
  document.getElementById('evidence').replaceChildren(...buttons);
}
function selectCandidate(index,moveFocus=false){
  pauseAll();selected=index;
  tabs.forEach((tab,i)=>{
    tab.classList.toggle('active',i===index);tab.setAttribute('aria-selected',String(i===index));tab.tabIndex=i===index?0:-1;
    audios[i].hidden=i!==index;
  });
  const c=data.candidates[index];
  document.getElementById('voice-panel').setAttribute('aria-labelledby','voice-tab-'+index);
  const recipe=document.getElementById('recipe-'+index) as HTMLTemplateElement;
  document.getElementById('recipe').replaceChildren(recipe.content.cloneNode(true));
  document.getElementById('selected-voice').textContent='Experiment '+(index+1)+' · '+c.label;
  document.getElementById('audio-duration').textContent=time(c.duration)+' · Spanish';
  const bars=c.waveform.map(value=>{
    const bar=document.createElement('i');
    bar.style.height=Math.max(6,value*78).toFixed(2)+'px';
    return bar;
  });
  document.getElementById('waveform').replaceChildren(...bars);
  document.getElementById('audio-error').hidden=!audios[index].error;
  seek(index,0);updateWaveform();updateSelectedColumn();renderReasoning();renderEvidence();
  if(moveFocus)tabs[index].focus({preventScroll:true});
  document.getElementById('status').textContent='Experiment '+(index+1)+' selected. Recording, prompt and evidence updated below.';
}
tabs.forEach((tab,index)=>{
  tab.onclick=()=>selectCandidate(index);
  tab.onkeydown=event=>{
    const next=event.key==='ArrowRight'?(index+1)%3:event.key==='ArrowLeft'?(index+2)%3:event.key==='Home'?0:event.key==='End'?2:null;
    if(next!==null){event.preventDefault();selectCandidate(next,true);}
  };
});
document.getElementById('comparison-table').addEventListener('click',event=>{
  const column=(event.target as Element).closest<HTMLElement>('[data-candidate]');
  if(column)selectCandidate(Number(column.dataset.candidate));
});
document.getElementById('comparison-table').addEventListener('keydown',event=>{
  const header=(event.target as Element).closest<HTMLElement>('.candidate-header');
  if(header&&(event.key==='Enter'||event.key===' ')){
    event.preventDefault();selectCandidate(Number(header.dataset.candidate));
  }
});
audios.forEach((audio,i)=>{
  audio.addEventListener('loadedmetadata',()=>{if(pending.has(i))seek(i,pending.get(i));});
  audio.addEventListener('timeupdate',()=>{if(i===selected)updateWaveform();});
  audio.addEventListener('play',()=>audios.forEach((other,j)=>{if(j!==i)other.pause();}));
  audio.addEventListener('error',()=>{if(i===selected)document.getElementById('audio-error').hidden=false;});
});
// Report content height so the article frame follows tabs and expanded evidence.
const viewerRoot=document.querySelector('main.embed');
function reportViewerHeight(){
  if(window.parent===window)return;
  window.parent.postMessage({viewer:'spanish-comparison',type:'audio-perception-viewer-resize',height:Math.ceil(viewerRoot.getBoundingClientRect().height)},'*');
}
new ResizeObserver(reportViewerHeight).observe(viewerRoot);
window.addEventListener('load',reportViewerHeight);
window.addEventListener('message',event=>{
  if(event.source===window.parent&&event.data?.type==='audio-perception-request-resize')reportViewerHeight();
});
renderTable();selectCandidate(0);
reportViewerHeight();
