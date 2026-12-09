"""部门服务层：取号、校验、CRUD。

**字段口径**（表列 ⇄ 前端表单 ⇄ 保存逻辑三方一致）：

* 可写：部门编号 / 名称 / 分类 ID / 创建日期 / 状态 / 备用列；
* **仅新增**可写：创建人（``FBiller``，界面填账号 → 反查用户数字内码），编辑时忽略；
* **不接收**：审核人 / 审核日期（``FCheck`` / ``FCheckDate``）——通用保存接口不写这两列；
  它们只能经**审核接口**（``audit_department``）写入：审核人取当前登录用户、
  审核时间取服务器当前时间，且已审核的记录不允许重复审核。

不要在通用保存流程里给这两列开口子：审核有独立接口，避免「编辑一下就把审核记录改掉」。

**长度/类型/取值全部照 ``dbo.department`` 的列定义来**（见
``docs/sql/sqlserver/10_department.sql``）：超长会在 SQL Server 抛 8152/2628，
错误信息对用户不友好，所以在服务层先拦住并给出中文提示。
"""
from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal, InvalidOperation

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.common.exceptions import BadRequest, Forbidden, NotFound
from apps.accounts.models import User
from apps.departments.models import (
    NAME_MAX,
    NUMBER_MAX,
    NUM_DECIMAL_PLACES,
    NUM_MAX_DIGITS,
    STATE_CHOICES,
    STATE_DISABLED,
    STATE_NORMAL,
    VAR_MAX,
    Department,
    UserRef,
)

VALID_STATES = {value for value, _ in STATE_CHOICES}


def _text(data: dict, key: str, label: str, *, required: bool = False, max_length: int = 255) -> str | None:
    """取字符串字段：空串统一转 ``None``（原表这些列可空，存空串会和 NULL 混淆）。"""
    value = data.get(key)
    if value is None:
        text = ""
    else:
        text = str(value).strip()
    if required and not text:
        raise BadRequest(f"{label}不能为空")
    if len(text) > max_length:
        raise BadRequest(f"{label}长度不能超过 {max_length} 个字符")
    return text or None


def _int(data: dict, key: str, label: str) -> int | None:
    value = data.get(key)
    if value is None or str(value).strip() == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise BadRequest(f"{label}必须是整数") from exc


def _bigint(data: dict, key: str, label: str) -> int | None:
    """``bigint`` 与 ``int`` 在 Python 侧都是 int，这里只是把提示语分开。"""
    return _int(data, key, label)


def _decimal(data: dict, key: str, label: str) -> Decimal | None:
    value = data.get(key)
    if value is None or str(value).strip() == "":
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise BadRequest(f"{label}必须是数字") from exc
    if number.is_nan() or number.is_infinite():
        raise BadRequest(f"{label}必须是有效数字")
    # numeric(19,6)：整数位最多 13 位，小数位最多 6 位
    sign, digits, exponent = number.as_tuple()
    decimals = max(0, -exponent)
    integers = max(0, len(digits) - decimals)
    if decimals > NUM_DECIMAL_PLACES:
        raise BadRequest(f"{label}最多 {NUM_DECIMAL_PLACES} 位小数")
    if integers > NUM_MAX_DIGITS - NUM_DECIMAL_PLACES:
        raise BadRequest(f"{label}整数位不能超过 {NUM_MAX_DIGITS - NUM_DECIMAL_PLACES} 位")
    return number


def _datetime(data: dict, key: str, label: str):
    """解析 ``datetime`` 列的值，支持 ``YYYY-MM-DD`` 与 ``YYYY-MM-DD HH:MM[:SS]``。"""
    value = data.get(key)
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    parsed = parse_datetime(text)
    if parsed is None:
        date_only = parse_date(text)
        if date_only is None:
            raise BadRequest(f"{label}格式不正确（示例：2026-11-02 09:30:00）")
        parsed = datetime.combine(date_only, time.min)
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed


