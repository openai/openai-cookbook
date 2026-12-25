interface Metrics {
  der_exact: Record<string, number>;
  der_250ms: Record<string, number>;
  wer: Record<string, number>;
  word_alignment: { operation: string; reference: string[]; prediction: string[] }[];
}

const data=JSON.parse(document.getElementById('data').textContent);
const colors=['#276da6','#bd692b','#6e55b6','#25836c','#a74377','#5c7683'];
const refLabels=[...new Set((data.reference.diarization_segments||data.reference.segments).map(s=>s.speaker))].sort();
const el=<K extends keyof HTMLElementTagNameMap>(tag: K,text?: string,cls?: string)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n};
const pct=v=>v===null?'N/A':(100*v).toFixed(2)+'%';
const color=s=>colors[(refLabels.indexOf(s)+colors.length)%colors.length];
document.getElementById('title').textContent=data.label;
document.getElementById('settings').textContent=JSON.stringify(data.settings,null,2);
data.warnings.forEach(w=>document.getElementById('warnings').append(el('p',w,'warning')));
const overview=el('section',undefined,'card');overview.append(el('h2','Reference'));
overview.append(el('p',data.duration_seconds.toFixed(2)+' seconds · '+refLabels.length+' speakers'));
overview.append(el('p','DER graders: exact and ±250 ms · Overlap '+(data.settings.score_overlap?'scored':'excluded'),'muted'));
overview.append(el('p','Transcript labels use the exact DER mapping.','muted'));
document.getElementById('cards').append(overview);
for(const [name,m] of Object.entries<Metrics>(data.metrics)){
 const c=el('section',undefined,'card');c.append(el('h2',name==='draft'?'Initial draft':'Final prediction'));
 const rates=el('div',undefined,'rates');
 for(const [key,label] of [['wer','WER'],['der_exact','DER exact'],['der_250ms','DER ±250 ms']]){const r=el('div',pct(m[key].rate),'rate');r.append(el('small',label));rates.append(r)}c.append(rates);
 const t=el('table'),header=el('tr');header.append(el('th','Speaker time'),el('th','Exact'),el('th','±250 ms'));t.append(header);
 for(const [label,key] of [['Missed speech','miss_seconds'],['False alarms','false_alarm_seconds'],['Speaker confusion','confusion_seconds'],['Reference total','reference_speaker_seconds']]){const row=el('tr');row.append(el('td',label),el('td',m.der_exact[key].toFixed(3)+' s'),el('td',m.der_250ms[key].toFixed(3)+' s'));t.append(row)}c.append(t);
 c.append(el('small','WER counts: '+m.wer.substitutions+' substitutions, '+m.wer.deletions+' deletions, '+m.wer.insertions+' insertions / '+m.wer.reference_words+' reference words.'));
 document.getElementById('cards').append(c);
 const section=el('section');section.append(el('h3',name==='draft'?'Initial draft':'Final prediction'));const diff=el('div',undefined,'diff');
 m.word_alignment.forEach(a=>{const txt=a.operation==='substitute'?a.reference.join(' ')+' → '+a.prediction.join(' '):(a.operation==='delete'?a.reference:a.prediction).join(' ');diff.append(el('span',txt+' ',a.operation))});section.append(diff);document.getElementById('diffs').append(section);
}
const audio=document.getElementById('audio') as HTMLAudioElement;
const start=document.getElementById('start') as HTMLInputElement;
const end=document.getElementById('end') as HTMLInputElement;
end.value=String(Math.min(30,data.duration_seconds));start.max=end.max=data.duration_seconds;
function draw(){
 const a=Number(start.value),b=Number(end.value);if(!Number.isFinite(a)||!Number.isFinite(b)||a<0||b<=a||b>data.duration_seconds){start.setCustomValidity('Choose 0 ≤ start < end ≤ recording duration.');start.reportValidity();return}start.setCustomValidity('');
 const columns=document.getElementById('columns');columns.replaceChildren();
 for(const name of ['reference','draft','final']){
  const doc=name==='reference'?data.reference:data.predictions[name],mapping=data.metrics[name]?.der_exact.speaker_mapping||{};
  const col=el('section',undefined,'column');col.append(el('h2',{reference:'Reference transcript',draft:'Initial draft',final:'Final prediction'}[name]));
  if(!doc){col.append(el('p','No draft was supplied.'));columns.append(col);continue}
  const rows=doc.diarization_segments||doc.segments,labels=[...new Set(rows.map(s=>s.speaker))].sort();
  const label=s=>mapping[s]||s;
  for(const speaker of labels){
   const lane=el('div',undefined,'lane');lane.append(el('span',String(speaker)));const track=el('div',undefined,'track');
   rows.filter(s=>s.speaker===speaker&&s.start<b&&s.end>a).forEach(s=>{const block=el('div',undefined,'block');block.style.left=(Math.max(a,s.start)-a)/(b-a)*100+'%';block.style.width=(Math.min(b,s.end)-Math.max(a,s.start))/(b-a)*100+'%';block.style.background=color(label(speaker));block.title=s.start.toFixed(2)+'–'+s.end.toFixed(2)+' s';track.append(block)});lane.append(track);col.append(lane);
  }
  const axis=el('div',undefined,'axis');axis.append(el('span',a+' s'),el('span',b+' s'));col.append(axis);
  const list=el('div',undefined,'transcript');
  doc.segments.filter(s=>s.start<b&&s.end>a).forEach(s=>{
   const turn=el('div',undefined,'turn');turn.style.borderColor=color(label(s.speaker));
   const time=el('button',s.start.toFixed(2)+'–'+s.end.toFixed(2)+' s');time.disabled=!audio;
   time.onclick=()=>{audio.currentTime=s.start;audio.play().catch(()=>{})};
   turn.append(time,el('span',s.speaker+(mapping[s.speaker]?' → '+mapping[s.speaker]:''),'speaker'),el('p',s.text));list.append(turn);
  });col.append(list);columns.append(col);
 }
}
document.getElementById('apply').onclick=draw;
document.getElementById('all').onclick=()=>{start.value='0';end.value=data.duration_seconds;draw()};
draw();
