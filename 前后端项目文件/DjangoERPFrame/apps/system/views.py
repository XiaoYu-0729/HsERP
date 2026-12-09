"""系统接口：常用菜单（使用频率）、健康检查、登录日志 / 操作日志查询。"""
from __future__ import annotations

from datetime import datetime, time, timedelta

from django.core.cache import cache
from django.db import connection
from django.db.models import Count, Max
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.accounts.models import MANAGE_ROLES, ROLE_CHOICES, User
from apps.common.api import ApiView
from apps.common.exceptions import BadRequest
from apps.common.responses import fail, ok
from apps.enterprises.models import Enterprise
from apps.system import login_logs, operation_logs
from apps.system.models import LoginLog, OperationLog


class HealthView(ApiView):
    """探活接口：不鉴权，给 K8s / 负载均衡用。"""

    login_required = False

    def get(self, request):
        db_ok, cache_ok = True, True
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception:  # noqa: BLE001
            db_ok = False
        try:
            cache.set("health:ping", "1", timeout=5)
            cache_ok = cache.get("health:ping") == "1"
        except Exception:  # noqa: BLE001
            cache_ok = False

        payload = {"database": db_ok, "cache": cache_ok, "vendor": connection.vendor}
        if db_ok and cache_ok:
            return ok(payload, "healthy")
        return fail(503, "unhealthy")


# ---------------------------------------------------------------------------
# 常用菜单（首页「常用菜单」模块的数据来源）
# ---------------------------------------------------------------------------
#: 不算「菜单使用」的页面路径：首页自身是所有账号的公共门户，进去看一眼不构成一次菜单使用
EXCLUDED_USAGE_PATHS = {"/dashboard"}
USAGE_CACHE_SECONDS = 60


class MenuUsageView(ApiView):
    """当前用户的菜单使用频率：按「用户 + 企业」聚合近 N 天的操作日志。

    **为什么复用操作日志，而不是新建一张计数表**

    * 操作日志已经按「谁 / 哪个企业 / 哪个页面路径（``X-Page-Path``）」记录了每一次
      人工操作，本身就是一份现成的使用频次数据；
    * 另起计数表意味着要在每个菜单入口埋点、多维护一条写入链路，还会和审计口径打架
      （同一个动作计数两次）。

    **口径**

    * 只统计 ``user_id = 当前账号`` 且 ``enterprise_id = 当前企业`` 的行：
      超级管理员切企业后频率跟着新企业走，不会把原企业的使用习惯带过来；
    * 路径是唯一身份（菜单路径不允许 `?`），按路径聚合即可
      （日志里存的是 ``pathname + search``，这里在聚合后再合并）；
    * 排序：次数降序 → 最近使用时间降序（次数相同时，最近用过的排前面）；
    * 只返回「路径 + 次数 + 最近时间」，菜单标题/图标由前端按自己的菜单树解析，
      这样角色可见范围一变，首页不会出现用户其实进不去的菜单。

    权限：登录即可（每个账号看自己的频率）。
    """

    def get(self, request):
        days = _int_param(request.GET.get("days"), 90, maximum=365)
        limit = _int_param(request.GET.get("limit"), 20, maximum=50)
        user = request.user
        # 与操作日志列表同一数据边界：只认当前企业，未绑企业时按空企业聚合（不会串到别家）
        enterprise_id = (user.enterprise_id or "").strip()

        cache_key = f"sys:menu_usage:{user.id}:{enterprise_id}:{days}:{limit}"
        items = cache.get(cache_key)
        if items is None:
            since = timezone.now() - timedelta(days=days)
            rows = (
                OperationLog.objects
                .filter(user_id=user.id, enterprise_id=enterprise_id, created_at__gte=since)
                .exclude(module_path="")
                .values("module_path")
                .annotate(hits=Count("id"), last_at=Max("created_at"))
            )
            merged: dict[str, dict] = {}
            for row in rows:
                # 历史日志可能残留带查询串的旧路径，统计前统一剥掉（只影响聚合口径）
                path = (row["module_path"] or "").split("?")[0].strip().rstrip("/") or ""
                if not path or path in EXCLUDED_USAGE_PATHS:
                    continue
                slot = merged.get(path)
                if slot is None:
                    merged[path] = {"path": path, "count": row["hits"], "last": row["last_at"]}
                else:
                    slot["count"] += row["hits"]
                    slot["last"] = max(slot["last"], row["last_at"])
            items = sorted(merged.values(), key=lambda item: (-item["count"], -item["last"].timestamp()))
            items = items[:limit]
            cache.set(cache_key, items, USAGE_CACHE_SECONDS)

        return ok({
            "days": days,
            "items": [
                {
                    "path": item["path"],
                    "count": item["count"],
                    # 统一按本地时区输出：USE_TZ=True 下直接 strftime 会拿到 UTC
                    "lastAt": timezone.localtime(item["last"]).strftime("%Y-%m-%d %H:%M:%S"),
                }
                for item in items
            ],
        })


