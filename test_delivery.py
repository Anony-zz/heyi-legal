from pathlib import Path
import os,sys,tempfile,json,time,types
from unittest.mock import patch
here=Path(__file__).resolve().parent
sandbox=tempfile.TemporaryDirectory(prefix='交付验证',dir=here)
root=Path(sandbox.name)
os.environ.update(LEX_HOME=str(root/'系统'),LEX_SYNC=str(root/'禁用'))
import app,library as L,delivery as D,materials as Mat,models as M,council as C
assert L.DATA.is_relative_to(root)
L.init()
calls=[]
gaps=[]
mutator=None
def dry(who,prompt,schema,*args,**kwargs):
    global mutator
    if mutator:
        mp=mutator
        mutator=None
        mp()
    calls.append(who)
    if schema==M.review_schema: return dict(summary='无异常',issues=[])
    if schema==C.DRAFT: return dict(summary='模拟',draft='交付文本',anchors=[],gaps=gaps)
    if schema==C.BRIEF: return dict(summary='主办',body='摘要',anchors=[],gaps=gaps)
    if schema==C.RED_SCHEMA: return dict(summary='质证',issues=[],checks=['测试'],keywords=[])
    raise AssertionError(schema)
M.invoke=dry
M.spawn=M.run=lambda *a,**k:sys.exit('no real models')
M.quota=lambda *args,**kwargs:dict(remaining={'5小时':98,'周':77},at=L.now())
import continuation
app.pool.submit=lambda fn,*args:fn(*args)
def write(path,text='测试原句',age=45):
    path.write_text(text)
    os.utime(path,(time.time()-age,time.time()-age))
def make(n):
    r=root/('模拟'+str(n))
    r.mkdir()
    p=r/'主件.txt'
    write(p)
    cid=L.register(str(r))
    L.scan(cid)
    return cid,p
def start(cid, **over):
    calls.clear()
    params=dict(goal='起草测试稿',title='合同',scope=Mat.SCOPE,task='write',mode='dual',paths=['主件.txt'])
    params.update(over)
    jid=app.start(cid,params)['id']
    j=app.job(cid,jid)
    print('job',params['title'],params['goal'],j['state'],j['step'],j['result'].get('reviewed'),j['result'].get('reviewWarning'),calls)
    assert j['state']=='已完成',j
    return jid
def check(cid,jid=None):
    return app.dispatch('check',dict(cid=cid,id=jid))
def gate(cid,jid=None,expect=True):
    result=check(cid,jid)
    if bool(result['blockers']) == expect:
        raise AssertionError(result)
    return result
def out(cid,jid,v=None,m='对外材料',confirm='我已核准本版'):
    return Path(app.dispatch('export',dict(cid=cid,id=jid,mode=m,version=v,confirm=confirm,format='md'))['path'])
def fails(f,*a,**k):
    try:f(*a,**k)
    except ValueError as exc: print('blocked',str(exc)[:90])
    else:raise AssertionError('should have blocked '+f.__name__)
def ack(cid):
    a=L.info(cid)
    app.dispatch('ack',dict(cid=cid,asof=a['case']['scan'],paths=[f['path'] for f in a['changed']],versions={f['path']:f['stamp'] for f in a['changed']}))
def impact(cid,jid):
    r=check(cid,jid)
    items=[dict(token=x['token'],reason='已核对，属另一事项') for x in r['impacts']]
    return app.dispatch('impact',dict(cid=cid,id=jid,version=r['version'],items=items,confirm='已核实不影响本版'))
