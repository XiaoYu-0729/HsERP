"""业务服务路由（挂在 ``/api/biz/``）：统一转给 Spring Boot 业务后端。

浏览器侧仍然是 ERP 的 JWT（与其它 ``/api/**`` 同一套），后端再以服务令牌调用业务服务。
"""
from django.urls import re_path

from apps.report.biz_proxy import BizProxyView

urlpatterns = [
    re_path(r"^(?P<rest>.*)$", BizProxyView.as_view(), name="biz-proxy"),
]
