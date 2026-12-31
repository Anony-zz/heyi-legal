"""Local presentation of issues and fail-closed, version-specific release checks."""
import hashlib
import json
import re
from pathlib import Path

from library import db, get, guard, rows, now, dump, normalized, lock
import materials
import models


def init(c):
    # Additive migration. No updates to prior notes, decisions, reviews or client files.
    c.executescript("""
        CREATE TABLE IF NOT EXISTS delivery_jobs(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, cid TEXT NOT NULL,
            jid TEXT UNIQUE NOT NULL, family TEXT NOT NULL, since INTEGER NOT NULL,
            version TEXT, receipt TEXT);
        CREATE INDEX IF NOT EXISTS delivery_family ON delivery_jobs(cid,family,seq);
        CREATE TABLE IF NOT EXISTS delivery_changes(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, cid TEXT NOT NULL, path TEXT NOT NULL,
            stamp TEXT NOT NULL, UNIQUE(cid,path));
        CREATE TRIGGER IF NOT EXISTS delivery_doc_add AFTER INSERT ON docs BEGIN
            INSERT OR REPLACE INTO delivery_changes(cid,path,stamp)
            VALUES(new.cid,new.path,new.stamp);
        END;
        CREATE TRIGGER IF NOT EXISTS delivery_doc_edit AFTER UPDATE OF stamp ON docs
            WHEN new.stamp<>old.stamp BEGIN
            INSERT OR REPLACE INTO delivery_changes(cid,path,stamp)
            VALUES(new.cid,new.path,new.stamp);
        END;
        CREATE TABLE IF NOT EXISTS delivery_new(
            cid TEXT, path TEXT, seq INTEGER, PRIMARY KEY(cid,path));
        -- Reserved dotted names cannot occur in the file index, which excludes hidden files.
        CREATE TRIGGER IF NOT EXISTS delivery_resolution AFTER UPDATE OF done ON notes
            WHEN old.done=0 AND new.done=1 AND new.kind IN ('待决','补件') BEGIN
            INSERT OR REPLACE INTO delivery_changes(cid,path,stamp)
            VALUES(new.cid,'.note:'||new.id,cast(new.stamp as text));
        END;
        CREATE TRIGGER IF NOT EXISTS delivery_decision AFTER INSERT ON notes
            WHEN new.kind IN ('决策','事实') BEGIN
            INSERT OR REPLACE INTO delivery_changes(cid,path,stamp)
            VALUES(new.cid,'.note:'||new.id,cast(new.stamp as text));
        END;
        CREATE TABLE IF NOT EXISTS delivery_evidence(
            nid TEXT PRIMARY KEY, cid TEXT NOT NULL, path TEXT NOT NULL, stamp TEXT NOT NULL,
            sha256 TEXT NOT NULL, quote TEXT NOT NULL, answer TEXT NOT NULL, recorded INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS delivery_links(
            nid TEXT NOT NULL, jid TEXT NOT NULL, PRIMARY KEY(nid,jid));
        CREATE TABLE IF NOT EXISTS delivery_impact(
            cid TEXT NOT NULL, jid TEXT NOT NULL, version TEXT NOT NULL, token TEXT NOT NULL,
            reason TEXT NOT NULL, stamp INTEGER NOT NULL, PRIMARY KEY(cid,jid,version,token));
        CREATE TABLE IF NOT EXISTS delivery_exports(
            cid TEXT NOT NULL, jid TEXT NOT NULL, version TEXT NOT NULL, path TEXT NOT NULL,
            stamp TEXT NOT NULL, sha256 TEXT NOT NULL, approved INTEGER NOT NULL,
            stampTime INTEGER NOT NULL, PRIMARY KEY(cid,path,stamp));
    """)


def sha(data):
    if not isinstance(data, str):
        data = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def folder_name(name, external):
    key = re.sub(r"[、.． \-]+", "", normalized(name))
    return bool(re.fullmatch(
        r"(?:0?4)?(?:工作成果|对外材料|交付成果|交付材料|正式成果|成果交付)" if external else
        r"(?:0?3)?(?:事项办理|内部材料|项目办理|办理过程|工作底稿|内部工作材料)", key))


