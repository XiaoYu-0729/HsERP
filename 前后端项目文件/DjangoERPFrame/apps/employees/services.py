"""员工服务层：取号、校验、分页查询、CRUD。

**字段口径**（表列 ⇄ 前端表单 ⇄ 保存逻辑三方一致）：

* 可写：编号 / 姓名 / 性别 / 学历 / 身份证 / 出生日期 / 身份证有效期 / 省市区 /
  地址 / 入职日期 / 部门ID / 人员部门编号 / 职位ID / 床位 / 健康证有效期 / 备注 /
  离职原因 / 离职日期 / 民族 / 邮件地址（原列 ``fun``）/ 人员类型 / 类别 /
  创建日期 / 状态 / 备用列 Fnum1-5、Fvar1-10；
* **仅新增**可写：创建人（``FBiller``，界面填账号 → 反查 ``T_USER_REF`` 数字内码）；
* **不写**：``FCheck`` / ``FCheckDate``（审核信息，与部门页同样从表单下线）、
  ``fre`` / ``pact``（遗留字段，库里原样保留）。

长度/类型/取值全部照 ``dbo.employee`` 的列定义来（见
``docs/sql/sqlserver/11_employee.sql``），超长在服务层先拦住并给中文提示，
不要让 SQL Server 的 8152/2628 抛到前端。
"""
from __future__ import annotations

from datetime import datetime, time
import logging
from decimal import Decimal, InvalidOperation

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.common.exceptions import BadRequest, Forbidden, NotFound, ServerException
from apps.departments.services import (
    AUDIT_STATUSES,
    actor_ref,
    filter_by_audit_status,
    is_audited,
    is_audited_row,
    normalize_batch_ids,
    user_name_map,
    user_ref_of,
)
from apps.departments.models import Department
from apps.employees.models import (
    NAME_MAX,
    NUMBER_MAX,
    NUM_DECIMAL_PLACES,
    NUM_MAX_DIGITS,
    REMARK_MAX,
    STATE_ACTIVE,
    STATE_CHOICES,
    STATE_INACTIVE,
    TEXT_MAX,
    TYPE_CHOICES,
    VAR_MAX,
    Employee,
)

VALID_STATES = {value for value, _ in STATE_CHOICES}

logger = logging.getLogger(__name__)
VALID_TYPES = {value for value, _ in TYPE_CHOICES}

PAGE_SIZE_DEFAULT = 10
PAGE_SIZE_MAX = 200


# ---------------------------------------------------------------------------
# 取值解析：空串统一转 None（这些列可空，空串会和 NULL 混淆）
# ---------------------------------------------------------------------------
def _text(data: dict, key: str, label: str, *, required: bool = False, max_length: int = TEXT_MAX) -> str | None:
    value = data.get(key)
    text = "" if value is None else str(value).strip()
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
    _, digits, exponent = number.as_tuple()
    decimals = max(0, -exponent)
    integers = max(0, len(digits) - decimals)
    if decimals > NUM_DECIMAL_PLACES:
        raise BadRequest(f"{label}最多 {NUM_DECIMAL_PLACES} 位小数")
    if integers > NUM_MAX_DIGITS - NUM_DECIMAL_PLACES:
        raise BadRequest(f"{label}整数位不能超过 {NUM_MAX_DIGITS - NUM_DECIMAL_PLACES} 位")
    return number


def _datetime(data: dict, key: str, label: str):
    """解析 datetime 列，支持 ``YYYY-MM-DD`` 与 ``YYYY-MM-DD HH:MM[:SS]``。"""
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


def _choice(data: dict, key: str, label: str, valid: set[str]) -> str | None:
    if key not in data:
        return None
    value = data.get(key)
    text = "" if value is None else str(value).strip()
    if text == "":
        return None
    if text not in valid:
        raise BadRequest(f"{label}取值不正确")
    return text


