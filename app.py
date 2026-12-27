"""LexCouncil local service and command line. Bind to loopback only."""

from library import (
    DATA,
    PORT,
    URL,
    SYNC,
    Path,
    contextlib,
    db,
    dump,
    files,
    get,
    guard,
    info,
    init,
    json,
    cache,
    catalog,
    os,
    lock,
    mirror,
    note,
    now,
    organize,
    put,
    re,
    register,
    related,
    remind,
    rows,
    scan,
    settle,
    threading,
    time,
    uid,
)
import http.server as http, models, sys, urllib.request, urllib.error, secrets, concurrent.futures

APP = Path(__file__).resolve().parent
TOKEN = secrets.token_urlsafe(32)
pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
statuslock = threading.Lock()


def refresh():
    if statuslock.acquire(False):
        try:
            for k, v in models.quotas().items():
                put(k, v)
        finally:
            statuslock.release()


def later(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def checks(cid):
    a = info(cid)
    return dict(
        blockers=a["blockers"], change=len(a["changed"]), waiting=len(a["pending"])
    )


def job(cid, i):
    with db() as c:
        data = rows(c, "select * from jobs where cid=? and id=?", cid, i)
        guard(data, "未找到本案任务")
    j = data[0]
    for k in ["packet", "history", "result"]:
        j[k] = json.loads(j[k])
    return j


def process(cid, i):
    h = []

    def track(step, details=None):
        if details:
            h.append(dict(time=now(), step=step, **details))
            if "quota" in details:
                for k, m in models.MODEL.items():
                    if m == details["model"]:
                        put(k, details["quota"])
        with db() as c:
            c.execute(
                "update jobs set state='执行中',step=?,history=? where id=?",
                (step, dump(h), i),
            )

    try:
        with lock:
            track("准备审查")
            packet = job(cid, i)["packet"]
        result = models.consult(packet, track)
        with lock, db() as c:
            for x in result["pending"]:
                desc = f"〔{x['level']}〕{x['problem']}\n影响：{x['impact']}\n依据：{x['source'] or '待核'}\n建议：{x['replacement'] or '待核'}"
                if x.get("debate"):
                    desc += "\n" + x["debate"]
                if not c.execute(
                    "select 1 from notes where cid=? and kind='待决' and done=0 and body=?",
                    (cid, desc),
                ).fetchone():
                    c.execute(
                        "insert into notes(id,cid,kind,body,stamp) values(?,?,'待决',?,?)",
                        (uid(), cid, desc, now()),
                    )
            c.execute(
                "update jobs set state='已完成',stamp=?,step=?,result=? where id=?",
                (now(), result["summary"], dump(result), i),
            )
    except Exception as e:
        reason = (
            str(e)
            if type(e) in (ValueError, RuntimeError)
            else (
                "请求超时"
                if isinstance(e, models.sp.TimeoutExpired)
                else "客户端返回异常或不完整"
            )
        )
        with db() as c:
            c.execute(
                "update jobs set state='未完成',step=?,stamp=? where id=?",
                (reason[:180], now(), i),
            )
    with contextlib.suppress(Exception):
        mirror(cid)


def start(cid, d):
    packet = {
        k: d.get(k, "").strip()
        for k in ["lead", "goal", "source", "draft", "decisions"]
    }
    guard(
        packet["lead"] in models.MODEL
        and all(packet[k] for k in ["source", "draft", "goal"]),
        "请输入本案依据、目标及文稿",
    )
    guard(len(dump(packet)) < 100000, "请按争点切分材料")
    guard(
        d.get("scope") == "仅本案已授权材料", "跨案内容不能直接提交，先经律师逐项确认"
    )
    title = d.get("title", "").strip()[:60] or "法律文书复核"
    with lock, db() as c:
        guard(not get(c, cid)["arch"], "历史库仅用于本地检索")
        guard(
            not c.execute(
                "select 1 from jobs where cid=? and state in ('排队中','执行中')",
                (cid,),
            ).fetchone(),
            "本案已有任务在运行",
        )
        i = uid()
        c.execute(
            "insert into jobs(id,cid,title,lead,state,step,stamp,packet) values(?,?,?,?,'排队中','等候复核',?,?)",
            (i, cid, title, packet["lead"], now(), dump(packet)),
        )
    pool.submit(process, cid, i)
    return {"id": i}


def export(cid, i, mode, confirm):
    with lock:
        scan(cid)
        j = job(cid, i)
        a = info(cid)
        guard(j["state"] == "已完成", "复核尚未完成")
        external = mode == "对外材料"
        if external:
            guard(not a["blockers"], "禁止对外生成：" + "、".join(a["blockers"])[:260])
            guard(
                a["jobs"][0]["id"] == i and not j["result"]["pending"],
                "仅最新无待决复核稿可以生成对外副本，处理后请按修订稿重新双审",
            )
            guard(confirm == "我已核准本版", "需要律师核准该版")
        else:
            guard(mode == "内部材料", "目录无效")
        folder = Path(a["case"]["path"]) / mode
        guard(folder.resolve() == folder, "请排查目录别名或软链接")
        folder.mkdir(exist_ok=True)
        name = re.sub("[^一-鿿A-Za-z0-9 _-]", "", j["title"])[:38] or "审阅稿"
        target = folder / (name + "_" + time.strftime("%Y%m%d_%H%M%S") + ".md")
        body = j["result"]["draft"]
        if not external:
            body = (
                "# 内部审阅稿 · 不可直接对外\n\n"
                + ("\n".join(a["blockers"]) or "请核对审批状态")
                + "\n\n"
                + body
            )
        with target.open("x") as f:
            f.write(body)
        with db() as c:
            s = target.stat()
            c.execute(
                "insert into docs values(?,?,?,?,?,?,?,0)",
                (
                    cid,
                    str(target.relative_to(folder.parent)),
                    f"{s.st_mtime_ns}:{s.st_size}",
                    s.st_size,
                    "文本",
                    body,
                    now(),
                ),
            )
        note(cid, "整理记录", "已生成 " + str(target.relative_to(folder.parent)))
        return dict(path=str(target))


def dispatch(action, d):
    cid = d.get("cid", "")
    if action == "list":
        return dict(
            cases=catalog(),
            quota={w: cache(w) for w in models.MODEL},
            refreshing=statuslock.locked(),
        )
    if action == "register":
        guard(
            bool(d["path"].strip()) and Path(d["path"]).expanduser().is_absolute(),
            "请输入完整路径",
        )
        i = register(d["path"], d.get("name", ""), d.get("archive", False))
        later(scan, i)
        return dict(id=i)
    if action == "quota":
        later(refresh)
        return {"ok": True}
    with db() as c:
        a = get(c, cid)
    if action == "info":
        return info(cid)
    if action == "brief":
        scan(cid)
        remind()
        r = info(cid, True)
        if not r["due"]:
            return dict(
                due=False,
                blockers=r["blockers"],
                pending=r["pending"],
                experience=[
                    x for x in r["notes"] if x["kind"] == "经验候选" and not x["done"]
                ],
            )
        return dict(
            due=True,
            case=a["name"],
            blockers=r["blockers"],
            notes=r["notes"][:12],
            pending=r["pending"],
            changed=r["changed"][:30],
            recent=r["jobs"][:3],
            prefs=r["prefs"],
            relatedCount=len(related(cid)),
        )
    if action == "files":
        return files(cid, d.get("q", ""), d.get("across", False))
    if action == "related":
        return related(cid, d.get("q", ""))
    if action == "job":
        return job(cid, d["id"])
    if action == "check":
        scan(cid)
        return checks(cid)
    if action == "scan":
        scan(cid)
    elif action == "sync":
        guard(
            (SYNC / ".stfolder").is_dir() and Path(a["path"]).is_relative_to(SYNC),
            "请先核对 Syncthing 同步根目录",
        )
        with db() as c:
            c.execute(
                "update cases set sync=? where id=?", (int(bool(d["enabled"])), cid)
            )
        mirror(cid)
    elif action == "ack":
        with db() as c:
            for path in d["paths"]:
                c.execute(
                    "update docs set unread=0 where cid=? and path=? and changed<=?",
                    (cid, path, d["asof"]),
                )
    elif action == "note":
        return {"id": note(cid, d["kind"], d["body"])}
    elif action == "settle":
        with lock:
            settle(cid, d["id"], d["answer"])
    elif action == "review":
        return start(cid, d)
    elif action == "organize":
        organize(cid, d["old"], d["new"])
    elif action == "export":
        return export(cid, d["id"], d["mode"], d.get("confirm"))
    else:
        raise ValueError("未知命令")
    return {"ok": True}


class Handler(http.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, status, body, mime="application/json"):
        data = (dump(body) if mime == "application/json" else body).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; form-action 'none'; base-uri 'none'",
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        return (
            self.headers.get("Host") == URL[7:]
            and self.headers.get("Origin", URL) == URL
            and self.headers.get("Sec-Fetch-Site", "none") in ("same-origin", "none")
        )

    def do_GET(self):
        top = (
            self.headers.get("Host") == URL[7:]
            and self.headers.get("Sec-Fetch-Mode") == "navigate"
            and self.path == "/"
        )
        if not self.allowed() and not top:
            return self.send(403, {})
        route = self.path.split("?")[0]
        if route == "/health":
            return self.send(200, dict(service="LexCouncil", version=1))
        if route not in ["/", "/style.css", "/board.js"]:
            return self.send(404, {})
        text = (APP / ("index.html" if route == "/" else route[1:])).read_text()
        self.send(
            200,
            text.replace("LEX_TOKEN", TOKEN),
            {
                "/": "text/html",
                "/style.css": "text/css",
                "/board.js": "text/javascript",
            }[route],
        )

    def do_POST(self):
        if not self.allowed() or self.headers.get("X-Lex-Key") != TOKEN:
            return self.send(403, {})
        try:
            n = int(self.headers.get("Content-Length", 0))
            guard(0 < n < 1400000, "请求过大")
            d = json.loads(self.rfile.read(n))
            self.send(200, dispatch(self.path[1:], d))
        except (KeyError, ValueError, OSError) as e:
            self.send(400, dict(error=str(e)[:300]))
        except Exception as e:
            self.send(500, dict(error="操作未完成，请检查本地服务 " + type(e).__name__))


def monitor():
    count = 0
    while True:
        for a in catalog():
            if not a["arch"] or count % 60 == 0:
                with contextlib.suppress(Exception):
                    scan(a["id"])
        with contextlib.suppress(Exception):
            remind()
        count += 1
        time.sleep(45)


def serve():
    server = http.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    init()
    with db() as c:
        c.execute(
            "update jobs set state='未完成',step='服务重启，未自动重发' where state in ('排队中','执行中')"
        )
    (DATA / "session").write_text(TOKEN)
    later(monitor)
    later(refresh)
    server.serve_forever()


def cli():
    action = sys.argv[1] if len(sys.argv) > 1 else "list"
    if action == "open":
        models.sp.run(["open", URL])
        return
    d = json.load(sys.stdin) if "--json" in sys.argv else {}
    if len(sys.argv) > 2 and not sys.argv[2].startswith("-"):
        d["cid"] = sys.argv[2]
    if len(sys.argv) > 3 and not sys.argv[3].startswith("-"):
        d["q" if action == "files" else "id"] = sys.argv[3]

    def post(k, p):
        req = urllib.request.Request(
            URL + "/" + k,
            data=dump(p).encode(),
            headers={"X-Lex-Key": (DATA / "session").read_text()},
        )
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            req, timeout=160
        ) as r:
            return json.load(r)

    if action == "review" and os.getenv("LC_COUNCIL_CHILD"):
        raise ValueError("复核方不能转派")
    out = post(action, d)
    if action == "review" and "--wait" in sys.argv:
        print("任务编号 " + out["id"], file=sys.stderr, flush=True)
        while True:
            out = post("job", dict(cid=d["cid"], id=out["id"]))
            if out["state"] not in ("执行中", "排队中"):
                break
            time.sleep(3)
    print(dump(out))


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"]:
        serve()
    else:
        try:
            cli()
        except urllib.error.HTTPError as e:
            sys.exit(e.read().decode())
        except Exception as e:
            sys.exit("未完成：" + str(e))