def _state(data: dict, key: str = "state") -> str | None:
    if key not in data:
        return None
    value = data.get(key)
    text = "" if value is None else str(value).strip()
    if text == "":
        return None
    if text not in VALID_STATES:
        raise BadRequest("状态只能是「正常(1)」或「禁用(d)」")
    return text


# ---------------------------------------------------------------------------
# 创建人 / 审核人：界面录「用户名」，表里存「数字内码」（FBiller / FCheck 是 bigint）
# ---------------------------------------------------------------------------
def user_ref_of(user) -> int:
    """取（必要时分配）某个用户的数字内码。必须在事务里调用，取号才有锁保护。"""
    row = UserRef.objects.filter(user_id=user.id).first()
    if row is not None:
        if row.username != user.username:
            # 改过账号名：按最新账号刷新，反查仍然认得这个数字内码
            UserRef.objects.filter(pk=row.pk).update(username=user.username)
        return row.ref_id
    with connection.cursor() as cursor:
        cursor.execute("SELECT ISNULL(MAX([REF_ID]), 0) + 1 FROM [dbo].[T_USER_REF] WITH (TABLOCKX)")
        ref_id = int(cursor.fetchone()[0])
    UserRef.objects.create(ref_id=ref_id, user_id=user.id, username=user.username)
    return ref_id


def _actor_ref(
    data: dict, *, text_key: str, id_key: str, label: str, enterprise_id: str = ""
) -> int:
    """把「创建人 / 审核人」解析成数字内码。

    优先级：``text_key``（用户名文本）> ``id_key``（数字内码，兼容旧调用方/脚本）> 0。

    * 空值 → 0（原表这两列的默认值就是 0，表示「未指定」）；
    * 纯数字 → 当作已有的数字内码直接落库（历史数据、自动化脚本在用）；
    * 其余按**账号**精确反查（忽略大小写）→ 拿到 ``accounts.User`` → 分配/读取数字内码。
      查不到就是 400，绝不静默丢成 0（否则用户会以为填了却没保存）。

    账号已改为**企业内唯一**：传了 ``enterprise_id`` 就只在该企业内反查，
    避免把「别家企业的同名账号」当成本企业的创建人。
    """
    raw = data.get(text_key)
    text = "" if raw is None else str(raw).strip()
    if text:
        if text.isdigit():
            return int(text)
        # 账号大小写敏感：创建人必须精确匹配，避免 AA / aa 两个账号被混用
        queryset = User.objects.filter(username=text)
        if enterprise_id:
            queryset = queryset.filter(enterprise_id=enterprise_id)
        user = queryset.first()
        if user is None:
            raise BadRequest(f"{label}「{text}」不是系统中的有效账号，请检查后重新填写")
        return user_ref_of(user)
    return _bigint(data, id_key, label) or 0


# 公开别名：员工模块（apps/employees）复用同一套「账号 → 数字内码」规则，
# 不再复制一份解析逻辑；私有名保留，老调用方不受影响。
actor_ref = _actor_ref


def user_name_map(values) -> dict[int, dict]:
    """``{数字内码: {"username": 账号, "name": 姓名}}``：列表/详情一次性批量反查。

    * ``username``：系统账号，用于对账 / 反查；
    * ``name``：界面展示用的「实际姓名」——优先取 ``User.nickname``，
      没填昵称就退化成账号（保证只读字段里永远有东西可显示）。

    两次查询解决整页（T_USER_REF + T_USER_ACCOUNT），不做 N+1。
    """
    ids = {int(value) for value in values if value}
    if not ids:
        return {}
    rows = list(UserRef.objects.filter(ref_id__in=ids).values("ref_id", "username", "user_id"))
    if not rows:
        return {}
    # 按 **user_id** 反查昵称，不能按 username：不同企业允许同名账号，
    # 用账号做键会把 A 企业的人显示成 B 企业同名人（串号）。
    users = {
        row["id"]: row
        for row in User.objects.filter(id__in=[row["user_id"] for row in rows]).values(
            "id", "nickname", "enterprise_id"
        )
    }
    return {
        row["ref_id"]: {
            "username": row["username"],
            "name": ((users.get(row["user_id"]) or {}).get("nickname") or "").strip()
            or row["username"],
        }
        for row in rows
    }


