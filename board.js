'use strict'
const $=s=>document.querySelector(s), modal=$('#modal'), token=$('meta[name=session]').content
let cid='',a,r,docs=[],list=[],page=0,search='',mode='本案',asof=0,stamp=0,doing=false
const esc=x=>String(x??'').replace(/[&<>"']/g,m=>'&#'+m.charCodeAt(0)+';')
const when=s=>s?new Date(s*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}):'准备中'
const btn=(t,act,id='',c='link')=>'<button type="button" class="'+c+'" data-act="'+act+'" data-id="'+esc(id)+'">'+t+'</button>'
const badge=(t,c='')=>'<span class="badge '+c+'">'+esc(t)+'</span>'
const empty=t=>'<div class="empty">'+esc(t)+'</div>'
const pair=(x,y)=>'<div class="between">'+x+y+'</div>'
const card=(t,b,h='')=>'<section>'+pair('<h2>'+t+'</h2>',h)+b+'</section>'
const pre=t=>'<div class="pre">'+esc(t)+'</div>'
const nav=['项目概览','材料检索','任务记录','待决事项','项目记忆','经验沉淀','项目设置']
const paths=['M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z','M3 5h7l2 3h9v12H3z','M5 3h14v18H5z M9 8h6M9 12h6M9 16h3','M4 4h16v16H4z M8 12l3 3 6-6','M12 6Q7 3 2 5v15q5-2 10 1 5-3 10-1V5Q17 3 12 6v15','M12 2l3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1z','M4 6h8m4 0h4M4 12h3m4 0h9M4 18h10m4 0h2M12 4h4v4h-4zM7 10h4v4H7zM14 16h4v4h-4z']
async function api(k,data={}){
 const res=await fetch('/'+k,{method:'POST',headers:{'X-Lex-Key':token,'Content-Type':'application/json'},body:JSON.stringify({cid,...data})})
 const j=await res.json();if(!res.ok)throw Error(j.error||'请刷新页面重新连接');return j
}
function toast(t){$('#toast').textContent=t;clearTimeout(stamp);stamp=setTimeout(()=>$('#toast').textContent='',3800)}
function error(e){if(modal.open)$('#err').textContent=e.message;else toast(e.message)}
function show(t,html,submit,fn){
 modal.innerHTML=pair('<h2>'+esc(t)+'</h2>',btn('关闭','close'))+'<form>'+html+'<div id="err"></div>'+(submit?'<div class="actions"><button class="primary" type="submit">'+submit+'</button></div>':'')+'</form>'
 if(!modal.open)modal.showModal()
 modal.scrollTop=0
 modal.querySelector('form').onsubmit=async e=>{e.preventDefault();if(!fn||doing)return;doing=true;try{await fn(Object.fromEntries(new FormData(e.target)));modal.close();await refresh()}catch(e){error(e)}finally{doing=false}}
}
const art='<svg viewBox="0 0 230 145" class="art" fill="none" stroke="currentColor">'+Array.from({length:20},(_,i)=>'<path d="M'+(5+i*5)+' 150 Q '+(110+i*3)+' '+(75-i*5)+' 255 '+(111-i*4)+'"/>').join('')+'<circle cx="163" cy="47" r="19" fill="#f9fff1" stroke="none"/></svg>'
function meter(q){
 $('#quota').innerHTML=pair('订阅剩余额度',btn('刷新 ↻','quota','', ''))+['codex','agy'].map((k,i)=>{
 const v=q[k],w=v?.remaining||{},min=Math.min(...Object.values(w),100)
 return '<div style="margin-top:10px">'+pair(i?'反重力 · Gemini 共享':'GPT-6.3 Astra · 极高','<small>'+esc(v?when(v.at):'')+'</small>')+'<div class="meter"><i class="'+(min<15?'low':'')+'" style="width:'+(Object.keys(w).length?min:0)+'%"></i></div><small>'+esc(!v?'正在检查…':v.error||Object.entries(w).sort((a,b)=>a[0]==='5小时'?-1:1).map(([n,x])=>n+' '+x+'%').join('　'))+'</small></div>'
 }).join('')
}
function noteRow(n){
 let pending=n.kind==='待决',learn=n.kind==='经验候选'
 return '<div class="row"><div class="grow">'+badge(n.done?'已处理':n.queue||n.kind,n.done?'grey':pending?'danger':learn?'warn':'')+'　<small style="display:inline">'+when(n.stamp)+'</small><p>'+esc(n.body)+'</p>'+(n.candidates?.length?'<small>新材料线索，须核对原件 · '+esc(n.candidates.join('、'))+'</small>':'')+(n.proof?'<details><summary>核实依据</summary>'+pre(n.proof.path+' · '+n.proof.quote+'\n'+n.proof.answer)+'</details>':'')+(n.answer?'<small>处理意见 · '+esc(n.answer)+'</small>':'')+'</div>'+(!n.done&&(pending||learn||n.kind==='补件')?btn(pending&&n.queue==='律师决策'?'做决定':'核实处理','settle',n.id):'')+'</div>'
}
function fileRow(f){
 let ext=f.path.split('.').pop().toLowerCase().slice(0,4),parts=f.path.split('/')
 return '<div class="row"><span class="ext '+esc(ext)+'">'+esc(ext.toUpperCase())+'</span><div class="grow">'+(f.unread?badge('变动','warn')+' ':'')+esc(parts.pop())+'<small>'+esc([mode==='跨案'?f.name:'',parts.join(' / '),f.kind,(f.size<1048576?Math.ceil(f.size/1024)+' KB':(f.size/1024**2).toFixed(1)+' MB')].filter(Boolean).join(' · '))+'</small>'+(search&&f.snippet?'<p>'+esc(f.snippet)+'</p>':'')+'</div>'+(page===1&&mode!=='跨案'?((f.path.toLowerCase().endsWith('.docx')&&!a.arch)?btn('修订','revise',f.path):'')+btn('整理','move',f.path):'')+'</div>'
}
function task(j){return '<div class="row"><div class="grow"><b>'+esc(j.title)+'</b>　'+badge(j.state,j.state==='未完成'?'danger':j.state==='已完成'?'':'warn')+'<small>'+when(j.stamp)+' · '+esc(j.trace||(j.lead==='codex'?'GPT 主笔':'Gemini 主笔'))+'</small><p>'+esc(j.step.slice(0,120))+'</p></div>'+btn('查看','task',j.id)+'</div>'}
function clientPanel(){
 if(a.arch)return ''
 const h=r.client,others=r.sameClientCases||[]
 const status=h?pre(h.client+' · '+when(h.stamp)+' 核对\n'+h.basis)+'<p>同一客户的其他在办事项 '+others.length+' 个。发起任务时可按需选择相关原件。</p>':'<p>尚未核对。多个事项的客户标识经核对一致后，可按用途选取关联材料。</p>'
 return '<hr><h3>客户归属</h3>'+status+btn(h?'重新核对':'核对客户归属','client')+(h?btn('清除归属','clearClient'):'')
}
function view(){
 const c=$('#content'),memo=r.notes.filter(n=>!['待决','经验候选'].includes(n.kind)),lessons=r.notes.filter(n=>n.kind==='经验候选')
 $('#nav').innerHTML=nav.map((v,i)=>btn('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="'+paths[i]+'"/></svg>'+v+(i===3&&a.waiting?' · '+a.waiting:i===5&&lessons.some(x=>!x.done)?' •':''),'page',i,page===i?'active':'')).join('')
 $('#title').textContent=nav[page]
 $('#date').textContent=new Date().toLocaleDateString('zh-CN',{month:'long',day:'numeric',weekday:'long'})+'　/　'+a.name
 $('#alert').innerHTML=(r.pending.length?'<div class="alert danger">'+pair('<b>本案 '+r.pending.length+' 项待核或待决，交付前核对影响</b>',btn('立即处理 →','page',3))+'<div>'+esc(r.pending[0].body.split('\n')[0])+'</div></div>':'')+(a.fresh?'<div class="alert warn">'+pair('<b>'+a.fresh+' 份材料有变化，交付前需核对</b>',btn('查看变化','changes'))+'</div>':'')+(a.notice?'<div class="alert danger">'+esc(a.notice)+'</div>':'')+(lessons.some(n=>!n.done)&&page!==5?'<div class="alert warn">'+pair('有经验值得沉淀，确认后才跨案使用。',btn('去复盘','page',5))+'</div>':'')
 if(page===0){
 let stats=[['本案材料',a.total,1],['新增或变动',a.fresh,1],['待你决定',r.counts['律师决策'],3],['任务进行中',a.running,2]]
 let hero='<div class="hero">'+art+badge(a.arch?'历史索引':a.notice?'索引异常':a.scan?'本地索引已就绪':'正在建立索引')+'<h2>'+esc(a.name)+'</h2><p>上次扫描 '+when(a.scan)+'　·　'+(a.sync?'同步精简摘要':'记录仅存本机')+'</p></div>'
 let quick=card('交付检查','<div class="row"><div class="grow">'+badge(r.blockers.length?'暂不对外':'待查原件',r.blockers.length?'warn':'')+'<p style="margin:9px 0">'+esc(r.blockers[0]||'请在任务记录中逐版检查并核准。')+'</p></div></div>'+btn('检查本案 →','check'))
 c.innerHTML=hero+'<div class="stats">'+stats.map(([t,v,i])=>btn(t+'<b class="'+(v&&i===3?'hot':'')+'">'+v+'</b>','page',i,'')).join('')+'</div><div class="grid"><div class="stack">'+card('项目动态',memo.slice(0,3).map(noteRow).join('')||empty('记录关键事实和进度，下一次从这里继续。'),btn('＋ 记一笔','note'))+card('本案材料',docs.slice(0,5).map(fileRow).join('')||empty('等待文件进入项目目录'),btn('全部材料 →','page',1))+'</div><div class="stack">'+quick+card('最近任务',r.jobs.slice(0,3).map(task).join('')||empty('可从 Codex、反重力或这里发起审阅。'),btn('查看全部','page',2))+card('经验沉淀',lessons.slice(0,2).map(noteRow).join('')||empty('有新的决策时，定期提醒你提炼可复用的经验。'),btn('查看','page',5))+'</div></div>'
 }else if(page===1){
 c.innerHTML=card('材料检索','<form id="search" class="bar"><select name="mode" aria-label="检索范围">'+['本案','本案变动','跨案'].map(x=>'<option '+(mode===x?'selected':'')+'>'+x+'</option>').join('')+'</select><input name="q" aria-label="关键词" placeholder="文件名或正文关键词" value="'+esc(search)+'"><button class="primary">检索</button></form><small>仅本地检索，最多显示 300 份。图片、扫描件及大文件请核对原件。跨案结果不会自动送审。</small><div id="hits"></div>')
 $('#search').onsubmit=e=>{e.preventDefault();let f=new FormData(e.target);mode=f.get('mode');search=f.get('q');find().catch(error)}
 find().catch(error)
 }else if(page===2)c.innerHTML=card('任务记录',r.jobs.map(task).join('')||empty('发起任务后，可在这里查看工作稿与复核过程。'),btn('重新加载','reload'))
 else if(page===3)c.innerHTML=Object.entries(r.queues).map(([name,items],idx)=>card(name+' · '+items.length,(items.slice(0,3).map(noteRow).join('')||empty('暂无此类事项。'))+(items.length>3?'<details><summary>其余 '+(items.length-3)+' 项</summary>'+items.slice(3).map(noteRow).join('')+'</details>':''),idx===0?btn('＋ 新增待决','pending'):'')).join('<br>')+'<br>'+card('已处理',r.notes.filter(n=>n.kind==='待决'&&n.done).map(noteRow).join('')||empty('尚无记录。'))
 else if(page===4)c.innerHTML=card('项目记忆',memo.map(noteRow).join('')||empty('记录项目事实、进度、补件和你的决策。'),btn('＋ 记一笔','note'))
 else if(page===5)c.innerHTML=card('本案经验候选',lessons.map(noteRow).join('')||empty('可以先记录一条经验，再决定是否用于其他案件。'),btn('＋ 记录经验','learn'))+'<br>'+card('已确认的长期经验',r.prefs.map(x=>pre(x.body)).join('')||empty('尚未确认跨案件使用的经验。'))
 else c.innerHTML=card('项目设置','<h3>'+esc(a.name)+'</h3>'+pre(a.path)+'<p>本机每 45 秒检查已登记的在办项目。历史项目约每 45 分钟检查一次。新增材料不会自动发给模型。</p>'+clientPanel()+'<hr><h3>同步精简摘要</h3><p>仅把事实、进度、决策、补件和待决数量写入 Syncthing 根目录下的「内部工作摘要」，与客户目录分开。完整审阅和索引留在本机。停用后已有摘要仍保留。</p>'+btn(a.sync?'停止同步':'启用本案摘要同步','sync')+'<hr><h3>文书规范</h3><p>新建 Word 保存前自动检查格式，不合格会提示并停止保存。默认 A4 自动横竖排，全文黑色宋体，表格无底纹。主标题二号居中。一、二级标题统一四号加粗，可同选小四。正文小四。各级分标题和正文首行均缩进 2 字符，1.5 倍行距。存量文档审改默认沿用原格式和修订历史，默认署名为「审阅人」。</p><details><summary>写作、演示与数据规范</summary><p>先交代背景，再根据事实和规则分析，标题直接陈述判断，建议写明行动与条件。修改以必要为限。</p><p>PPT 采用 16:9，正文与讲稿分开，保留可编辑图形并逐页复查。Excel 保留公式、数据来源、单位和勾稽关系。需要这些文件时，在 Codex 或反重力会话中指定格式。</p></details><p>文件名只含日期和名称。</p><hr><h3>模型与额度</h3><p>GPT-6.3 Astra 使用极高（xhigh），Gemini Neon 使用 High。构思、顶层设计和视觉设计可由 Opus 5.5 High 参与，确认其额度耗尽后由 Codex 端 GPT 极高接续。设计意见不计入正式双审。法律检索默认由 GPT 查找、Gemini 逐条复核，仅用脱敏问题查法，专业库未响应可直接查公开来源。</p><p>每次调用前重查对应额度。除上述断额接续外，额度为零或未知时暂停相应调用。</p>'+btn('刷新两家额度','quota')+'<p>版本 1.8.0 · 本地运行 · 仅接入官方命令行客户端</p>')
}
async function find(){
 const html=$('#hits');if(!html)return
 html.innerHTML=empty('正在检索…')
 let fs=await api('files',{q:search,across:mode==='跨案'})
 if(mode==='本案变动')fs=fs.filter(f=>f.unread)
 html.innerHTML=fs.map(fileRow).join('')||empty('没有符合条件的材料。')
 if(mode==='本案'&&list.length>1){
 const matches=await api('related',{q:search})
 if(matches.length)html.insertAdjacentHTML('afterbegin','<details><summary>本地发现 '+matches.length+' 个相关项目 · 不自动送审</summary>'+matches.map(v=>pre(v.name+' · '+v.tags.join('、')+' · '+v.count+' 份相关材料')).join('')+'</details>')
 }
}
async function refresh(){
 let data=await api('list');list=data.cases;meter(data.quota)
 a=list.find(x=>x.id===cid)||list[0]
 if(!a){$('#content').innerHTML=card('开始使用',btn('登记第一个项目','add'));return}
 cid=a.id;$('#case').innerHTML=list.map(x=>'<option value="'+x.id+'" '+(x===a?'selected':'')+'>'+esc(x.name)+'</option>').join('')
 r=await api('info');asof=a.scan;docs=page===0?await api('files'):[];view()
}
$('#case').onchange=e=>{cid=e.target.value;page=0;mode='本案';search='';refresh().catch(error)}
const field=(label,k,v='',area=false)=>'<label>'+label+(area?'<textarea required name="'+k+'">'+esc(v)+'</textarea>':'<input required name="'+k+'" value="'+esc(v)+'">')+'</label>'
const check=t=>'<label><input type="checkbox" required> '+t+'</label>'
const dropdown=(label,name,values,selected)=>'<label>'+label+'<select name="'+name+'">'+Object.entries(values).map(([k,v])=>'<option value="'+k+'" '+(selected===k?'selected':'')+'>'+v+'</option>').join('')+'</select></label>'
function docChoice(f,cls,checked){
 return '<label><input type="checkbox" class="'+cls+'" value="'+esc(f.path)+'" data-version="'+esc(f.stamp)+'" '+(checked?'checked ':'')+(!f.stamp||f.stamp==='missing'?'disabled':'')+'> '+esc(f.path)+' <small>'+esc(f.kind)+'</small></label>'
}
async function restoreFiles(current,prior,items,sources){
 // A prior selection always stays tied to its original matter and indexed version.
 const groups=new Map()
 for(const m of prior){
  const id=m.cid||current
  if(!m.path||!m.stamp||m.stamp==='missing')throw Error('原件缺少版本记录，请核对后新建任务')
  if(id!==current){
   const source=sources.find(x=>x.id===id)
   if(!source||!m.purpose||m.caseName!==source.name)throw Error('关联事项或用途有变，请核对客户归属与原件后新建任务')
   if(!groups.has(id))groups.set(id,{purpose:m.purpose,files:[]})
   if(groups.get(id).purpose!==m.purpose)throw Error('同一来源存在不同用途，请核对后新建任务')
  }
  const rows=id===current?items:groups.get(id).files
  if(!rows.some(f=>f.path===m.path)){
   const hits=await (id===current?api('files',{cid:current,q:m.path}):api('sameClientFiles',{cid:current,relatedCid:id,q:m.path}))
   const hit=hits.find(f=>f.cid===id&&f.path===m.path)
   if(hit)rows.push(hit)
  }
  if(!rows.some(f=>f.path===m.path&&f.stamp===m.stamp))throw Error('原件已变更或不可用，请核对版本后新建任务')
 }
 return groups
}
function relatedPanel(info,groups){
 const all=info.sameClientCases||[]
 const sources=[...[...groups.keys()].map(id=>all.find(x=>x.id===id)),...all.filter(x=>!groups.has(x.id))]
 if(groups.size&&!info.client)throw Error('客户归属已变，请核对后新建任务')
 if(!info.client||!sources.length)return '<small>如需同一客户的其他在办材料，请先在各项目设置中核对客户归属。</small>'
 return '<details id="relatedPanel" '+(groups.size?'open':'')+'><summary>同一客户的关联材料 · 可选</summary><small>'+esc(info.client.client)+'。展开来源后可检索，最多显示 300 份。只提交已勾选的原件，按来源填写本次用途。</small>'+sources.map(x=>{
  const g=groups.get(x.id)
  const label=x.name+(sources.filter(y=>y.name===x.name).length>1?' · '+x.id.slice(-6):'')
  return '<details class="relatedCase" data-id="'+esc(x.id)+'" '+(g?'open':'')+'><summary>'+esc(label)+' <small></small></summary>'+
   '<div class="bar"><input type="search" placeholder="文件名或关键词" aria-label="检索关联材料"><button type="button">查找</button></div>'+
   '<div class="pickdocs">'+(g?g.files.map(f=>docChoice(f,'relatedDoc',true)).join(''):'')+'</div>'+
   '<label>本次用途<input class="purpose" maxlength="300" placeholder="例如 核对同一笔回款的分配约定" value="'+esc(g?.purpose)+'"></label></details>'
 }).join('')+'</details>'
}
function setUpRelated(form,current,plan){
 const panels=[...form.querySelectorAll('.relatedCase')]
 for(const panel of panels){
  const box=panel.querySelector('.pickdocs'),q=panel.querySelector('input[type=search]'),button=panel.querySelector('button')
  let loaded=!!box.children.length
  async function findFiles(){
   if(button.disabled||current!==cid)return
   const relatedCid=panel.dataset.id
   button.disabled=true
   try{
    const rows=await api('sameClientFiles',{cid:current,relatedCid,q:q.value.trim()})
    if(!form.isConnected||current!==cid)return
    const keep=[...box.querySelectorAll('.relatedDoc:checked')].map(el=>el.value)
    for(const el of [...box.children])if(!el.querySelector(':checked'))el.remove()
    box.insertAdjacentHTML('beforeend',rows.filter(f=>f.cid===relatedCid&&!keep.includes(f.path)).map(f=>docChoice(f,'relatedDoc',false)).join('')||(!keep.length?empty('未找到材料'):''))
    loaded=true
    $('#err').textContent=''
   }catch(e){if(form.isConnected)error(e)}
   finally{button.disabled=false}
  }
  panel.ontoggle=()=>{if(panel.open&&!loaded)findFiles()}
  button.onclick=findFiles
  q.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();findFiles()}}
  panel.oninput=e=>{if(e.target!==q)plan()}
 }
 return ()=>panels.flatMap(panel=>{
  const selected=[...panel.querySelectorAll('.relatedDoc:checked')]
  const count=selected.length
  panel.querySelector('summary small').textContent=count?'已选 '+count+' 份':''
  return count?[{cid:panel.dataset.id,purpose:panel.querySelector('.purpose').value.trim(),paths:selected.map(x=>x.value),versions:Object.fromEntries(selected.map(x=>[x.value,x.dataset.version]))}]:[]
 })
}
async function compose(seed={}){
 if(a.arch)throw Error('历史资料只供本地检索')
 const current=cid
 const [items,info]=await Promise.all([api('files'),api('info')])
 if(current!==cid)return
 const prior=seed.attachments||[],sources=info.sameClientCases||[]
 const groups=await restoreFiles(current,prior,items,sources)
 if(current!==cid)return
 const choices=items.map(f=>docChoice(f,'doc',prior.some(m=>(!m.cid||m.cid===current)&&m.path===f.path))).join('')
 const ui='<div class="route" id="route" aria-live="polite">正在判断本次分工…</div>'+
 '<div class="twocol">'+dropdown('任务类型','task',{auto:'自动判断',write:'起草或重写',review:'复核已有稿',analyze:'分析研判',polish:'局部润色',fact:'事实官 · 专项',research:'法律检索 · 交叉复核',red:'红队 · 单次挑刺'},seed.task)+
 dropdown('协作方式','mode',{auto:'按材料与任务分流',team:'多角色复核',dual:'双模型互审',solo:'单人处理'},seed.mode)+'</div>'+
 field('任务名称','title',seed.title)+
 '<label>工作要求<textarea name="goal" required placeholder="例如：为我方起草答辩状，重点回应交付时间与违约责任。">'+esc(seed.goal)+'</textarea></label>'+
 '<details><summary>选择本案原件 · 只读</summary><small>勾选后按下方分工送审，一次最多 40 份，单件不超过 64 MiB，总计不超过 96 MiB。若只需文字，可点下方按钮改为摘录，编辑后再提交。</small><input type="search" id="docFilter" placeholder="筛选本案文件" aria-label="筛选本案文件"><div class="pickdocs">'+(choices||empty('本案暂无可选文件'))+'</div><button type="button" id="loadDocs">本案选件改为仅送文字</button></details>'+relatedPanel(info,groups)+'<div id="attached" class="muted" aria-live="polite"></div>'+
 '<label>原文依据<textarea name="source" placeholder="勾选原件后可留空，或补充必要背景。关联原件按来源单独提交。">'+esc(prior.length?seed.extra:seed.source)+'</textarea></label>'+
 '<label>已有稿件 <small style="display:inline">从零起草可留空</small><textarea name="draft" placeholder="仅审稿或局部修改时必填。">'+esc(seed.draft)+'</textarea></label>'+
 '<details><summary>调整分工、份数与检索范围</summary><div class="twocol">'+
 dropdown('执笔或已有稿件的主笔','writer',{auto:'写作 Gemini · 分析 GPT',agy:'Gemini 4 Neon',codex:'GPT-6.3 Astra'},seed.writer)+dropdown('材料类型','material',{auto:'自动识别',bulk:'流水或大部头记录',coupled:'单份强耦合合同'},seed.material)+'</div>'+
 '<label>本次材料份数（手工摘录可补充）<input name="count" type="number" min="0" max="10000" placeholder="按文件标记自动识别" value="'+esc(seed.count||'')+'"></label>'+
 '<label>已决口径<textarea name="decisions" placeholder="仅限本案已确认的事实和决定">'+esc(seed.decisions)+'</textarea></label>'+
 '<label><input type="checkbox" name="legal"> 增加法律检索交叉复核</label>'+
 '<label>脱敏法条或类案检索词（选填）<input name="query" maxlength="250" placeholder="留空不另发公开检索，云端审阅仍需联网"></label><small id="webConsent" hidden>将用上方脱敏词查专业库和公开来源。不要粘贴案情、姓名、金额或原文。</small></details>'+
 '<p class="muted">请确认已获授权。开始后会按所示分工将选定材料交给云端模型，设计任务可经反重力使用 Claude，断额时由 Codex 接续。只向分工中实际参与的模型提交原文，Gemini 案件角色和已列明的 Opus 设计角色可只读选中原件的完整副本。查法不附案卷。图像、印章和扫描件须核原图。</p>'
 const selected=()=>[...form.querySelectorAll('.doc:checked')]
 const payload=d=>{
  const relatedFiles=related(),scope=relatedFiles.length?'本案及同一客户相关事项已授权材料':'仅本案已授权材料'
  const same=seed.reuse&&d.task==='review'&&d.mode==='dual'&&d.draft===seed.draft&&
   d.source.trim()===(prior.length?seed.extra||'':seed.source||'')&&d.decisions.trim()===(seed.decisions||'')&&d.writer===seed.writer&&
   selected().map(el=>el.value).join('\n')===prior.filter(m=>!m.cid).map(m=>m.path).join('\n')&&!relatedFiles.length&&!prior.some(m=>m.cid)
  return {...d,supersedes:seed.parentId||'',originId:same?seed.parentId:'',web:!!d.query?.trim(),legal:!!d.legal,paths:selected().map(el=>el.value),versions:Object.fromEntries(selected().map(el=>[el.value,el.dataset.version])),relatedFiles,scope}
 }
 show('发起任务',ui,'按此分工开始',async d=>{
  if(current!==cid)throw Error('项目已切换，请重新选择材料')
  if(loading)throw Error('正在改为仅送文字，请等预览完成')
  const packet=payload(d)
  if(packet.paths.some(x=>packet.source.includes('【文件：'+x+'】')))throw Error('同一份材料已在原文框，请取消重复勾选或删除摘录')
  if(!ready||JSON.stringify(packet)!==ready)throw Error('分工已更新，请核对后再提交')
  await api('review',packet)
  page=2
 })
 const form=modal.querySelector('form'),fields=form.elements,route=$('#route'),submit=form.querySelector('.primary')
 const related=setUpRelated(form,current,plan)
 let timer,seq=0,ready='',loading=false
 function plan(){
  const turn=++seq
  ready='';submit.disabled=true
  const online=!!fields.query.value.trim()
  $('#webConsent').hidden=!online
  const packet=payload(Object.fromEntries(new FormData(form)))
  clearTimeout(timer)
  const labels=[...packet.paths,...packet.relatedFiles.flatMap((g,i)=>g.paths.map(p=>'关联事项'+(i+1)+'（'+sources.find(x=>x.id===g.cid).name+'）/'+p))]
  $('#attached').textContent=labels.length?'将附 '+labels.length+' 份完整原件 · '+labels.join('、'):'未附原件，仅提交输入的文字'
  if(packet.relatedFiles.some(g=>!g.purpose)){route.textContent='请为所选关联材料填写本次用途';return}
  if([...groups.keys()].some((id,i)=>packet.relatedFiles.some((g,j)=>g.cid===id&&i!==j))){route.textContent='原关联事项的引用顺序有变，请核对原稿后新建任务';return}
  timer=setTimeout(async()=>{
   try{
    if(!form.isConnected||cid!==current)return
    const v=await api('plan',packet)
    if(turn!==seq||!form.isConnected)return
    route.innerHTML=pair(badge(v.level),'<small>'+esc(v.reason)+' · '+v.count+' 份原文</small>')+'<div class="roles">'+esc(v.trace.split(' · ').slice(1).join(' · '))+'</div>'
    ready=JSON.stringify(packet);submit.disabled=loading
   }catch(e){if(turn===seq)route.textContent=e.message}
  },150)
 }
 form.oninput=e=>{
  if(e.target.classList.contains('doc')){plan();return}
  if(e.target.id==='docFilter'||!e.target.name)return
  if(e.target.name==='task'&&['red','research','fact'].includes(fields.task.value)){fields.mode.value='auto';fields.writer.value='auto'}
  plan()
 }
 $('#docFilter').oninput=e=>form.querySelectorAll('.doc').forEach(box=>box.parentElement.hidden=!box.value.toLowerCase().includes(e.target.value.trim().toLowerCase()))
 $('#loadDocs').onclick=async e=>{
  const paths=[...form.querySelectorAll('.doc:checked')].map(x=>x.value)
  const b=e.currentTarget
  try{
   if(!paths.length)throw Error('请先勾选本案材料')
   if(paths.some(x=>fields.source.value.includes('【文件：'+x+'】')))throw Error('勾选中有已载入的文件，请先取消重复项')
   b.disabled=loading=submit.disabled=true
   const versions=Object.fromEntries(selected().map(x=>[x.value,x.dataset.version]))
   form.querySelectorAll('.doc').forEach(x=>x.disabled=true)
   const result=await api('preview',{cid:current,paths,versions})
   if(!form.isConnected||current!==cid)return
   fields.source.value=[fields.source.value,result.source].filter(Boolean).join('\n\n')
   form.querySelectorAll('.doc').forEach(x=>x.checked=false)
   b.closest('details').open=false
   fields.source.dispatchEvent(new Event('input',{bubbles:true}))
   $('#err').textContent='';fields.source.focus()
  }catch(err){
   error(err)
  }finally{
   if(loading&&form.isConnected){
    form.querySelectorAll('.doc').forEach(x=>x.disabled=!x.dataset.version||x.dataset.version==='missing')
    b.disabled=loading=false
    plan()
   }
  }
 }
 plan()
}

