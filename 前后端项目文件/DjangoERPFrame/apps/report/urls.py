"""报表设计的 ERP 接口路由（挂在 ``/api/report/``，走 JWT 鉴权）。"""
from django.urls import path

from apps.report import views

urlpatterns = [
    path("entry/", views.ReportEntryView.as_view(), name="report-entry"),
    path("dirs/", views.ReportDirsView.as_view(), name="report-dirs"),
    path("reports/", views.ReportListView.as_view(), name="report-list"),
    path(
        "reports/<str:report_id>/export/",
        views.ReportExportView.as_view(),
        name="report-export",
    ),
]
