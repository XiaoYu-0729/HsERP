"""员工管理路由（挂在 /api/employees/ 下）。"""
from django.urls import path

from apps.employees import views

urlpatterns = [
    path("", views.EmployeeCollectionView.as_view(), name="employee-list"),
    # 放在 <str:emp_id> 之前，否则 "options" / "batch-audit" 会被当成内码
    path("options/", views.EmployeeOptionsView.as_view(), name="employee-options"),
    # 用户管理「员工绑定」的实时搜索（只读、轻量，权限口径见 EmployeeLookupView）
    path("lookup/", views.EmployeeLookupView.as_view(), name="employee-lookup"),
    path("batch-audit/", views.EmployeeBatchAuditView.as_view(), name="employee-batch-audit"),
    path(
        "batch-unaudit/",
        views.EmployeeBatchUnauditView.as_view(),
        name="employee-batch-unaudit",
    ),
    path("<str:emp_id>/audit/", views.EmployeeAuditView.as_view(), name="employee-audit"),
    path("<str:emp_id>/unaudit/", views.EmployeeUnauditView.as_view(), name="employee-unaudit"),
    path("<str:emp_id>/", views.EmployeeDetailView.as_view(), name="employee-detail"),
]
