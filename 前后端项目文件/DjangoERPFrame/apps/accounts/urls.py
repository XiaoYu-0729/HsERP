"""账号路由。"""
from django.urls import path

from apps.accounts import views_auth, views_user

urlpatterns = [
    # 认证（注意：不含公开注册，建号走 users/ 下的管理接口）
    path("enterprises/", views_auth.EnterpriseSearchView.as_view(), name="auth-enterprise-search"),
    path("captcha/", views_auth.CaptchaView.as_view(), name="auth-captcha"),
    path("login/", views_auth.LoginView.as_view(), name="auth-login"),
    path("refresh/", views_auth.RefreshView.as_view(), name="auth-refresh"),
    path("logout/", views_auth.LogoutView.as_view(), name="auth-logout"),
    # 当前用户
    path("profile/", views_auth.ProfileView.as_view(), name="auth-profile"),
    path("password/", views_auth.ChangePasswordView.as_view(), name="auth-password"),
    # 首次登录设置新密码：免原密码（仅 must_change_password 账号可用）
    path(
        "password/initial/",
        views_auth.ChangeInitialPasswordView.as_view(),
        name="auth-initial-password",
    ),
    # 用户管理
    path("users/", views_user.UserListView.as_view(), name="user-list"),
    # 编辑用户：权限 / 角色 / 在职状态（昵称、手机、邮箱只展示，不在此改）
    path("users/<str:user_id>/", views_user.UserDetailView.as_view(), name="user-detail"),
    # /role/ 是「权限」（历史命名，保持兼容）；/custom-role/ 是「角色」
    path("users/<str:user_id>/role/", views_user.UserRoleView.as_view(), name="user-role"),
    path("users/<str:user_id>/custom-role/", views_user.UserCustomRoleView.as_view(), name="user-custom-role"),
    path("users/<str:user_id>/status/", views_user.UserStatusView.as_view(), name="user-status"),
    path("users/<str:user_id>/password/", views_user.UserResetPasswordView.as_view(), name="user-reset-pwd"),
]
