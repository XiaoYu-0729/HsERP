"""文件操作：列目录、上传、新建文件夹、只读预览。

预览按**固定优先级**分派（顺序见 `preview_file`）：

1. Word 家族 → `vue3-office-preview`；其中 `.doc` 先由 `docxconv` 转成临时 `.docx`；
2. JSON / XML / SQL / CSV / TXT → `file-preview-lib`；
3. 其余代码文件 → `@highlightjs/vue-plugin`；
4. `.pdf` → 浏览器原生阅读器；Excel → `vue3-office-preview` 的 Excel 组件；
5. 其余 → 明确的「不支持在线预览」说明。

接口只回类型、语言与文本内容，**不返回任何服务器路径**。

## 三件事共同的不变量

1. **企业目录由服务端推导**（`directories.enterprise_home(user.enterprise_id)`），
   前端只能给「相对子路径」，永远传不进绝对路径或 `..`；
2. **每一段名字都过 `clean_name()`**，拼完再过 `safe_join()` 确认没越界；
3. **返回给前端的数据里没有任何服务器路径**：只有相对路径（`folder/sub`）与名字、大小、时间。

## 重名策略

* **上传**：同名不覆盖，自动变成 `name (1).ext`、`name (2).ext`……（返回最终落地的名字）；
* **新建文件夹**：同名直接 `FileConflict`（409）——文件夹是用户主动命名的，
  悄悄加序号会让人找不到自己刚建的那个。

## 目录与文件的判定

一律走 `Path.is_dir()`；符号链接不跟随（`is_symlink()` 优先判为文件并跳过），
避免有人把外面的目录链接进来当跳板。
"""
from __future__ import annotations

import logging
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from apps.filestore import directories, documents, docxconv, scopes

logger = logging.getLogger(__name__)

#: Windows 不允许的文件名之外，这些也不落盘（元数据文件）
HIDDEN_NAMES = {directories.META_FILENAME}


class FileConflict(Exception):
    """目标已存在（新建文件夹时）。"""


class UploadTooLarge(Exception):
    """文件超出大小上限。"""


@dataclass
class Entry:
    """目录里的一项（前端只看到这些字段，没有绝对路径）。"""

    name: str
    kind: str  # dir | file
    size: int
    modified_at: str
    path: str  # 相对当前作用域根目录的路径，`a/b` 形式

    def to_payload(self) -> dict:
        return {
            "name": self.name,
            "kind": self.kind,
            "size": self.size,
            "modifiedAt": self.modified_at,
            "path": self.path,
        }


def _format_time(timestamp: float) -> str:
    """文件 mtime → 本地时区字符串。

    `datetime.fromtimestamp()` 不加 tz 得到的是 **naive** datetime，
    再喂给 `timezone.localtime()` 会抛 "cannot be applied to a naive datetime"；
    这里直接在构造时就带上当前时区。
    """
    moment = timezone.datetime.fromtimestamp(timestamp, tz=timezone.get_current_timezone())
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def enterprise_root(user, page: str = scopes.PERSONAL_PAGE) -> Path:
    """当前用户在该作用域下的管理根目录（自动创建）。未绑企业直接抛 ValueError。

    目录结构见 `directories` 顶部注释：企业密文目录 → UUID 作用域目录 →（个人）用户密文目录。
    """
    return scopes.scope_root(user, page)


def resolve_target(
    user, relative: str, *, must_exist: bool = True, page: str = scopes.PERSONAL_PAGE
) -> tuple[Path, list[str]]:
    """把相对路径解析成该作用域下的绝对路径，返回 `(目标路径, 规范化后的段列表)`。"""
    parts = directories.split_relative(relative)
    target = directories.safe_join(enterprise_root(user, page), parts)
    if must_exist and not target.exists():
        raise FileNotFoundError("目录不存在")
    return target, parts


