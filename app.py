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
    register,
    related,
    remind,
    rows,
    scan,
    set_client,
    settle,
    threading,
    time,
    uid,
)
import council, materials, delivery, re
import meter, deliberation, continuation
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


def checks(cid, i=None):
    a = info(cid, target=i, verify=True)
    return dict(**a["delivery"], change=len(a["changed"]), waiting=len(a["pending"]),
                counts=a["counts"], topDecisions=a["topDecisions"])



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

    writing = threading.Lock()

    def track(step, details=None):
        with writing:
            record(step, details)

    def record(step, details=None):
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
        docs = []
        if packet.get("attachments"):
            track("核对选定原件的事项归属及版本")
            if packet.get("_resumeFrom") and "extra" in packet:
                materials.verify_content(cid, packet["attachments"])
                packet["source"] = packet["extra"]
            source, items, docs = materials.load_files(
                cid, packet["attachments"], packet["source"]
            )
            guard(
                len(dump(source)) + len(dump(packet)) - len(dump(packet["source"]))
                < 270000,
                "本轮材料过长，请按争点分组，未发送也未截断",
            )
            packet.update(extra=packet["source"], source=source, attachments=items)
            with db() as c:
                c.execute(
                    "update jobs set packet=? where id=? and cid=?",
                    (dump(packet), i, cid),
                )
        prior = packet.get("trustedOrigin")
        if prior:
            guard(prior["sourceHash"] == delivery.sha(packet["source"]) and
                  prior["hashes"] == [m["sha256"] for m in packet.get("attachments", [])],
                  "提取原文或原件指纹与原主笔依据不同，请重新双审")
        result = continuation.consult(cid, i, packet, track, docs=docs)
        if packet["plan"].get("creative"):
            result["advice"] = next(a["advice"] for a in reversed(h) if a.get("advice"))
        reused = {(a["model"],a["step"]): a["reusedFrom"] for a in h if a.get("reusedFrom")}
        for x in result.get("participation", []):
            parent = reused.get((x["model"], x["step"]))
            if parent:
                x["resumedFrom"] = parent
        if docs:
            opened = {f for v in h for f in v.get("opened", [])}
            result.update(materials=items, geminiOpened=sorted(opened))
            for m in items:
                label = m.get("label", m["path"])
                if not m["characters"]:
                    result["reviewed"] = False
                    result["pending"].append(
                        council.problem(
                            "未取得可用于共同核对的原文，请核对原件并补充", label
                        )
                    )
                elif any(
                    "无 OCR 结果" in w or "未提取" in w or "文本层异常" in w
                    for w in m["warnings"]
                ):
                    result["pending"].append(
                        council.problem(
                            "有页面或内容提取不全，须核实具体范围并补充", label
                        )
                    )
        with lock, db() as c:
            if docs:
                try:
                    materials.verify_content(cid, items)
                except (ValueError, OSError) as exc:
                    result["reviewed"] = False
                    result["reviewWarning"] = "审阅期间原件或归属有变化，请复核新版 · " + str(exc)
            for x in result["pending"]:
                desc = f"〔{x['level']}〕{x['problem']}\n影响：{x['impact']}\n依据：{x['source'] or '待核'}\n建议：{x['replacement'] or '待核'}"
                if x.get("debate"):
                    desc += "\n" + x["debate"]
                rec = c.execute(
                    "select id from notes where cid=? and kind='待决' and done=0 and body=?",
                    (cid, desc),
                ).fetchone()
                nid = rec["id"] if rec else uid()
                if not rec:
                    c.execute(
                        "insert into notes(id,cid,kind,body,stamp) values(?,?,'待决',?,?)",
                        (nid, cid, desc, now()),
                    )
                x["noteId"] = nid
                x["queue"] = delivery.category(dict(kind="待决", body=desc))
                c.execute("insert or ignore into delivery_links values(?,?)", (nid, i))
            delivery.seal(c, cid, i, packet, result, h)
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
        if h:
            reason = "流程未完成 · " + reason
        with db() as c:
            c.execute(
                "update jobs set state='未完成',step=?,stamp=? where id=?",
                (reason[:180], now(), i),
            )
    with contextlib.suppress(Exception):
        mirror(cid)


