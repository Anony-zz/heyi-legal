"""Extract an individual verified byte snapshot. Never use the search index as source."""

import io
import logging
import json
import posixpath
import re
import subprocess
import zipfile
from pathlib import Path

MAX_BYTES = 64 * 1024**2
MAX_CHARS = 8_000_000


def _ocr(raw, pages=()):
    cmd = ["/usr/bin/swift", str(Path(__file__).resolve().with_name("read_ocr.swift"))]
    results = {}
    try:
        reply = subprocess.run(
            cmd + list(map(str, pages)),
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=75,
            check=False,
        ).stdout
    except subprocess.TimeoutExpired as exc:
        reply = exc.stdout or b""
    except OSError:
        return {}
    for line in reply.splitlines():
        try:
            results.update({int(k): v for k, v in json.loads(line).items()})
        except (ValueError, AttributeError):
            pass
    return results


def _pdf(raw):
    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    doc = PdfReader(io.BytesIO(raw))
    if doc.is_encrypted:
        raise ValueError("PDF 已加密，未读取")
    text, images, failed, notes = {}, [], [], []
    size = 0
    for n, page in enumerate(doc.pages, 1):
        try:
            body = page.extract_text() or ""
            if "\ufffd" in body:
                failed.append(n)
        except Exception:
            body = ""
            failed.append(n)
        size += len(body)
        if size > MAX_CHARS:
            raise ValueError("PDF 提取文本过长，请按原件分段核对")
        text[n] = body
        try:
            resources = page["/Resources"].get_object() if "/Resources" in page else {}
            xo = resources["/XObject"].get_object() if "/XObject" in resources else {}
            graphics = any(
                obj.get_object().get("/Subtype") in ("/Image", "/Form")
                for obj in xo.values()
            )
        except Exception:
            graphics = True
        if graphics or len(body.strip()) < 8 or n in failed:
            images.append(n)
        if "/Annots" in page:
            notes.append(n)
    alerts = []
    if failed:
        alerts.append(f"PDF 文本层异常，须核对第 {failed} 页")
    if notes:
        alerts.append(f"PDF 第 {notes} 页另有批注、链接或表单，须对照原件")
    ocr = _ocr(raw, images) if images else {}
    if images:
        alerts.append(
            f"第 {images} 页含图、图形或文字较少，识别结果仅作线索，图像及印章须核原件"
        )
        missing = [n for n in images if not ocr.get(n, "").strip()]
        if missing:
            alerts.append(f"第 {missing} 页无 OCR 结果，可能空白或识别失败")
    blocks = []
    for n, body in text.items():
        line = f"第{n}页\n" + body
        if ocr.get(n) and re.sub(r"\s+", "", ocr[n]) != re.sub(r"\s+", "", body):
            line += "\n〔图像识别，可能与文本层重复〕\n" + ocr[n]
        if body.strip() or ocr.get(n):
            blocks.append(line)
    if doc.trailer.get("/Root") and doc.trailer["/Root"].get("/AcroForm"):
        alerts.append("含填表域或签名域，须核对原件")
    return "\n".join(blocks), alerts


