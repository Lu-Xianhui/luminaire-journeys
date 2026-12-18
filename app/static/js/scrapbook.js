import {PAGE,clone,clamp,uid,newPage,pageRuling,noteItem,photoItem,baseItem,orderedEntries,findItem,moveItem,removeItemById,pointInZone,resizeGeometry,chronologicalPages,History,pointOnPaper,dropPosition,noteAtPoint,ribbonIntent,plainNoteText} from './scrapbook-core.mjs';
import {createPhotoTimeline} from './scrapbook-timeline.mjs';
import {PAPER_STYLES,RULING_STYLES,paperSvgMarkup,rulingIconMarkup} from './scrapbook-papers.mjs';

const data=JSON.parse(document.getElementById('scrapbook-data').textContent);
const $=id=>document.getElementById(id);
const app=$('scrapbook-app'),stage=$('book-stage'),track=$('book-track'),trashZones=[...document.querySelectorAll('[data-trash-side]')];
const entries=orderedEntries(data.entries),entryById=new Map(entries.map(e=>[e.id,e]));
const materials=new Map(data.materials.map(m=>[m.id,m]));
const history=new History();
let book=clone(data.document),revision=book.revision,currentPage=0,selected=null,zoom=.5;
let generation=0,savedGeneration=0,saveTimer=0,savePromise=null,conflict=false;
let pageObserver=null,drag=null,noticeTimer=0,fieldSession=null;
let inlineEdit=null,paperClick=null,writingMode=false,layoutPending=false;
let ribbonGesture=null,ribbonInertia=0,activeRibbonEntry=null;
const ribbon=$('photo-ribbon');
const aspects=new Map();
let lastPaperPreviewPaper=null,lastPaperPreviewRuling=null;
const motion=window.matchMedia('(prefers-reduced-motion: reduce)');
const compactPanels=window.matchMedia('(max-width: 960px)');
const storageKey='luminaire.scrapbook.view.'+data.document_key;
try{const view=JSON.parse(localStorage.getItem(storageKey)||'{}');const index=book.pages.findIndex(p=>p.id===view.page);if(index>=0)currentPage=index;if(['width','fit','0.5','0.75','1','1.25'].includes(view.zoom))$('zoom-book').value=view.zoom==='fit'&&view.layout!==2?'width':view.zoom;}catch{}