# ---------------------------------------------------------------------------
# 取号 / 唯一性
# ---------------------------------------------------------------------------
def _next_id() -> int:
    """取号：主键非自增，取 ``MAX(id)+1``，加表锁把取号与插入串行化。"""
    with connection.cursor() as cursor:
        cursor.execute("SELECT ISNULL(MAX([id]), 0) + 1 FROM [dbo].[employee] WITH (TABLOCKX)")
        return int(cursor.fetchone()[0])


def _assert_unique(number: str, exclude_id: int | None = None, enterprise_id: str = "") -> None:
    """编号在**本企业内**唯一（库上是 (ENTERPRISE_ID, number) 联合唯一索引）。

    跨企业允许同号：A 企业有 E001，B 企业也可以有 E001。服务层查询只为给出可读提示，
    并发兜底靠库上联合唯一索引。
    """
    queryset = Employee.objects.filter(enterprise_id=enterprise_id or "")
    if exclude_id is not None:
        queryset = queryset.exclude(pk=exclude_id)
    if queryset.filter(number__iexact=number).exists():
        raise BadRequest(f"本企业内已存在员工编号「{number}」，请换一个（编号在企业内唯一）")


def _assert_department_in_enterprise(depa_id, enterprise_id: str) -> None:
    """员工挂靠的部门必须属于同一企业，避免跨企业引用（部门内码可直接被改包伪造）。

    未选部门（0）放行：允许先建档、后补部门；选了部门就必须能证明归属，
    部门未归属或属于别家企业都拒绝（fail-closed）。
    """
    depa_id = int(depa_id or 0)
    if not depa_id:
        return
    from apps.departments import services as department_services

    owner = department_services.department_enterprise(depa_id)
    if not owner:
        raise BadRequest("所选部门未归属任何企业，无法关联；请先在部门管理里指定企业")
    if owner != enterprise_id:
        raise BadRequest("所选部门不属于当前企业，请重新选择")


def scope_queryset(queryset, enterprise_id: str):
    """把员工查询限制在指定企业内。

    员工的企业归属存在 ``dbo.employee.ENTERPRISE_ID``；空串（历史遗留）对任何企业
    都不可见（fail-closed），系统不再提供「连未归属一起看」的开关。
    """
    enterprise_id = (enterprise_id or "").strip()
    if not enterprise_id:
        return queryset.none()
    return queryset.filter(enterprise_id=enterprise_id)


# ---------------------------------------------------------------------------
# 部门反查（depaid 只存内码，列表要显示部门名）
# ---------------------------------------------------------------------------
def depa_map(ids) -> dict[int, dict]:
    """``{部门内码: {"name": 名称, "number": 编号}}``：整页一次查完，不做 N+1。"""
    keys = {int(value) for value in ids if value}
    if not keys:
        return {}
    rows = Department.objects.filter(id__in=keys).values("id", "number", "name")
    return {
        row["id"]: {"name": row["name"] or "", "number": row["number"] or ""}
        for row in rows
    }


def lookup(
    keyword: str = "",
    limit: int = 20,
    enterprise_id: str = "",
) -> list[dict]:
    """轻量员工检索（用户管理 → 「员工绑定」的实时搜索用）。

    只出**账号 / 昵称来源**需要的列（内码、员工号、姓名、部门名），
    不带身份证、住址等敏感信息，也不走员工列表那套分页 / 审核过滤：
    这里的目标是「搜到人、选一个人」，不是浏览员工档案。

    **只在本企业内检索**：员工主数据已带企业列，跨企业员工既不该被搜到，
    也不该被绑定（绑定接口另有服务端校验，双保险）。

    **未审核 / 离职的员工仍然返回，但标记 ``bindable=False`` 并给出原因**：
    前端据此置灰（比「搜不到人」更好排查——用户会以为员工没建档），
    服务端在建号 / 换绑 / 启用时另有一道拦截，不依赖前端。
    """
    queryset = scope_queryset(Employee.objects.all(), enterprise_id)
    keyword = (keyword or "").strip()
    if keyword:
        queryset = queryset.filter(Q(number__icontains=keyword) | Q(name__icontains=keyword))
    rows = list(
        queryset.order_by("number").values(
            "id", "number", "name", "depa_id", "state", "checker", "check_date"
        )[: max(1, int(limit))]
    )
    depa = depa_map([row["depa_id"] for row in rows])
    items = []
    for row in rows:
        state = (row["state"] or "").strip()
        audited = is_audited_row(row["checker"], row["check_date"])
        reason = bindable_state_reason(state, audited)
        items.append(
            {
                "id": row["id"],
                "number": row["number"] or "",
                "name": row["name"] or "",
                "depaId": row["depa_id"] or 0,
                "depaName": (depa.get(row["depa_id"] or 0) or {}).get("name", ""),
                # 审核 / 在职状态：前端下拉置灰与「为什么不能选」都靠这两个字段
                "state": state,
                "audited": audited,
                "bindable": not reason,
                "bindBlockReason": reason,
            }
        )
    return items


