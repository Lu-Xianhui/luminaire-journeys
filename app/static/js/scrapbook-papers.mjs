/**
 * Pure SVG vector paper styles (minimalist + classical) and notebook rulings.
 * Each page freely combines one paper style with one ruling pattern.
 */
import {PAGE} from './scrapbook-core.mjs';

export const PAPER_STYLES = Object.freeze([
  // 简易风格 (Minimalist notebook papers)
  {id:'pure',label:'素白道林',group:'simple',base:'#fcfbf8',edge:'#ebe8df',ink:'#7d858c',accent:'#8f979e',lineOpacity:.24,dotOpacity:.38},
  {id:'ivory',label:'象牙米纸',group:'simple',base:'#faf4e8',edge:'#ede1cb',ink:'#8c7b63',accent:'#9b896e',lineOpacity:.25,dotOpacity:.4},
  {id:'mist',label:'素灰简笺',group:'simple',base:'#eef0ee',edge:'#dce0dd',ink:'#6e7874',accent:'#7f8884',lineOpacity:.25,dotOpacity:.4},
  {id:'blue',label:'灰蓝便笺',group:'simple',base:'#e5eceb',edge:'#d2dfde',ink:'#5b767b',accent:'#6c878c',lineOpacity:.26,dotOpacity:.42},
  {id:'sage',label:'浅苔青纸',group:'simple',base:'#e9efe7',edge:'#d5e1d2',ink:'#5f785d',accent:'#718a6f',lineOpacity:.26,dotOpacity:.42},
  // 古典风格 (Classical stationery papers)
  {id:'parchment',label:'欧式羊皮笺',group:'classic',base:'#f2e5cb',edge:'#dcc79e',ink:'#7d6241',accent:'#8d6e48',lineOpacity:.27,dotOpacity:.42},
  {id:'washi',label:'古典朱丝笺',group:'classic',base:'#f6eedb',edge:'#e5d5b6',ink:'#9b4c42',accent:'#a75247',lineOpacity:.25,dotOpacity:.4},
  {id:'song',label:'宋韵竹影宣',group:'classic',base:'#f5f1e6',edge:'#dfe0d2',ink:'#5c6964',accent:'#55635e',lineOpacity:.25,dotOpacity:.4},
  {id:'gilded',label:'描金洒金笺',group:'classic',base:'#f7ecd4',edge:'#e5cd9c',ink:'#8a6939',accent:'#b88c3e',lineOpacity:.25,dotOpacity:.4},
  {id:'victorian',label:'维多利亚蕾丝笺',group:'classic',base:'#f6ece6',edge:'#e1cdc4',ink:'#7a5a5c',accent:'#8a6164',lineOpacity:.26,dotOpacity:.41},
  {id:'botanical',label:'压花信笺',group:'classic',base:'#f7f0e2',edge:'#e5d9c3',ink:'#6f7259',accent:'#787c60',lineOpacity:.25,dotOpacity:.4},
  {id:'kraft',label:'旧牛皮纸',group:'classic',base:'#e4ca9c',edge:'#cba66d',ink:'#6a4e2f',accent:'#785936',lineOpacity:.28,dotOpacity:.44},
  {id:'grid',label:'泛黄旧书纸',group:'classic',base:'#f2e3c4',edge:'#dcc599',ink:'#856a46',accent:'#92744d',lineOpacity:.27,dotOpacity:.42},
]);

export const RULING_STYLES = Object.freeze([
  {id:'blank',label:'空白',short:'空白'},
  {id:'grid',label:'浅色方格',short:'方格'},
  {id:'lined',label:'横线',short:'横线'},
  {id:'dot',label:'点阵',short:'点阵'},
  {id:'vertical',label:'竖排信笺',short:'竖笺'},
]);

export const PAPER_MAP = new Map(PAPER_STYLES.map(p=>[p.id,p]));
export const RULING_MAP = new Map(RULING_STYLES.map(r=>[r.id,r]));