def prepare(d):
    refs = d.get("paths", [])
    groups = d.get("relatedFiles", [])
    if not isinstance(refs, list) or not isinstance(groups, list):
        raise ValueError("文件清单无效")
    if refs or groups:
        guard(not d.get("lead") or d.get("task"), "附原件时须使用分工模式")
        selected = materials.selected(d.get("cid", ""), refs, d.get("versions"), groups)
        guard(d.get("task") != "research", "专项法律检索不接收案卷")
        d = dict(
            d,
            count=max(int(d.get("count") or 0), len(selected)),
            task=d.get("task", "auto"),
        )
        if d.get("material", "auto") == "auto" and any(
            re.search(council.BULK, item["path"]) for item in selected
        ):
            d["material"] = "bulk"
    packet = {
        k: d.get(k, "").strip()
        for k in ("goal", "source", "decisions", "title", "issue", "query",
                  "originId", "supersedes", "documentKey")
    }
    packet["draft"] = d.get("draft", "")
    guard(isinstance(packet["draft"], str), "请提供文本稿")
    packet["title"] = packet["title"] or "法律工作任务"
    if d.get("lead") and not d.get("task"):
        guard(d["lead"] in models.MODEL, "原主笔无效")
        d = dict(d, task="review", mode="dual", writer=d["lead"])
    packet.update({k:d.get(k, "auto") for k in ("task", "mode", "writer", "material")})
    packet.update(count=d.get("count",0), legal=d.get("legal") is True,
                  web=d.get("web",bool(packet["query"])))
    guard(len(packet["query"])<=250 and len(packet["issue"])<=500, "检索问题太长，请精简")
    guard(isinstance(packet["web"],bool) and packet["web"] == bool(packet["query"]),
          "联网须附脱敏查询词，离线请清空联网查询词")
    if packet["query"]:
        import public_search
        public_search.public_terms(packet["query"])
    if refs or groups:
        packet["attachments"] = selected
    if packet["originId"]:
        packet["trustedOrigin"] = delivery.origin(d.get("cid",""),packet,packet["originId"])
        if packet["writer"] == "auto":
            packet["writer"] = packet["trustedOrigin"]["who"]
    plan = council.route(packet)
    if packet.get("trustedOrigin"):
        guard(plan["task"]=="review" and plan["dual"] and
              plan["main"] == packet["trustedOrigin"]["who"], "只能沿用同版双审的实际原主笔")
    if refs or groups:
        guard(plan["task"] != "research", "专项法律检索不接收案卷")
    packet.update(plan=plan, lead=plan["main"])
    return packet


def preview(cid, paths, versions=None, related_files=None):
    # Text-only preview does not grant any model access to the originals.
    source, items, _ = materials.load_files(
        cid, materials.selected(cid, paths, versions, related_files)
    )
    guard(len(source) < 90000, "文字预览超过 9 万字符，请按争点分批，未截断")
    return dict(source=source, count=len(items), materials=items)


def start(cid, d):
    packet = prepare(dict(d, cid=cid))
    guard(
        d.get("scope") == materials.scope(d), "请核对本次授权范围，跨客户原文须另行确认"
    )
    return enqueue(cid, packet)


def enqueue(cid, packet):
    plan = packet["plan"]
    task = plan["task"]
    guard(packet["lead"] in models.MODEL and packet["goal"], "请填写工作要求")
    guard(
        packet["source"]
        or packet.get("attachments")
        or task == "research"
        or (task == "polish" and packet["draft"]),
        "请提供本案原文依据",
    )
    guard(
        task not in ("review", "polish") or packet["draft"].strip(),
        "请提供待审或待改稿件，无初稿可选起草",
    )
    if packet.get("query"):
        guard(packet.get("web") is True, "本次指定离线，请移除公开查询词")
    guard(len(dump(packet)) < (270000 if packet.get("_resumeFrom") else 100000),
          "材料过长，请按争点切分，不自动截断")
    title = packet["title"][:60] or "法律工作任务"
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
        delivery.begin(c, cid, i, packet)
    pool.submit(process, cid, i)
    return {"id": i}