function element(tag,cls,text){const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node;}
function button(text,action,label){const node=element('button','',text);node.type='button';if(label)node.setAttribute('aria-label',label);if(action)node.addEventListener('click',action);return node;}
function photoUrl(id,large=false){return (large?data.preview_url_pattern:data.photo_url_pattern).replace('__ENTRY__',encodeURIComponent(id));}
function mapUrl(id){return data.map_url_pattern.replace('__MAP__',encodeURIComponent(id));}
function current(){return book.pages[clamp(currentPage,0,book.pages.length-1)];}
function itemCount(){return book.pages.reduce((n,p)=>n+p.items.length,0);}
function selection(){return selected?findItem(book,selected):null;}
function viewState(){try{localStorage.setItem(storageKey,JSON.stringify({page:current().id,zoom:$('zoom-book').value,layout:2}));}catch{}}
function notice(text,persistent=false,action=null){clearTimeout(noticeTimer);const box=$('book-notice');box.replaceChildren(element('span','',text));if(action)box.append(button(action.label,action.run));box.hidden=false;if(!persistent)noticeTimer=setTimeout(()=>{box.hidden=true;},6500);}
function saveStatus(text,dirty=false){$('save-label').textContent=text;$('save-book').classList.toggle('dirty',dirty);}
function syncPanels(){
  for(const kind of ['materials','inspector']){const panel=$(kind+'-panel'),toggle=$('open-'+kind),visible=kind==='materials'?(!compactPanels.matches||app.classList.contains('materials-open')):app.classList.contains('inspector-open');if(!visible&&panel.contains(document.activeElement))toggle.focus({preventScroll:true});panel.toggleAttribute('inert',!visible);panel.setAttribute('aria-hidden',String(!visible));toggle.setAttribute('aria-expanded',String(visible));}
}
compactPanels.addEventListener('change',syncPanels);
function confirmAction(message,label='确定'){
  const dialog=$('book-confirm');$('confirm-message').textContent=message;$('confirm-accept').textContent=label;dialog.returnValue='cancel';
  return new Promise(resolve=>{dialog.addEventListener('close',()=>resolve(dialog.returnValue==='confirm'),{once:true});dialog.showModal();});
}
function dirty(){generation++;saveStatus('未保存',true);clearTimeout(saveTimer);if(!conflict)saveTimer=setTimeout(save,750);}
async function requestJSON(url,options={}){
  const response=await fetch(url,options);let result;
  try{result=await response.json();}catch{throw new Error('服务没有返回可读结果，请确认本地程序仍在运行。');}
  if(!response.ok){const error=new Error(result.error||'操作暂未完成，请重试。');error.status=response.status;error.data=result;throw error;}
  return result;
}
async function save(){
  clearTimeout(saveTimer);
  if(inlineEdit?.composing)return;
  if(conflict || generation===savedGeneration)return;
  if(savePromise){await savePromise;return;}
  const sentGeneration=generation,payload=clone(book);payload.revision=revision;
  saveStatus('正在保存…',true);
  let succeeded=false;
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),20000);
  savePromise=(async()=>{
    try{
      const result=await requestJSON(data.save_url,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:controller.signal});
      revision=result.revision;book.revision=revision;savedGeneration=sentGeneration;succeeded=true;
      saveStatus(generation===savedGeneration?'已在本地保存':'仍有修改…',generation!==savedGeneration);
    }catch(error){
      if(error.status===409){conflict=true;saveStatus('版本有冲突',true);notice('另一个窗口保存了更新。当前修改仍留在这里，请先备份当前草稿，再载入磁盘版本。',true,{label:'备份草稿并载入',run:reloadConflict});}
      else{saveStatus('保存失败 · 重试',true);notice(error.name==='AbortError'?'保存等待超时。修改仍留在当前页，可以点击右上角重试。':error.message,true);}
    }finally{clearTimeout(timeout);}
  })();
  await savePromise;savePromise=null;
  if(succeeded && generation>savedGeneration)saveTimer=setTimeout(save,250);
}
async function reloadConflict(){
  // A local downloadable draft preserves edits instead of silently discarding
  // them when the user resolves a concurrent-tab conflict.
  const blob=new Blob([JSON.stringify(book,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob);
  const anchor=element('a');anchor.href=url;anchor.download='手账未合并草稿-'+Date.now()+'.json';anchor.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
  try{const result=await requestJSON(data.save_url);book=result.document;revision=book.revision;generation=savedGeneration=0;conflict=false;history.past=[];history.future=[];selected=null;currentPage=clamp(currentPage,0,book.pages.length-1);$('book-title').value=book.title;renderBoard();syncInspector();saveStatus('已载入磁盘版本');notice('未合并草稿已下载到电脑；当前显示磁盘版本。');}catch(error){notice(error.message,true);}
}
function changed(before,render=true){if(JSON.stringify(before)===JSON.stringify(book))return;history.record(before);dirty();if(render)renderBoard();syncInspector();syncTools();}
function change(action,render=true){finishInline();fieldSession=null;const before=clone(book);action();changed(before,render);}
function addItem(item,page=current()){
  page=book.pages.find(candidate=>candidate.id===page.id);
  if(!page){notice('这张纸页已经移除，请在当前页重新贴入。');return;}
  if(itemCount()>=PAGE.maxItems){notice('这本手账内容很多了，请为另一段旅程开启新册。');return;}
  change(()=>page.items.push(item));selected=item.id;currentPage=book.pages.indexOf(page);renderBoard();syncInspector();app.classList.remove('materials-open');syncPanels();
}
function insertionPoint(){const n=current().items.length;return {x:130+(n%5)*42,y:180+(n%7)*38};}
function stickerWidth(m){
  if(m.id==='travel-film-strip')return 360;
  if(m.id==='victorian-frame')return 300;
  return m.category==='tape'?300:m.category==='paper'?380:190;
}
function paletteSize(payload){
  if(payload.kind==='sticker'){const m=materials.get(payload.id);if(!m)return null;const w=stickerWidth(m);return {w,h:w*m.crop[3]/m.crop[2]};}
  const entry=entryById.get(payload.id);if(!entry)return null;
  return payload.kind==='photo'?{w:350,h:clamp(350/(aspects.get(entry.id)||4/3)+48,180,600)}:{w:430,h:220};
}
const STAMP_IDS=new Set(['postmark','cn-seal','travel-compass-stamp','travel-coffee-stain']);
function makeMaterial(id,point={}){
  const material=materials.get(id);if(!material)return null;
  const w=stickerWidth(material);
  return baseItem('sticker',{...insertionPoint(),w,h:w*material.crop[3]/material.crop[2],asset_id:id,rotation:material.category==='tape'?-5:3,opacity:STAMP_IDS.has(material.id)?.76:1,...point});
}
async function insertFromPalette(payload,page=current(),point={}){
  if(payload.kind==='sticker'){const item=makeMaterial(payload.id,point);if(item)addItem(item,page);return;}
  const entry=entryById.get(payload.id);if(!entry)return;
  if(payload.kind==='photo' && entry.has_photo){const ratio=aspects.get(entry.id)||4/3;addItem(photoItem(entry,{...insertionPoint(),w:350,h:clamp(350/ratio+48,180,600),...point}),page);}
  else if(payload.kind==='note'){
    let text=entry.caption||'';
    if(entry.full_caption){try{text=(await requestJSON(data.entry_url_pattern.replace('__ENTRY__',encodeURIComponent(entry.id)))).caption;}catch(error){notice(error.message);return;}}
    addItem(noteItem(text,{...insertionPoint(),...point}),page);
  }
}
function sprite(node,material){
  const [x,y,w,h]=material.crop;
  node.style.backgroundImage=`url("${material.url}")`;
  node.style.backgroundSize=`${material.atlas_width/w*100}% ${material.atlas_height/h*100}%`;
  node.style.backgroundPosition=`${x/(material.atlas_width-w)*100}% ${y/(material.atlas_height-h)*100}%`;
}
function image(src,cls,alt=''){
  const img=element('img',cls);img.src=src;img.alt=alt;img.draggable=false;img.loading='lazy';img.decoding='async';
  img.addEventListener('error',()=>{const fallback=element('span','sb-image-missing','图片暂不可用');img.replaceWith(fallback);},{once:true});return img;
}
function decorateItem(node,item){
  node.style.left=item.x+'px';node.style.top=item.y+'px';node.style.width=item.w+'px';node.style.height=item.h+'px';node.style.transform=`rotate(${item.rotation}deg)`;node.style.opacity=item.opacity;
  node.classList.toggle('is-selected',item.id===selected);node.classList.toggle('is-locked',item.locked);
  node.setAttribute('aria-label',item.kind==='note'?'笔记：'+(item.text.slice(0,70)||'空白笔记'):item.kind==='sticker'?(materials.get(item.asset_id)?.label||'装饰'):item.kind==='map'?'位置地图贴片':'旅行照片');
  if(item.kind==='photo'){node.dataset.frame=item.frame;const img=node.querySelector('img');if(img)img.style.objectFit=item.fit;}
  if(item.kind==='note'){
    node.dataset.background=item.background;const content=node.querySelector('.sb-note-content');
    if(inlineEdit?.item.id!==item.id)content.textContent=item.text||(item.id===selected?'写下这一刻……':'');content.classList.toggle('placeholder',!item.text&&inlineEdit?.item.id!==item.id);content.style.fontSize=item.font_size+'px';content.style.fontFamily=`var(--font-${item.font==='brush'?'hand':item.font==='script'?'script':'body'})`;content.style.color=item.color;content.style.textAlign=item.align;
  }
  const caption=node.querySelector('.sb-photo-caption');if(caption)caption.textContent=item.caption;
}
function itemElement(item){
  const node=element('div','sb-item '+item.kind);node.dataset.item=item.id;node.tabIndex=0;node.setAttribute('role','group');
  if(item.kind==='sticker'){const visual=element('div','sb-material-visual');sprite(visual,materials.get(item.asset_id));node.append(visual);}
  else if(item.kind==='note')node.append(element('div','sb-note-content'));
  else{node.append(image(item.kind==='photo'?photoUrl(item.entry_id):mapUrl(item.map_id),item.kind==='photo'?'sb-photo-image':'sb-map-image'));node.append(element('div','sb-photo-caption'));if(item.kind==='map'){const credit=element('a','sb-map-credit','© OpenStreetMap contributors');credit.href='https://www.openstreetmap.org/copyright';credit.target='_blank';credit.rel='noopener noreferrer';node.append(credit);}}
  const rotate=button('↻',null,'旋转贴片'),resize=button('↘',null,'缩放贴片');rotate.className='sb-handle sb-rotate';resize.className='sb-handle sb-resize';rotate.dataset.handle='rotate';resize.dataset.handle='resize';node.append(rotate,resize);if(item.kind==='note'){const move=button('✥',null,'移动文字');move.className='sb-handle sb-move';move.dataset.handle='move';move.title='拖动移动文字，拖至两侧边缘可删除（也可按住 Alt 拖动）';node.append(move);}decorateItem(node,item);return node;
}
function renderPageItems(page,sheet){
  const layer=sheet.querySelector('.sb-page-items');layer.replaceChildren();
  if(!page.items.length){const hint=element('div','sb-sheet-empty');hint.append(element('strong','','从这一页开始'),element('p','','从上面取一张照片，或点纸页直接写字。'));layer.append(hint);}
  else for(const item of page.items)layer.append(itemElement(item));
  sheet.dataset.rendered='true';
}
function calculateZoom(){
  const value=$('zoom-book').value;
  zoom=value==='width'?clamp((stage.clientWidth-66)/PAGE.width,.19,.9):value==='fit'?clamp(Math.min((stage.clientWidth-66)/PAGE.width,(stage.clientHeight-58)/PAGE.height),.19,1):Number(value);
  app.style.setProperty('--sb-zoom',zoom);
}
function renderBoard(direction=''){
  if(inlineEdit){layoutPending=true;return;}
  layoutPending=false;
  pageObserver?.disconnect();calculateZoom();const previousScroll=stage.scrollLeft;
  track.replaceChildren();track.dataset.view=book.view;
  const visible=book.view==='book'?[current()]:book.pages;
  if(book.view==='scroll' && 'IntersectionObserver' in window){pageObserver=new IntersectionObserver(records=>{
    for(const record of records){const sheet=record.target.querySelector('.sb-sheet'),page=book.pages.find(p=>p.id===sheet.dataset.page);if(!page)continue;
      if(record.isIntersecting){if(sheet.dataset.rendered!=='true')renderPageItems(page,sheet);}
      else if(!drag && inlineEdit?.pageId!==page.id && !page.items.some(item=>item.id===selected)){sheet.querySelector('.sb-page-items').replaceChildren();sheet.dataset.rendered='false';}
    }
  },{root:stage,rootMargin:'500px'});}else pageObserver=null;
  visible.forEach(page=>{
    const frame=element('div','sb-page-frame'+(direction?' turn-'+direction:''));frame.style.width=PAGE.width*zoom+'px';frame.style.height=PAGE.height*zoom+'px';frame.dataset.pageFrame=page.id;
    const ruling=pageRuling(page);
    const sheet=element('div','sb-sheet');sheet.dataset.page=page.id;sheet.dataset.paper=page.paper;sheet.dataset.ruling=ruling;sheet.style.transform=`scale(${zoom})`;
    const texture=element('div','sb-page-texture');texture.innerHTML=paperSvgMarkup(page.paper,ruling);
    sheet.append(texture,element('div','sb-page-items'),element('span','sb-page-folio',String(book.pages.indexOf(page)+1).padStart(2,'0')));frame.append(sheet);track.append(frame);
    if(!pageObserver || page===current())renderPageItems(page,sheet);
    pageObserver?.observe(frame);
  });
  if(book.view==='scroll'){const append=button('＋\n继续展开',()=>addPage(),'继续添加长卷纸页');append.className='sb-append-page';append.dataset.appendPage='true';track.append(append);stage.scrollLeft=previousScroll;}
  syncTools();viewState();
}
function syncTools(){
  $('undo-book').disabled=!history.past.length;$('redo-book').disabled=!history.future.length;
  $('previous-page').disabled=currentPage===0;$('next-page').disabled=currentPage>=book.pages.length-1;$('remove-page').disabled=book.pages.length<=1;
  const pagePicker=$('page-number');
  if(pagePicker.options.length!==book.pages.length){pagePicker.replaceChildren(...book.pages.map((page,index)=>{const option=element('option','',`${index+1} / ${book.pages.length} 页`);option.value=String(index);return option;}));}
  pagePicker.value=String(currentPage);
  document.querySelectorAll('[data-view]').forEach(node=>{if(node.tagName==='BUTTON')node.setAttribute('aria-pressed',String(node.dataset.view===book.view));});
  syncPaperControls();
}
function syncPaperControls(){
  const activePaper=current().paper,activeRuling=pageRuling(current());
  document.querySelectorAll('[data-paper-choice]').forEach(node=>node.setAttribute('aria-pressed',String(node.dataset.paperChoice===activePaper)));
  document.querySelectorAll('[data-ruling-choice]').forEach(node=>node.setAttribute('aria-pressed',String(node.dataset.rulingChoice===activeRuling)));
  const applyAll=$('apply-paper-all');if(applyAll)applyAll.disabled=book.pages.length<=1;
  if(lastPaperPreviewPaper!==activePaper){
    lastPaperPreviewPaper=activePaper;
    document.querySelectorAll('[data-ruling-choice]').forEach(node=>{
      const thumb=node.querySelector('.sb-ruling-thumb');
      if(thumb)thumb.innerHTML=rulingIconMarkup(activePaper,node.dataset.rulingChoice);
    });
  }
  if(lastPaperPreviewRuling!==activeRuling){
    lastPaperPreviewRuling=activeRuling;
    document.querySelectorAll('[data-paper-choice]').forEach(node=>{
      const thumb=node.querySelector('.sb-paper-thumb');
      if(thumb)thumb.innerHTML=paperSvgMarkup(node.dataset.paperChoice,activeRuling,{thumb:true});
    });
  }
}
function select(id){
  fieldSession=null;selected=id;const found=selection();if(found)currentPage=found.pageIndex;
  track.querySelectorAll('[data-item]').forEach(node=>node.classList.toggle('is-selected',node.dataset.item===id));syncInspector();syncTools();viewState();
}
function setField(id,value){const node=$(id);if(document.activeElement!==node)node.value=value;}
function syncInspector(){
  const found=selection();$('selection-empty').hidden=!!found;$('selection-controls').hidden=!found;if(!found)return;
  const item=found.item;
  $('selection-title').textContent={photo:'这一张照片',note:'这一段笔记',sticker:materials.get(item.asset_id)?.label||'装饰',map:'这个地点'}[item.kind];
  setField('item-rotation',Math.round(item.rotation));$('rotation-value').textContent=Math.round(item.rotation)+'°';setField('item-opacity',Math.round(item.opacity*100));$('opacity-value').textContent=Math.round(item.opacity*100)+'%';setField('item-width',Math.round(item.w));setField('item-height',Math.round(item.h));
  $('photo-controls').hidden=item.kind!=='photo';$('caption-controls').hidden=!['photo','map'].includes(item.kind);$('note-controls').hidden=item.kind!=='note';
  if(item.kind==='photo'){setField('photo-frame',item.frame);setField('photo-fit',item.fit);}
  if(['photo','map'].includes(item.kind))setField('item-caption',item.caption);
  if(item.kind==='note'){setField('note-text',item.text);setField('note-font',item.font);setField('note-size',item.font_size);setField('note-color',item.color);setField('note-align',item.align);setField('note-background',item.background);}
  $('lock-item').textContent=item.locked?'解锁位置':'锁定位置';
  for(const id of ['item-rotation','item-width','item-height'])$(id).disabled=item.locked;
}
function syncSelectedNode(){const found=selection();if(!found)return;const node=track.querySelector(`[data-item="${selected}"]`);if(node)decorateItem(node,found.item);syncInspector();}
function editField(id,property,parse=value=>value){
  const field=$(id);
  field.addEventListener('focus',()=>{fieldSession=null;});
  field.addEventListener('input',()=>{
    const found=selection();if(!found)return;const value=parse(field.value);if(value===null || value===found.item[property])return;
    if(fieldSession!==id+selected){history.record(book);fieldSession=id+selected;}
    found.item[property]=value;dirty();syncSelectedNode();syncTools();
  });
  field.addEventListener('blur',()=>{fieldSession=null;syncInspector();});
}
editField('item-rotation','rotation',v=>Number.isFinite(Number(v))?clamp(Number(v),-180,180):null);
editField('item-opacity','opacity',v=>clamp(Number(v)/100,.15,1));
editField('item-width','w',v=>v!==''&&Number.isFinite(Number(v))?clamp(Number(v),36,1800):null);
editField('item-height','h',v=>v!==''&&Number.isFinite(Number(v))?clamp(Number(v),36,1800):null);
editField('photo-frame','frame');editField('photo-fit','fit');editField('item-caption','caption');editField('note-text','text');editField('note-font','font');editField('note-size','font_size',v=>v!==''?clamp(Number(v),16,120):null);editField('note-color','color');editField('note-align','align');editField('note-background','background');

/* Text is edited on the paper. Empty clicks are ephemeral until the first
   character is entered; IME composition never becomes a partial autosave. */
function setWritingMode(active){writingMode=active;app.classList.toggle('writing-mode',active);$('add-note').setAttribute('aria-pressed',String(active));$('desk-hint').textContent=active?'点纸页任意位置开始写字':'点空白处写字 · 拖动摆放或拖至两侧删除 · 圆点旋转';}
function caretAtEnd(content){const range=document.createRange();range.selectNodeContents(content);range.collapse(false);const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);}
function startInline(page,point,existing=null,node=null){
  finishInline();
  page=book.pages.find(p=>p.id===page.id);if(!page)return;
  if(!existing&&itemCount()>=PAGE.maxItems){notice('这页已经收了很多内容，请先整理或移除一些贴片。');return;}
  const sheet=track.querySelector(`[data-page="${page.id}"]`);if(!sheet)return;
  const item=existing||noteAtPoint(point),before=clone(book);
  selected=item.id;currentPage=book.pages.indexOf(page);
  if(!node){node=itemElement(item);sheet.querySelector('.sb-page-items').append(node);}
  const hint=sheet.querySelector('.sb-sheet-empty');if(hint)hint.hidden=true;
  const content=node.querySelector('.sb-note-content'),controller=new AbortController();
  inlineEdit={item,pageId:page.id,node,content,before,initialHeight:item.h,inserted:!!existing,isNew:!existing,recorded:false,touched:false,composing:false,controller};
  node.classList.add('is-editing','is-selected');content.classList.remove('placeholder');content.textContent=item.text;
  content.contentEditable='plaintext-only';content.setAttribute('role','textbox');content.setAttribute('aria-label','纸页上的文字');content.setAttribute('aria-multiline','true');content.spellcheck=false;
  content.style.minHeight=item.h+'px';
  const options={signal:controller.signal};
  content.addEventListener('compositionstart',()=>{if(inlineEdit?.content===content)inlineEdit.composing=true;},options);
  content.addEventListener('compositionend',()=>{if(inlineEdit?.content===content){inlineEdit.composing=false;inlineEdit.touched=true;updateInline();}},options);
  content.addEventListener('input',()=>{if(inlineEdit?.content===content){inlineEdit.touched=true;updateInline();}},options);
  content.addEventListener('blur',()=>finishInline(),options);
  content.addEventListener('keydown',event=>{
    if(event.isComposing)return;
    if(event.key==='Escape'||((event.ctrlKey||event.metaKey)&&event.key==='Enter')){event.preventDefault();event.stopPropagation();finishInline();if(node.isConnected)node.focus({preventScroll:true});}
  },options);
  app.classList.remove('inspector-open');syncPanels();setWritingMode(false);syncInspector();syncTools();viewState();
  content.focus({preventScroll:true});if(!existing)caretAtEnd(content);
  $('desk-hint').textContent='直接写在纸上 · Esc 结束输入 · 拖左上角移动或拖至两侧删除';
}
function updateInline(){
  const session=inlineEdit;if(!session||session.composing||!session.touched)return;
  const owner=book.pages.find(p=>p.id===session.pageId);if(!owner)return;
  const raw=session.content.innerText,text=plainNoteText(raw);
  if(raw.replace(/\r\n?/g,'\n').replace(/\u00a0/g,' ')!==text){session.content.textContent=text;caretAtEnd(session.content);notice('这一段已达到一万字，请分成另一段继续写。');}
  if(!session.inserted&&!text.trim())return;
  const textChanged=session.item.text!==text;
  if(!session.recorded&&(textChanged||!session.inserted)){history.record(session.before);session.recorded=true;}
  if(!session.inserted){owner.items.push(session.item);session.inserted=true;}
  session.item.text=text;
  let resized=false;
  if(!session.item.locked){const height=Math.max(session.initialHeight,Math.min(1800,session.content.scrollHeight));if(Math.abs(height-session.item.h)>.5){const delta=height-session.item.h,angle=session.item.rotation*Math.PI/180;session.item.x=clamp(session.item.x-Math.sin(angle)*delta/2,-400,PAGE.width);session.item.y=clamp(session.item.y+(Math.cos(angle)-1)*delta/2,-400,PAGE.height);session.item.h=height;resized=true;}}
  if(resized&&!session.recorded){history.record(session.before);session.recorded=true;}
  decorateItem(session.node,session.item);syncInspector();syncTools();
  if(textChanged||resized)dirty();
}
function finishInline(){
  const session=inlineEdit;if(!session)return;
  session.composing=false;updateInline();inlineEdit=null;session.controller.abort();
  session.content.removeAttribute('contenteditable');session.content.removeAttribute('role');session.content.removeAttribute('aria-label');session.content.removeAttribute('aria-multiline');session.content.style.removeProperty('min-height');session.node.classList.remove('is-editing');
  const owner=book.pages.find(p=>p.id===session.pageId);
  if(session.isNew&&!session.item.text.trim()){
    if(session.inserted&&owner){owner.items=owner.items.filter(item=>item.id!==session.item.id);dirty();}
    session.node.remove();if(selected===session.item.id)selected=null;
  }else if(session.inserted)decorateItem(session.node,session.item);
  const sheet=track.querySelector(`[data-page="${session.pageId}"]`);if(owner&&!owner.items.length&&sheet){const hint=sheet.querySelector('.sb-sheet-empty');if(hint)hint.hidden=false;}
  syncInspector();syncTools();$('desk-hint').textContent='点空白处写字 · 拖动摆放或拖至两侧删除 · 圆点旋转';
  if(layoutPending)requestAnimationFrame(()=>{if(!inlineEdit&&!drag)renderBoard();});
}
document.addEventListener('pointerdown',event=>{if(event.isPrimary!==false&&inlineEdit&&!inlineEdit.node.contains(event.target))finishInline();},true);

function selectRibbonEntry(id){
  activeRibbonEntry=entryById.get(id)||null;
  ribbon.querySelectorAll('[data-entry]').forEach(node=>node.setAttribute('aria-pressed',String(node.dataset.entry===id)));
  const entry=activeRibbonEntry;
  $('ribbon-selection').textContent=entry?[(entry.timestamp||'时间未记').replace('T',' ').slice(0,16),entry.filename||entry.caption.slice(0,40)].filter(Boolean).join(' · '):'左右滑动挑选，向下拖到纸页';
  $('ribbon-place').disabled=!entry;$('ribbon-note').disabled=!entry?.caption;$('ribbon-map').disabled=!(Number.isFinite(entry?.lat)&&Number.isFinite(entry?.lng));
}
const photoTimeline=createPhotoTimeline({entries,onNavigate:()=>{stopRibbonInertia();endRibbon(true);},createPhoto:(entry,index)=>{
    const kind=entry.has_photo?'photo':'note';
    const pick=button('',()=>selectRibbonEntry(entry.id),'选择'+(entry.has_photo?'照片':'手记')+' '+(entry.timestamp?.slice(0,16)||entry.filename||'时间未记'));
    pick.className='sb-photo-pick';pick.draggable=false;pick.dataset.entry=entry.id;pick.dataset.palette=JSON.stringify({kind,id:entry.id});pick.style.setProperty('--photo-lean',[-2,1.5,-.7,2][index%4]+'deg');pick.setAttribute('aria-pressed',String(activeRibbonEntry?.id===entry.id));
    if(entry.has_photo){const img=image(photoUrl(entry.id),'');img.addEventListener('load',()=>{aspects.set(entry.id,img.naturalWidth/Math.max(1,img.naturalHeight));});pick.append(img);}else pick.append(element('span','sb-ribbon-note','记'));
    const peg=element('span','sb-photo-peg sb-material-visual');peg.setAttribute('aria-hidden','true');sprite(peg,materials.get('paperclip'));
    pick.append(peg,element('span','sb-ribbon-time',entry.timestamp?.slice(11,16)||'地点手记'));return pick;
}});
function renderTimeline(){
  const query=$('timeline-search').value.trim().toLocaleLowerCase();
  if(activeRibbonEntry&&query&&![activeRibbonEntry.timestamp,activeRibbonEntry.caption,activeRibbonEntry.filename].join(' ').toLocaleLowerCase().includes(query))activeRibbonEntry=null;
  photoTimeline.update(query);selectRibbonEntry(activeRibbonEntry?.id);
}
function stopRibbonInertia(){cancelAnimationFrame(ribbonInertia);ribbonInertia=0;}
function glideRibbon(velocity){
  if(motion.matches)return;let speed=clamp(velocity,-1.6,1.6)*16;
  const step=()=>{ribbonInertia=0;if(Math.abs(speed)<.35||document.hidden||motion.matches)return;const old=ribbon.scrollLeft;ribbon.scrollLeft-=speed;speed*=.91;if(ribbon.scrollLeft!==old)ribbonInertia=requestAnimationFrame(step);};
  ribbonInertia=requestAnimationFrame(step);
}
ribbon.addEventListener('pointerdown',event=>{
  if(event.button!==0||event.isPrimary===false||drag)return;
  finishInline();stopRibbonInertia();paperClick=null;
  const pick=event.target.closest('.sb-photo-pick');let payload=null;try{payload=pick?JSON.parse(pick.dataset.palette):null;}catch{}
  ribbonGesture={pointerId:event.pointerId,startX:event.clientX,startY:event.clientY,startScroll:ribbon.scrollLeft,lastX:event.clientX,lastTime:event.timeStamp,velocity:0,mode:null,pick,payload,clientX:event.clientX,clientY:event.clientY};
  (pick||ribbon).focus({preventScroll:true});
  ribbon.setPointerCapture?.(event.pointerId);event.preventDefault();
});
window.addEventListener('pointermove',event=>{
  const gesture=ribbonGesture;if(!gesture||event.pointerId!==gesture.pointerId)return;
  const dx=event.clientX-gesture.startX,dy=event.clientY-gesture.startY;gesture.clientX=event.clientX;gesture.clientY=event.clientY;
  const viewport=ribbon.getBoundingClientRect();
  if(gesture.payload&&event.clientY>viewport.bottom+10&&dy>8)gesture.mode='pull';
  if(!gesture.mode)gesture.mode=ribbonIntent(dx,dy,!!gesture.payload);
  if(!gesture.mode)return;event.preventDefault();
  if(gesture.mode==='scroll'){
    ribbon.classList.add('is-sliding');ribbon.scrollLeft=gesture.startScroll-dx;
    gesture.velocity=gesture.velocity*.6+(event.clientX-gesture.lastX)/Math.max(1,event.timeStamp-gesture.lastTime)*.4;
  }else{
    ribbon.classList.remove('is-sliding');
    if(!gesture.ghost){selectRibbonEntry(gesture.payload.id);gesture.ghost=gesture.pick.cloneNode(true);gesture.ghost.classList.add('sb-ribbon-pull-ghost');gesture.ghost.setAttribute('aria-hidden','true');document.body.append(gesture.ghost);app.classList.remove('materials-open','inspector-open');syncPanels();}
    gesture.ghost.style.left=(event.clientX-72)+'px';gesture.ghost.style.top=(event.clientY-42)+'px';
    const hit=pageAt(event.clientX,event.clientY);track.querySelectorAll('[data-page-frame]').forEach(frame=>frame.classList.toggle('drop-over',frame.dataset.pageFrame===hit?.page.id));
  }
  gesture.lastX=event.clientX;gesture.lastTime=event.timeStamp;
},{passive:false});
function endRibbon(cancel=false){
  const gesture=ribbonGesture;if(!gesture)return;ribbonGesture=null;gesture.ghost?.remove();ribbon.classList.remove('is-sliding');track.querySelectorAll('.drop-over').forEach(node=>node.classList.remove('drop-over'));
  if(cancel)return;
  if(gesture.mode==='pull'){
    const hit=pageAt(gesture.clientX,gesture.clientY),size=paletteSize(gesture.payload);
    if(hit&&size){currentPage=book.pages.indexOf(hit.page);insertFromPalette(gesture.payload,hit.page,dropPosition(hit.rect,zoom,gesture.clientX,gesture.clientY,size));}
  }else if(gesture.mode==='scroll')glideRibbon(gesture.velocity);
  else if(gesture.payload)selectRibbonEntry(gesture.payload.id);
  if(layoutPending&&!inlineEdit&&!drag)renderBoard();
}
window.addEventListener('pointerup',event=>{if(ribbonGesture?.pointerId===event.pointerId)endRibbon();});
window.addEventListener('pointercancel',event=>{if(ribbonGesture?.pointerId===event.pointerId)endRibbon(true);});
ribbon.addEventListener('wheel',event=>{if(event.ctrlKey)return;stopRibbonInertia();if(Math.abs(event.deltaY)>Math.abs(event.deltaX)){event.preventDefault();ribbon.scrollLeft+=event.deltaY*(event.deltaMode===1?16:1);}}, {passive:false});
ribbon.addEventListener('keydown',event=>{
  if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();event.stopPropagation();stopRibbonInertia();
  const entry=photoTimeline.navigatePhoto(event.target.closest('.sb-photo-pick')?.dataset.entry,event.key);if(entry)selectRibbonEntry(entry.id);
});
for(const [id,direction] of [['ribbon-previous',-1],['ribbon-next',1]])$(id).addEventListener('click',()=>{stopRibbonInertia();ribbon.scrollBy({left:direction*320,behavior:motion.matches?'auto':'smooth'});});
$('ribbon-place').addEventListener('click',()=>{if(activeRibbonEntry)insertFromPalette({kind:activeRibbonEntry.has_photo?'photo':'note',id:activeRibbonEntry.id});});
$('ribbon-note').addEventListener('click',()=>{if(activeRibbonEntry?.caption)insertFromPalette({kind:'note',id:activeRibbonEntry.id});});
$('ribbon-map').addEventListener('click',()=>{if(activeRibbonEntry)openMap(activeRibbonEntry);});
window.addEventListener('blur',()=>{stopRibbonInertia();endRibbon(true);paperClick=null;if(drag)endDrag(true);});
document.addEventListener('visibilitychange',()=>{if(document.hidden){stopRibbonInertia();endRibbon(true);}});
function materialThumb(material){const outer=element('div','sb-material-thumb');const visual=element('div','sb-material-visual');const ratio=material.crop[2]/material.crop[3];visual.style.width=ratio>=1?'100%':(ratio*100)+'%';visual.style.height=ratio>=1?(100/ratio)+'%':'100%';sprite(visual,material);outer.append(visual);return outer;}
function renderMaterials(){const category=$('decor-category').value;const list=$('decor-list');list.replaceChildren();for(const material of data.materials.filter(m=>category==='all'||m.category===category||m.collection===category)){const tile=button('',()=>addItem(makeMaterial(material.id)),'贴上'+material.label);tile.className='sb-material-tile';tile.draggable=true;tile.dataset.palette=JSON.stringify({kind:'sticker',id:material.id});tile.append(materialThumb(material),element('span','sb-material-label',material.label));list.append(tile);}}
function renderPapers(){
  const rulingList=$('ruling-list'),simpleList=$('paper-list-simple'),classicList=$('paper-list-classic');
  rulingList.replaceChildren();simpleList.replaceChildren();classicList.replaceChildren();
  const activePaper=current().paper,activeRuling=pageRuling(current());
  for(const ruling of RULING_STYLES){
    const tile=button('',()=>change(()=>{current().ruling=ruling.id;}),'纸面格线：'+ruling.label);
    tile.className='sb-ruling-choice';tile.dataset.rulingChoice=ruling.id;
    const thumb=element('span','sb-ruling-thumb');thumb.innerHTML=rulingIconMarkup(activePaper,ruling.id);
    tile.append(thumb,element('span','sb-ruling-label',ruling.short));
    rulingList.append(tile);
  }
  for(const paper of PAPER_STYLES){
    const tile=button('',()=>change(()=>{const page=current();const ruling=pageRuling(page);page.paper=paper.id;page.ruling=ruling;}),'使用'+paper.label);
    tile.className='sb-paper-choice';tile.dataset.paperChoice=paper.id;
    const thumb=element('div','sb-paper-thumb');thumb.innerHTML=paperSvgMarkup(paper.id,activeRuling,{thumb:true});
    tile.append(thumb,element('span','sb-material-label',paper.label));
    (paper.group==='simple'?simpleList:classicList).append(tile);
  }
  lastPaperPreviewPaper=activePaper;lastPaperPreviewRuling=activeRuling;
}
$('apply-paper-all').addEventListener('click',()=>{
  const paper=current().paper,ruling=pageRuling(current());
  change(()=>{for(const page of book.pages){page.paper=paper;page.ruling=ruling;}});
});
document.querySelectorAll('[data-tab]').forEach(tab=>tab.addEventListener('click',()=>{document.querySelectorAll('[data-tab]').forEach(other=>{const active=other===tab;other.setAttribute('aria-selected',String(active));other.tabIndex=active?0:-1;$(other.dataset.tab+'-panel').hidden=!active;});}));
document.querySelector('.sb-tabs').addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();event.stopPropagation();const tabs=[...document.querySelectorAll('[data-tab]')],index=tabs.indexOf(event.target);if(index<0)return;const next=event.key==='Home'?0:event.key==='End'?tabs.length-1:(index+(event.key==='ArrowRight'?1:tabs.length-1))%tabs.length;tabs[next].click();tabs[next].focus();});
$('timeline-search').addEventListener('input',renderTimeline);$('decor-category').addEventListener('change',renderMaterials);
$('materials-panel').addEventListener('dragstart',event=>{const tile=event.target.closest('[data-palette]');if(!tile)return;event.dataTransfer.setData('application/x-luminaire-scrapbook',tile.dataset.palette);event.dataTransfer.effectAllowed='copy';});
stage.addEventListener('dragover',event=>{if(event.dataTransfer.types.includes('application/x-luminaire-scrapbook')){event.preventDefault();event.dataTransfer.dropEffect='copy';}});
stage.addEventListener('drop',event=>{
  const raw=event.dataTransfer.getData('application/x-luminaire-scrapbook');if(!raw)return;event.preventDefault();
  let payload;try{payload=JSON.parse(raw);}catch{return;}
  let sheet=event.target.closest('.sb-sheet'),page;
  if(event.target.closest('[data-append-page]')){if(book.pages.length>=PAGE.maxPages)return;change(()=>book.pages.push(newPage(current().paper,pageRuling(current()))));currentPage=book.pages.length-1;page=current();}
  else if(sheet)page=book.pages.find(p=>p.id===sheet.dataset.page);
  if(!page)return;currentPage=book.pages.indexOf(page);
  const rect=sheet?.getBoundingClientRect(),size=paletteSize(payload);if(!size)return;const point=rect?dropPosition(rect,zoom,event.clientX,event.clientY,size):insertionPoint();
  insertFromPalette(payload,page,point);
});

