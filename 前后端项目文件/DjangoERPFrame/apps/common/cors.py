"""最小 CORS 中间件。

只在 ``CORS_ALLOWED_ORIGINS`` 配置了白名单时生效；默认推荐前端用 Vite 代理走同源，
这样不需要放宽任何跨域策略，Cookie 也是同站，无需 ``SameSite=None``。
"""
from __future__ import annotations

from django.conf import settings
from django.http import HttpResponse


class CorsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.origins = set(getattr(settings, "CORS_ALLOWED_ORIGINS", []) or [])

    def __call__(self, request):
        origin = request.headers.get("Origin", "")
        allowed = bool(self.origins) and origin in self.origins

        if request.method == "OPTIONS" and allowed:
            response = HttpResponse(status=204)
        else:
            response = self.get_response(request)

        if allowed:
            response["Access-Control-Allow-Origin"] = origin
            response["Vary"] = "Origin"
            if getattr(settings, "CORS_ALLOW_CREDENTIALS", False):
                response["Access-Control-Allow-Credentials"] = "true"
            response["Access-Control-Allow-Headers"] = (
                "Authorization,Content-Type,X-Requested-With,X-Page-Path,X-Action-Name,X-Quiet"
            )
            response["Access-Control-Allow-Methods"] = "GET,POST,PUT,PATCH,DELETE,OPTIONS"
            response["Access-Control-Max-Age"] = "600"
        return response