def folder(root, external):
    root = Path(root)
    guard(root.is_dir() and root.resolve() == root, "项目目录已离线或使用别名")
    standard = "04 工作成果" if external else "03 事项办理"
    candidates = [p for p in root.iterdir() if folder_name(p.name, external) and p.is_dir()]
    guard(len(candidates) <= 1 or root / standard in candidates,
          "发现多个对应目录，须先明确归档位置 · " + "、".join(p.name for p in candidates))
    out = root / standard if root / standard in candidates or not candidates else candidates[0]
    guard(out.resolve() == out and not out.is_symlink(), "归档目录不能是链接")
    out.mkdir(exist_ok=True)
    return out


def begin(c, cid, jid, packet):
    plan = packet["plan"]
    task = plan["task"]
    # Independent fact/research/red steps cannot become the latest deliverable.
    if task not in ("review", "write", "polish") and not (
        task == "analyze" and plan.get("dual")
    ):
        return
    family = normalized(packet.get("documentKey") or packet["title"]).strip().casefold()
    ref = packet.get("_resumeFrom") or packet.get("originId") or packet.get("supersedes")
    # A fresh request starts from the current index. Continuations inherit the old baseline.
    since = c.execute("select coalesce(max(seq),0) from delivery_changes where cid=?", (cid,)).fetchone()[0]
    if ref:
        prior = c.execute("select family,since,seq from delivery_jobs where cid=? and jid=?", (cid,ref)).fetchone()
        if prior:
            guard(not c.execute("select 1 from delivery_jobs where cid=? and family=? and seq>?",
                                (cid,prior["family"],prior["seq"])).fetchone(),
                  "同用途已有更新任务，请核实最新稿件")
            family = prior["family"]
            if packet.get("_resumeFrom") or packet.get("trustedOrigin"):
                since = prior["since"]
        elif packet.get("supersedes"):
            guard(c.execute("select 1 from jobs where cid=? and id=?", (cid,ref)).fetchone(),
                  "未找到所指定的前版")
    c.execute("insert into delivery_jobs(cid,jid,family,since) values(?,?,?,?)",
              (cid, jid, family, since))


def manifest_key(files):
    return [{k: f.get(k) for k in ("cid","path","stamp","size","purpose","link","label")} for f in files]


def origin(cid, packet, origin_id, *, include_effort=True):
    """Reuse only a verifiable author result from the same matter with identical input."""
    with db() as c:
        prior = rows(c, """select j.*,d.version from jobs j join delivery_jobs d on d.jid=j.id
                            where j.cid=? and j.id=? and j.state='已完成'""", cid, origin_id)
        guard(prior, "原主笔任务不存在或无可沿用的凭据")
        j = prior[0]
    p, r, history = (json.loads(j[k]) for k in ("packet","result","history"))
    draft = packet["draft"]
    files = p.get("attachments", [])
    guard(j["version"] and draft and j["version"] == r.get("version")
          and j["version"] == fingerprint(cid,origin_id,p,r,history)
          and draft == r["draft"] and sha(draft) == r.get("draftHash")
          and p.get("extra", p.get("source", "")) == packet.get("source", "")
          and p.get("decisions","") == packet.get("decisions","")
          and manifest_key(files) == manifest_key(packet.get("attachments", [])),
          "稿件或依据不同，不能沿用原主笔记录，请按新版双审")
    materials.verify_content(cid, files)
    who = j["lead"]
    guard(any(p.get("who") == who and p.get("role") in ("write","analysis")
              and p.get("draftHash") == sha(draft) and not p.get("origin")
              for p in r.get("participation", []))
          and any(h.get("model")==models.MODEL[who] and h.get("result",{}).get("draft")==draft
                  for h in history), "未找到与稿件完全相同的主笔记录，请直接双审")
    role = next(e["role"] for e in r["participation"]
                if e.get("who") == who and e.get("role") in ("write","analysis")
                and e.get("draftHash") == sha(draft) and not e.get("origin"))
    effort = next(h.get("effort") for h in history
                  if h.get("model")==models.MODEL[who] and h.get("result",{}).get("draft")==draft)
    return dict(id=origin_id, who=who, version=j["version"], role=role,
                **({"effort": effort} if include_effort else {}),
                draftHash=sha(draft), sourceHash=sha(p["source"]),
                hashes=[v["sha256"] for v in files])


