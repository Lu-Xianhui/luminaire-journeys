import test from 'node:test';
import assert from 'node:assert/strict';
import {PAGE,History,newPage,pageRuling,noteItem,photoItem,chronologicalPages,orderedEntries,moveItem,removeItemById,pointInZone,resizeGeometry,pointOnPaper,dropPosition,noteAtPoint,ribbonIntent,plainNoteText,calendarDay,photoTimeline,nearestTimelineDay,timelineWindow} from '../app/static/js/scrapbook-core.mjs';
import {PAPER_STYLES,RULING_STYLES,paperSvgMarkup,rulingIconMarkup} from '../app/static/js/scrapbook-papers.mjs';

test('chronology compares timestamps and keeps undated material last',()=>{
 const items=[{id:'c',timestamp:null},{id:'b',timestamp:'2026-10-20T08:00:00Z'},{id:'a',timestamp:'2026-10-20T09:00:00+02:00'}];
 assert.deepEqual(orderedEntries(items).map(e=>e.id),['a','b','c']);assert.equal(items[0].id,'c');
});
test('automatic pages separate local calendar dates and keep every photo',()=>{
 const entries=Array.from({length:9},(_,i)=>({id:String(i),has_photo:true,timestamp:`2026-10-${i<6?'20':'21'}T10:00:00`}));
 const pages=chronologicalPages(entries);
 assert.equal(pages.length,3);
 assert.equal(pages.flatMap(p=>p.items).filter(i=>i.kind==='photo').length,9);
 assert.equal(pages[2].items[0].text,'2026-10-21');
 assert.ok(pages.every(p=>p.items.length<=5));
});
test('cross-page movement retains identity and never duplicates an object',()=>{
 const one=newPage(),two=newPage(),item=noteItem('hello');one.items.push(item);
 const book={pages:[one,two]};assert.ok(moveItem(book,item.id,two.id,200,400));
 assert.equal(one.items.length,0);assert.equal(two.items[0].id,item.id);assert.equal(two.items[0].x,200);
});
test('locked items do not move, and edge movement remains recoverable',()=>{
 const page=newPage(),item=noteItem('locked',{locked:true});page.items.push(item);const book={pages:[page]};
 assert.equal(moveItem(book,item.id,page.id,500,500),false);assert.equal(item.x,120);
 item.locked=false;moveItem(book,item.id,page.id,-9999,9999);assert.ok(item.x+item.w>0);assert.ok(item.y<PAGE.height);
});
test('rotated proportional resizing preserves the opposite visual corner',()=>{
 const item=photoItem({id:'p'},{x:300,y:400,w:350,h:300,rotation:35});const result=resizeGeometry(item,80,60,true);
 const corner=i=>{const a=i.rotation*Math.PI/180;return [i.x+i.w/2-Math.cos(a)*i.w/2+Math.sin(a)*i.h/2,i.y+i.h/2-Math.sin(a)*i.w/2-Math.cos(a)*i.h/2];};
 const a=corner(item),b=corner({...item,...result});assert.ok(Math.abs(a[0]-b[0])<1e-6);assert.ok(Math.abs(a[1]-b[1])<1e-6);assert.ok(Math.abs(result.w/result.h-item.w/item.h)<1e-6);
});
test('undo/redo snapshots do not alias later edits and new edits discard redo',()=>{
 const history=new History(2),book={pages:[newPage()]};history.record(book);book.pages[0].items.push(noteItem('first'));
 const undone=history.undo(book);assert.equal(undone.pages[0].items.length,0);
 const redone=history.redo(undone);assert.equal(redone.pages[0].items[0].text,'first');
 history.undo(redone);history.record(undone);assert.equal(history.future.length,0);
});
test('horizontal photo browsing and downward pulling have different intentions',()=>{
 assert.equal(ribbonIntent(3,2),null);assert.equal(ribbonIntent(-90,4),'scroll');assert.equal(ribbonIntent(2,45),'pull');assert.equal(ribbonIntent(2,45,false),'scroll');
});
test('drop centers the actual material at the pointer under canvas zoom',()=>{
 const rect={left:100,top:200},size={w:350,h:300};
 const point=pointOnPaper(rect,.5,300,400);assert.deepEqual(point,{x:400,y:400});
 const placement=dropPosition(rect,.5,300,400,size);assert.deepEqual(placement,{x:225,y:250});
 assert.equal(rect.left+(placement.x+size.w/2)*.5,300);assert.equal(rect.top+(placement.y+size.h/2)*.5,400);
});
test('direct typing starts its caret at the clicked point and keeps edge drafts usable',()=>{
 const draft=noteAtPoint({x:400,y:300});assert.equal(draft.x+12,400);assert.equal(draft.y+10,300);assert.equal(draft.text,'');
 const edge=noteAtPoint({x:959,y:1279});assert.ok(edge.x+edge.w<=PAGE.width);assert.ok(edge.y<PAGE.height);assert.ok(edge.w>=140);
});
test('plain note limits keep newlines and never split an emoji surrogate pair',()=>{
 assert.equal(plainNoteText('甲\r\n乙\u00a0丙'),'甲\n乙 丙');
 const limited=plainNoteText('🧳'.repeat(10002));assert.equal(Array.from(limited).length,10000);assert.equal(limited,'🧳'.repeat(10000));
});