function setTrashState(visible,activeSide=null){
  for(const zone of trashZones){
    const over=visible&&zone.dataset.trashSide===activeSide;
    zone.classList.toggle('is-visible',visible);
    zone.classList.toggle('is-over',over);
    zone.classList.toggle('is-dimmed',visible&&Boolean(activeSide)&&!over);
    zone.setAttribute('aria-hidden',String(!visible));
    const label=zone.querySelector('.sb-trash-label');
    if(label)label.textContent=over?'松手即可删除':'拖至此处移除';
  }
}
function trashSideAt(clientX,clientY){
  for(const zone of trashZones){
    const side=zone.dataset.trashSide,pad=side==='left'?{top:0,right:0,bottom:0,left:48}:{top:0,right:64,bottom:0,left:0};
    if(pointInZone(zone.getBoundingClientRect(),clientX,clientY,pad))return side;
  }
  return null;
}
function pageAt(clientX,clientY){for(const frame of track.querySelectorAll('[data-page-frame]')){const r=frame.getBoundingClientRect();if(clientX>=r.left&&clientX<=r.right&&clientY>=r.top&&clientY<=r.bottom)return {page:book.pages.find(p=>p.id===frame.dataset.pageFrame),rect:r};}return null;}
track.addEventListener('pointerdown',event=>{
  if(event.button!==0 || event.isPrimary===false || drag || event.target.closest('[data-append-page],a'))return;
  const node=event.target.closest('[data-item]'),handle=event.target.closest('[data-handle]');
  if(inlineEdit?.node===node&&inlineEdit.content.contains(event.target)&&!handle&&!writingMode)return;
  finishInline();paperClick=null;
  // Canvas manipulation ends a field edit. Otherwise a still-focused numeric
  // field would retain the previous object's value after selection/resize.
  if(document.activeElement?.closest('#selection-controls'))document.activeElement.blur();
  if(!node||(writingMode&&!handle)){const sheet=event.target.closest('.sb-sheet');if(sheet){currentPage=book.pages.findIndex(p=>p.id===sheet.dataset.page);paperClick={pointerId:event.pointerId,pageId:sheet.dataset.page,x:event.clientX,y:event.clientY,moved:false};}select(null);return;}
  const note=findItem(book,node.dataset.item);
  if(note?.item.kind==='note'&&!handle&&!event.altKey){select(note.item.id);startInline(note.page,null,note.item,node);return;}
  select(node.dataset.item);node.focus({preventScroll:true});const found=selection();if(!found || found.item.locked)return;
  event.preventDefault();const method=event.target.closest('[data-handle]')?.dataset.handle||'move';const sheetRect=node.closest('.sb-sheet').getBoundingClientRect();
  const item=clone(found.item);drag={id:item.id,pointerId:event.pointerId,pageId:found.page.id,node,method,item,before:clone(book),startX:event.clientX,startY:event.clientY,clientX:event.clientX,clientY:event.clientY,active:false,overTrash:null,sheetRect,grabX:(event.clientX-sheetRect.left)/zoom-item.x,grabY:(event.clientY-sheetRect.top)/zoom-item.y};
  drag.centerX=sheetRect.left+(item.x+item.w/2)*zoom;drag.centerY=sheetRect.top+(item.y+item.h/2)*zoom;drag.startAngle=Math.atan2(event.clientY-drag.centerY,event.clientX-drag.centerX);
  node.setPointerCapture?.(event.pointerId);
});
window.addEventListener('pointermove',event=>{
  if(paperClick?.pointerId===event.pointerId&&Math.hypot(event.clientX-paperClick.x,event.clientY-paperClick.y)>5)paperClick.moved=true;
  if(!drag||drag.pointerId!==event.pointerId)return;drag.clientX=event.clientX;drag.clientY=event.clientY;
  const dx=event.clientX-drag.startX,dy=event.clientY-drag.startY;
  if(!drag.active && Math.hypot(dx,dy)<3)return;
  drag.active=true;event.preventDefault();const found=findItem(book,drag.id);if(!found)return;
  if(drag.method==='move'){
    if(!drag.ghost){drag.ghost=element('div','sb-drag-ghost');drag.ghost.style.width=drag.item.w*zoom+'px';drag.ghost.style.height=drag.item.h*zoom+'px';drag.ghost.style.transform=`rotate(${drag.item.rotation}deg)`;drag.ghost.style.transformOrigin='center';const copy=drag.node.cloneNode(true);copy.classList.remove('is-selected');copy.style.left='0';copy.style.top='0';copy.style.transformOrigin='left top';copy.style.transform=`scale(${zoom})`;drag.ghost.append(copy);document.body.append(drag.ghost);drag.node.classList.add('is-moving');if(compactPanels.matches){app.classList.remove('materials-open','inspector-open');syncPanels();}setTrashState(true,null);}
    // The ghost uses the original sheet coordinate system; the final placement
    // is resolved against the destination sheet, including in scroll mode.
    drag.ghost.style.left=(drag.sheetRect.left+drag.item.x*zoom+dx)+'px';drag.ghost.style.top=(drag.sheetRect.top+drag.item.y*zoom+dy)+'px';
    const trashSide=trashSideAt(event.clientX,event.clientY);
    if(trashSide!==drag.overTrash){drag.overTrash=trashSide;setTrashState(true,trashSide);drag.ghost.classList.toggle('is-deleting',Boolean(trashSide));}
    if(!trashSide){
      const viewport=stage.getBoundingClientRect();if(book.view==='scroll'){if(event.clientX>viewport.right-36)stage.scrollLeft+=14;if(event.clientX<viewport.left+36)stage.scrollLeft-=14;}
      if(event.clientY>viewport.bottom-28)stage.scrollTop+=10;if(event.clientY<viewport.top+28)stage.scrollTop-=10;
    }
  }else if(drag.method==='resize'){Object.assign(found.item,resizeGeometry(drag.item,dx/zoom,dy/zoom,found.item.kind!=='note'&&!event.altKey));decorateItem(drag.node,found.item);}
  else{const angle=(Math.atan2(event.clientY-drag.centerY,event.clientX-drag.centerX)-drag.startAngle)*180/Math.PI+drag.item.rotation;found.item.rotation=((angle+540)%360)-180;if(event.shiftKey)found.item.rotation=Math.round(found.item.rotation/15)*15;decorateItem(drag.node,found.item);}
},{passive:false});
function endDrag(cancel=false){
  if(!drag)return;const state=drag;drag=null;state.ghost?.remove();state.node.classList.remove('is-moving');setTrashState(false,null);
  if(cancel){book=state.before;renderBoard();syncInspector();return;}
  if(!state.active){syncInspector();return;}
  if(state.method==='move'){
    if(state.overTrash){
      if(removeItemById(book,state.id,{respectLock:true})){
        if(selected===state.id)selected=null;
        changed(state.before);
      }
      return;
    }
    let target=pageAt(state.clientX,state.clientY);
    const append=track.querySelector('[data-append-page]');const r=append?.getBoundingClientRect();
    if(!target&&r&&state.clientX>=r.left&&state.clientX<=r.right&&state.clientY>=r.top&&state.clientY<=r.bottom&&book.pages.length<PAGE.maxPages){const page=newPage(current().paper,pageRuling(current()));book.pages.push(page);target={page,rect:{left:state.clientX-120*zoom,top:state.clientY-180*zoom}};}
    if(!target)target={page:book.pages.find(p=>p.id===state.pageId),rect:state.sheetRect};
    moveItem(book,state.id,target.page.id,(state.clientX-target.rect.left)/zoom-state.grabX,(state.clientY-target.rect.top)/zoom-state.grabY);currentPage=book.pages.indexOf(target.page);
  }
  changed(state.before);select(state.id);
}
window.addEventListener('pointerup',event=>{
  if(drag?.pointerId===event.pointerId){
    drag.clientX=event.clientX;drag.clientY=event.clientY;
    if(drag.active&&drag.method==='move')drag.overTrash=trashSideAt(event.clientX,event.clientY);
    endDrag();
  }
  const click=paperClick;if(click?.pointerId!==event.pointerId)return;paperClick=null;
  if(click.moved)return;const hit=pageAt(event.clientX,event.clientY);if(hit?.page.id===click.pageId)startInline(hit.page,pointOnPaper(hit.rect,zoom,event.clientX,event.clientY));
});
window.addEventListener('pointercancel',event=>{if(drag?.pointerId===event.pointerId)endDrag(true);if(paperClick?.pointerId===event.pointerId)paperClick=null;});
track.addEventListener('focusin',event=>{const node=event.target.closest('[data-item]');if(node&&node.dataset.item!==selected)select(node.dataset.item);});
track.addEventListener('keydown',event=>{const node=event.target.closest('[data-item]');if(event.key==='Enter'&&event.target===node){const found=findItem(book,node.dataset.item);if(found?.item.kind==='note'){event.preventDefault();startInline(found.page,null,found.item,node);caretAtEnd(node.querySelector('.sb-note-content'));}}});

