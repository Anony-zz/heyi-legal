"""Apply exact, nonoverlapping tracked changes to a copy of an indexed Word original."""

import re
from io import BytesIO
from zipfile import ZipFile, BadZipFile
from datetime import datetime, timezone
from copy import deepcopy
from lxml import etree as ET
from docx.oxml.ns import qn

REL = "http://schemas.openxmlformats.org/package/2006/relationships"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
CONTENT = "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
NS = {"w": qn("w:p")[1:].split("}")[0]}


def node(local, **attrs):
    return ET.Element(
        qn("w:" + local), {qn("w:" + key): str(val) for key, val in attrs.items()}
    )


def txt(tag, text):
    n = node(tag)
    n.set(qn("xml:space"), "preserve")
    n.text = text
    return n


def segment(run, text, tag="t"):
    r = node("r")
    style = run.find(qn("w:rPr"))
    if style is not None:
        r.append(deepcopy(style))
    r.append(txt(tag, text))
    return r


def paragraphs(root):
    for p in root.iter(qn("w:p")):
        if any(
            a.tag
            in (
                qn("w:del"),
                qn("w:ins"),
                qn("w:sdt"),
                qn("w:moveFrom"),
                qn("w:moveTo"),
                qn("w:txbxContent"),
            )
            for a in p.iterancestors()
        ):
            continue
        if p.xpath(".//w:fldChar|.//w:instrText|.//w:fldSimple", namespaces=NS):
            continue
        runs = []
        for part in list(p) + [None]:
            if (
                part is not None
                and part.tag == qn("w:r")
                and all(z.tag in (qn("w:t"), qn("w:rPr")) for z in part)
                and not part.xpath(".//w:rPrChange", namespaces=NS)
            ):
                value = "".join(part.itertext(qn("w:t")))
                if value:
                    runs.append((part, value))
                    continue
            if runs:
                yield runs
            runs = []


