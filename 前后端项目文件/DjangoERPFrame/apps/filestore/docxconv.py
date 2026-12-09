"""老版 .doc → 临时 .docx：给前端 `VueOfficeDocx` 用的中间产物。

## 为什么需要这一步

`vue3-office-preview` 的 Word 渲染基于 docx-preview，只认 OOXML（zip）。
`.doc` 是 OLE2 复合文档，前端解析不了，所以在服务端转成 .docx 再交给组件。

## 引擎链

1. `libreoffice` —— 装了就用 `--convert-to docx`，格式/图片/表格都能保留；
2. `builtin` —— 内置转换：`doc_legacy` 抽正文 → `docxwriter` 组装 OOXML，
   只保留文字与段落（`.doc` 的字符格式存在 CHPX/FKP 里，提取成本远高于收益）；
3. `passthrough` —— 扩展名是 `.doc` 但其实是 zip（改名的 docx），原样复制，保真度最高。

`FILE_DOCX_ENGINE=auto` 是默认值（有 LibreOffice 用它），也可强制 `libreoffice` / `builtin` / `none`。

## 临时文件的生成与清理

* **原文件只读**：先复制到工作目录，转换只碰副本；
* **缓存键** = `sha1(绝对路径 + 大小 + mtime_ns + 引擎 + 版本)`，源文件一改就失效；
* 缓存目录默认 `<FILE_STORAGE_ROOT>/.docx-cache`，**不在企业目录里**，文件名是哈希；
* TTL（`FILE_DOCX_CACHE_TTL`，默认 900 秒）到点重转；每进程最多 5 分钟扫一次，
  另有 `manage.py file_docx_gc` 给定时任务兜底；
* 同文件并发用 `O_EXCL` 文件锁排队，`FILE_DOCX_CONCURRENCY` 限制同时转换数；
* `work/<uuid>` 在 `finally` 里删；产物先写 `*.tmp` 再 `os.replace`。
"""
from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from apps.filestore import directories, docxwriter, documents

logger = logging.getLogger(__name__)

#: 需要转 .docx 的扩展名（只有老格式）
SOURCE_SUFFIXES = (".doc",)
#: 引擎标识 → 展示名
ENGINE_LABELS = {
    "libreoffice": "LibreOffice",
    "builtin": "内置转换",
    "passthrough": "原样复用",
}
#: 缓存格式版本：转换逻辑有变化时 +1，旧缓存自然失效
CACHE_VERSION = "2"
#: 顺手清理缓存的最小间隔（秒）
SWEEP_INTERVAL = 300
#: Windows 下隐藏子进程控制台窗口
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_ENGINE_CACHE: tuple[str, str] | None | bool = False
_LOCK = threading.Lock()
_SEMAPHORE: threading.BoundedSemaphore | None = None
_LAST_SWEEP = 0.0