def list_entries(user, relative: str = "", page: str = scopes.PERSONAL_PAGE) -> dict:
    """列出某个目录下的内容（文件夹在前，各自按名称排序）。"""
    target, parts = resolve_target(user, relative, page=page)
    if not target.is_dir():
        raise NotADirectoryError("目标不是文件夹")

    directories_list: list[Entry] = []
    files: list[Entry] = []
    for item in target.iterdir():
        if item.name in HIDDEN_NAMES or item.name.startswith("."):
            continue
        # 符号链接一律当普通文件处理且不可进入，防止把目录外的内容挂进来
        try:
            is_dir = item.is_dir() and not item.is_symlink()
            stat = item.stat()
        except OSError:
            continue
        entry = Entry(
            name=item.name,
            kind="dir" if is_dir else "file",
            size=0 if is_dir else int(stat.st_size),
            modified_at=_format_time(stat.st_mtime),
            path="/".join([*parts, item.name]),
        )
        (directories_list if is_dir else files).append(entry)

    directories_list.sort(key=lambda e: e.name.lower())
    files.sort(key=lambda e: e.name.lower())
    return {
        # 只回相对路径，前端据此渲染面包屑；不含任何盘符或服务器目录
        "path": "/".join(parts),
        "parent": "/".join(parts[:-1]) if parts else "",
        "entries": [e.to_payload() for e in [*directories_list, *files]],
        "dirCount": len(directories_list),
        "fileCount": len(files),
    }


# ---------------------------------------------------------------------------
# 渲染规则（**顺序即优先级**，改动前先想清楚会不会把某类文件抢走）
# ---------------------------------------------------------------------------
#: 1. Word 家族：统一交给 vue3-office-preview；其中 .doc 要先转成临时 .docx
#: 图片预览：只渲染常见位图 / SVG；浏览器原生显示，不做服务端解码
IMAGE_SUFFIXES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}
#: 图片预览上限（大图解码占内存，超过就让用户下载）
MAX_IMAGE_BYTES = 30 * 1024 * 1024

WORD_SUFFIXES = (".docx", ".docm", ".dotx", ".dotm", ".doc")
#: 2. 数据类文本：交给 file-preview-lib（它内置 json/xml/sql/csv 的展示逻辑）
#:    这一组必须排在「代码文件」前面，否则 .sql / .txt 会被当成普通代码处理
RICH_LANGUAGES = {
    ".json": "json",
    ".xml": "xml",
    ".sql": "sql",
    ".csv": "csv",
    ".tsv": "csv",
    ".txt": "txt",
}
#: 3. 其余代码文件：交给 @highlightjs/vue-plugin（值为 highlight.js 的语言 id）
CODE_LANGUAGES = {
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript",
    ".py": "python", ".java": "java", ".cs": "csharp", ".go": "go", ".rs": "rust",
    ".php": "php", ".rb": "ruby", ".kt": "kotlin", ".swift": "swift",
    ".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp",
    ".css": "css", ".scss": "scss", ".less": "less",
    ".html": "xml", ".htm": "xml", ".vue": "xml",
    ".md": "markdown", ".markdown": "markdown",
    ".yaml": "yaml", ".yml": "yaml", ".toml": "ini", ".ini": "ini", ".conf": "ini",
    ".sh": "bash", ".bash": "bash", ".zsh": "bash", ".bat": "dos", ".cmd": "dos", ".ps1": "powershell",
    ".log": "plaintext",
}
#: 4. Excel：与 Word 同属 vue3-office-preview，但用的是 Excel 组件
EXCEL_SUFFIXES = (".xlsx", ".xlsm", ".xls")

#: Office 组件在浏览器里解析，太大容易把标签页卡死
MAX_OFFICE_BYTES = 30 * 1024 * 1024
#: 服务端转 .docx 的上限（只有老 .doc 走这条路）
MAX_DOC_CONVERT_BYTES = 50 * 1024 * 1024
#: 文本类预览最多读这么多字节（再大就不适合整篇塞进 DOM 了）
MAX_TEXT_BYTES = 512 * 1024
#: 文本解码顺序：UTF-8 带 BOM → UTF-8 → 国标
TEXT_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "gbk")
#: 目录树最多几层 / 多少个节点（防止大目录把页面拖死）
MAX_TREE_DEPTH = 4
MAX_TREE_ITEMS = 300


