"""把「文档块」写成真正的 .docx（OOXML 包）。

`docxconv` 的 `builtin` 引擎用它：`.doc` 是老式 OLE2，前端组件只认 OOXML，
没有 LibreOffice 的时候就由这里把抽取出来的段落/表格重新组装成一个标准 docx。

## 为什么自己写

不引 `python-docx`：一个 docx 就是 zip + 几个 XML，本项目要写的元素又只有
段落、run 格式、标题样式、表格、对齐这几样，手写比引依赖更可控，也方便和服务端
已有的 `doc_legacy`（.doc 正文抽取）对接。

## 能还原 / 不能还原

能：段落文字、标题级别（Heading1-6）、对齐、粗体/斜体/下划线、颜色、字号、字体、
表格（网格 + 首行浅底纹）、列表（用 "• " 前缀表达，不生成 numbering.xml）。

不能：图片、分栏、页眉页脚、脚注、浮动对象、样式继承链。
`.doc` 本身也提取不出字符格式（`doc_legacy` 只出纯文本），所以这条链路的产物是"干净的文字版"。
"""
from __future__ import annotations

import io
import zipfile

#: OOXML 命名空间
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

#: A4 + 2cm 页边距（单位 twip，1cm ≈ 567）
PAGE_WIDTH = 11906
PAGE_HEIGHT = 16838
MARGIN = 1134
#: 正文字号（半磅）：21 = 10.5pt，和 Word 中文默认一致
BODY_HALF_POINTS = 21
#: 表格单元格最多保留的字符数，防止超长单元格把 XML 撑爆
MAX_CELL_CHARS = 2000

#: 估算分页用：A4 去掉 2cm 页边距后，中文 10.5pt 大约一行 45 字，
#: 行距 1.5 的情况下每页约 38 行。docx 里没有"自动分页"概念（那是排版软件算的），
#: 不插分页符的话 docx-preview 会渲染成一张几万像素的长纸。
CHARS_PER_LINE = 45
LINES_PER_PAGE = 38
#: 表格行按多少行正文高度折算
TABLE_ROW_LINES = 2


