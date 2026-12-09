"""登录日志服务层：写入、回填退出时间、切换企业、查询与序列化。

调用点：

* ``views_auth.LoginView``  登录成功后 ``record_login``；
* ``views_auth.LogoutView`` 主动登出 ``close_session(manual)``；
* ``views_auth.ChangePasswordView`` / ``ChangeInitialPasswordView``
  改密后会话被销毁，记 ``forced``；
* ``enterprises.services.bind_user`` 超级管理员切换企业 → ``switch_enterprise``
  （原企业那条收尾为「切换企业」，新企业另起一条登录日志）。

**合并列表 + 权限标识**：写入时按账号权限快照 ``role``（superuser / admin / user）；
列表是**一个查询入口、一套筛选分页**，每行自带角色类型，筛选项按「全部权限」划分三档。
但**数据边界只有企业一条**：``enterprise_id`` 严格过滤，超管也不例外
（见 ``build_queryset``）。超管切换企业后，只能看到当前企业的日志；
原企业的记录留在原企业，新企业的登录记录只在新企业可见。

切换企业（``switch_enterprise``）与登录/登出的日志策略不同：

* 切换：与改归属同事务，两条日志成对写入，失败整体回滚（审计不能静默丢）；
* 登录/登出/改密：尽力而为，失败只记 error，不影响用户操作。

**两件容易混淆的事，必须分开**：

1. **在线 / 离线**（展示用）：带令牌的请求与刷新令牌会更新 ``last_seen_at``（节流 1 分钟一次）；
   超过 ``ONLINE_IDLE_SECONDS``（默认 30 分钟）没心跳 → ``idle``（离线），
   但**不算退出**：``logout_at`` / ``logout_type`` 保持为空，凭证还没到期，回来还能免登录。
2. **会话有效期**（安全边界）：``expires_at`` 在登录时按用户选择的凭证有效期写入（1 天 / 7 天），
   到时由 ``close_expired_sessions`` 回填 ``logout_at = expires_at``、``logout_type='expired'``，
   并吊销服务端会话 —— 这一步才是真正的「退出」，保证日志说已过期就真的刷新不出新令牌。

``close_expired_sessions`` 在登录与打开登录日志列表时尽力执行一次（单次最多 200 条），
失败只记 error；它只处理「已到期」的行，不会把空闲会话误标成退出。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone as dt_timezone

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.system.models import (
    LOGOUT_TYPE_EXPIRED,
    LOGOUT_TYPE_LABELS,
    LOGOUT_TYPE_MANUAL,
    LOGOUT_TYPE_SWITCH,
    LoginLog,
)

logger = logging.getLogger(__name__)

STATUS_ONLINE = "online"
#: 空闲离线：还能免登录进来（凭证未到期），只是超过 ``ONLINE_IDLE_SECONDS`` 没心跳。
#: **不是退出**，``logout_at`` / ``logout_type`` 都保持为空。
STATUS_IDLE = "idle"
STATUS_LOGGED_OUT = "logged_out"
STATUS_EXPIRED = "expired"

#: 心跳写入节流（秒）：每个会话最多一分钟写一次 ``last_seen_at``，
#: 避免「每个业务请求都 UPDATE 一次审计表」。在线判定粒度本身就是分钟级，够用。
TOUCH_INTERVAL_SECONDS = 60
_TOUCH_KEY = "sys:login:touch:{sid}"

# 状态文案：四种状态互斥，界面上要能一眼区分「只是没动」和「真的退出了」
STATUS_LABELS = {
    STATUS_ONLINE: "在线",
    # 空闲离线：会话仍有效（凭证未到期），还能免登录回来，不算退出
    STATUS_IDLE: "离线",
    # 有退出记录（主动 / 改密 / 切换企业）
    STATUS_LOGGED_OUT: "已退出",
    # 超过所选有效期（1 天 / 7 天），必须重新登录
    STATUS_EXPIRED: "会话过期",
}


def role_label(role: str) -> str:
    """角色类型的中文名（超级管理员 / 管理员 / 普通用户）；未知返回空串。"""
    from apps.accounts.models import ROLE_LABELS

    return ROLE_LABELS.get(role or "", "")


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------
def _create_row(*, user, session_id: str, enterprise_id: str, ip: str, user_agent: str,
                login_at=None, logout_at=None, logout_type: str = "",
                expires_at=None) -> LoginLog:
    """**原样**写入一行日志（异常向上抛）。

    与 ``record_login`` 的区别：这里不吞异常。切换企业要求「两条日志与账号归属同生共死」，
    必须让异常冒到 ``bind_user`` 的事务里触发整体回滚；登录 / 登出则是「有最好、没有也别影响
    主流程」，走下面的尽力而为封装。

    ``expires_at``：会话有效期截止（epoch 秒或 datetime 都接受）。不传时按最长的
    ``JWT_SESSION_MAX_TTL`` 兜底，保证历史调用方也不会写出「没有有效期」的行。
    """
    started = login_at or timezone.now()
    if isinstance(expires_at, (int, float)):
        expires_at = datetime.fromtimestamp(expires_at, tz=dt_timezone.utc)
    if expires_at is None:
        expires_at = started + timedelta(seconds=int(settings.JWT_SESSION_MAX_TTL))
    return LoginLog.objects.create(
        user_id=getattr(user, "id", "") or "",
        username=getattr(user, "username", "") or "",
        nickname=getattr(user, "nickname", "") or "",
        enterprise_id=enterprise_id or "",
        session_id=session_id or "",
        login_at=started,
        # 凭证有效期：登录时选 1 天 / 7 天（切换企业沿用原会话的截止时间）
        expires_at=expires_at,
        # 登录即一次活动：新行的心跳起点与登录时间一致（切换企业新行同理）
        last_seen_at=logout_at or started,
        logout_at=logout_at,
        logout_type=logout_type,
        login_ip=(ip or "")[:64],
        user_agent=(user_agent or "")[:255],
        # 角色类型快照：列表里每行直接展示「超级管理员 / 管理员 / 普通用户」
        role=getattr(user, "role", "") or "",
    )


def _close_open_rows(session_id: str, logout_type: str) -> int:
    """**原样**收尾该会话「还没退出」的那一行（异常向上抛，供切换企业事务使用）。"""
    if not session_id:
        return 0
    return LoginLog.objects.filter(session_id=session_id, logout_at__isnull=True).update(
        logout_at=timezone.now(),
        logout_type=logout_type,
        updated_at=timezone.now(),
    )


def record_login(user, session_id: str, ip: str = "", user_agent: str = "",
                 enterprise_id: str | None = None, expires_at=None) -> None:
    """记录一次登录。失败只记日志，不影响登录流程。

    ``enterprise_id``：不传则取账号当前企业。切换企业时会先改账号归属再写新企业的日志，
    正常路径由 ``switch_enterprise`` 显式写入，这里保留参数是为了「原企业补记」等场景。

    ``expires_at``：登录时选择的凭证有效期截止（``issue_session`` 返回的
    ``sessionExpiresAt``），1 天 / 7 天；不传则按最长上限兜底。
    """
    try:
        _create_row(
            user=user,
            session_id=session_id,
            enterprise_id=(enterprise_id if enterprise_id is not None
                           else getattr(user, "enterprise_id", "") or ""),
            ip=ip,
            user_agent=user_agent,
            expires_at=expires_at,
        )
        # 顺手收尾这个账号「已经超过所选有效期、还挂着没退出」的旧会话。
        # 放到登录路径上：用户下次登录时立刻把上次到期的会话结掉，不必等列表页刷新。
        sweep_expired_sessions(user_id=getattr(user, "id", "") or "", limit=20)
    except Exception:  # noqa: BLE001 - 日志失败绝不影响登录
        logger.exception("写入登录日志失败：user=%s", getattr(user, "username", ""))


def close_session(session_id: str, logout_type: str = LOGOUT_TYPE_MANUAL) -> int:
    """按会话标识回填退出时间（幂等：已回填过的不再改），返回影响行数。

    只更新「还没退出」的那一条：一次会话正常只有一个开着的行
    （切换企业会把上一行收尾、再开新行），所以这里不会把历史行改乱。
    """
    try:
        return _close_open_rows(session_id, logout_type)
    except Exception:  # noqa: BLE001
        logger.exception("回填登录日志退出时间失败：sid=%s", session_id)
        return 0


# ---------------------------------------------------------------------------
# 心跳与在线判定（异常退出的兜底）
# ---------------------------------------------------------------------------
def _idle_delta() -> timedelta:
    """空闲阈值：超过这段时间没有任何活动，就认为该会话已经离线。"""
    return timedelta(seconds=max(60, int(getattr(settings, "ONLINE_IDLE_SECONDS", 1800) or 1800)))


def touch_session(session_id: str) -> None:
    """记录一次「会话仍在使用」（心跳），**失败只记日志**。

    什么时候调用：带令牌的业务请求（``JwtAuthenticationMiddleware`` 解析成功后）
    与刷新令牌（``RefreshView``）。节流到 ``TOUCH_INTERVAL_SECONDS``，避免每个请求都写库。

    为什么需要它：主动退出有 ``/api/auth/logout/`` 兜底，但关标签页、断网、浏览器崩溃
    不会调任何接口；没有心跳就只能靠「凭证到期」判退出。心跳停止后先由 ``_status_of``
    显示为 ``idle``（离线，仍可免登录），凭证到期再由 ``close_expired_sessions`` 真正收尾。
    """
    sid = (session_id or "").strip()
    if not sid:
        return
    cache_key = _TOUCH_KEY.format(sid=sid)
    try:
        if cache.get(cache_key):
            return
        LoginLog.objects.filter(session_id=sid, logout_at__isnull=True).update(
            last_seen_at=timezone.now(), updated_at=timezone.now()
        )
        cache.set(cache_key, 1, TOUCH_INTERVAL_SECONDS)
    except Exception:  # noqa: BLE001 - 心跳失败绝不影响业务请求
        logger.exception("更新登录心跳失败：sid=%s", sid)


def _activity_at(row: LoginLog):
    """最后一次活动时间：历史行没有心跳值时回落到登录时间。"""
    return row.last_seen_at or row.login_at


def activity_q(since):
    """「最后活动时间不早于 since」的查询条件（兼容没有心跳值的历史行）。"""
    return Q(last_seen_at__gte=since) | Q(last_seen_at__isnull=True, login_at__gte=since)


def online_q(now=None):
    """「当前在线」：没退出 + 心跳在空闲阈值内 + 会话未到期。

    三个条件缺一不可：只看心跳会把「凭证已过期但刚巧有请求」算成在线，
    只看未退出会把空闲会话永远算成在线。
    """
    now = now or timezone.now()
    return (
        Q(logout_at__isnull=True)
        & activity_q(now - _idle_delta())
        & (Q(expires_at__gt=now) | Q(expires_at__isnull=True))
    )


def idle_q(now=None):
    """「空闲离线」：没退出、会话未到期，但心跳超时（还能免登录回来，不算退出）。"""
    now = now or timezone.now()
    return (
        Q(logout_at__isnull=True)
        & Q(expires_at__gt=now)
        & ~activity_q(now - _idle_delta())
    )


def expired_q(now=None):
    """「会话过期」：已按 expired 收尾，或开着但已经超过所选有效期（1 天 / 7 天）。"""
    now = now or timezone.now()
    return Q(logout_at__isnull=False, logout_type=LOGOUT_TYPE_EXPIRED) | (
        Q(logout_at__isnull=True)
        & Q(expires_at__lte=now)
    )


def close_expired_sessions(enterprise_id: str = "", user_id: str = "", limit: int = 200) -> int:
    """把「已超过所选有效期、仍没有退出记录」的会话收尾成 ``expired``。

    与空闲离线的区别（这是两件事，不能混）：

    * 空闲超 30 分钟 → 只是**离线**，行保持未退出，凭证仍在，回来还能免登录；
    * 超过登录时选的 1 天 / 7 天 → **真正退出**：这里回填 ``logout_at = expires_at``、
      ``logout_type='expired'``，并顺手把服务端会话（cache）吊销，保证「免登录状态、
      兜底退出、日志状态」三者一致：日志说已过期，就真的刷新不出新令牌。

    收尾时间是会话到期时刻，不是「发现它过期的那一刻」，避免把在线时长算长。
    """
    now = timezone.now()
    queryset = LoginLog.objects.filter(logout_at__isnull=True, expires_at__lte=now)
    if enterprise_id:
        queryset = queryset.filter(enterprise_id=enterprise_id)
    if user_id:
        queryset = queryset.filter(user_id=user_id)

    closed = 0
    for row in queryset.order_by("expires_at")[: max(1, int(limit))]:
        end = _session_expire_at(row)
        updated = LoginLog.objects.filter(pk=row.pk, logout_at__isnull=True).update(
            logout_at=end, logout_type=LOGOUT_TYPE_EXPIRED, updated_at=now
        )
        if not updated:
            continue
        closed += 1
        # 会话已过期：吊销 cache 里的会话，避免「日志说退出、却还能拿旧 Cookie 换新令牌」
        try:
            from apps.accounts import tokens as token_service

            token_service.revoke_session(row.session_id)
        except Exception:  # noqa: BLE001 - 吊销失败不影响日志收尾
            logger.exception("吊销过期会话失败：sid=%s", row.session_id)
    if closed:
        logger.info("会话到期兜底：收尾 %s 条（enterprise=%s user=%s）",
                    closed, enterprise_id or "-", user_id or "-")
    return closed


def sweep_expired_sessions(enterprise_id: str = "", user_id: str = "", limit: int = 200) -> int:
    """``close_expired_sessions`` 的尽力而为封装：失败只记 error，不影响列表查询。"""
    try:
        return close_expired_sessions(enterprise_id=enterprise_id, user_id=user_id, limit=limit)
    except Exception:  # noqa: BLE001
        logger.exception("会话到期兜底失败：enterprise=%s user=%s", enterprise_id, user_id)
        return 0


@transaction.atomic
def switch_enterprise(user, session_id: str, old_enterprise_id: str,
                      ip: str = "", user_agent: str = "", new_enterprise_id: str = "") -> dict:
    """超级管理员切换企业：**原企业记退出、新企业记登录**（成对写入，要么都成、要么都不写）。

    调用时机：``enterprises.services.bind_user`` 在**同一个事务**里先改 ``user.enterprise_id``，
    再调用本函数；本函数抛错时，外层事务会把「账号归属」一并回滚。

    两条日志的字段口径（与切换动作一一对应）：

    * **原企业（退出）**：``enterprise_id = old_enterprise_id``（切换前归属）、
      ``logout_at = 切换时刻``、``logout_type = switch``；
      原行存在时沿用它的 ``login_at`` / ``login_ip``，
      于是这一对企业内记录自洽（登录 A 企业 → 切换时退出 A 企业）；
    * **新企业（登录）**：``enterprise_id = new_enterprise_id``（切换后归属）、
      ``login_at = 切换时刻``（与上一条同一个时间点）、``logout_at = NULL``、
      ``session_id`` 与上一条相同（同一会话），IP / UA 取本次请求。

    异常场景：

    * 原企业没有可收尾的会话行（日志功能上线前的会话 / 被人为清理）→ 补一条
      ``login_at == logout_at`` 的零时长行，保证「原企业一定有这条退出痕迹」；
    * 任一写入失败 → 异常向上抛，事务回滚，库内不留半条日志（不会出现「切了但没日志」）。
    """
    now = timezone.now()
    new_enterprise_id = new_enterprise_id or getattr(user, "enterprise_id", "") or ""
    # 同一会话跨企业迁移：有效期截止时间**沿用原会话**，切换不能延长登录凭证寿命
    old_row = (
        LoginLog.objects.filter(session_id=session_id, logout_at__isnull=True)
        .order_by("-login_at")
        .first()
    )
    expires_at = _session_expire_at(old_row) if old_row is not None else None
    closed = _close_open_rows(session_id, LOGOUT_TYPE_SWITCH)

    if not closed:
        # 兜底：原企业没有可收尾的会话行 → 补一条零时长的「切换即退出」记录
        _create_row(
            user=user,
            session_id=session_id,
            enterprise_id=old_enterprise_id or "",
            ip=ip,
            user_agent=user_agent,
            login_at=now,
            logout_at=now,
            logout_type=LOGOUT_TYPE_SWITCH,
            expires_at=expires_at,
        )
        closed = 1

    # 新企业：另起一条登录日志（与上面那条共同构成一次切换），有效期同原会话
    _create_row(
        user=user,
        session_id=session_id,
        enterprise_id=new_enterprise_id,
        ip=ip,
        user_agent=user_agent,
        login_at=now,
        expires_at=expires_at,
    )
    return {
        "oldEnterpriseId": old_enterprise_id or "",
        "newEnterpriseId": new_enterprise_id,
        "closedRows": closed,
    }


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------
def local_text(value) -> str:
    """UTC → 本地时区 ``YYYY-MM-DD HH:mm:ss``（与其它 to_payload 口径一致）。"""
    if not value:
        return ""
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.strftime("%Y-%m-%d %H:%M:%S")


def _session_expire_at(row: LoginLog):
    """会话有效期截止：登录时按所选 1 天 / 7 天写入；历史行缺失时按上限兜底。"""
    if row.expires_at:
        return row.expires_at
    return row.login_at + timedelta(seconds=int(settings.JWT_SESSION_MAX_TTL))


def _status_of(row: LoginLog) -> str:
    if row.logout_at:
        # 会话过期导致的退出（凭证到期 / 前端刷新失败）单独标出来
        return STATUS_EXPIRED if row.logout_type == LOGOUT_TYPE_EXPIRED else STATUS_LOGGED_OUT
    now = timezone.now()
    # 先看凭证是否到期：到期就是真退出，与「有没有心跳」无关
    if now >= _session_expire_at(row):
        return STATUS_EXPIRED
    # 没到期但很久没心跳：只是离线，仍可免登录回来，不算退出
    if _activity_at(row) <= now - _idle_delta():
        return STATUS_IDLE
    return STATUS_ONLINE


def to_payload(row: LoginLog, role: str = "") -> dict:
    """序列化一行。

    ``role``：历史行没有角色快照时由调用方按 user_id 现查补齐；
    再没有就只能显示为空（迁移已把历史超管行回填成 ``superuser``）。

    登录 MAC 已从列表移除（不再反查系统邻居表），因此这里不再输出 ``loginMac``。
    """
    status = _status_of(row)
    end = row.logout_at or min(timezone.now(), _session_expire_at(row))
    seconds = int((end - row.login_at).total_seconds()) if end else 0
    effective_role = (role or row.role or "") or ""
    return {
        "id": row.id,
        "userId": row.user_id,
        "username": row.username,
        "nickname": row.nickname or row.username,
        # 角色类型：区分「超级管理员 / 管理员 / 普通用户」，历史行缺失时为空串
        "role": effective_role,
        "roleLabel": role_label(effective_role),
        "sessionId": row.session_id,
        "loginAt": local_text(row.login_at),
        # 会话有效期截止（登录时选的 1 天 / 7 天）：到点必须重新登录
        "expiresAt": local_text(_session_expire_at(row)),
        # 最后活动（心跳）时间：在线判定与离线展示都以它为准
        "lastSeenAt": local_text(row.last_seen_at or row.login_at),
        "logoutAt": local_text(row.logout_at),
        "logoutType": row.logout_type or "",
        "logoutTypeLabel": LOGOUT_TYPE_LABELS.get(row.logout_type, "") if row.logout_type else "",
        "durationSeconds": max(0, seconds),
        "loginIp": row.login_ip or "",
        "userAgent": row.user_agent or "",
        "status": status,
        "statusLabel": STATUS_LABELS.get(status, status),
    }


def build_queryset(*, enterprise_id: str, keyword: str = "", user_id: str = "",
                   start=None, end=None, status: str = "", role: str = ""):
    """按条件过滤登录日志（不含分页）——**合并视图：一个列表装下所有角色，但只装本企业的**。

    数据边界只有一条规则：``enterprise_id``（当前账号所在企业）**严格过滤**，
    不分角色、不分超管与否。空串 = 查不到任何数据（与用户列表「没绑企业就宁缺勿越权」一致）。

    为什么不能再对超管放开：超管一次会话会跨企业（切企业时原企业收尾、新企业另起），
    若按 ``role='superuser'`` 跨企业取并集，当前在 A 企业就能看到 B 企业的记录 ——
    这正是「切换企业后仍可查看原企业日志」的越权来源。现在：

    * A 企业里只看得见 ``enterprise_id = A`` 的行，其中包含该会话在 A 里的进出记录；
    * 切到 B 之后，B 里只看得见 ``enterprise_id = B`` 的行，A 的那些行自然不可见。

    ``role`` 仍用于「按角色类型筛选」（列表里区分超级管理员 / 管理员 / 普通用户）。
    """
    queryset = LoginLog.objects.all()
    # 企业隔离：唯一的数据边界，所有角色一视同仁
    queryset = queryset.filter(enterprise_id=enterprise_id) if enterprise_id else queryset.none()

    if user_id:
        queryset = queryset.filter(user_id=user_id)
    if role:
        # 「全部权限」三档：超级管理员 / 管理员 / 普通用户，按 role 快照直接过滤
        queryset = queryset.filter(role=role)
    if keyword:
        queryset = queryset.filter(
            Q(username__icontains=keyword)
            | Q(nickname__icontains=keyword)
            | Q(login_ip__icontains=keyword)
        )
    if start:
        queryset = queryset.filter(login_at__gte=start)
    if end:
        queryset = queryset.filter(login_at__lte=end)

    # 状态是「算出来的」不是列：在线 = 没退出 + 心跳新鲜 + 未到期；离线 = 没退出但心跳超时
    now = timezone.now()
    if status == STATUS_ONLINE:
        queryset = queryset.filter(online_q(now))
    elif status == STATUS_IDLE:
        queryset = queryset.filter(idle_q(now))
    elif status == STATUS_LOGGED_OUT:
        queryset = queryset.filter(logout_at__isnull=False).exclude(logout_type=LOGOUT_TYPE_EXPIRED)
    elif status == STATUS_EXPIRED:
        queryset = queryset.filter(expired_q(now))
    return queryset