def payload_with_users(department: Department) -> dict:
    """单条载荷：把创建人 / 审核人的用户名一并带上。"""
    names = user_name_map([department.biller, department.checker])
    return department.to_payload(names)


def payloads_with_users(items: list[Department]) -> list[dict]:
    """批量载荷：一次查询解决整页的反查。"""
    names = user_name_map(
        [value for item in items for value in (item.biller, item.checker)]
    )
    return [item.to_payload(names) for item in items]


def _assert_unique(
    number: str, name: str, exclude_id: int | None = None, enterprise_id: str = ""
) -> None:
    """编号 / 名称在**本企业内**唯一（库上是 (ENTERPRISE_ID, Number/Name) 联合唯一索引）。

    不同企业可以有相同编号 / 名称；``enterprise_id`` 为空串时表示「未归属」这一桶，
    同样只在桶内唯一。这里的查询只是把冲突变成可读提示，真正兜底的是库上联合唯一索引
    （并发下服务层查询会漏，必须靠索引）。
    """
    queryset = Department.objects.filter(enterprise_id=enterprise_id or "")
    if exclude_id is not None:
        queryset = queryset.exclude(pk=exclude_id)
    if queryset.filter(Q(number__iexact=number)).exists():
        raise BadRequest(f"本企业内已存在部门编号「{number}」，请换一个（编号在企业内唯一）")
    if queryset.filter(Q(name__iexact=name)).exists():
        raise BadRequest(f"本企业内已存在部门名称「{name}」，请换一个（名称在企业内唯一）")


def owned_department_ids(enterprise_id: str) -> list[int]:
    """当前企业名下的部门内码。

    **唯一事实来源是 ``dbo.department.ENTERPRISE_ID``**（企业维度唯一键与它同一列）；
    不再有旧的部门-企业桥表，未归属（空串）的部门对任何企业都不可见。
    """
    if not enterprise_id:
        return []
    return sorted(
        Department.objects.filter(enterprise_id=enterprise_id).values_list("id", flat=True)
    )


def department_enterprise(department_id) -> str:
    """部门归属的企业编号；没有归属返回空串（fail-closed，不猜企业）。"""
    try:
        dept_id = int(department_id)
    except (TypeError, ValueError):
        return ""
    if dept_id <= 0:
        return ""
    return (
        Department.objects.filter(pk=dept_id)
        .values_list("enterprise_id", flat=True)
        .first()
    ) or ""


def list_departments(
    keyword: str = "",
    state: str = "",
    enterprise_id: str = "",
    audit_status: str = "",
) -> list[Department]:
    ids = owned_department_ids(enterprise_id)
    if not ids:
        return []
    queryset = Department.objects.filter(id__in=ids)
    state = (state or "").strip()
    if state:
        if state not in VALID_STATES:
            raise BadRequest("状态只能是「正常(1)」或「禁用(d)」")
        queryset = queryset.filter(state=state)
    keyword = (keyword or "").strip()
    if keyword:
        queryset = queryset.filter(Q(number__icontains=keyword) | Q(name__icontains=keyword))
    # 审核状态与关键字 / 状态是「且」关系，可组合使用
    queryset = filter_by_audit_status(queryset, audit_status)
    return list(queryset.order_by("number"))


def get_department(dept_id, enterprise_id: str | None = None) -> Department:
    """取部门；传了 ``enterprise_id`` 就顺带做企业归属校验（跨企业操作直接 403）。"""
    try:
        department = Department.objects.get(pk=int(dept_id))
    except (Department.DoesNotExist, TypeError, ValueError) as exc:
        raise NotFound("部门不存在") from exc
    if enterprise_id is not None:
        owner = department_enterprise(department.pk)
        if owner != enterprise_id:
            raise Forbidden(f"该部门不属于当前企业（{enterprise_id or '未绑定企业'}），已拒绝操作")
    return department


