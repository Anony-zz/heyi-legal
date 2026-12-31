import os,json,time,sys,tempfile,subprocess,unittest as u,threading
from pathlib import Path
from unittest.mock import patch
root=Path(__file__).parent.absolute()
tmp=tempfile.TemporaryDirectory(dir=root,prefix="接续")
home=Path(tmp.name)
os.environ.update(LEX_HOME=str(home/"管理"),LEX_SYNC=str(home/"不关联"))
import app,deliberation as D,library as L,models as M,council as C,continuation as K,materials
L.init()
D.setup()
actual=M.neon_stream
def deny(*a,**kw):raise AssertionError('offline')
M.spawn_orig=M.spawn
M.spawn=M.run=deny
app.pool.submit=lambda fn,*a:fn(*a)
M.quota=lambda who:dict(remaining={"5小时":98,"周":99},at=L.now())
def dry(who,prompt,schema,**opts):
    if schema==D.RESULT:
        return dict(summary=who,grounds=[],alternative='',weakness='',questions=[],missing=[])
    if schema==C.DRAFT:return dict(summary='模拟执笔',draft='内部测试稿',anchors=[],gaps=[])
    if schema==C.BRIEF:return dict(summary='模拟分析',body='核对',anchors=[],gaps=[])
    if schema==M.review_schema:return dict(summary='模拟复核',issues=[])
    if schema==C.RED_SCHEMA:return dict(summary='质证',issues=[],checks=['测试'],keywords=[])
    raise AssertionError(schema)
M.invoke=dry
def example():
    p=home/('模拟'+L.uid())
    p.mkdir()
    f=p/'依据.txt'
    f.write_text('测试依据')
    os.utime(f,(time.time()-90,)*2)
    cid=L.register(str(p));L.scan(cid)
    return cid,f
class Run(u.TestCase):
    def pending(self,attach=True):
        cid,f=example()
        def err(who,prompt,schema,**opts):
            if schema==M.review_schema:raise RuntimeError('模拟红队中断')
            return dry(who,prompt,schema,**opts)
        with patch.object(M,'invoke',err):
            data=dict(cid=cid,goal='起草',title='内部测试',mode='dual',task='write',scope=materials.SCOPE)
            data.update(dict(paths=[f.name]) if attach else dict(source='测试依据'))
            i=app.dispatch('review',data)['id']
            job=app.job(cid,i)
            self.assertTrue(job['state']=='未完成' and '模拟红队中断' in job['step'],job['step'])
        return cid,f,i
    def test_reuse(self):
        for attach in (True,False):
            cid,f,i=self.pending(attach)
            with patch.object(M,'invoke',side_effect=dry) as model:
                j=app.dispatch('resume',dict(cid=cid,id=i))
            out=app.job(cid,j['id'])
            self.assertEqual(out['state'],'已完成',out['step'])
            self.assertEqual(model.call_count,1)
            self.assertTrue(out['result']['reviewed'])
            self.assertEqual([x.get('reusedFrom') for x in out['history'] if x.get('result')],[i,i,None])
            self.assertFalse(app.dispatch('check',dict(cid=cid,id=j['id']))['blockers'])
            self.assertEqual(K.metrics(cid)['roles']['agy']['reused'],1)
            with self.assertRaises(ValueError):app.dispatch('resume',dict(cid=cid,id=i))
            self.assertEqual(app.job(cid,i)['state'],'未完成')
    def test_changed(self):
        cid,f,i=self.pending()
        with self.assertRaises(ValueError):app.dispatch('resume',dict(cid=cid,id=i,draft='改写'))
        other,_=example()
        with self.assertRaises(ValueError):app.dispatch('resume',dict(cid=other,id=i))
        stamp=f.stat().st_mtime_ns
        f.write_text('测试更新')
        os.utime(f,ns=(stamp,stamp))
        with self.assertRaises(ValueError):app.dispatch('resume',dict(cid=cid,id=i))
    def test_partial(self):
        cid,f=example()
        delay=threading.Event()
        def slow(w,p,s,**o):
            if w=='agy':delay.wait(3)
            return dry(w,p,s)
        with patch.object(M,'invoke',slow):
            j=app.dispatch('grillstart',dict(cid=cid,goal='比较A与B',scope=materials.SCOPE,paths=[f.name]))
            def read():
                return app.dispatch('grillstatus',dict(cid=cid,id=j['id']))
            with self.assertRaises(ValueError):app.dispatch('grillstatus',dict(cid='',id=j['id']))
            for k in range(100):
                status=read()
                if 'codex' in status['answers']:break
                time.sleep(.02)
            self.assertEqual(list(status['answers']),['codex'],status)
            self.assertFalse(status['done'] or status['reviewed'])
            f.write_text("依据已更新")
            delay.set()
            for k in range(100):
                status=read()
                if status['done']:break
                time.sleep(.02)
            self.assertTrue(status['done'])
            self.assertIn('变化',status['state'])
            self.assertEqual(len(status['answers']),2)
            self.assertFalse(status['reviewed'])
    def test_neon(self):
        init='print(\'{"event":"init"}\',flush=True)\n'
        ack='print(\'{"event":"step_update","step_update":{"step_type":"user_input","state":"DONE"}}\',flush=True)\n'
        result='print(\'{"event":"result","result":{"status":"SUCCESS"}}\',flush=True)\n'
        wait='import sys,time\ntime.sleep(3)\n'
        inp='import sys\nassert len(sys.stdin.readline().strip())==150000\n'
        def play(program,t=2):
            with patch.object(M,'spawn',M.spawn_orig):
                return actual([sys.executable,'-B','-c',program],home,'测'*150000+'\n',t)
        self.assertEqual(len(play(init+inp+ack+result+'assert not sys.stdin.read()').splitlines()),3)
        with self.assertRaisesRegex(RuntimeError,'初始化'):play(wait,.3)
        with self.assertRaisesRegex(RuntimeError,'未确认'):play(init+inp+wait,.3)
        with self.assertRaisesRegex(RuntimeError,'未确认'):play(init+inp+result)
        with self.assertRaisesRegex(RuntimeError,'重复初始化'):play(init+inp+init)
        with self.assertRaises(subprocess.TimeoutExpired):play(init+inp+ack+wait,.3)
    def test_fourth(self):
        cid,f=example()
        for n in range(4):
            L.note(cid,'待决','〔重大〕事项'+str(n))
        b=app.dispatch('brief',dict(cid=cid))
        self.assertEqual(len(b['topDecisions']),3)
        self.assertEqual(len(b['pending']),4)
        i=app.dispatch('review',dict(cid=cid,mode='dual',task='write',goal='起草',source='测试依据',scope=materials.SCOPE))['id']
        c=app.dispatch('check',dict(cid=cid,id=i))
        self.assertEqual(len(c['impacts']),4,c)
        self.assertTrue(c['blockers'])
if __name__=='__main__':u.main(verbosity=2)