def evidence(packet, result, history):
    """Require real, traceable work on the *same* reviewed text on both clients."""
    digest = result.get("reviewedDraftHash")
    if (not digest or sha(result["draft"]) != result.get("draftHash")
            or (not result.get("edits") and digest != result.get("draftHash"))):
        return False
    writers, reviewers = set(), set()
    for p in result.get("participation", []):
        who, role = p.get("who"), p.get("role")
        if who not in models.MODEL or p.get("draftHash") != digest:
            continue
        proven = [h for h in history if h.get("model") == models.MODEL[who]
                  and h.get("step") == p.get("step") and h.get("result")]
        if role in ("write", "analysis"):
            if any(sha(h["result"].get("draft","")) == digest for h in proven):
                writers.add(who)
        elif role in ("review", "red") and any("issues" in h["result"] for h in proven):
            reviewers.add(who)
    prior = packet.get("trustedOrigin")
    if prior and sha(packet["draft"]) == digest:
        writers.add(prior["who"])
    return bool(reviewers and writers | reviewers == set(models.MODEL))


def fingerprint(cid, jid, packet, result, history):
    return sha([cid, jid, packet, {k:v for k,v in result.items() if k != "version"}, history])


def seal(c, cid, jid, packet, result, history):
    if not c.execute("select 1 from delivery_jobs where cid=? and jid=?", (cid,jid)).fetchone():
        result["reviewed"] = False
        return
    if result.get("reviewed") is True and not evidence(packet, result, history):
        result["reviewed"] = False
        result["reviewWarning"] = "未核得两端对同一稿件的实际处理记录，须完成双审"
    version = fingerprint(cid, jid, packet, result, history)
    result["version"] = version
    c.execute("update delivery_jobs set version=?,receipt=? where cid=? and jid=?",
              (version, dump(result.get("participation",[])), cid, jid))


BUCKETS = ("律师决策", "补件", "AI 待核", "一般")


def category(n):
    if n["kind"] == "补件":
        return "补件"
    body = n["body"]
    head = body.split("\n",1)[0]
    explicit = re.match(r"^〔(一般|待核|重大)〕\s*〔(AI\s*待核|律师决策|补件|一般)〕",head)
    if explicit and explicit[1]!="重大":
        label = explicit[2]
        if label == "一般" and explicit[1] == "一般":
            return label
        if label in ("律师决策", "补件"):
            return label
        if label.startswith("AI"):
            return "AI 待核"
    if head.startswith("〔一般〕"):
        return "一般"
    if head.startswith("〔重大〕") or re.search(r"裁决|授权范围|取舍|决定是否|立场|风险接受|是否同意",head):
        return "律师决策"
    if re.search(r"补[充交发提]?(?:提供|提交|材料|证据|原件|件)|缺少.*(?:回单|凭证|原件|附件)|未提供|未见原件",head):
        return "补件"
    if head.startswith("〔待核〕"):
        return "AI 待核"
    return "律师决策"


def queues(c, cid, notes, changed):
    links = {}
    for x in c.execute("""select l.nid,l.jid from delivery_links l join notes n on n.id=l.nid
                          where n.cid=? and n.done=0""", (cid,)):
        links.setdefault(x["nid"],[]).append(x["jid"])
    proofs = {row["nid"]:row for row in rows(c,"select * from delivery_evidence where cid=?",cid)}
    buckets = {k:[] for k in BUCKETS}
    for x in notes:
        if x["id"] in proofs:
            x["proof"] = proofs[x["id"]]
        if x["kind"] not in ("待决","补件") or x["done"]:
            continue
        x["queue"] = category(x)
        x["jobs"] = links.get(x["id"],[])
        buckets[x["queue"]].append(x)
    buckets["律师决策"].sort(key=lambda x:not x["body"].startswith("〔重大〕"))
    # Matching only points to a possible new document. No conclusion or auto-settlement.
    for n in buckets["补件"]:
        tokens = set(re.findall(r"回单|协议|凭证|流水|补充|合同|附件|发票|对账单|回执|验收|授权书|决议|通知书|签收|付款|签章|补件|清单|确认函|收据|[A-Za-z0-9]{4,}",n["body"]))
        if tokens:
            n["candidates"] = [f["path"] for f in changed if f["stamp"] != "missing"
                               and any(t in f["path"] for t in tokens)][:10]
    return buckets


