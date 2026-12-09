"""菜单 / 顶栏路由。"""
from django.urls import path

from apps.menus import views

urlpatterns = [
    path("bootstrap/", views.BootstrapView.as_view(), name="menu-bootstrap"),
    path("tree/", views.MenuTreeView.as_view(), name="menu-tree"),
    path("items/", views.MenuCollectionView.as_view(), name="menu-create"),
    path("items/<str:menu_id>/", views.MenuDetailView.as_view(), name="menu-detail"),
    path("topbars/", views.TopBarCollectionView.as_view(), name="topbar-list"),
    path("topbars/<str:topbar_id>/", views.TopBarDetailView.as_view(), name="topbar-detail"),
    path("topbars/<str:topbar_id>/items/", views.TopBarItemsView.as_view(), name="topbar-items"),
]