def apply(original, edits, author="审阅人"):
    if not isinstance(author, str) or not author.strip() or len(author) > 60:
        raise ValueError("请填写有效修订人")
    if not isinstance(edits, list) or not 1 <= len(edits) <= 100:
        raise ValueError("请指定需要修订或批注的具体文字")
    try:
        with ZipFile(BytesIO(original)) as z:
            if (
                len(z.namelist()) != len(set(z.namelist()))
                or sum(x.file_size for x in z.infolist()) > 90000000
            ):
                raise ValueError("原稿过大或包结构异常")
            if any(
                k.lower().startswith("_xmlsignatures/")
                or k.lower().endswith("vbaproject.bin")
                for k in z.namelist()
            ):
                raise ValueError("签名或含宏文档请使用原生客户端核对")
            data = {n: z.read(n) for n in z.namelist()}
    except BadZipFile:
        raise ValueError("请使用未加密的 Word 原稿")

    def parse(name):
        raw = data.get(name, b"")
        if not raw or b"<!DOCTYPE" in raw:
            raise ValueError("原稿结构不支持安全修订")
        return ET.fromstring(raw, ET.XMLParser(resolve_entities=False, no_network=True))

    def put(name, x):
        data[name] = ET.tostring(
            x, encoding="UTF-8", xml_declaration=True, standalone=True
        )

    root = parse("word/document.xml")
    if "word/settings.xml" in data:
        settings = parse("word/settings.xml")
        for guard in settings.xpath(
            "//w:documentProtection|//w:writeProtection", namespaces=NS
        ):
            if guard.get(qn("w:enforcement"), "1") not in ("0", "false", "off"):
                raise ValueError("原稿受保护，请在原生客户端处理")
        track = settings.find(qn("w:trackRevisions"))
        if track is None:
            track = node("trackRevisions")
            prior = {
                "writeProtection",
                "view",
                "zoom",
                "removePersonalInformation",
                "removeDateAndTime",
                "doNotDisplayPageBoundaries",
                "displayBackgroundShape",
                "printPostScriptOverText",
                "printFractionalCharacterWidth",
                "printFormsData",
                "embedTrueTypeFonts",
                "embedSystemFonts",
                "saveSubsetFonts",
                "saveFormsData",
                "mirrorMargins",
                "alignBordersAndEdges",
                "bordersDoNotSurroundHeader",
                "bordersDoNotSurroundFooter",
                "gutterAtTop",
                "hideSpellingErrors",
                "hideGrammaticalErrors",
                "activeWritingStyle",
                "proofState",
                "formsDesign",
                "attachedTemplate",
                "linkStyles",
                "stylePaneFormatFilter",
                "stylePaneSortMethod",
                "documentType",
                "mailMerge",
                "revisionView",
            }
            index = next(
                (
                    i
                    for i, x in enumerate(settings)
                    if isinstance(x.tag, str) and ET.QName(x).localname not in prior
                ),
                len(settings),
            )
            settings.insert(index, track)
        track.set(qn("w:val"), "1")
        put("word/settings.xml", settings)
    else:
        raise ValueError("原稿缺少 Word 设置部件，请使用原生客户端修订")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    counter = (
        max(
            [0]
            + [
                int(v)
                for k, part in data.items()
                if k.startswith("word/") and k.endswith(".xml")
                for v in re.findall(rb'\bw:id="([0-9]+)"', part)
            ]
        )
        + 1
    )

    def meta():
        nonlocal counter
        counter += 1
        return dict(author=author, date=now, id=counter)

    groups = [(runs, "".join(v for _, v in runs)) for runs in paragraphs(root)]
    # A matching passage in a field or prior insertion makes the target ambiguous too.
    visible = ["".join(p.itertext(qn("w:t"))) for p in root.iter(qn("w:p"))]
    planned = {}
    for num, edit in enumerate(edits, 1):
        if not isinstance(edit, dict):
            raise ValueError("修订项目格式无效")
        old = edit.get("original")
        new = edit.get("replacement", old)
        comment = edit.get("comment", "")
        if (
            not all(
                isinstance(v, str) and not any(c in v for c in "\r\n\t")
                for v in (old, new, comment)
            )
            or not old.strip()
            or (old == new and not comment.strip())
        ):
            raise ValueError(f"第{num}项须使用准确的单段文字并给出修改或批注")
        hits = []
        for k, (_, text) in enumerate(groups):
            start = text.find(old)
            if start >= 0:
                hits.append((k, start))
                if text.find(old, start + 1) >= 0:
                    hits.append((k, -1))
        if len(hits) != 1 or sum(v.count(old) for v in visible) != 1:
            raise ValueError(
                f"第{num}项无法唯一定位，请带上相邻原文或检查已有修订和复杂域"
            )
        k, a = hits[0]
        b = a + len(old)
        if any(a < y and b > x for x, y, *_ in planned.get(k, [])):
            raise ValueError("修订范围重叠，请合并")
        planned.setdefault(k, []).append((a, b, new, comment))
    if any(x.get("comment") for x in edits):
        name = "word/comments.xml"
        relname = "word/_rels/document.xml.rels"
        rels = (
            parse(relname)
            if relname in data
            else ET.Element("{" + REL + "}Relationships", nsmap={None: REL})
        )
        partlinks = [v for v in rels if v.get("Type") == R + "/comments"]
        if partlinks and partlinks[0].get("Target") not in (
            "comments.xml",
            "/word/comments.xml",
        ):
            raise ValueError("非标准批注部件，请在原生客户端操作")
        if not partlinks:
            rid = 1
            while "rId" + str(rid) in {v.get("Id") for v in rels}:
                rid += 1
            ET.SubElement(
                rels,
                "{" + REL + "}Relationship",
                Type=R + "/comments",
                Id="rId" + str(rid),
                Target="comments.xml",
            )
            put(relname, rels)
        if name in data:
            comments = parse(name)
        else:
            comments = ET.Element(qn("w:comments"), nsmap=NS)
            types = parse("[Content_Types].xml")
            ET.SubElement(
                types, "{" + CT + "}Override", PartName="/" + name, ContentType=CONTENT
            )
            put("[Content_Types].xml", types)
    for k, changes in planned.items():
        runs, text = groups[k]

        def pieces(a, b, tag="t"):
            pos = 0
            for run, value in runs:
                lo = max(a, pos)
                hi = min(b, pos + len(value))
                if lo < hi:
                    yield segment(run, text[lo:hi], tag)
                pos += len(value)

        out = []
        last = 0
        for a, b, new, comment in sorted(changes):
            out.extend(pieces(last, a))
            if comment:
                c = node("comment", **meta())
                comments.append(c)
                cr = node("r")
                cr.append(txt("t", comment))
                cp = node("p")
                cp.append(cr)
                c.append(cp)
                cid = c.get(qn("w:id"))
                out.append(node("commentRangeStart", id=cid))
            if text[a:b] != new:
                deletion = node("del", **meta())
                deletion.extend(pieces(a, b, "delText"))
                out.append(deletion)
                if new:
                    insertion = node("ins", **meta())
                    insertion.append(segment(next(pieces(a, b)), new))
                    out.append(insertion)
            else:
                out.extend(pieces(a, b))
            if comment:
                out.append(node("commentRangeEnd", id=cid))
                reference = node("r")
                reference.append(node("commentReference", id=cid))
                out.append(reference)
            last = b
        out.extend(pieces(last, len(text)))
        parent = runs[0][0].getparent()
        offset = parent.index(runs[0][0])
        parent[offset : offset + len(runs)] = out
    put("word/document.xml", root)
    if any(x.get("comment") for x in edits):
        put("word/comments.xml", comments)
    stream = BytesIO()
    with ZipFile(stream, "w", compression=8) as z:
        for k, v in data.items():
            z.writestr(k, v)
    return stream.getvalue()