def state(c, cid, target, pending, changed, case, verify=False):
    """One check for dashboard, CLI and export. Recheck selected bytes for actual release."""
    blockers, impacts, duplicates = [], [], []
    if case["arch"] or not case["scan"] or case["notice"]:
        blockers.append(case["notice"] or ("历史项目不能交付" if case["arch"] else "尚未完成索引"))
    if changed:
        blockers.append(f"{len(changed)} 份材料变化尚未核对")
    q = """select d.*, j.state, j.title, j.result, j.packet, j.history from delivery_jobs d
           join jobs j on j.id=d.jid and j.cid=d.cid where d.cid=?"""
    args = [cid]
    if target:
        q += " and d.jid=?"
        args.append(target)
    current = c.execute(q+" order by d.seq desc limit 1",args).fetchone()
    if not current:
        blockers.append("尚无可追溯的本版双审记录，旧记录和单项核查仅限内部使用")
        return dict(blockers=blockers, version=None, id=target, impacts=[])
    jid, ver = current["jid"],current["version"]
    if c.execute("select 1 from delivery_jobs where cid=? and family=? and seq>?",
                 (cid,current["family"],current["seq"])).fetchone():
        blockers.append("同一用途已有更新的稿件任务，须核对最新版")
    if current["state"] != "已完成" or not ver:
        blockers.append("该版审阅未完成")
    else:
        r, p, h = (json.loads(current[k]) for k in ("result","packet","history"))
        if (r.get("reviewed") is not True or not current["receipt"]
                or json.loads(current["receipt"]) != r.get("participation")
                or not evidence(p,r,h) or ver != r.get("version")
                or ver != fingerprint(cid,jid,p,r,h)):
            blockers.append("本版双审凭据不完整或版本不一致")
        if r.get("pending"):
            blockers.append("本版仍有待核事项，处理后须复核新版")
        if verify:
            try:
                materials.verify_content(cid,p.get("attachments",[]))
                if p.get("trustedOrigin"):
                    original = dict(p,source=p.get("extra",p["source"]))
                    guard(origin(cid, original, p["originId"],
                                 include_effort="effort" in p["trustedOrigin"]) == p["trustedOrigin"],
                          "原主笔凭据与本版不同")
            except (ValueError, OSError) as exc:
                blockers.append("依据原件需重新复核 · " + str(exc))
        def unresolved(token, item):
            if not c.execute("""select 1 from delivery_impact where cid=? and jid=?
                               and version=? and token=?""",(cid,jid,ver,token)).fetchone():
                impacts.append(dict(item,token=token))
        for x in pending:
            if jid in x["jobs"]:
                continue  # The job's own immutable pending list always blocks.
            unresolved("note:"+x["id"],dict(id=x["id"],kind="其他未决",queue=x["queue"]))
        documents = {m["path"]:m for m in p.get("attachments",[]) if "cid" not in m}
        files = {(Path(path).suffix.lower(),m["size"],m["sha256"])
                 for path,m in documents.items() if m.get("sha256") and m["characters"]}
        remaining = materials.LIMIT
        for row in c.execute("""select d.path,d.stamp,d.seq,n.seq as fresh,f.size,f.unread,f.kind
                                from delivery_changes d
                                left join delivery_new n on n.cid=d.cid and n.path=d.path
                                left join docs f on f.cid=d.cid and f.path=d.path
                                where d.cid=? and d.seq>? and not exists(
                                  select 1 from delivery_exports e where e.cid=d.cid
                                  and e.path=d.path and e.stamp=d.stamp)""", (cid,current["since"])):
            path, change = row["path"], str(row["seq"])
            if path.startswith(".note:"):
                unresolved("decision:"+change,dict(id=path[6:],kind="事实或决定变动"))
                continue
            if path in documents:
                blockers.append("送审时选用的原件发生变动，须重新复核 · "+path)
                continue
            # Only an acknowledged, newly indexed copy of the same case's selected
            # original can qualify. Never exempt replaced, moved or unread material.
            ext = Path(path).suffix.lower()
            if (verify and row["fresh"]==row["seq"] and row["unread"]==0
                    and row["stamp"]!="missing" and 0<row["size"]<=remaining
                    and any(ext==k[0] and row["size"]==k[1] for k in files)):
                remaining -= row["size"]
                try:
                    item = materials.selected(cid,[path],{path:row["stamp"]})[0]
                    content = materials._snapshot(Path(case["path"]),item)
                    digest = hashlib.sha256(content).hexdigest()
                    if (ext,row["size"],digest) in files:
                        duplicates.append(dict(path=path,original=next(name for name,m in documents.items()
                                                if m.get("sha256")==digest and Path(name).suffix.lower()==ext)))
                        continue
                except (OSError,ValueError):
                    pass
            unresolved("doc:"+change,dict(path=path,stamp=row["stamp"],kind="案卷变动"))
        if impacts:
            blockers.append(f"{len(impacts)} 项变动或其他未决尚未判断对本版的影响")
    return dict(blockers=blockers, version=ver, id=jid, impacts=impacts, duplicates=duplicates, title=current["title"])


