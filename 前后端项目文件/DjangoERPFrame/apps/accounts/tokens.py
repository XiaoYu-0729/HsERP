"""JWT 双令牌实现。

设计要点（与需求一一对应）：

=================  ==========================================================
access_token       有效期 5 分钟（``JWT_ACCESS_TTL``），随响应体返回，前端放内存
refresh_token      HttpOnly Cookie，默认 1 天；勾选「7 天免登录」为 7 天
每次刷新           立即签发新的 refresh_token（轮换），旧的 jti 作废
会话有效期         **跟随登录时选择的凭证有效期**（1 天 / 7 天），到期必须重新登录；
                   ``JWT_SESSION_MAX_TTL`` 只作为硬上限兜底，不再是固定的 7 天
Redis 的作用       保存 ``sid -> {user_id, jti, login_at, expires_at}``，
                   实现「轮换后可校验旧令牌」「主动登出即刻失效」「多进程共享」
=================  ==========================================================

**会话有效期 ≠ 在线状态**：在线/离线由登录日志的心跳（``ONLINE_IDLE_SECONDS``）判定，
与这里的 ``expires_at`` 无关。空闲 30 分钟只是显示离线，凭证到期才真正退出。

为什么轮换要记 jti？只校验签名的话，refresh_token 一旦泄漏可以无限续期；
记录 jti 后，攻击者用旧令牌刷新会被识别为「重放」，直接销毁整条会话。

为什么留 60 秒宽限？浏览器多标签页可能同时触发刷新，第一个请求已经把 jti 换掉，
第二个请求携带的旧 jti 是「良性重放」。不给宽限会导致用户被莫名踢下线。
"""
from __future__ import annotations

import time
import uuid

import jwt
from django.conf import settings
from django.core.cache import cache

from apps.common.exceptions import Unauthorized

TOKEN_ACCESS = "access"
TOKEN_REFRESH = "refresh"

SESSION_KEY = "auth:sess:{sid}"
REUSE_GRACE_SECONDS = 60


def _now() -> int:
    return int(time.time())


def _session_key(sid: str) -> str:
    return SESSION_KEY.format(sid=sid)