# ---------------------------------------------------------------------------
# 登录日志
# ---------------------------------------------------------------------------
def _int_param(raw, default: int, *, minimum: int = 1, maximum: int | None = None) -> int:
    """取整型查询参数：非法值回退默认，避免 ``int('abc')`` 直接抛 500。"""
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    value = max(minimum, value)
    return min(maximum, value) if maximum else value


def _time_param(raw: str, *, end_of_day: bool):
    """解析时间条件：支持 ``YYYY-MM-DD`` 与 ``YYYY-MM-DD HH:mm:ss``，按本地时区解释。

    只给日期时，起始取 00:00:00、结束取 23:59:59.999999，
    这样「按天筛选」不会漏掉当天的记录（前端日期选择器传的就是纯日期）。

    坑：``django.utils.dateparse.parse_datetime`` 对纯日期串**也**返回当天 00:00:00，
    所以不能靠「parse_datetime 返回 None」来判断是不是纯日期——那样「结束时间」会被
    解析成当天零点，当天的记录全被过滤掉（查出来永远是 0 条）。这里先按长度分流。
    """
    text = (raw or "").strip()
    if not text:
        return None
    # parse_date / parse_datetime 对「月份 13」这类越界值会抛 ValueError（不是返回 None），
    # 一并转成 400，别让脏参数冒到 500
    try:
        if len(text) <= 10:
            day = parse_date(text)
            if day is None:
                raise ValueError(text)
            value = datetime.combine(day, time.max if end_of_day else time.min)
        else:
            value = parse_datetime(text)
            if value is None:
                raise ValueError(text)
    except ValueError as exc:
        raise BadRequest("时间格式不正确，应为 YYYY-MM-DD 或 YYYY-MM-DD HH:mm:ss") from exc
    if timezone.is_naive(value):
        value = timezone.make_aware(value, timezone.get_current_timezone())
    return value


class LoginLogListView(ApiView):
    """登录日志列表：**一个列表统一展示所有角色**，按用户 / 关键字 / 时间范围 / 状态筛选并分页。

    两条规则（缺一不可）：

    1. **企业隔离（数据边界）**：只返回 ``enterprise_id = 当前账号所在企业`` 的日志，
       超级管理员也**不例外**。超管切企业后看到的是新企业的日志，原企业的记录不可见
       —— 这是修复「切换后仍能看到原企业记录」的关键；
    2. **角色合并（展示方式）**：同一个列表里包含该企业下所有角色的记录，
       每行带 ``role`` / ``roleLabel`` 标签（超级管理员 / 管理员 / 普通用户）区分。

    筛选（用户 / 关键字 / 时间 / 状态 / 角色）、排序（登录时间倒序）、分页都在企业边界内进行。
    仅管理员及以上可访问（``required_roles``）。
    """

    required_roles = MANAGE_ROLES

    def get(self, request):
        params = request.GET
        page = _int_param(params.get("page"), 1)
        size = _int_param(params.get("pageSize"), 10, maximum=100)
        keyword = (params.get("keyword") or "").strip()
        user_id = (params.get("userId") or "").strip()
        status = (params.get("status") or "").strip()
        role = (params.get("role") or "").strip()
        start = _time_param(params.get("startTime") or "", end_of_day=False)
        end = _time_param(params.get("endTime") or "", end_of_day=True)
        if start and end and start > end:
            raise BadRequest("开始时间不能晚于结束时间")

        # 数据边界：只按当前账号所在企业过滤，与角色无关（超管不能跨企业看）
        enterprise_id = (request.user.enterprise_id or "").strip()
        # 会话到期兜底：先把「已超过所选有效期（1 天 / 7 天）仍没退出」的会话收尾成
        # expired 并吊销服务端会话，再查列表。尽力而为（失败只记日志）。
        # 注意：30 分钟没心跳只是「离线」，不在这里收尾。
        login_logs.sweep_expired_sessions(enterprise_id=enterprise_id, limit=200)
        queryset = login_logs.build_queryset(
            enterprise_id=enterprise_id,
            keyword=keyword,
            user_id=user_id,
            start=start,
            end=end,
            status=status,
            role=role,
        )

        total = queryset.count()
        rows = list(queryset[(page - 1) * size: page * size])

        # 角色快照缺失的历史行（role 列上线前写入的）按 user_id 现查一次，避免列表里出现空标签
        missing = {row.user_id for row in rows if not row.role and row.user_id}
        role_map = (
            dict(User.objects.filter(id__in=missing).values_list("id", "role")) if missing else {}
        )
        payloads = [
            login_logs.to_payload(row, role_map.get(row.user_id, ""))
            for row in rows
        ]

        # 概览：今日登录次数 / 当前在线会话数（与列表同一数据边界，不受筛选条件影响）
        today = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
        scoped = (
            LoginLog.objects.filter(enterprise_id=enterprise_id)
            if enterprise_id
            else LoginLog.objects.none()
        )
        # 在线口径与列表完全一致（没退出 + 心跳未超空闲阈值），避免「列表看不到、概览还算在线」
        online_count = scoped.filter(login_logs.online_q()).count()

        return ok({
            "list": payloads,
            "total": total,
            "page": page,
            "pageSize": size,
            # 回显数据边界：本次结果所属企业（前端副标题据此展示）
            "enterpriseId": enterprise_id,
            # 下拉数据源：状态选项 + 角色选项
            # （「用户」下拉已从前端移除，这里不再返回 users，省掉一次账号候选查询）
            "roles": [{"value": value, "label": label} for value, label in ROLE_CHOICES],
            "statuses": [
                {"value": value, "label": label}
                for value, label in login_logs.STATUS_LABELS.items()
            ],
            "summary": {
                "todayCount": scoped.filter(login_at__gte=today).count(),
                "onlineCount": online_count,
            },
        })