export function paperLabel(paper){
  const key=`scrapbook.paper.${paper.id}`;
  const translated=globalThis.t?globalThis.t(key):key;
  return translated===key?paper.label:translated;
}
export function rulingLabel(ruling){
  const key=`scrapbook.ruling.${ruling.id}`;
  const translated=globalThis.t?globalThis.t(key):key;
  return translated===key?ruling.label:translated;
}
export function rulingShortLabel(ruling){
  const key=`scrapbook.ruling_short.${ruling.id}`;
  const translated=globalThis.t?globalThis.t(key):key;
  return translated===key?ruling.short:translated;
}

let svgSequence = 0;
function nextPrefix(prefix){return prefix || `sbp${++svgSequence}`;}

export function resolvePaper(id){return PAPER_MAP.get(id) || PAPER_MAP.get('ivory');}
export function resolveRuling(id,paperId='ivory'){
  if(RULING_MAP.has(id))return id;
  return paperId==='grid'?'grid':'blank';
}

function paperBaseAndFrame(style,prefix,thumb=false){
  const W=PAGE.width,H=PAGE.height,sw=thumb?2.4:1;
  const defs=[];
  const layers=[];

  if(style.group==='simple'){
    // Gentle notebook spine crease on the far left edge, keeping the sheet clean and minimalist.
    const spineId=`${prefix}-sp`;
    defs.push(`<linearGradient id="${spineId}" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="${style.edge}" stop-opacity=".75"/><stop offset="100%" stop-color="${style.edge}" stop-opacity="0"/></linearGradient>`);
    layers.push(`<rect width="${W}" height="${H}" fill="${style.base}"/>`);
    layers.push(`<rect width="26" height="${H}" fill="url(#${spineId})"/>`);
    layers.push(`<line x1="26" y1="0" x2="26" y2="${H}" stroke="${style.edge}" stroke-width="${thumb?3:1}" opacity=".55"/>`);
  }else{
    // Classical warm edge patina vignette.
    const vigId=`${prefix}-vg`;
    defs.push(`<radialGradient id="${vigId}" cx="50%" cy="48%" r="68%"><stop offset="56%" stop-color="${style.base}" stop-opacity="0"/><stop offset="100%" stop-color="${style.edge}" stop-opacity=".72"/></radialGradient>`);
    layers.push(`<rect width="${W}" height="${H}" fill="${style.base}"/>`);
    layers.push(`<rect width="${W}" height="${H}" fill="url(#${vigId})"/>`);
  }

  if(style.id==='parchment'){
    // Classical European double hairline frame with four-corner filigree scrollwork.
    const corner=(tx,ty,sx,sy)=>`<g transform="translate(${tx} ${ty}) scale(${sx} ${sy})">`
      +`<path d="M44 82 C44 56 56 44 82 44 M44 68 C53 68 68 53 68 44 M54 54 l7 7" fill="none" stroke="${style.accent}" stroke-width="${1.5*sw}" opacity=".62"/>`
      +`<circle cx="52" cy="52" r="${2.4*sw}" fill="${style.accent}" opacity=".55"/>`
      +`</g>`;
    layers.push(
      `<g fill="none" stroke="${style.accent}" stroke-linecap="round" stroke-linejoin="round">`
      +`<rect x="34" y="34" width="${W-68}" height="${H-68}" stroke-width="${1.6*sw}" opacity=".45"/>`
      +`<rect x="44" y="44" width="${W-88}" height="${H-88}" stroke-width="${1*sw}" opacity=".34"/>`
      +corner(0,0,1,1)+corner(W,0,-1,1)+corner(0,H,1,-1)+corner(W,H,-1,-1)
      +`<path d="M454 34 l26 -8 l26 8 l-26 8 Z M454 ${H-34} l26 -8 l26 8 l-26 8 Z" fill="${style.base}" stroke-width="${1.2*sw}" opacity=".55"/>`
      +`</g>`
    );
  }else if(style.id==='washi'){
    // Traditional East-Asian vermillion book frame (朱丝栏) with key-fret corners and delicate washi fibers.
    const fret=(tx,ty,sx,sy)=>`<g transform="translate(${tx} ${ty}) scale(${sx} ${sy})">`
      +`<path d="M46 74 V46 H74 M54 74 V54 H74 M54 64 H64 V54" fill="none" stroke="${style.accent}" stroke-width="${1.35*sw}" opacity=".58"/>`
      +`</g>`;
    layers.push(
      `<g fill="none" stroke="#c8b38f" stroke-width="${1.1*sw}" opacity=".26" stroke-linecap="round">`
      +`<path d="M120 190 q42 -12 86 6 M680 260 q55 14 98 -8 M210 640 q48 16 94 -4 M710 820 q-44 10 -86 -6 M180 1040 q52 -10 104 8 M610 1120 q48 12 88 -6"/>`
      +`</g>`
      +`<g fill="none" stroke="${style.accent}" stroke-linecap="square">`
      +`<rect x="34" y="34" width="${W-68}" height="${H-68}" stroke-width="${2.6*sw}" opacity=".56"/>`
      +`<rect x="44" y="44" width="${W-88}" height="${H-88}" stroke-width="${1.1*sw}" opacity=".46"/>`
      +fret(0,0,1,1)+fret(W,0,-1,1)+fret(0,H,1,-1)+fret(W,H,-1,-1)
      +`<path d="M456 44 L480 60 L504 44 M464 44 L480 54 L496 44" stroke-width="${1.2*sw}" opacity=".5"/>`
      +`<path d="M456 ${H-44} L480 ${H-60} L504 ${H-44} M464 ${H-44} L480 ${H-54} L496 ${H-44}" stroke-width="${1.2*sw}" opacity=".5"/>`
      +`</g>`
    );
  }else if(style.id==='song'){
    // Chinese Song-dynasty scholar Xuan paper: notched Haitang-corner frame, ink bamboo silhouette & miniature vermillion seal.
    const notched=(m,k)=>`M${m+k} ${m} H${W-m-k} V${m+k} H${W-m} V${H-m-k} H${W-m-k} V${H-m} H${m+k} V${H-m-k} H${m} V${m+k} H${m+k} Z`;
    layers.push(
      `<g fill="none" stroke="${style.accent}" stroke-linejoin="miter">`
      +`<path d="${notched(34,20)}" stroke-width="${1.6*sw}" opacity=".46"/>`
      +`<path d="${notched(43,15)}" stroke-width="${.95*sw}" opacity=".32"/>`
      +`</g>`
      // Subtle ink bamboo twig in top-left margin and rising bamboo stalks in bottom-right margin
      +`<g fill="none" stroke="${style.accent}" stroke-linecap="round" opacity=".26">`
      +`<path d="M52 104 C76 88 104 72 146 62 M88 82 L106 58" stroke-width="${1.7*sw}"/>`
      +`<path d="M896 1226 C892 1152 894 1078 906 998 M894 1154 L870 1126 M898 1084 L920 1054 M899 1034 L874 1006" stroke-width="${2.1*sw}"/>`
      +`<path d="M889 1166 h11 M891 1102 h11 M897 1040 h10" stroke-width="${1.3*sw}"/>`
      +`</g>`
      +`<g fill="${style.accent}" opacity=".22">`
      +`<path d="M104 60 C118 46 136 44 148 52 C132 58 118 62 104 60 Z"/>`
      +`<path d="M122 68 C138 66 154 72 164 82 C146 80 132 76 122 68 Z"/>`
      +`<path d="M74 88 C80 72 90 62 102 58 C96 72 88 82 74 88 Z"/>`
      +`<path d="M872 1126 C852 1114 842 1100 836 1088 C854 1096 866 1110 872 1126 Z"/>`
      +`<path d="M876 1134 C854 1136 838 1144 826 1154 C846 1152 864 1146 876 1134 Z"/>`
      +`<path d="M896 1074 C878 1058 866 1044 860 1030 C878 1040 890 1056 896 1074 Z"/>`
      +`<path d="M902 1004 C888 986 882 970 882 956 C894 970 902 986 902 1004 Z"/>`
      +`<path d="M906 1018 C918 1000 924 986 926 972 C914 986 908 1000 906 1018 Z"/>`
      +`</g>`
      // Miniature classical vermillion literati seal in bottom-left margin
      +`<g opacity=".54" transform="translate(56 ${H-84})">`
      +`<rect x="0" y="0" width="${18*(thumb?1.35:1)}" height="${18*(thumb?1.35:1)}" rx="2" fill="none" stroke="#a64239" stroke-width="${1.5*sw}"/>`
      +`<path d="M5 5 h8 M9 5 v8 M5 13 h8 M5 9 h8" fill="none" stroke="#a64239" stroke-width="${1.15*sw}" transform="scale(${thumb?1.35:1})"/>`
      +`</g>`
    );
  }else if(style.id==='gilded'){
    // Chinese gilded Xuan paper (描金洒金笺): gold-leaf flecks + auspicious Ruyi cloud frame.
    const goldId=`${prefix}-gd`;
    defs.push(`<linearGradient id="${goldId}" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#deb867"/><stop offset="50%" stop-color="#b48332"/><stop offset="100%" stop-color="#e4c579"/></linearGradient>`);
    const ruyi=(cy,sy)=>`<g transform="translate(480 ${cy}) scale(1 ${sy})" fill="none" stroke="url(#${goldId})" stroke-linecap="round" stroke-linejoin="round">`
      +`<path d="M-84 0 H-38 C-34 -12 -20 -16 -12 -6 C-6 -16 6 -16 12 -6 C20 -16 34 -12 38 0 H84" stroke-width="${1.5*sw}" opacity=".72"/>`
      +`<path d="M-24 4 C-16 14 -6 14 0 8 C6 14 16 14 24 4" stroke-width="${1.15*sw}" opacity=".56"/>`
      +`<circle cx="0" cy="-2" r="${2.6*sw}" fill="url(#${goldId})" opacity=".65"/>`
      +`</g>`;
    const corner=(tx,ty,sx,sy)=>`<g transform="translate(${tx} ${ty}) scale(${sx} ${sy})" fill="none" stroke="url(#${goldId})" stroke-linecap="round">`
      +`<path d="M44 82 C44 66 56 62 60 66 C64 62 66 56 66 44 M52 52 c6 0 10 4 10 10" stroke-width="${1.4*sw}" opacity=".66"/>`
      +`</g>`;
    const flecks=[
      [78,86,10,6,18],[146,56,7,5,-24],[252,72,9,4,12],[702,64,8,5,-15],[834,82,11,6,28],[892,158,7,5,-32],
      [62,238,8,4,22],[904,352,9,5,14],[56,482,7,5,-18],[910,618,8,4,35],[64,790,10,5,-12],[896,912,8,5,24],
      [58,1084,9,5,16],[124,1212,11,6,-20],[286,1224,7,4,10],[686,1218,9,5,-14],[822,1208,10,6,26],[888,1136,7,5,-28],
    ].map(([x,y,w,h,r])=>`<rect x="${x}" y="${y}" width="${w*(thumb?1.5:1)}" height="${h*(thumb?1.5:1)}" rx="1" transform="rotate(${r} ${x} ${y})" fill="url(#${goldId})" opacity=".42"/>`).join('');
    layers.push(
      `<g>${flecks}</g>`
      +`<g fill="none" stroke="url(#${goldId})">`
      +`<rect x="34" y="34" width="${W-68}" height="${H-68}" stroke-width="${2*sw}" opacity=".62"/>`
      +`<rect x="44" y="44" width="${W-88}" height="${H-88}" stroke-width="${1.05*sw}" opacity=".48"/>`
      +`</g>`
      +corner(0,0,1,1)+corner(W,0,-1,1)+corner(0,H,1,-1)+corner(W,H,-1,-1)
      +ruyi(62,1)+ruyi(H-62,-1)
    );
  }else if(style.id==='victorian'){
    // Victorian parlour lace & cameo stationery: pearl-beaded frame, scalloped lace crests & ornate corner scrolls.
    const corner=(tx,ty,sx,sy)=>`<g transform="translate(${tx} ${ty}) scale(${sx} ${sy})" fill="none" stroke="${style.accent}" stroke-linecap="round" stroke-linejoin="round">`
      +`<path d="M46 94 C46 72 56 58 72 52 C58 56 50 68 50 48 C68 50 56 58 52 72 C58 56 72 46 94 46" stroke-width="${1.35*sw}" opacity=".62"/>`
      +`<path d="M48 76 C58 76 66 68 66 58 C66 68 74 74 84 68 M76 48 C76 58 68 66 58 66 C68 66 74 74 68 84" stroke-width="${1.05*sw}" opacity=".48"/>`
      +`<circle cx="58" cy="58" r="${2.5*sw}" fill="${style.accent}" opacity=".56"/>`
      +`</g>`;
    const crest=(cy,sy)=>`<g transform="translate(480 ${cy}) scale(1 ${sy})" fill="none" stroke="${style.accent}" stroke-linecap="round" stroke-linejoin="round">`
      +`<path d="M-120 0 Q-96 -14 -72 0 Q-48 -14 -24 0 Q0 -18 24 0 Q48 -14 72 0 Q96 -14 120 0" stroke-width="${1.25*sw}" opacity=".56"/>`
      +`<path d="M-42 6 C-28 16 -12 16 0 4 C12 16 28 16 42 6" stroke-width="${1.1*sw}" opacity=".48"/>`
      +`<path d="M0 -18 C-7 -10 -7 -2 0 4 C7 -2 7 -10 0 -18 Z" fill="${style.base}" stroke-width="${1.25*sw}" opacity=".68"/>`
      +`<circle cx="-72" cy="-5" r="${1.9*sw}" fill="${style.accent}" opacity=".5"/><circle cx="72" cy="-5" r="${1.9*sw}" fill="${style.accent}" opacity=".5"/>`
      +`</g>`;
    layers.push(
      `<g fill="none" stroke="${style.accent}">`
      +`<rect x="30" y="30" width="${W-60}" height="${H-60}" stroke-width="${1.4*sw}" opacity=".45"/>`
      +`<rect x="38" y="38" width="${W-76}" height="${H-76}" stroke-width="${2.1*sw}" stroke-dasharray="${.5*sw} ${9*sw}" stroke-linecap="round" opacity=".52"/>`
      +`<rect x="46" y="46" width="${W-92}" height="${H-92}" stroke-width="${.95*sw}" opacity=".36"/>`
      +`</g>`
      +corner(0,0,1,1)+corner(W,0,-1,1)+corner(0,H,1,-1)+corner(W,H,-1,-1)
      +crest(68,1)+crest(H-68,-1)
    );
  }else if(style.id==='botanical'){
    // European pressed-botanical stationery with engraved corner olive/fern sprigs.
    const sprig=(tx,ty,rot)=>`<g transform="translate(${tx} ${ty}) rotate(${rot})" fill="none" stroke="${style.accent}" stroke-linecap="round" stroke-linejoin="round" opacity=".56">`
      +`<path d="M0 0 C18 8 44 16 74 10" stroke-width="${1.35*sw}"/>`
      +`<path d="M0 0 C8 18 16 44 10 74" stroke-width="${1.35*sw}"/>`
      +`<path d="M22 8 C28 -2 40 -4 45 4 C37 11 28 12 22 8 Z" stroke-width="${1.1*sw}"/>`
      +`<path d="M44 12 C52 2 64 2 69 10 C60 17 50 17 44 12 Z" stroke-width="${1.1*sw}"/>`
      +`<path d="M8 22 C-2 28 -4 40 4 45 C11 37 12 28 8 22 Z" stroke-width="${1.1*sw}"/>`
      +`<path d="M12 44 C2 52 2 64 10 69 C17 60 17 50 12 44 Z" stroke-width="${1.1*sw}"/>`
      +`<circle cx="32" cy="24" r="${2*sw}" fill="${style.accent}"/><circle cx="22" cy="34" r="${1.7*sw}" fill="${style.accent}"/>`
      +`</g>`;
    layers.push(
      `<rect x="40" y="40" width="${W-80}" height="${H-80}" fill="none" stroke="${style.accent}" stroke-width="${1.2*sw}" opacity=".36"/>`
      +sprig(48,48,0)+sprig(W-48,H-48,180)
      +`<g fill="${style.accent}" opacity=".42"><circle cx="${W-54}" cy="54" r="${2.6*sw}"/><circle cx="54" cy="${H-54}" r="${2.6*sw}"/></g>`
    );
  }else if(style.id==='kraft'){
    // Warm vintage kraft paper with fine vector fiber flecks and delicate stitched border.
    layers.push(
      `<g fill="none" stroke="#856239" stroke-width="${1.2*sw}" opacity=".22" stroke-linecap="round">`
      +`<path d="M92 140 l14 -4 M248 92 l10 5 M784 166 l-15 6 M840 388 l11 6 M132 518 l16 3 M822 710 l-14 -5 M146 894 l13 -6 M742 1034 l16 4 M296 1188 l14 -3 M620 124 l-11 4"/>`
      +`</g>`
      +`<g fill="none" stroke="#f6e7c7" stroke-width="${1.1*sw}" opacity=".3" stroke-linecap="round">`
      +`<path d="M166 286 l15 4 M712 312 l-12 -5 M218 764 l14 -4 M778 906 l-16 5 M382 1106 l12 4 M554 206 l14 -3"/>`
      +`</g>`
      +`<rect x="38" y="38" width="${W-76}" height="${H-76}" fill="none" stroke="${style.accent}" stroke-width="${1.3*sw}" stroke-dasharray="${8*sw} ${7*sw}" opacity=".42"/>`
    );
  }else if(style.id==='grid'){
    // Aged antique book page with classic top/bottom book-plate ornament rules.
    layers.push(
      `<g fill="none" stroke="${style.accent}" stroke-linecap="round" opacity=".46">`
      +`<line x1="80" y1="64" x2="452" y2="64" stroke-width="${1.2*sw}"/>`
      +`<line x1="508" y1="64" x2="880" y2="64" stroke-width="${1.2*sw}"/>`
      +`<path d="M468 64 L480 56 L492 64 L480 72 Z" stroke-width="${1.2*sw}"/>`
      +`<line x1="80" y1="${H-68}" x2="452" y2="${H-68}" stroke-width="${1.2*sw}"/>`
      +`<line x1="508" y1="${H-68}" x2="880" y2="${H-68}" stroke-width="${1.2*sw}"/>`
      +`<path d="M468 ${H-68} L480 ${H-76} L492 ${H-68} L480 ${H-60} Z" stroke-width="${1.2*sw}"/>`
      +`</g>`
    );
  }

  return {defs,layers};
}