test('calendar dates retain the recorded local day, including leap day and timezone offsets',()=>{
 assert.equal(calendarDay('2024-02-29T23:30:00-08:00').key,'2024-02-29');
 assert.equal(calendarDay('2024-03-01T00:30:00+09:00').key,'2024-03-01');
 assert.equal(calendarDay('2026-02-29T12:00:00'),null);
 assert.equal(calendarDay('not a date'),null);assert.equal(calendarDay(null),null);
});
test('date scale measures calendar duration rather than how many photographs were taken',()=>{
 const many=Array.from({length:500},(_,i)=>({id:String(i),timestamp:'2025-12-31T10:00:00',has_photo:true}));
 const model=photoTimeline([...many,{id:'end',timestamp:'2026-01-04T10:00:00',has_photo:true}]);
 assert.equal(model.span,5);assert.equal(model.dated.length,2);
 assert.equal(model.dated[0].photos,500);assert.equal(model.dated[1].photos,1);
 assert.equal(model.entryCells.get('end'),502);
});
test('day groups stay together when UTC ordering interleaves local calendar dates',()=>{
 const model=photoTimeline([{id:'a',timestamp:'2026-10-02T00:30:00+12:00',has_photo:true},{id:'b',timestamp:'2026-10-01T23:30:00-12:00',has_photo:true},{id:'c',timestamp:'2026-10-02T23:00:00Z',has_photo:true}]);
 assert.deepEqual(model.days.map(d=>d.key),['2026-10-01','2026-10-02']);
 assert.deepEqual(model.days[1].entries.map(e=>e.id),['a','c']);
});
test('scrubbing across empty days snaps to nearest recorded day with stable ties',()=>{
 const model=photoTimeline([{id:'a',timestamp:'2026-10-01',has_photo:true},{id:'b',timestamp:'2026-10-05',has_photo:true}]);
 assert.equal(nearestTimelineDay(model.dated,calendarDay('2026-10-03').ordinal).key,'2026-10-01');
 assert.equal(nearestTimelineDay(model.dated,calendarDay('2026-10-04').ordinal).key,'2026-10-05');
 assert.equal(nearestTimelineDay(model.dated,-100000).key,'2026-10-01');
 assert.equal(nearestTimelineDay(model.dated,100000).key,'2026-10-05');assert.equal(nearestTimelineDay([],0),null);
});
test('search rebuilds the complete date index, and undated notes and photos remain reachable',()=>{
 const records=[{id:'a',timestamp:'2026-10-01',has_photo:true,caption:'海边'},{id:'b',timestamp:'2026-11-02',has_photo:true,filename:'SEA.jpg'},{id:'c',timestamp:null,has_photo:true,caption:'海边'},{id:'d',has_photo:false,caption:'手记'}];
 const model=photoTimeline(records);assert.equal(model.days.at(-1).key,'undated');assert.equal(model.days.at(-1).photos,1);assert.equal(model.days.at(-1).entries.length,2);
 assert.equal(photoTimeline(records,'sea').days[0].key,'2026-11-02');assert.equal(photoTimeline(records,'海边').cells.length,4);
 const empty=photoTimeline(records,'missing');assert.equal(empty.days.length,0);assert.equal(empty.span,0);
 const undated=photoTimeline(records,'手记');assert.equal(undated.span,0);assert.equal(undated.days[0].key,'undated');
});
test('thousands of photos still render a bounded viewport with direct access to the final day',()=>{
 const records=Array.from({length:10000},(_,i)=>({id:String(i),has_photo:true,timestamp:i<9999?'2026-10-01':'2026-11-01'}));
 const model=photoTimeline(records),last=model.days.at(-1),scroll=last.cell*132;
 const window=timelineWindow(model.cells.length,scroll,1280,132);
 assert.ok(window.end-window.start<=22);assert.ok(window.start<=last.cell);assert.equal(window.end,model.cells.length);
 assert.deepEqual(timelineWindow(0,0,390,117),{start:0,end:0});
 const middle=timelineWindow(model.cells.length,5000*132,390,132);assert.ok(middle.end-middle.start<=15);
});
test('removeItemById deletes photos and notes cleanly and respects lock when requested',()=>{
 const page=newPage(),photo=photoItem({id:'p1'}),note=noteItem('hello',{locked:true});
 page.items.push(photo,note);const book={pages:[page]};
 assert.equal(removeItemById(book,note.id,{respectLock:true}),null);
 assert.equal(page.items.length,2);
 const removedPhoto=removeItemById(book,photo.id,{respectLock:true});
 assert.equal(removedPhoto.item.id,photo.id);assert.equal(page.items.length,1);
 const removedLocked=removeItemById(book,note.id);
 assert.equal(removedLocked.item.id,note.id);assert.equal(page.items.length,0);
 assert.equal(removeItemById(book,'missing'),null);
});
test('pointInZone detects drop zone hits with padding and rejects empty or invalid rectangles',()=>{
 const rect={left:100,right:500,top:700,bottom:750,width:400,height:50};
 assert.equal(pointInZone(rect,300,725),true);
 assert.equal(pointInZone(rect,300,695),false);
 assert.equal(pointInZone(rect,300,695,{top:10,right:12,bottom:36,left:12}),true);
 assert.equal(pointInZone(rect,300,780,{top:10,right:12,bottom:36,left:12}),true);
 assert.equal(pointInZone(rect,300,800,{top:10,right:12,bottom:36,left:12}),false);
 assert.equal(pointInZone({left:0,right:0,top:0,bottom:0,width:0,height:0},0,0,10),false);
 assert.equal(pointInZone(rect,NaN,725),false);
});
test('vector paper styles and rulings combine independently with unique SVG ids and legacy defaults',()=>{
 assert.ok(PAPER_STYLES.filter(p=>p.group==='simple').length>=5);
 assert.ok(PAPER_STYLES.filter(p=>p.group==='classic').length>=8);
 for(const id of ['song','gilded','victorian'])assert.ok(PAPER_STYLES.some(p=>p.id===id && p.group==='classic'));
 assert.deepEqual(RULING_STYLES.map(r=>r.id),['blank','grid','lined','dot','vertical']);
 assert.equal(pageRuling({paper:'ivory'}),'blank');
 assert.equal(pageRuling({paper:'grid'}),'grid');
 assert.equal(pageRuling({paper:'parchment',ruling:'lined'}),'lined');
 assert.equal(newPage('washi','vertical').ruling,'vertical');
 const a=paperSvgMarkup('parchment','dot'),b=paperSvgMarkup('parchment','dot');
 assert.ok(a.startsWith('<svg') && a.includes('viewBox="0 0 960 1280"'));
 assert.notEqual(a,b,'generated SVG defs ids must be unique across mounted pages');
 for(const paper of PAPER_STYLES){
  for(const ruling of RULING_STYLES){
   const svg=paperSvgMarkup(paper.id,ruling.id);
   assert.ok(svg.includes('<svg') && svg.endsWith('</svg>'));
   const icon=rulingIconMarkup(paper.id,ruling.id);
   assert.ok(icon.includes('<svg') && icon.endsWith('</svg>'));
  }
 }
});
