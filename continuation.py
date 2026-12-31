"""Explicit, matter-bound continuation. Never submit an earlier successful step twice."""
import json
from collections import Counter

import library as L
import materials
import models
import council
import delivery


def _original(cid, i):
    with L.db() as c:
        L.guard(not L.get(c, cid)["arch"], "历史项目不能接续")
        old = c.execute("select * from jobs where cid=? and id=?", (cid, i)).fetchone()
        L.guard(old and old["state"] == "未完成", "只接续本案未完成的任务")
        packet = json.loads(old["packet"])
        history = json.loads(old["history"])
        L.guard(packet.get("plan") and any(e.get("result") and e.get("inputHash") for e in history),
                "无可验证的成功步骤，请保留旧结果并另行核对任务")
        L.guard(not c.execute("""select 1 from delivery_jobs d join delivery_jobs e
                  on d.cid=e.cid and d.family=e.family and d.seq<e.seq
                  where d.cid=? and d.jid=? and e.jid not in (
                  select id from jobs where cid=? and json_extract(packet,'$._resumeFrom')=?)""",
                       (cid, i, cid, i)).fetchone(), "对应稿件已有更新的任务，请核对最新版")
        L.guard(not c.execute("""select 1 from notes where cid=? and stamp>? and
                    (kind in ('决策','事实') or (kind='待决' and done=1))""",
                    (cid,old["stamp"])).fetchone(), "中断后案情或决定有变化，请核实后按新口径办理")
    return packet, history


def resume(cid, d, enqueue):
    L.guard(set(d) <= {"cid", "id"} and d.get("id"), "接续只接受原任务编号，不得改变原文或分工")
    i = d["id"]
    with L.lock:
        packet, history = _original(cid, i)
        with L.db() as c:
            L.guard(not c.execute("""select 1 from jobs where cid=? and
                    json_extract(packet,'$._resumeFrom')=?""",(cid,i)).fetchone(),
                    "已经发起过接续，请查看原接续任务，勿重复提交")
        # Inputs are reloaded from the trusted task, never from the request.
        if packet.get("attachments"):
            materials.verify_content(cid, packet["attachments"])
        plan = council.route(dict(packet, source=packet.get("extra", packet["source"])))
        L.guard(plan == packet["plan"] and plan["main"] == packet["lead"],
                "原分工与现行限制不一致，已暂停接续")
        packet["_resumeFrom"] = i
        return dict(enqueue(cid, packet), parent=i)


def consult(cid, i, packet, track, *, docs=()):
    import ideas
    parent = packet.get("_resumeFrom")
    if not parent:
        packet = ideas.prepare(cid, packet, docs, track)
        return models.consult(packet, track, docs=docs)
    old, history = _original(cid, parent)
    L.guard(delivery.sha({k:v for k,v in packet.items() if k!="_resumeFrom"}) ==
            delivery.sha({k:v for k,v in old.items() if k!="_resumeFrom"}),
            "材料、提取结果或工作要求已变更，停止接续")
    replay = {}
    for h in history:
        if not h.get("result"):
            continue
        L.guard(h.get("inputHash"), "原步骤缺少核验凭据，不作自动重发")
        key = (h["model"],h["step"])
        L.guard(key not in replay, "历史步骤不唯一，请另行核对")
        replay[key] = dict(h, reusedFrom=h.get("reusedFrom",parent))
    packet = ideas.prepare(cid, packet, docs, track, history)
    return models.consult(packet,track,docs=docs,replay=replay)


def metrics(cid=None):
    """Only aggregate metadata. Separate absolute usage readings and observed calls."""
    counts = {n:Counter() for n in models.MODEL}
    by_model = {v:k for k,v in models.MODEL.items()}
    times = {n:[] for n in counts}
    summary = Counter()
    with L.db() as c:
        if cid:
            L.get(c,cid)
        for j in c.execute("""select state,history,json_extract(result,'$.contribution') as contribution,
                            json_extract(result,'$.edits') as edits from jobs""" +
                           (" where cid=?" if cid else ""), (cid,) if cid else ()):
            summary[j["state"]] += 1
            events = json.loads(j["history"])
            starts = {}
            for h in events:
                who=by_model.get(h.get("model"))
                if not who:
                    continue
                if h.get("quota"):
                    starts[h["step"].split(" · "+h["model"])[0],who]=h["time"]
                    counts[who]["started"]+=1
                if not h.get("result"):
                    continue
                if h.get("reusedFrom"):
                    counts[who]["reused"]+=1
                    continue
                counts[who]["returned"]+=1
                counts[who]["issues"]+=len(h["result"].get("issues",[]))
                counts[who]["dissent"]+=sum(x.get("vote")=="反对" for x in h["result"].get("positions",[]))
                k=(h["step"],who)
                secs=h.get("elapsed")
                if secs is None and k in starts:
                    secs=h["time"]-starts[k]
                if secs is not None and secs>=0:
                    times[who].append(secs)
            for who, r in json.loads(j["contribution"] or "{}").items():
                if who in counts:
                    counts[who]["acceptedEdits"] += int(r.get("acceptedEdits",0))
                    counts[who]["lawDisagreements"] += int(r.get("lawDisagreements",0))
            if j["edits"] is not None:
                summary["自动修订"]+=j["edits"]
    import statistics
    return dict(jobs=summary, roles={k:dict(counts[k],sample=len(v),medianSeconds=
                round(statistics.median(v),2) if v else None) for k,v in times.items()},
                scope="审阅角色记录，不含独立推敲或直接聊天。提出问题不等于被采纳，耗时只统计有起止记录的成功调用。")
