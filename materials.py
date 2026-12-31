"""Resolve selected originals from the matter or verified same-client matters. Never send an index excerpt."""

from pathlib import Path
from contextlib import ExitStack
import os, stat, hashlib
from library import db, get, guard, same_client

LIMIT = 96 * 1024**2
EXTS = {
    ".txt",
    ".md",
    ".json",
    ".csv",
    ".docx",
    ".xlsx",
    ".pptx",
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".heic",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
    ".tsv",
    ".log",
}
SCOPE = "仅本案已授权材料"


RELATED_SCOPE = "本案及同一客户相关事项已授权材料"


def scope(data):
    return RELATED_SCOPE if data.get("relatedFiles") else SCOPE


def _group(c, cid, paths, versions):
    guard(
        isinstance(paths, list)
        and 0 < len(paths) <= 40
        and all(isinstance(s, str) and s for s in paths)
        and len(set(paths)) == len(paths),
        "请指定 1 至 40 份不同的事项原件",
    )
    if versions is not None:
        guard(
            isinstance(versions, dict) and set(versions) == set(paths),
            "请重新核对选中的版本",
        )
    for name in paths:
        rel = Path(name)
        guard(
            not rel.is_absolute()
            and str(rel) == name
            and rel.parts
            and not any(p.startswith((".", "~")) for p in rel.parts)
            and not any(ord(ch) < 32 or ch == "\\" for ch in name)
            and "sync-conflict" not in name.lower(),
            "只允许本案内无冲突的相对文件路径",
        )
        guard(rel.suffix.lower() in EXTS, "请先核对不支持的原件格式，未送审 · " + name)
        row = c.execute(
            "select stamp,size,kind from docs where cid=? and path=?", (cid, name)
        ).fetchone()
        guard(
            row and row["stamp"] != "missing" and "冲突" not in row["kind"],
            "请刷新本案索引并核对原件 · " + name,
        )
        guard(
            versions is None or row["stamp"] == versions[name],
            "预览后原件有变动，请重新选择 · " + name,
        )
        guard(0 < row["size"] <= 64 * 1024**2, "原件为空或超过 64 MiB · " + name)
        yield dict(path=name, stamp=row["stamp"], size=row["size"])


def selected(cid, paths, versions=None, related_files=None):
    """Validate selection metadata without opening files or guessing any related matter."""
    groups = [] if related_files is None else related_files
    guard(
        isinstance(paths, list)
        and isinstance(groups, list)
        and 0 < len(paths) + len(groups) <= 40,
        "每次请选择 1 至 40 份原件",
    )
    manifest = []
    seen = set()
    with db() as c:
        c.execute("BEGIN")
        guard(not get(c, cid)["arch"], "历史库仅用于本地检索")
        if paths:
            manifest.extend(_group(c, cid, paths, versions))
        else:
            guard(versions in (None, {}), "未选择本案原件，不应指定本案版本")
        for group in groups:
            guard(
                isinstance(group, dict)
                and set(group) <= {"cid", "paths", "versions", "purpose"},
                "关联事项只接受编号、用途及原件清单和版本",
            )
            other = group.get("cid")
            source, link = same_client(c, cid, other)
            guard(other not in seen, "同一关联事项的原件请合并列明")
            seen.add(other)
            purpose = group.get("purpose")
            guard(
                isinstance(purpose, str)
                and 0 < len(purpose.strip()) <= 300
                and any(ch.isalnum() for ch in purpose),
                "请说明关联事项的具体核对用途（300 字内）",
            )
            for m in _group(c, other, group.get("paths"), group.get("versions")):
                guard(len(manifest) < 40, "本案及关联事项每次合计最多 40 件")
                # No client identifier or verification evidence is included in the prompt.
                label = f"关联事项{len(seen)}/{m['path']}"
                m.update(
                    cid=other,
                    caseName=source["name"],
                    purpose=purpose.strip(),
                    label=label,
                    link=link,
                )
                manifest.append(m)
    guard(
        len({m.get("label", m["path"]) for m in manifest}) == len(manifest),
        "关联原件标识与本案路径重名，请分批核对",
    )
    guard(
        sum(m["size"] for m in manifest) <= LIMIT,
        "文件总量超过 96 MiB，请按争点分批，未截取材料",
    )
    return manifest