def _office(raw, ext):
    from lxml import etree

    blocks, alerts = [], []
    size = 0

    def add(s):
        nonlocal size
        size += len(s) + 1
        if size > MAX_CHARS:
            raise ValueError("文本过长，请按原件分段核对")
        blocks.append(s)

    def xml(name):
        parser = etree.XMLParser(
            resolve_entities=False, load_dtd=False, no_network=True
        )
        tree = etree.fromstring(z.read(name), parser)
        if tree.getroottree().docinfo.doctype:
            raise ValueError("检测到 XML 文档类型声明，未提取")
        return tree

    def local(el):
        return etree.QName(el).localname if isinstance(el.tag, str) else ""

    def attr(el, key):
        return next(
            (v for k, v in el.attrib.items() if k.rsplit("}", 1)[-1] == key), ""
        )

    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = z.namelist()
        if (
            len(names) > 10000
            or len(names) != len(set(names))
            or sum(i.file_size for i in z.infolist()) > 96 * 1024**2
            or any(i.flag_bits & 1 or i.file_size > 40 * 1024**2 for i in z.infolist())
        ):
            raise ValueError("文件包过大、异常或已加密，未提取")
        if any("/media/" in n or "/embeddings/" in n or "/charts/" in n for n in names):
            alerts.append("含图像、图表或嵌入对象，提取文字未覆盖对象本身，须核对原件")
        if ext in (".xlsx", ".xlsm"):
            shared = []
            if "xl/sharedStrings.xml" in names:
                shared = [
                    "".join(t.text or "" for t in x.iter("{*}t"))
                    for x in xml("xl/sharedStrings.xml").findall("{*}si")
                ]
            rels = {
                x.get("Id"): x.get("Target")
                for x in xml("xl/_rels/workbook.xml.rels")
                if x.get("TargetMode") != "External"
            }
            seen = set()
            for sheet in xml("xl/workbook.xml").iter("{*}sheet"):
                name = sheet.get("name")
                linked = rels.get(attr(sheet, "id"), "")
                part = posixpath.normpath(posixpath.join("xl", linked)).lstrip("/")
                if (
                    not part.startswith("xl/worksheets/")
                    or part not in names
                    or part in seen
                ):
                    alerts.append(f"工作表「{name}」异常或非单元格表，未提取")
                    continue
                seen.add(part)
                add(f"【工作表 {name} · {sheet.get('state', 'visible')}】")
                for cell in xml(part).iter("{*}c"):
                    val = cell.findtext("{*}v", "")
                    if cell.get("t") == "s" and val:
                        if not val.isdecimal():
                            raise ValueError("单元格引用异常")
                        val = shared[int(val)]
                    elif cell.get("t") == "inlineStr":
                        val = "".join(t.text or "" for t in cell.iter("{*}t"))
                    formula = cell.find("{*}f")
                    if formula is not None:
                        val = f"={formula.text or '〔共享公式待核〕'} 〔缓存 {val or '无'}〕"
                    if val:
                        add(f"{cell.get('r') or '坐标缺失'} {val}")
            alerts.append(
                "Excel 按原始值和公式缓存提取，未重算，日期、样式、批注及隐藏状态须核表"
            )
        else:
            word = ext == ".docx"
            pattern = (
                r"word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml"
                if word
                else r"ppt/(slides/slide|notesSlides/notesSlide|comments/comment)\d+\.xml"
            )
            parts = sorted(
                (n for n in names if re.fullmatch(pattern, n)),
                key=lambda n: (
                    re.sub(r"\d", "", n),
                    int(re.search(r"\d+", n)[0]) if re.search(r"\d+", n) else 0,
                ),
            )
            if (word and "word/document.xml" not in parts) or not parts:
                raise ValueError("未找到文档主体")
            revisions = False
            for part in parts:
                tree = xml(part)
                if word and any(
                    local(el) in ("numPr", "altChunk", "fldSimple")
                    for el in tree.iter()
                ):
                    if "自动编号、插入对象和动态域须核原件" not in alerts:
                        alerts.append("自动编号、插入对象和动态域须核原件")
                revisions |= any(
                    local(e) in ("ins", "del", "moveFrom", "moveTo", "delText")
                    for e in tree.iter()
                )
                tables = {t: i for i, t in enumerate(tree.iter("{*}tbl"), 1)}
                for i, p in enumerate(tree.iter("{*}p"), 1):
                    tokens = []
                    for item in p.iter():
                        tag = local(item)
                        if tag not in ("t", "delText", "br", "tab", "cr", "instrText"):
                            continue
                        ancestry = list(item.iterancestors())
                        if (
                            next((a for a in ancestry if local(a) == "p"), None)
                            is not p
                        ):
                            continue
                        piece = {"tab": "\t", "br": "\n", "cr": "\n"}.get(
                            tag, item.text or ""
                        )
                        if tag == "delText" or any(
                            local(a) in ("del", "moveFrom") for a in ancestry
                        ):
                            piece = f"〔删除或移出稿文 {piece}〕"
                        elif any(local(a) in ("ins", "moveTo") for a in ancestry):
                            piece = f"〔新增或移入稿文 {piece}〕"
                        elif tag == "instrText":
                            piece = f"〔域代码 {piece}〕"
                        tokens.append(piece)
                    if not tokens:
                        continue
                    table = next((t for t in p.iterancestors() if t in tables), None)
                    position = f"表{tables[table]} " if table is not None else ""
                    add(f"[{part} {position}段{i}] " + "".join(tokens))
                if part.startswith("ppt/comments/"):
                    for t in tree.iter("{*}text"):
                        add(f"[{part} 批注] " + (t.text or ""))
            if revisions:
                alerts.append("含修订，删除与新增文字分开标注，最终有效版本须核原件")
            if not word:
                alerts.append(
                    "演示文稿按内部页文件定位，实际页序、版式、图形与母版请核原件"
                )
    return "\n".join(blocks), alerts


def extract(raw: bytes, suffix: str) -> tuple[str, list[str]]:
    ext = "." + suffix.lower().lstrip(".")
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("原件为空或超过 64 MiB，未提取")
    try:
        if ext in (".txt", ".csv", ".md", ".json", ".log", ".tsv"):
            try:
                body = raw.decode(
                    "utf-16"
                    if raw.startswith((b"\xff\xfe", b"\xfe\xff"))
                    else "utf-8-sig"
                )
                alerts = []
            except UnicodeError:
                body = raw.decode("gb18030")
                alerts = ["按 GB18030 解码，请核对原始编码"]
            if "\0" in body:
                raise ValueError("正文疑似二进制，无法识别编码")
        elif ext in (".docx", ".xlsx", ".xlsm", ".pptx"):
            body, alerts = _office(raw, ext)
        elif ext == ".pdf":
            body, alerts = _pdf(raw)
        elif ext in (
            ".png",
            ".jpg",
            ".jpeg",
            ".heic",
            ".tiff",
            ".tif",
            ".bmp",
            ".webp",
        ):
            results = _ocr(raw)
            body = "\n".join(
                f"〔图片{n} OCR〕\n{v}" for n, v in results.items() if v.strip()
            )
            alerts = ["图片仅作本机 OCR，可能漏识，印章、手写及关键内容须对照原图"]
            missing = [n for n, body_text in results.items() if not body_text.strip()]
            if missing:
                alerts.append(f"第 {missing} 幅图像未识别出正文")
        else:
            raise ValueError("不支持该格式的自动文字提取")
        if len(body) > MAX_CHARS:
            raise ValueError("提取文字过长，请按原件分段核对")
        if not body.strip():
            return "", alerts + ["没有可读文字，须核对原件"]
        return body, alerts
    except UnicodeError as exc:
        raise ValueError("文本编码无法识别，请核对原件") from exc
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("原件解析异常，无法确认完整性") from exc
