'use strict'
const $=s=>document.querySelector(s), modal=$('#modal'), token=$('meta[name=session]').content
let cid='',a,r,docs=[],list=[],page=0,search='',mode='本案',asof=0,stamp=0,doing=false
const esc=x=>String(x??'').replace(/[&<>"']/g,m=>'&#'+m.charCodeAt(0)+';')
const when=s=>s?new Date(s*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}):'准备中'
const btn=(t,act,id='',c='link')=>'<button class="'+c+'" data-act="'+act+'" data-id="'+esc(id)+'">'+t+'</button>'
const badge=(t,c='')=>'<span class="badge '+c+'">'+esc(t)+'</span>'
const empty=t=>'<div class="empty">'+esc(t)+'</div>'
const pair=(x,y)=>'<div class="between">'+x+y+'</div>'
const card=(t,b,h='')=>'<section>'+pair('<h2>'+t+'</h2>',h)+b+'</section>'
const pre=t=>'<div class="pre">'+esc(t)+'</div>'
const nav=['项目概览','材料检索','双审记录','待决事项','项目记忆','经验沉淀','项目设置']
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
 return '<div style="margin-top:10px">'+pair(i?'Gemini 4 Neon':'GPT-6.3 Astra','<small>'+esc(v?when(v.at).slice(-5):'')+'</small>')+'<div class="meter"><i class="'+(min<15?'low':'')+'" style="width:'+(Object.keys(w).length?min:0)+'%"></i></div><small>'+esc(!v?'正在检查…':v.error||Object.entries(w).sort((a,b)=>a[0]==='5小时'?-1:1).map(([n,x])=>n+' '+x+'%').join('　'))+'</small></div>'
 }).join('')
}
function noteRow(n){
 let pending=n.kind==='待决',learn=n.kind==='经验候选'
 return '<div class="row"><div class="grow">'+badge(n.done?'已处理':n.kind,n.done?'grey':pending?'danger':learn?'warn':'')+'　<small style="display:inline">'+when(n.stamp)+'</small><p>'+esc(n.body)+'</p>'+(n.answer?'<small>处理意见 · '+esc(n.answer)+'</small>':'')+'</div>'+(!n.done&&(pending||learn||n.kind==='补件')?btn(pending?'做决定':'处理','settle',n.id):'')+'</div>'
}
function fileRow(f){
 let ext=f.path.split('.').pop().toLowerCase().slice(0,4),parts=f.path.split('/')
 return '<div class="row"><span class="ext '+esc(ext)+'">'+esc(ext.toUpperCase())+'</span><div class="grow">'+(f.unread?badge('变动','warn')+' ':'')+esc(parts.pop())+'<small>'+esc([mode==='跨案'?f.name:'',parts.join(' / '),f.kind,(f.size<1048576?Math.ceil(f.size/1024)+' KB':(f.size/1024**2).toFixed(1)+' MB')].filter(Boolean).join(' · '))+'</small>'+(search&&f.snippet?'<p>'+esc(f.snippet)+'</p>':'')+'</div>'+(page===1&&mode!=='跨案'?btn('整理','move',f.path):'')+'</div>'
}
function task(j){return '<div class="row"><div class="grow"><b>'+esc(j.title)+'</b>　'+badge(j.state,j.state==='未完成'?'danger':j.state==='已完成'?'':'warn')+'<small>'+when(j.stamp)+' · '+(j.lead==='codex'?'GPT 主笔':'Gemini 主笔')+'</small><p>'+esc(j.step.slice(0,120))+'</p></div>'+btn('查看','task',j.id)+'</div>'}
function view(){
 const c=$('#content'),memo=r.notes.filter(n=>!['待决','经验候选'].includes(n.kind)),lessons=r.notes.filter(n=>n.kind==='经验候选')
 $('#nav').innerHTML=nav.map((v,i)=>btn('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="'+paths[i]+'"/></svg>'+v+(i===3&&a.waiting?' · '+a.waiting:i===5&&lessons.some(x=>!x.done)?' •':''),'page',i,page===i?'active':'')).join('')
 $('#title').textContent=nav[page]
 $('#date').textContent=new Date().toLocaleDateString('zh-CN',{month:'long',day:'numeric',weekday:'long'})+'　/　'+a.name
 $('#alert').innerHTML=(a.waiting?'<div class="alert danger">'+pair('<b>暂停对外 · '+a.waiting+' 项未决</b>',btn('立即处理 →','page',3))+'<div>'+esc(r.pending[0].body.split('\n')[0])+'</div></div>':'')+(a.fresh?'<div class="alert warn">'+pair('<b>'+a.fresh+' 份材料有变化，交付前需核对</b>',btn('查看变化','changes'))+'</div>':'')+(a.notice?'<div class="alert danger">'+esc(a.notice)+'</div>':'')+(lessons.some(n=>!n.done)&&page!==5?'<div class="alert warn">'+pair('有经验值得沉淀，确认后才跨案使用。',btn('去复盘','page',5))+'</div>':'')
 if(page===0){
 let stats=[['本案材料',a.total,1],['新增或变动',a.fresh,1],['待你决定',a.waiting,3],['双审进行中',a.running,2]]
 let hero='<div class="hero">'+art+badge(a.arch?'历史索引':a.notice?'索引异常':a.scan?'本地索引已就绪':'正在建立索引')+'<h2>'+esc(a.name)+'</h2><p>上次扫描 '+when(a.scan)+'　·　'+(a.sync?'同步精简摘要':'记录仅存本机')+'</p></div>'
 let quick=card('交付检查','<div class="row"><div class="grow">'+badge(r.blockers.length?'暂不对外':'待律师核准',r.blockers.length?'warn':'')+'<p style="margin:9px 0">'+esc(a.waiting?'有重大事项或分歧尚未确认。':r.blockers[0]||'仅可生成经核准的最新无待决版本。')+'</p></div></div>'+btn('检查本案 →','check'))
 c.innerHTML=hero+'<div class="stats">'+stats.map(([t,v,i])=>btn(t+'<b class="'+(v&&i===3?'hot':'')+'">'+v+'</b>','page',i,'')).join('')+'</div><div class="grid"><div class="stack">'+card('项目动态',memo.slice(0,3).map(noteRow).join('')||empty('记录关键事实和进度，下一次从这里继续。'),btn('＋ 记一笔','note'))+card('本案材料',docs.slice(0,5).map(fileRow).join('')||empty('等待文件进入项目目录'),btn('全部材料 →','page',1))+'</div><div class="stack">'+quick+card('最近双审',r.jobs.slice(0,3).map(task).join('')||empty('可从 Codex、反重力或这里发起审阅。'),btn('查看全部','page',2))+card('经验沉淀',lessons.slice(0,2).map(noteRow).join('')||empty('有新的决策时，定期提醒你提炼可复用的经验。'),btn('查看','page',5))+'</div></div>'
 }else if(page===1){
 c.innerHTML=card('材料检索','<form id="search" class="bar"><select name="mode" aria-label="检索范围">'+['本案','本案变动','跨案'].map(x=>'<option '+(mode===x?'selected':'')+'>'+x+'</option>').join('')+'</select><input name="q" aria-label="关键词" placeholder="文件名或正文关键词" value="'+esc(search)+'"><button class="primary">检索</button></form><small>仅本地检索，最多显示 300 份。图片、扫描件及大文件请核对原件。跨案结果不会自动送审。</small><div id="hits"></div>')
 $('#search').onsubmit=e=>{e.preventDefault();let f=new FormData(e.target);mode=f.get('mode');search=f.get('q');find().catch(error)}
 find().catch(error)
 }else if(page===2)c.innerHTML=card('双审记录',r.jobs.map(task).join('')||empty('还没有双审任务。请选择发起双审，提交当前案件的依据及初稿。'),btn('重新加载','reload'))
 else if(page===3)c.innerHTML=card('待你决定',r.pending.map(noteRow).join('')||empty('目前没有未决事项。交付前仍需核对版本。'),btn('＋ 新增待决','pending'))+'<br>'+card('已处理',r.notes.filter(n=>n.kind==='待决'&&n.done).map(noteRow).join('')||empty('尚无记录。'))
 else if(page===4)c.innerHTML=card('项目记忆',memo.map(noteRow).join('')||empty('记录项目事实、进度、补件和你的决策。'),btn('＋ 记一笔','note'))
 else if(page===5)c.innerHTML=card('本案经验候选',lessons.map(noteRow).join('')||empty('可以先记录一条经验，再决定是否用于其他案件。'),btn('＋ 记录经验','learn'))+'<br>'+card('已确认的长期经验',r.prefs.map(x=>pre(x.body)).join('')||empty('尚未确认跨案件使用的经验。'))
 else c.innerHTML=card('项目设置','<h3>'+esc(a.name)+'</h3>'+pre(a.path)+'<p>本机每 45 秒检查已登记的在办项目。历史项目约每 45 分钟检查一次。新增材料不会自动发给模型。</p><br><h3>同步精简摘要</h3><p>仅把事实、进度、决策、补件和待决数量写入 Syncthing 根目录下的「内部工作摘要」，与客户目录分开。完整审阅和索引留在本机。停用后已有摘要仍保留。</p>'+btn(a.sync?'停止同步':'启用本案摘要同步','sync')+'<hr><h3>额度检查</h3><p>每次调用前重新检查，额度为零或未知时暂停该次双审。</p>'+btn('刷新两家额度','quota')+'<p>版本 1.0 · 本地运行 · 仅接入官方命令行客户端</p>')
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
 if(!a){$('#content').innerHTML='<div class="hero"><h2>从一份虚构材料开始</h2><p>先新建一个独立的测试文件夹。登记后，本机将索引其中的文件。双审前请确认送审范围。</p></div>'+card('还没有登记项目',btn('＋ 登记第一个项目','add','','primary'));return}
 cid=a.id;$('#case').innerHTML=list.map(x=>'<option value="'+x.id+'" '+(x===a?'selected':'')+'>'+esc(x.name)+'</option>').join('')
 r=await api('info');asof=a.scan;docs=page===0?await api('files'):[];view()
}
$('#case').onchange=e=>{cid=e.target.value;page=0;mode='本案';search='';refresh().catch(error)}
const field=(label,k,v='',area=false)=>'<label>'+label+(area?'<textarea required name="'+k+'">'+esc(v)+'</textarea>':'<input required name="'+k+'" value="'+esc(v)+'">')+'</label>'
const check=t=>'<label><input type="checkbox" required> '+t+'</label>'
async function click(act,id){
 if(act==='close')return modal.close()
 if(!a&&act!=='add'&&act!=='quota')return toast('请先登记一个项目')
 if(act==='page'){page=+id;search='';mode='本案';return refresh()}
 if(act==='reload')return refresh()
 if(act==='quota'){await api('quota');toast('正在检查两家额度');return}
 if(act==='scan'){toast('检查文件变化…');await api('scan');await refresh();toast('已刷新本地索引');return}
 if(act==='add')return show('登记项目','<p>登记独立案件文件夹后，自动在本机建立索引。新登记项目默认关闭摘要同步。材料正文不自动送审。</p>'+field('项目名称','name')+field('Mac 文件夹完整路径','path')+'<label><input type="checkbox" name="archive"> 只作历史资料检索</label>','登记并索引',async d=>{cid=(await api('register',{...d,archive:!!d.archive})).id;page=0})
 if(act==='review')return show('发起双审','<div class="alert warn">仅提交本案已授权的文字。原文与初稿可能由两家服务处理。分歧最多讨论两轮，重大事项由你决定。</div><label>主笔与首轮复核<select name="lead"><option value="codex">GPT 主笔 → Gemini 复核</option><option value="agy">Gemini 主笔 → GPT 复核</option></select></label>'+field('任务名称','title')+field('审阅要求','goal','核对事实、依据及实质风险，保留原始立场')+field('原文依据（含条号或页码）','source','',true)+field('待审初稿','draft','',true)+check('确认均为本案授权材料，同意提交双审'),'提交双审',async d=>{await api('review',{...d,scope:'仅本案已授权材料'});page=2})
 if(['note','pending','learn'].includes(act))return show('新增记录','<label>类型<select name="kind">'+(act==='pending'?['待决']:act==='learn'?['经验候选']:['事实','进度','补件','决策','待决','经验候选']).map(x=>'<option>'+x+'</option>').join('')+'</select></label>'+field('内容及依据','body','',true),'保存',d=>api('note',d))
 if(act==='settle'){
 let n=r.notes.find(x=>x.id===id)
 let learn=n.kind==='经验候选'
 let prompt=n.body.startsWith('本案有新的决策可复盘')
 return show('处理记录',pre(n.body)+(learn?'<select name="answer">'+(prompt?'':'<option>采纳为长期经验</option>')+'<option>仅留在本案</option><option>不采纳</option></select>':field('你的决定和理由','answer','',true))+(n.kind==='待决'?check('我已核实该事项。修改文稿后还需重新双审。'):''),'确认处理',d=>api('settle',{id,...d}))
 }
 if(act==='changes')return show('材料变动',r.changed.map(x=>pre(x.path+' · '+x.kind)).join('')+check('已核对以上变化及对交付稿的影响'),'标为已核对',()=>api('ack',{asof,paths:r.changed.map(x=>x.path)}))
 if(act==='check'){
 const x=await api('check')
 return show('交付检查',x.blockers.length?'<div class="alert danger">暂不可对外生成</div>'+x.blockers.map(pre).join(''):'<p>无当前阻断项。请前往最新双审记录，核对该版本并确认导出。</p>')
 }
 if(act==='task'){
 const j=await api('job',{id})
 let detail='<p>'+badge(j.state)+'　'+when(j.stamp)+'</p>'+pre(j.step)
 if(j.state==='已完成')detail+='<p>自动修订 '+j.result.edits+' 处　·　待核或重大 '+j.result.pending.length+' 项　·　辩论 '+j.result.rounds+' 轮</p><h3>当前工作稿</h3>'+pre(j.result.draft)+j.result.pending.map(x=>pre(x.problem+'\n建议：'+x.replacement)).join('')+'<div class="actions">'+btn('保存内部稿','internal',id)+btn('对外交付检查','external',id)+'</div>'
 detail+='<details><summary>原始送审范围</summary>'+pre(j.packet.goal+'\n'+j.packet.source+'\n'+j.packet.draft+'\n'+j.packet.decisions)+'</details><details><summary>查看完整审阅过程</summary>'+j.history.map(h=>'<h3>'+esc(h.step)+' · '+esc(h.model)+'</h3>'+pre(h.result?JSON.stringify(h.result,null,2):JSON.stringify(h.quota.remaining))).join('')+'</details>'
 return show(j.title,detail+btn('更新状态','task',id))
 }
 if(act==='external'||act==='internal'){
 const ext=act==='external',j=await api('job',{id}),x=await api('check')
 if(ext&&(x.blockers.length||j.result.pending.length||r.jobs[0].id!==id))return show('暂停对外交付','<div class="alert danger">仅允许最新、无待决的复核稿。若已有裁决，请按裁决修订并重新双审。</div>'+x.blockers.map(pre).join(''))
 return show(ext?'核准对外副本':'内部副本',pre(j.result.draft)+check(ext?'本人已核准本版，保存至「对外材料」，不自动发送。':'保存内部 Markdown 到「内部材料」。'),'生成副本',async()=>{const x=await api('export',{id,mode:ext?'对外材料':'内部材料',confirm:ext?'我已核准本版':''});toast('已保存 '+x.path)})
 }
 if(act==='sync')return show('项目摘要同步',check(a.sync?'停止后保留现有同步文件。':'同步设备可以看到精简摘要。我已确认共享范围。'),'确认',()=>api('sync',{enabled:!a.sync}))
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
