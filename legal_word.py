"""Black-and-white A4 exports for the local workbench. No cloud or macro content."""

import re
from io import BytesIO
from datetime import datetime
from docx import Document
from document_check import verify, sizes_for
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Mm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT


def elem(name, **attrs):
    tag = OxmlElement("w:" + name)
    for k, v in attrs.items():
        tag.set(qn("w:" + k), str(v))
    return tag


def save_new(folder, title, body, fmt, orientation="auto", heading_pt=14):
    if fmt not in ("docx", "md"):
        raise ValueError("请选择 Word 或 Markdown")
    payload = (
        render(body, orientation, heading_pt) if fmt == "docx" else body.encode("utf8")
    )
    return save_bytes(folder, title, payload, fmt)


def save_bytes(folder, title, payload, fmt):
    if fmt not in ("docx", "md"):
        raise ValueError("请选择 Word 或 Markdown")
    name = re.sub(r'[_\\/:*?"<>|\x00-\x1f]+', " ", title)
    name = " ".join(name.split()).strip(" .")[:58] or "文稿"
    stamp = datetime.now()
    name = (
        re.sub(r"^\d{4}(?:年|-|/)?\d{1,2}(?:月|-|/)?\d{1,2}日?\s+", "", name) or "文稿"
    )
    for pattern in (
        "%Y年%m月%d日",
        "%Y年%m月%d日%H时%M分%S秒",
        "%Y年%m月%d日%H时%M分%S秒%f",
    ):
        target = folder / (stamp.strftime(pattern) + " " + name + "." + fmt)
        try:
            with target.open("xb") as f:
                f.write(payload)
        except FileExistsError:
            continue
        return target
    raise ValueError("同名文件已存在，请稍后重试")


def font(r, size, bold=False):
    r.font.name = "宋体"
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.color.rgb = RGBColor(0, 0, 0)
    fonts = r._element.get_or_add_rPr().rFonts
    for attr in list(fonts.attrib):
        if "theme" in attr.lower():
            del fonts.attrib[attr]
    for slot in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(qn("w:" + slot), "宋体")


def para(p, text, kind="body", bold=False):
    heading = kind in ("title", "head", "sub", "third", "fourth")
    size = p.style.font.size.pt
    indent = kind in ("head", "sub", "third", "fourth", "body")
    fmt = p.paragraph_format
    fmt.line_spacing = 1.5
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(6 if kind == "title" else 0)
    fmt.keep_with_next = heading
    fmt.widow_control = True
    fmt.left_indent = fmt.right_indent = Pt(0)
    fmt.first_line_indent = Pt(size * 2 if indent else 0)
    props = p._p.get_or_add_pPr()
    props.ind.set(qn("w:firstLineChars"), "200" if indent else "0")
    props.insert_element_before(elem("snapToGrid", val="0"), "w:spacing", "w:ind")
    p.alignment = (
        Align.CENTER
        if kind == "title" or (kind == "cell" and bold)
        else Align.JUSTIFY
        if kind == "body"
        else Align.LEFT
    )
    if kind == "signature":
        p.alignment = Align.RIGHT
    for chunk in re.split(r"(\*\*[^*\n]+\*\*)", text):
        if not chunk:
            continue
        strong = chunk.startswith("**") and chunk.endswith("**") and len(chunk) > 4
        font(
            p.add_run(chunk[2:-2] if strong else chunk), size, heading or bold or strong
        )


def cells(s):
    return [
        v.strip().replace(r"\|", "|")
        for v in re.split(r"(?<!\\)\|", s.strip().strip("|"))
    ]


