"""鉴权与访问日志中间件。

``JwtAuthenticationMiddleware`` 只负责「把 Bearer 令牌解析成 request.user」，
不做拦断——拦断策略由 ``ApiView.login_required`` 决定。
这样页面、接口、静态资源可以各自采用不同的未登录处理方式。
"""
from __future__ import annotations

import logging
import time

logger = logging.getLogger("apps.access")

BEARER_PREFIX = "bearer "

# 「首次登录必须改密」期间仍放行的接口：
# 登录 / 验证码 / 续期 / 登出 / 读自己资料 / 改密 / 拉菜单骨架。
# 其余 /api/* 一律 403，保证「不改密就用不了系统」。
FORCE_CHANGE_ALLOWED_PATHS = {
    "/api/auth/login/",
    "/api/auth/captcha/",
    "/api/auth/refresh/",
    "/api/auth/logout/",
    "/api/auth/profile/",
    "/api/auth/password/",
    "/api/auth/password/initial/",
    "/api/menus/bootstrap/",
}


class JwtAuthenticationMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.jwt_payload = None
        request.auth_error = None

        header = request.headers.get("Authorization", "")
        if header.lower().startswith(BEARER_PREFIX):
            token = header[len(BEARER_PREFIX):].strip()
            # 局部导入：避免 apps 尚未 ready 时导入模型
            from apps.accounts.tokens import decode_access
            from apps.common.exceptions import Unauthorized

            try:
                payload = decode_access(token)
            except Unauthorized as exc:
                request.auth_error = exc.message
            else:
                request.jwt_payload = payload
                user = self._load_user(payload.get("sub"))
                # 「当前页面路径」：前端的接口拦截器带在 X-Page-Path 里，
                # 用于把「增 / 删 / 改」细到具体菜单项（见 apps/accounts/permissions.py）。
                # 没有这个头（脚本 / 三方调用）时不设置，权限判定回落角色全局权限位。
                page_path = (request.headers.get("X-Page-Path") or "").strip()
                if page_path:
                    user.page_path = page_path[:255]
                request.user = user

                # 登录心跳：证明这个会话仍在使用。关闭标签页 / 断网后不再更新，
                # 登录日志据此把「异常退出」判成离线（见 apps/system/login_logs.py）。
                # 内部按 1 分钟节流，且失败只记日志，不影响请求。
                try:
                    from apps.system import login_logs

                    login_logs.touch_session(payload.get("sid") or "")
                except Exception:  # noqa: BLE001 - 心跳绝不能影响业务
                    logger.exception("更新登录心跳失败")

                # 首次登录必须先改密：除白名单外的接口一律拦掉（业务码 403）。
                # 放在中间件而不是各视图里，才能覆盖「所有页面 / 所有接口」。
                if (
                    getattr(user, "must_change_password", False)
                    and request.path.startswith("/api/")
                    and request.path not in FORCE_CHANGE_ALLOWED_PATHS
                ):
                    from apps.common.responses import fail

                    return fail(
                        403,
                        "首次登录请先修改初始密码，修改成功后即可正常使用系统",
                        {"reason": "must_change_password"},
                    )

        return self.get_response(request)

    @staticmethod
    def _load_user(user_id):
        """令牌 → 用户；**被禁用（is_active=False）或已删除的账号一律当匿名**。

        access token 有 5 分钟有效期，如果只在校验密码时拦「禁用」，
        管理员禁用后对方还能拿旧令牌继续调接口。这里在每次请求解析令牌时再判一次，
        让「禁用」立刻生效（接口统一返回未登录，前端会跳登录页）。
        """
        from django.contrib.auth.models import AnonymousUser

        from apps.accounts.models import User

        if not user_id:
            return AnonymousUser()
        try:
            user = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return AnonymousUser()
        if not user.is_active:
            return AnonymousUser()
        return user


class ApiAccessLogMiddleware:
    """把慢请求与业务错误单独打一条日志，避免日志里只有 access log 的噪音。"""

    SLOW_MS = 800

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = time.perf_counter()
        response = self.get_response(request)
        if not request.path.startswith("/api/"):
            return response

        cost_ms = (time.perf_counter() - started) * 1000
        if cost_ms >= self.SLOW_MS:
            logger.warning("慢接口 %s %s %.1fms", request.method, request.path, cost_ms)
        return response
