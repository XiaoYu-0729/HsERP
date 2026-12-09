"""文件管理接口。

===============================  ======  ==================================================
路径                              方法    说明
===============================  ======  ==================================================
`/api/files/list/`               GET     列出某个相对路径下的文件夹与文件
`/api/files/upload/`             POST    上传文件（multipart，可多个）
`/api/files/mkdir/`              POST    新建文件夹
`/api/files/delete/`             POST    删除文件 / 文件夹（文件夹连同内部内容）
`/api/files/download/`           GET     下载文件本体（附件形式）
`/api/files/preview/`            GET     只读预览（返回类型 / 语言 / 文本内容）
`/api/files/docx/`               GET     .doc 现转 .docx，直接回流给浏览器
`/api/files/tree/`               GET     文件夹内部的层级内容
`/api/files/raw/`                GET     文件本体（PDF 交给浏览器内置阅读器）
===============================  ======  ==================================================

**作用域**：所有接口都接受 `page`（URL 参数 / 表单字段 / JSON 字段），取值是文件管理页
的**页面路径**（`/files/personal`、`/files/hr` 或自定义路径如 `/test`）；
缺省为个人文件页。兼容旧的 `scope` 令牌入参。`path` 是**相对该作用域根目录**
的 `a/b` 形式，作用域之间互相看不到。

**前端永远传不进服务器路径**：只接受 `path`，绝对路径、`..`、盘符在
`directories.clean_name/safe_join` 里就被拒了。

**企业隔离**：目录由 `request.user.enterprise_id` 推导，未绑企业直接 400；
换企业（超管切企业）后自然指向另一个目录，不需要额外判断。

**临时 docx 不进企业目录**：转换产物放在 `<FILE_STORAGE_ROOT>/.docx-cache`，
企业目录里永远只有用户自己上传的文件（见 `docxconv`）。
"""
from __future__ import annotations

import logging
import mimetypes
from urllib.parse import quote

from django.conf import settings
from django.http import FileResponse

from django.views.decorators.csrf import csrf_exempt

from apps.accounts import permissions
from apps.common.api import ApiView
from apps.common.exceptions import BadRequest
from apps.common.responses import fail, ok
from apps.filestore import docxconv, scopes, services

logger = logging.getLogger(__name__)


def _relative(request) -> str:
    payload = request.json or {}
    return str(payload.get("path") or "").strip()


def _page(request) -> str:
    """取文件管理页路径：GET 走查询串，POST 走 JSON / 表单字段。

    **只认** ``page``（菜单 / 顶栏项的路径，如 ``/files/personal``、``/test``）。
    不接受 ``scope`` 令牌 —— 旧口径已删除；缺参 / 非法路径统一抛 `BadRequest`（400），
    由 `ApiView.dispatch` 转成标准错误响应，所以各接口不必各自捕获。
    """
    payload = getattr(request, "json", None) or {}
    raw = payload.get("page") or request.POST.get("page") or request.GET.get("page") or ""
    try:
        return scopes.normalize_page(str(raw))
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc


def _require_action(request, action: str) -> None:
    """按**当前作用域**校验动作权限。

    文件页的权限是按页面路径（`/files/hr`、`/test` 等菜单/顶栏项路径）配置的，
    而请求 URL 里还可能带 `?path=...`。直接把原地址交给 `permissions` 会匹配不到页面级配置、
    回落到角色全局默认，表现为「角色配了只读，文件页还能删」。这里统一换成规范页面路径再校验。
    """
    user = request.user
    previous = getattr(user, "page_path", "")
    user.page_path = _page(request)
    try:
        permissions.require(user, action)
    finally:
        user.page_path = previous


