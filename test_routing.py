"""No network, filesystem cases or production service calls."""
from pathlib import Path
import sys
import unittest as u
import tempfile,os
tmp=tempfile.TemporaryDirectory()
os.environ.update(LEX_HOME=tmp.name,LEX_SYNC=tmp.name+'/none')
import council as c, models as m
def disabled(*a,**kw):raise AssertionError("CLI disabled in offline tests")
m.invoke=m.run=m.spawn=m.quota=disabled
def prepare(**spec):
    p=dict(title='内部测试',goal='复核已有稿',source='协议原句：这是意见。',draft='这是意建。',task='auto',mode='auto')
    p.update(spec)
    p['plan']=c.route(p)
    return p
def issue(level="一般", problem="文字误写", **kw):
    ans=dict(problem=problem,level=level,source='这是意见。',impact='笔误',original='这是意建。',replacement='这是意见。')
    ans.update(kw)
    return ans
def consult(issues=None,bad=None,die=None,**spec):
    p=prepare(**spec); calls=[]; history=[]
    def simulate(who, prompt, schema):
        calls.append((who,prompt))
        if who==bad:return {'summary':''}
        if who==die:raise RuntimeError('模拟中断')
        if schema is c.DRAFT:return dict(summary="完成草稿", draft="这是意建。", gaps=[],anchors=[])
        if schema is c.BRIEF:return dict(summary="完成简报", body='局部核查',gaps=[],anchors=[])
        if schema is c.LAW_CHECK:return dict(summary='交叉核验',body='完成', checks=[],gaps=[])
        if schema is m.reply_schema:return dict(summary='核对',positions=[dict(number=1,vote='同意',reason='核对后确认')])
        if schema is c.RED_SCHEMA or schema is m.review_schema:
            reply=dict(summary=who+'复核',issues=(issues or {}).get(who,[]))
            if schema is c.RED_SCHEMA:reply.update(checks=['原文'],keywords=[])
            return reply
        raise AssertionError(schema)
    res=m.consult(p, lambda step,info:history.append((step,info)), call=simulate)
    return res,calls
