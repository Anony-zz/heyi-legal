"""Account status only. The cached footer is exclusively for the Gemini group."""
import argparse
import datetime as dt
import fcntl
import json
import os
import shutil
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time

AGY = shutil.which("agy") or "/Applications/Gemini.app/Contents/Helpers/agy"
DATA = Path(os.environ.get("LEX_HOME", Path.home() / "Library/Application Support/LexCouncil")) / "本机记录"
CACHE = DATA / "反重力余量.json"
DIRTY = DATA / "反重力调用标记"
LOCK = DATA / "余量刷新锁"
TTL = 120
LOW = 15
BACKOFF = 15
LIMITS = {"Five Hour Limit Remaining": "5小时", "Weekly Limit Remaining": "周"}
GEMINI_GROUP = "Gemini Models"
OPUS_GROUP = "Claude and GPT models"
UNKNOWN = "额度未知，请检查登录或网络"


def failure(message=UNKNOWN):
    return {"at": int(time.time()), "remaining": {}, "error": message}


def _deadline(s):
    # Keep the absolute instant in storage, formatting in the host timezone only at display.
    d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    if d.tzinfo is None or d.utcoffset() != dt.timedelta(0):
        raise ValueError("额度窗口缺少 UTC 时间")
    return d.timestamp()


def parse(payload, group=GEMINI_GROUP):
    if group not in (GEMINI_GROUP, OPUS_GROUP):
        return failure()
    if payload.get("status") != "SUCCESS" or not isinstance(payload.get("response"), str):
        return failure()
    values, resets, seen = {}, {}, set()
    for line in payload["response"].splitlines():
        fields = [f.strip() for f in line.split("\t")]
        if len(fields) < 2 or fields[0] != group or fields[1] not in LIMITS:
            continue
        key = LIMITS[fields[1]]
        if key in seen:
            return failure("额度窗口重复，当前余量未知")
        seen.add(key)
        if len(fields) < 4 or not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]+)?%", fields[2]):
            continue
        try:
            value = float(fields[2][:-1])
            # An unused Claude window can report 100% with an empty reset.
            # Accept this on a fresh read only. Never reuse it as a Gemini snapshot.
            if group == OPUS_GROUP and value == 100 and not fields[3]:
                values[key], resets[key] = value, None
            elif 0 <= value <= 100 and _deadline(fields[3]) > time.time():
                values[key], resets[key] = value, fields[3]
        except (ValueError, OSError, OverflowError):
            continue
    if len(values) != 2:
        # Never let a partial response authorize a model invocation.
        return dict(failure("额度窗口不全或已过期"), partial=values, reset=resets)
    return {"at": int(time.time()), "remaining": values, "reset": resets}