class FileApiView(ApiView):
    """文件接口基类：统一加「禁缓存」响应头。

    文件列表是**按当前登录用户/企业**算出来的，任何一层缓存（浏览器、代理）把它留在
    下一个账号名下都是数据泄露。`no-store` + `Vary: Authorization` 让缓存彻底失效。
    """

    # 基类把 `csrf_exempt` 加在 `ApiView.dispatch` 上；子类一旦覆写 dispatch，
    # 那个装饰就不再生效（装饰的是函数对象，不是继承关系），必须显式再标一次。
    # 不加的后果：浏览器 multipart 上传带 Origin，被 Django CSRF 直接 403。
    @csrf_exempt
    def dispatch(self, request, *args, **kwargs):
        # 基类 `ApiView.dispatch` 直接返回响应（不是 DRF，没有 finalize_response 钩子），
        # 所以在这一层统一补响应头
        response = super().dispatch(request, *args, **kwargs)
        response["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        response["Pragma"] = "no-cache"
        response["Vary"] = "Authorization"
        return response


class FileScopeView(FileApiView):
    """当前作用域的信息：页面标题、类型、以及根目录（相对存储根的展示路径）。

    页面头部用它显示「个人文件 / 行政文件 / 人事文件」与一行小字根目录路径；
    顺带把「任何绑定到本页的菜单/顶栏项都要有管理根目录」这件事在这里兜一次
    （`sync_route_scopes` 有 30 秒节流，不会每次请求都扫菜单表）。
    """

    def get(self, request):
        try:
            info = scopes.scope_info(request.user, _page(request))
        except ValueError as exc:
            return fail(400, str(exc))
        except OSError as exc:
            logger.warning("初始化文件作用域失败：%s", exc)
            return fail(500, "初始化文件目录失败")

        enterprise_id = (getattr(request.user, "enterprise_id", "") or "").strip()
        try:
            # 目录是业务前置条件：补不出来就报业务错误，不能「页面能开、文件功能坏掉」
            scopes.sync_route_scopes(enterprise_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("同步文件作用域失败：%s", enterprise_id, exc_info=True)
            return fail(500, f"文件管理目录初始化失败：{exc}")
        return ok(info)


class FileListView(FileApiView):
    """列目录。"""

    def get(self, request):
        relative = str(request.GET.get("path") or "").strip()
        try:
            return ok(services.list_entries(request.user, relative, page=_page(request)))
        except ValueError as exc:
            return fail(400, str(exc))
        except FileNotFoundError:
            return fail(404, "目录不存在")
        except NotADirectoryError:
            return fail(400, "目标不是文件夹")
        except OSError as exc:
            logger.warning("列目录失败：%s", exc)
            return fail(500, "读取目录失败")


#: 常见文档类型（Windows 注册表里可能缺，补一份兜底）
_MIME_OVERRIDES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
}

#: raw 接口的返回大小上限（PDF 预览要完整文件）
MAX_RAW_BYTES = 100 * 1024 * 1024


class FileRawView(FileApiView):
    """以流的形式返回文件本体。

    只给浏览器内置阅读器用（PDF 等），**不做任何解析**：
    前端 fetch 成 blob 后再塞进 iframe，避免把带鉴权的 URL 直接暴露给 iframe。
    仍然是按企业推目录 + 路径校验，不能跨企业、不能越界。
    """

    def get(self, request):
        relative = str(request.GET.get("path") or "").strip()
        if not relative:
            return fail(400, "缺少文件路径")
        try:
            target, parts = services.resolve_target(request.user, relative, page=_page(request))
        except ValueError as exc:
            return fail(400, str(exc))
        except FileNotFoundError:
            return fail(404, "文件不存在")
        except OSError as exc:
            logger.warning("读取文件失败：%s", exc)
            return fail(500, "读取文件失败")

        if target.is_dir():
            return fail(400, "目标是文件夹")
        size = target.stat().st_size
        if size > MAX_RAW_BYTES:
            return fail(413, "文件过大，无法在线打开")

        suffix = target.suffix.lower()
        content_type = _MIME_OVERRIDES.get(suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        response = FileResponse(open(target, "rb"), content_type=content_type)
        # inline：让浏览器就地打开（PDF 阅读器），而不是弹下载框
        response["Content-Disposition"] = f"inline; filename*=UTF-8''{quote(target.name)}"
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, max-age=60"
        return response


class FileDocxView(FileApiView):
    """把 .doc 转成临时 .docx 后回流给浏览器/前端组件。

    前端拿到 blob 后交给 `VueOfficeDocx` 渲染（组件只认 OOXML，`.doc` 是 OLE2，
    所以这一步必须在服务端做）。返回真正的 docx 流而不是 base64：
    少则几十 KB、多则几 MB，塞 JSON 要膨胀 33%，也没法走浏览器的流式下载。

    **转换失败也返回 JSON**（走统一 `code` 约定），前端按 Content-Type 区分：
    `application/json` 就说明没转出来，直接展示 `msg`。
    """

    def get(self, request):
        relative = str(request.GET.get("path") or "").strip()
        if not relative:
            return fail(400, "缺少文件路径")
        try:
            target, _parts = services.resolve_target(request.user, relative, page=_page(request))
        except ValueError as exc:
            return fail(400, str(exc))
        except FileNotFoundError:
            return fail(404, "文件不存在")
        except OSError as exc:
            logger.warning("读取待转换文件失败：%s", exc)
            return fail(500, "读取文件失败")

        if target.is_dir():
            return fail(400, "目标是文件夹")
        suffix = target.suffix.lower()
        if suffix not in docxconv.SOURCE_SUFFIXES:
            return fail(400, "只有 .doc 需要转换成 .docx")

        size = target.stat().st_size
        limit = int(getattr(settings, "FILE_DOCX_MAX_MB", 50)) * 1024 * 1024
        if size > limit:
            return fail(
                413,
                f"文件较大（{size / 1024 / 1024:.1f} MB），超过在线转换上限（{limit // 1024 // 1024} MB）",
                {"hint": "请下载后查看"},
            )
        if size == 0:
            return fail(422, "文件为空（0 字节），没有可转换的内容")

        try:
            converted = docxconv.to_docx(target)
        except docxconv.ConversionError as exc:
            logger.warning("文档转 docx 失败：%s（%s）", relative, exc.message)
            return fail(exc.status, exc.message, {"hint": exc.hint} if exc.hint else None)
        except OSError as exc:
            logger.warning("文档转 docx 失败：%s（%s）", relative, exc)
            return fail(500, "转换失败，读取临时文件出错")

        filename = f"{target.stem}.docx"
        response = FileResponse(
            open(converted.path, "rb"),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        response["Content-Disposition"] = f"inline; filename*=UTF-8''{quote(filename)}"
        response["X-Content-Type-Options"] = "nosniff"
        # 转换结果本身带 TTL 缓存，这里让浏览器也别长期留着
        response["Cache-Control"] = "private, max-age=60"
        # 便于排查「到底走的哪个引擎、有没有命中缓存」
        response["X-DOCX-Engine"] = converted.engine
        response["X-DOCX-Cache"] = "hit" if converted.cached else "miss"
        return response


class FileDownloadView(FileApiView):
    """下载文件本体（**附件**形式，浏览器直接存盘）。

    与 `/files/raw/` 的区别只在 `Content-Disposition`：raw 是 `inline`（交给 PDF 阅读器
    就地打开），这里是 `attachment`（弹下载）。
    前端用 `responseType: 'blob'` 取回来再触发保存，避免把带鉴权的地址交给浏览器导航。
    """

    def get(self, request):
        relative = str(request.GET.get("path") or "").strip()
        if not relative:
            return fail(400, "缺少文件路径")
        try:
            target, _parts = services.resolve_target(request.user, relative, page=_page(request))
        except ValueError as exc:
            return fail(400, str(exc))
        except FileNotFoundError:
            return fail(404, "文件不存在")
        except OSError as exc:
            logger.warning("下载前解析路径失败：%s", exc)
            return fail(500, "读取文件失败")

        if target.is_dir():
            return fail(400, "文件夹不能下载")

        size = target.stat().st_size
        limit = int(getattr(settings, "FILE_DOWNLOAD_MAX_MB", 200)) * 1024 * 1024
        if size > limit:
            return fail(
                413,
                f"文件较大（{size / 1024 / 1024:.1f} MB），超过单次下载上限（{limit // 1024 // 1024} MB）",
            )

        suffix = target.suffix.lower()
        content_type = (
            _MIME_OVERRIDES.get(suffix)
            or mimetypes.guess_type(target.name)[0]
            or "application/octet-stream"
        )
        # 文件名里有中文/空格：交给 Django 自己按 RFC 5987 编码，别手拼
        response = FileResponse(open(target, "rb"), as_attachment=True, filename=target.name, content_type=content_type)
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        logger.info(
            "下载文件：企业 %s 用户 %s %s（%s 字节）",
            getattr(request.user, "enterprise_id", "") or "-",
            str(getattr(request.user, "id", ""))[:8],
            relative,
            size,
        )
        return response


class FileDeleteView(FileApiView):
    """删除文件 / 文件夹（文件夹连同内部内容一起删，前端已二次确认）。"""

    def post(self, request):
        _require_action(request, permissions.ACTION_DELETE)
        payload = request.json or {}
        relative = str(payload.get("path") or "").strip()
        if not relative:
            return fail(400, "缺少文件路径")
        try:
            return ok(services.delete_entry(request.user, relative, page=_page(request)))
        except ValueError as exc:
            return fail(400, str(exc))
        except FileNotFoundError:
            return fail(404, "文件不存在（可能已被其他人删除）")
        except PermissionError:
            return fail(403, "没有权限删除该文件（可能正被其它程序占用）")
        except OSError as exc:
            logger.warning("删除失败：%s", exc)
            return fail(500, "删除失败，请稍后重试")


class FileRenameView(FileApiView):
    """重命名文件 / 文件夹（「改」权限）。"""

    def post(self, request):
        _require_action(request, permissions.ACTION_EDIT)
        payload = request.json or {}
        relative = str(payload.get("path") or "").strip()
        name = str(payload.get("name") or "").strip()
        if not relative:
            return fail(400, "缺少文件路径")
        if not name:
            return fail(400, "请输入新名称")
        try:
            return ok(services.rename_entry(request.user, relative, name, page=_page(request)))
        except services.FileConflict as exc:
            return fail(409, str(exc))
        except ValueError as exc:
            return fail(400, str(exc))
        except FileNotFoundError:
            return fail(404, "文件不存在（可能已被其他人删除）")
        except OSError as exc:
            logger.warning("重命名失败：%s", exc)
            return fail(500, "重命名失败，请稍后重试")


class FileMoveView(FileApiView):
    """移动文件 / 文件夹到本作用域内另一个目录（「改」权限）。"""

    def post(self, request):
        _require_action(request, permissions.ACTION_EDIT)
        payload = request.json or {}
        relative = str(payload.get("path") or "").strip()
        target = str(payload.get("target") or "").strip()
        if not relative:
            return fail(400, "缺少文件路径")
        try:
            return ok(services.move_entry(request.user, relative, target, page=_page(request)))
        except services.FileConflict as exc:
            return fail(409, str(exc))
        except ValueError as exc:
            return fail(400, str(exc))
        except FileNotFoundError:
            return fail(404, "文件不存在（可能已被其他人删除）")
        except NotADirectoryError:
            return fail(400, "目标位置不是文件夹")
        except OSError as exc:
            logger.warning("移动失败：%s", exc)
            return fail(500, "移动失败，请稍后重试")


class FilePreviewView(FileApiView):
    """只读预览单个文件（文本内容 / 二进制说明 / 超大说明）。"""

    def get(self, request):
        relative = str(request.GET.get("path") or "").strip()
        if not relative:
            return fail(400, "缺少文件路径")
        try:
            return ok(services.preview_file(request.user, relative, page=_page(request)))
        except ValueError as exc:
            return fail(400, str(exc))
        except FileNotFoundError:
            return fail(404, "文件不存在")
        except IsADirectoryError:
            return fail(400, "目标是文件夹")
        except OSError as exc:
            logger.warning("预览文件失败：%s", exc)
            return fail(500, "读取文件失败")


class FileTreeView(FileApiView):
    """文件夹内部的层级内容（扁平、带 depth）。"""

    def get(self, request):
        relative = str(request.GET.get("path") or "").strip()
        try:
            return ok(services.tree_entries(request.user, relative, page=_page(request)))
        except ValueError as exc:
            return fail(400, str(exc))
        except FileNotFoundError:
            return fail(404, "文件夹不存在")
        except NotADirectoryError:
            return fail(400, "目标不是文件夹")
        except OSError as exc:
            logger.warning("读取目录树失败：%s", exc)
            return fail(500, "读取目录失败")


class FileUploadView(FileApiView):
    """上传（可一次多个）。"""

    def post(self, request):
        _require_action(request, permissions.ACTION_ADD)
        files = request.FILES.getlist("files") or request.FILES.getlist("file")
        if not files:
            # 最常见的两种误用：字段名不对、手写 Content-Type 导致丢了 boundary
            return fail(
                400,
                "没有收到上传的文件（字段名应为 files）",
                {"hint": "请用 multipart/form-data 上传并让浏览器自动生成 boundary，不要手写 Content-Type"},
            )
        limit = int(getattr(settings, "FILE_UPLOAD_MAX_COUNT", 20))
        if len(files) > limit:
            return fail(400, f"一次最多上传 {limit} 个文件")

        relative = _relative(request)
        saved: list[dict] = []
        try:
            for uploaded in files:
                saved.append(services.save_upload(request.user, relative, uploaded, page=_page(request)))
        except services.UploadTooLarge as exc:
            return fail(413, str(exc))
        except ValueError as exc:
            return fail(400, str(exc))
        except FileNotFoundError:
            return fail(404, "上传目录不存在")
        except NotADirectoryError:
            return fail(400, "上传目标不是文件夹")
        except OSError as exc:
            logger.warning("上传失败：%s", exc)
            return fail(500, "保存文件失败")

        return ok({"saved": saved, "count": len(saved)})


class FileMkdirView(FileApiView):
    """新建文件夹。"""

    def post(self, request):
        _require_action(request, permissions.ACTION_ADD)
        payload = request.json or {}
        name = str(payload.get("name") or "").strip()
        if not name:
            return fail(400, "请输入文件夹名称")

        try:
            return ok(
                services.create_folder(
                    request.user, str(payload.get("path") or "").strip(), name, page=_page(request)
                )
            )
        except services.FileConflict as exc:
            return fail(409, str(exc))
        except ValueError as exc:
            return fail(400, str(exc))
        except FileNotFoundError:
            return fail(404, "上级目录不存在")
        except NotADirectoryError:
            return fail(400, "上级路径不是文件夹")
        except OSError as exc:
            logger.warning("新建文件夹失败：%s", exc)
            return fail(500, "新建文件夹失败")
