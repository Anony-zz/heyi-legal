"""Mac user domain only. Existing non-LexCouncil skills are never overwritten."""

from pathlib import Path
import os, shutil, subprocess, plistlib, sys

os.umask(0o077)
home = Path.home()
root = home / "Library/Application Support/LexCouncil"
base = root / "程序"
orig = Path(__file__).resolve().parent
name = "local.lexcouncil.workbench"
plist = home / "Library/LaunchAgents" / (name + ".plist")
domain = "gui/" + str(os.getuid())
skills = [home / x / "lex-council" for x in (".codex/skills", ".gemini/config/skills")]


def stop():
    subprocess.run(
        ["/bin/launchctl", "bootout", domain + "/" + name], capture_output=True
    )


if "--stop" in sys.argv:
    stop()
    if plist.exists():
        plist.rename(root / (name + ".disabled"))
    for path in skills:
        if path.is_symlink() and path.resolve() == base / "lex-council":
            path.unlink()
    print("已停止服务并撤销入口。本地资料保留。")
    sys.exit()
for p in skills:
    if (p.exists() or p.is_symlink()) and p.resolve() != base / "lex-council":
        raise SystemExit("同名技能已存在，请检查 " + str(p))
if sys.platform != "darwin" or sys.version_info < (3, 11):
    raise SystemExit("请使用 macOS 与 Python 3.11 或更新版本")
base.mkdir(parents=True, exist_ok=True)
(base / "python-path").write_text(sys.executable)
if plist.exists():
    stop()
for f in (
    "app.py",
    "models.py",
    "library.py",
    "合议",
    "index.html",
    "style.css",
    "board.js",
):
    shutil.copy2(orig / f, base / f)
(base / "合议").chmod(0o700)
skill = base / "lex-council"
(skill / "agents").mkdir(parents=True, exist_ok=True)
shutil.copy2(orig / "SKILL.md", skill / "SKILL.md")
shutil.copy2(orig / "openai.yaml", skill / "agents" / "openai.yaml")
for p in skills:
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.is_symlink():
        p.symlink_to(base / "lex-council", target_is_directory=True)
plist.parent.mkdir(exist_ok=True)
cfg = dict(
    Label=name,
    ProgramArguments=[sys.executable, "-B", str(base / "app.py"), "serve"],
    RunAtLoad=True,
    KeepAlive=True,
    ThrottleInterval=15,
    WorkingDirectory=str(base),
    StandardErrorPath=str(root / "服务错误.log"),
    EnvironmentVariables={
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin:"
        + str(home / ".local/bin"),
        "LANG": "en_US.UTF-8",
    },
)
if os.environ.get("LEX_SYNC"):
    cfg["EnvironmentVariables"]["LEX_SYNC"] = str(
        Path(os.environ["LEX_SYNC"]).expanduser().resolve()
    )
plist.write_bytes(plistlib.dumps(cfg))
subprocess.run(["/bin/launchctl", "bootstrap", domain, str(plist)], check=True)
print("已安装在", root)
print("浏览器访问 http://127.0.0.1:17641/")
try:
    import pypdf
except ImportError:
    print("当前环境没有 pypdf，PDF 暂仅可检索文件名。详见 README。")