def revise(cid, d):
    from legal_word import save_bytes
    from word_changes import apply

    path = d.get("path", "")
    guard(
        isinstance(path, str) and path.lower().endswith(".docx"),
        "请指定本案的 Word 原件",
    )
    with lock, db() as c:
        case = get(c, cid)
        guard(not case["arch"], "历史库仅用于本地检索")
        root = Path(case["path"])
        f = root / path
        row = c.execute(
            "select stamp from docs where cid=? and path=?", (cid, path)
        ).fetchone()
        guard(
            row
            and not Path(path).is_absolute()
            and ".." not in Path(path).parts
            and f.resolve() == f
            and f.is_relative_to(root)
            and f.is_file(),
            "仅限已索引的本案原稿",
        )

        def current():
            st = f.stat()
            return f"{st.st_mtime_ns}:{st.st_size}" == row["stamp"]

        guard(
            current() and f.stat().st_size <= 36 * 1024**2,
            "请检查原件版本、大小并刷新索引",
        )
        data = apply(f.read_bytes(), d.get("edits"), d.get("author", "审阅人"))
        guard(current() and f.resolve() == f, "期间原件发生变化，已停止保存")
        folder = delivery.folder(root, False)
        target = save_bytes(folder, f.stem, data, "docx")
        # Only the exact revision produced here is exempt from new evidence alerts.
        # Any later edit has its own indexed version and must be checked.
        from library import content
        import hashlib
        stat = target.stat()
        stamp = f"{stat.st_mtime_ns}:{stat.st_size}"
        relative = str(target.relative_to(root))
        try:
            kind, body = content(target)
        except Exception:
            kind, body = "内部修订件 · 待核", ""
        c.execute("insert or replace into docs values(?,?,?,?,?,?,?,0)",
                  (cid,relative,stamp,stat.st_size,kind,body[:280000],now()))
        c.execute("insert into delivery_exports values(?,?,?,?,?,?,?,?)",
                  (cid,"","",relative,stamp,hashlib.sha256(data).hexdigest(),0,now()))
    note(cid, "整理记录", "已生成内部修订副本 " + target.name)
    return dict(
        path=str(target), count=len(d["edits"]), author=d.get("author", "审阅人")
    )