def _query(group=GEMINI_GROUP):
    env = {k: os.environ[k] for k in ("HOME", "TMPDIR", "USER", "LOGNAME", "PATH",
            "SHELL", "__CF_USER_TEXT_ENCODING") if k in os.environ}
    env.update(LC_COUNCIL_CHILD="1", LANG="en_US.UTF-8")
    with tempfile.TemporaryDirectory(dir=DATA) as scratch:
        r = subprocess.run([AGY, "usage", "--json"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=scratch,
                           timeout=20, env=env, start_new_session=True, check=True)
    return parse(json.loads(r.stdout), group)


def opus_quota():
    """Live, separate from Gemini's cache and from Codex's account."""
    try:
        DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
        return _query(OPUS_GROUP)
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return failure()


def _generation():
    try:
        return DIRTY.stat().st_mtime_ns
    except FileNotFoundError:
        return 0


def _read():
    try:
        data = json.loads(CACHE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("snapshot"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def _store(data):
    f = tempfile.NamedTemporaryFile(mode="w", dir=DATA, encoding="utf-8", delete=False)
    try:
        with f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(f.name, CACHE)
    finally:
        Path(f.name).unlink(missing_ok=True)


def _valid(s):
    try:
        return (isinstance(s["at"], int) and 0 < s["at"] <= time.time()
                and set(s["remaining"]) == {"周", "5小时"}
                and all(type(v) in (int, float) and 0 <= v <= 100
                        and _deadline(s["reset"][k]) > time.time()
                        for k, v in s["remaining"].items()))
    except (TypeError, KeyError, ValueError, AttributeError, OverflowError, OSError):
        return False


def _current(data, force_since=0):
    if not data or data.get("generation") != _generation():
        return None
    finished = data.get("finished", 0)
    if type(finished) is not int or finished < force_since or finished > time.time_ns():
        return None
    s = data["snapshot"]
    if s.get("error") and not s.get("remaining"):
        if time.time_ns() - finished < BACKOFF * 10**9:
            return s
    elif _valid(s) and time.time() - s["at"] < TTL:
        return s
    return None


def peek():
    """Read only. Never present a stale/partial result as usable quota."""
    try:
        return _current(_read()) or failure("余量尚未刷新")
    except OSError:
        return failure()


def fetch(force=False):
    """Model preflight. Concurrent forced calls share the same in-flight request."""
    since = time.time_ns() if force else 0
    try:
        result = _current(_read(), since)
        if result:
            return result
        DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+b") as lock:
            end = time.monotonic() + 23
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= end:
                        return failure("额度查询仍在进行")
                    time.sleep(0.05)
            old = _read()
            result = _current(old, since)
            if result:
                return result
            before = _generation()
            try:
                result = _query()
            except subprocess.TimeoutExpired:
                result = failure("额度查询超时")
            except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
                result = failure()
            data = dict(generation=before, finished=time.time_ns(), snapshot=result)
            if _valid(result):
                data["last"] = result
            elif _valid(old.get("last")):
                data["last"] = old["last"]
            _store(data)
            return _current(data) or failure("模型调用已结束，余量待重新查询")
    except (OSError, TypeError, ValueError):
        return failure()


def _warm():
    """The worker acquires the same file lock as blocking callers and rechecks the cache."""
    p = subprocess.Popen([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--warm"],
                         cwd=DATA, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    threading.Thread(target=p.wait, daemon=True).start()


def invalidate():
    """After a Neon invocation, even on timeout. Never delay or break a completed job."""
    try:
        DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
        DIRTY.touch(mode=0o600)
        _warm()
    except (OSError, RuntimeError):
        pass


def _local(stamp):
    d = dt.datetime.fromtimestamp(stamp)
    today = dt.date.today()
    if d.date() == today:
        return d.strftime("%H:%M:%S")
    return d.strftime("%m-%d %H:%M" if d.year == today.year else "%Y-%m-%d %H:%M")


def display(snapshot, label=""):
    values = snapshot.get("remaining") or snapshot.get("partial") or {}
    parts = []
    for key, title in (("5小时", "5小时"), ("周", "本周")):
        item = title + "未知"
        if key in values:
            ts = _deadline(snapshot["reset"][key])
            if ts > time.time():
                val = values[key]
                item = f"{title} {val:g}%"
                if val <= LOW:
                    item += f"（{_local(ts)} 重置）"
        parts.append(item)
    suffix = label or snapshot.get("error", "")
    if snapshot.get("at"):
        suffix = (_local(snapshot["at"]) + " " + suffix).strip()
    return "反重力余量　" + "｜".join(parts) + ("　" + suffix if suffix else "")


def footer(refresh=False, cached=False):
    data = _read()
    old = data.get("last")
    if cached:
        live = _current(data)
        if live:
            return display(live, "本机缓存" if live.get("remaining") else "缓存查询失败")
        if _valid(old):
            return display(old, "旧读数，未联网")
        return display(failure(), "无有效缓存，未联网")
    if not refresh:
        live = _current(data)
        if live:
            return display(live, "缓存" if live.get("remaining") else "")
        if _valid(old) and data.get("generation") == _generation() and time.time()-old["at"] < 900:
            _warm()
            return display(old, "旧读数，后台刷新中")
    result = fetch(force=refresh)
    return display(result, "实查" if result.get("remaining") else "")


def main():
    parser = argparse.ArgumentParser(description="查询 Gemini 模型组的反重力余量")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--refresh", action="store_true", help="等待最新查询")
    options.add_argument("--cached", action="store_true", help="仅使用本机缓存")
    options.add_argument("--warm", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if os.getenv("LC_COUNCIL_CHILD"):
        return
    if args.warm:
        fetch()
        return
    try:
        print(footer(args.refresh, args.cached))
    except Exception:
        print(display(failure()))


if __name__ == "__main__":
    main()