def _with_users(items: list[Employee], data: list[dict]) -> list[dict]:
    """给载荷补上创建人 / 审核人的**账号与姓名**（T_USER_REF 批量反查，不做 N+1）。

    表里 ``FBiller`` / ``FCheck`` 存的是数字内码（bigint），界面要显示「人」，
    所以额外给 ``creator`` / ``creatorName`` / ``auditor`` / ``auditorName``。
    """
    names = user_name_map([value for item in items for value in (item.biller, item.checker)])
    for item, payload_item in zip(items, data):
        creator = names.get(item.biller or 0) or {}
        auditor = names.get(item.checker or 0) or {}
        payload_item["creator"] = creator.get("username", "")
        payload_item["creatorName"] = creator.get("name", "")
        payload_item["auditor"] = auditor.get("username", "")
        payload_item["auditorName"] = auditor.get("name", "")
    return data


def payload(employee: Employee) -> dict:
    return _with_users([employee], [employee.to_payload(depa_map([employee.depa_id]))])[0]


def payloads(items: list[Employee]) -> list[dict]:
    mapping = depa_map([item.depa_id for item in items])
    return _with_users(items, [item.to_payload(mapping) for item in items])


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------
def _filtered_queryset(
    keyword: str = "",
    state: str = "",
    depa_id: int | None = None,
    audit_status: str = "",
    enterprise_id: str = "",
):
    queryset = scope_queryset(Employee.objects.all(), enterprise_id)
    state = (state or "").strip()
    if state:
        if state not in VALID_STATES:
            raise BadRequest("状态只能是「在职(1)」或「离职(0)」")
        queryset = queryset.filter(state=state)
    if depa_id:
        queryset = queryset.filter(depa_id=depa_id)
    keyword = (keyword or "").strip()
    if keyword:
        queryset = queryset.filter(
            Q(number__icontains=keyword)
            | Q(name__icontains=keyword)
            | Q(id_card__icontains=keyword)
            | Q(depa_number__icontains=keyword)
        )
    # 审核状态：与部门列表同一套口径（待审核 / 审核通过），可与其他条件组合
    queryset = filter_by_audit_status(queryset, audit_status)
    return queryset


def list_employees(
    keyword: str = "",
    state: str = "",
    depa_id: int | None = None,
    page: int = 1,
    page_size: int = PAGE_SIZE_DEFAULT,
    audit_status: str = "",
    enterprise_id: str = "",
) -> tuple[list[Employee], int]:
    """分页查询：返回 ``(当页数据, 总条数)``。

    **按企业隔离**：只查当前企业的员工，看不到别家企业或未归属的记录。过滤条件（关键字 / 状态 / 部门 / 审核状态）都是「且」关系；
    排序固定按编号升序，筛选后不会改变顺序，分页按过滤后的总数切。
    """
    queryset = _filtered_queryset(
        keyword=keyword,
        state=state,
        depa_id=depa_id,
        audit_status=audit_status,
        enterprise_id=enterprise_id,
    )
    total = queryset.count()

    try:
        page = max(1, int(page or 1))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = int(page_size or PAGE_SIZE_DEFAULT)
    except (TypeError, ValueError):
        page_size = PAGE_SIZE_DEFAULT
    page_size = min(max(1, page_size), PAGE_SIZE_MAX)

    start = (page - 1) * page_size
    items = list(queryset.order_by("number")[start:start + page_size])
    return items, total