def export(cid, i, mode, confirm, fmt="docx", orientation="auto", heading_pt=14, version=None):
    from legal_word import render, save_bytes
    import hashlib

    with lock:
        scan(cid)
        j = job(cid, i)
        a = info(cid, target=i, verify=True)
        guard(not a["case"]["arch"], "历史项目只在本地检索")
        guard(j["state"] == "已完成", "复核尚未完成")
        guard(fmt in ("md","docx"), "保存格式无效")
        guard(mode in ("对外材料","内部材料"), "目录无效")
        external = mode == "对外材料"
        if external:
            guard(not a["blockers"], "禁止对外生成：" + "、".join(a["blockers"])[:260])
            guard(version and version==a["delivery"]["version"] and
                  confirm=="我已核准本版", "须逐版核准并提供本次交付检查返回的完整版本号")
        root = Path(a["case"]["path"])
        body = j["result"]["draft"]
        if not external:
            body = (
                "# 内部审阅稿 · 不可直接对外\n\n"
                + ("\n".join(a["blockers"]) or "请核对审批状态")
                + "\n\n"
                + body
            )
        payload = (render(body, orientation, heading_pt) if fmt=="docx" else body.encode("utf8"))
        # Recheck before the first write into the actual delivery directory.
        if external:
            scan(cid)
            current = checks(cid, i)
            guard(current["version"] == version and not current["blockers"],
                  "排版期间依据或交付状态已改变，暂停生成")
        folder = delivery.folder(root, external)
        target = save_bytes(folder, j["title"], payload, fmt)
        with db() as c:
            s = target.stat()
            c.execute(
                "insert or replace into docs values(?,?,?,?,?,?,?,0)",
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
            c.execute("insert into delivery_exports values(?,?,?,?,?,?,?,?)",
                      (cid,i,a["delivery"]["version"] or "",str(target.relative_to(root)),
                       f"{s.st_mtime_ns}:{s.st_size}",hashlib.sha256(payload).hexdigest(),int(external),now()))
        note(cid, "整理记录", "已生成 " + str(target.relative_to(root)))
        return dict(path=str(target), id=i, version=a["delivery"]["version"])


def dispatch(action, d):
    cid = d.get("cid", "")
    if action == "list":
        return dict(
            cases=catalog(),
            quota={"codex":cache("codex"),"agy":meter.peek()},
            refreshing=statuslock.locked(),
        )
    if action == "grillstart":
        return deliberation.submit(cid,d)
    if action == "grillstatus":
        return deliberation.status(cid,d["id"])
    if action == "resume":
        return continuation.resume(cid,d,enqueue)
    if action == "stats":
        return continuation.metrics(cid)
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
    if action == "client":
        return set_client(cid, d)
    if action == "sameClientFiles":
        other = d.get("relatedCid")
        guard(isinstance(other, str) and other, "请选择同一客户的关联事项")
        return files(cid, d.get("q", ""), related_cid=other)
    if action == "plan":
        return prepare(d)["plan"]
    if action == "preview":
        return preview(
            cid, d.get("paths", []), d.get("versions"), d.get("relatedFiles")
        )
    if action == "info":
        return info(cid)
    if action == "brief":
        scan(cid)
        remind()
        r = info(cid, True)
        triage = dict(counts=r["counts"],topDecisions=r["topDecisions"],
                      queues={k:v[:3] for k,v in r["queues"].items()},
                      delivery=r["delivery"], asof=r["case"]["scan"])
        if not r["due"]:
            return dict(
                due=False, **triage,
                blockers=r["blockers"],
                pending=r["pending"],
                experience=[
                    x for x in r["notes"] if x["kind"] == "经验候选" and not x["done"]
                ],
            )
        return dict(
            due=True, **triage,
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
        previous = job(cid, d["id"])
        if d.get("checkMaterials") is True and previous["packet"].get("attachments"):
            materials.verify_content(cid, previous["packet"]["attachments"])
        return previous
    if action == "check":
        scan(cid)
        return checks(cid, d.get("id"))
    if action == "impact":
        return delivery.impact(cid,d)
    if action == "evidence":
        return delivery.verify_item(cid,d)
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
        with lock:
            scan(cid)
            versions = d.get("versions")
            guard(isinstance(versions,dict) and set(versions)==set(d["paths"]),
                  "请附上已看文件的版本号，勿批量确认未核对的新变化")
            with db() as c:
                for path in d["paths"]:
                    guard(c.execute(
                        "update docs set unread=0 where cid=? and path=? and stamp=? and changed<=?",
                        (cid, path, versions[path], d["asof"]),
                    ).rowcount, "核对期间文件有变化或未找到，须重新查看")
    elif action == "note":
        with lock:
            return {"id": note(cid, d["kind"], d["body"])}
    elif action == "settle":
        with lock:
            settle(cid, d["id"], d["answer"])
    elif action == "review":
        return start(cid, d)
    elif action == "organize":
        organize(cid, d["old"], d["new"])
    elif action == "revise":
        return revise(cid, d)
    elif action == "export":
        return export(
            cid,
            d["id"],
            d["mode"],
            d.get("confirm"),
            d.get("format", "docx"),
            d.get("orientation", "auto"),
            d.get("heading_pt", 14),
            d.get("version"),
        )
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
            return self.send(
                200, dict(service="LexCouncil", version=1, release="1.8.0")
            )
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
    deliberation.setup()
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

    if action in ("resume", "grillstart", "review", "revise", "export", "grill", "client", "impact", "evidence", "settle", "ack") and os.getenv(
        "LC_COUNCIL_CHILD"
    ):
        raise ValueError("复核方不能转派")
    if action == "lookup":
        import public_search

        print(dump(public_search.lookup(d)))
        return
    if action == "grillstatus" and "id" not in d and d.get("cid"):
        d["id"] = d.pop("cid")
    if action == "grill":
        out = post("grillstart",d)
        if "--async" not in sys.argv:
            print("推敲编号 " + out["id"], file=sys.stderr, flush=True)
            last = set()
            while not out["done"]:
                time.sleep(1)
                out = post("grillstatus",dict(cid=d.get("cid",""),id=out["id"]))
                for w in set(out["answers"]) - last:
                    entry = out["answers"][w]
                    print(entry["model"] + " " + entry.get("stage", "") +
                          (" 已返回" if "opinion" in entry else " 未取得有效意见"), file=sys.stderr, flush=True)
                    last.add(w)
                if "--first" in sys.argv and any("opinion" in a for a in out["answers"].values()):
                    break
        print(dump(out))
        return
    out = post(action, d)
    if action in ("review","resume") and "--wait" in sys.argv:
        print("任务编号 " + out["id"], file=sys.stderr, flush=True)
        while True:
            out = post("job", dict(cid=d["cid"], id=out["id"]))
            if out["state"] not in ("执行中", "排队中"):
                break
            time.sleep(3)
    if action == "brief" and "--brief" in sys.argv:
        out["pendingCount"] = len(out.pop("pending",[]))
        out["delivery"]["impactCount"] = len(out["delivery"].pop("impacts",[]))
        out.pop("queues",None)
        if "notes" in out:
            out["notes"] = [n for n in out["notes"] if n["kind"] not in ("待决", "补件")]
    if action in ("job", "review", "resume") and "--brief" in sys.argv and "result" in out:
        out = {k: out[k] for k in ("id", "state", "step", "result")}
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