def _decode_text(raw: bytes) -> tuple[str, str] | None:
    """按常见编码依次尝试解码，全失败返回 None。

    服务端就解码好再给前端，好处是 GBK 文件不会因为组件默认按 UTF-8 读而变乱码。
    """
    for encoding in TEXT_ENCODINGS:
        try:
            return raw.decode(encoding), encoding.upper()
        except UnicodeDecodeError:
            continue
    return None


def _text_payload(target: Path, size: int, common: dict, *, kind: str, language: str) -> dict:
    """文本类预览的公共部分：限流 + 解码 + 带上语言标识。"""
    if size > MAX_TEXT_BYTES:
        return {
            **common,
            "kind": "tooLarge",
            "message": f"文件较大（{size / 1024 / 1024:.1f} MB），超出在线预览上限，请下载后查看",
        }
    decoded = _decode_text(target.read_bytes())
    if decoded is None:
        return {**common, "kind": "binary", "message": "文件内容不是可识别的文本编码（试过 UTF-8 / GB18030）"}
    text, encoding = decoded
    return {**common, "kind": kind, "language": language, "content": text, "encoding": encoding}


def preview_file(user, relative: str, page: str = scopes.PERSONAL_PAGE) -> dict:
    """只读预览：按「Word → 数据类文本 → 代码 → PDF → 其他」的优先级分派。

    `kind` 就是前端选渲染器的依据：
    `office`（vue3-office-preview）/ `rich`（file-preview-lib）/
    `code`（@highlightjs/vue-plugin）/ `pdf`（浏览器原生）/ `binary` / `tooLarge`。
    """
    target, parts = resolve_target(user, relative, page=page)
    if target.is_dir():
        raise IsADirectoryError("目标是文件夹，不能预览内容")

    stat = target.stat()
    size = int(stat.st_size)
    suffix = target.suffix.lower()
    common = {
        "name": target.name,
        "path": "/".join(parts),
        "size": size,
        "modifiedAt": _format_time(stat.st_mtime),
        "readonly": True,
    }

    # 0 字节：多半是上传中断，直接说清楚，别让它走"格式不支持"的误导路径
    if size == 0:
        return {**common, "kind": "binary", "message": "文件为空（0 字节），可能上传未完成或原文件就是空文档"}

    # ---- 0.5) 图片：浏览器原生渲染（走 /files/raw/ 取 blob）----
    if suffix in IMAGE_SUFFIXES:
        if size > MAX_IMAGE_BYTES:
            return {
                **common,
                "kind": "tooLarge",
                "message": f"图片较大（{size / 1024 / 1024:.1f} MB），超出在线预览上限，请下载后查看",
            }
        return {
            **common,
            "kind": "image",
            "mime": IMAGE_SUFFIXES[suffix],
            "message": "",
        }

    # ---- 1) Word：docx 家族直接给组件；.doc 先转临时 .docx ----
    if suffix in WORD_SUFFIXES:
        return _word_preview(target, size, suffix, common)

    # ---- 2) JSON / XML / SQL / CSV / TXT：file-preview-lib ----
    if suffix in RICH_LANGUAGES:
        return _text_payload(target, size, common, kind="rich", language=RICH_LANGUAGES[suffix])

    # ---- 3) 其余代码文件：highlight.js ----
    if suffix in CODE_LANGUAGES:
        return _text_payload(target, size, common, kind="code", language=CODE_LANGUAGES[suffix])

    # ---- 4) PDF：浏览器原生阅读器 ----
    if suffix == ".pdf":
        with open(target, "rb") as handle:
            if not handle.read(5).startswith(b"%PDF-"):
                return {**common, "kind": "binary", "message": "不是有效的 PDF 文件（缺少 %PDF- 文件头）"}
        return {**common, "kind": "pdf"}

    # ---- 5) Excel：与 Word 同组件库，Excel 组件 ----
    if suffix in EXCEL_SUFFIXES:
        if size > MAX_OFFICE_BYTES:
            return {
                **common,
                "kind": "tooLarge",
                "message": f"文件较大（{size / 1024 / 1024:.1f} MB），超出在线预览上限，请下载后查看",
            }
        # .xls 是 OLE2（也可能是改了扩展名的 xlsx），xlsx 必须是 zip + xl/workbook.xml
        if suffix == ".xls":
            if not documents.is_ole(target) and not documents.has_workbook(target):
                return {
                    **common,
                    "kind": "binary",
                    "message": "不是标准的 Excel 文件（可能是 CSV / HTML 改扩展名），请另存为 .xlsx 后预览",
                }
        elif not documents.has_workbook(target):
            return {
                **common,
                "kind": "binary",
                "message": "无法解析该 Excel（可能已损坏、被加密或不是标准工作簿）",
            }
        return {**common, "kind": "excel", "sourceKind": suffix.lstrip(".")}

    return {**common, "kind": "binary", "message": f"{suffix or '该文件'} 不支持在线预览，请下载后查看"}