function addPage(){if(book.pages.length>=PAGE.maxPages){notice('这本手账已很厚了，可以从另一段旅程开启新册。');return;}change(()=>book.pages.push(newPage(current().paper,pageRuling(current()))));currentPage=book.pages.length-1;selected=null;renderBoard('forward');syncInspector();scrollToCurrent();}
function scrollToCurrent(){if(book.view==='scroll'){const frame=track.querySelector(`[data-page-frame="${current().id}"]`);frame?.scrollIntoView({behavior:motion.matches?'auto':'smooth',block:'nearest',inline:'start'});}else stage.scrollTop=0;}
function turn(delta){finishInline();const next=clamp(currentPage+delta,0,book.pages.length-1);if(next===currentPage)return;currentPage=next;selected=null;renderBoard(delta>0?'forward':'back');syncInspector();scrollToCurrent();}
function undo(){finishInline();const restored=history.undo(book);if(!restored)return;book=restored;book.revision=revision;currentPage=clamp(currentPage,0,book.pages.length-1);selected=null;dirty();$('book-title').value=book.title;renderBoard();syncInspector();}
function redo(){finishInline();const restored=history.redo(book);if(!restored)return;book=restored;book.revision=revision;currentPage=clamp(currentPage,0,book.pages.length-1);selected=null;dirty();$('book-title').value=book.title;renderBoard();syncInspector();}
function removeItem(){if(!selected)return;change(()=>{if(removeItemById(book,selected))selected=null;});}
function duplicate(){const found=selection();if(!found)return;const item=clone(found.item);item.id=uid();item.locked=false;item.x=clamp(item.x+28,-350,PAGE.width-30);item.y=clamp(item.y+28,-350,PAGE.height-30);addItem(item,found.page);}
$('undo-book').addEventListener('click',undo);$('redo-book').addEventListener('click',redo);$('save-book').addEventListener('click',()=>{if(conflict){reloadConflict();return;}if(revision===0&&generation===0)dirty();save();});
$('previous-page').addEventListener('click',()=>turn(-1));$('next-page').addEventListener('click',()=>turn(1));$('add-page').addEventListener('click',addPage);
$('page-number').addEventListener('change',()=>{finishInline();currentPage=clamp(Number($('page-number').value),0,book.pages.length-1);selected=null;renderBoard();syncInspector();scrollToCurrent();});
$('remove-page').addEventListener('click',async()=>{if(book.pages.length<=1)return;if(current().items.length&&!await confirmAction('移除当前纸页？可以立即用“撤销”恢复，原照片不会删除。','移除此页'))return;change(()=>{book.pages.splice(currentPage,1);currentPage=clamp(currentPage,0,book.pages.length-1);selected=null;});});
$('add-note').addEventListener('click',()=>{finishInline();setWritingMode(!writingMode);if(writingMode)notice('在想写字的位置点一下；也可以直接写在照片上。');});
$('delete-item').addEventListener('click',removeItem);$('duplicate-item').addEventListener('click',duplicate);
$('lock-item').addEventListener('click',()=>{const found=selection();if(found)change(()=>found.item.locked=!found.item.locked);});
for(const [id,delta] of [['layer-up',1],['layer-down',-1]])$(id).addEventListener('click',()=>{const f=selection();if(!f)return;const target=clamp(f.index+delta,0,f.page.items.length-1);change(()=>{[f.page.items[f.index],f.page.items[target]]=[f.page.items[target],f.page.items[f.index]];});});
$('auto-layout').addEventListener('click',async()=>{
  const pages=chronologicalPages(entries);if(!pages.length){notice('这段旅程还没有照片，可先写笔记或贴地图。');return;}
  const empty=book.pages.length===1&&book.pages[0].items.length===0;
  if((empty?0:book.pages.length)+pages.length>PAGE.maxPages||itemCount()+pages.reduce((n,p)=>n+p.items.length,0)>PAGE.maxItems){notice('这段旅程照片很多，请先从左侧挑选照片分批贴入。');return;}
  if(!await confirmAction(`将按日期排好 ${entries.filter(e=>e.has_photo).length} 张照片，生成 ${pages.length} 页${empty?'。':'，追加在现有内容后面。原页面保留。'}`,'开始排版'))return;
  change(()=>{currentPage=empty?0:book.pages.length;book.pages=empty?pages:[...book.pages,...pages];selected=null;});scrollToCurrent();notice('照片已按日期铺好，可以继续移动、写字或贴上装饰。');
});
document.querySelectorAll('button[data-view]').forEach(node=>node.addEventListener('click',()=>{if(book.view===node.dataset.view)return;change(()=>book.view=node.dataset.view);scrollToCurrent();}));
$('zoom-book').addEventListener('change',()=>{renderBoard();scrollToCurrent();});
let resizeTimer=0;new ResizeObserver(()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{if(!drag&&!inlineEdit&&!ribbonGesture)renderBoard();else layoutPending=true;},120);}).observe(stage);
$('book-title').addEventListener('focus',()=>fieldSession=null);
$('book-title').addEventListener('input',()=>{const value=$('book-title').value.trim();if(!value)return;if(fieldSession!=='title'){history.record(book);fieldSession='title';}book.title=value;dirty();syncTools();});
$('book-title').addEventListener('blur',()=>{if(!$('book-title').value.trim())$('book-title').value=book.title;fieldSession=null;});
$('open-materials').addEventListener('click',()=>{app.classList.toggle('materials-open');app.classList.remove('inspector-open');syncPanels();});$('open-inspector').addEventListener('click',()=>{app.classList.toggle('inspector-open');app.classList.remove('materials-open');syncPanels();});
document.querySelectorAll('[data-close-panel]').forEach(node=>node.addEventListener('click',()=>{app.classList.remove(node.dataset.closePanel+'-open');syncPanels();$('open-'+node.dataset.closePanel).focus();}));
window.addEventListener('keydown',event=>{
  const editing=event.target.closest('input,textarea,select,[contenteditable]:not([contenteditable=false])');
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='s'){event.preventDefault();save();return;}
  if(editing)return;
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='z'){event.preventDefault();event.shiftKey?redo():undo();return;}
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='y'){event.preventDefault();redo();return;}
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='d'&&selected){event.preventDefault();duplicate();return;}
  if(event.key==='Escape'){finishInline();endDrag(true);endRibbon(true);paperClick=null;setWritingMode(false);select(null);app.classList.remove('materials-open','inspector-open');syncPanels();return;}
  if((event.key==='Delete'||event.key==='Backspace')&&selected){event.preventDefault();removeItem();return;}
  const offset={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key],found=selection();
  if(offset&&found&&!found.item.locked){event.preventDefault();const step=event.shiftKey?10:1;change(()=>moveItem(book,selected,found.page.id,found.item.x+offset[0]*step,found.item.y+offset[1]*step));}
});
window.addEventListener('beforeunload',event=>{if(generation!==savedGeneration||savePromise||(inlineEdit?.composing&&inlineEdit.content.innerText.trim())){event.preventDefault();event.returnValue='';}});

