"""认证接口：验证码 / 登录 / 刷新 / 登出 / 个人资料。

注意：**没有公开注册接口**。新建账号走 ``POST /api/auth/users/``（见 views_user.py），
该接口要求管理员及以上角色，避免任何人自助开号。

登录 / 登出会同步维护「登录日志」（``apps.system.models.LoginLog``）：
登录写一行（含 sid），登出按 sid 回填退出时间；改密销毁会话时记为「强制下线」。
日志写入失败不影响认证本身（见 ``apps/system/login_logs.py``）。
"""
from __future__ import annotations

from django.conf import settings
from django.core.cache import cache
from django.db.models import Q

from apps.accounts import captcha as captcha_service
from apps.accounts import services, tokens
from apps.common.api import ApiView, body
from apps.common.exceptions import BadRequest, TooManyRequests, Unauthorized
from apps.common.responses import fail, ok
from apps.system import login_logs
from apps.system.models import LOGOUT_TYPE_EXPIRED, LOGOUT_TYPE_FORCED, LOGOUT_TYPE_MANUAL


def client_ip(request) -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "") or ""


class EnterpriseSearchView(ApiView):
    """登录页「企业名」实时检索（**免登录**）。

    账号是企业内唯一的，所以登录前必须能选企业；这里只回 ``code`` 与 ``name`` 两列，
    不暴露企业联系人、地址等资料。为避免被当成企业名录爬取，做了每 IP 每分钟的次数限制。

    关键词为空时返回**前 N 家**（按编号排序，供登录页下拉初始化）；带关键词则做模糊匹配。
    结果数受 ``limit``（默认 20、上限 50）约束，不提供「全量导出」式分页，也不回联系人等资料。
    """

    login_required = False
    SEARCH_LIMIT = 60  # 每 IP 每分钟
    SEARCH_WINDOW = 60
    RESULT_LIMIT = 20
    MAX_LIMIT = 50

    def _throttle(self, request) -> None:
        key = f"enterprise-search:{client_ip(request) or 'unknown'}"
        cache.add(key, 0, timeout=self.SEARCH_WINDOW)
        try:
            hits = cache.incr(key)
        except ValueError:
            cache.set(key, 1, timeout=self.SEARCH_WINDOW)
            hits = 1
        if hits > self.SEARCH_LIMIT:
            raise TooManyRequests("查询过于频繁，请稍后再试")

    def get(self, request):
        self._throttle(request)
        keyword = (request.GET.get("keyword") or "").strip()
        try:
            limit = int(request.GET.get("limit") or self.RESULT_LIMIT)
        except (TypeError, ValueError):
            limit = self.RESULT_LIMIT
        limit = min(self.MAX_LIMIT, max(1, limit))

        from apps.enterprises.models import Enterprise

        queryset = Enterprise.objects.all()
        if keyword:
            queryset = queryset.filter(
                Q(code__icontains=keyword) | Q(name__icontains=keyword)
            )
        rows = queryset.order_by("code").values("code", "name")[:limit]
        return ok({
            "list": [{"code": row["code"], "name": row["name"] or row["code"]} for row in rows],
            "keyword": keyword,
            "limit": limit,
        })


class CaptchaView(ApiView):
    login_required = False

    def get(self, request):
        if not settings.AUTH_CAPTCHA_ENABLED:
            return ok({"enabled": False, "captchaId": "", "image": ""})
        data = captcha_service.generate()
        data["enabled"] = True
        return ok(data)


class LoginView(ApiView):
    login_required = False

    def post(self, request):
        username = body(request, "username", default="")
        password = body(request, "password", default="")
        remember = bool(body(request, "remember", default=False))

        if settings.AUTH_CAPTCHA_ENABLED:
            captcha_id = body(request, "captchaId", default="")
            captcha_code = body(request, "captchaCode", default="")
            if not captcha_service.verify(captcha_id, captcha_code):
                raise BadRequest("验证码错误或已过期")

        # 企业是登录的消歧维度：账号已改为企业内唯一（见 accounts/services.login）
        enterprise = body(request, "enterprise", default="")
        user = services.login(username, password, client_ip(request), enterprise)
        issued = tokens.issue_session(user, remember=remember)
        # 登录日志：一次会话一行，登出时按同一个 sid 回填退出时间
        login_logs.record_login(
            user,
            issued.get("sid", ""),
            client_ip(request),
            request.headers.get("User-Agent", ""),
            # 会话有效期 = 登录时选的凭证有效期（1 天 / 7 天），与 Cookie 过期时间一致
            expires_at=issued.get("sessionExpiresAt"),
        )

        response = ok(
            {
                "accessToken": issued["accessToken"],
                "accessExpiresIn": issued["accessExpiresIn"],
                "sessionExpiresAt": issued["sessionExpiresAt"],
                "remember": issued["remember"],
                "user": user.to_payload(),
            },
            "登录成功",
        )
        tokens.set_refresh_cookie(response, issued["refreshToken"], issued["refreshMaxAge"])
        return response