def get_employee(emp_id, enterprise_id: str | None = None) -> Employee:
    """取员工；传了 ``enterprise_id`` 就做企业归属校验（跨企业 403）。"""
    try:
        employee = Employee.objects.get(pk=int(emp_id))
    except (Employee.DoesNotExist, TypeError, ValueError) as exc:
        raise NotFound("员工不存在") from exc
    if enterprise_id is not None:
        own = (employee.enterprise_id or "").strip()
        if own != enterprise_id:
            raise Forbidden(f"该员工不属于当前企业（{enterprise_id or '未绑定企业'}），已拒绝操作")
    return employee


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------
def _apply_common(employee: Employee, data: dict) -> None:
    """把表单里出现的可写字段写到模型上（新增与编辑共用）。"""
    if "sex" in data:
        employee.sex = _text(data, "sex", "性别")
    if "schoolage" in data:
        employee.schoolage = _text(data, "schoolage", "学历")
    if "idCard" in data:
        employee.id_card = _text(data, "idCard", "身份证号")
    if "birthDate" in data:
        employee.birth_date = _datetime(data, "birthDate", "出生日期")
    if "idCardDate" in data:
        employee.id_card_date = _datetime(data, "idCardDate", "身份证有效期")
    if "province" in data:
        employee.province = _text(data, "province", "省份")
    if "city" in data:
        employee.city = _text(data, "city", "城市")
    if "address" in data:
        employee.address = _text(data, "address", "地址")
    if "jobDate" in data:
        employee.job_date = _datetime(data, "jobDate", "入职日期")
    if "depaId" in data:
        employee.depa_id = _int(data, "depaId", "部门ID") or 0
    if "depaNumber" in data:
        employee.depa_number = _text(data, "depaNumber", "人员部门编号")
    if "jobId" in data:
        employee.job_id = _int(data, "jobId", "职位ID") or 0
    if "bedNumber" in data:
        employee.bed_number = _text(data, "bedNumber", "床位编号")
    if "healthDate" in data:
        employee.health_date = _datetime(data, "healthDate", "健康证有效期")
    if "remark" in data:
        employee.remark = _text(data, "remark", "备注", max_length=REMARK_MAX)
    if "reason" in data:
        employee.reason = _text(data, "reason", "离职原因")
    if "dimissionTime" in data:
        employee.dimission_time = _datetime(data, "dimissionTime", "离职日期")
    if "nation" in data:
        employee.nation = _text(data, "nation", "民族")
    if "email" in data:
        # 原列名 fun，注释写明「界面复用为邮件地址」
        employee.email = _text(data, "email", "邮件地址")
    if "createDate" in data:
        employee.create_date = _datetime(data, "createDate", "创建日期")
    if "type" in data:
        employee.type = _choice(data, "type", "人员类型", VALID_TYPES)
    if "kindId" in data:
        employee.kind_id = _int(data, "kindId", "类别") or 0
    if "state" in data:
        employee.state = _choice(data, "state", "状态", VALID_STATES) or STATE_ACTIVE

    for index in range(1, 6):
        key = f"num{index}"
        if key in data:
            setattr(employee, key, _decimal(data, key, f"备用数值{index}"))
    for index in range(1, 11):
        key = f"var{index}"
        if key in data:
            setattr(employee, key, _text(data, key, f"备用字符{index}", max_length=VAR_MAX))


