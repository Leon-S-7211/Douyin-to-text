'use strict';
const $ = id=>document.getElementById(id);
const esc = value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths={
  book:'M3 5h7l2 2 2-2h7v14h-7l-2 2-2-2H3z M12 7v14',
  library:'M4 4v16M9 4v16M14 5l5 14M3 4h2M8 4h2M13 5l2-.5',
  camera:'M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2Z M10 9l5 3-5 3z',
  live:'M8 7a7 7 0 0 0 0 10 M16 7a7 7 0 0 1 0 10 M5 4a11 11 0 0 0 0 16 M19 4a11 11 0 0 1 0 16 M14 12a2 2 0 1 1-4 0 2 2 0 0 1 4 0',
  cases:'M4 6h6l2 2h8q2 0 2 2v9q0 1-2 1H4q-2 0-2-2V7q0-1 2-1Z M5 3h6l2 2h6 M8 13h8 M8 16h5',
  file:'M5 3h10l4 4v14H5z M14 3v5h5 M9 12h6M9 16h5',
  list:'M4 5h16v14H4Z M4 10h16M4 14h16 M10 5v14',grid:'M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z',
  search:'M17 10A7 7 0 1 1 3 10a7 7 0 1 1 14 0 M15 15l6 6',
  download:'M4 16v4h16v-4 M12 3v12m-5-5 5 5 5-5',upload:'M4 16v4h16v-4 M12 15V3M7 8l5-5 5 5',
  plus:'M5 12h14 M12 5v14',right:'M9 6l6 6-6 6',down:'M6 9l6 6 6-6',back:'M14 6l-6 6 6 6',
  sort:'M7 4v16m-3-3 3 3 3-3 M17 20V4m-3 3 3-3 3 3',filter:'M3 6h7m4 0h7M3 17h11m4 0h3 M10 4h4v4h-4zM14 15h4v4h-4z',
  close:'M6 6l12 12M18 6 6 18',menu:'M4 6h16M4 12h16M4 18h16',
  edit:'M4 16 17 3l4 4-13 13-5 1z M14 6l4 4',link:'M9 7H4v13h13v-5 M10 14 21 3m-8 0h8v8',
  play:'M9 7l8 5-8 5Z M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
  cut:'M8 8 20 20M8 16 20 4M9 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M9 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0'
};
const icon = name=>`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
const colors=[
 ['#dff2e9','#277255','#63aa8a','#7fbea5','#478b72'],
 ['#e7eefc','#3e6391','#82a4d7','#8eb6d3','#547caa'],
 ['#fbefd9','#936520','#ddae60','#dbb173','#ba8357'],
 ['#efebfb','#7654a3','#ac91d4','#b3a0d4','#7367ab'],
 ['#f8e7e5','#994e4b','#d3968c','#d79c89','#b36f66'],
 ['#e3f1f5','#357483','#69a9bd','#71b8c2','#397d8d']
];
function color(t){
  const n=Array.from(t).reduce((a,c)=>(a*31+c.codePointAt(0))%colors.length,0);
  const [p,f,d]=colors[t==='待核对'?2:n];
  return `--p:${p};--fg:${f};--dot:${d}`;
}
function duration(ms,precise=false){
  if(ms==null)return '';
  const pad=n=>String(n).padStart(2,'0');
  const s=Math.floor(ms/1000);
  return (s>=3600?pad(Math.floor(s/3600))+':':'')+pad(Math.floor(s%3600/60))+':'+pad(s%60)
    +(precise&&ms%1000?'.'+String(ms%1000).padStart(3,'0'):'');
}
function timeValue(v){
  if(!v.trim())return null;
  if(!/^(?:\d{1,4}:)?\d{1,5}:[0-5]\d(?:\.\d{1,3})?$/.test(v.trim()))throw Error('请按 02:15 或 01:02:15 填写时间');
  const parts=v.trim().split(':').map(Number);
  if(parts.length===3&&parts[1]>59)throw Error('分钟数应小于 60');
  return Math.round(parts.reduce((x,y)=>x*60+y,0)*1000);
}
function range(r){
  return r.start_ms==null?'未标时间':duration(r.start_ms,true)+(r.end_ms==null?'':' – '+duration(r.end_ms,true));
}
function cover(r){
  const c=colors[(r.id*5+(r.kind==='live'?1:2))%colors.length];
  return `<div class="cover" style="--bg:${c[3]};--blob:${c[4]}">${icon(r.kind==='live'?'live':'play')}${r.duration?'<span>'+duration(r.duration)+'</span>':''}</div>`;
}
function tags(arr,limit=30){
  return `<div class="tags">${arr.slice(0,limit).map(t=>`<button type="button" data-tag="${esc(t)}" class="tag" style="${color(t)}"><span>${esc(t)}</span></button>`).join('')}${arr.length>limit?'<small>+'+(arr.length-limit)+'</small>':''}</div>`;
}
function mark(str,word){
  if(!word)return esc(str);
  const k=String(str).toLowerCase().indexOf(word.toLowerCase());
  return k<0?esc(str):esc(str.slice(0,k))+'<mark>'+esc(str.slice(k,k+word.length))+'</mark>'+esc(str.slice(k+word.length));
}
function options(arr,selected){
  return arr.map(([v,t])=>`<option value="${esc(v)}" ${String(v)===String(selected)?'selected':''}>${esc(t)}</option>`).join('');
}
let timer;
function notify(message){
  const target=$('editor').open?$('editor'):$('drawer').open?$('drawer'):document.body;
  target.append($('notice'));
  $('notice').textContent=message;
  clearTimeout(timer);
  timer=setTimeout(()=>$('notice').textContent='',3800);
}
async function api(path,method='GET',data){
  const binary=data instanceof File;
  const res=await fetch('/api/'+path,{method,headers:{'X-Library':'1',...(!binary&&data?{'Content-Type':'application/json'}:{})},body:binary?data:JSON.stringify(data)});
  const result=await res.json();
  if(!res.ok)throw Error(result.error||'操作未完成');
  return result;
}
const eventSafe=fn=>async(...args)=>{try{await fn(...args)}catch(e){notify(e.message)}};
const app={table:'sources',q:'',kind:'',source_id:'',tag:'',creator:'',sort:'date',offset:0,limit:40};
const cases=()=>app.table==='cases';
const views={sources:'个人视频库',cases:'直播案例库'};
let cat,layout=localStorage.getItem('layout')||'list',seq=0,viewSeq=0;
function clearFilters(){
  Object.assign(app,{q:'',kind:'',source_id:'',creator:'',tag:'',offset:0});
  $('search').value='';
}
async function browse(table,filters={}){
  if($('drawer').open)$('drawer').close();
  document.body.classList.remove('menu');
  clearFilters();
  app.table=table;
  Object.assign(app,filters);
  await refresh();
}
function paintNav(){
  const name=views[app.table];
  $('nav').innerHTML=Object.keys(views).map(k=>`<button class="${app.table===k?'sel':''}" data-nav="${k}">${icon(k==='sources'?'camera':'cases')}${views[k]}<span>${cat[k]}</span></button>`).join('');
  $('tags').innerHTML=cat.tags[app.table].map(t=>`<button data-tag="${esc(t.name)}" class="${app.tag===t.name?'sel':''}"><i class="dot" style="${color(t.name)}"></i><b>${esc(t.name)}</b><span>${t.n}</span></button>`).join('')||'<small>暂时没有标签</small>';
  document.title=name+' · 拾录';
  $('crumb').innerHTML=`我的资料库 ${icon('right')}<strong>${name}</strong>`;
  $('title').textContent=name;
  $('search').placeholder=cases()?'搜索案例、问题、背景或建议':'搜索标题、作者、笔记或转写稿';
  $('add').innerHTML=icon('plus')+(cases()?'新建案例':'导入资料');
  const filter=(k,ic,arr,label)=>`<label>${icon(ic)}<select data-filter="${k}" aria-label="${label}">${options(arr,app[k])}</select>${icon('down')}</label>`;
  const tabs=cases()?[['','全部案例',cat.cases],['待核对','待核对',cat.tags.cases.find(t=>t.name==='待核对')?.n||0]]:
      [['','全部',cat.sources],['video','视频',cat.sources-cat.lives.length],['live','直播回放',cat.lives.length]];
  $('tabs').innerHTML=tabs.map(([v,t,n])=>`<button data-tab="${v}" class="${(cases()?(app.tag==='待核对'?'待核对':''):app.kind)===v?'sel':''}">${t}<span>${n}</span></button>`).join('');
  $('tools').innerHTML=(cases()?filter('source_id','filter',[['','全部场次'],...cat.lives.map(x=>[x.id,x.title])],'按直播筛选'):filter('creator','filter',[['','全部作者'],...cat.creators.map(x=>[x,x])],'按作者筛选'))+
    filter('sort','sort',[['date','最近录制'],['new','最新添加'],['old','最早添加'],['title','按标题']],'排序')+
    `<div class="switch">${['list','grid'].map(v=>`<button title="${v==='list'?'表格视图':'卡片视图'}" data-layout="${v}" class="${v===layout?'sel':''}">${icon(v)}</button>`).join('')}</div>`;
  $('active').innerHTML=app.tag?`<button class="tag" style="${color(app.tag)}" data-tag="${esc(app.tag)}">${esc(app.tag)} ${icon('close')}</button>`:'';
}
function type(r){
  return r.kind==='live'?`<span class="type live">${icon('live')}直播${r.case_count?' · '+r.case_count:''}</span>`:`<span class="type">${icon('camera')}视频</span>`;
}
function renderRow(r){
  const title=mark(r.title,app.q);
  const preview=mark(r.preview||(!cases()&&r.media?'等待转录':r.source_title||r.url||'暂无笔记'),app.q);
  const who=esc(r.creator||'未署名'),date=esc(r.date||'日期未填');
  const attrs=`data-id="${r.id}" tabindex="0" aria-label="${esc(r.title)}"`;
  if(layout==='grid')return `<article class="card" ${attrs}>
    ${cases()?`<div class="metadata"><span class="ellipsis">${esc(r.source_title)}</span><small>${range(r)}</small></div>`:cover(r)}
    <div class="title">${title}</div><p>${preview}</p>${tags(r.tags)}
    <div class="metadata"><span class="ellipsis">${who}</span>${cases()?'':type(r)}<span class="stamp">${date}</span></div></article>`;
  return `<tr ${attrs}><td><div class="row">${cases()?'<div class="caseicon">'+icon('file')+'</div>':cover(r)}
    <div class="grow"><div class="title ellipsis">${title}</div><span class="one">${preview}</span></div></div></td>
    <td class="minor">${cases()?`<span class="ellipsis">${esc(r.source_title)}</span><small>${range(r)}</small>`:`<span class="ellipsis">${who}</span>`}</td>
    ${cases()?'':`<td class="optional">${type(r)}</td>`}
    <td class="minor">${tags(r.tags,2)}</td><td class="stamp stampcol">${date}</td><td>${icon('right')}</td></tr>`;
}
async function refresh(reload=false){
  const id=++seq;
  if(reload||!cat){
    const result=await api('catalog');
    if(seq!==id)return;
    cat=result;
  }
  paintNav();
  const data=await api(app.table+'?'+new URLSearchParams(app));
  if(seq!==id)return;
  if(!data.items.length&&app.offset>0){app.offset=0;return refresh()}
  $('count').textContent=data.total+' 条';
  const header=`<thead><tr><th>${cases()?'案例与问题':'标题与摘要'}</th><th class="minor" style="width:${cases()?22:13}%">${cases()?'关联直播':'作者'}</th>
  ${cases()?'':'<th class="optional" style="width:12%">类型</th>'}<th class="minor" style="width:${cases()?19:17}%">标签</th><th class="stampcol" style="width:112px">录制日期</th><th></th></tr></thead>`;
  const rows=data.items.map(renderRow).join('');
  if(data.total)$('results').innerHTML=layout==='list'?`<div class="frame"><table>${header}<tbody>${rows}</tbody></table></div>`:`<div class="grid">${rows}</div>`;
  else{
    const filtered=cat[app.table]>0;
    $('results').innerHTML=`<section class="empty">${cover({id:1})}<h2>${filtered?'没有匹配的记录':cases()?'整理第一条连麦案例':'收藏第一份视频资料'}</h2>
      <p>${filtered?'换个关键词，或清除当前筛选。':cases()?'从直播转写中选取片段，记录问题、背景和建议。':'可导入视频、音频或已有的转写稿，也可直接粘贴文字。'}</p>
      <button class="border green" data-do="${filtered?'reset':'add'}">${filtered?'清除筛选':cases()?'新建案例':'导入资料'}</button></section>`;
  }
  $('pager').innerHTML=data.total>app.limit?`<span>${app.offset+1}–${app.offset+data.items.length} / ${data.total}</span><button data-step="-1" ${app.offset?'':'disabled'}>上一页</button><button data-step="1" ${app.offset+app.limit>=data.total?'disabled':''}>下一页</button>`:'';
}

let current=null, chosen=null, proposals=[], jobTimer;
const btn=(action,text,ic='',cls='border')=>`<button type="button" data-do="${action}" class="${cls}">${ic?icon(ic):''}${text}</button>`;
const closeBtn=`<button type="button" class="icon" data-do="close" title="关闭">${icon('close')}</button>`;
function textBlock(label,value){
  return value?`<h3>${label}</h3><p>${esc(value)}</p>`:'';
}
function sourceLine(r){
  return `<button class="linkline" data-source="${r.source_id}" data-point="${r.start_ms??''}">${icon('live')}<span class="ellipsis">${esc(r.source_title)}</span><small>${range(r)}</small>${icon('right')}</button>`;
}
async function show(table,id,point=null,linkCase=null){
  clearTimeout(jobTimer);
  const version=++viewSeq;
  let r=await api(table+'/'+id);
  if(version!==viewSeq)return;
  current={table,r,linkCase};chosen=null;
  const isCase=table==='cases';
  const live=r.kind==='live';
  const subtitle=isCase?'案例详情':live?'直播原档':'视频详情';
  const top=`<div class="top">${icon(isCase?'file':live?'live':'camera')}<b>${subtitle}</b><span class="spacer"></span>
    ${btn('edit','编辑','edit','border')}${closeBtn}</div>`;
  const srcLink=r.url?`<a target="_blank" rel="noopener noreferrer" href="${esc(r.url)}">打开来源 ${icon('link')}</a>`:'';
  const meta=`<h2>${esc(r.title)}</h2><div class="metadata">${esc(r.creator||'未署名')}<span>·</span>${esc(r.date||'日期未填')} ${srcLink}</div>${tags(r.tags)}`;
  let body;
  if(isCase){
    const review=`<div class="actions">${btn('locate','从原稿选段','cut')}${r.tags.includes('待核对')?btn('review','标记已核对','','border green'):''}</div>`;
    body=sourceLine(r)+review+textBlock('咨询问题',r.question)+textBlock('背景',r.background)+textBlock('建议与依据',r.advice)+
      textBlock('我的笔记',r.note)+(r.start_ms!=null?`<h3>原话摘录</h3><div class="quote">${esc(r.quote||'该时段没有对应的转写，点击上方直播原档核对。')}</div>`:'');
  }else{
    const player=/\.(mp3|wav|m4a|flac|aac|opus|ogg|oga|amr|wma)$/i.test(r.media)?'audio':'video';
    const media=r.media?`<div class="player"><${player} id="player" controls preload="metadata" src="/api/sources/${r.id}/media"></${player}></div>
      <p id="playback-error" class="hint" hidden>浏览器无法播放此格式。可使用下方媒体链接在本地播放器打开。</p>
      <div class="actions"><a href="/api/sources/${r.id}/media" class="border" download="${esc(r.title+r.media.slice(r.media.lastIndexOf('.')))}">${icon('download')}媒体副本</a>
      ${!r.transcript?btn('transcribe','本地转录','play'):''}<small id="job"></small></div>`:'';
    const links=live?`<div class="actions"><h3>关联案例 · ${r.cases.length}</h3>
       ${r.segments.length?btn('suggest','识别分段','cut'):''}${btn('case','新建案例','plus')}</div>
       <div id="suggestions"></div>
       ${r.cases.map(c=>`<button class="linkline" data-case="${c.id}">${icon('file')}<span class="ellipsis">${esc(c.title)}</span><small>${range(c)}</small>${icon('right')}</button>`).join('')}`:'';
    const transcript=r.segments.length?`<div class="actions"><h3>转写稿 · ${r.segments.length} 段</h3>${btn('copy','复制全文','','border')}</div>
      <input id="find" type="search" aria-label="在转写稿中查找" placeholder="在这份转写稿中查找" value="${esc(app.q&&r.segments.some(s=>s.text.toLowerCase().includes(app.q.toLowerCase()))?app.q:'')}">
      ${live?'<div id="selection" class="actions"><small>点选首尾两段即可建立案例。</small></div>':''}<div class="segments" id="segments"></div>`:
      `<div class="actions">${btn('edit','添加转写稿','plus')}</div>`;
    const picking=linkCase?`<div class="hint">正在给「${esc(linkCase.title)}」标注原文。点选起止段落后，可在编辑框里核实时间。<button data-case="${linkCase.id}" class="green">返回案例</button></div>`:'';
    body=media+picking+(linkCase?'':textBlock('我的笔记',r.note)+links)+transcript;
  }
  const dialog=$('drawer');
  place(dialog,top+'<div class="content">'+meta+body+'</div>');
  if(!dialog.open)dialog.showModal();
  dialog.scrollTop=0;
  if($('player')){
    $('player').onerror=()=>$('playback-error').hidden=false;
    if(!r.transcript)poll(r.id,version);
  }
  if($('find')){
    $('find').oninput=renderText;
    if(point!=null||linkCase)$('find').value='';
    renderText();
  }
  if(point!=null){
    seek(point);
    const idx=r.segments.findIndex(s=>s.start_ms!=null&&((s.end_ms??s.start_ms+1)>point||s.start_ms>=point));
    if(idx>=0){
      const item=$('seg'+idx);
      item.classList.add('chosen');
      item.scrollIntoView({block:'center'});
    }else if(!$('player'))notify('尚未找到这个时段的原文');
  }
}
function place(el,html){
  if(el.contains($('notice')))document.body.append($('notice'));
  el.innerHTML=html;
}
function seek(ms){
  const p=$('player');
  if(!p)return;
  const go=()=>{p.currentTime=ms/1000;p.play().catch(()=>{})};
  if(p.readyState)go();else p.addEventListener('loadedmetadata',go,{once:true});
}
function renderText(){
  const r=current.r,word=$('find').value.trim();
  const content=r.segments.map((s,i)=>{
    if(word&&!s.text.toLowerCase().includes(word.toLowerCase()))return '';
    const t=duration(s.start_ms);
    const stamp=t?(r.media?`<button class="time" data-seek="${s.start_ms}">${t}</button>`:`<small class="time">${t}</small>`):'';
    return `<div class="textline ${chosen===i?'chosen':''}" id="seg${i}">${stamp}<span>${mark(s.text,word)}</span>
      ${r.kind==='live'?`<button class="pick" data-pick="${i}">${chosen===null?'选段':chosen===i?'单段':'到此'}</button>`:''}</div>`;
  }).join('');
  $('segments').innerHTML=content||'<p class="muted">本稿没有匹配的段落</p>';
  if($('selection'))$('selection').innerHTML=chosen==null?'<small>点选首尾两段，指定案例的原文范围。</small>':
    `<small>已选第 ${chosen+1} 段，再点一次只取本段。</small>${btn('cancel-pick','取消选段','','green')}`;
}
async function poll(id,v){
  clearTimeout(jobTimer);
  if(v!==viewSeq||!$('drawer').open||!$('job'))return;
  try{
    const j=await api('sources/'+id+'/transcribe');
    if(v!==viewSeq||!$('job'))return;
    const b=$('drawer').querySelector('[data-do="transcribe"]');
    if(j.status==='done'){await refresh(true);await show('sources',id);return}
    b.disabled=j.status==='running';
    $('job').textContent=j.status==='running'?'正在转录 '+j.progress+'%':j.error||(!cat.whisper?'未安装转录组件，可导入字幕。':'');
    if(j.status==='running')jobTimer=setTimeout(()=>poll(id,v),1300);
  }catch(e){notify(e.message)}
}
function input(label,key,val='',attrs='',cls=''){
  return `<label class="${cls}">${label}<input name="${key}" ${attrs} value="${esc(val)}"></label>`;
}
function area(label,key,val='',rows=3,hint=''){
  return `<label class="wide">${label}<textarea name="${key}" rows="${rows}" placeholder="${hint}">${esc(val)}</textarea></label>`;
}
let editing,upload=null,documentRead=null;
function edit(table,record={},nextCase=false){
  if(table==='cases'&&!cat.lives.length){
    edit('sources',{kind:'live'},true);
    return;
  }
  const isCase=table==='cases',exists=!!record.id;
  editing={table,record,nextCase};upload=null;documentRead=null;
  const caption=exists?(isCase?'编辑案例':'编辑资料'):(isCase?'新建案例':nextCase?'先导入一场直播':'导入资料');
  const title=input(isCase?'案例标题':'资料标题','title',record.title,'required maxlength="300" placeholder="填写便于搜索的标题"','wide');
  let fields='';
  if(isCase){
    fields=`<label class="wide">关联直播<select name="source_id" required>${options([['','请选择一场直播'],...cat.lives.map(r=>[r.id,r.title])],record.source_id||app.source_id)}</select></label>`+
      title+input('开始时间 <small>可选</small>','start',duration(record.start_ms,true),'placeholder="00:00"')+
      input('结束时间 <small>可选</small>','end',duration(record.end_ms,true),'placeholder="分:秒 或 时:分:秒"')+
      area('咨询问题','question',record.question,2)+area('背景','background',record.background,3)+area('建议与依据','advice',record.advice,3);
  }else{
    fields=`<label class="wide drop" id="drop" tabindex="0">${icon('upload')} 选择文件或拖到这里
       <small id="filename">视频或音频，可同时附一份 TXT、SRT、VTT、MD 或 DOCX</small>
       <input type="file" id="files" multiple accept="audio/*,video/*,.txt,.md,.docx,.srt,.vtt,.mkv,.flv"></label>
       <label>资料类型<select name="kind">${options(nextCase?[['live','直播回放']]:[['video','普通视频'],['live','直播回放']],record.kind||app.kind)}</select></label>`+
       input('录制日期','date',record.date??'','type="date"')+title+input('作者 / 主播','creator',record.creator,'maxlength="180"')+
       input('来源链接 <small>仅作引用</small>','url',record.url,'type="url" placeholder="https://"')+
       area('转写稿','transcript',record.transcript,5,'可直接粘贴正文或带时间戳的转写稿');
  }
  fields+=input('标签 <small>用逗号分隔</small>','tags',(record.tags||[]).join('，'),'placeholder="例如  求职，转行"','wide')+
     area('我的笔记','note',record.note,2);
  const modal=$('editor');
  place(modal,`<form id="record"><div class="top"><b>${caption}</b><span class="spacer"></span>${closeBtn}</div>
    <div class="fields">${fields}</div>
    <div class="foot"><div id="error" role="alert" class="err"></div>${exists?btn('remove','删除记录','','danger'):''}<span class="spacer"></span>${btn('close','取消','','border')}
    <button type="submit" class="primary" id="save">${nextCase?'保存并新建案例':'保存'}</button></div></form>`);
  if(!modal.open)modal.showModal();
  modal.scrollTop=0;
  const form=$('record');
  form.onsubmit=save;
  if(!isCase){
    const drop=$('drop');
    drop.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('files').click()}};
    drop.ondragover=e=>{e.preventDefault();drop.classList.add('hover')};
    drop.ondragleave=()=>drop.classList.remove('hover');
    drop.ondrop=e=>{e.preventDefault();drop.classList.remove('hover');loadFiles(e.dataTransfer.files)};
    $('files').onchange=e=>loadFiles(e.target.files);
  }
}
const ext=file=>file.name.slice(file.name.lastIndexOf('.')).toLowerCase();
async function loadFiles(files){
  if(!files.length)return;
  const form=$('record'),state=editing;
  const doc=[...files].filter(f=>['.txt','.srt','.vtt','.md','.docx'].includes(ext(f)));
  const media=[...files].filter(f=>!doc.includes(f));
  const err=$('error');
  err.textContent='';
  if(doc.length>1||media.length>1){err.textContent='每次可导入一份媒体及其对应的转写稿';return}
  if(media[0]?.size>8*1024**3||doc[0]?.size>16*1024**2){err.textContent='媒体上限 8 GiB，文档上限 16 MiB';return}
  if(media.length&&editing.record.media&&!confirm('替换这条记录关联的媒体？已有媒体文件会保留。'))return;
  if(doc.length&&form.elements.transcript.value.trim()&&!confirm('用新文档替换编辑框中的转写稿？'))return;
  $('save').disabled=true;
  try{
    if(doc.length){
      const result=await api('document?ext='+ext(doc[0]),'POST',doc[0]);
      if(state!==editing)return;
      if(!result.text.trim())throw Error('文档为空，请选择其他文件');
      form.elements.transcript.value=result.text;
      documentRead=doc[0];
    }
    if(media[0])upload=media[0];
    if(!form.elements.title.value)form.elements.title.value=(upload||documentRead).name.replace(/\.[^.]+$/,'');
    $('filename').textContent=[upload,documentRead].filter(Boolean).map(f=>f.name).join('  ·  ');
  }catch(e){err.textContent=e.message}finally{if(state===editing)$('save').disabled=false}
}
async function save(e){
  e.preventDefault();
  const {table,record,nextCase}=editing;
  const item=Object.fromEntries(new FormData(e.target));
  if(record.id)item.revision=record.revision;
  item.tags=item.tags.split(/[,，、\n]/).map(s=>s.trim()).filter(Boolean);
  const button=$('save'),error=$('error'),label=button.textContent;
  error.textContent='';button.disabled=true;button.textContent='正在保存…';
  try{
    if(table==='cases'){
      item.source_id=Number(item.source_id);
      item.start_ms=timeValue(item.start);item.end_ms=timeValue(item.end);
      delete item.start;delete item.end;
    }else if(upload){
      button.textContent='正在复制媒体…';
      item.media=(await api('media?ext='+encodeURIComponent(ext(upload)),'POST',upload)).media;
    }
    const result=await api(table+(record.id?'/'+record.id:''),record.id?'PUT':'POST',item);
    $('editor').close();
    if(!record.id&&!nextCase){
      app.table=table;clearFilters();app.sort='new';
    }
    await refresh(true);
    if(nextCase){edit('cases',{source_id:result.id});return}
    await show(table,result.id);
    notify('已保存到本地数据库');
  }catch(e){error.textContent=e.message}finally{button.disabled=false;button.textContent=label}
}

function pick(i){
  if(chosen==null){chosen=i;renderText();return}
  const r=current.r;
  const seg=r.segments.slice(Math.min(chosen,i),Math.max(chosen,i)+1);
  const a=seg[0].start_ms,b=seg.at(-1).end_ms;
  const text=seg.map(s=>s.text).join('\n');
  chosen=null;renderText();
  const base=current.linkCase||{source_id:r.id,title:seg[0].text.slice(0,52),tags:['待核对']};
  let note=base.note||'';
  if(a==null||b==null||b<=a)note+=(note?'\n':'')+'原文片段\n'+text;
  else note=note.replace('未定位时间，请对照转写核实','请对照转写核实');
  edit('cases',{...base,start_ms:a,end_ms:a!=null&&b>a?b:null,note});
}
async function action(name,el){
  if(name==='add'){edit(app.table);return}
  if(name==='close'){el.closest('dialog').close();return}
  if(name==='reset'){clearFilters();await refresh();return}
  if(name==='remove'){
    const {table,record}=editing;
    if(!confirm('确认从本地库删除这条记录？此操作无法撤销，磁盘上的媒体文件会保留。'))return;
    try{
      await api(table+'/'+record.id,'DELETE',{revision:record.revision});
      $('editor').close();$('drawer').close();clearFilters();await refresh(true);notify('记录已删除');
    }catch(e){$('error').textContent=e.message}
    return;
  }
  const {table,r}=current;
  if(name==='locate'){
    const s=await api('sources/'+r.source_id);
    if(!s.segments.length){notify('请先在关联的直播原档中添加转写稿');return}
    return show('sources',r.source_id,r.start_ms,r);
  }
  if(name==='review'){
    if(!confirm('已核对案例内容和来源？确认后将移除“待核对”标签。'))return;
    await api('cases/'+r.id,'PUT',{revision:r.revision,tags:r.tags.filter(t=>t!=='待核对')});
    await refresh(true);await show('cases',r.id);return;
  }
  if(name==='edit')edit(table,r);
  if(name==='case')edit('cases',{source_id:r.id});
  if(name==='cancel-pick'){chosen=null;renderText()}
  if(name==='copy'){await navigator.clipboard.writeText(r.transcript);notify('转写稿已复制')}
  if(name==='transcribe'){
    if(!cat.whisper){notify('请先安装 requirements.txt 中的转录组件，或导入字幕。');return}
    if(!confirm('在本机转录这份媒体？首次使用可能需要联网下载模型，媒体不会上传。转录期间请保持程序运行。'))return;
    await api('sources/'+r.id+'/transcribe','POST');
    if(current.r===r)await poll(r.id,viewSeq);
  }
  if(name==='suggest'){
    const result=await api('sources/'+r.id+'/suggestions');
    if(current.r!==r)return;
    proposals=result;
    $('suggestions').innerHTML=`<div class="hint">${proposals.length?'根据连麦换人提示找到 '+proposals.length+' 段候选。点击后可修改，保存后才会入库。':'未发现新的明确分界。可在转写稿中点选首尾段落。'}</div>`+
      proposals.map((c,i)=>`<button class="linkline" data-suggestion="${i}"><span class="ellipsis">${esc(c.title)}</span><small>${range(c)}</small>${icon('plus')}</button>`).join('');
  }
}
document.addEventListener('click',eventSafe(async e=>{
  const el=e.target.closest('button,[data-id]');
  if(!el)return;
  const d=el.dataset;
  if($('editor').open&&$('save')?.disabled)return;
  if('nav' in d)return browse(d.nav);
  if('tag' in d){
    if($('drawer').open&&el.closest('#drawer'))return browse(current.table,{tag:d.tag});
    app.tag=app.tag===d.tag?'':d.tag;
    document.body.classList.remove('menu');
  }else if('tab' in d){
    if(cases())app.tag=d.tab;else app.kind=d.tab;
  }else if('step' in d){
    app.offset+=Number(d.step)*app.limit;await refresh();window.scrollTo(0,0);return;
  }else if('layout' in d){
    layout=d.layout;localStorage.setItem('layout',layout);await refresh();return;
  }else if('id' in d)return show(app.table,d.id);
  else if('case' in d)return show('cases',d.case);
  else if('source' in d)return show('sources',d.source,d.point===''?null:Number(d.point));
  else if('seek' in d)return seek(Number(d.seek));
  else if('pick' in d)return pick(Number(d.pick));
  else if('suggestion' in d)return edit('cases',{...proposals[d.suggestion],source_id:current.r.id,tags:['待核对']});
  else if('do' in d)return action(d.do,el);
  else return;
  app.offset=0;await refresh();
}));
document.addEventListener('change',eventSafe(async e=>{
  const key=e.target.dataset.filter;
  if(!key)return;
  app[key]=e.target.value;app.offset=0;await refresh();
}));
let wait;
$('search').oninput=()=>{
  clearTimeout(wait);app.q=$('search').value.trim();app.offset=0;
  wait=setTimeout(eventSafe(()=>refresh()),150);
};
document.addEventListener('keydown',e=>{
  if(e.key==='Enter'&&e.target.matches('[data-id]')){e.preventDefault();e.target.click()}
  if(e.key==='/'&&!$('editor').open&&!$('drawer').open&&document.activeElement!==$('search')){
    e.preventDefault();$('search').focus();
  }
  if(e.key==='Escape')document.body.classList.remove('menu');
});
$('drawer').onclose=()=>{if(!$('drawer').open){++viewSeq;clearTimeout(jobTimer);place($('drawer'),'')}};
$('drawer').addEventListener('click',e=>{if(e.target===$('drawer')&&e.clientX<$('drawer').getBoundingClientRect().left)$('drawer').close()});
$('editor').oncancel=e=>{if($('save').disabled)e.preventDefault()};
$('menu').innerHTML=icon('menu');$('menu').onclick=()=>document.body.classList.toggle('menu');
$('shade').onclick=()=>document.body.classList.remove('menu');
$('magnifier').innerHTML=icon('search');
$('add').dataset.do='add';
$('backup').insertAdjacentHTML('afterbegin',icon('download'));
$('backup').onclick=()=>notify('已请求数据库快照，媒体文件需另行备份');
refresh(true).catch(e=>{$('results').textContent='载入失败，请确认本地服务已启动后刷新。'+e.message});
