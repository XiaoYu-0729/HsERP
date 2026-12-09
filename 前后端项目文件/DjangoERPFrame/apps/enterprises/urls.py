"""企业信息路由。"""
from django.urls import path

from apps.enterprises import views

urlpatterns = [
    path("", views.EnterpriseCollectionView.as_view(), name="enterprise-list"),
    path("bind/", views.EnterpriseBindView.as_view(), name="enterprise-bind"),
    path("<str:enterprise_id>/", views.EnterpriseDetailView.as_view(), name="enterprise-detail"),
]