@transaction.atomic
def create_employee(data: dict, enterprise_id: str = "") -> Employee:
    enterprise_id = (enterprise_id or "").strip()
    if not enterprise_id:
        raise BadRequest("当前账号未绑定企业，无法新增员工")
    number = _text(data, "number", "员工编号", required=True, max_length=NUMBER_MAX)
    name = _text(data, "name", "姓名", required=True, max_length=NAME_MAX)
    _assert_unique(number, enterprise_id=enterprise_id)
    _assert_department_in_enterprise(data.get("depaId"), enterprise_id)

    employee = Employee(
        id=_next_id(),
        number=number,
        name=name,
        # 企业归属取操作人当前企业：建号即定，之后不可改（换企业请移交给对应企业维护）
        enterprise_id=enterprise_id,
        # 创建人：界面传账号文本，反查成数字内码落库（建档后不可改，规矩同部门）
        biller=actor_ref(
            data, text_key="creator", id_key="biller", label="创建人", enterprise_id=enterprise_id
        ),
        bill_date=_datetime(data, "billDate", "创建日期") or timezone.now(),
        # 两个时间列都自动填：createdate 是业务建档时间，FBillDate 是制单时间
        create_date=_datetime(data, "createDate", "创建日期") or timezone.now(),
        # depaid / jobid 是 NOT NULL，没选就落 0（表示「未分配」）
        depa_id=_int(data, "depaId", "部门ID") or 0,
        job_id=_int(data, "jobId", "职位ID") or 0,
        kind_id=_int(data, "kindId", "类别") or 0,
        state=_choice(data, "state", "状态", VALID_STATES) or STATE_ACTIVE,
    )
    # 其余可写字段（含备用列）走同一套解析
    payload_data = {key: value for key, value in data.items() if key != "creator"}
    _apply_common(employee, payload_data)
    # depaid / jobid 必须显式给值，None 会让 NOT NULL 列报错
    employee.depa_id = employee.depa_id or 0
    employee.job_id = employee.job_id or 0
    employee.save(force_insert=True)
    return employee


def bindable_state_reason(state: str, audited: bool, action: str = "绑定") -> str:
    """员工 → 账号操作的**唯一准入判定**：返回空串 = 允许，否则是要展示给用户的原因。

    两个条件缺一不可，顺序即提示优先级：

    1. **审核通过**（``FCheck`` / ``FCheckDate`` 有值）——未审核的员工是「还没确认的档案」，
       不允许拿它开账号、也不允许把账号挂上去；
    2. **在职**（``state != '0'``）——离职员工回聘前不恢复账号。

    ``action`` 只影响文案（绑定 / 换绑 / 启用），判定逻辑完全一致。
    取值版给 ``lookup()`` 这类 ``values()`` 查询复用，对象版见 ``binding_block_reason``。
    """
    if not audited:
        return f"该员工尚未审核通过，不能{action}账号；请先在员工管理里审核通过"
    if (state or "").strip() == STATE_INACTIVE:
        return f"该员工已离职，不能{action}账号；如确需使用请先在员工管理里改为在职"
    return ""


def binding_block_reason(employee, action: str = "绑定") -> str:
    """``bindable_state_reason`` 的对象版（绑定 / 换绑 / 启用三处入口共用）。"""
    return bindable_state_reason(
        getattr(employee, "state", ""), is_audited(employee), action
    )


def _disable_bound_users(employee) -> int:
    """禁用该员工绑定的账号（幂等）。

    规则：**只禁用，不删除、不解绑**。员工重新审核 / 回聘后由管理员在用户管理里重新启用，
    绑定关系保留，避免「人被删了、历史记录没法追溯」。
    禁用后 ``JwtAuthenticationMiddleware`` 会把他当匿名用户，下一次请求即 401。
    """
    from apps.accounts.models import (  # 局部导入：accounts 是底层 app，避免循环依赖
        WORK_STATUS_DISABLED,
        User,
    )

    count = User.objects.filter(employee_id=employee.pk, is_active=True).update(
        work_status=WORK_STATUS_DISABLED, is_active=False, updated_at=timezone.now()
    )
    if count:
        logger.info(
            "员工状态不再可绑 → 联动禁用账号：employee=%s number=%s 影响 %s 个账号",
            employee.pk, employee.number, count,
        )
    return count


def _sync_bound_users(employee) -> int:
    """员工状态变化后同步账号：**审核未通过或已离职 → 禁用绑定账号**（幂等）。

    触发点只有两类，都是「员工从可绑变成不可绑」：

    * 员工改成离职（``update_employee`` 传入 state='0'）；
    * 员工被反审核（``unaudit_employee`` / ``unaudit_employees``）。

    反向（重新审核 / 回聘）**不自动启用**账号：禁用是安全侧动作，恢复必须由管理员
    在用户管理里显式启用，且启用前会再校验一次员工状态（``assert_bound_employee_usable``）。
    """
    if binding_block_reason(employee, action="使用"):
        return _disable_bound_users(employee)
    return 0


