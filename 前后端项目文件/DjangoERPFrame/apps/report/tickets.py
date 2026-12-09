"""报表设计的「通行证」：短票 → Cookie → 身份。

为什么需要这一层：
    iframe 里的页面跳转、静态资源、报表接口都是**浏览器直接发起**的请求，
    带不了 ``Authorization`` 头（ERP 的 access token 存在 sessionStorage，且只用于 XHR）。
    又不能把 access token 塞进 URL（会进历史记录 / 日志）。

所以：

1. 前端调 ``/api/report/entry/``（走正常 JWT 鉴权）拿到一张**短票**（默认 60 秒、一次性语义）；
2. 浏览器打开 ``/jmreport/erp-entry?ticket=...``：Django 验票 → 种一个 HttpOnly Cookie
   （只挂在 ``/jmreport`` 路径上，不污染 /api）→ 302 到真正的报表首页；
3. 之后 iframe 内的所有请求都靠这个 Cookie 认人，Cookie 里只放「用户 id + 企业 + 展示名」，
   服务端每次重新查库确认账号仍有效（禁用账号立刻失效）。

票据用 Django 自带的 ``signing``（SECRET_KEY 派生 HMAC + 时间戳），不引入新依赖、不落库。
"""
from __future__ import annotations

import logging

from django.conf import settings
from django.core import signing

logger = logging.getLogger(__name__)

#: 签名盐：换了它等于让所有在途票据/会话失效（不影响其它模块）
SALT = "erp.report.jimu"

COOKIE_NAME = "erp_reports_ctx"

#: 身份里只放「认人」必需的字段，绝不放权限位（权限每次都按库里的实时配置判定）
IDENTITY_FIELDS = ("uid", "username", "nickname", "enterprise_id", "enterprise_code")


def _normalize(payload: dict) -> dict:
    return {key: str(payload.get(key) or "") for key in IDENTITY_FIELDS}


def issue_ticket(user) -> str:
    """签一张短票（进 URL，默认 60 秒内有效）。"""
    return signing.dumps(
        _normalize(
            {
                "uid": getattr(user, "id", ""),
                "username": getattr(user, "username", ""),
                "nickname": getattr(user, "nickname", "") or getattr(user, "username", ""),
                "enterprise_id": getattr(user, "enterprise_id", ""),
                "enterprise_code": getattr(user, "enterprise_code", ""),
            }
        ),
        salt=SALT,
        compress=True,
    )


def read_ticket(ticket: str) -> dict | None:
    """验票；过期 / 被改过 / 格式不对一律返回 None。"""
    if not ticket:
        return None
    try:
        return _normalize(signing.loads(ticket, salt=SALT, max_age=int(settings.JIMU_TICKET_TTL)))
    except signing.BadSignature:
        return None
    except signing.SignatureExpired:
        logger.info("报表票据已过期")
        return None


def session_value(identity: dict) -> str:
    """Cookie 里的内容：与票据同样的签名格式，但有效期按会话 TTL 控制。"""
    return signing.dumps(_normalize(identity), salt=SALT, compress=True)


def read_session(raw: str) -> dict | None:
    if not raw:
        return None
    try:
        return _normalize(
            signing.loads(raw, salt=SALT, max_age=int(settings.JIMU_SESSION_TTL))
        )
    except (signing.BadSignature, signing.SignatureExpired):
        return None


def active_identity(request) -> dict | None:
    """当前请求可信的身份（Cookie → 库校验）；不可信返回 None。"""
    from apps.accounts.models import User

    payload = read_session(request.COOKIES.get(COOKIE_NAME) or "")
    if not payload or not payload.get("uid"):
        return None
    user = (
        User.objects.filter(id=payload["uid"])
        .only("id", "username", "nickname", "enterprise_id", "role", "work_status", "is_active")
        .first()
    )
    if user is None or not user.is_active:
        return None
    payload["username"] = user.username
    payload["nickname"] = user.nickname or user.username
    payload["enterprise_id"] = user.enterprise_id or ""
    # 报表引擎的「租户」用企业编号：`ErpJmReportTokenService.getTenantId()` 读这个值，
    # 决定 `jimu_report.tenant_id` 的过滤与写入。取不到就等于没有租户，会看不到任何报表，
    # 所以这里必须每次都按库里的实时值下发（不能只依赖 Cookie 里的旧快照）。
    payload["enterprise_code"] = user.enterprise_id or ""
    # 权限每次都按库里的实时配置算（Cookie 里不存权限位）：
    # 报表引擎的写操作要它，见 proxy._identity_headers → X-ERP-Can-Manage
    payload["can_manage"] = "1" if getattr(user, "can_manage", False) else ""
    return payload