function deliveryDetails(x){
 const current=cid, matters=x.impacts||[]
 const label='<small>'+esc(x.title||'')+(x.version?' · '+esc(x.version.slice(0,12)):'')+'</small>'
 const state=label+(x.duplicates?.length?pre('已确认内容相同的副本 · '+x.duplicates.map(v=>v.path).join('、')):'')+(x.blockers.length?'<div class="alert danger">暂不可对外生成</div>'+x.blockers.map(pre).join(''):'<p>无当前阻断项。请在本版任务记录中核准导出。</p>')
 if(!matters.length)return show('交付检查',state)
 const fields=matters.map((m,i)=>{
   const text=m.path||r.notes.find(n=>n.id===m.id)?.body||m.id
   return pre(m.kind+' · '+text)+'<label>不影响本版的理由（尚未核实请留空）<textarea name="m'+i+'"></textarea></label>'
 }).join('')
 return show('逐版核对影响',state+'<p>涉及本版的事项须补核或修订，仅记录确定无影响的事项。原件变化、当前稿件待决与双审缺失仍会阻止交付。</p>'+fields+check('我已逐项核实，填写理由的事项不影响本版。'),'记录核对理由',async d=>{
  if(current!==cid)throw Error('项目已切换')
  const items=matters.map((m,i)=>({token:m.token,reason:d['m'+i].trim()})).filter(v=>v.reason)
  if(!items.length)throw Error('请填写至少一项核对理由')
  await api('impact',{id:x.id,version:x.version,items,confirm:'已核实不影响本版'})
  toast('已记录，请重新检查本版')
 })
}
async function click(act,id){
 if(act==='close')return modal.close()
 if(act==='page'){page=+id;search='';mode='本案';return refresh()}
 if(act==='reload')return refresh()
 if(act==='quota'){await api('quota');toast('正在检查两家额度');return}
 if(act==='scan'){toast('检查文件变化…');await api('scan');await refresh();toast('已刷新本地索引');return}
 if(act==='add')return show('登记项目','<p>登记独立案件文件夹后，自动在本机建立索引。摘要同步默认关闭，经确认后可在项目设置开启。材料正文不自动送审。</p>'+field('项目名称','name')+field('Mac 文件夹完整路径','path')+'<label><input type="checkbox" name="archive"> 只作历史资料检索</label>','登记并索引',async d=>{cid=(await api('register',{...d,archive:!!d.archive})).id;page=0})
 if(act==='client'||act==='clearClient'){
  const current=cid,h=r.client,clear=act==='clearClient'
  const content=clear?pre(h?.client)+'<p>清除本项目的客户归属后，将不能再按此归属选取关联材料。已有记录和原件保留。</p>':
   '<p>请核对委托主体。同一客户的各事项须填写一致的唯一标识，客户名称近似或属于同一集团不能作为合并依据。</p>'+
   '<label>客户唯一标识<input name="client" required maxlength="160" placeholder="经核实的客户编号或统一社会信用代码" value="'+esc(h?.client)+'"></label>'+
   '<label>核对依据<textarea name="basis" required maxlength="500" placeholder="具体依据及所在位置">'+esc(h?.basis)+'</textarea></label>'
  return show(clear?'清除客户归属':'核对客户归属',pre(a.name)+content,clear?'确认清除':'保存归属',async d=>{
   if(current!==cid)throw Error('项目已切换，请重新核对')
   await api('client',clear?{clear:true}:d)
  })
 }
 if(act==='review')return compose()
 if(act==='resume'){
  const current=cid,j=await api('job',{id})
  if(current!==cid||j.state!=='未完成'||!j.history.some(h=>h.result&&h.inputHash))throw Error('任务状态已更新，请刷新')
  return show('接续未完成的任务',pre(j.title)+'<p>保留原任务，核对材料、分工和输入后建立接续任务。只复用已验证的相同步骤。新步骤仍会消耗相应模型的额度。</p>'+pre(j.packet.plan?.trace||'无法核实原分工')+check('确认沿用本次授权和原分工，接续未完成的步骤。'),'确认接续',async ()=>{
    if(current!==cid)throw Error('项目已切换')
    await api('resume',{id})
    page=2
  })
 }
 if(act==='again'){
  const current=cid,j=await api('job',{id,checkMaterials:true})
  if(current!==cid)throw Error('项目已切换，请重新打开任务')
  const reuse=!!j.result.version&&j.result.participation?.some(p=>['write','analysis'].includes(p.role)&&!p.origin&&p.who===j.lead&&p.draftHash===j.result.draftHash)
  return compose({...j.packet,parentId:id,reuse,title:j.title,task:'review',mode:'dual',goal:'只复核事实、依据与实质风险，勿改变既有立场。',writer:j.packet.lead,draft:j.result.draft})
 }
 if(['note','pending','learn'].includes(act))return show('新增记录','<label>类型<select name="kind">'+(act==='pending'?['待决']:act==='learn'?['经验候选']:['事实','进度','补件','决策','待决','经验候选']).map(x=>'<option>'+x+'</option>').join('')+'</select></label>'+field('内容及依据','body','',true),'保存',d=>api('note',d))
 if(act==='settle'){
 let n=r.notes.find(x=>x.id===id)
 let learn=n.kind==='经验候选'
 let prompt=n.body.startsWith('本案有新的决策可复盘')
 return show('处理记录',pre(n.body)+(learn?'<select name="answer">'+(prompt?'':'<option>采纳为长期经验</option>')+'<option>仅留在本案</option><option>不采纳</option></select>':field('你的决定和理由','answer','',true))+(n.kind==='待决'?check('我已核实该事项。修改文稿后还需重新双审。'):''),'确认处理',d=>api('settle',{id,...d}))
 }
 if(act==='changes')return show('材料变动',r.changed.map(x=>pre(x.path+' · '+x.kind)).join('')+check('已核对以上变化。涉及在审稿件的影响须逐版另行判断。'),'标为已核对',()=>api('ack',{asof,paths:r.changed.map(x=>x.path),versions:Object.fromEntries(r.changed.map(x=>[x.path,x.stamp]))}))
 if(act==='check'){
 const x=await api('check',{id:id||undefined})
 return deliveryDetails(x)
 }
 if(act==='task'){
 const j=await api('job',{id}),res=j.result,plan=j.packet.plan
 let detail='<p>'+badge(j.state)+'　'+when(j.stamp)+'</p>'+(plan?'<div class="route">'+esc(plan.trace)+'</div>':'')+pre(j.step)
 const creative=res?.advice||j.history.find(h=>h.advice)?.advice
 const stages=creative?.answers||j.history.filter(h=>h.adviceCheckpoint).at(-1)?.adviceCheckpoint
 if(stages)detail+='<details><summary>设计建议 · '+esc(creative?.state||'已保存阶段结果')+'</summary>'+(creative?.handoff?pre('Opus 额度用尽，已转 Codex 端 GPT 极高'): '')+Object.values(stages).map(s=>'<h3>'+esc(s.stage)+' · '+esc(s.model)+' · '+esc(s.effort)+'</h3>'+pre(s.error||s.opinion?.summary||'')+(s.opened?.length?pre('实际打开 · '+s.opened.join('、')):'')).join('')+'</details>'
 const channels=j.history.filter(h=>h.channels?.length).map(h=>{
  const sources=new Set(h.channels.map(c=>c==='web'?'公开网页':c.startsWith('pkulaw-')?'北大法宝':c.startsWith('wind-')?'Wind':c.startsWith('qcc-')?'企查查':c))
  return h.model+'　'+[...sources].join('、')
 })
 if(channels.length)detail+='<details><summary>本次公开检索记录</summary>'+pre(channels.join('\n'))+'<small>仅说明检索工具已返回。是否取得原文及核对结论，请看具体出处与待核项。</small></details>'
 if(j.packet.attachments?.length){
  const opened=new Set(j.history.flatMap(h=>h.opened||[]))
  detail+='<details open><summary>本次原件与读取范围</summary>'+pre(j.packet.attachments.map(m=>[(m.label||m.path)+' · '+(m.characters===undefined?'待核对':m.characters+' 字符')+' · '+(opened.has(m.label||m.path)?'Gemini 已打开副本':'无 Gemini 打开记录'),...(m.purpose?['来源 · '+m.caseName+'　用途 · '+m.purpose]:[]),...(m.warnings||[])].join('\n')).join('\n'))+'<small>打开记录仅说明客户端曾调用读取工具，逐页范围与图像仍须核实。</small></details>'
 }
 if(j.state==='未完成'){
  if(j.history.some(h=>h.result&&h.inputHash))detail+=btn('核对并接续','resume',id)
  else detail+='<small>没有可核验的复用记录，原任务未自动重发。</small>'
  const partial=j.history.find(h=>h.result?.draft)
  if(partial)detail+='<div class="alert danger">以下为尚未通过复核的内部草稿，暂勿对外。</div>'+pre(partial.result.draft)
 }
 if(j.state==='已完成'){
  if(res.pending.length)detail+='<div class="alert danger">尚有 '+res.pending.length+' 项需核定，暂勿对外。</div>'
  if(res.reviewed!==true||!res.version)detail+='<div class="alert warn">'+esc(res.reviewWarning||'内部工作结果，未取得可验证的本版双审凭据。')+'</div>'
  if(res.version)detail+='<small>稿件版本 · '+esc(res.version.slice(0,12))+'</small>'
  if(res.participation?.length)detail+='<details><summary>实际参与记录</summary>'+pre(res.participation.map(p=>(p.model||p.who)+' · '+p.step+(p.origin?'（沿用同版记录）':p.resumedFrom?'（接续已完成步骤）':'')).join('\n'))+'</details>'
  if(res.contribution)detail+='<details><summary>两端实际核对结果</summary>'+pre(Object.entries(res.contribution).map(([who,v])=>(who==='agy'?'Neon':'GPT')+'　提出 '+v.findings+' 项，其中重大 '+v.major+' 项，列出缺口 '+v.gaps+' 项，反对意见 '+v.disagreements+' 项，法源分歧 '+v.lawDisagreements+' 项，采纳的一般修订 '+v.acceptedEdits+' 处').join('\n'))+'<small>按已返回的结果统计，含本次沿用的步骤。问题数量不代表审阅质量。</small></details>'
  detail+='<p>自动修订 '+res.edits+' 处　·　待核或重大 '+res.pending.length+' 项　·　辩论 '+res.rounds+' 轮</p>'
  detail+=res.pending.map(x=>pre([x.problem,x.impact,x.source,'建议 '+x.replacement,x.debate].filter(Boolean).join('\n'))).join('')
  detail+='<h3>当前工作稿</h3>'+pre(res.draft)
  if(res.anchors?.length||res.keywords?.length)detail+='<details><summary>事实与风险出处 · 缺口反搜</summary>'+pre([...(res.anchors||[]),res.keywords?.length?'反搜词　'+res.keywords.join('、'):''].filter(Boolean).join('\n'))+'</details>'
  detail+='<div class="actions">'+btn('保存内部稿','internal',id)+btn('转入双审','again',id)+(res.reviewed!==true||!res.version?'':btn('对外交付检查','external',id))+'</div>'
 }
 detail+='<details><summary>原始送审范围</summary>'+pre([j.packet.goal,j.packet.source,j.packet.draft,j.packet.decisions,j.packet.query].filter(Boolean).join('\n'))+'</details><details><summary>查看完整审阅过程</summary>'+j.history.map(h=>'<h3>'+esc(h.step)+(h.model?' · '+esc(h.model):'')+(h.effort?' · '+esc(h.effort):'')+'</h3>'+pre(h.result?JSON.stringify(h.result,null,2):JSON.stringify(h.advice||h.quota?.remaining||h.error||h.step,null,2))).join('')+'</details>'
 return show(j.title,detail+btn('更新状态','task',id))
 }
 if(act==='external'||act==='internal'){
 const ext=act==='external',j=await api('job',{id}),x=await api('check',{id})
 if(ext&&(x.blockers.length||!x.version||x.version!==j.result.version))return deliveryDetails(x)
 show(ext?'核准对外副本':'内部副本',pre(j.result.draft)+dropdown('保存格式','format',{docx:'Word 文档（.docx）',md:'Markdown（.md）'},'docx')+'<div id="docPage">'+dropdown('A4 纸张方向','orientation',{auto:'自动选择 · 宽表可单独横排',portrait:'全篇纵向',landscape:'全篇横向'},'auto')+dropdown('一、二级标题统一字号','heading_pt',{'14':'四号（14 磅）','12':'小四（12 磅）'},'14')+'<small>宋体黑字 · 表格无底纹 · 分标题及正文首行缩进 2 字符 · 1.5 倍行距 · 页脚居中页码</small></div><small>此处只生成独立新稿。审改存量文档请到「材料检索」选择原件并点「修订」。</small>'+check(ext?'本人已核准本版，保存至项目成果目录，不自动发送。':'保存带内部提示的副本到项目办理目录。'),'生成副本',async d=>{const x=await api('export',{id,version:j.result.version,format:d.format,orientation:d.orientation,heading_pt:Number(d.heading_pt),mode:ext?'对外材料':'内部材料',confirm:ext?'我已核准本版':''});toast('已保存 '+x.path)})
 const format=modal.querySelector('[name=format]')
 format.onchange=()=>{$('#docPage').hidden=format.value!=='docx'}
 return
 }
 if(act==='sync')return show('项目摘要同步',check(a.sync?'停止后保留现有同步文件。':'同步设备可以看到精简摘要。我已确认共享范围。'),'确认',()=>api('sync',{enabled:!a.sync}))
 if(act==='revise'){
  return show('修订原稿副本',pre(id)+'<p>只在项目办理目录生成修订副本，保留原件、格式和历史。请填写能唯一定位的同一段文字。多处修改可在 Codex 或反重力中提出。</p>'+dropdown('处理方式','op',{replace:'修订文字',delete:'删除文字并留痕',comment:'仅添加批注'},'replace')+field('原文','original','',true)+'<label>替换为（修订时填写）<textarea name="replacement"></textarea></label><label>原生批注（选填）<textarea name="comment"></textarea></label>'+field('署名','author','审阅人')+check('确认仅在本案建立内部副本'),'保存修订副本',async d=>{
   if(d.op==='replace'&&!d.replacement.trim())throw Error('若需删除，请明确选择「删除文字并留痕」')
   if(d.op==='comment'&&!d.comment.trim())throw Error('请填写批注')
   const edit={original:d.original,comment:d.comment.trim()}
   if(d.op!=='comment')edit.replacement=d.op==='delete'?'':d.replacement
   const saved=await api('revise',{path:id,edits:[edit],author:d.author.trim()})
   toast('已保存 '+saved.path)
  })
 }
 if(act==='move')return show('整理材料',pre(id)+field('目标相对路径，使用中文文件夹','new',id)+check('确认移动或重命名，不覆盖同名文件。同步设备也会看到变动。'),'执行整理',d=>api('organize',{old:id,...d}))
}
document.addEventListener('click',e=>{let b=e.target.closest('[data-act]');if(!b)return;e.preventDefault();click(b.dataset.act,b.dataset.id).catch(error)})
refresh().catch(error)
setInterval(async()=>{
 if(modal.open||doing)return
 try{const s=await api('list'),n=s.cases.find(c=>c.id===cid);meter(s.quota)
 if(n&&(n.rev!==a.rev||n.running||n.running!==a.running||n.waiting!==a.waiting||n.fresh!==a.fresh||n.total!==a.total||n.scan&&!a.scan||n.notice!==a.notice)&&!$('#search:focus-within'))await refresh()
 }catch(e){$('#alert').innerHTML='<div class="alert danger">本机连接中断，请刷新页面。当前状态可能已过期。</div>'}
},4500)