cid,p=make(1)
a=start(cid)
v=gate(cid,a)['version']
fails(out,cid,a)
fails(out,cid,a,'bad')
fails(out,cid,a,v,confirm='wrong')
assert out(cid,a,v).parent.name=='04 工作成果'
assert out(cid,a,v).read_text()=='交付文本'
assert out(cid,a,m='内部材料').parent.name=='03 事项办理'
gate(cid,a)
b=start(cid,goal='只核对日期',task='fact',mode='auto')
assert len(calls)==1
gate(cid,b,False)
assert gate(cid)['id']==a
gate(cid,a)
assert out(cid,a,v).read_text()=='交付文本'
c=start(cid,goal='复核',task='review',title='补充协议',draft='无来源稿件',writer='agy')
assert sorted(calls)==['agy','codex']
gate(cid,c)
gate(cid,a)
d=start(cid,mode='solo',title='合同',writer='agy')
gate(cid,a,False)
gate(cid,d,False)
fails(start,cid,goal='双审原稿',task='review',writer='agy',draft='伪造稿',originId=d)
e=start(cid,goal='双审原稿',task='review',writer='agy',draft='交付文本',originId=d)
assert calls==['codex']
gate(cid,e)
# changed source with same size and mtime
st=p.stat()
p.write_text('篡改原句')
os.utime(p, ns=(st.st_atime_ns,st.st_mtime_ns))
gate(cid,e,False)
fails(out,cid,e,check(cid,e)['version'])
cid,p=make(2)
mutator=lambda:write(p,'任务进行中更改原件')
a=start(cid)
assert app.job(cid,a)['result']['reviewed'] is False
ack(cid)
gate(cid,a,False)
fails(impact,cid,a)
gate(cid,a,False)
cid,p=make(3)
(p.parent/'内部材料').mkdir()
(p.parent/'对外材料').mkdir()
a=start(cid)
write(p.parent/'新增.txt','案卷中非依据材料的变动')
gate(cid,a,False)
ack(cid)
gate(cid,a,False)
impact(cid,a)
v=gate(cid,a)['version']
assert out(cid,a,v).parent.name=='对外材料'
assert out(cid,a,m='内部材料').parent.name=='内部材料'
L.note(cid,'待决','另一用途问题')
gate(cid,a,False)
impact(cid,a)
gate(cid,a)
assert len(L.info(cid)['pending'])==1
cid,p=make(4)
cc,pc=make(5)
for c in (cid,cc):
    L.set_client(c,dict(client='测试客户',basis='经办人核实'))
a=start(cid,relatedFiles=[dict(cid=cc,paths=['主件.txt'],purpose='确认补充协议')],scope=Mat.RELATED_SCOPE)
v=gate(cid,a)['version']
write(pc,'跨事项改动，不扫描')
gate(cid,a,False)
fails(out,cid,a,v)
cid,p=make(6)
gaps=['〔AI待核〕请核原文','〔律师决策〕确认方案','〔补件〕缺少回单']
a=start(cid)
gate(cid,a,False)
write(p.parent/'回单.txt','新增')
z=app.dispatch('brief',dict(cid=cid))
assert z['counts']=={'律师决策':1,'补件':1,'AI 待核':1,'一般':0},z
assert z['queues']['补件'][0]['candidates']==['回单.txt']
assert len(z['topDecisions'])==1
for n in z['pending']:
    L.settle(cid,n['id'],'核实')
ack(cid)
gate(cid,a,False)
gaps=[]
a=start(cid)
v=gate(cid,a)['version']
with L.db() as c:
    c.execute("update jobs set history='[]' where id=?",(a,))
gate(cid,a,False)
fails(out,cid,a,v)
print('ALL PASS')
cid,p=make(7)
a=start(cid)
cp=p.parent/'回单复印.txt'
write(cp)
gate(cid,a,False)
ack(cid)
r=gate(cid,a)
assert r['duplicates']==[dict(path='回单复印.txt',original='主件.txt')],r
write(cp,"补件修改")
gate(cid,a,False)
ack(cid)
gate(cid,a,False)
write(cp)
gate(cid,a,False)
ack(cid)
assert not gate(cid,a,False)['duplicates']
impact(cid,a)
gate(cid,a)
n=L.note(cid,'待决','〔待核〕〔AI待核〕核实文字是否一致')
q=L.note(cid,'待决','〔重大〕〔AI待核〕金额决定')
q2=L.note(cid,'待决','〔待核〕〔补件〕核对签章')
item=dict(cid=cid,id=n,path=p.name,stamp=L.files(cid,p.name)[0]['stamp'],quote='测试原句',answer='一致，复核后沿用')
fails(app.dispatch,'evidence',dict(item,id=q))
fails(app.dispatch,'evidence',dict(item,id=q2))
fails(app.dispatch,'evidence',dict(item,quote='未见原句'))
proof=app.dispatch('evidence',item)
assert proof['sha256']==D.sha('测试原句')
gate(cid,a,False)
assert len(L.info(cid)['pending'])==2
assert any(x['id']==n and x['proof']['sha256']==proof['sha256'] for x in L.info(cid)['notes'])
assert any(x.get('id')==n and x['kind']=='事实或决定变动' for x in gate(cid,a,False)['impacts'])
fails(app.dispatch,'evidence',item)
cid,p=make(8)
a=start(cid)
L.note(cid,'决策','计划变更决定')
s=gate(cid,a,False)
assert s['impacts'][0]['kind']=='事实或决定变动'
impact(cid,a)
gate(cid,a)
(p.parent/'04 工作成果').mkdir()
fails(L.organize,cid,p.name,'04 工作成果/测试.txt')
cid,p=make(9)
def interrupt(who,prompt,schema,*args,**kwargs):
    if schema==M.review_schema: raise RuntimeError("模拟末步中断")
    return dry(who,prompt,schema,*args,**kwargs)