def impact(cid, data):
    from library import scan, info
    with lock:
        scan(cid)
        s = info(cid,target=data["id"],verify=True)["delivery"]
        guard(s["version"] and data.get("version")==s["version"],"请先检查本版及其变动")
        valid = {x["token"] for x in s["impacts"]}
        items = data.get("items")
        guard(isinstance(items,list) and items and data.get("confirm")=="已核实不影响本版",
              "只记录已逐项核实不影响本版的事项，影响不明或需要改稿请重新复核")
        with db() as c:
            for item in items:
                guard(isinstance(item,dict) and item.get("token") in valid and
                      isinstance(item.get("reason"),str) and 0<len(item["reason"].strip())<=1500,
                      "请逐项提供检查返回的编号和不影响本版的具体理由")
                valid.remove(item["token"])
                c.execute("insert into delivery_impact values(?,?,?,?,?,?)",
                          (cid,s["id"],s["version"],item["token"],item["reason"].strip(),now()))
        return info(cid,target=data["id"],verify=True)["delivery"]


def verify_item(cid, data):
    """File-backed factual follow-up. No conclusions from OCR, active revisions or model opinion."""
    from library import scan, mirror
    from reading import extract
    guard(set(data) <= {"cid","id","path","stamp","quote","answer"},
          "核实记录须提供本案原件和明确引文")
    nid, name, stamp, quote, answer = [data.get(k) for k in ("id","path","stamp","quote","answer")]
    guard(all(isinstance(x,str) and x.strip() for x in (nid,name,stamp,quote,answer))
          and 2<=len(quote.strip())<=2000 and len(answer.strip())<=2000,
          "请提供记录编号、原件、版本、唯一引文及具体核对结论")
    with lock:
        scan(cid)
        with db() as c:
            rows_found = rows(c,"select * from notes where cid=? and id=? and done=0",cid,nid)
            guard(rows_found and rows_found[0]["kind"] in ("待决","补件")
                  and category(rows_found[0]) in ("AI 待核","一般","补件"),
                  "只核实待核、补件或一般事实，律师决策不能代为处理")
            n = rows_found[0]
            guard(not re.search(r"印章|签章|签名|签字|真伪|手写|原图|修订|公式|是否同意|风险取舍",
                                n["body"].split("\n",1)[0]),
                  "该问题须核原件或由律师决定，不能凭文字引文处理")
            root = Path(get(c,cid)["path"])
            guard(root.is_dir() and root.resolve()==root, "项目目录不可用")
        item = materials.selected(cid,[name],{name:stamp})[0]
        raw = materials._snapshot(root,item)
        ext = Path(name).suffix.lower()
        body,warnings = extract(raw,ext)
        guard(not warnings, "存在提取限制，须另行核对完整原件")
        if ext == ".docx":
            body = re.sub(r"(?m)^\[word/[^\]]+\] ", "", body)
        if ext == ".pdf":
            body = re.sub(r"(?m)^第\d+页\n","",body)
        guard(body.count(quote)==1, "引文无法在原文中唯一定位")
        item["sha256"]=hashlib.sha256(raw).hexdigest()
        materials.verify_content(cid,[item])
        with db() as c:
            c.execute("insert into delivery_evidence values(?,?,?,?,?,?,?,?)",
                      (nid,cid,name,stamp,item["sha256"],quote,answer,now()))
            # Keep the quoted supporting material local; synced summaries get no quote.
            status = answer if n["kind"]=="待决" else "已核对补件，依据及核对意见留在本机"
            guard(c.execute("update notes set answer=?,done=1,stamp=? where cid=? and id=? and done=0",
                            (status, now(), cid, nid)).rowcount,"事项已变化")
        mirror(cid)
    return dict(id=nid, path=name, sha256=item["sha256"], result="核对结果已记录，交付前仍须检查本版")
