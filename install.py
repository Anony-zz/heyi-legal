"""Per-user macOS installer. The public package never edits global user instructions."""
from pathlib import Path
import os
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

SOURCE = Path(__file__).resolve().parent
LABEL = "local.lexcouncil.workbench"
DOMAIN = "gui/" + str(os.getuid())
FILES = """app.py models.py library.py council.py materials.py reading.py read_ocr.swift
read_gate.py continuation.py deliberation.py delivery.py ideas.py meter.py public_search.py
document_check.py document_cli.py legal_word.py word_changes.py index.html style.css board.js
合议 文书 余量""".split()
SKILLS = {
    "lex-council": {"SKILL.md":"SKILL.md", "agents/openai.yaml":"openai.yaml", "交付规范.md":"交付规范.md"},
    "decision-grill": {"SKILL.md":"decision-grill.md", "agents/openai.yaml":"decision-grill.yaml"},
}


def populate(stage):
    for name in FILES:
        shutil.copyfile(SOURCE / name, stage / name)
        (stage / name).chmod(0o700 if name in ("合议", "文书", "余量") else 0o600)
    for skill, parts in SKILLS.items():
        (stage / skill / "agents").mkdir(parents=True)
        for dest, src in parts.items():
            shutil.copyfile(SOURCE / src, stage / skill / dest)
    (stage / "python-path").write_text(sys.executable + "\n")


def preflight(stage):
    with tempfile.TemporaryDirectory(dir=stage.parent) as folder:
        env = {**os.environ, "LEX_HOME":folder, "LEX_SYNC":folder+"/inactive"}
        subprocess.run([sys.executable, "-E", "-s", "-B", "-c",
            "import app,docx,lxml,pypdf,ideas,word_changes,document_cli,public_search;"
            "app.init();app.deliberation.setup()"], cwd=stage, env=env, check=True)


def database(root, backup=None):
    path = root / "本机记录/案件.sqlite3"
    if not path.is_file():
        return
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
        if (("jobs" in tables and db.execute(
                "select 1 from jobs where state in ('执行中','排队中') limit 1").fetchone())
                or ("deliberations" in tables and db.execute(
                "select 1 from deliberations where done=0 limit 1").fetchone())):
            raise SystemExit("仍有任务在运行，请等任务结束再安装或停用。")
        if backup is not None:
            out = sqlite3.connect(backup / "案件.sqlite3")
            try:
                db.backup(out)
                if out.execute("pragma quick_check").fetchone()[0] != "ok":
                    raise RuntimeError("数据库备份未通过检查")
            finally:
                out.close()
    finally:
        db.close()


def config(home, base, root, prior):
    env = {"LANG":"en_US.UTF-8", "PATH":"/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin:"+str(home/".local/bin")}
    sync = os.environ.get("LEX_SYNC", prior.get("EnvironmentVariables",{}).get("LEX_SYNC"))
    if sync:
        env["LEX_SYNC"] = str(Path(sync).expanduser().resolve())
    return dict(Label=LABEL, ProgramArguments=[sys.executable,"-E","-s","-B",str(base/"app.py"),"serve"],
                RunAtLoad=True, KeepAlive=True, ThrottleInterval=15, WorkingDirectory=str(base),
                StandardErrorPath=str(root/"服务错误.log"), EnvironmentVariables=env)


def launch(*args, required=True):
    return subprocess.run(["/bin/launchctl",*args],capture_output=True,check=required).returncode


def apply(home, stop=False):
    root = home / "Library/Application Support/LexCouncil"
    base = root / "程序"
    plist = home / "Library/LaunchAgents" / (LABEL + ".plist")
    links = {home/d/name:base/name for name in SKILLS for d in (".codex/skills",".gemini/config/skills")}
    if base.is_symlink() or plist.is_symlink() or root.is_symlink():
        raise SystemExit("安装位置是符号链接，请先核对。")
    old = plist.read_bytes() if plist.exists() else None
    prior = plistlib.loads(old) if old else {}
    if old and (prior.get("Label")!=LABEL or str(base/"app.py") not in prior.get("ProgramArguments",[])):
        raise SystemExit("存在同名但来源不明的启动项，未改动。")
    database(root)
    def unload():
        if launch("print",DOMAIN+"/"+LABEL,required=False)==0:
            if not old:
                raise SystemExit("发现未识别的同名服务，未改动。")
            launch("bootout",DOMAIN+"/"+LABEL)
            return True
        return False
    if stop:
        unload()
        if old:
            os.replace(plist,root/(LABEL+"."+str(time.time_ns())+".disabled"))
        for p,dest in links.items():
            if p.is_symlink() and p.resolve()==dest.resolve():
                p.unlink()
        print("已停用服务和技能入口。本机记录与程序保留。")
        return
    for p,dest in links.items():
        if (p.is_symlink() or p.exists()) and not (p.is_symlink() and p.resolve()==dest.resolve()):
            raise SystemExit("已有同名技能，未覆盖 "+str(p))
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    plist.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root,prefix="安装-") as temp:
        stage = Path(temp)/"程序"
        stage.mkdir(mode=0o700)
        populate(stage)
        preflight(stage)
        cfg = config(home, base, root, prior)
        backup = None
        if base.exists() or old or (root/"本机记录/案件.sqlite3").exists():
            parent = root/"程序备份"
            parent.mkdir(mode=0o700,exist_ok=True)
            backup = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d %H%M%S 升级前 "),dir=parent))
            if old:
                (backup/plist.name).write_bytes(old)
        created = []
        installed = False
        was_running = unload()
        try:
            database(root,backup)
            if base.exists():
                base.rename(backup/"程序")
            stage.rename(base)
            installed = True
            for p,dest in links.items():
                p.parent.mkdir(parents=True,exist_ok=True)
                if not p.is_symlink():
                    p.symlink_to(dest,target_is_directory=True)
                    created.append(p)
            plist.write_bytes(plistlib.dumps(cfg))
            launch("bootstrap",DOMAIN,str(plist))
        except BaseException:
            for p in created:
                if p.is_symlink() and p.resolve()==links[p].resolve():
                    p.unlink()
            if installed:
                base.rename(stage)
            if backup and (backup/"程序").is_dir():
                (backup/"程序").rename(base)
            if old:
                plist.write_bytes(old)
                if was_running:
                    launch("bootstrap",DOMAIN,str(plist),required=False)
            else:
                plist.unlink(missing_ok=True)
            raise
        if backup:
            print("升级前备份",backup)
    print("已安装合议 v1.8.0。工作台 http://127.0.0.1:17641/")
    print("云端审阅会使用相应账号的额度。请先确认模型权限、材料范围与使用授权。")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.platform!="darwin" or sys.version_info < (3,11):
        raise SystemExit("需要 macOS 与 Python 3.11 或更新版本。")
    if sys.argv[1:] not in ([],["--stop"]):
        raise SystemExit("用法：python install.py [--stop]")
    apply(Path.home(),"--stop" in sys.argv)
