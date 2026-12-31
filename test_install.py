"""Offline clean-install, upgrade and rollback tests. Never invoke launchctl."""
import os,sys,sqlite3,tempfile,unittest,plistlib,subprocess
from pathlib import Path
from unittest.mock import patch
import install

class Install(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()/"Example Home"
        self.root=self.home/"Library/Application Support/LexCouncil"
        self.base=self.root/"程序"
        self.plist=self.home/"Library/LaunchAgents"/(install.LABEL+".plist")
        self.link=self.home/".codex/skills/lex-council"
        mock=patch.object(install,'launch',side_effect=lambda *a,**k:1 if a[0]=='print' else 0)
        self.launch=mock.start()
        self.addCleanup(mock.stop)
    def test_clean(self):
        install.apply(self.home)
        self.assertFalse((self.root/"本机记录").exists())
        self.assertTrue(self.link.is_symlink())
        self.assertTrue((self.home/".gemini/config/skills/decision-grill/SKILL.md").is_file())
        for name in ("合议","文书","余量"):
            self.assertTrue(os.access(self.base/name,os.X_OK))
        env=dict(os.environ,HOME=str(self.home),LEX_HOME=str(self.root),LC_COUNCIL_CHILD="")
        self.assertIn("未知",subprocess.check_output([str(self.base/"余量"),"--cached"],env=env,text=True))
        install.apply(self.home,True)
        self.assertFalse(self.link.is_symlink() or self.plist.exists())
    def test_upgrade(self):
        self.base.mkdir(parents=True)
        (self.base/"old").write_text("v1")
        data=self.root/"本机记录"
        data.mkdir()
        path=data/"案件.sqlite3"
        with sqlite3.connect(path) as c:
            c.executescript("create table jobs(state text);insert into jobs values('已完成')")
        install.apply(self.home)
        backup=next((self.root/"程序备份").iterdir())
        self.assertEqual((backup/"程序/old").read_text(),"v1")
        for p in (path,backup/"案件.sqlite3"):
            with sqlite3.connect(p) as c:
                self.assertEqual(c.execute('select state from jobs').fetchone()[0],"已完成")
        with sqlite3.connect(path) as c:c.execute("insert into jobs values('执行中')")
        with self.assertRaises(SystemExit):install.apply(self.home)
    def test_conflict(self):
        self.link.mkdir(parents=True)
        with self.assertRaises(SystemExit):install.apply(self.home)
        self.assertTrue(self.link.is_dir())
        self.launch.assert_not_called()
    def test_rollback(self):
        self.base.mkdir(parents=True)
        (self.base/"previous").write_text("old")
        self.launch.side_effect=[1,RuntimeError("failed")]
        with self.assertRaises(RuntimeError):install.apply(self.home)
        self.assertTrue((self.base/"previous").exists())
        self.assertFalse(self.link.is_symlink() or self.plist.exists())

if __name__=="__main__":unittest.main()