def _word_preview(target: Path, size: int, suffix: str, common: dict) -> dict:
    """Word 分支：docx 家族直接渲染；.doc 需要服务端转成临时 docx 后再渲染。"""
    # 扩展名是 .doc 但实际是 zip（改名 docx）：也能直接交给组件，不需要转换
    if suffix != ".doc" or documents.is_zip(target):
        if size > MAX_OFFICE_BYTES:
            return {
                **common,
                "kind": "tooLarge",
                "message": f"文件较大（{size / 1024 / 1024:.1f} MB），超出在线预览上限，请下载后查看",
            }
        if not documents.has_word_document(target):
            message = (
                "无法解析该 Word 文档（可能已损坏或不是标准 .docx）"
                if suffix != ".doc"
                else "该文件实际是 docx 格式但已损坏，无法解析"
            )
            return {**common, "kind": "binary", "message": message}
        return {**common, "kind": "office", "renderer": "word", "sourceKind": suffix.lstrip("."), "converted": False}

    # 真正的老版 .doc（OLE2）
    if not documents.is_ole(target):
        return {
            **common,
            "kind": "binary",
            "message": "不是标准的 .doc 文件（可能是 RTF / HTML 改扩展名），请用 Word 另存为 .docx",
        }
    if size > MAX_DOC_CONVERT_BYTES:
        return {
            **common,
            "kind": "tooLarge",
            "message": f"文件较大（{size / 1024 / 1024:.1f} MB），超出在线转换上限，请下载后查看",
        }
    engine = docxconv.describe()
    if engine is None:
        return {
            **common,
            "kind": "binary",
            "message": "服务器未开启 .doc 在线转换，无法预览该文档",
            "hint": "可以下载原文件后用本地 Word / WPS 打开，或另存为 .docx 再上传",
        }
    return {
        **common,
        "kind": "office",
        "renderer": "word",
        "sourceKind": "doc",
        # converted=true：前端据此走 /api/files/docx/ 取转换后的临时 docx
        "converted": True,
        "engine": engine["label"],
    }




def tree_entries(user, relative: str = "", page: str = scopes.PERSONAL_PAGE) -> dict:
    """子目录的层级内容（扁平化，带 depth），供右侧面板渲染缩进树。

    扁平而不是嵌套：前端直接 `padding-left: depth * n` 就能出层级，不需要递归组件。
    """
    root, parts = resolve_target(user, relative, page=page)
    if not root.is_dir():
        raise NotADirectoryError("目标不是文件夹")

    nodes: list[dict] = []
    truncated = False

    def walk(directory: Path, depth: int, prefix: list[str]) -> None:
        nonlocal truncated
        if depth > MAX_TREE_DEPTH:
            return
        try:
            items = sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for item in items:
            if item.name in HIDDEN_NAMES or item.name.startswith("."):
                continue
            if len(nodes) >= MAX_TREE_ITEMS:
                truncated = True
                return
            try:
                is_dir = item.is_dir() and not item.is_symlink()
                size = 0 if is_dir else int(item.stat().st_size)
            except OSError:
                continue
            nodes.append(
                {
                    "name": item.name,
                    "kind": "dir" if is_dir else "file",
                    "depth": depth,
                    "size": size,
                    "path": "/".join([*prefix, item.name]),
                }
            )
            if is_dir:
                walk(item, depth + 1, [*prefix, item.name])

    walk(root, 0, parts)
    return {
        "path": "/".join(parts),
        "nodes": nodes,
        "truncated": truncated,
        "limit": MAX_TREE_ITEMS,
    }


