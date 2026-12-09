"""Word / Excel 文件的**格式校验**与 `.doc` 正文抽取。

现在只有两件事需要服务端插手：

1. **预览前的便宜校验**（不解析内容，只认容器与关键部件），把明显的坏文件挡在前面，
   免得前端组件解析到一半才报错；
2. **`.doc` → `.docx`** 转换时抽取老格式的正文（`doc_legacy` 读 OLE2 的 piece table）。

`.docx` / `.xlsx` 的渲染完全交给前端组件，这里不再做 OOXML 解析。
"""
from __future__ import annotations

import struct
import zipfile
from pathlib import Path

from apps.filestore import doc_legacy

#: `.doc` 最多提取的段落数 / 字符数（防止异常文件把内存吃穿）
MAX_DOC_BLOCKS = 3000
MAX_DOC_CHARS = 200_000


class DocumentParseError(Exception):
    """文档解析失败（坏文件、加密、非标准格式）。"""


def is_zip(path: Path) -> bool:
    """是不是 zip 容器（docx / xlsx 的本质）。伪 `.doc` 常是改了扩展名的 docx。"""
    return zipfile.is_zipfile(path)


def is_ole(path: Path) -> bool:
    """是不是 OLE2 复合文档（老版 .doc / .xls 的本质）。"""
    try:
        with open(path, "rb") as handle:
            return doc_legacy.looks_like_ole(handle.read(8))
    except OSError:
        return False


def _has_part(path: Path, names: tuple[str, ...]) -> bool:
    """压缩包里是否有指定条目（不解析内容，只做便宜的存在性校验）。"""
    try:
        with zipfile.ZipFile(path) as archive:
            existing = set(archive.namelist())
    except (zipfile.BadZipFile, OSError):
        return False
    return any(name in existing for name in names)


def has_word_document(path: Path) -> bool:
    """是不是一个能交给前端组件解析的 docx（zip + word/document.xml）。"""
    return is_zip(path) and _has_part(path, ("word/document.xml",))


def has_workbook(path: Path) -> bool:
    """是不是一个能交给前端组件解析的 xlsx（zip + xl/workbook.xml）。"""
    return is_zip(path) and _has_part(path, ("xl/workbook.xml", "xl/workbook.bin"))


def extract_doc_blocks(path: Path) -> list[dict]:
    """抽取老版 `.doc` 的正文段落（`doc_legacy` 只出纯文本，没有字符格式）。

    返回与 `docxwriter` 约定一致的块结构：`{"type": "paragraph", "text": ...}`。
    解析失败统一抛 `DocumentParseError`，由上层转成 422 与中文提示。
    """
    try:
        blocks = doc_legacy.extract_doc(path)
    except (doc_legacy.OleError, OSError, struct.error) as exc:
        raise DocumentParseError(str(exc)) from exc

    kept: list[dict] = []
    total = 0
    for block in blocks:
        text = block.get("text") or ""
        total += len(text)
        if len(kept) >= MAX_DOC_BLOCKS or total > MAX_DOC_CHARS:
            break
        kept.append(block)
    if not kept:
        raise DocumentParseError("文档里没有可提取的文字")
    return kept