def table(doc, rows, width):
    n = len(rows[0])
    if n > 30:
        raise ValueError("表格列数过多，请先核对版式")
    t = doc.add_table(rows=len(rows), cols=n)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    props = t._tbl.tblPr
    for tag in props.xpath("./w:tblLook|./w:tblStyle"):
        props.remove(tag)
    frame = elem("tblBorders")
    for k in ["top", "left", "bottom", "right", "insideH", "insideV"]:
        frame.append(elem(k, val="single", sz="4", color="000000"))
    props.insert_element_before(frame, "w:tblLayout")
    props.append(
        elem(
            "tblLook",
            val="0600",
            firstRow=0,
            lastRow=0,
            firstColumn=0,
            lastColumn=0,
            noHBand=1,
            noVBand=1,
        )
    )
    weights = [max(5, min(19, max(len(row[i]) for row in rows))) for i in range(n)]
    sizes = [int(width * w / sum(weights)) for w in weights]
    for j, c in enumerate(t.columns):
        c.width = sizes[j]
    for i, row in enumerate(rows):
        tr = t.rows[i]
        if not i:
            tr._tr.get_or_add_trPr().append(elem("tblHeader"))
        for j, c in enumerate(tr.cells):
            c.width = sizes[j]
            c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            c.paragraphs[0].style = "表格文字"
            para(c.paragraphs[0], row[j], "cell", not i)
            if i and re.fullmatch(r"[¥￥+-]?[0-9][0-9,]*(?:\.[0-9]+)?%?", row[j]):
                c.paragraphs[0].alignment = Align.RIGHT
    return t


def page(sec, wide):
    sec.orientation = WD_ORIENT.LANDSCAPE if wide else WD_ORIENT.PORTRAIT
    sec.page_width, sec.page_height = (Mm(297), Mm(210)) if wide else (Mm(210), Mm(297))


def footer(sec):
    p = sec.footer.paragraphs[0]
    p.alignment = Align.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    for kind in ("begin", "instruction", "separate", "value", "end"):
        run = p.add_run()
        font(run, 10.5)
        if kind == "instruction":
            x = elem("instrText")
            x.set(qn("xml:space"), "preserve")
            x.text = " PAGE "
            run._r.append(x)
        elif kind == "value":
            run.text = "1"
        else:
            run._r.append(elem("fldChar", fldCharType=kind))


def wide_table(rows):
    # Measure the column labels and the longest cell in each column.
    cols = len(rows[0])
    units = sum(min(13, max(4, max(len(r[j]) for r in rows))) for j in range(cols))
    return cols >= 6 or (cols >= 4 and units > 42)


def sections(blocks, orientation):
    if orientation not in ("auto", "portrait", "landscape"):
        raise ValueError("纸张方向请选择自动、纵向或横向")
    if orientation != "auto":
        return [orientation == "landscape"] * len(blocks)
    wide = [kind == "table" and wide_table(data) for kind, data in blocks]
    if not any(wide):
        return wide
    # Avoid near-empty pages for a short cover note surrounding a wide schedule.
    for i, (kind, data) in enumerate(blocks):
        if wide[i]:
            j = i - 1
            if (
                j >= 0
                and blocks[j][0] == "body"
                and len(blocks[j][1]) <= 120
                and (
                    re.search(
                        "下表|见表|列示|单位为|单位[：:]|表中|对照如下|明细如下",
                        blocks[j][1],
                    )
                    or (
                        j > 0 and blocks[j - 1][0] in ("head", "sub", "third", "fourth")
                    )
                )
            ):
                wide[j] = True
                j -= 1
            while j >= 0 and blocks[j][0] in (
                "title",
                "head",
                "sub",
                "third",
                "fourth",
            ):
                wide[j] = True
                j -= 1
    i = 0
    while i < len(blocks):
        if wide[i]:
            i += 1
            continue
        j = i
        while j < len(blocks) and not wide[j]:
            j += 1
        if sum(len(str(value)) for _, value in blocks[i:j]) <= 220:
            wide[i:j] = [True] * (j - i)
        i = j
    return wide