def _unique_name(directory: Path, name: str) -> str:
    """同名时生成 `name (1).ext`、`name (2).ext`……"""
    candidate = directory / name
    if not candidate.exists():
        return name
    stem, suffix = os.path.splitext(name)
    for index in range(1, 1000):
        alternative = f"{stem} ({index}){suffix}"
        if not (directory / alternative).exists():
            return alternative
    raise FileConflict("同名文件过多，请先整理目录")


def save_upload(user, relative: str, uploaded, page: str = scopes.PERSONAL_PAGE) -> dict:
    """保存一个上传文件，返回落地信息（含最终名称）。"""
    max_bytes = int(getattr(settings, "FILE_UPLOAD_MAX_MB", 100)) * 1024 * 1024
    if uploaded.size > max_bytes:
        raise UploadTooLarge(f"文件超过上限（{max_bytes // 1024 // 1024} MB）")

    target_dir, parts = resolve_target(user, relative, page=page)
    if not target_dir.is_dir():
        raise NotADirectoryError("上传目标不是文件夹")

    original = directories.clean_name(uploaded.name or "未命名文件")
    final_name = _unique_name(target_dir, original)
    destination = directories.safe_join(target_dir, [final_name])

    with open(destination, "wb") as handle:
        for chunk in uploaded.chunks():
            handle.write(chunk)

    logger.info(
        "文件上传：企业 %s 用户 %s 上传 %s（%s 字节）",
        getattr(user, "enterprise_id", "") or "-",
        str(getattr(user, "id", ""))[:8],
        final_name,
        uploaded.size,
    )
    return {
        "name": final_name,
        "renamed": final_name != original,
        "original": original,
        "size": uploaded.size,
        "path": "/".join([*parts, final_name]),
    }


def create_folder(user, relative: str, name: str, page: str = scopes.PERSONAL_PAGE) -> dict:
    """新建文件夹；同名直接报冲突（不自动加序号）。"""
    safe_name = directories.clean_name(name)
    parent_dir, parts = resolve_target(user, relative, page=page)
    if not parent_dir.is_dir():
        raise NotADirectoryError("上级路径不是文件夹")

    destination = directories.safe_join(parent_dir, [safe_name])
    if destination.exists():
        raise FileConflict(f"「{safe_name}」已存在")

    destination.mkdir()
    logger.info(
        "新建文件夹：企业 %s 用户 %s 创建 %s",
        getattr(user, "enterprise_id", "") or "-",
        str(getattr(user, "id", ""))[:8],
        "/".join([*parts, safe_name]),
    )
    return {"name": safe_name, "path": "/".join([*parts, safe_name])}


def delete_entry(user, relative: str, page: str = scopes.PERSONAL_PAGE) -> dict:
    """删除一个文件或文件夹（**文件夹连同内部内容一起删**）。

    安全边界与其它接口一致：路径只接受相对路径，每一段过 `clean_name` + `safe_join`，
    所以最多只能删到「当前作用域根目录」这一层；**根本身永远不允许删**
    （`relative` 为空直接拒，解析后再比对一次，防 `a/..` 这类归一化写法）。
    """
    relative = (relative or "").strip()
    if not relative:
        raise ValueError("不能删除根目录")

    target, parts = resolve_target(user, relative, page=page)
    if not target.exists():
        raise FileNotFoundError("目标不存在")

    root = enterprise_root(user, page)
    if target.resolve() == root.resolve():
        raise ValueError("不能删除根目录")

    is_dir = target.is_dir() and not target.is_symlink()
    if is_dir:
        _remove_tree(target)
    else:
        target.unlink()

    # 删完再确认一次：接口一旦回成功，磁盘上就必须真的没有了。
    # （Windows 上偶发「文件被占用」时 unlink 不报错但文件仍在，不能让前端以为删掉了。）
    if target.exists():
        raise PermissionError(f"删除未完成：{target.name} 仍被占用")

    logger.info(
        "删除%s：企业 %s 用户 %s 删除 %s",
        "文件夹" if is_dir else "文件",
        getattr(user, "enterprise_id", "") or "-",
        str(getattr(user, "id", ""))[:8],
        "/".join(parts),
    )
    return {"name": target.name, "path": "/".join(parts), "kind": "dir" if is_dir else "file"}