@transaction.atomic
def update_employee(
    emp_id, data: dict, enterprise_id: str | None = None
) -> Employee:
    """编辑员工档案。

    审核信息（``FCheck`` / ``FCheckDate``）**不从编辑入口写**：传了也忽略，
    审核状态只能在员工列表走「审核 / 反审核」。这样「审核状态」只有两个状态源，
    联动禁用账号的触发点也就只有两处（``update_employee`` 的离职、``unaudit_*``）。

    保存后按统一判定同步账号：**离职 → 禁用绑定账号**（重新审核 / 回聘不自动启用）。
    """
    employee = get_employee(emp_id, enterprise_id)

    if "number" in data:
        number = _text(data, "number", "员工编号", required=True, max_length=NUMBER_MAX)
        _assert_unique(number, exclude_id=employee.pk, enterprise_id=employee.enterprise_id)
        employee.number = number
    if "name" in data:
        employee.name = _text(data, "name", "姓名", required=True, max_length=NAME_MAX)
    if "depaId" in data:
        _assert_department_in_enterprise(
            data.get("depaId"), enterprise_id or employee.enterprise_id
        )

    _apply_common(employee, data)
    # 创建人 / 审核信息是建档信息：编辑一律忽略（传了也不报错，值保持不变）
    employee.depa_id = employee.depa_id or 0
    employee.job_id = employee.job_id or 0
    employee.save()
    # 改成「离职」时，联动禁用其绑定的账号（回聘后由管理员手动启用）；
    # 这里走统一判定，未来若状态源增加「停用」等取值也自动生效
    _sync_bound_users(employee)
    return employee


def delete_employee(emp_id, enterprise_id: str | None = None, actor=None) -> dict:
    """删除员工档案，**并连带删除其绑定的账号**（删除前先吊销会话）。

    为什么是「删账号」而不是「解绑」：员工档案被删除意味着这个人的账号也不该继续存在，
    只解绑会留下一个还能登录、且不再对应任何员工的账号，比留着更危险。

    删除走 ``accounts.services.delete_user``，因此沿用同一套保护规则：
    不能删自己、不能删掉最后一个可用超管、不能删别家企业 / 超管的账号。
    其中任一账号删不掉时**整体回滚**（员工也不会被删），并提示先到用户管理处理——
    静默跳过会造成「员工没了、账号还在」的半删状态。

    ``actor`` 为 ``None`` 时（脚本 / 内部调用）跳过「能不能删」的权限判定，
    但「最后一个可用超管」的保护依然生效。

    返回 ``{"deletedUsers": n, "usernames": [...]}``，供接口层拼提示。
    """
    employee = get_employee(emp_id, enterprise_id)
    from apps.accounts import services as account_services  # 局部导入：避免模块级互引
    from apps.accounts.models import User

    with transaction.atomic():
        bound = list(User.objects.filter(employee_id=employee.pk).order_by("username"))
        usernames = []
        for user in bound:
            try:
                account_services.delete_user(actor, user)
            except ServerException as exc:
                raise BadRequest(
                    f"该员工绑定账号「{user.username}」无法删除（{exc.message}）；"
                    "请先在用户管理里换绑或解绑，再删除该员工"
                ) from exc
            usernames.append(user.username)
        employee.delete()
    if usernames:
        logger.info(
            "删除员工连带注销账号：employee=%s number=%s 账号=%s",
            employee.pk, employee.number, "、".join(usernames),
        )
    return {"deletedUsers": len(usernames), "usernames": usernames}


