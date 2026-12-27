"""Offline acceptance tests. Run from a clean process. No actual cases or CLI calls."""

import tempfile, os, unittest, time
from pathlib import Path
from unittest.mock import patch

sandbox = tempfile.TemporaryDirectory()
home = Path(sandbox.name).resolve()
os.environ.update(LEX_HOME=str(home / "store"), LEX_SYNC=str(home / "sync"))
import app as A
import models as M

A.init()
A.SYNC.mkdir()
(A.SYNC / ".stfolder").mkdir()


def make(f, s):
    f.write_text(s)
    t = time.time() - 15
    os.utime(f, (t, t))


def args():
    return dict(
        lead="codex",
        source="标题为会谈记录。",
        draft="标题为会谈计录。",
        scope="仅本案已授权材料",
        title="样稿",
        goal="核对",
    )


def finding(level="一般"):
    return dict(
        level=level,
        problem="名称有错字",
        impact="称谓错误",
        source="标题为会谈记录。",
        original="会谈计录",
        replacement="会谈记录",
    )


def respond(vote="同意"):
    return dict(
        summary="核对", positions=[dict(number=1, vote=vote, reason="对应原文")]
    )


def ask(f, votes):
    events = []

    def model(w, p, s):
        events.append(w)
        if len(events) == 1:
            return dict(summary="更正", issues=[f])
        return respond(votes[len(events) - 2])

    return M.consult(args(), lambda *a: None, model), events


class Test(unittest.TestCase):
    def setUp(self):
        self.d = A.SYNC / A.uid()
        self.d.mkdir()
        make(self.d / "证据.txt", "测试文件内容")
        self.i = A.register(self.d)
        A.scan(self.i)

    def do(self, action, **kw):
        return A.dispatch(action, dict(cid=self.i, **kw))

    def runjob(self, findings):
        def fake(w, p, s):
            return (
                dict(summary="核对完成", issues=findings)
                if s == M.review_schema
                else respond()
            )

        with (
            patch.object(M, "quota", return_value=dict(remaining={"5小时": 20})),
            patch.object(M, "invoke", side_effect=fake),
        ):
            key = self.do("review", **args())["id"]
            A.pool.submit(lambda: None).result(timeout=5)
            j = A.job(self.i, key)
            self.assertEqual(j["state"], "已完成", j)
        return key

    def test_auto(self):
        r, c = ask(finding(), ["同意"])
        self.assertEqual(r["edits"], 1)
        self.assertEqual(r["draft"], args()["source"])

    def test_unverified(self):
        f = finding()
        f["source"] = "无来源"
        self.assertTrue(ask(f, ["同意"])[0]["pending"])

    def test_consensus(self):
        self.assertEqual(ask(finding(), ["反对", "同意", "同意"])[0]["edits"], 1)
        self.assertEqual(ask(finding(), ["反对", "反对", "反对"])[0]["pending"], [])

    def test_related(self):
        d = A.SYNC / A.uid()
        d.mkdir()
        make(d / "股权回购合同.txt", "其他客户绝密内容")
        A.register(d, arch=True)
        for v in A.catalog():
            if v["path"] == str(d):
                A.scan(v["id"])
        out = self.do("related", q="股权回购")
        self.assertTrue(out)
        self.assertNotIn("其他客户绝密内容", str(out))

    def test_major(self):
        r, c = ask(finding("重大"), ["同意"])
        self.assertEqual(r["edits"], 0)
        self.assertTrue(r["pending"])

    def test_rounds(self):
        r, c = ask(finding(), ["反对", "同意", "反对", "同意", "反对"])
        self.assertTrue(r["pending"])
        self.assertEqual(r["rounds"], 2)
        self.assertEqual(len(c), 6)

    def test_quota(self):
        for q in [{}, {"周": 0}]:
            with (
                patch.object(M, "quota", return_value={"remaining": q}),
                patch.object(M, "invoke") as inv,
            ):
                with self.assertRaises(RuntimeError):
                    M.consult(args(), lambda *a: None)
                inv.assert_not_called()

    def test_scan(self):
        self.assertTrue(self.do("brief")["due"])
        self.assertFalse(self.do("brief")["due"])
        make(self.d / "反馈.txt", "新到的材料")
        self.assertEqual(len(self.do("brief")["changed"]), 1)
        self.assertEqual(len(self.do("files", q="新到的")), 1)
        self.do("ack", paths=["反馈.txt"], asof=A.now())
        self.assertEqual(len(self.do("info")["changed"]), 0)

    def test_export(self):
        k = self.runjob([])
        with self.assertRaises(ValueError):
            self.do("export", id=k, mode="对外材料")
        p = self.do("export", id=k, mode="对外材料", confirm="我已核准本版")
        self.assertEqual(Path(p["path"]).read_text(), args()["draft"])
        make(self.d / "材料.txt", "新收到")
        with self.assertRaises(ValueError):
            self.do("export", id=k, mode="对外材料", confirm="我已核准本版")

    def test_block(self):
        k = self.runjob([finding("重大")])
        pending = self.do("info")["pending"]
        self.assertTrue(pending)
        with self.assertRaises(ValueError):
            self.do("export", id=k, mode="对外材料", confirm="我已核准本版")
        self.do("settle", id=pending[0]["id"], answer="根据验收材料作调整")
        with self.assertRaises(ValueError):
            self.do("export", id=k, mode="对外材料", confirm="我已核准本版")
        A.remind()
        self.assertTrue(
            [n for n in self.do("info")["notes"] if n["kind"] == "经验候选"]
        )

    def test_sync(self):
        self.do("note", kind="事实", body="核准摘要")
        self.do("note", kind="待决", body="不得同步的讨论")
        self.do("sync", enabled=True)
        buf = (A.SYNC / "内部工作摘要" / self.i / "项目摘要.md").read_text()
        self.assertIn("核准摘要", buf)
        self.assertNotIn("不得同步", buf)
        self.assertEqual(len(list(self.d.iterdir())), 1)

    def test_files(self):
        make(self.d / "存在.txt", "保留")
        for name in ["存在.txt", "../改.txt", "对外材料/改.txt", "output/改.txt"]:
            with self.assertRaises(ValueError):
                self.do("organize", old="证据.txt", new=name)
        self.do("organize", old="证据.txt", new="原始证据/本件.txt")
        self.assertEqual((self.d / "原始证据/本件.txt").read_text(), "测试文件内容")
        self.assertEqual((self.d / "存在.txt").read_text(), "保留")

    def test_across(self):
        d = A.SYNC / A.uid()
        d.mkdir()
        make(d / "另案.txt", "另案专用片段")
        i = A.register(d, arch=True)
        A.scan(i)
        self.assertEqual(self.do("files", q="另案专用片段"), [])
        self.assertTrue(self.do("files", q="另案专用片段", across=True))
        with self.assertRaises(ValueError):
            self.do("review", **dict(args(), scope="其他案件"))


if __name__ == "__main__":
    unittest.main()