class RefreshView(ApiView):
    """刷新令牌：轮换 refresh_token，会话绝对过期时间不变。"""

    login_required = False

    def post(self, request):
        token = request.COOKIES.get(settings.JWT_REFRESH_COOKIE, "")
        if not token:
            raise Unauthorized("登录状态已失效，请重新登录")

        try:
            issued = tokens.rotate_session(token)
        except Unauthorized as exc:
            # 会话不可续期（超过所选 1 天 / 7 天有效期、会话丢失、令牌重放）：
            # 同步把登录日志收尾成「会话过期」，避免「日志仍显示在线」或
            # 「日志说已退出、却还能刷新」两种不一致。
            login_logs.close_session(tokens.sid_from_refresh(token), LOGOUT_TYPE_EXPIRED)
            response = fail(401, exc.message)
            tokens.clear_refresh_cookie(response)  # 令牌已不可用，顺手清掉脏 Cookie
            return response

        user = services.get_active_user(issued["userId"])
        # 刷新令牌 = 会话确实还在用：更新心跳，让「空闲超时」只对真正闲置的会话生效
        login_logs.touch_session(issued.get("sid", ""))
        response = ok(
            {
                "accessToken": issued["accessToken"],
                "accessExpiresIn": issued["accessExpiresIn"],
                "sessionExpiresAt": issued["sessionExpiresAt"],
                "remember": issued["remember"],
                "user": user.to_payload(),
            }
        )
        tokens.set_refresh_cookie(response, issued["refreshToken"], issued["refreshMaxAge"])
        return response


class LogoutView(ApiView):
    login_required = False

    def post(self, request):
        token = request.COOKIES.get(settings.JWT_REFRESH_COOKIE, "")
        # 先取 sid（登出会销毁会话，之后再解析仍可，但提前取更直观）。
        # refresh Cookie 缺失时回落到 access token 里的 sid：只要还带着有效令牌，
        # 这次退出就该有记录，不能因为 Cookie 被清掉就漏掉登出日志。
        sid = tokens.sid_from_refresh(token) or (
            (getattr(request, "jwt_payload", None) or {}).get("sid", "")
        )
        tokens.revoke_by_refresh(token)
        if sid:
            # Cookie 缺失时 sid 来自 access token：这里补一次吊销，避免「日志已退出、
            # 服务端会话还活着」——否则旧 refresh 仍能换新令牌（免登录复活）。
            tokens.revoke_session(sid)
        login_logs.close_session(sid, LOGOUT_TYPE_MANUAL)
        response = ok(msg="已退出登录")
        tokens.clear_refresh_cookie(response)
        return response


class ProfileView(ApiView):
    def get(self, request):
        return ok(request.user.to_payload())

    def put(self, request):
        user = services.update_profile(request.user, request.json)
        return ok(user.to_payload(), "资料已更新")


class ChangeInitialPasswordView(ApiView):
    """首次登录设置新密码：**不要求输入原密码**。

    只对 ``must_change_password`` 为真的账号开放（建号 / 管理员重置后），
    改成功后同样销毁会话、清 refresh cookie，让用户拿新密码重新登录。
    已正常使用的账号调它会被 400 拒绝，必须走需要原密码的 ``/auth/password/``。
    """

    def put(self, request):
        services.change_initial_password(
            request.user,
            body(request, "newPassword", default=""),
            body(request, "confirmPassword", default=""),
        )
        sid = (getattr(request, "jwt_payload", None) or {}).get("sid", "")
        tokens.revoke_session(sid)
        # 改密即强制下线：登录日志里记为「改密强制下线」，便于与主动退出区分
        login_logs.close_session(sid, LOGOUT_TYPE_FORCED)
        response = ok(msg="密码设置成功，请用新密码重新登录")
        tokens.clear_refresh_cookie(response)
        return response


class ChangePasswordView(ApiView):
    def put(self, request):
        services.change_password(
            request.user,
            body(request, "oldPassword", default=""),
            body(request, "newPassword", default=""),
            body(request, "confirmPassword", default=""),
        )
        # 改密后销毁其他会话：当前 refresh cookie 也一并失效，前端会跳登录页
        sid = (getattr(request, "jwt_payload", None) or {}).get("sid", "")
        tokens.revoke_session(sid)
        # 改密即强制下线：登录日志里记为「改密强制下线」，便于与主动退出区分
        login_logs.close_session(sid, LOGOUT_TYPE_FORCED)
        response = ok(msg="密码修改成功，请重新登录")
        tokens.clear_refresh_cookie(response)
        return response
