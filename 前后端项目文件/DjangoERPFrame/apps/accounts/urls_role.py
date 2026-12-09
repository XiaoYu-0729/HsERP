"""角色管理路由（挂在 /api/roles/ 下）。"""
from django.urls import path

from apps.accounts import views_role

urlpatterns = [
    path("", views_role.RoleListView.as_view(), name="role-list"),
    path("<str:role_id>/", views_role.RoleDetailView.as_view(), name="role-detail"),
]