# ---------------------------------------------------------------------------
# 编解码
# ---------------------------------------------------------------------------
def _encode(user_id: str, role: str, token_type: str, sid: str, jti: str, ttl: int) -> str:
    now = _now()
    payload = {
        "sub": user_id,
        "role": role,
        "type": token_type,
        "sid": sid,
        "jti": jti,
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def _decode(token: str, expected_type: str) -> dict:
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise Unauthorized(
            "访问令牌已过期" if expected_type == TOKEN_ACCESS else "登录已过期，请重新登录"
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise Unauthorized("令牌无效") from exc

    if payload.get("type") != expected_type:
        raise Unauthorized("令牌类型错误")
    return payload


def decode_access(token: str) -> dict:
    return _decode(token, TOKEN_ACCESS)


def decode_refresh(token: str) -> dict:
    return _decode(token, TOKEN_REFRESH)


# ---------------------------------------------------------------------------
# 会话
# ---------------------------------------------------------------------------
def _build_session(user, remember: bool) -> dict:
    now = _now()
    # 会话有效期 = 登录时选择的凭证有效期：不勾选「记住我」1 天，勾选 7 天。
    # ``JWT_SESSION_MAX_TTL`` 只做硬上限（防止把 refresh TTL 配得比 7 天还长）。
    chosen = settings.JWT_REFRESH_TTL_REMEMBER if remember else settings.JWT_REFRESH_TTL
    validity = max(1, min(int(chosen), int(settings.JWT_SESSION_MAX_TTL)))
    expires_at = now + validity
    return {
        "sid": uuid.uuid4().hex,
        "user_id": user.id,
        "role": user.role,
        "jti": uuid.uuid4().hex,
        "prev_jti": "",
        "prev_at": 0,
        "remember": bool(remember),
        "login_at": now,
        "expires_at": expires_at,
        "rotated_at": now,
    }


def _save_session(session: dict) -> None:
    # 缓存 TTL 与会话绝对过期对齐：到期后 Redis 自动清理，不会泄漏内存
    ttl = max(1, session["expires_at"] - _now())
    cache.set(_session_key(session["sid"]), session, timeout=ttl)


def _cookie_ttl(session: dict) -> int:
    """这次应该给 Cookie 多长寿命：默认 1 天 / 免登录 7 天，但不超过会话剩余时间。"""
    request_ttl = settings.JWT_REFRESH_TTL_REMEMBER if session["remember"] else settings.JWT_REFRESH_TTL
    remaining = max(1, session["expires_at"] - _now())
    return int(min(request_ttl, remaining))


def _issue_tokens(session: dict) -> dict:
    """按当前会话签发一对新令牌，并把轮换信息写回会话。"""
    access = _encode(
        session["user_id"], session["role"], TOKEN_ACCESS, session["sid"], uuid.uuid4().hex,
        settings.JWT_ACCESS_TTL,
    )
    refresh_ttl = _cookie_ttl(session)
    refresh = _encode(
        session["user_id"], session["role"], TOKEN_REFRESH, session["sid"], session["jti"], refresh_ttl
    )
    return {
        "userId": session["user_id"],
        # sid 只给服务端内部用（登录日志按它回填退出时间），View 拼响应时不会透出
        "sid": session["sid"],
        "accessToken": access,
        "accessExpiresIn": settings.JWT_ACCESS_TTL,
        "refreshToken": refresh,
        "refreshMaxAge": refresh_ttl,
        "remember": session["remember"],
        "sessionExpiresAt": session["expires_at"],
    }


def issue_session(user, remember: bool = False) -> dict:
    """登录成功后建立会话。"""
    session = _build_session(user, remember)
    _save_session(session)
    return _issue_tokens(session)


def rotate_session(refresh_token: str) -> dict:
    """用 refresh_token 换新令牌：校验 jti → 轮换 jti → 重签 access/refresh。"""
    payload = decode_refresh(refresh_token)
    sid = payload.get("sid") or ""
    session = cache.get(_session_key(sid))
    if not session:
        raise Unauthorized("登录会话已失效，请重新登录")

    now = _now()
    if session["expires_at"] <= now:
        cache.delete(_session_key(sid))
        raise Unauthorized("登录已超过所选有效期（1 天 / 7 天），请重新登录")

    presented_jti = payload.get("jti")
    if presented_jti != session["jti"]:
        # 良性重放（多标签页并发刷新）在宽限期内放行，其余视为令牌被盗
        benign = presented_jti == session.get("prev_jti") and now - session.get("prev_at", 0) <= REUSE_GRACE_SECONDS
        if not benign:
            cache.delete(_session_key(sid))
            raise Unauthorized("登录状态异常，请重新登录")

    session["prev_jti"] = session["jti"]
    session["prev_at"] = now
    session["jti"] = uuid.uuid4().hex
    session["rotated_at"] = now
    _save_session(session)
    return _issue_tokens(session)


def revoke_session(sid: str) -> None:
    if sid:
        cache.delete(_session_key(sid))


def sid_from_refresh(refresh_token: str) -> str:
    """从 refresh_token 里取会话标识（容忍过期）：登出时用它回填登录日志。"""
    if not refresh_token:
        return ""
    try:
        payload = decode_refresh(refresh_token)
    except Unauthorized:
        try:
            payload = jwt.decode(refresh_token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM],
                                 options={"verify_exp": False})
        except jwt.InvalidTokenError:
            return ""
    return payload.get("sid") or ""


def revoke_by_refresh(refresh_token: str) -> None:
    """登出：容忍令牌已过期，只要能解析出 sid 就销毁会话。"""
    revoke_session(sid_from_refresh(refresh_token))


# ---------------------------------------------------------------------------
# Cookie
# ---------------------------------------------------------------------------
def set_refresh_cookie(response, token: str, max_age: int) -> None:
    response.set_cookie(
        settings.JWT_REFRESH_COOKIE,
        token,
        max_age=max_age,
        path=settings.JWT_REFRESH_COOKIE_PATH,
        httponly=True,          # JS 读不到，XSS 拿不走 refresh_token
        secure=settings.JWT_REFRESH_COOKIE_SECURE,
        samesite=settings.JWT_REFRESH_COOKIE_SAMESITE,
    )


def clear_refresh_cookie(response) -> None:
    response.delete_cookie(
        settings.JWT_REFRESH_COOKIE,
        path=settings.JWT_REFRESH_COOKIE_PATH,
        samesite=settings.JWT_REFRESH_COOKIE_SAMESITE,
    )