def rename_entry(user, relative: str, new_name: str, page: str = scopes.PERSONAL_PAGE) -> dict:
    """重命名文件 / 文件夹（同一目录内），返回新路径。"""
    relative = (relative or "").strip()
    if not relative:
        raise ValueError("不能重命名根目录")

    target, parts = resolve_target(user, relative, page=page)
    if not target.exists():
        raise FileNotFoundError("目标不存在")
    root = enterprise_root(user, page)
    if target.resolve() == root.resolve():
        raise ValueError("不能重命名根目录")

    safe_name = directories.clean_name(new_name)
    if safe_name == target.name:
        return {
            "name": target.name,
            "path": "/".join(parts),
            "kind": "dir" if target.is_dir() else "file",
        }

    destination = directories.safe_join(target.parent, [safe_name])
    if destination.exists():
        raise FileConflict(f"「{safe_name}」已存在")

    is_dir = target.is_dir() and not target.is_symlink()
    try:
        target.rename(destination)
    except OSError as exc:
        raise ValueError(f"重命名失败：{exc}") from exc

    new_parts = [*parts[:-1], safe_name]
    logger.info(
        "重命名%s：企业 %s 用户 %s %s → %s",
        "文件夹" if is_dir else "文件",
        getattr(user, "enterprise_id", "") or "-",
        str(getattr(user, "id", ""))[:8],
        "/".join(parts),
        "/".join(new_parts),
    )
    return {"name": safe_name, "path": "/".join(new_parts), "kind": "dir" if is_dir else "file"}


def move_entry(
    user, relative: str, target_dir: str = "", page: str = scopes.PERSONAL_PAGE
) -> dict:
    """把文件 / 文件夹移动到同一作用域内的另一个目录（不能跨作用域）。"""
    relative = (relative or "").strip()
    if not relative:
        raise ValueError("不能移动根目录")

    source, parts = resolve_target(user, relative, page=page)
    if not source.exists():
        raise FileNotFoundError("目标不存在")
    root = enterprise_root(user, page)
    if source.resolve() == root.resolve():
        raise ValueError("不能移动根目录")

    destination_dir, dest_parts = resolve_target(user, target_dir or "", page=page)
    if not destination_dir.is_dir():
        raise NotADirectoryError("目标位置不是文件夹")

    is_dir = source.is_dir() and not source.is_symlink()
    if is_dir:
        # 禁止把文件夹移进自己或自己的子目录（否则会把整棵树移丢）
        try:
            destination_dir.resolve().relative_to(source.resolve())
        except ValueError:
            pass
        else:
            raise ValueError("不能把文件夹移动到它自己或它的子目录里")

    destination = destination_dir / source.name
    if destination.resolve() == source.resolve():
        return {
            "name": source.name,
            "path": "/".join(parts),
            "kind": "dir" if is_dir else "file",
            "target": "/".join(dest_parts),
        }
    if destination.exists():
        raise FileConflict(f"目标目录里已有「{source.name}」")

    try:
        source.rename(destination)
    except OSError as exc:
        raise ValueError(f"移动失败：{exc}") from exc

    new_path = "/".join([*dest_parts, source.name])
    logger.info(
        "移动%s：企业 %s 用户 %s %s → %s",
        "文件夹" if is_dir else "文件",
        getattr(user, "enterprise_id", "") or "-",
        str(getattr(user, "id", ""))[:8],
        "/".join(parts),
        new_path,
    )
    return {
        "name": source.name,
        "path": new_path,
        "kind": "dir" if is_dir else "file",
        "target": "/".join(dest_parts),
    }


def _remove_tree(target: Path) -> None:
    """递归删目录。

    Windows 上只读文件会让 `shutil.rmtree` 抛 `PermissionError`（用户从别处复制进来的
    文件常带只读属性），这里先把属性改回可写再重试，避免「删不掉又说不清原因」。
    """

    def _retry(func, path, _exc_info):  # noqa: ANN001 - shutil 回调签名
        os.chmod(path, stat.S_IWRITE)
        func(path)

    shutil.rmtree(target, onerror=_retry)
