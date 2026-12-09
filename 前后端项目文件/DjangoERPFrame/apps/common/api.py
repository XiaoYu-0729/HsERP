"""接口基类：把「解析请求体 / 鉴权 / 角色校验 / 异常兜底」收敛到一处。

用法::

    class MenuListView(ApiView):
        required_roles = (ROLE_SUPER, ROLE_ADMIN)

        def get(self, request):
            return ok({"list": []})
"""
from __future__ import annotations

import json
import logging

from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from apps.common.exceptions import Forbidden, ServerException, Unauthorized
from apps.common.responses import fail

logger = logging.getLogger(__name__)


@method_decorator(csrf_exempt, name="dispatch")
class ApiView(View):
    """JSON 接口基类。

    * 鉴权靠 ``Authorization: Bearer <access_token>``，浏览器不会自动携带，天然免疫 CSRF；
      唯一带 Cookie 的 ``/api/auth/refresh`` 走 ``SameSite=Lax``，跨站 POST 不带 Cookie。
    * ``required_roles`` 为空表示「登录即可」，否则要求 ``request.user.role`` 命中其一。
    """

    http_method_names = ["get", "post", "put", "patch", "delete", "options"]
    login_required = True
    required_roles: tuple[str, ...] = ()

    def dispatch(self, request, *args, **kwargs):
        try:
            request.json = self._parse_body(request)
        except ValueError as exc:
            return fail(400, str(exc) or "请求体不是合法的 JSON")

        try:
            if self.login_required:
                user = getattr(request, "user", None)
                if user is None or not user.is_authenticated:
                    raise Unauthorized(getattr(request, "auth_error", None) or "尚未登录或登录已过期")
                if self.required_roles and user.role not in self.required_roles:
                    raise Forbidden("没有操作权限")

            return super().dispatch(request, *args, **kwargs)
        except ServerException as exc:
            if exc.code >= 500:
                logger.error("业务异常[%s]: %s", exc.code, exc.message, exc_info=True)
            else:
                logger.info("业务异常[%s] %s %s: %s", exc.code, request.method, request.path, exc.message)
            return fail(exc.code, exc.message)
        except Exception:  # noqa: BLE001 - 兜底，绝不把堆栈泄漏给调用方
            logger.exception("接口未捕获异常: %s %s", request.method, request.path)
            return fail(500, "服务器内部错误")

    def http_method_not_allowed(self, request, *args, **kwargs):
        return fail(405, f"不支持的请求方法：{request.method}")

    def options(self, request, *args, **kwargs):  # noqa: ARG002
        return JsonResponse({"code": 200, "msg": "success"})

    @staticmethod
    def _parse_body(request) -> dict:
        if request.method in {"GET", "HEAD", "OPTIONS", "DELETE"}:
            return {key: request.GET.get(key) for key in request.GET}

        content_type = (request.content_type or "").lower()

        # 表单 / multipart：**不能先读 request.body**。
        # Django 的 `HttpRequest.body` 会用 DATA_UPLOAD_MAX_MEMORY_SIZE（默认 2.5MB）卡体积，
        # 超了直接抛 RequestDataTooBig → 整个请求变成原生 400（HTML），
        # 上传大文件时表现为「文件上传返回 400」。交给 Django 的解析器按流处理：
        # 文件超过 FILE_UPLOAD_MAX_MEMORY_SIZE 会自动落到临时文件，不占内存。
        if content_type.startswith("multipart/form-data") or content_type.startswith(
            "application/x-www-form-urlencoded"
        ):
            # 触发解析后 request.FILES 才可用（视图里要用）；异常由 Django 记录，视图按空表单处理
            try:
                return request.POST.dict()
            except Exception:  # noqa: BLE001 - 坏 boundary 等异常交给视图给业务提示
                logger.warning("表单解析失败：%s %s", request.method, request.path, exc_info=True)
                return {}

        if "application/json" not in content_type:
            # 其他类型（text/plain、二进制流等）没有约定的字段语义，按空体处理
            return {}

        raw = (request.body or b"").strip()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode(request.encoding or "utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求体不是合法的 JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data


def body(request, *keys, default=None):
    """从 ``request.json`` 里按顺序取第一个存在的键，简化 ``a 或 b`` 的写法。"""
    data = getattr(request, "json", {}) or {}
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return default