def _escape(text: str) -> str:
    """XML 转义，并去掉 XML 1.0 不允许的控制字符。"""
    cleaned = "".join(
        char for char in text
        if char in "\t\n\r" or 0x20 <= ord(char) <= 0xD7FF or 0xE000 <= ord(char) <= 0xFFFD
    )
    return (
        cleaned.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _run(run: dict) -> str:
    """一个 run：`<w:r><w:rPr>…</w:rPr><w:t>文字</w:t></w:r>`。"""
    text = run.get("text") or ""
    if not text:
        return ""
    props: list[str] = []
    if run.get("bold"):
        props.append("<w:b/>")
    if run.get("italic"):
        props.append("<w:i/>")
    if run.get("underline"):
        props.append('<w:u w:val="single"/>')
    color = str(run.get("color") or "").strip().lstrip("#")
    if color:
        props.append(f'<w:color w:val="{_escape(color.upper())}"/>')
    size = run.get("size")
    if size:
        try:
            props.append(f'<w:sz w:val="{max(1, int(round(float(size) * 2)))}"/>')
        except (TypeError, ValueError):
            pass
    font = run.get("font")
    if font:
        props.append(f'<w:rFonts w:ascii="{_escape(font)}" w:eastAsia="{_escape(font)}" w:hAnsi="{_escape(font)}"/>')

    rpr = f"<w:rPr>{''.join(props)}</w:rPr>" if props else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{_escape(text)}</w:t></w:r>'


def _paragraph(block: dict) -> str:
    """段落：标题级别 → pStyle，对齐 → jc，列表 → 行首加圆点。"""
    heading = int(block.get("heading") or 0)
    align = str(block.get("align") or "").strip().lower()
    props: list[str] = []
    if 1 <= heading <= 6:
        props.append(f'<w:pStyle w:val="Heading{heading}"/>')
    if align in {"center", "right", "both"}:
        props.append(f'<w:jc w:val="{align}"/>')

    runs = block.get("runs") or []
    body = "".join(_run(run) for run in runs)
    if not body:
        text = block.get("text") or ""
        if not text:
            return "<w:p/>" if not props else f"<w:p><w:pPr>{''.join(props)}</w:pPr></w:p>"
        body = _run({"text": text})
    if block.get("list"):
        body = _run({"text": "• "}) + body

    ppr = f"<w:pPr>{''.join(props)}</w:pPr>" if props else ""
    return f"<w:p>{ppr}{body}</w:p>"


def _table(block: dict) -> str:
    """表格：等宽列 + 单线边框 + 首行浅底纹。"""
    rows = [row for row in block.get("rows") or [] if row]
    if not rows:
        return ""
    columns = max(len(row) for row in rows)
    width = (PAGE_WIDTH - MARGIN * 2) // columns

    grid = "".join(f'<w:gridCol w:w="{width}"/>' for _ in range(columns))
    borders = "".join(
        f'<w:{edge} w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV")
    )

    body: list[str] = []
    for index, row in enumerate(rows):
        cells = [str(cell)[:MAX_CELL_CHARS] for cell in row] + [""] * (columns - len(row))
        cell_xml: list[str] = []
        for cell in cells:
            shading = '<w:shd w:val="clear" w:color="auto" w:fill="F2F3F5"/>' if index == 0 else ""
            is_head = index == 0
            paragraph = (
                f"<w:p><w:r>{'<w:rPr><w:b/></w:rPr>' if is_head else ''}"
                f'<w:t xml:space="preserve">{_escape(cell)}</w:t></w:r></w:p>'
            )
            cell_xml.append(
                f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{shading}</w:tcPr>{paragraph}</w:tc>'
            )
        body.append(f"<w:tr>{''.join(cell_xml)}</w:tr>")

    return (
        '<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/>'
        f'<w:tblBorders>{borders}</w:tblBorders></w:tblPr>'
        f'<w:tblGrid>{grid}</w:tblGrid>{"".join(body)}</w:tbl>'
    )


def _estimated_lines(block: dict) -> int:
    """粗估一个块占多少行（只用来决定在哪插分页符）。"""
    if block.get("type") == "table":
        return max(1, len(block.get("rows") or [])) * TABLE_ROW_LINES
    text = block.get("text") or "".join(run.get("text", "") for run in block.get("runs") or [])
    heading = int(block.get("heading") or 0)
    lines = max(1, -(-len(text) // CHARS_PER_LINE))
    # 标题前后留白折算半行到一行
    return lines + (1 if heading else 0)


def _page_break() -> str:
    return '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'


def build_document_xml(blocks: list[dict]) -> str:
    parts: list[str] = []
    used_lines = 0
    for block in blocks:
        # 先把这一块要占的行算出来，超页就换页（避免第一行就顶到页底）
        lines = _estimated_lines(block)
        if used_lines and used_lines + lines > LINES_PER_PAGE:
            parts.append(_page_break())
            used_lines = 0
        used_lines += lines

        if block.get("type") == "table":
            xml = _table(block)
            if xml:
                parts.append(xml)
            continue
        parts.append(_paragraph(block))

    sect = (
        "<w:sectPr>"
        f'<w:pgSz w:w="{PAGE_WIDTH}" w:h="{PAGE_HEIGHT}"/>'
        f'<w:pgMar w:top="{MARGIN}" w:right="{MARGIN}" w:bottom="{MARGIN}" w:left="{MARGIN}" '
        'w:header="720" w:footer="720" w:gutter="0"/>'
        "</w:sectPr>"
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}" xmlns:r="{R_NS}"><w:body>'
        f'{"".join(parts)}{sect}</w:body></w:document>'
    )


def _styles_xml() -> str:
    """最小样式表：默认字体 + 正文 + Heading1-6（docx-preview 靠它出标题字号）。"""
    headings = "".join(
        f'<w:style w:type="paragraph" w:styleId="Heading{level}">'
        f'<w:name w:val="heading {level}"/><w:basedOn w:val="Normal"/>'
        f'<w:next w:val="Normal"/><w:qFormat/>'
        f'<w:pPr><w:keepNext/><w:outlineLvl w:val="{level - 1}"/>'
        f'<w:spacing w:before="{max(360 - level * 40, 120)}" w:after="120"/></w:pPr>'
        f'<w:rPr><w:b/><w:sz w:val="{max(44 - (level - 1) * 4, 24)}"/></w:rPr>'
        "</w:style>"
        for level in range(1, 7)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{W_NS}">'
        "<w:docDefaults><w:rPrDefault><w:rPr>"
        '<w:rFonts w:ascii="Calibri" w:eastAsia="宋体" w:hAnsi="Calibri"/>'
        f'<w:sz w:val="{BODY_HALF_POINTS}"/><w:szCs w:val="{BODY_HALF_POINTS}"/>'
        "</w:rPr></w:rPrDefault>"
        "<w:pPrDefault><w:pPr>"
        '<w:spacing w:line="360" w:lineRule="auto" w:after="80"/>'
        "</w:pPr></w:pPrDefault>"
        "</w:docDefaults>"
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/><w:qFormat/></w:style>'
        f"{headings}</w:styles>"
    )


def _content_types() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Types xmlns="{CT_NS}">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        "</Types>"
    )


def _root_rels() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}">'
        f'<Relationship Id="rId1" Type="{R_NS}/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )


def _document_rels() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}">'
        f'<Relationship Id="rId1" Type="{R_NS}/styles" Target="styles.xml"/>'
        "</Relationships>"
    )


def build_docx(blocks: list[dict]) -> bytes:
    """块结构 → .docx 字节流。"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _content_types())
        archive.writestr("_rels/.rels", _root_rels())
        archive.writestr("word/document.xml", build_document_xml(blocks))
        archive.writestr("word/_rels/document.xml.rels", _document_rels())
        archive.writestr("word/styles.xml", _styles_xml())
    return buffer.getvalue()
