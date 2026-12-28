"""纯标准库生成简洁 Word(.docx) 文档，不依赖第三方库。

导出内容为逐行文本（与 TXT 一致的报文/日志行），不使用表格样式。
"""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape
import zipfile

_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

_ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

_SECT_PR = (
    '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
    '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" '
    'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>'
)


def _run(
    text: str,
    *,
    bold: bool = False,
    size_half_points: int = 18,
    color: str | None = None,
    mono: bool = True,
) -> str:
    if mono:
        fonts = (
            '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" '
            'w:eastAsia="Microsoft YaHei"/>'
        )
    else:
        fonts = (
            '<w:rFonts w:ascii="Microsoft YaHei" w:hAnsi="Microsoft YaHei" '
            'w:eastAsia="Microsoft YaHei"/>'
        )
    props = [fonts]
    if bold:
        props.append("<w:b/>")
    if color:
        props.append(f'<w:color w:val="{color}"/>')
    props.append(f'<w:sz w:val="{size_half_points}"/>')
    props.append(f'<w:szCs w:val="{size_half_points}"/>')
    return (
        f"<w:r><w:rPr>{''.join(props)}</w:rPr>"
        f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'
    )


def _paragraph(
    text: str,
    *,
    bold: bool = False,
    size_half_points: int = 18,
    color: str | None = None,
    mono: bool = False,
    after: int = 60,
) -> str:
    return (
        f'<w:p><w:pPr><w:spacing w:after="{after}"/></w:pPr>'
        f"{_run(text, bold=bold, size_half_points=size_half_points, color=color, mono=mono)}"
        "</w:p>"
    )


def _line_paragraph(line: str, color: str | None = None) -> str:
    return (
        '<w:p><w:pPr><w:spacing w:before="0" w:after="20" '
        'w:line="240" w:lineRule="auto"/></w:pPr>'
        f"{_run(line, size_half_points=18, color=color, mono=True)}</w:p>"
    )


def write_lines_docx(
    path: str | Path,
    title: str,
    meta_lines: list[str],
    lines: list[str | tuple[str, str | None]],
) -> None:
    """写逐行文本 Word 文档：标题 + 信息行 + 每行一条等宽文本段落。

    lines 中的元素可以是纯字符串，或 (文本, 颜色十六进制) 元组以保留颜色。
    """
    body = [
        _paragraph(
            title,
            bold=True,
            size_half_points=32,
            mono=False,
            after=140,
        )
    ]
    for line in meta_lines:
        body.append(
            _paragraph(
                line,
                size_half_points=18,
                color="595959",
                mono=False,
                after=40,
            )
        )
    body.append('<w:p><w:pPr><w:spacing w:after="80"/></w:pPr></w:p>')
    for item in lines:
        if isinstance(item, tuple):
            text, color = item
            if color:
                color = str(color).lstrip("#")
        else:
            text, color = str(item), None
        body.append(_line_paragraph(str(text), color))
    body.append(_SECT_PR)

    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body)}</w:body></w:document>"
    )

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES)
        zf.writestr("_rels/.rels", _ROOT_RELS)
        zf.writestr("word/document.xml", document)
