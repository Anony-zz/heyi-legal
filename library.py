"""Local-only case registry and incremental text index. No network operations."""

import os, sqlite3, re, zipfile, threading, time, uuid, hashlib, json, unicodedata, contextlib
from pathlib import Path
import xml.etree.ElementTree as ET
from models import dump

os.umask(0o077)
HOME = Path(
    os.environ.get("LEX_HOME", Path.home() / "Library/Application Support/LexCouncil")
)
DATA = HOME / "本机记录"
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
SYNC = Path(os.environ.get("LEX_SYNC", HOME / "未配置同步目录"))
PORT = int(os.environ.get("LEX_PORT", 17641))
URL = "http://127.0.0.1:" + str(PORT)
lock = threading.RLock()


def now():
    return int(time.time())


def uid():
    return uuid.uuid4().hex[:16]


def nice(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def guard(b, msg):
    if not b:
        raise ValueError(msg)


@contextlib.contextmanager
def db():
    with contextlib.closing(sqlite3.connect(DATA / "案件.sqlite3", timeout=25)) as c:
        c.row_factory = sqlite3.Row
        with c:
            yield c


def rows(c, query, *args):
    return [dict(r) for r in c.execute(query, args)]


def get(c, cid):
    a = rows(c, "select * from cases where id=?", cid)
    guard(a, "请先登记案件")
    return a[0]


def init():
    import delivery
    with db() as c:
        c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY,name TEXT,path TEXT UNIQUE,seen INTEGER DEFAULT 0,scan INTEGER DEFAULT 0,notice TEXT DEFAULT '',sync INTEGER DEFAULT 0,arch INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS docs(cid TEXT,path TEXT,stamp TEXT,size INTEGER,kind TEXT,body TEXT,changed INTEGER,unread INTEGER,primary key(cid,path));
        CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY,cid TEXT,kind TEXT,body TEXT,stamp INTEGER,answer TEXT DEFAULT '',done INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,cid TEXT,title TEXT,lead TEXT,state TEXT,step TEXT,stamp INTEGER,packet TEXT,history TEXT DEFAULT '[]',result TEXT DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS cache(k TEXT PRIMARY KEY,v TEXT);
        """)
        delivery.init(c)


def cache(k, default=None):
    with db() as c:
        r = c.execute("select v from cache where k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default


def put(k, v):
    with db() as c:
        c.execute("insert or replace into cache values(?,?)", (k, dump(v)))


def normalized(s):
    return unicodedata.normalize("NFC", str(s))


def _client(c, cid):
    # Local metadata, intentionally excluded from synced notes and model payloads.
    row = c.execute("select v from cache where k=?", ("client-v1-" + cid,)).fetchone()
    if not row:
        return None
    try:
        record = json.loads(row[0])
        if (
            isinstance(record, dict)
            and all(
                isinstance(record.get(k), str) and record[k].strip()
                for k in ("client", "basis", "revision")
            )
            and isinstance(record.get("stamp"), int)
        ):
            return record
    except (ValueError, TypeError):
        pass
    return None


def client_info(c, cid):
    client = _client(c, cid)
    linked = []
    if client:
        for other in rows(
            c, "select id,name from cases where arch=0 and id!=? order by name,id", cid
        ):
            match = _client(c, other["id"])
            if match and match["client"] == client["client"]:
                linked.append(other)
        client = {k: client[k] for k in ("client", "basis", "stamp")}
    return dict(client=client, sameClientCases=linked)


def set_client(cid, data):
    """Set an explicitly checked, local-only client identity. Never infer it from case names."""
    guard(not os.getenv("LC_COUNCIL_CHILD"), "受派角色不能修改客户归属")
    with lock, db() as c:
        guard(not get(c, cid)["arch"], "历史库仅用于本地检索")
        key = "client-v1-" + cid
        if data.get("clear") is True:
            guard(
                not data.get("client") and not data.get("basis"),
                "请分别指定或清除客户标识",
            )
            c.execute("delete from cache where k=?", (key,))
        else:
            client, basis = data.get("client"), data.get("basis")
            guard(
                isinstance(client, str) and isinstance(basis, str),
                "需填写客户标识和核对依据",
            )
            client, basis = normalized(client.strip()), basis.strip()
            guard(
                0 < len(client) <= 160
                and client.isprintable()
                and 0 < len(basis) <= 500
                and any(ch.isalnum() for ch in basis),
                "请提供准确的客户唯一标识（160 字内）及核对依据（500 字内）",
            )
            old = _client(c, cid)
            if not old or old["client"] != client or old["basis"] != basis:
                record = dict(client=client, basis=basis, stamp=now(), revision=uid())
                c.execute(
                    "insert or replace into cache values(?,?)", (key, dump(record))
                )
        return client_info(c, cid)


def same_client(c, cid, other):
    guard(
        isinstance(other, str) and other and cid != other, "请选择与本案不同的关联事项"
    )
    source = get(c, other)
    guard(not source["arch"] and not get(c, cid)["arch"], "历史库仅用于本地检索")
    a, b = _client(c, cid), _client(c, other)
    guard(
        a and b and a["client"] == b["client"],
        "客户归属未核实或不一致，不能直接读取关联原件。跨客户原文需另行确认",
    )
    return source, a["revision"] + "." + b["revision"]


def register(path, name="", arch=False):
    p = Path(path).expanduser().resolve()
    guard(
        p.is_dir()
        and len(p.parts) >= 5
        and not p.is_relative_to(HOME)
        and not HOME.is_relative_to(p)
        and not SYNC.is_relative_to(p)
        and not p.is_relative_to(SYNC / "内部工作摘要"),
        "请输入独立案件文件夹的完整路径",
    )
    guard(
        not (
            set(p.parts)
            & {".ssh", ".codex", ".gemini", "Library", ".gnupg", ".config", ".git"}
        ),
        "不能索引应用或凭据目录",
    )
    with lock, db() as c:
        for r in rows(c, "select * from cases"):
            q = Path(r["path"])
            if p == q:
                return r["id"]
            guard(
                not (q in p.parents or p in q.parents),
                "目录与已登记案件重叠，请按独立案件登记",
            )
        i = uid()
        sync = 0  # Opt in per project, including when the root is configured.
        c.execute(
            "insert into cases(id,name,path,arch,sync) values(?,?,?,?,?)",
            (i, (name.strip() or p.name)[:80], str(p), int(arch), sync),
        )
    return i


def content(p):
    ext = p.suffix.lower()
    if p.stat().st_size > 36 * 1024**2:
        return "大文件 · 仅文件名", ""
    if ext in (".md", ".txt", ".csv", ".json", ".html", ".htm", ".log"):
        s = p.read_bytes()[:1400000]
        try:
            v = s.decode("utf-8-sig")
        except UnicodeError:
            v = s.decode("gb18030", errors="replace")
        if ext.startswith(".ht"):
            v = re.sub("<[^>]*>", " ", v)
        return "文本", v
    if ext == ".pdf":
        import pypdf, logging

        logging.getLogger("pypdf").setLevel(logging.ERROR)
        doc = pypdf.PdfReader(p)
        if doc.is_encrypted:
            return "加密 · 待核", ""
        pages = []
        missing = False
        for n, x in enumerate(doc.pages[:180]):
            s = x.extract_text() or ""
            missing |= len(s.strip()) < 8
            pages.append(f"第{n + 1}页 " + s)
        return (
            "部分页面待核" if missing or len(doc.pages) > 180 else "文本"
        ), "\n".join(pages)
    if ext not in (".docx", ".pptx", ".xlsx", ".xlsm"):
        return (
            "图像 · 待核" if ext in (".jpeg", ".jpg", ".png", ".heic") else "仅文件名"
        ), ""
    with zipfile.ZipFile(p) as z:
        if sum(x.file_size for x in z.infolist()) > 90000000:
            return "大文件 · 仅文件名", ""
        names = z.namelist()
        img = any("/media/" in n for n in names)
        text = []

        def xml(n):
            b = z.read(n)
            if b"<!DOCTYPE" in b:
                raise ValueError("xml")
            return ET.fromstring(b)

        if ext in (".xlsx", ".xlsm"):
            strings = (
                [
                    "".join(t.text or "" for t in s.findall(".//{*}t"))
                    for s in xml("xl/sharedStrings.xml")
                ]
                if "xl/sharedStrings.xml" in names
                else []
            )
            for i, s in enumerate(xml("xl/workbook.xml").findall(".//{*}sheet"), 1):
                n = f"xl/worksheets/sheet{i}.xml"
                text.append("表 " + s.get("name", ""))
                if n not in names:
                    continue
                sheet = xml(n)
                if sheet.find("{*}drawing") is not None:
                    text.append("〔含绘图或图片，请核对原表〕")
                for r in sheet.findall(".//{*}row"):
                    values = []
                    for a in r.findall("{*}c"):
                        val = a.findtext("{*}v", "")
                        if a.get("t") == "s" and val:
                            val = strings[int(val)]
                        if a.get("t") == "inlineStr":
                            val = "".join(t.text or "" for t in a.findall(".//{*}t"))
                        if val:
                            values.append(val)
                    if values:
                        text.append(r.get("r", "") + " " + " | ".join(values))
        else:
            for n in names:
                if n == "word/document.xml" or re.fullmatch(
                    r"ppt/slides/slide\d+.xml", n
                ):
                    text.extend(
                        "".join(t.text or "" for t in a.findall(".//{*}t"))
                        for a in xml(n).findall(".//{*}p")
                    )
        return "嵌图 · 待核" if img else "文本", "\n".join(text)


def scan(cid):
    with lock:
        with db() as c:
            a = get(c, cid)
            p = Path(a["path"])
            old = {
                x[0]: x[1]
                for x in c.execute("select path,stamp from docs where cid=?", (cid,))
            }
        if not p.is_dir() or p.resolve() != p:
            with db() as c:
                c.execute(
                    "update cases set notice='目录离线，索引未更新' where id=?", (cid,)
                )
            return
        errors = []
        new = []
        paths = set()
        for root, ds, fs in os.walk(p, onerror=errors.append):
            ds[:] = [
                x
                for x in ds
                if not x.startswith(".")
                and x
                not in ("AI工作记录", "内部工作摘要", "node_modules", "__pycache__")
                and not (Path(root) / x).is_symlink()
            ]
            for f in fs:
                if f.startswith((".", "~$", "~")) or f.endswith(
                    (".tmp", ".part", ".crdownload")
                ):
                    continue
                fp = Path(root) / f
                if fp.is_symlink() or not fp.is_file():
                    continue
                rel = str(fp.relative_to(p))
                paths.add(rel)
                try:
                    s = fp.stat()
                    stamp = f"{s.st_mtime_ns}:{s.st_size}"
                    if old.get(rel) == stamp:
                        continue
                    if abs(time.time() - s.st_mtime) < 3:
                        errors.append(rel)
                        continue
                    try:
                        k, b = content(fp)
                    except Exception:
                        k, b = "读取异常 · 待核", ""
                    if fp.stat().st_mtime_ns != s.st_mtime_ns:
                        errors.append(rel)
                        continue
                    if len(b) > 280000:
                        k += " · 节选"
                    if "sync-conflict" in rel:
                        k = "同步冲突 · 待核"
                    new.append(
                        (
                            cid,
                            rel,
                            stamp,
                            s.st_size,
                            k,
                            normalized(b[:280000]),
                            now(),
                            int(bool(a["scan"])),
                        )
                    )
                except OSError:
                    errors.append(rel)
        with db() as c:
            c.executemany("insert or replace into docs values(?,?,?,?,?,?,?,?)", new)
            if a["scan"]:
                c.executemany("""insert or replace into delivery_new(cid,path,seq)
                                 select cid,path,seq from delivery_changes where cid=? and path=?""",
                              [(cid, entry[1]) for entry in new if entry[1] not in old])
            if not errors:
                for rel in set(old) - paths:
                    if old[rel] != "missing":
                        c.execute(
                            "update docs set stamp='missing',body='',kind='已移出 · 待核',changed=?,unread=1 where cid=? and path=?",
                            (now(), cid, rel),
                        )
            c.execute(
                "update cases set scan=?,notice=? where id=?",
                (now(), "有文件正在写入或暂不可读，请稍后复查" if errors else "", cid),
            )


def files(cid, q="", across=False, *, related_cid=None):
    q = normalized(q.strip())
    guard(not across or len(q) >= 2, "跨案检索至少输入两个字")
    with db() as c:
        get(c, cid)
        if related_cid is not None:
            guard(not across, "同一客户检索不混入跨客户结果")
            c.execute("BEGIN")
            same_client(c, cid, related_cid)
            cid = related_cid
        op = "!=" if across else "="
        rs = rows(
            c,
            f"""select d.cid,c.name,d.path,d.stamp,d.size,d.kind,d.changed,d.unread,
        case when ?='' then '' else substr(body,max(1,instr(lower(body),lower(?))-35),115) end snippet
        from docs d join cases c on c.id=d.cid where d.cid{op}? and (instr(lower(d.path),lower(?)) or instr(lower(body),lower(?))) order by d.unread desc,d.changed desc,d.path limit 300""",
            q,
            q,
            cid,
            q,
            q,
        )
    return rs


def note(cid, kind, body):
    body = body.strip()
    guard(
        0 < len(body) <= 6000
        and kind in ("待决", "事实", "进度", "决策", "经验候选", "补件", "整理记录"),
        "记录类型或内容无效",
    )
    with db() as c:
        get(c, cid)
        i = uid()
        prior = c.execute(
            "select id from notes where cid=? and body=? and kind=? and done=0",
            (cid, body, kind),
        ).fetchone()
        if prior:
            return prior["id"]
        else:
            c.execute(
                "insert into notes(id,cid,kind,body,stamp) values(?,?,?,?,?)",
                (i, cid, kind, body, now()),
            )
    mirror(cid)
    return i


def settle(cid, i, answer):
    guard(0 < len(answer.strip()) <= 4000, "请记录处理理由")
    with db() as c:
        guard(
            c.execute(
                "update notes set answer=?,done=1,stamp=? where cid=? and id=? and done=0",
                (answer, now(), cid, i),
            ).rowcount,
            "事项已更新，请刷新",
        )
    mirror(cid)


def mirror(cid):
    with lock, db() as c:
        a = get(c, cid)
        if not a["sync"] or not (SYNC / ".stfolder").is_dir():
            return
        d = SYNC / "内部工作摘要" / cid
        guard(
            d.resolve() == d and not d.is_relative_to(Path(a["path"])), "摘要路径异常"
        )
        ns = rows(
            c,
            "select * from notes where cid=? and kind in ('事实','进度','决策','补件') order by stamp desc",
            cid,
        )
        n = c.execute(
            "select count(*) from notes where cid=? and kind='待决' and done=0", (cid,)
        ).fetchone()[0]
        if not ns and not n and not d.exists():
            return
        d.mkdir(parents=True, exist_ok=True)
        text = (
            "# "
            + a["name"]
            + " · 内部摘要\n\n尚有 "
            + str(n)
            + " 项待决。详情仅保存在本机。\n\n"
            + "\n\n".join(
                f"{nice(r['stamp'])}  {r['kind']}  {r['body']} {r['answer']}"
                for r in ns
            )
        )
        fn = d / "项目摘要.md"
        if fn.exists() and fn.read_text() == text:
            return
        if (
            fn.exists()
            and cache("mirror-" + cid) != hashlib.sha256(fn.read_bytes()).hexdigest()
        ):
            raise ValueError("同步摘要有外部修改，已保留，需人工核对")
        tmp = d / ("." + uid())
        tmp.write_text(text)
        os.replace(tmp, fn)
        put("mirror-" + cid, hashlib.sha256(text.encode()).hexdigest())


def catalog():
    with db() as c:
        return rows(
            c,
            """select a.*, (select count(*)+coalesce(sum(done),0) from notes where cid=a.id) rev, (select count(*) from docs where cid=a.id and stamp!='missing') total,
    (select count(*) from docs where cid=a.id and unread=1) fresh,
    (select count(*) from notes where cid=a.id and kind='待决' and done=0) waiting,
    (select count(*) from jobs where cid=a.id and state in ('执行中','排队中')) running
    from cases a order by arch,name""",
        )


def info(cid, visit=False, target=None, verify=False):
    import delivery
    with db() as c:
        a = get(c, cid)
        ns = rows(
            c, "select * from notes where cid=? order by stamp desc,rowid desc", cid
        )
        jobs = rows(
            c,
            "select id,cid,title,lead,state,step,stamp,json_extract(packet,'$.plan.trace') trace from jobs where cid=? order by stamp desc,rowid desc limit 60",
            cid,
        )
        changed = rows(
            c,
            "select path,kind,stamp,changed from docs where cid=? and unread=1 order by changed desc",
            cid,
        )
        prefs = rows(
            c,
            "select body from notes where kind='经验候选' and done=1 and answer='采纳为长期经验'",
        )
        due = (
            now() - a["seen"] >= 86400
            or bool(changed)
            or any(r["stamp"] > a["seen"] for r in ns + jobs)
        )
        if visit:
            c.execute("update cases set seen=? where id=?", (now(), cid))
        queues = delivery.queues(c, cid, ns, changed)
        pending = [x for group in queues.values() for x in group if x["kind"] == "待决"]
        decision = delivery.state(c, cid, target,
                                  pending + [n for n in queues["补件"] if n["kind"]=="补件"],
                                  changed, a, verify)
        blockers = decision["blockers"]
        return dict(
            case=a,
            delivery=decision,
            queues=queues,
            counts={k:len(v) for k,v in queues.items()},
            topDecisions=queues["律师决策"][:3],
            **client_info(c, cid),
            notes=ns,
            jobs=jobs,
            changed=changed,
            due=due,
            pending=pending,
            blockers=blockers,
            prefs=prefs,
        )


def remind():
    with db() as c:
        candidates = rows(
            c,
            """select cid,count(*) n from notes where ((kind='待决' and done=1) or kind='决策') and not exists (select 1 from delivery_evidence e where e.nid=notes.id) group by cid""",
        )
    for r in candidates:
        cid = r["cid"]
        last = cache("learn-" + cid, [0, 0])
        if r["n"] > last[0] and (r["n"] - last[0] >= 3 or now() - last[1] > 7 * 86400):
            put("learn-" + cid, [r["n"], now()])
            with db() as c:
                recent = rows(
                    c,
                    "select body,answer from notes where cid=? and (kind='决策' or (kind='待决' and done=1)) and not exists (select 1 from delivery_evidence e where e.nid=notes.id) order by stamp desc limit 12",
                    cid,
                )
            text = " ".join(x["body"] + " " + x["answer"] for x in recent)
            themes = [
                (
                    "过度|扩大|理论风险|整改成本",
                    "对合规建议先区分强制要求与最佳实践，再说明适用前提、实际后果及整改成本。",
                ),
                (
                    "证据|举证|证明力|原件",
                    "审查诉讼主张时，将每个要件对应到证据编号，单列举证缺口和可能反证。",
                ),
                (
                    "验收|发票|工作日|付款",
                    "审核分期付款时，分别校验触发条件、计时单位、比例及尾款安排。",
                ),
                (
                    "补件|提供材料|书面确认",
                    "按补件要求的子项核对反馈，将已收、待核、缺失分别列出，避免重复催件。",
                ),
                (
                    "现状|规划|上线",
                    "区分已上线、试运行与未来规划，用有日期的事实来源核对范围。",
                ),
            ]
            tip = next((v for k, v in themes if re.search(k, text)), None)
            note(
                cid,
                "经验候选",
                tip
                or "本案有新的决策可复盘。在 Codex 说「提炼本案经验」，请确认哪些理由值得用于同类案件。",
            )


def organize(cid, old, new):
    import delivery
    with lock, db() as c:
        a = get(c, cid)
        p = Path(a["path"])
        src = p / old
        dst = p / new
        guard(
            p.is_dir()
            and p.resolve() == p
            and not a["arch"]
            and not Path(old).is_absolute()
            and not Path(new).is_absolute()
            and ".." not in src.parts + dst.parts
            and src.resolve() == src
            and dst.resolve() == dst
            and src.is_file()
            and src.suffix == dst.suffix
            and not dst.exists(),
            "路径无效、文件已存在或只读档案",
        )
        guard(
            all(not k.startswith(".") for k in Path(new).parts + Path(old).parts)
            and not any(delivery.folder_name(x, True) for x in Path(new).parts + Path(old).parts),
            "不允许改动隐藏目录或绕过交付检查",
        )
        guard(
            all(
                re.search("[一-鿿]", x)
                or p.joinpath(*Path(new).parts[: i + 1]).exists()
                for i, x in enumerate(Path(new).parts[:-1])
            ),
            "新文件夹使用中文名称",
        )
        dst.parent.mkdir(parents=True, exist_ok=True)
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        guard(
            libc.renamex_np(os.fsencode(src), os.fsencode(dst), 4) == 0,
            "安全移动失败，请检查目标是否重名或跨磁盘",
        )
    note(cid, "整理记录", old + " → " + new)
    scan(cid)


def related(cid, query=""):
    """Local similarity alone never expands the authorized file selection."""
    terms = [
        "股权回购",
        "股权转让",
        "股东出资",
        "股东资格",
        "对赌",
        "增资",
        "减资",
        "经销商",
        "劳动关系",
        "劳动合同",
        "证据保全",
        "人格混同",
        "建设工程",
        "执行异议",
        "服务合同",
        "侵权责任",
        "知识产权",
        "合同解除",
        "解除合同",
        "货款",
        "买卖合同",
        "数据合规",
        "跨境数据",
        "数据出境",
        "个人信息",
        "ERP",
        "数据处理协议",
        "并购",
        "违约责任",
        "仲裁",
        "担保责任",
        "管辖权异议",
    ]
    with db() as c:
        a = get(c, cid)
        if not query:
            query = (
                a["name"]
                + " "
                + " ".join(
                    x[0]
                    for x in c.execute(
                        "select path from docs where cid=? limit 160", (cid,)
                    )
                )
            )
        tags = [t for t in terms if t in query]
        if not tags:
            return []
        suggestions = []
        for case in rows(c, "select id,name from cases where id!=?", cid):
            hits = set()
            count = 0
            for path, body in c.execute(
                "select path,substr(body,1,8000) from docs where cid=? and stamp!='missing'",
                (case["id"],),
            ):
                relevant = {t for t in tags if t in path or t in body}
                hits |= relevant
                if relevant:
                    count += 1
            if hits:
                suggestions.append(
                    dict(name=case["name"], tags=sorted(hits), count=count)
                )
        return sorted(
            suggestions, key=lambda x: (len(x["tags"]), x["count"]), reverse=True
        )[:10]