class ConversionError(Exception):
    """转换失败：带业务码与「下一步怎么办」，由视图直接回给前端。"""

    def __init__(self, message: str, *, status: int = 502, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.hint = hint


@dataclass
class ConvertedDocx:
    """一次转换的结果：缓存文件位置 + 用的引擎 + 是否命中缓存。"""

    path: Path
    engine: str
    cached: bool

    @property
    def label(self) -> str:
        return ENGINE_LABELS.get(self.engine, self.engine)


# ---------------------------------------------------------------------------
# 目录与引擎探测
# ---------------------------------------------------------------------------
def cache_root() -> Path:
    """缓存目录（不存在就建）。默认放在存储根目录下的隐藏目录。

    `FILE_DOCX_CACHE_DIR` 如果被配到企业目录里（`EnterpriseFolder/**`）会被拒绝并回落到默认位置：
    临时 docx 一旦落在企业目录，用户就会把「别人的转换结果」当自己的文件看到。
    """
    configured = getattr(settings, "FILE_DOCX_CACHE_DIR", "") or ""
    root = Path(configured) if configured else directories.root() / ".docx-cache"
    try:
        enterprise_parent = directories.enterprise_parent().resolve()
        if root.resolve() == enterprise_parent or enterprise_parent in root.resolve().parents:
            logger.warning("FILE_DOCX_CACHE_DIR 不能放在企业目录里，已回落到默认位置：%s", root)
            root = directories.root() / ".docx-cache"
    except OSError:  # 路径还不存在等情况，直接按配置用
        pass
    root.mkdir(parents=True, exist_ok=True)
    (root / "work").mkdir(exist_ok=True)
    return root


def _soffice_candidates() -> list[Path]:
    configured = str(getattr(settings, "FILE_DOCX_SOFFICE", "") or "").strip()
    if configured:
        return [Path(configured)]

    found = shutil.which("soffice") or shutil.which("soffice.exe") or shutil.which("libreoffice")
    candidates = [Path(found)] if found else []
    candidates += [
        Path("C:/Program Files/LibreOffice/program/soffice.exe"),
        Path("C:/Program Files (x86)/LibreOffice/program/soffice.exe"),
        Path("/usr/bin/soffice"),
        Path("/usr/lib/libreoffice/program/soffice"),
    ]
    return candidates


def _find_soffice() -> str | None:
    """找到可用的 LibreOffice 就返回路径（真跑一次 `--version`，不看文件存在就算）。"""
    for candidate in _soffice_candidates():
        if not candidate.is_file():
            continue
        try:
            result = subprocess.run(
                [str(candidate), "--version"],
                capture_output=True,
                timeout=20,
                creationflags=_NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("LibreOffice 探测失败（%s）：%s", candidate, exc)
            continue
        if result.returncode == 0:
            return str(candidate)
    return None


def _resolve_engine() -> tuple[str, str] | None:
    """按配置与可用性决定用哪个引擎，返回 (engine, soffice_path)。进程内缓存。"""
    global _ENGINE_CACHE
    with _LOCK:
        if _ENGINE_CACHE is not False:
            return _ENGINE_CACHE

        choice = str(getattr(settings, "FILE_DOCX_ENGINE", "auto") or "auto").strip().lower()
        engine: tuple[str, str] | None
        if choice == "none":
            engine = None
        elif choice == "builtin":
            engine = ("builtin", "")
        else:
            soffice = _find_soffice()
            if soffice:
                engine = ("libreoffice", soffice)
            elif choice == "libreoffice":
                logger.warning("FILE_DOCX_ENGINE=libreoffice 但没有找到 soffice，回落到内置转换")
                engine = ("builtin", "")
            else:
                engine = ("builtin", "")

        _ENGINE_CACHE = engine
        logger.info("文档转 docx 引擎：%s", ENGINE_LABELS.get(engine[0], "关闭") if engine else "关闭")
        return engine


def describe() -> dict | None:
    """给前端看的引擎信息；关闭时返回 None。"""
    resolved = _resolve_engine()
    if resolved is None:
        return None
    return {"engine": resolved[0], "label": ENGINE_LABELS.get(resolved[0], resolved[0])}


def reset_cache() -> None:
    """清掉进程内缓存（测试用：切配置后重新探测）。"""
    global _ENGINE_CACHE, _LAST_SWEEP
    with _LOCK:
        _ENGINE_CACHE = False
        _LAST_SWEEP = 0.0


# ---------------------------------------------------------------------------
# 缓存键、锁、清理
# ---------------------------------------------------------------------------
def _cache_key(source: Path, engine: str) -> str:
    stat = source.stat()
    raw = f"{source.resolve()}|{stat.st_size}|{stat.st_mtime_ns}|{engine}|{CACHE_VERSION}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:32]


def _ttl() -> int:
    try:
        return int(getattr(settings, "FILE_DOCX_CACHE_TTL", 900))
    except (TypeError, ValueError):
        return 900


def _fresh(path: Path) -> bool:
    try:
        stat = path.stat()
    except OSError:
        return False
    if stat.st_size < 128:
        return False
    return (time.time() - stat.st_mtime) < _ttl()


@contextlib.contextmanager
def _file_lock(path: Path, timeout: float):
    """跨进程互斥：`O_EXCL` 建锁文件，超时/陈旧自动破。"""
    deadline = time.monotonic() + timeout
    handle = -1
    while True:
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(handle, str(os.getpid()).encode("ascii"))
            break
        except FileExistsError:
            try:
                stale = (time.time() - path.stat().st_mtime) > timeout * 2
            except OSError:
                stale = False
            if stale:
                with contextlib.suppress(OSError):
                    path.unlink()
                continue
            if time.monotonic() > deadline:
                raise ConversionError(
                    "该文档正在被转换，请稍后再试",
                    status=503,
                    hint="同一份文档并发预览时会排队，稍等几秒再点一次即可",
                ) from None
            time.sleep(0.1)
    try:
        yield
    finally:
        if handle >= 0:
            with contextlib.suppress(OSError):
                os.close(handle)
        with contextlib.suppress(OSError):
            path.unlink()


def _semaphore() -> threading.BoundedSemaphore:
    global _SEMAPHORE
    with _LOCK:
        if _SEMAPHORE is None:
            limit = int(getattr(settings, "FILE_DOCX_CONCURRENCY", 2) or 1)
            _SEMAPHORE = threading.BoundedSemaphore(max(1, limit))
        return _SEMAPHORE


def sweep(*, ttl: int | None = None, apply: bool = True) -> dict:
    """清理过期缓存与残留工作目录，返回统计。"""
    ttl = _ttl() if ttl is None else ttl
    root = cache_root()
    now = time.time()
    removed = kept = freed = 0

    for item in list(root.iterdir()):
        if item.is_dir():
            continue
        try:
            age = now - item.stat().st_mtime
            size = item.stat().st_size
        except OSError:
            continue
        # 锁文件不按 TTL 删：由持有者自己删，只在明显陈旧时兜底
        if item.suffix == ".lock":
            if age > 3600:
                if apply:
                    with contextlib.suppress(OSError):
                        item.unlink()
                removed += 1
                freed += size
            continue
        if age <= ttl:
            kept += 1
            continue
        if apply:
            with contextlib.suppress(OSError):
                item.unlink()
        removed += 1
        freed += size

    for folder in (root / "work").iterdir():
        try:
            age = now - folder.stat().st_mtime
        except OSError:
            continue
        if age <= max(ttl, 3600):
            continue
        if apply:
            shutil.rmtree(folder, ignore_errors=True)
        removed += 1

    return {"removed": removed, "kept": kept, "freedBytes": freed, "ttl": ttl, "apply": apply}


def _sweep_if_due() -> None:
    """每个进程最多每 5 分钟扫一次，别让清理拖慢每次预览。"""
    global _LAST_SWEEP
    now = time.time()
    if now - _LAST_SWEEP < SWEEP_INTERVAL:
        return
    _LAST_SWEEP = now
    try:
        sweep(apply=True)
    except OSError as exc:  # 清理失败不影响预览
        logger.warning("清理 docx 缓存失败：%s", exc)


# ---------------------------------------------------------------------------
# 转换
# ---------------------------------------------------------------------------
def to_docx(source: Path) -> ConvertedDocx:
    """把 .doc 转成 .docx，返回缓存文件（必要时现场生成）。"""
    if source.suffix.lower() not in SOURCE_SUFFIXES:
        raise ConversionError("只有 .doc 需要转换成 .docx", status=400)

    # 改名的 docx：原样复制最保真，不需要任何引擎
    if documents.is_zip(source):
        engine, soffice = "passthrough", ""
    else:
        resolved = _resolve_engine()
        if resolved is None:
            raise ConversionError(
                "服务器未开启 .doc 在线转换，无法预览该文档",
                status=501,
                hint="可以下载原文件后用本地 Word / WPS 打开，或另存为 .docx 再上传",
            )
        engine, soffice = resolved

    target = cache_root() / f"{_cache_key(source, engine)}.docx"
    if _fresh(target):
        return ConvertedDocx(target, engine, cached=True)

    lock_path = target.with_name(f"{target.stem}.lock")
    timeout = float(getattr(settings, "FILE_DOCX_TIMEOUT", 60) or 60) + 10
    with _file_lock(lock_path, timeout):
        if _fresh(target):  # 等锁期间别人已经转好了
            return ConvertedDocx(target, engine, cached=True)

        _sweep_if_due()
        work = cache_root() / "work" / uuid.uuid4().hex
        work.mkdir(parents=True, exist_ok=True)
        try:
            if engine == "passthrough":
                produced = _pass_through(source, work)
            else:
                with _semaphore():
                    produced = _run_engine(engine, soffice, source, work)
            temporary = target.with_name(f"{target.stem}.{os.getpid()}.tmp")
            shutil.move(str(produced), str(temporary))
            os.replace(temporary, target)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    logger.info("文档已转 docx：%s（引擎 %s）", source.name, engine)
    return ConvertedDocx(target, engine, cached=False)


def _pass_through(source: Path, work: Path) -> Path:
    """已经是 zip（改名 docx）：直接复制一份，保真度 100%。"""
    produced = work / "source.docx"
    try:
        shutil.copyfile(source, produced)
    except OSError as exc:
        raise ConversionError(f"读取原文件失败：{exc}", status=500, hint="确认文件没有被其他程序独占") from exc
    return _validate_docx(produced)


def _run_engine(engine: str, soffice: str, source: Path, work: Path) -> Path:
    """在工作目录里转换副本，返回产出的 .docx 路径。"""
    local = work / "source.doc"
    try:
        # 只读源文件、写副本：原文件从头到尾不会被打开写
        shutil.copyfile(source, local)
    except OSError as exc:
        raise ConversionError(f"读取原文件失败：{exc}", status=500, hint="确认文件没有被其他程序独占") from exc

    if engine == "libreoffice":
        return _convert_with_soffice(soffice, local, work)
    return _convert_builtin(local, work)


def _validate_docx(path: Path) -> Path:
    """产物自检：能当 zip 打开、含 word/document.xml。"""
    if not documents.has_word_document(path):
        raise ConversionError("转换产出的文件不是有效的 docx", status=502)
    return path


def _convert_with_soffice(soffice: str, local: Path, work: Path) -> Path:
    """LibreOffice headless 转换（私有 profile，避免并发抢占同一个用户配置）。"""
    profile = (work / "profile").as_uri()
    timeout = int(getattr(settings, "FILE_DOCX_TIMEOUT", 60) or 60)
    command = [
        soffice,
        "--headless",
        "--norestore",
        "--nolockcheck",
        "--nodefault",
        f"-env:UserInstallation={profile}",
        "--convert-to",
        "docx:MS Word 2007 XML",
        "--outdir",
        str(work),
        str(local),
    ]
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise ConversionError(
            f"文档转换超时（超过 {timeout} 秒），文件可能过大或结构复杂",
            status=504,
            hint="可以先下载原文件查看，或拆分后再试",
        ) from exc
    except OSError as exc:
        raise ConversionError(f"调用 LibreOffice 失败：{exc}", status=503) from exc

    produced = work / "source.docx"
    if result.returncode != 0 or not produced.exists():
        detail = (result.stderr or b"").decode("utf-8", "replace").strip()[:200]
        raise ConversionError(
            "LibreOffice 转换失败" + (f"：{detail}" if detail else ""),
            status=502,
            hint="文档可能加密、损坏或格式特殊，可下载后用本地 Word/WPS 打开",
        )
    return _validate_docx(produced)


def _convert_builtin(local: Path, work: Path) -> Path:
    """内置转换：抽 .doc 正文 → 组装 OOXML。"""
    try:
        blocks = documents.extract_doc_blocks(local)
    except documents.DocumentParseError as exc:
        raise ConversionError(
            "无法解析该文档的内容",
            status=422,
            hint="文件可能已损坏、被加密，或不是标准 Word 文档；可下载后用本地 Word/WPS 打开",
        ) from exc

    try:
        data = docxwriter.build_docx(blocks)
    except Exception as exc:  # noqa: BLE001 - 组装异常要变成可读提示，不能 500 白屏
        logger.exception("内置引擎组装 docx 失败：%s", local)
        raise ConversionError(f"组装 docx 失败：{exc}", status=502) from exc

    produced = work / "source.docx"
    produced.write_bytes(data)
    return _validate_docx(produced)