let mapEntry=null,mapSnapshot=null,mapSequence=0,mapController=null;
function openMap(entry){mapEntry=entry;mapSnapshot=null;mapSequence++;mapController?.abort();$('map-stamp-name').textContent=(entry.timestamp?.slice(0,16).replace('T',' ')||'这个地点')+' · 原旅程中的位置';$('map-stamp-status').textContent='';$('map-stamp-preview').replaceChildren(element('p','','选择比例后生成底图，原地点会用图钉标出。'));$('insert-map-stamp').disabled=true;$('render-map-stamp').disabled=false;$('map-stamp-dialog').showModal();}
$('map-stamp-zoom').addEventListener('change',()=>{mapSequence++;mapController?.abort();mapSnapshot=null;$('insert-map-stamp').disabled=true;$('render-map-stamp').disabled=false;$('map-stamp-status').textContent='比例已改变，请重新生成这张底图。';});
$('map-stamp-dialog').addEventListener('close',()=>{mapSequence++;mapController?.abort();});
$('render-map-stamp').addEventListener('click',async()=>{
  if(!mapEntry)return;const sequence=++mapSequence,entry=mapEntry,level=Number($('map-stamp-zoom').value);mapController?.abort();mapController=new AbortController();
  $('render-map-stamp').disabled=true;$('insert-map-stamp').disabled=true;$('map-stamp-status').textContent='正在生成这张位置底图…';
  const timeout=setTimeout(()=>mapController?.abort(),40000);
  try{const result=await requestJSON(data.map_create_url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({entry_id:entry.id,zoom:level}),signal:mapController.signal});if(sequence!==mapSequence||!$('map-stamp-dialog').open)return;mapSnapshot=result;const preview=image(result.url,'','带有原地点图钉的地图贴片');$('map-stamp-preview').replaceChildren(preview);$('map-stamp-status').textContent='图钉就是原来的拍摄或手记位置。';$('insert-map-stamp').disabled=false;}
  catch(error){if(sequence===mapSequence)$('map-stamp-status').textContent=error.name==='AbortError'?'底图等待超时，可以重试；原照片与手账都不受影响。':error.message;}
  finally{clearTimeout(timeout);if(sequence===mapSequence)$('render-map-stamp').disabled=false;}
});
$('insert-map-stamp').addEventListener('click',()=>{if(!mapSnapshot||mapSnapshot.entry_id!==mapEntry?.id)return;addItem(baseItem('map',{...insertionPoint(),entry_id:mapEntry.id,map_id:mapSnapshot.id,zoom:mapSnapshot.zoom,w:430,h:330,rotation:2,caption:(mapEntry.timestamp?.slice(0,10)||'')+' 走到这里'}));$('map-stamp-dialog').close();});

renderTimeline();renderMaterials();renderPapers();renderBoard();syncInspector();syncPanels();
if(!revision)saveStatus('新手账 · 待落笔');
if(data.warning)notice(data.warning,true);
