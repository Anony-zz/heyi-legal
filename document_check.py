"""Validate explicit formatting of freshly generated workbench documents before release.

For pristine documents only. Do not flatten or modify supplied originals or templates.
"""

from io import BytesIO
from docx import Document
from docx.oxml.ns import qn
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
import re

SIZES = {
    "Title": 22,
    "Heading 1": 14,
    "Heading 2": 14,
    "Heading 3": 12,
    "Heading 4": 12,
    "Normal": 12,
    "称谓": 12,
    "落款": 12,
    "表格文字": 10.5,
    "Footer": 10.5,
}


def sizes_for(heading_pt):
    if heading_pt not in (12, 14):
        raise ValueError("一、二级标题请统一选用四号或小四")
    return {**SIZES, "Heading 1": heading_pt, "Heading 2": heading_pt}


def verify(data, heading_pt=None):
    doc = Document(BytesIO(data))
    if heading_pt is None:
        if "Heading 1" not in doc.styles or doc.styles["Heading 1"].font.size is None:
            raise ValueError("文书格式检查未通过，缺少一级标题样式")
        heading_pt = doc.styles["Heading 1"].font.size.pt
    sizes = sizes_for(heading_pt)
    errors = []

    def require(ok, loc, msg):
        if not ok and len(errors) < 10:
            errors.append(f"{loc}{msg}")

    def attr(node, key):
        return node.get(qn("w:" + key)) if node is not None else None

    def typeset(r, style, loc):
        pr = r._element.find(qn("w:rPr"))
        if pr is None:
            require(False, loc, "未明确字体字号")
            return
        fonts = pr.find(qn("w:rFonts"))
        require(
            fonts is not None
            and all(
                attr(fonts, s) == "宋体" for s in ("ascii", "hAnsi", "eastAsia", "cs")
            )
            and not any("theme" in k.lower() for k in fonts.attrib),
            loc,
            "应统一为宋体",
        )
        c = pr.find(qn("w:color"))
        require(
            attr(c, "val") == "000000" and not attr(c, "themeColor"), loc, "应为黑色"
        )
        require(
            attr(pr.find(qn("w:sz")), "val") == str(int(sizes[style] * 2)),
            loc,
            f"应为{sizes[style]}磅",
        )
        if style.startswith("Heading") or style == "Title":
            require(r.font.bold is True, loc, "标题应加粗")

    for i, sec in enumerate(doc.sections, 1):
        loc = f"第{i}节"
        expected = (297, 210) if sec.orientation == WD_ORIENT.LANDSCAPE else (210, 297)
        values = (
            sec.page_width,
            sec.page_height,
            sec.top_margin,
            sec.bottom_margin,
            sec.left_margin,
            sec.right_margin,
        )
        require(
            all(
                x is not None and abs(x.mm - v) < 0.1
                for x, v in zip(values, (*expected, 25.4, 25.4, 31.8, 31.8))
            ),
            loc,
            "纸张或页边距不符合 A4 规范",
        )
        require(
            not sec._sectPr.xpath("./w:pgNumType/@w:start|./w:titlePg"),
            loc,
            "页码设置不连续",
        )
        foot = sec.footer.paragraphs
        require(
            len(foot) == 1
            and foot[0].alignment == Align.CENTER
            and "PAGE" in [t.strip() for t in foot[0]._p.xpath(".//w:instrText/text()")]
            and foot[0]._p.xpath(".//w:fldChar/@w:fldCharType")
            == ["begin", "separate", "end"],
            loc,
            "缺少居中动态页码",
        )
        for p in foot:
            for r in p.runs:
                typeset(r, "Footer", loc + "页脚")
    require(len(doc.sections) > 0, "文稿", "缺少页面设置")
    require(
        doc.settings.element.xpath("./w:view/@w:val") == ["print"]
        and doc.settings.element.xpath("./w:zoom/@w:percent") == ["100"],
        "视图",
        "应为页面视图 100%",
    )
    require(
        not doc.element.xpath(
            ".//w:shd|.//w:highlight|.//w:tblStyle|.//w:background|.//w:pBdr"
        ),
        "文稿",
        "有底纹、突出显示、表格样式或装饰线",
    )

    def verify_indent(el, pf, name, loc):
        indent = name == "Normal" or name.startswith("Heading")
        require(
            el.xpath("./w:pPr/w:ind/@w:firstLineChars")
            == (["200"] if indent else ["0"])
            and pf.first_line_indent is not None
            and pf.first_line_indent.pt == (sizes[name] * 2 if indent else 0)
            and not el.xpath("./w:pPr/w:ind/@w:hangingChars|./w:pPr/w:ind/@w:hanging"),
            loc,
            "首行缩进不符",
        )
        if indent:
            require(
                pf.space_before == pf.space_after == 0 and pf.line_spacing == 1.5,
                loc,
                "应为1.5倍行距，段前段后为零",
            )

    for name in sizes:
        if name in ("Heading 1", "Heading 2", "Normal"):
            require(name in doc.styles, name, "缺少样式")
        if name in doc.styles:
            style = doc.styles[name]
            typeset(style, name, "样式 " + name + " ")
            verify_indent(
                style.element, style.paragraph_format, name, "样式 " + name + " "
            )
            require(
                not style.element.xpath(".//w:pBdr|.//w:shd"),
                name,
                "样式带底纹或装饰线",
            )
    for i, t in enumerate(doc.tables, 1):
        edges = t._tbl.xpath("./w:tblPr/w:tblBorders/*")
        require(
            len(edges) == 6
            and all(
                attr(b, "color") == "000000" and attr(b, "val") == "single"
                for b in edges
            )
            and not t._tbl.xpath(".//w:tcBorders"),
            f"表{i}",
            "应使用黑色细线边框",
        )
    from docx.text.paragraph import Paragraph

    total = 0
    for i, el in enumerate(doc.element.xpath(".//w:body//w:p"), 1):
        p = Paragraph(el, doc)
        if not p.text.strip():
            continue
        total += 1
        loc = f"第{i}段"
        cell = bool(el.xpath("ancestor::w:tc"))
        name = p.style.name if p.style is not None else ""
        if name not in sizes or name == "Footer" or (name == "表格文字") != cell:
            require(False, loc, "段落样式异常")
            continue
        pf = p.paragraph_format
        require(pf.line_spacing == 1.5, loc, "应为1.5倍行距")
        body = name == "Normal"
        verify_indent(el, pf, name, loc)
        if body:
            require(
                p.alignment == Align.JUSTIFY
                and pf.space_before == pf.space_after == 0
                and pf.left_indent == pf.right_indent == 0,
                loc,
                "正文应两端对齐，左右缩进和段前段后为零",
            )
            require(
                not re.match(
                    r"^(?:\s|#{1,6}\s|[一二三四五六七八九十百]+、[^。；！？]{1,35}$|（[一二三四五六七八九十百]+）[^。；！？]{1,34}$)",
                    p.text,
                ),
                loc,
                "请核对标题层级或手工缩进",
            )
        if name == "Title":
            require(p.alignment == Align.CENTER, loc, "主标题未居中")
        if name.startswith("Heading") or name == "Title":
            require(not re.search(r"[?？:：]$", p.text), loc, "请改为陈述式标题")
        require(
            not re.match(r"^(?:`{3}|\*\*|#{1,6}\s|\|\s*:?-{2})", p.text),
            loc,
            "有未处理的排版符号",
        )
        for r in p.runs:
            if r.text:
                typeset(r, name, loc)
    require(total > 0, "文稿", "无有效正文")
    if errors:
        raise ValueError("文书格式检查未通过，" + "，".join(errors))
    return (
        f"已检查 {len(doc.sections)} 节、{total} 个非空段落、{len(doc.tables)} 张表格"
    )