def _next_id() -> int:
    """取号：原表主键是「非自增」，业务上用「当前最大值 + 1」。

    加 ``WITH (TABLOCKX)`` 拿到排他表锁，把取号与插入串行化，
    避免两个并发请求拿到同一个号（部门表数据量小，这点锁开销可以接受）。
    必须在 ``transaction.atomic`` 里调用，锁才会持有到插入提交。
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT ISNULL(MAX([id]), 0) + 1 FROM [dbo].[department] WITH (TABLOCKX)")
        return int(cursor.fetchone()[0])


@transaction.atomic
def create_department(data: dict, enterprise_id: str = "") -> Department:
    if not enterprise_id:
        raise BadRequest("当前账号未绑定企业，无法新增部门")
    number = _text(data, "number", "部门编号", required=True, max_length=NUMBER_MAX)
    name = _text(data, "name", "部门名称", required=True, max_length=NAME_MAX)
    _assert_unique(number, name, enterprise_id=enterprise_id)

    bill_date = _datetime(data, "billDate", "创建日期") or timezone.now()

    # 只写「一个部门建档时确定」的字段：
    # * 创建人：界面传账号文本，这里反查成数字内码落库（建档后不可改）；
    # * 审核人 / 审核日期：表单已下线，请求里带了也不接收、不校验、不落库
    #   （checker / check_date 走模型默认值 0 / NULL，与表默认一致）。
    department = Department(
        id=_next_id(),
        number=number,
        name=name,
        enterprise_id=enterprise_id,
        kind_id=_int(data, "kindId", "分类ID") or 0,
        biller=_actor_ref(
            data, text_key="creator", id_key="biller", label="创建人", enterprise_id=enterprise_id
        ),
        bill_date=bill_date,
        state=_state(data) or STATE_NORMAL,
    )
    for index in range(1, 21):
        setattr(department, f"var{index}", _text(data, f"var{index}", f"备用字符{index}", max_length=VAR_MAX))
    for index in range(1, 6):
        setattr(department, f"num{index}", _decimal(data, f"num{index}", f"备用数值{index}"))

    department.save(force_insert=True)
    return department


@transaction.atomic
def update_department(dept_id, data: dict, enterprise_id: str | None = None) -> Department:
    department = get_department(dept_id, enterprise_id)

    if "number" in data or "name" in data:
        number = (
            _text(data, "number", "部门编号", required=True, max_length=NUMBER_MAX)
            if "number" in data
            else department.number
        )
        name = (
            _text(data, "name", "部门名称", required=True, max_length=NAME_MAX)
            if "name" in data
            else department.name
        )
        _assert_unique(
            number,
            name,
            exclude_id=department.pk,
            enterprise_id=enterprise_id or department.enterprise_id,
        )
        department.number = number
        department.name = name

    if "kindId" in data:
        department.kind_id = _int(data, "kindId", "分类ID") or 0
    # 创建人 / 审核人 / 审核日期是「建档信息」：编辑接口一律忽略，
    # 请求里带了也不会报错（老前端/脚本照旧能调），但值保持不变。
    if "billDate" in data:
        department.bill_date = _datetime(data, "billDate", "创建日期")
    if "state" in data:
        department.state = _state(data) or STATE_NORMAL

    for index in range(1, 21):
        key = f"var{index}"
        if key in data:
            setattr(department, key, _text(data, key, f"备用字符{index}", max_length=VAR_MAX))
    for index in range(1, 6):
        key = f"num{index}"
        if key in data:
            setattr(department, key, _decimal(data, key, f"备用数值{index}"))

    department.save()
    return department


def delete_department(dept_id, enterprise_id: str | None = None) -> None:
    get_department(dept_id, enterprise_id).delete()


# ---------------------------------------------------------------------------
# 审核
# ---------------------------------------------------------------------------
# 审核状态：与表结构一一对应——只有「审核人 / 审核时间」两列，
# 所以状态只有「待审核 / 审核通过」两种；不提供库里不存在的「审核驳回」，
# 否则筛选出来永远是空结果，属于死选项。
AUDIT_STATUS_PENDING = "pending"
AUDIT_STATUS_PASSED = "passed"
AUDIT_STATUSES = (
    (AUDIT_STATUS_PENDING, "待审核"),
    (AUDIT_STATUS_PASSED, "审核通过"),
)


def is_audited_row(checker, check_date) -> bool:
    """``is_audited`` 的**取值版**：给 ``values()`` 查询复用同一口径。

    审核判定的唯一实现放在这里，``is_audited`` 只是把 ORM 对象拆成两列再调它——
    这样「列表用 values、校验用对象」两条路径不会各自演化出两套口径。
    """
    return bool(check_date) or bool(checker or 0)


def is_audited(record) -> bool:
    """是否已审核：``FCheck``（审核人内码）或 ``FCheckDate``（审核时间）任一有值。

    部门与员工共用同一判断（两张表的审核列同名同义），列表里的「审核」按钮
    也按它决定是否出现，前后端口径必须一致。**员工绑定只认「审核通过」**，
    见 ``apps.employees.services.binding_block_reason``。
    """
    return is_audited_row(getattr(record, "checker", 0), getattr(record, "check_date", None))


def audit_status_of(record) -> str:
    """单条记录的审核状态码（与筛选条件同值域，便于对账/脚本复用）。"""
    return AUDIT_STATUS_PASSED if is_audited(record) else AUDIT_STATUS_PENDING


def filter_by_audit_status(queryset, audit_status: str = ""):
    """按审核状态过滤（部门 / 员工两条列表共用一套口径）。

    * ``pending``：审核人与审核时间都为空；
    * ``passed`` ：审核人或审核时间有值（与 ``is_audited`` 完全一致）；
    * 空串 = 不筛选；其他取值 400，避免前端传错值后静默返回全量。
    """
    status = (audit_status or "").strip().lower()
    if not status:
        return queryset
    if status == AUDIT_STATUS_PENDING:
        # 注意不能只判 checker=0：历史数据可能出现「有审核人、没审核时间」
        return queryset.filter(
            Q(checker__isnull=True) | Q(checker=0)
        ).filter(check_date__isnull=True)
    if status == AUDIT_STATUS_PASSED:
        return queryset.filter(Q(checker__gt=0) | Q(check_date__isnull=False))
    raise BadRequest("审核状态只能是「待审核(pending)」或「审核通过(passed)」")


def audit_department(dept_id, user, enterprise_id: str | None = None) -> Department:
    """审核部门：审核人 = 当前登录用户的数字内码，审核时间 = 服务器当前时间。

    * 已审核的**不允许重复审核**（400），避免覆盖原审核人与审核时间；
    * 审核属于独立权限位 ``audit``（接口层校验，不新增通用写入能力）；
    * 只写 ``FCheck`` / ``FCheckDate`` 两列，其他字段一律不动（通用编辑接口也碰不到这两列）。
    """
    if user is None or not getattr(user, "id", ""):
        raise Forbidden("未登录，无法审核")
    department = get_department(dept_id, enterprise_id)
    if is_audited(department):
        raise BadRequest("该部门已审核，不能重复审核")
    with transaction.atomic():
        department.checker = user_ref_of(user)
        department.check_date = timezone.now()
        department.save(update_fields=["checker", "check_date"])
    return department


def unaudit_department(dept_id, enterprise_id: str | None = None) -> Department:
    """反审核：清空审核人 / 审核时间，回到「待审核」，之后可重新审核。

    未审核的记录不允许反审核（400），避免空操作把列表刷成「没变化」。
    权限位是独立的 ``unaudit``（接口层校验）。
    """
    department = get_department(dept_id, enterprise_id)
    if not is_audited(department):
        raise BadRequest("该部门尚未审核，无需反审核")
    department.checker = 0
    department.check_date = None
    department.save(update_fields=["checker", "check_date"])
    return department


# ---------------------------------------------------------------------------
# 批量审核 / 批量反审核
# ---------------------------------------------------------------------------
BATCH_MAX = 500


def normalize_batch_ids(raw) -> list[int]:
    """批量操作的 id 列表：去重、去空、限长（部门 / 员工共用）。"""
    if not isinstance(raw, (list, tuple, set)):
        raise BadRequest("请选择要处理的记录（ids 应为数组）")
    ids: list[int] = []
    for item in raw:
        text = str(item or "").strip()
        if not text:
            continue
        try:
            value = int(text)
        except (TypeError, ValueError) as exc:
            raise BadRequest(f"记录内码不合法：{text}") from exc
        if value not in ids:
            ids.append(value)
    if not ids:
        raise BadRequest("请选择要处理的记录")
    if len(ids) > BATCH_MAX:
        raise BadRequest(f"一次最多处理 {BATCH_MAX} 条记录")
    return ids


def audit_departments(ids, user, enterprise_id: str | None = None) -> dict:
    """批量审核：只处理「属于当前企业且未审核」的记录，已审核的计入 skipped。

    返回 ``{"updated", "skipped", "missing", "total"}``——
    前端用它提示「已审核 N 条，跳过 M 条（已审核）」。
    """
    if user is None or not getattr(user, "id", ""):
        raise Forbidden("未登录，无法审核")
    wanted = normalize_batch_ids(ids)
    queryset = Department.objects.filter(pk__in=wanted)
    if enterprise_id is not None:
        queryset = queryset.filter(pk__in=owned_department_ids(enterprise_id))
    targets = {row.pk: row for row in queryset}
    updated = skipped = 0
    with transaction.atomic():
        ref_id = user_ref_of(user) if any(not is_audited(r) for r in targets.values()) else 0
        now = timezone.now()
        for pk in wanted:
            department = targets.get(pk)
            if department is None:
                continue
            if is_audited(department):
                skipped += 1
                continue
            department.checker = ref_id
            department.check_date = now
            department.save(update_fields=["checker", "check_date"])
            updated += 1
    return {
        "updated": updated,
        "skipped": skipped,
        "missing": len(wanted) - len(targets),
        "total": len(wanted),
    }


def unaudit_departments(ids, enterprise_id: str | None = None) -> dict:
    """批量反审核：只处理「属于当前企业且已审核」的记录，未审核的计入 skipped。"""
    wanted = normalize_batch_ids(ids)
    queryset = Department.objects.filter(pk__in=wanted)
    if enterprise_id is not None:
        queryset = queryset.filter(pk__in=owned_department_ids(enterprise_id))
    targets = {row.pk: row for row in queryset}
    updated = skipped = 0
    with transaction.atomic():
        for pk in wanted:
            department = targets.get(pk)
            if department is None:
                continue
            if not is_audited(department):
                skipped += 1
                continue
            department.checker = 0
            department.check_date = None
            department.save(update_fields=["checker", "check_date"])
            updated += 1
    return {
        "updated": updated,
        "skipped": skipped,
        "missing": len(wanted) - len(targets),
        "total": len(wanted),
    }


__all__ = [
    "AUDIT_STATUSES",
    "AUDIT_STATUS_PASSED",
    "AUDIT_STATUS_PENDING",
    "STATE_DISABLED",
    "STATE_NORMAL",
    "BATCH_MAX",
    "audit_department",
    "audit_departments",
    "audit_status_of",
    "create_department",
    "delete_department",
    "filter_by_audit_status",
    "get_department",
    "is_audited",
    "is_audited_row",
    "list_departments",
    "normalize_batch_ids",
    "owned_department_ids",
    "payload_with_users",
    "payloads_with_users",
    "unaudit_department",
    "unaudit_departments",
    "update_department",
    "user_name_map",
    "user_ref_of",
]
