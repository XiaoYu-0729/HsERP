"""业务服务代理：`/api/biz/**` → Spring Boot 业务后端。

报表之外，后续业务能力（订单、库存……）会陆续落到 Spring 侧。为避免每接一个服务
就在 Django 里写一遍转发，这里提供一条**通用**通道：

* 鉴权：走 ERP 自己的 JWT（`Authorization: Bearer ...`），与其它 `/api/**` 完全一致；
* 身份：把用户 / 企业 / 是否管理员放进请求头，Spring 侧统一从 request attribute 取；
* 返回：原样透传（Spring 用与 Django 相同的 `{code,msg,data}` 信封）。

新增业务服务时，只需要在 Spring 里加 Controller（`/api/biz/<domain>/**`），
Django 这侧不用改代码。
"""
from __future__ import annotations

import logging

import requests
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator

from apps.report.proxy import _identity_headers

logger = logging.getLogger(__name__)

PASS_HEADERS = ("Content-Type", "Accept", "Accept-Language")


def _forward(request, rest: str):
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return JsonResponse({"code": 401, "msg": "尚未登录或登录已过期"}, status=200)

    base = (settings.JIMU_BASE_URL or "").rstrip("/")
    if not base:
        return JsonResponse({"code": 503, "msg": "业务后端未配置"}, status=200)

    identity = {
        "uid": getattr(user, "id", ""),
        "username": getattr(user, "username", ""),
        "nickname": getattr(user, "nickname", "") or getattr(user, "username", ""),
        "enterprise_id": getattr(user, "enterprise_id", ""),
        "enterprise_code": getattr(user, "enterprise_code", ""),
        "can_manage": "1" if getattr(user, "can_manage", False) else "",
    }
    headers = {name: request.headers[name] for name in PASS_HEADERS if request.headers.get(name)}
    headers.update(_identity_headers(identity))
    headers["X-ERP-Can-Manage"] = identity["can_manage"]

    query = request.META.get("QUERY_STRING", "")
    url = f"{base}/api/biz/{rest.lstrip('/')}" + (f"?{query}" if query else "")
    body = request.body if request.method in {"POST", "PUT", "PATCH", "DELETE"} else None
    try:
        upstream = requests.request(
            request.method,
            url,
            headers=headers,
            data=body,
            timeout=(5, int(getattr(settings, "JIMU_TIMEOUT", 30))),
        )
    except requests.RequestException as exc:
        logger.warning("业务代理失败 %s %s: %s", request.method, url, exc)
        return JsonResponse({"code": 503, "msg": "业务后端不可用"}, status=200)

    content_type = upstream.headers.get("Content-Type", "application/json")
    return HttpResponse(upstream.content, status=upstream.status_code, content_type=content_type)


@method_decorator(csrf_exempt, name="dispatch")
class BizProxyView(View):
    """把 `/api/biz/<rest>` 原样转给 Spring Boot。"""

    http_method_names = ["get", "post", "put", "patch", "delete", "options"]

    def dispatch(self, request, rest: str = "", *args, **kwargs):
        if request.method == "OPTIONS":
            return JsonResponse({"code": 200, "msg": "success"})
        return _forward(request, rest)
