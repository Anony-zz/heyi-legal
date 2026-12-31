import unittest
import concurrent.futures as futures
import importlib
import os
from pathlib import Path
import sys
import threading
import time
import tempfile
from unittest.mock import patch
from datetime import datetime, timezone
import stat
import subprocess
BASE = Path(__file__).resolve().parent

def asISO(stamp):
    return datetime.fromtimestamp(stamp,timezone.utc).isoformat().replace('+00:00','Z')

def sample(five="80%",week="37%",five_end=None):
    return {"status":"SUCCESS","response":"\n".join([
        f"Gemini Models\tWeekly Limit Remaining\t{week}\t{asISO(time.time()+86400)}",
        f"Gemini Models\tFive Hour Limit Remaining\t{five}\t{asISO(five_end or time.time()+5432)}",
        f"Gemini Models\tDaily Limit Remaining\t99%\t{asISO(time.time()+86400)}",
        f"Gemini Other\tWeekly Limit Remaining\t1%\t{asISO(time.time()+86400)}",
        f"Gemini Models\tWeekly Limit Used\t100%\t{asISO(time.time()+86400)}"
    ])}

class Usage(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory(dir=BASE,prefix="余量测试")
        self.addCleanup(root.cleanup)
        cfg=patch.dict(os.environ,LEX_HOME=root.name)
        cfg.start()
        self.addCleanup(cfg.stop)
        import meter
        self.m=importlib.reload(meter)
        assert self.m.DATA.is_relative_to(Path(root.name))
        mock=patch.object(self.m,"_query",side_effect=lambda:self.m.parse(sample()))
        self.query=mock.start()
        self.addCleanup(mock.stop)
        mock=patch.object(self.m,"_warm")
        self.warm=mock.start()
        self.addCleanup(mock.stop)

    def test_live_valid(self):
        s=self.m.fetch()
        self.assertEqual(s["remaining"],{"5小时":80.0,"周":37.0})
        self.assertEqual(set(s["reset"]),{"5小时","周"})
        self.assertTrue(s["reset"]["周"].endswith("Z"))
        self.assertEqual(self.m.peek(),s)
        self.assertEqual(stat.S_IMODE(self.m.CACHE.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(self.m.DATA.stat().st_mode),0o700)
        self.assertIn("缓存",self.m.footer())
        self.assertIn("本机缓存",self.m.footer(cached=True))
        self.query.assert_called_once()
        self.warm.assert_not_called()

    def test_zero_low(self):
        s=self.m.parse(sample("0%","15%"))
        line=self.m.display(s)
        self.assertEqual(s["remaining"],{"5小时":0,"周":15})
        self.assertEqual(line.count("重置"),2)
        self.assertIn("5小时 0%",line)
        self.assertIn("本周 15%",line)
        self.assertNotIn("\n",line)
        self.assertIn("5小时 12.5%",self.m.display(self.m.parse(sample("12.5%"))))

    def test_partial_malformed(self):
        for field in ("-1%","110%","99abc","NaN%","%%","88% 10%","0/100",""):
            val=self.m.parse(sample(field))
            self.assertEqual(val["remaining"],{})
            self.assertIn("5小时未知",self.m.display(val))
            self.assertIn("本周 37%",self.m.display(val))
        for field in ["Weekly Limit Used","Monthly Limit Remaining",""]:
            other=sample()
            other["response"]=other["response"].replace("Weekly Limit Remaining",field)
            self.assertFalse(self.m.parse(other)["remaining"])
        bad=sample()
        bad["response"]+="\n"+bad["response"].splitlines()[0]
        self.assertFalse(self.m.parse(bad)["remaining"])
        self.assertFalse(self.m.parse(sample(five_end=time.time()-20))["remaining"])
        self.assertFalse(self.m.parse(dict(sample(),status="ERROR"))["remaining"])

    def test_offline(self):
        self.assertIn("未知",self.m.footer(cached=True))
        self.assertFalse(self.m.DATA.exists())
        self.query.assert_not_called()
        self.warm.assert_not_called()

    def test_new_turn_cannot_reuse_old(self):
        old=self.m.fetch()
        self.m.invalidate()
        self.warm.assert_called_once()
        self.assertFalse(self.m.peek()["remaining"])
        self.assertIn("旧读数",self.m.footer(cached=True))
        self.query.side_effect=lambda:self.m.parse(sample("77%"))
        self.assertIn("5小时 77%",self.m.footer())
        self.assertEqual(self.query.call_count,2)
        self.assertNotEqual(self.m.peek(),old)

    def test_reset_expired(self):
        self.m.fetch()
        d=self.m._read()
        for k in ("last","snapshot"):
            d[k]["reset"]["5小时"]=asISO(time.time()-100)
        self.m._store(d)
        self.assertFalse(self.m.peek()["remaining"])
        self.assertIn("无有效缓存",self.m.footer(cached=True))
        self.assertNotIn("80%",self.m.footer(cached=True))
        self.assertIn("实查",self.m.footer())
        self.assertEqual(self.query.call_count,2)

    def test_stale_refresh(self):
        self.m.fetch()
        d=self.m._read()
        for k in ("last","snapshot"):
            d[k]["at"]-=160
        self.m._store(d)
        self.assertFalse(self.m.peek()["remaining"])
        self.assertIn("旧读数，后台刷新中",self.m.footer())
        self.warm.assert_called_once()
        self.query.assert_called_once()
        self.assertIn("实查",self.m.footer(refresh=True))
        self.assertEqual(self.query.call_count,2)

    def test_timeout(self):
        self.m.fetch()
        self.query.side_effect=subprocess.TimeoutExpired("usage",20)
        self.assertIn("超时",self.m.footer(refresh=True))
        self.assertNotIn("80%",self.m.footer())
        self.assertFalse(self.m.peek()["remaining"])
        self.assertFalse(self.m.fetch()["remaining"])
        self.assertEqual(self.query.call_count,2)
        self.query.side_effect=lambda:self.m.parse(sample("55%"))
        self.assertIn("55%",self.m.footer(refresh=True))

    def test_invalidation_race(self):
        def race():
            self.m.invalidate()
            return self.m.parse(sample())
        self.query.side_effect=race
        self.assertFalse(self.m.fetch()["remaining"])
        self.assertFalse(self.m.peek()["remaining"])

    def test_forced_read_coalescence(self):
        barrier=threading.Barrier(10)
        def request(b):
            barrier.wait()
            return self.m.fetch(force=b)
        def read():
            time.sleep(0.2)
            return self.m.parse(sample())
        self.query.side_effect=read
        with futures.ThreadPoolExecutor(max_workers=10) as pool:
            res=list(pool.map(request,[True,False]*5))
        self.query.assert_called_once()
        self.assertTrue(all(x==res[0] for x in res))

    def test_cli_roles(self):
        cmd=[sys.executable,"-I","-B",str(BASE/"meter.py"),"--cached"]
        self.assertIn("未知",subprocess.check_output(cmd,text=True))
        self.assertEqual("",subprocess.check_output(cmd,text=True,env=dict(os.environ,LC_COUNCIL_CHILD="1")))
        self.assertFalse(self.m.DATA.exists())

if __name__=="__main__": unittest.main(verbosity=2)