function rulingLayer(style,ruling,prefix,thumb=false){
  if(ruling==='blank')return {defs:[],layers:[]};
  // Centered notebook writing zone: x 80..880 (800px), y 112..1168 (1056px).
  const L=80,R=880,T=112,B=1168,sw=thumb?2.4:1.05;
  const defs=[],layers=[];

  if(ruling==='grid'){
    const step=thumb?64:32;
    let d='';
    for(let x=L;x<=R;x+=step)d+=`M${x} ${T}V${B}`;
    for(let y=T;y<=B;y+=step)d+=`M${L} ${y}H${R}`;
    layers.push(
      `<g fill="none" stroke="${style.ink}">`
      +`<path d="${d}" stroke-width="${sw}" opacity="${style.lineOpacity}"/>`
      +`<rect x="${L}" y="${T}" width="${R-L}" height="${B-T}" stroke-width="${sw*1.15}" opacity="${Math.min(.55,style.lineOpacity*1.25)}"/>`
      +`</g>`
    );
  }else if(ruling==='lined'){
    const step=thumb?88:44;
    let d='';
    for(let y=T+step;y<=B;y+=step)d+=`M${L} ${y}H${R}`;
    layers.push(
      `<g fill="none" stroke="${style.ink}">`
      +`<line x1="${L}" y1="${T}" x2="${R}" y2="${T}" stroke-width="${sw*1.35}" opacity="${Math.min(.55,style.lineOpacity*1.45)}"/>`
      +`<line x1="${L}" y1="${T+(thumb?10:6)}" x2="${R}" y2="${T+(thumb?10:6)}" stroke-width="${sw*.85}" opacity="${style.lineOpacity}"/>`
      +`<path d="${d}" stroke-width="${sw}" opacity="${style.lineOpacity}"/>`
      +`</g>`
    );
  }else if(ruling==='dot'){
    const step=thumb?64:32,r=thumb?4.2:1.75,patId=`${prefix}-dt`;
    defs.push(`<pattern id="${patId}" x="${L-4}" y="${T-4}" width="${step}" height="${step}" patternUnits="userSpaceOnUse"><circle cx="4" cy="4" r="${r}" fill="${style.ink}" opacity="${style.dotOpacity}"/></pattern>`);
    layers.push(`<rect x="${L-4}" y="${T-4}" width="${R-L+8}" height="${B-T+8}" fill="url(#${patId})"/>`);
  }else if(ruling==='vertical'){
    const step=thumb?100:50;
    let d='';
    for(let x=L;x<=R;x+=step)d+=`M${x} ${T}V${B}`;
    layers.push(
      `<g fill="none" stroke="${style.ink}">`
      +`<line x1="${L}" y1="${T-(thumb?10:6)}" x2="${R}" y2="${T-(thumb?10:6)}" stroke-width="${sw*.85}" opacity="${style.lineOpacity}"/>`
      +`<line x1="${L}" y1="${T}" x2="${R}" y2="${T}" stroke-width="${sw*1.3}" opacity="${Math.min(.55,style.lineOpacity*1.4)}"/>`
      +`<line x1="${L}" y1="${B}" x2="${R}" y2="${B}" stroke-width="${sw*1.3}" opacity="${Math.min(.55,style.lineOpacity*1.4)}"/>`
      +`<line x1="${L}" y1="${B+(thumb?10:6)}" x2="${R}" y2="${B+(thumb?10:6)}" stroke-width="${sw*.85}" opacity="${style.lineOpacity}"/>`
      +`<path d="${d}" stroke-width="${sw}" opacity="${style.lineOpacity}"/>`
      +`</g>`
    );
  }
  return {defs,layers};
}

