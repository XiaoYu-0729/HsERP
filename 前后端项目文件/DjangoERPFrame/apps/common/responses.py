"""统一响应信封。

约定与前端约定保持一致：**HTTP 状态码恒为 200，业务码放在 body.code 里**。

.. code-block:: json

    {"code": 200, "msg": "success", "data": {...}}
    {"code": 401, "msg": "访问令牌已过期"}

为什么 HTTP 200？前端拦截器只需判断一个 ``code``；代价是网关/监控看不到真实状态，
因此 ``ApiAccessLogMiddleware`` 会把 ``code >= 500`` 与 4xx 单独打日志。
"""
from __future__ import annotations

from typing import Any

from django.http import JsonResponse

SUCCESS_CODE = 200
SUCCESS_MSG = "success"


def ok(data: Any = None, msg: str = SUCCESS_MSG) -> JsonResponse:
    payload: dict[str, Any] = {"code": SUCCESS_CODE, "msg": msg}
    if data is not None:
        payload["data"] = data
    return _json(payload)


def fail(code: int, msg: str, data: Any = None) -> JsonResponse:
    payload: dict[str, Any] = {"code": code, "msg": msg}
    if data is not None:
        payload["data"] = data
    return _json(payload)


def _json(payload: dict[str, Any]) -> JsonResponse:
    return JsonResponse(payload, safe=False, json_dumps_params={"ensure_ascii": False})