class OperationLogListView(ApiView):
    """操作日志列表：按时间范围 / 用户 / 模块 / 操作类型 / 结果筛选，分页，可按时间正倒序。

    **数据边界在服务端强制，且只有企业一条**（见 ``operation_logs.build_queryset``）：

    * 企业编号取 ``request.user.enterprise_id`` —— 前端没有任何企业参数可用，
      传 ``enterpriseId`` 也不会被读取；
    * 超级管理员没有豁免：切到哪家企业就只看哪家的日志。切换动作本身记在原企业，
      切换之后的后续操作才落到新企业，因此「切过去还能看到原企业」的情况不会出现；
    * 未绑定企业 → 空集（fail-closed）。

    权限：管理员及以上（``required_roles``），普通用户 403。
    """

    required_roles = MANAGE_ROLES

    def get(self, request):
        params = request.GET
        page = _int_param(params.get("page"), 1)
        size = _int_param(params.get("pageSize"), 10, maximum=100)
        keyword = (params.get("keyword") or "").strip()
        module = (params.get("module") or "").strip()
        action = (params.get("action") or "").strip()
        result = (params.get("result") or "").strip()
        # 时间排序：默认倒序（最近在前），asc 为「最早在前」
        order = "asc" if (params.get("order") or "").strip().lower() == "asc" else "desc"
        start = _time_param(params.get("startTime") or "", end_of_day=False)
        end = _time_param(params.get("endTime") or "", end_of_day=True)
        if start and end and start > end:
            raise BadRequest("开始时间不能晚于结束时间")

        enterprise_id = (request.user.enterprise_id or "").strip()
        queryset = operation_logs.build_queryset(
            enterprise_id=enterprise_id,
            keyword=keyword,
            module=module,
            action=action,
            result=result,
            start=start,
            end=end,
            order=order,
        )

        total = queryset.count()
        rows = list(queryset[(page - 1) * size: page * size])

        # 企业名：一次批量查（日志只存企业编号，展示时补名字，避免逐行 N+1）
        codes = {row.enterprise_id for row in rows if row.enterprise_id}
        name_map = (
            dict(Enterprise.objects.filter(code__in=codes).values_list("code", "name")) if codes else {}
        )
        # 操作对象中文名：同样一次性批量回查（用户/员工/部门/角色/菜单），老记录里的
        # 内码或账号名在展示时换成人能看懂的名字；对象已删除的查不到，自动回落快照
        target_names = operation_logs.resolve_target_names(
            {(row.target_type, row.target_id) for row in rows if row.target_id}
        )
        payloads = [
            operation_logs.to_payload(
                row,
                name_map.get(row.enterprise_id, "") or "",
                target_names.get((row.target_type, row.target_id), ""),
            )
            for row in rows
        ]

        return ok({
            "list": payloads,
            "total": total,
            "page": page,
            "pageSize": size,
            # 回显数据边界与排序方向，前端据此显示副标题、保持排序状态
            "enterpriseId": enterprise_id,
            "order": order,
            **operation_logs.filter_options(enterprise_id),
        })