M.invoke=interrupt
a=app.start(cid,dict(goal='起草测试稿',title='合同',scope=Mat.SCOPE,task='write',mode='dual',paths=['主件.txt']))['id']
assert app.job(cid,a)['state']=='未完成'
calls.clear()
M.invoke=dry
r=app.dispatch('resume',dict(cid=cid,id=a))
assert calls==['codex'],calls
gate(cid,r['id'])
fails(app.dispatch,'resume',dict(cid=cid,id=a))
cid,p=make(10)
with L.db() as c:
    c.execute("insert into jobs(id,cid,title,lead,state,step,stamp,packet,result) values(?,?,?,?,?,?,?,?,?)",
              ("obsolete",cid,"旧稿","agy","已完成","完成",L.now(),L.dump({}), L.dump(dict(reviewed=True,draft="旧稿无凭据",pending=[]))))
gate(cid,'obsolete',False)
fails(out,cid,'obsolete','旧版')
# Content moved out of an old case version can't be guessed as a newly identical copy.
cid,p=make(11)
cp=p.parent/'备用.txt'
write(cp,"测试副本")
L.scan(cid);ack(cid)
a=start(cid)
write(cp)
gate(cid,a,False)
ack(cid)
assert not gate(cid,a,False)['duplicates']
print('EXTRA PASS')
# No-attachments text paths; unrelated cases and old packets.
cid,p=make(12)
def source_job(**k):
    return start(cid,source='原文 中午',paths=[],**k)
a=source_job()
gate(cid,a)
g=source_job(task='review',draft='交付文本',goal='同版核对',originId=a)
assert calls==['codex']
gate(cid,g)
fails(source_job,task='review',draft='交付文本',goal='旧版核对',originId=a)
# Prior decision handling does not end in release without the corresponding new review.
q=L.note(cid,'待决','核实实质风险')
L.settle(cid,q,'保留')
gate(cid,g,False)
# Case name cannot leak an origin record into another case.
cc,pc=make(13)
fails(start,cc,goal='复核',task='review',draft='交付文本',originId=a)
# App must reject external outputs if materials go stale during rendering.
cid,p=make(14)
a=start(cid)
v=gate(cid,a)['version']
def first_write(*args):
    write(p,'修改文件')
    return b'dummy'
with patch("legal_word.render",side_effect=first_write):
    fails(app.export,cid,a,'对外材料','我已核准本版',version=v)
assert not (p.parent/'04 工作成果').exists()
# Legacy notes survive init and keep four labels without forcing new decisions.
cid,p=make(15)
with L.db() as c:
    c.executemany("insert into notes(id,cid,kind,body,stamp) values(?,?,'待决',?,?)",[(L.uid(),cid,'〔'+('待核' if i<63 else ('重大' if i<92 else '一般'))+'〕例'+str(i),L.now()) for i in range(95)])
L.init()
q=app.dispatch('brief',dict(cid=cid))
assert q['counts']=={'AI 待核':63,'律师决策':29,'一般':3,'补件':0}
assert len(q['topDecisions'])==3 and len(q['pending'])==95
print('EXTENDED PASS')
