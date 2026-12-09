"""积木报表的站内路由（挂在 ``/jmreport/``）。

顺序很关键：先放「我们自己的入口」（验票 / 登出），再用通配把其余请求交给反向代理。
这些请求由浏览器直接发起（iframe 导航、静态资源、报表 XHR），因此**不用 JWT**，
身份靠报表 Cookie（见 ``apps/report/tickets.py``）。
"""
from django.urls import re_path

from apps.report import proxy, views

urlpatterns = [
    re_path(r"^erp-entry$", views.erp_entry, name="jimu-entry"),
    re_path(r"^erp-logout$", views.erp_logout, name="jimu-logout"),
    # 其余全部转发给 Spring Boot（含根路径、静态资源、报表接口）
    re_path(r"^(?P<rest>.*)$", proxy.proxy_view, name="jimu-proxy"),
]