def recheck(cid, manifest):
    """Revalidate the original versions, including the identity binding at submission."""
    paths, versions, groups = [], {}, {}
    for m in manifest:
        if "cid" in m:
            group = groups.setdefault(
                m["cid"],
                dict(cid=m["cid"], paths=[], versions={}, purpose=m["purpose"]),
            )
            group["paths"].append(m["path"])
            group["versions"][m["path"]] = m["stamp"]
        else:
            paths.append(m["path"])
            versions[m["path"]] = m["stamp"]
    current = selected(cid, paths, versions, list(groups.values()))
    guard(
        all(
            all(
                m.get(k) == n.get(k)
                for k in ("cid", "path", "label", "stamp", "size", "purpose", "link")
            )
            for m, n in zip(manifest, current)
        )
        and len(current) == len(manifest),
        "原件或客户归属有变化，请重新核对范围",
    )
    return current


def _snapshot(root, item):
    # Resolve each component relative to an open directory. Do not follow aliases.
    name = item["path"]
    parts = Path(name).parts
    with ExitStack() as stack:

        def opened(part, flags, parent=None):
            fd = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | flags, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd

        base = opened("/", os.O_DIRECTORY)
        for folder in (*root.parts[1:], *parts[:-1]):
            base = opened(folder, os.O_DIRECTORY, base)
        fd = opened(parts[-1], os.O_NONBLOCK, base)
        before = os.fstat(fd)
        guard(
            stat.S_ISREG(before.st_mode) and before.st_nlink == 1,
            "不读取链接、特殊文件或多重硬链接 · " + name,
        )
        guard(
            f"{before.st_mtime_ns}:{before.st_size}" == item["stamp"]
            and 0 < before.st_size == item["size"] <= LIMIT,
            "原件已变化或为空，请刷新索引 · " + name,
        )
        with os.fdopen(fd, "rb", closefd=False) as f:
            raw = f.read(before.st_size + 1)
        after = os.fstat(fd)
        guard(
            len(raw) == before.st_size == after.st_size
            and before.st_ctime_ns == after.st_ctime_ns
            and os.path.samestat(
                after, os.stat(parts[-1], dir_fd=base, follow_symlinks=False)
            ),
            "读取期间原件有变化 · " + name,
        )
        return raw


def load_files(cid, manifest, extra=""):
    from reading import extract

    items = recheck(cid, manifest)
    chunks, docs = [], []
    total = len(extra)
    for m in items:
        name = m.get("label", m["path"])
        try:
            with db() as c:
                if "cid" in m:
                    source, link = same_client(c, cid, m["cid"])
                    guard(link == m["link"], "核对期间客户归属已发生变化")
                else:
                    source = get(c, cid)
                    guard(not source["arch"], "历史库仅用于本地检索")
                root = Path(source["path"])
                guard(
                    root.is_absolute() and root.resolve() == root and root.is_dir(),
                    "事项目录离线或路径已改变",
                )
                raw = _snapshot(root, m)
            body, warnings = extract(raw, Path(name).suffix.lower())
        except OSError as exc:
            raise ValueError("无法安全读取原件，请检查本地文件状态 · " + name) from exc
        except ValueError as exc:
            raise ValueError(name + " · " + str(exc)) from exc
        if not body.strip() and not warnings:
            warnings = ["没有可提取文字，请核对原图"]
        m.update(
            sha256=hashlib.sha256(raw).hexdigest(),
            characters=len(body),
            warnings=warnings,
        )
        chunks.append(
            f"【文件：{name}】\n"
            + (
                f"〔同一客户其他事项，仅用于 {m['purpose']}，勿混作本案事实〕\n"
                if "cid" in m
                else ""
            )
            + ("\n".join("〔待核〕" + w for w in warnings) + "\n" if warnings else "")
            + body
        )
        total += len(chunks[-1])
        guard(total < 270000, "材料超过单轮文字容量，请按争点分批，未截取或发送")
        docs.append((name, raw))
    if any("cid" in m for m in items):
        recheck(cid, items)
    if extra.strip():
        chunks.append("【另附文字】\n" + extra)
    return "\n\n".join(chunks), items, docs


def verify_content(cid, manifest):
    """Check the actual selected bytes as well as ownership and index metadata."""
    if not manifest:
        return
    current = recheck(cid, manifest)
    for expected, item in zip(manifest, current):
        label = item.get("label", item["path"])
        guard(expected.get("sha256"), "原件没有本版内容指纹，须重新核对 · " + label)
        with db() as c:
            if "cid" in item:
                source, revision = same_client(c, cid, item["cid"])
                guard(item["link"] == revision, "关联客户归属变更")
            else:
                source = get(c, cid)
            root = Path(source["path"])
            guard(not source["arch"] and root.is_absolute() and root.resolve() == root
                  and root.is_dir(), "原件目录不可用 · " + label)
            try:
                raw = _snapshot(root, item)
            except OSError as exc:
                raise ValueError("无法核对最新原件 · " + label) from exc
        guard(hashlib.sha256(raw).hexdigest() == expected["sha256"],
              "原件内容已变化，须按新材料复核 · " + label)
    recheck(cid, manifest)
