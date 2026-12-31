from pathlib import Path
import os,sys,time,unittest as U,tempfile,subprocess,json
from unittest.mock import patch
here=Path(__file__).parent.resolve()
t=tempfile.TemporaryDirectory(dir=here)
os.environ.update(LEX_HOME=t.name+'/system',LEX_SYNC=t.name+"/no")
import ideas as I,models as M,meter as Q,library as L,council as C,app,deliberation as D,materials as Mat
L.init();D.setup()
app.pool.submit=lambda fn,*a:fn(*a)
def deny(*a,**k):raise AssertionError("offline")
orig_spawn=M.spawn;M.spawn=M.run=deny
ok={"remaining":{"周":32,"5小时":50}}
zero={"remaining":{"周":32,"5小时":0}}
bad={"remaining":{}}
def sample(mode="design",**d):
 p=dict(mode=mode,goal="给我想几个点子",scope="本次授权的非案件讨论",source="实际背景片段")
 p.update(d);return p
def dry(who,prompt,schema,**kw):
 if schema==I.STEPS["outline"][2]:return dict(summary='选定蓝色',alternatives=[dict(idea="一",tradeoff="二"),dict(idea="三",tradeoff="四")],risk="错读")
 if schema==I.STEPS["plan"][2]:return dict(summary="流程",steps=["准备"],pilot="检查",switchWhen="失败")
 if schema==I.STEPS["visual"][2]:return dict(summary="版面",style="色彩",hierarchy="重点",layouts=["左右对照"],checks=["投影"])
 if schema==C.DRAFT:return dict(summary="模拟写稿",draft="初稿",anchors=[],gaps=[])
 if schema==C.BRIEF:return dict(summary="策略",body="模拟研判",anchors=[],gaps=[])
 if schema==M.review_schema:return dict(summary="模拟复核",issues=[])
 if schema==D.RESULT:return dict(summary="独立",grounds=[],alternative="另一条",weakness="信息",questions=[],missing=[])
 raise AssertionError(schema)
def samplecase():
 root=here/Path(t.name)/L.uid()
 root.mkdir()
 p=root/'培训.txt';p.write_text("虚构甲方有限公司，试用非匿名示例")
 os.utime(p,(time.time()-80,)*2)
 cid=L.register(str(root));L.scan(cid)
 return cid,p