def chinese(n):
    digits = "零一二三四五六七八九"
    if n < 10:
        return digits[n]
    if n >= 100:
        return str(n)
    return (
        (digits[n // 10] if n >= 20 else "") + "十" + (digits[n % 10] if n % 10 else "")
    )


def numbered(kind, text, counts):
    levels = ("head", "sub", "third", "fourth")
    if kind not in levels:
        return text
    level = levels.index(kind)
    counts[level] += 1
    counts[level + 1 :] = [0] * (3 - level)
    n = counts[level]
    if re.match(
        r"^(?:第.{1,10}[章条节编款项]|附件|附表|附录|[一二三四五六七八九十百零]+[、.]|[（(][一二三四五六七八九十百零0-9]+[）)]|[0-9]+[.．、)]|[A-Za-z][.、]|[0-9]{4}年)",
        text,
    ):
        return text
    return (
        chinese(n) + "、",
        "（" + chinese(n) + "）",
        str(n) + ". ",
        "（" + str(n) + "）",
    )[level] + text


def render(body, orientation="auto", heading_pt=14):
    sizes = sizes_for(heading_pt)
    doc = Document()
    sec = doc.sections[0]
    footer(sec)
    sec.top_margin = sec.bottom_margin = Mm(25.4)
    sec.left_margin = sec.right_margin = Mm(31.8)
    for tag in sec._sectPr.xpath("./w:docGrid"):
        sec._sectPr.remove(tag)
    settings = doc.settings.element
    for x in settings.xpath("./w:view|./w:zoom"):
        settings.remove(x)
    settings.insert(0, elem("view", val="print"))
    settings.insert(1, elem("zoom", percent="100"))
    props = doc.core_properties
    props.author = props.last_modified_by = props.comments = props.title = (
        props.subject
    ) = ""
    props.created = props.modified = datetime.now()
    # Keep only plain table styles. The bundled template includes unused colored presets.
    for style in list(doc.styles):
        if (
            style.element.get(qn("w:type")) == "table"
            and style.style_id != "TableNormal"
        ):
            style.delete()
    for label in ("表格文字", "称谓", "落款"):
        doc.styles.add_style(label, WD_STYLE_TYPE.PARAGRAPH).base_style = doc.styles[
            "Normal"
        ]
    for style_name, size in sizes.items():
        style = doc.styles[style_name]
        font(style, size, style_name == "Title" or style_name.startswith("Heading"))
        indent = style_name == "Normal" or style_name.startswith("Heading")
        style.paragraph_format.first_line_indent = Pt(size * 2 if indent else 0)
        style.element.pPr.ind.set(qn("w:firstLineChars"), "200" if indent else "0")
        if style_name == "Normal":
            style.paragraph_format.alignment = Align.JUSTIFY
        if style_name in ("Title", "Footer"):
            style.paragraph_format.alignment = Align.CENTER
        if style_name.startswith("Heading") or style_name in ("称谓", "表格文字"):
            style.paragraph_format.alignment = Align.LEFT
        if style_name == "落款":
            style.paragraph_format.alignment = Align.RIGHT
        for node in style.element.xpath(
            "./w:rPr/w:szCs|./w:rPr/w:kern|./w:rPr/w:spacing|./w:link"
        ):
            node.getparent().remove(node)
        style.paragraph_format.line_spacing = 1.5
        style.paragraph_format.space_before = Pt(0)
        style.paragraph_format.space_after = Pt(0)
        for tag in style.element.xpath(".//w:pBdr|.//w:shd"):
            tag.getparent().remove(tag)
    blocks = []
    lines = body.strip().splitlines()
    # A separate internal warning must not hide a plain-text document title.
    suffix = r"(?:意见(?:书)?|法律意见|报告|情况说明|说明函?|合同|协议书?|通知书?|起诉状|答辩状|申请书|代理词|律师函|备忘录|清单|方案|纪要|承诺书|告知函|复函|确认函|核对函|建议书|请示|决定书|声明|工作指引)$"
    numbered_title = r"^(?:[一二三四五六七八九十百]+、|（[一二三四五六七八九十百]+）|[0-9]+[.．](?![0-9])|（[0-9]+）)[^。；！？]{1,48}$"

    def unbold(t):
        m = re.fullmatch(r"\*\*([^*]+)\*\*", t)
        return m[1].strip() if m else t

    i = 0
    while i < len(lines):
        t = lines[i].strip()
        i += 1
        if not t:
            continue
        if "|" in t and i < len(lines) and "|" in lines[i]:
            header, divider = cells(t), cells(lines[i])
            if (
                len(header) >= 2
                and len(header) == len(divider)
                and all(re.fullmatch(r":?-{2,}:?", item) for item in divider)
            ):
                rows = [header]
                i += 1
                while (
                    i < len(lines)
                    and "|" in lines[i]
                    and len(cells(lines[i])) == len(header)
                ):
                    rows.append(cells(lines[i]))
                    i += 1
                blocks.append(("table", rows))
                continue
        kind = "body"
        unwrapped = unbold(t)
        first = not blocks or (
            i <= 6 and blocks[0][1] == "内部审阅稿 · 不可直接对外" and len(blocks) <= 3
        )
        if re.match(numbered_title, unwrapped) or (
            first and re.search(suffix, unwrapped)
        ):
            t = unwrapped
        h = re.match(r"^(#{1,6})\s+(.+)$", t)
        if h:
            kind = {1: "title", 2: "head", 3: "sub", 4: "third"}.get(
                len(h[1]), "fourth"
            )
            t = unbold(h[2])
            if re.match(numbered_title, t):
                kind = (
                    "head"
                    if "、" in t[:5] and not t.startswith("（")
                    else "sub"
                    if re.match(r"^（[一二三四五六七八九十百]", t)
                    else "fourth"
                    if t.startswith("（")
                    else "third"
                )
        elif (
            i <= 6
            and len(t) <= 45
            and t.endswith("：")
            and (
                t.startswith(("致", "尊敬的"))
                or t.endswith(("公司：", "法院：", "先生：", "女士："))
            )
        ):
            kind = "salutation"
        elif len(t) <= 48 and re.fullmatch(
            r"[一二三四五六七八九十百]+、[^。；！？]+", t
        ):
            kind = "head"
        elif len(t) <= 48 and re.fullmatch(
            r"（[一二三四五六七八九十百]+）[^。；！？]+", t
        ):
            kind = "sub"
        elif len(t) <= 48 and re.fullmatch(r"\d+[.．](?!\d)[^。；！？]+", t):
            kind = "third"
        elif len(t) <= 48 and re.fullmatch(r"（\d+）[^。；！？]+", t):
            kind = "fourth"
        elif (
            first
            and len(t) <= 55
            and re.search(suffix, t)
            and not re.search("[，。；！？]", t)
        ):
            kind = "title"
        elif i >= len(lines) - 3 and (
            re.fullmatch(
                r"[〇零一二三四五六七八九十0-9]{4}年[一二三四五六七八九十0-9]{1,3}月[一二三四五六七八九十0-9]{1,3}日",
                t,
            )
            or re.fullmatch(r"[^，。；：]{2,35}律师事务所", t)
        ):
            kind = "signature"
        blocks.append((kind, t))
    styles = {
        "salutation": "称谓",
        "signature": "落款",
        "title": "Title",
        "head": "Heading 1",
        "sub": "Heading 2",
        "third": "Heading 3",
        "fourth": "Heading 4",
    }
    directions = sections(blocks, orientation)
    counts = [0] * 4
    for idx, ((kind, t), wide) in enumerate(zip(blocks, directions)):
        if idx and wide != directions[idx - 1]:
            sec = doc.add_section(WD_SECTION.NEW_PAGE)
            spacer = doc.paragraphs[-1]
            spacer.paragraph_format.line_spacing = Pt(1)
            spacer.paragraph_format.space_after = Pt(0)
        if not idx or wide != directions[idx - 1]:
            page(sec, wide)
        if kind == "table":
            table(doc, t, sec.page_width - sec.left_margin - sec.right_margin)
        else:
            para(
                doc.add_paragraph(style=styles.get(kind, "Normal")),
                numbered(kind, t, counts),
                kind,
            )
    stream = BytesIO()
    doc.save(stream)
    data = stream.getvalue()
    verify(data, heading_pt)
    return data
