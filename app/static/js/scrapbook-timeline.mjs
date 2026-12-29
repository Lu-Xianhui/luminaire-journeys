import {clamp,photoTimeline,nearestTimelineDay,timelineWindow} from './scrapbook-core.mjs';

const $=id=>document.getElementById(id);
const tr=(key,params)=>globalThis.t?globalThis.t(key,params):key;
function node(tag,cls,text){const el=document.createElement(tag);el.className=cls;if(text!==undefined)el.textContent=text;return el;}
const dateLabel=key=>key==='undated'?tr('common.date_undated'):key.replaceAll('-',' / ');
const dayCount=day=>day.entries.length>day.photos?tr('scrapbook.timeline.day_photos_notes',{photos:day.photos,notes:day.entries.length-day.photos}):tr('scrapbook.timeline.day_photos',{photos:day.photos});

// Virtualize the photo string, not the calendar: every day is reachable immediately.
export function createPhotoTimeline({entries,createPhoto,onNavigate}) {
  const ribbon=$('photo-ribbon'),list=$('timeline-list'),ruler=$('timeline-ruler'),dialog=$('timeline-calendar');
  let model=photoTimeline(entries),current=null,stride=132,windowKey='',frame=0,pointer=null,months=[],calendarMonth='',filtering=false;
  const readStride=()=>Number.parseFloat(getComputedStyle(ribbon).getPropertyValue('--ribbon-stride'))||132;
  function setCurrent(day,announce=false){
    if(!day)return;
    current=day;
    $('timeline-current-date').textContent=dateLabel(day.key);
    $('timeline-open-calendar').setAttribute('aria-label',tr('scrapbook.timeline.open_calendar_aria',{date:dateLabel(day.key),count:dayCount(day)}));
    const dated=day.ordinal!==null;
    $('timeline-marker').hidden=!dated;
    if(dated){
      $('timeline-marker').style.left=((day.ordinal-model.first+.5)/model.span*100)+'%';
      ruler.setAttribute('aria-valuenow',String(day.ordinal-model.first));
    }else ruler.setAttribute('aria-valuenow','0');
    ruler.setAttribute('aria-valuetext',`${dateLabel(day.key)} · ${dayCount(day)}`);
    if(announce)$('timeline-status').textContent=tr('scrapbook.timeline.jumped_to',{date:dateLabel(day.key),count:dayCount(day)});
  }
  function renderWindow(){
    frame=0;
    if(!model.cells.length){$('ribbon-previous').disabled=true;$('ribbon-next').disabled=true;return;}
    const {start,end}=timelineWindow(model.cells.length,ribbon.scrollLeft,ribbon.clientWidth,stride);
    const key=`${start}:${end}:${stride}`;
    if(windowKey!==key){
      windowKey=key;
      // Retain existing nodes so loaded thumbnails and keyboard focus survive scrolling.
      const existing=new Map([...list.children].map(el=>[Number(el.dataset.cell),el]));
      const wanted=new Set();
      for(let i=start;i<end;i++){
        wanted.add(i);let cell=existing.get(i);const {day,entry}=model.cells[i];
        if(!cell){
          if(entry){cell=node('div','sb-timeline-entry');cell.append(createPhoto(entry,i));}
          else{
            cell=node('div','sb-timeline-date');
            const date=node('span','sb-date-card-number',day.key==='undated'?'—':day.key.slice(8));
            const month=day.key==='undated'?tr('common.date_undated'):tr('scrapbook.timeline.month_card',{year:day.key.slice(0,4),month:Number(day.key.slice(5,7))});
            cell.append(node('span','sb-date-card-month',month),date,node('span','sb-date-card-count',dayCount(day)));
            cell.setAttribute('aria-label',`${dateLabel(day.key)} · ${dayCount(day)}`);
          }
          cell.dataset.cell=i;list.insertBefore(cell,[...list.children].find(el=>Number(el.dataset.cell)>i)||null);
        }
        cell.style.left=(12+i*stride)+'px';
      }
      for(const [i,el] of existing)if(!wanted.has(i))el.remove();
    }
    const index=clamp(Math.floor((ribbon.scrollLeft+stride*.45)/stride),0,model.cells.length-1);
    const day=model.cells[index]?.day;if(day&&day!==current)setCurrent(day);
    $('ribbon-previous').disabled=ribbon.scrollLeft<2;
    $('ribbon-next').disabled=ribbon.scrollLeft>=ribbon.scrollWidth-ribbon.clientWidth-2;
  }
  function queueWindow(){if(!frame)frame=requestAnimationFrame(renderWindow);}
  ribbon.addEventListener('scroll',queueWindow,{passive:true});
  function renderRuler(){
    const ink=$('timeline-ink'),ticks=$('timeline-ticks');ink.replaceChildren();ticks.replaceChildren();
    ruler.setAttribute('aria-disabled',String(!model.dated.length));
    ruler.setAttribute('aria-valuemax',String(Math.max(0,model.span-1)));
    $('timeline-open-calendar').disabled=!model.days.length;
    const total=model.days.reduce((n,day)=>n+day.photos,0);
    $('timeline-span').textContent=model.span?tr(filtering?'scrapbook.timeline.span_filtered':'scrapbook.timeline.span_journey',{span:model.span,total}):(model.days.length?tr('scrapbook.timeline.span_undated',{total}):tr('scrapbook.timeline.span_empty'));
    // Join consecutive recorded days into ink strokes. Width expresses time, not photo count.
    const runs=[];
    for(const day of model.dated){const run=runs.at(-1);if(run&&day.ordinal===run.end+1)run.end=day.ordinal;else runs.push({start:day.ordinal,end:day.ordinal});}
    for(const run of runs){const band=node('span','sb-time-stay');band.style.left=((run.start-model.first)/model.span*100)+'%';band.style.width=((run.end-run.start+1)/model.span*100)+'%';ink.append(band);}
    if(model.span){
      const count=Math.min(model.span,Math.max(2,Math.floor(ruler.clientWidth/92)));
      const offsets=new Set(Array.from({length:count},(_,i)=>Math.round(i*(model.span-1)/Math.max(1,count-1))));
      for(const offset of offsets){
        const key=new Date((model.first+offset)*86400000).toISOString().slice(0,10),tick=node('span','sb-time-tick');
        tick.style.left=((offset+.5)/model.span*100)+'%';
        tick.dataset.edge=offset===0?'first':offset===model.span-1?'last':'';
        tick.textContent=model.span>366?key.slice(0,7).replace('-',' / '):`${Number(key.slice(5,7))}.${key.slice(8)}`;
        ticks.append(tick);
      }
      ruler.style.setProperty('--tick-step',(100/Math.min(model.span,100))+'%');
    }
    if(current)setCurrent(current);else{$('timeline-marker').hidden=true;$('timeline-current-date').textContent='—';$('timeline-open-calendar').setAttribute('aria-label',tr('scrapbook.timeline.no_matching_date'));ruler.setAttribute('aria-valuenow','0');ruler.setAttribute('aria-valuetext',tr('scrapbook.timeline.no_dated_records'));}
  }
  function jump(day,announce=true){
    if(!day)return;
    onNavigate();
    ribbon.scrollLeft=day.cell*stride;
    renderWindow();setCurrent(day,announce);
  }
  function update(query=''){
    onNavigate();model=photoTimeline(entries,query);filtering=Boolean(query.trim());current=null;windowKey='';list.replaceChildren();$('timeline-status').textContent='';
    stride=readStride();
    list.style.width=Math.max(ribbon.clientWidth,model.cells.length*stride+Math.max(24,ribbon.clientWidth-stride*2))+'px';
    if(!model.cells.length)list.append(node('p','sb-panel-hint',tr('scrapbook.timeline.no_matching_items')));
    ribbon.scrollLeft=0;setCurrent(model.days[0]);renderWindow();renderRuler();
  }
  function scrub(event){
    const rect=ruler.getBoundingClientRect(),ratio=clamp((event.clientX-rect.left)/rect.width,0,1);
    const ordinal=model.first+clamp(Math.floor(ratio*model.span),0,model.span-1);
    const day=nearestTimelineDay(model.dated,ordinal);
    if(day&&day!==current)jump(day,false);
  }
  ruler.addEventListener('pointerdown',event=>{
    if(event.button!==0||event.isPrimary===false||!model.dated.length)return;
    event.preventDefault();onNavigate();pointer=event.pointerId;ruler.setPointerCapture(pointer);ruler.focus({preventScroll:true});ruler.classList.add('is-scrubbing');scrub(event);
  });
  ruler.addEventListener('pointermove',event=>{if(event.pointerId===pointer)scrub(event);});
  function endScrub(){if(pointer===null)return;pointer=null;ruler.classList.remove('is-scrubbing');setCurrent(current,true);}
  ruler.addEventListener('pointerup',endScrub);ruler.addEventListener('pointercancel',endScrub);ruler.addEventListener('lostpointercapture',endScrub);
  ruler.addEventListener('keydown',event=>{
    if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End','PageUp','PageDown'].includes(event.key))return;
    event.preventDefault();event.stopPropagation();const days=model.dated;if(!days.length)return;
    let index=days.indexOf(current);if(index<0)index=days.length;
    if(event.key==='Home')index=0;else if(event.key==='End')index=days.length-1;
    else if(event.key==='PageUp'||event.key==='PageDown'){jump(nearestTimelineDay(days,(current?.ordinal??model.first)+(event.key==='PageUp'?-7:7)));return;}
    else index+=['ArrowRight','ArrowUp'].includes(event.key)?1:-1;
    jump(days[clamp(index,0,days.length-1)]);
  });
  function renderCalendar(){
    const grid=$('calendar-days');grid.replaceChildren();$('calendar-month').value=calendarMonth;
    const monthIndex=months.indexOf(calendarMonth);
    $('calendar-previous').disabled=monthIndex<=0;$('calendar-next').disabled=monthIndex>=months.length-1;
    const monthDays=model.dated.filter(day=>day.key.startsWith(calendarMonth));
    $('calendar-summary').textContent=calendarMonth?tr('scrapbook.timeline.calendar_summary',{days:monthDays.length,photos:monthDays.reduce((n,d)=>n+d.photos,0)}):tr('scrapbook.timeline.calendar_no_dates');
    if(!calendarMonth)return;
    const first=new Date(calendarMonth+'-01T00:00:00Z'),count=new Date(Date.UTC(first.getUTCFullYear(),first.getUTCMonth()+1,0)).getUTCDate();
    for(let i=0;i<(first.getUTCDay()+6)%7;i++){const blank=node('span','sb-calendar-blank');blank.setAttribute('aria-hidden','true');grid.append(blank);}
    const byDay=new Map(monthDays.map(day=>[day.key,day]));
    for(let i=1;i<=count;i++){
      const key=`${calendarMonth}-${String(i).padStart(2,'0')}`,day=byDay.get(key),cell=node('button','sb-calendar-day');cell.type='button';cell.disabled=!day;
      cell.append(node('span','',String(i)),node('small','',day?(day.photos?String(day.photos):tr('scrapbook.timeline.calendar_note_badge')):''));
      cell.setAttribute('aria-label',`${dateLabel(key)} · ${day?dayCount(day):tr('scrapbook.timeline.calendar_no_record')}`);
      if(current?.key===key)cell.setAttribute('aria-current','date');
      if(day){cell.dataset.day=key;cell.addEventListener('click',()=>{jump(day);dialog.close();});}
      grid.append(cell);
    }
  }
  $('timeline-open-calendar').addEventListener('click',()=>{
    onNavigate();months=[...new Set(model.dated.map(day=>day.key.slice(0,7)))];
    $('calendar-month').replaceChildren(...months.map(month=>{const option=node('option','',tr('scrapbook.timeline.calendar_month_option',{year:month.slice(0,4),month:Number(month.slice(5))}));option.value=month;return option;}));
    calendarMonth=current?.ordinal!==null&&current?current.key.slice(0,7):(months[0]||'');
    $('calendar-month').disabled=!months.length;
    const undated=model.days.find(day=>day.key==='undated');$('calendar-undated').hidden=!undated;if(undated)$('calendar-undated').textContent=tr('scrapbook.timeline.calendar_undated_btn',{count:dayCount(undated)});
    renderCalendar();dialog.showModal();
  });
  $('calendar-month').addEventListener('change',event=>{calendarMonth=event.target.value;renderCalendar();});
  for(const [id,direction] of [['calendar-previous',-1],['calendar-next',1]])$(id).addEventListener('click',()=>{calendarMonth=months[clamp(months.indexOf(calendarMonth)+direction,0,months.length-1)];renderCalendar();});
  $('calendar-undated').addEventListener('click',()=>{jump(model.days.find(day=>day.key==='undated'));dialog.close();});
  dialog.addEventListener('keydown',event=>event.stopPropagation());
  dialog.addEventListener('close',()=>$('timeline-open-calendar').focus({preventScroll:true}));
  new ResizeObserver(()=>{
    const anchor=ribbon.scrollLeft/stride;stride=readStride();windowKey='';
    list.style.width=Math.max(ribbon.clientWidth,model.cells.length*stride+Math.max(24,ribbon.clientWidth-stride*2))+'px';
    ribbon.scrollLeft=anchor*stride;renderWindow();renderRuler();
  }).observe(ribbon);
  function navigatePhoto(id,key){
    const indices=[...model.entryCells.values()];if(!indices.length)return;
    const currentIndex=indices.indexOf(model.entryCells.get(id));
    const index=key==='Home'?0:key==='End'?indices.length-1:clamp((currentIndex<0?0:currentIndex)+(key==='ArrowRight'?1:-1),0,indices.length-1);
    const cellIndex=indices[index];ribbon.scrollLeft=Math.max(0,(cellIndex-.5)*stride);renderWindow();
    const pick=list.querySelector(`[data-cell="${cellIndex}"] .sb-photo-pick`);pick?.focus({preventScroll:true});return model.cells[cellIndex].entry;
  }
  return {update,navigatePhoto};
}