class Routing(u.TestCase):
    def test_prohibit(self):
        for txt in ('不要调用反重力','不要把材料发给Neon','别送给Gemini','不需要请谷歌模型','禁止反重力参与','不发任何材料给反重力','不准谷歌端看','不要将材料发给 Neon','反重力不要参与','不要把我的材料提交给Neon','仅由GPT','只用ChatGPT','不要让反重力帮我做','别把资料给Neon','不允许发给Google','不发原文至Neon','不希望你调用Neon','反重力这次不要参与','不要转给 Gemini'):
            with self.subTest(txt=txt):
                self.assertEqual(c.limited_to(txt),'codex')
                p=prepare(goal=txt+'，起草正式律师函',draft='',count=4)
                self.assertFalse(p['plan']['dual']);self.assertEqual(p['plan']['main'],'codex')
        for txt in ('不要用 GPT','只用反重力','只让 Gemini','不能用 Codex','不交给 OpenAI','GPT 不要看','不准让astra审稿'):
            with self.subTest(txt=txt):
                self.assertEqual(c.limited_to(txt),'agy')
        for txt in ('不发给另一端','严禁外发','不要调用 GPT 和反重力','不让模型复核','只在本机办理','不要外传','禁止发给其他模型','仅在本机','只用Neon，禁止调用Neon','禁止把资料外发','不准把文本转交给 GPT 和 Gemini'):
            with self.subTest(txt=txt):
                with self.assertRaises(ValueError):prepare(goal=txt)
    def test_task(self):
        for goal in ('只核对日期','核对日期','核对金额和日期','只看一下回单的日期并核实','核对三笔回单的金额','补件增量核对'):
            with self.subTest(goal=goal):
                p=prepare(goal=goal,draft='',count=3)
                self.assertEqual(p['plan']['task'],'fact')
                res,calls=consult(goal=goal,draft='',count=3)
                self.assertFalse(res['reviewed']);self.assertEqual([w for w,_ in calls],['codex'])
        for goal in ('核对日期并分析时效','核对日期，再起草律师函','核对金额并判断是否逾期','核对日期并双审'):
            with self.subTest(goal=goal):
                self.assertTrue(prepare(goal=goal,count=3)['plan']['dual'])
        for goal in ('通篇审改，要求双审','通篇审改，正式对外','要求双模型互审'):
            with self.subTest(goal=goal):
                self.assertTrue(prepare(goal=goal,count=1,material='coupled')['plan']['dual'])
        self.assertFalse(prepare(goal='通篇审改',count=1,material='coupled')['plan']['dual'])
        self.assertFalse(prepare(goal='不需要双审，通篇审改')['plan']['dual'])
        self.assertFalse(prepare(goal='不必双审，通篇审改')['plan']['dual'])
        self.assertFalse(prepare(goal='拒绝双审，通篇审改')['plan']['dual'])
        self.assertRaises(ValueError,prepare,goal='只用GPT，请双审')
        self.assertRaises(ValueError,prepare,goal='不要反重力',mode='team')
        self.assertRaises(ValueError,prepare,goal='只用GPT',writer='agy')
        self.assertRaises(ValueError,prepare,goal='不调用GPT',task='fact')
        self.assertIsNone(c.limited_to('请GPT和Neon分别研判'))
        self.assertTrue(prepare(goal='双审',source='不要用 GPT。')['plan']['dual'])
    def test_research(self):
        self.assertRaises(ValueError,prepare,goal='检索案号',query='公开词',web=False)
        self.assertRaises(ValueError,prepare,goal='禁止联网',query='公开词')
        self.assertRaises(ValueError,prepare,goal='离线分析',query='公开词')
        self.assertRaises(ValueError,prepare,goal='查法',query='',web=True)
        self.assertTrue(prepare(goal='检索官查法',task='research',query='公开词',web=True)['plan']['crosslaw'])
        self.assertFalse(prepare(goal='只用 GPT，检索案号',task='research',query='公开词',web=True)['plan']['crosslaw'])
    def test_draft(self):
        for mode in ('dual','team'):
            for writer in ('agy','codex'):
                with self.subTest(mode=mode,writer=writer):
                    res,calls=consult(mode=mode,writer=writer)
                    self.assertTrue(res['reviewed'])
                    self.assertEqual({r['who'] for r in res['participation'] if r['role'] in ('review','red')},{'agy','codex'})
                    self.assertEqual(len(calls),2 if mode=='dual' else 3)
                    self.assertEqual(res['reviewedDraftHash'],res['draftHash'])
                    self.assertFalse(any('origin' in r for r in res['participation']))
                    res,calls=consult(mode=mode,writer=writer,task='write',draft='')
                    self.assertTrue(res['reviewed'])
                    self.assertEqual(res['reviewedDraftHash'],res['draftHash'])
                    self.assertEqual({r['who'] for r in res['participation'] if r['role'] in ('review','red','write')},{'agy','codex'})
        self.assertRaises(ValueError,consult,mode='dual',bad='agy')
        self.assertRaises(RuntimeError,consult,mode='dual',die='agy')
    def test_contribution(self):
        res,calls=consult(mode='dual',writer='codex',issues={'agy':[issue()]})
        self.assertTrue(res['reviewed']); self.assertEqual(res['draft'],'这是意见。')
        self.assertNotEqual(res['draftHash'],res['reviewedDraftHash'])
        self.assertEqual(res['contribution']['agy']['acceptedEdits'],1);self.assertEqual(res['edits'],1)
        self.assertEqual(len(calls),3)
        res,calls=consult(mode='dual',writer='codex',issues={'codex':[issue('重大','权利义务实质变更')]})
        self.assertEqual(len(res['pending']),1)
        self.assertEqual(res['contribution']['codex']['major'],1)
        res,calls=consult(mode='dual',writer='agy',issues={'agy':[issue('重大','权利义务实质变更')],'codex':[issue()]})
        self.assertEqual(len(res['pending']),1);self.assertEqual(res['contribution']['agy']['major'],1)
    def test_origin(self):
        for who in ('codex','agy'):
            prior=dict(who=who,id='before',role='write',draftHash=c.digest('这是意建。'))
            r,calls=consult(mode='dual',writer=who,trustedOrigin=prior)
            self.assertEqual(len(calls),1);self.assertTrue(r['reviewed'])
            self.assertEqual(r['participation'][0]['origin'],'before')
            self.assertEqual(r['contribution'][who]['prior'],1)
            self.assertEqual(r['contribution'][who]['steps'],0)
            r,calls=consult(mode='dual',writer=who,trustedOrigin=prior,draft='另稿')
            self.assertEqual(len(calls),2)
    def test_incremental(self):
        r,calls=consult(goal='增量核对补件',decisions='上次待核事实',draft='前稿段落',count=4)
        self.assertFalse(r['reviewed']);self.assertEqual(len(calls),1)
        self.assertIn('上次待核事实',calls[0][1]);self.assertIn('前稿段落',calls[0][1])
        self.assertIn('受影响',calls[0][1]);self.assertIn('未决清单不限条数',calls[0][1])
    def test_legal(self):
        res,calls=consult(task='research',goal='离线查法',draft='',issue='测试')
        self.assertFalse(res['reviewed'])
        self.assertTrue(res['pending'])
        self.assertEqual(len(calls),2)
    def test_light_edits(self):
        for goal in ('只改错别字，不要重写','调整措辞','修改标点','只做文字轻改','只改下排版'):
            with self.subTest(goal=goal):
                res,calls=consult(goal=goal,count=4,title='正式律师函')
                self.assertFalse(res['reviewed'])
                self.assertEqual(res['plan']['level'],'L1')
                self.assertEqual(len(calls),1)
        for who in ['agy','codex']:
            res,calls=consult(goal='审阅合同',task='review',mode='solo',writer=who)
            self.assertFalse(res['reviewed'])
            self.assertEqual([w for w,_ in calls],[who])
    def test_challenge(self):
        for mode in ['dual','team']:
            res,calls=consult(goal='核对附加资料',task='review',mode=mode)
            self.assertEqual(sum('关键反例' in prompt for _,prompt in calls),2)
        for goal in ['增量核对补件中责任上限','核查新增证据对定义的影响','增量核对附件顺位']:
            p=prepare(goal=goal)
            self.assertTrue(p['plan']['fullCheck']);self.assertTrue(p['plan']['dual'])
            res,calls=consult(goal=goal)
            self.assertTrue(all("升级核对完整合同" in prompt for _,prompt in calls))
        res,calls=consult(goal='仅增量核对补件',task='fact')
        self.assertIn("需全文核对",calls[0][1])
        self.assertFalse(res['reviewed'])
    def test_replay(self):
        p=prepare(goal='起草正式文件',task='write',draft='',writer='agy',mode='dual')
        prior={}
        def record(step,info):
            if info:prior[(info['model'],step)]={**info,'step':step,'time':1}
        def generate(who,prompt,schema):
            if schema is c.DRAFT:return dict(summary='稿',draft='模拟文稿',anchors=[],gaps=[])
            if schema is c.BRIEF:return dict(summary='策略',body='测试策略',anchors=[],gaps=[])
            raise RuntimeError('模拟第三步中断')
        self.assertRaises(RuntimeError,m.consult,p,record,call=generate)
        self.assertEqual(len(prior),2)
        calls=[]
        def finish(who,prompt,schema):
            calls.append((who,schema))
            return dict(summary="OK",issues=[])
        res=m.consult(p,record,call=finish,replay=prior.copy())
        self.assertTrue(res['reviewed'])
        self.assertEqual(calls,[('codex',m.review_schema)])
        p['source']='新依据'
        self.assertRaises(ValueError,m.consult,p,record,call=finish,replay=prior.copy())
if __name__ == '__main__':u.main()