export function paperSvgMarkup(paperId='ivory',rulingId='blank',{prefix='',thumb=false}={}){
  const style=resolvePaper(paperId),ruling=resolveRuling(rulingId,paperId),id=nextPrefix(prefix);
  const base=paperBaseAndFrame(style,id,thumb),grid=rulingLayer(style,ruling,id,thumb);
  const defs=[...base.defs,...grid.defs].join('');
  return `<svg class="sb-page-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${PAGE.width} ${PAGE.height}" preserveAspectRatio="none" aria-hidden="true">`
    +(defs?`<defs>${defs}</defs>`:'')
    +base.layers.join('')+grid.layers.join('')
    +`</svg>`;
}

export function rulingIconMarkup(paperId='ivory',rulingId='blank'){
  const style=resolvePaper(paperId),ruling=resolveRuling(rulingId,paperId);
  let inner='';
  if(ruling==='grid'){
    inner=`<path d="M10 12V48 M18 12V48 M26 12V48 M34 12V48 M10 12H34 M10 21H34 M10 30H34 M10 39H34 M10 48H34" fill="none" stroke="${style.ink}" stroke-width="1.15" opacity=".68"/>`;
  }else if(ruling==='lined'){
    inner=`<path d="M9 13H35 M9 16H35 M9 23H35 M9 30H35 M9 37H35 M9 44H35" fill="none" stroke="${style.ink}" stroke-width="1.2" opacity=".68"/>`;
  }else if(ruling==='dot'){
    let dots='';
    for(const y of [15,24,33,42])for(const x of [12,22,32])dots+=`<circle cx="${x}" cy="${y}" r="1.45" fill="${style.ink}" opacity=".72"/>`;
    inner=dots;
  }else if(ruling==='vertical'){
    inner=`<path d="M9 12H35 M9 48H35 M11 12V48 M18 12V48 M26 12V48 M33 12V48" fill="none" stroke="${style.ink}" stroke-width="1.15" opacity=".68"/>`;
  }else{
    inner=`<rect x="9" y="12" width="26" height="36" fill="none" stroke="${style.ink}" stroke-width=".9" stroke-dasharray="2.5 2.5" opacity=".32"/>`;
  }
  return `<svg class="sb-ruling-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 44 60" aria-hidden="true">`
    +`<rect width="44" height="60" rx="2" fill="${style.base}" stroke="${style.edge}" stroke-width="1.4"/>`
    +inner+`</svg>`;
}