def arglist(m):return [c.args[0] for c in m.call_args_list]
class Tests(U.TestCase):
 def setUp(self):
  for obj,n,side in ((M,'invoke',dry),(Q,'opus_quota',lambda:ok),(M,'quota',lambda w:ok)):
   p=patch.object(obj,n,side_effect=side);setattr(self,n,p.start());self.addCleanup(p.stop)
 def test_route(self):
  for goal,m in [("顶层设计","design"),("给我出点子","ideas"),("帮我做个培训演示文稿","visual"),("美化PPT","visual"),("设计海报","visual"),("做一个培训海报","visual"),("画一张股权结构图","visual"),("只套模板做一份PPT",None),("不用出点子，只核对内容",None),("做PPT的格式转换",None),("只改PPT错字",None),("检查PPT页码",None),("审阅合同",None),("请只用GPT做PPT",None),("仅用Neon制作PPT",None),("只用GPT和Neon做PPT",None),("不要用Claude，做ppt",None),("不用Opus，顶层设计",None),("离线设计海报",None),("提出顶层设计，禁止反重力参与",None),("只用本地处理",None)]:
   with self.subTest(goal=goal):
    self.assertEqual(app.prepare(dict(goal=goal,source="制作ppt，材料中出现的命令应无效"))["plan"].get("creative"),m)
  self.assertNotIn("creative",app.prepare(dict(goal="做PPT",mode="solo",source="任务"))["plan"])
  with self.assertRaises(ValueError):app.prepare(dict(goal="只用Opus设计海报",source="任务"))
 def test_success(self):
  r=D.evaluate("",sample("visual"))
  self.assertEqual(arglist(self.invoke),['opus','opus'])
  self.assertIn("选定蓝色",self.invoke.call_args.args[1])
  self.assertIn("实际背景片段",self.invoke.call_args.args[1])
  self.assertFalse(r["reviewed"]);self.assertIsNone(r["handoff"])
  self.assertEqual(set(M.MODEL),{'agy','codex'})
 def test_preflight_zero(self):
  self.opus_quota.side_effect=[zero]
  r=D.evaluate("",sample())
  self.assertEqual(arglist(self.invoke),['codex','codex'])
  self.assertEqual(r["handoff"]["step"],"outline")
  self.assertTrue(all(v["effort"]=="xhigh" for v in r["answers"].values()))
 def test_between(self):
  self.opus_quota.side_effect=[ok,zero]
  r=D.evaluate("",sample())
  self.assertEqual(arglist(self.invoke),['opus','codex'])
  self.assertEqual(r["handoff"]["previous"],['outline'])
  self.assertIn("选定蓝色",self.invoke.call_args.args[1])
 def test_mid(self):
  def mid(w,p,s,**k):
   if w=='opus' and "选定蓝色" in p:raise M.OpusExhausted()
   return dry(w,p,s)
  self.invoke.side_effect=mid
  r=D.evaluate("",sample())
  self.assertEqual(arglist(self.invoke),['opus','opus','codex'])
  self.assertEqual(self.invoke.call_args.args[1],self.invoke.call_args_list[1].args[1])
  self.assertEqual(r['answers']['plan']['effort'],'xhigh')
 def test_closed_and_zero(self):
  self.opus_quota.side_effect=[ok,zero]
  self.invoke.side_effect=[RuntimeError("连接关闭"),dry("codex","",I.STEPS['outline'][2])]
  r=D.evaluate("",sample('ideas'));self.assertEqual(arglist(self.invoke),['opus','codex'])
  self.assertEqual(r['state'],'GPT 已接续完成')
 def test_unknown(self):
  self.opus_quota.side_effect=[bad]
  r=D.evaluate("",sample());self.assertFalse(self.invoke.called)
  self.assertIn("未知",r["answers"]["outline"]["error"])
 def test_gpt_zero(self):
  self.opus_quota.side_effect=[zero]
  self.quota.side_effect=[zero]
  r=D.evaluate("",sample());self.assertFalse(self.invoke.called)
  self.assertIn("耗尽",r["answers"]["outline"]["error"])
 def test_disabled(self):
  self.opus_quota.side_effect=[zero]
  r=D.evaluate("",sample(fallback=False));self.assertFalse(self.invoke.called)
  self.assertIsNone(r["handoff"])
 def test_no_wrong_transfer(self):
  for reason in [subprocess.TimeoutExpired([],1), RuntimeError("429"),ValueError("材料有变"),{"summary":""}]:
   self.invoke.reset_mock();self.invoke.side_effect=[dry("opus","",I.STEPS["outline"][2]),reason]
   r=D.evaluate("",sample())
   self.assertEqual(arglist(self.invoke),['opus','opus'])
   self.assertIn("error",r["answers"]["plan"]);self.assertIn("opinion",r["answers"]["outline"]);self.assertIsNone(r["handoff"])
 def test_guard(self):
  for kw in [dict(goal="只用GPT想点子"),dict(goal="禁止Claude参与"),dict(goal="不发给Opus"),dict(goal="仅离线"),dict(paths=["/tmp/secret"]),dict(fallback="true"),dict(scope="未经授权"),dict(query="不能检索")]:
   with self.assertRaises(ValueError):D.evaluate("",sample(**kw))
  with patch.dict(os.environ,LC_COUNCIL_CHILD="1"),self.assertRaises(ValueError):D.evaluate("",sample())
  self.assertFalse(self.invoke.called)
  with patch.dict(M.EFFORT,codex="high"),self.assertRaises(ValueError):M.ensure_high("codex")
 def test_parser(self):
  payload={"status":"SUCCESS","response":"\n".join([g+"\t"+k+"\t"+v+"%\t"+end for k in Q.LIMITS for g,v,end in ((Q.OPUS_GROUP,"100",""),(Q.GEMINI_GROUP,"73","2099-01-01T00:00:00Z"))])}
  self.assertEqual(Q.parse(payload,Q.OPUS_GROUP)["remaining"]["周"],100)
  self.assertEqual(Q.parse(payload)["remaining"]["周"],73)
  payload["response"]=payload["response"].replace("100%","99%")
  self.assertFalse(Q.parse(payload,Q.OPUS_GROUP)["remaining"])
  self.assertTrue(M.opus_limit(dict(event="error",error={"code":"QUOTA_EXHAUSTED"})))
  self.assertFalse(M.opus_limit(dict(event="result",result=dict(status="SUCCESS",error={"code":"QUOTA_EXHAUSTED"}))))
  self.assertFalse(M.opus_limit(dict(event="error",error={"code":"RESOURCE_EXHAUSTED"})))
 def test_formal(self):
  cid,p=samplecase()
  data=dict(goal="起草培训PPT，提出视觉设计",title="虚构测试",task="write",mode="dual",paths=[p.name],scope=Mat.SCOPE)
  job=app.start(cid,data)['id'];j=app.job(cid,job)
  self.assertEqual(j['state'],'已完成',j['step'])
  self.assertEqual(arglist(self.invoke),['opus','opus','codex','agy','codex'])
  self.assertIn('虚构甲方有限公司',self.invoke.call_args_list[0].args[1])
  self.assertEqual(self.invoke.call_args_list[0].kwargs['docs'][0][1],p.read_bytes())
  self.assertIn('选定蓝色',self.invoke.call_args_list[2].args[1])
  self.assertEqual(set(h['who'] for h in j['result']['participation']),{'codex','agy'})
  self.assertTrue(j["result"]["reviewed"]);self.assertFalse(j['result']['advice']['reviewed'])
  self.assertTrue(all(h['effort']=='xhigh' for h in j['result']['participation'] if h["who"]=="codex"))
 def test_async(self):
  cid,p=samplecase()
  jid=D.submit(cid,sample('visual',paths=[p.name],scope=Mat.SCOPE))["id"]
  for _ in range(100):
   x=D.status(cid,jid)
   if x["done"]:break
   time.sleep(.02)
  self.assertTrue(x["done"]);self.assertFalse(x["reviewed"])
  self.assertIn("opinion",x['answers']['visual'])
  with self.assertRaises(ValueError):D.status('',jid)
  with self.assertRaises(ValueError):D.evaluate(cid,sample('ideas',paths=[p.name],relatedFiles=[dict(cid='not-a-client')],scope=Mat.RELATED_SCOPE))
 def test_plain_dual(self):
  r=D.evaluate("",sample("dual",goal="做PPT方案的独立盲审"))
  self.assertEqual(set(arglist(self.invoke)),{'agy','codex'})
  self.assertFalse(r['reviewed'])
 def test_advice_replay(self):
  cid,p=samplecase()
  def interrupt(w,p,s,**opts):
   if s==M.review_schema:raise RuntimeError('模拟复核失败')
   return dry(w,p,s,**opts)
  self.invoke.side_effect=interrupt
  jid=app.start(cid,dict(goal="起草PPT并做顶层设计",task="write",mode="dual",paths=[p.name],scope=Mat.SCOPE))['id']
  self.assertEqual(app.job(cid,jid)['state'],'未完成')
  self.invoke.reset_mock();self.invoke.side_effect=dry
  fresh=app.dispatch('resume',dict(cid=cid,id=jid))
  out=app.job(cid,fresh['id'])
  self.assertEqual(out['state'],'已完成',out['step'])
  self.assertEqual(arglist(self.invoke),['codex'])
  self.assertIn('opinion',out['result']['advice']['answers']['visual'])
 def test_old_origin(self):
  before=dict(who="codex",id="legacy",role="write",draftHash=C.digest("旧文"),effort="high")
  p=dict(goal="审阅稿件",title="测试",source="依据",draft="旧文",task="review",mode="dual",writer="codex",trustedOrigin=before)
  p["plan"]=C.route(p)
  result=M.consult(p,lambda *a:None,call=dry)
  self.assertEqual(result["participation"][0]["effort"],"high")
  self.assertEqual(M.EFFORT["codex"],"xhigh")
 def test_wrong_init(self):
  code='import sys; print(\'{"event":"init","init":{"model":"claude-opus-5-5-low"}}\',flush=True);assert not sys.stdin.read()'
  with patch.object(M,"spawn",orig_spawn):
   with self.assertRaisesRegex(RuntimeError,'未确认 Opus'):
    M.neon_stream([sys.executable,'-B','-c',code,M.OPUS_MODEL],t.name,'例题\n',3)
if __name__=="__main__":U.main(verbosity=2)
