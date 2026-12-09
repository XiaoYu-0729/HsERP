"""根路由。

所有接口挂在 ``/api`` 下，前端开发期由 Vite 代理到这里；
生产环境建议 Nginx 把 ``/api`` 反代到 Django，``/`` 交给前端静态文件。
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path


def index(_request):
    return JsonResponse({
        "service": "HsERP API",
        "docs": "接口清单见 README.md 第 6 节",
        "health": "/api/system/health/",
    })


urlpatterns = [
    path("", index),
    path("admin/", admin.site.urls),
    path("api/auth/", include("apps.accounts.urls")),
    # 角色管理独立挂载：权限项与自定义角色共用 T_ACCOUNT_ROLE，但语义上不属于「认证」
    path("api/roles/", include("apps.accounts.urls_role")),
    path("api/enterprises/", include("apps.enterprises.urls")),
    # 部门管理：数据源是 DBA 提供的 department 表（结构见 docs/sql/sqlserver/10_department.sql）
    path("api/departments/", include("apps.departments.urls")),
    # 员工管理：数据源是 DBA 提供的 employee 表（结构见 docs/sql/sqlserver/11_employee.sql）
    path("api/employees/", include("apps.employees.urls")),
    path("api/menus/", include("apps.menus.urls")),
    path("api/system/", include("apps.system.urls")),
    # AI 助手（首页 → AI助手）：转发问题给 dsh-api-gateway / DeepSeek Harness
    path("api/ai/", include("apps.ai.urls")),
    path("api/files/", include("apps.filestore.urls")),
    # 报表设计（积木报表）：入口走 JWT；报表本体走 /jmreport 反向代理（Cookie 认人）
    path("api/report/", include("apps.report.urls")),
    path("jmreport/", include("apps.report.urls_jimu")),
    # 业务服务通道：/api/biz/** 统一转给 Spring Boot（后续业务能力直接加在 Spring 侧）
    path("api/biz/", include("apps.report.urls_biz")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
