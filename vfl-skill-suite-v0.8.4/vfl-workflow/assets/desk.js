// Keep the original report immutable. The desk stores only explicit user annotations.
const desk=(()=>{
 const items=DATA.problems, source=DATA.original.source||{}, batch=DATA.original.review_summary?.progress;
 const scope=DATA.original.review_scope||batch?.scope;
 const types=new Map(Object.entries({mismatch:'父子不一致',text_anomaly:scope?.level==='light'?'明确错误':'文本异常',conflict:'前后矛盾',historical_remnant:'历史遗留',duplicate:'内容重复'}));
 const kind=p=>types.get(p.raw_type)||p.category;
 const color=k=>({'前后矛盾':'#c94d42','明确错误':'#d18729','父子不一致':'#775bb1','文本异常':'#bd7c29','待用户确认':'#758692','内容重复':'#397ab1'})[k]||'#3c8176';
 const rows=p=>p.record_keys.map(key=>recIndex.get(key)).filter(Boolean);
 const addr=r=>"'"+r.sheet.replaceAll("'","''")+"'!"+r.coordinate;
 const positions=p=>[...new Set(p.sources.map(s=>s.sheet+'!'+s.coordinate))];
 const search=new Map(),counts=new Map(),numbers=new Map();
 let list=[],current,category='',notes={},timer,saveTimer;
 const tag=source.sha256||DATA.original.run_id||'';
 const id='vfl082:'+tag+':'+(scope?.level||'other');
 function signature(p){
   let h=2166136261;
   for(const c of JSON.stringify([kind(p),p.record_keys,p.sources,p.reason,p.status]))h=Math.imul(h^c.charCodeAt(0),16777619);
   return p.id+'-'+(h>>>0);
 }
 const noteKey=new Map(items.map(p=>[p,signature(p)]));
 const note=p=>notes[noteKey.get(p)]||{};
 if(tag)try{const stored=JSON.parse(localStorage.getItem(id)||'{}');if(stored&&typeof stored==='object'&&!Array.isArray(stored))notes=stored}catch{}
 function flash(text){$('d-flash').textContent=text;clearTimeout(timer);timer=setTimeout(()=>$('d-flash').textContent='',2400)}
 function save(){
    clearTimeout(saveTimer);
    if(tag)try{localStorage.setItem(id,JSON.stringify(notes));$('d-store').textContent=excelNav.enabled()?'当前会话已保存，退出前请导出核对记录。':'已保存到当前浏览器 · 可导出备份';return}catch{}
    $('d-store').textContent='仅在当前页保留，请在关闭前导出';
 }
 async function copy(text){
   try{await navigator.clipboard.writeText(text);flash('已复制 '+text.slice(0,50))}
   catch{window.prompt('请复制以下内容',text)}
 }
 function goto(r){
   if(!DATA.sheet_view.sheets.some(s=>s.name===r.sheet)){flash('快照中没有该工作表，可复制地址在原表定位');return}
   excelNav.open(r);
 }
 function chip(r){
    const b=linkButton(refString(r)+' ↗',()=>goto(r),'d-ref');
    if(excelNav.enabled()){b.classList.add('live');b.title='在 Microsoft Excel 中定位';}
    else b.title='定位到报告中的原表快照';return b;
 }
 function textAt(r){
    const c=cellBySheet.get(r.sheet)?.get(r.coordinate);
    return c?.formula?'='+String(c.formula.text??''):String(c?.value??'');
 }
 function pairParts(a,b){
   const token=s=>String(s).match(/0[xX][0-9a-fA-F]+|[0-9]+(?:[.][0-9]+)?|[A-Za-z_]+|[^]/gu)||[];
   const x=token(a),y=token(b);
   // Bounded LCS. Highlight only literal token changes, never infer a right-hand answer.
   if(x.length*y.length>240000||x.length+y.length>5000)return null;
   const d=Array.from({length:x.length+1},()=>new Uint16Array(y.length+1));
   for(let i=x.length-1;i>=0;i--)for(let j=y.length-1;j>=0;j--)
     d[i][j]=x[i]===y[j]?1+d[i+1][j+1]:Math.max(d[i+1][j],d[i][j+1]);
   const parts=[[],[]];let i=0,j=0;
   function push(k,v,diff){let last=parts[k].at(-1);if(last&&last.diff===diff)last.v+=v;else parts[k].push({v,diff})}
   while(i<x.length||j<y.length){
     if(i<x.length&&j<y.length&&x[i]===y[j]){push(0,x[i++],false);push(1,y[j++],false)}
     else if(j===y.length||(i<x.length&&d[i+1][j]>=d[i][j+1]))push(0,x[i++],true);
     else push(1,y[j++],true);
   }
   return parts;
 }
 function evidence(p){
    const out=rows(p).map(r=>{
      const refs=r.source_refs||[], t=r.text_source_refs||[];
      const all=Array.from(new Map([...t,...refs].filter(v=>v.sheet&&v.coordinate).map(v=>[refString(v),v])).values());
      const main=p.category==='重复ID'?refs[0]:t[0]||refs[0];
      return {r,refs:all,main,name:r.raw_id||'无 ID',text:String(r.text??'')};
    });
    const seen=new Set(out.flatMap(x=>x.refs.map(refString)));
    for(const ref of p.sources)if(!seen.has(refString(ref)))out.push({refs:[ref],main:ref,name:refString(ref),text:textAt(ref)});
    return out;
 }
 function card(x,i,parts){
   const r=x.r,el=N('div','d-evidence'),body=N('div','d-body');
   add(el,add(N('div','d-evhead'),N('span','d-letter',i<26?String.fromCharCode(65+i):i+1),N('strong','',x.name)),body);
   const chain=r?.display_parent_chain||[];
   if(chain.length)body.append(N('div','d-meta',chain.map(v=>v.label).join('  /  ')));
   const content=N('div','d-text');
   if(!x.text)content.append(N('span','muted',r||DATA.sheet_view.complete?'（空白）':'（快照未提供原文）'));
   else if(parts)for(const v of parts)content.append(v.diff?N('mark','',v.v):document.createTextNode(v.v));
   else content.textContent=x.text;
   body.append(content);
   const actions=N('div','d-actions');
   if(x.main){
      actions.append(chip(x.main),linkButton('复制地址',()=>copy(addr(x.main))));
      if(excelNav.enabled())actions.append(linkButton('网页对照',()=>excelNav.offline(x.main)));
      if(x.text)actions.append(linkButton('复制原文',()=>copy(x.text)));
   }
   body.append(actions);
   const others=x.refs.filter(t=>!x.main||refString(t)!==refString(x.main));
   if(others.length||chain.length||x.main){
     const detail=add(N('details'),N('summary','','上级规则与所在行'));
     for(const parent of chain){
       const pr=recIndex.get(parent.record_key),line=N('div','d-context');
       line.append(N('b','',parent.label),N('div','',pr?.text||'（无说明）'));
       const ref=pr?.text_source_refs?.[0]||pr?.source_refs?.[0];if(ref)line.append(chip(ref));
       detail.append(line);
     }
     if(x.main){
       const row=x.main.coordinate.match(/\d+$/)?.[0];
       const ctx=N('div','d-context');
       const cells=new Map(others.map(v=>[refString(v),v]));
       if(DATA.sheet_view.complete&&row)for(const col of 'BCDEFG'){
         const t={sheet:x.main.sheet,coordinate:col+row};
         if(textAt(t)||t.coordinate===x.main.coordinate)cells.set(refString(t),t);
       }
       for(const v of cells.values())ctx.append(add(N('div','d-context'),chip(v),document.createTextNode('  '+(textAt(v)||'（无快照值）')),linkButton('复制地址',()=>copy(addr(v)))));
       detail.append(ctx);
     }
     body.append(detail);
   }
   return el;
 }
 const categoryButtons=[];
 function selectCategory(k){
   category=k;$('d-query').value='';$('d-priority').value='';$('d-state').value='';refresh();
 }
 function refresh(prefer){
   const q=$('d-query').value.trim().toLowerCase(),st=$('d-state').value,pr=$('d-priority').value;
   list=items.filter(p=>(!category||kind(p)===category)&&(!pr||p.priority===pr)&&(!st||!!note(p).done===(st==='done'))&&(!q||search.get(p).includes(q)));
   for(const [k,b] of categoryButtons)b.setAttribute('aria-pressed',String(category===k));
   $('d-total').textContent=list.length+' 项';
   $('d-progress').textContent='已核对 '+items.filter(p=>note(p).done).length+' / '+items.length;
   const buttons=list.map(p=>{
     const btn=linkButton('',()=>select(p),'d-item');
     const label=add(N('div','d-label'),badge(p.priority,p.priority.toLowerCase()),N('span','',kind(p)),N('span','no',(note(p).done?'✓ ':'')+'#'+numbers.get(p)));
     const names=rows(p).map(r=>r.raw_id).filter(Boolean);
     const pos=positions(p);
     add(btn,label,N('b','',names.length?names.join('  ↔  '):p.title),N('small','',pos.slice(0,2).join('  ·  ')||p.reason));
     btn.title=p.reason;return btn;
   });
   $('d-items').replaceChildren(...buttons);
   select(list.includes(prefer)?prefer:list[0]);
 }
 function select(p){
   current=p;
   const index=list.indexOf(p),box=$('d-detail'),rail=$('d-items');
   box.replaceChildren();
   [...rail.children].forEach((b,i)=>b.setAttribute('aria-current',String(i===index)));
   if(!p){
     box.append(N('div','d-none',items.length?'没有符合筛选条件的问题':'本次范围内暂无列出的问题，仍请留意覆盖范围与结构待确认项。'),
         linkButton(items.length?'清空筛选':'查看范围',()=>items.length?selectCategory(''):activate('overview')));
     return;
   }
   const sel=rail.children[index],rect=sel.getBoundingClientRect(),area=rail.getBoundingClientRect();
   if(rect.bottom>area.bottom||rect.top<area.top)rail.scrollTop+=rect.top-area.top-14;
   const prev=linkButton('← 上一条',()=>select(list[index-1])),next=linkButton('下一条 →',()=>select(list[index+1]),'solid');
   prev.disabled=!index;next.disabled=index===list.length-1;
   const head=add(N('div','d-head'),add(N('div','d-actions'),badge(p.priority,p.priority.toLowerCase()),N('strong','',kind(p)),N('span','d-meta','#'+numbers.get(p)+' · '+(p.status==='confirmed'?'明确':statusText[p.status]))),
      add(N('div','d-actions'),N('span','d-meta',(index+1)+' / '+list.length),prev,next));
   box.append(head,N('div','d-reason',p.reason));
   const ev=evidence(p),parts=ev.length===2?pairParts(ev[0].text,ev[1].text):null;
   const heads=N('div','d-label');
   heads.append(N('b','','原文对照'),N('span','d-tip',parts?(ev[0].text===ev[1].text?'两段原文相同':'黄色标出文字差异，未判定哪一侧正确'):'共 '+ev.length+' 处证据'));
   const grid=N('div','d-grid');
   ev.forEach((v,i)=>grid.append(card(v,i,parts?.[i])));
   box.append(heads,grid);
   if($('d-xlsx'))$('d-xlsx').title='将定位清单和原 Excel 放入同一文件夹，点击清单 F 列打开原表对应位置。';
   if(!ev.length)box.append(N('p','d-meta','该项没有可用的原文坐标。'));
   box.append(N('p','d-tip',excelNav.enabled()?'点击绿色坐标，在 Excel 原表中选中单元格。网页对照保留评审时的内容。':'点击坐标查看原表快照。Windows 用户如有 Open-VFL.cmd，可双击它启动 Excel 直达。也可将地址粘贴到 Excel 名称框。'));
   const editor=N('div','d-note'),input=N('textarea');
   input.value=note(p).text||'';input.placeholder='添加核对备注或修改建议…';input.setAttribute('aria-label','核对备注');
   input.oninput=()=>{notes[noteKey.get(p)]={...note(p),text:input.value};clearTimeout(saveTimer);saveTimer=setTimeout(save,300)};
   const done=linkButton(note(p).done?'✓ 已核对 · 撤销':'标记已核对',()=>{
      notes[noteKey.get(p)]={...note(p),done:!note(p).done};save();
      refresh($('d-state').value?(list[index+1]||list[index-1]):p);
   },note(p).done?'d-done':'solid');
   add(editor,add(N('div','d-head'),add(N('div','d-actions'),done,linkButton('复制问题与证据',()=>copy([p.reason,...ev.map(v=>(v.main?addr(v.main)+'  ':'')+v.name+'  '+v.text),input.value].join('\n')))),
      linkButton('完整明细 ↗',()=>openProblem(p))),input,N('p','d-tip','核对状态只供个人跟踪，不会改写 Excel 或评审结论。'));
   box.append(editor);
   if(box.getBoundingClientRect().top<40)box.scrollIntoView({block:'start'});
 }
 function init(){
   const sc=scope?.label?scope.label+'评审':'VFL 评审';
   $('d-headline').textContent=items.length?items.length+' 项检视意见':'评审范围';
   $('d-summary').textContent=sc+'  ·  '+(batch?.all_scheduled_reviewed?'计划内已收齐':$('review-state').textContent)
      +(scope?'  ·  关系选入 '+scope.scheduled_pairs+' / '+scope.full_pairs+' 对':'')+'  ·  '+(DATA.original.disagreements?.length?DATA.original.disagreements.length+' 项复评分歧  ·  ':'')+'仅为初步意见';
   if(batch&&(!batch.all_scheduled_reviewed||batch.batches?.blocked||batch.native?.performance?.queue?.isolated)){
     $('d-summary').textContent='有未完成或隔离的评审项，请查看覆盖总览。 '+$('d-summary').textContent;
     $('d-summary').classList.add('d-warn');
   }
   if(!batch?.all_scheduled_reviewed&&DATA.review_status!=='complete_in_declared_scope')$('d-summary').classList.add('d-warn');
   items.forEach((p,i)=>{
      numbers.set(p,i+1);counts.set(kind(p),(counts.get(kind(p))||0)+1);
      search.set(p,[p.reason,p.title,kind(p),'#'+(i+1),...positions(p),...rows(p).flatMap(r=>[r.raw_id,r.text,...(r.display_parent_chain||[]).map(v=>v.label)])].join(' ').toLowerCase());
   });
   for(const [k,n] of [['',items.length],...counts]){
     const b=linkButton('',()=>selectCategory(k),'d-type'),label=N('span'),dot=N('i','d-dot');
     dot.style.background=color(k);
     label.append(dot,document.createTextNode(k||'全部问题'));
     add(b,label,N('strong','',n));$('d-types').append(b);categoryButtons.push([k,b]);
   }
   $('d-query').oninput=() =>refresh(current);$('d-state').onchange=$('d-priority').onchange=() =>refresh(current);
   $('d-reset').onclick=()=>selectCategory('');
   $('d-export').onclick=()=>{
     const a=N('a'),payload={source:source.file_name,scope:scope?.level,sha256:source.sha256,
        items:items.map(p=>({number:numbers.get(p),type:kind(p),reason:p.reason,coordinates:positions(p),done:!!note(p).done,note:note(p).text||''}))};
     const u=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:'application/json'}));
     a.href=u;a.download='VFL-核对记录.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),2000);
   };
   $('back-desk').onclick=()=>activate('desk');
   window.addEventListener('pagehide',()=>{if(saveTimer)save()});
   document.addEventListener('keydown',e=>{
     if(e.target.closest('input,select,textarea,summary')||e.metaKey||e.ctrlKey||e.altKey)return;
     if(state.view==='source'&&e.key==='Escape'){activate('desk');return}
     if(state.view!=='desk'||!current)return;
     const by=({'ArrowLeft':-1,'ArrowRight':1})[e.key];if(by&&list[list.indexOf(current)+by]){e.preventDefault();select(list[list.indexOf(current)+by])}
   });
   refresh();
 }
 function related(sheet){return new Set((current?.sources||[]).filter(r=>r.sheet===sheet).map(r=>r.coordinate))}
 function alternatives(){
    const target=$('d-other');target.replaceChildren();
    if(!current)return;
    const all=evidence(current).map(v=>v.main).filter(Boolean);
    if(all.length>1){
      target.append(N('span','d-meta','对照位置'));
      for(const r of all.slice(0,10))target.append(chip(r));
    }
 }
 return {init,related,alternatives};
})();
