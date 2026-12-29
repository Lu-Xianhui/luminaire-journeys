export const PAGE = Object.freeze({width:960,height:1280,maxPages:500,maxItems:6000});
export const clone = value => JSON.parse(JSON.stringify(value));
export const clamp = (value,min,max) => Math.max(min,Math.min(max,value));
export const uid = () => globalThis.crypto?.randomUUID?.().replaceAll('-','') || 's'+Date.now().toString(36)+Math.random().toString(36).slice(2);
export const pageRuling = page => page?.ruling || (page?.paper === 'grid' ? 'grid' : 'blank');
export const newPage = (paper='ivory', ruling=undefined) => ({id:uid(),paper,ruling:ruling||(paper==='grid'?'grid':'blank'),items:[]});
export function orderedEntries(entries) {
  const time = entry => {const n=Date.parse(entry.timestamp || ''); return Number.isFinite(n)?n:Infinity;};
  return [...entries].sort((a,b)=>time(a)-time(b) || String(a.id).localeCompare(String(b.id)));
}
// Keep the photograph's recorded calendar day, independent of the viewer's timezone.
export function calendarDay(timestamp) {
  const key=String(timestamp||'').slice(0,10);
  if(!/^\d{4}-\d{2}-\d{2}$/.test(key))return null;
  const time=Date.parse(key+'T00:00:00Z');
  return Number.isFinite(time)&&new Date(time).toISOString().slice(0,10)===key?{key,ordinal:time/86400000}:null;
}
export function photoTimeline(entries,query='') {
  const term=query.trim().toLocaleLowerCase(),groups=new Map();
  for(const entry of orderedEntries(entries)){
    if(term&&![entry.timestamp,entry.caption,entry.filename].join(' ').toLocaleLowerCase().includes(term))continue;
    const day=calendarDay(entry.timestamp),key=day?.key||'undated';
    if(!groups.has(key))groups.set(key,{key,ordinal:day?.ordinal??null,entries:[],photos:0});
    const group=groups.get(key);group.entries.push(entry);if(entry.has_photo)group.photos++;
  }
  const days=[...groups.values()].sort((a,b)=>(a.ordinal??Infinity)-(b.ordinal??Infinity));
  const cells=[],entryCells=new Map();
  for(const day of days){day.cell=cells.length;cells.push({day});for(const entry of day.entries){entryCells.set(entry.id,cells.length);cells.push({day,entry});}}
  const dated=days.filter(day=>day.ordinal!==null),first=dated[0]?.ordinal??null,last=dated.at(-1)?.ordinal??null;
  return {days,dated,cells,entryCells,first,last,span:first===null?0:last-first+1};
}
export function nearestTimelineDay(days,ordinal) {
  if(!days.length)return null;
  let lo=0,hi=days.length-1;
  while(lo<hi){const mid=Math.floor((lo+hi)/2);if(days[mid].ordinal<ordinal)lo=mid+1;else hi=mid;}
  return lo>0&&ordinal-days[lo-1].ordinal<=days[lo].ordinal-ordinal?days[lo-1]:days[lo];
}
export function timelineWindow(count,scroll,width,stride,overscan=5) {
  const start=clamp(Math.floor(scroll/stride)-overscan,0,Math.max(0,count-1));
  return {start,end:Math.min(count,Math.ceil((scroll+width)/stride)+overscan+1)};
}
export function baseItem(kind, options={}) {
  return {id:uid(),kind,x:120,y:180,w:330,h:260,rotation:0,opacity:1,locked:false,...options};
}
export function noteItem(text='', options={}) {
  return baseItem('note',{w:430,h:220,text,font:'body',font_size:32,color:'#3c4037',align:'left',background:'none',...options});
}
export function photoItem(entry, options={}) {
  return baseItem('photo',{entry_id:entry.id,w:350,h:300,frame:'paper',fit:'contain',caption:(entry.timestamp || '').slice(0,16).replace('T',' '),rotation:-2,...options});
}
export function pointOnPaper(rect,zoom,x,y){return {x:(x-rect.left)/zoom,y:(y-rect.top)/zoom};}
export function dropPosition(rect,zoom,x,y,size){const point=pointOnPaper(rect,zoom,x,y);return {x:clamp(point.x-size.w/2,-Math.min(350,size.w-20),PAGE.width-20),y:clamp(point.y-size.h/2,-Math.min(350,size.h-20),PAGE.height-20)};}
export function noteAtPoint(point){const x=clamp(point.x-12,-12,PAGE.width-140),y=clamp(point.y-10,-10,PAGE.height-80);return noteItem('',{x,y,w:clamp(PAGE.width-x-32,140,430),h:96});}
export function ribbonIntent(dx,dy,hasPayload=true){if(Math.hypot(dx,dy)<8)return null;return hasPayload&&dy>0&&dy>Math.abs(dx)*1.1?'pull':'scroll';}
export function plainNoteText(text){return Array.from(String(text).replace(/\r\n?/g,'\n').replace(/\u00a0/g,' ')).slice(0,10000).join('');}
export function findItem(book,id) {
  for(let p=0;p<book.pages.length;p++) {const index=book.pages[p].items.findIndex(item=>item.id===id);if(index!==-1)return {page:book.pages[p],pageIndex:p,index,item:book.pages[p].items[index]};}
  return null;
}
export function moveItem(book,id,pageId,x,y) {
  const found=findItem(book,id),target=book.pages.find(p=>p.id===pageId);
  if(!found || !target || found.item.locked)return false;
  if(found.page!==target){found.page.items.splice(found.index,1);target.items.push(found.item);}
  found.item.x=clamp(x,-Math.min(350,found.item.w-20),PAGE.width-20);
  found.item.y=clamp(y,-Math.min(350,found.item.h-20),PAGE.height-20);
  return true;
}
export function removeItemById(book,id,{respectLock=false}={}) {
  const found=findItem(book,id);
  if(!found || (respectLock && found.item.locked))return null;
  found.page.items.splice(found.index,1);
  return found;
}
export function pointInZone(rect,x,y,padding=0) {
  if(!rect || rect.width<=0 || rect.height<=0 || !Number.isFinite(x) || !Number.isFinite(y))return false;
  const pad=typeof padding==='number'?{top:padding,right:padding,bottom:padding,left:padding}:{top:0,right:0,bottom:0,left:0,...padding};
  return x>=rect.left-pad.left && x<=rect.right+pad.right && y>=rect.top-pad.top && y<=rect.bottom+pad.bottom;
}
export function resizeGeometry(item,dx,dy,keepAspect=true) {
  const angle=item.rotation*Math.PI/180,c=Math.cos(angle),s=Math.sin(angle);
  const localX=c*dx+s*dy,localY=-s*dx+c*dy;
  let w,h;
  if(keepAspect){const delta=Math.abs(localX/item.w)>Math.abs(localY/item.h)?localX/item.w:localY/item.h;const scale=clamp(1+delta,Math.max(36/item.w,36/item.h),Math.min(1800/item.w,1800/item.h));w=item.w*scale;h=item.h*scale;}
  else{w=clamp(item.w+localX,36,1800);h=clamp(item.h+localY,36,1800);}
  const dw=w-item.w,dh=h-item.h;
  return {w,h,x:clamp(item.x+(c-1)*dw/2-s*dh/2,-400,PAGE.width),y:clamp(item.y+s*dw/2+(c-1)*dh/2,-400,PAGE.height)};
}
export function chronologicalPages(entries, undatedLabel='时间未记') {
  const groups=new Map();
  for(const entry of orderedEntries(entries).filter(e=>e.has_photo)){
    const day=entry.timestamp?.slice(0,10) || undatedLabel;
    if(!groups.has(day))groups.set(day,[]);groups.get(day).push(entry);
  }
  const pages=[];
  for(const [day,photos] of groups){
    for(let offset=0;offset<photos.length;offset+=4){
      const page=newPage();
      page.items.push(noteItem(day,{x:78,y:62,w:790,h:100,font:'brush',font_size:58,color:'#87463c'}));
      photos.slice(offset,offset+4).forEach((entry,index)=>{
        page.items.push(photoItem(entry,{x:index%2?512:78,y:index<2?210:700,w:370,h:390,frame:'polaroid',rotation:index%2?2:-2}));
      });
      pages.push(page);
    }
  }
  return pages;
}
export class History {
  constructor(limit=60){this.limit=limit;this.past=[];this.future=[];}
  record(before){this.past.push(clone(before));if(this.past.length>this.limit)this.past.shift();this.future=[];}
  undo(current){if(!this.past.length)return null;this.future.push(clone(current));return this.past.pop();}
  redo(current){if(!this.future.length)return null;this.past.push(clone(current));return this.future.pop();}
}
