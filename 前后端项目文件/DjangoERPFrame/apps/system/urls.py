"""系统路由。"""
from django.urls import path

from apps.system import views

urlpatterns = [
    # 首页 →「常用菜单」：当前用户近 N 天的菜单使用频率（按操作日志聚合）
    path("menu-usage/", views.MenuUsageView.as_view(), name="system-menu-usage"),
    path("health/", views.HealthView.as_view(), name="system-health"),
    # 系统日志 → 登录日志（按用户 / 时间范围 / 状态筛选，分页）
    path("logs/login/", views.LoginLogListView.as_view(), name="system-login-log"),
    # 系统日志 → 操作日志（按时间范围 / 用户 / 模块 / 操作类型筛选，分页 + 时间排序）
    path("logs/operation/", views.OperationLogListView.as_view(), name="system-operation-log"),
]