def audit_employee(emp_id, user, enterprise_id: str | None = None) -> Employee:
    """审核员工：审核人 = 当前登录用户的数字内码，审核时间 = 服务器当前时间。

    与部门审核完全同口径（``FCheck`` / ``FCheckDate`` 两列同名同义）：
    * 已审核的不允许重复审核（400）；
    * 需要独立的 ``audit`` 权限位（接口层校验）；
    * 只写这两列，其余字段不动。
    """
    if user is None or not getattr(user, "id", ""):
        raise Forbidden("未登录，无法审核")
    employee = get_employee(emp_id, enterprise_id)
    if is_audited(employee):
        raise BadRequest("该员工已审核，不能重复审核")
    with transaction.atomic():
        employee.checker = user_ref_of(user)
        employee.check_date = timezone.now()
        employee.save(update_fields=["checker", "check_date"])
    return employee


def unaudit_employee(emp_id, enterprise_id: str | None = None) -> Employee:
    """反审核员工：清空审核人 / 审核时间，回到待审核。需要 ``unaudit`` 权限位。

    **反审核 = 审核状态由「通过」变「未通过」**，与员工离职同口径处理：
    该员工绑定的账号会被联动禁用（只禁用，不解绑、不删除）。
    被禁用的账号数挂在返回对象的 ``disabled_users`` 属性上，供接口层拼提示。
    """
    employee = get_employee(emp_id, enterprise_id)
    if not is_audited(employee):
        raise BadRequest("该员工尚未审核，无需反审核")
    with transaction.atomic():
        employee.checker = 0
        employee.check_date = None
        employee.save(update_fields=["checker", "check_date"])
        employee.disabled_users = _sync_bound_users(employee)
    return employee


def audit_employees(ids, user, enterprise_id: str = "") -> dict:
    """批量审核员工：只处理未审核的，已审核计入 skipped；跨企业 id 视为不存在。"""
    if user is None or not getattr(user, "id", ""):
        raise Forbidden("未登录，无法审核")
    wanted = normalize_batch_ids(ids)
    targets = {
        row.pk: row
        for row in scope_queryset(
            Employee.objects.filter(pk__in=wanted), enterprise_id
        )
    }
    updated = skipped = 0
    with transaction.atomic():
        ref_id = user_ref_of(user) if any(not is_audited(r) for r in targets.values()) else 0
        now = timezone.now()
        for pk in wanted:
            employee = targets.get(pk)
            if employee is None:
                continue
            if is_audited(employee):
                skipped += 1
                continue
            employee.checker = ref_id
            employee.check_date = now
            employee.save(update_fields=["checker", "check_date"])
            updated += 1
    return {
        "updated": updated,
        "skipped": skipped,
        "missing": len(wanted) - len(targets),
        "total": len(wanted),
    }


def unaudit_employees(ids, enterprise_id: str = "") -> dict:
    """批量反审核员工：只处理已审核的，未审核计入 skipped；跨企业 id 视为不存在。

    与单条反审核同口径：每反审核一个员工，就联动禁用其绑定账号，
    被禁用的账号总数放在返回的 ``disabledUsers`` 里。
    """
    wanted = normalize_batch_ids(ids)
    targets = {
        row.pk: row
        for row in scope_queryset(
            Employee.objects.filter(pk__in=wanted), enterprise_id
        )
    }
    updated = skipped = disabled = 0
    with transaction.atomic():
        for pk in wanted:
            employee = targets.get(pk)
            if employee is None:
                continue
            if not is_audited(employee):
                skipped += 1
                continue
            employee.checker = 0
            employee.check_date = None
            employee.save(update_fields=["checker", "check_date"])
            disabled += _sync_bound_users(employee)
            updated += 1
    return {
        "updated": updated,
        "skipped": skipped,
        "missing": len(wanted) - len(targets),
        "total": len(wanted),
        "disabledUsers": disabled,
    }


__all__ = [
    "PAGE_SIZE_DEFAULT",
    "PAGE_SIZE_MAX",
    "TYPE_CHOICES",
    "audit_employee",
    "audit_employees",
    "bindable_state_reason",
    "binding_block_reason",
    "create_employee",
    "delete_employee",
    "depa_map",
    "get_employee",
    "list_employees",
    "lookup",
    "payload",
    "payloads",
    "scope_queryset",
    "unaudit_employee",
    "unaudit_employees",
    "update_employee",
]
