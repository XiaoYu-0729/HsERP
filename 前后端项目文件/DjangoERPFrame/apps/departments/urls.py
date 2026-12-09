"""部门管理路由（挂在 /api/departments/ 下）。"""
from django.urls import path

from apps.departments import views

urlpatterns = [
    path("", views.DepartmentCollectionView.as_view(), name="department-list"),
    # 批量审核：必须排在 "<str:dept_id>/" 之前，否则会被当成内码
    path("batch-audit/", views.DepartmentBatchAuditView.as_view(), name="department-batch-audit"),
    path(
        "batch-unaudit/",
        views.DepartmentBatchUnauditView.as_view(),
        name="department-batch-unaudit",
    ),
    # 单条审核 / 反审核：同样放在详情之前，语义更直观
    path("<str:dept_id>/audit/", views.DepartmentAuditView.as_view(), name="department-audit"),
    path(
        "<str:dept_id>/unaudit/",
        views.DepartmentUnauditView.as_view(),
        name="department-unaudit",
    ),
    path("<str:dept_id>/", views.DepartmentDetailView.as_view(), name="department-detail"),
]
