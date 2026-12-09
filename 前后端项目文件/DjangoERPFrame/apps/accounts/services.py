"""账号服务层：注册、登录、口令校验、失败节流。

View 只做「取参数 + 拼响应」，所有业务规则放这里，方便单测与复用（比如管理端建号）。
"""
from __future__ import annotations

import logging
import re
import secrets

from django.conf import settings
from django.contrib.auth import authenticate
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, connection, transaction
from django.db.models import F
from django.utils import timezone

from apps.accounts.models import (
    ALL_ACTIONS,
    ROLE_ADMIN,
    ROLE_CHOICES,
    ROLE_KIND_ROLE,
    ROLE_SUPER,
    ROLE_USER,
    WORK_STATUS_BLOCKED,
    WORK_STATUS_LABELS,
    Role,
    User,
)
from apps.common.exceptions import (
    BadRequest,
    Forbidden,
    ServerException,
    TooManyRequests,
    Unauthorized,
)
from apps.common.models import gen_id

# 账号格式：字符集 = 字母 / 数字 / 下划线 / 点 / 连字符，长度 4-20。
# **不要求包含字母**：纯数字（如工号 20260001）、下划线为主的符号账号（如 ____）都合法，
# 只有「首尾不能是点或连字符」这一条形状限制（避免 .abc / abc- 这类容易误读的账号）。
USERNAME_MIN = 4
USERNAME_MAX = 20
USERNAME_CHARSET_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
USERNAME_EDGE_RE = re.compile(r"^[.-]|[.-]$")
# 建号时允许分配的角色：超级用户只能由 seed / django-admin 产生，
# 避免管理员通过建号接口把自己人提成超管。
ASSIGNABLE_ROLES = (ROLE_ADMIN, ROLE_USER)
VALID_ROLES = {value for value, _ in ROLE_CHOICES}
PHONE_RE = re.compile(r"^\+?\d{6,20}$")
HAS_LETTER = re.compile(r"[A-Za-z]")
HAS_DIGIT = re.compile(r"\d")
FAIL_KEY = "auth:fail:{scope}:{key}"
# 随机初始密码的字符集：去掉 0/O/1/l/I 这类易混字符，避免口头传达时抄错
PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
logger = logging.getLogger(__name__)
GENERATED_PASSWORD_LENGTH = 8


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------
def normalize_str(value, field: str, *, required: bool = True, max_length: int = 64) -> str:
    text = "" if value is None else str(value).strip()
    if required and not text:
        raise BadRequest(f"{field}不能为空")
    if len(text) > max_length:
        raise BadRequest(f"{field}长度不能超过 {max_length} 个字符")
    return text


def normalize_actions(value) -> str:
    """角色权限位（增 / 删 / 改）：归一化成 ``"add,delete,edit"`` 这种固定顺序。

    * 接受数组（前端多选）或逗号分隔字符串（脚本/老调用方）；
    * **允许为空**：``[]`` / ``""`` / ``None`` = 「一项都不给」——
      对应「只读角色」（只能看，不能增删改），按 fail-closed 处理，
      不报错、也不会偷偷补默认值（``DEFAULT_ACTIONS`` 只在调用方缺省时才会用）；
    * 非法取值 400，并指出是哪个。
    """
    if value is None:
        return ""
    if isinstance(value, str):
        items = [item.strip() for item in value.replace("，", ",").split(",")]
    elif isinstance(value, (list, tuple, set)):
        items = [str(item).strip() for item in value]
    else:
        raise BadRequest("角色权限格式不正确（应为数组）")
    items = [item.lower() for item in items if item]
    unknown = [item for item in items if item not in ALL_ACTIONS]
    if unknown:
        raise BadRequest(f"角色权限取值不正确：{'、'.join(unknown)}（只能是 add / delete / edit）")
    ordered = [action for action in ALL_ACTIONS if action in set(items)]
    return ",".join(ordered)


def validate_username(username: str) -> str:
    """校验账号格式（**不要求字母开头，也不要求包含字母**）。

    三档校验，顺序固定，错误信息只说当下这一条，便于用户一次改对：

    1. 长度：``USERNAME_MIN`` ~ ``USERNAME_MAX``（4-20）；
    2. 字符集：字母 / 数字 / 下划线 / 点 / 连字符，空格、中文、``@`` ``#`` 等一律拒绝；
    3. 形状：首尾不能是点或连字符（``.abc``、``abc-`` 这类容易误读）。

    「空值」不在这里处理：调用方先用 ``normalize_str(..., "账号")`` 拦成「账号不能为空」，
    这样长度校验不会把「没填」误报成「长度不足」。
    """
    if len(username) < USERNAME_MIN or len(username) > USERNAME_MAX:
        raise BadRequest(f"账号长度需为 {USERNAME_MIN}-{USERNAME_MAX} 位")
    if not USERNAME_CHARSET_RE.match(username):
        raise BadRequest("账号仅支持字母、数字、下划线（_）、点（.）、连字符（-）")
    if USERNAME_EDGE_RE.search(username):
        raise BadRequest("账号不能以点（.）或连字符（-）开头或结尾")
    return username


def generate_password(length: int = GENERATED_PASSWORD_LENGTH) -> str:
    """生成随机初始密码（默认 8 位）。

    * 字符集不含易混字符（0/O/1/l/I）；
    * 保证同时含字母与数字，天然满足 ``validate_password_strength``；
    * 只用于「建号 / 重置密码」这种一次性下发，服务端只存哈希，明文只在本次响应里出现。
    """
    length = max(8, int(length or GENERATED_PASSWORD_LENGTH))
    letters = [ch for ch in PASSWORD_ALPHABET if ch.isalpha()]
    digits = [ch for ch in PASSWORD_ALPHABET if ch.isdigit()]
    while True:
        password = "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(length))
        if any(ch in letters for ch in password) and any(ch in digits for ch in password):
            return password


def validate_password_strength(password: str) -> str:
    if not (6 <= len(password) <= 32):
        raise BadRequest("密码长度需为 6-32 位")
    if not HAS_LETTER.search(password):
        raise BadRequest("密码必须包含字母")
    if not HAS_DIGIT.search(password):
        raise BadRequest("密码必须包含数字")
    return password


def validate_optional_email(email: str) -> str:
    if email:
        try:
            validate_email(email)
        except ValidationError as exc:
            raise BadRequest("邮箱格式不正确") from exc
    return email


def validate_optional_phone(phone: str) -> str:
    if phone and not PHONE_RE.match(phone):
        raise BadRequest("手机号格式不正确")
    return phone


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------
def _ensure_enterprise(code: str, display_name: str = "") -> None:
    """注册时按编号补齐企业记录（局部导入，避免 app 之间循环依赖）。"""
    if not code:
        return
    from apps.enterprises.services import ensure_enterprise

    ensure_enterprise(code, display_name)


def _require_enterprise(code: str) -> None:
    """超级管理员建号时必须选择一家**已存在**的企业（下拉里选不到就说明参数被改过）。"""
    from apps.enterprises.models import Enterprise

    if not Enterprise.objects.filter(code=code).exists():
        raise BadRequest("所选企业不存在，请刷新后重新选择")


# ---------------------------------------------------------------------------
# 员工绑定（用户 ⇄ dbo.employee）
# ---------------------------------------------------------------------------
# 为什么只存内码、不存快照：员工档案（员工号 / 姓名 / 部门）只有 dbo.employee 一份事实来源，
# 用户表再存一遍就会出现「员工改了名字、账号还是旧名」的分叉。这里的函数负责在
# **保存那一刻**把员工号 / 姓名同步到账号与昵称，并把内码落库作为绑定凭证。
EMPLOYEE_NICKNAME_MAX = 32  # 与 User.nickname 列宽一致，超出会被 SQL Server 8152 拒绝
# 账号的**列宽**（Django AbstractUser.username），与上面的「账号格式长度」是两件事：
# 员工号作为账号绑定时只受列宽约束，不受 4-20 位的手工建号规则限制。
USERNAME_COLUMN_MAX = 150


def _norm_employee_id(value):
    """把前端传的 employeeId 归一化成 int / None（0 与空串都表示未绑定）。"""
    if value is None:
        return None
    if isinstance(value, bool):
        raise BadRequest("员工参数不合法")
    text = str(value).strip()
    if not text or text == "0":
        return None
    try:
        return int(text)
    except (TypeError, ValueError) as exc:
        raise BadRequest("员工参数不合法") from exc


def employee_username(employee) -> str:
    """绑定时用作账号的员工号：只受列宽约束，**不套用 4-20 位的手工建号格式规则**。

    员工号可能是纯数字或带横线（DBA 侧口径），那是既有数据，不该为了迎合
    手工建号的格式约束而拒绝绑定；这里只保证非空、长度不超过账号列宽。
    """
    number = (getattr(employee, "number", "") or "").strip()
    if not number:
        raise BadRequest("该员工没有员工号，无法作为账号绑定")
    if len(number) > USERNAME_COLUMN_MAX:
        raise BadRequest(f"员工号超过 {USERNAME_COLUMN_MAX} 个字符，无法作为账号绑定")
    return number


def employee_nickname(employee) -> str:
    """绑定时用作昵称的员工姓名（按昵称列宽截断，避免写库报错）。"""
    name = (getattr(employee, "name", "") or "").strip()
    return (name or employee_username(employee))[:EMPLOYEE_NICKNAME_MAX]


def resolve_employee(value):
    """``employeeId`` → Employee；空值返回 None；查不到 400（前端提示「员工已被删除」）。"""
    emp_id = _norm_employee_id(value)
    if emp_id is None:
        return None
    from apps.employees.models import Employee  # 局部导入：accounts 是底层 app，避免启动期循环依赖

    employee = Employee.objects.filter(pk=emp_id).first()
    if employee is None:
        raise BadRequest("员工不存在或已被删除，请重新搜索选择")
    return employee


def assert_employee_bindable(employee, target: User | None) -> None:
    """校验员工能否被绑定：**必须审核通过且在职**、**一个员工只能绑一个账号**。

    「审核通过」是硬前提：员工没审核就是「还没确认的档案」，不允许拿它开账号，
    否则会出现「人还没入职审核，账号已经能登录」的口径冲突。

    「一个员工 → 一个账号」在库里没有唯一索引兜底（SQL Server 单列唯一索引只允许一个 NULL，
    未绑定用户会互相冲突），所以这里必须在事务里显式查一遍；
    ``update_user`` / ``register`` 都在 ``transaction.atomic`` 内调用。

    状态判定（审核 + 在职）**只有一份实现**：``employees.services.binding_block_reason``，
    建号 / 换绑 / 启用账号三处入口共用，避免各写一套后互相漂移。

    账号与员工号已经解耦（账号只是默认填充员工号，可改），所以不再校验
    「员工号是否与别的账号重名」——那条约束只在账号被强制等于员工号时才成立。
    """
    from apps.employees.services import binding_block_reason  # 局部导入：accounts 是底层 app

    reason = binding_block_reason(employee)
    if reason:
        raise BadRequest(reason)

    others = User.objects.filter(employee_id=employee.pk)
    if target is not None and target.pk:
        others = others.exclude(pk=target.pk)
    bound = others.values("username", "nickname").first()
    if bound:
        who = bound["username"] + (f"（{bound['nickname']}）" if bound.get("nickname") else "")
        raise BadRequest(f"该员工已绑定账号「{who}」，请先到该账号解绑后再绑定")


def assert_bound_employee_usable(target: User) -> None:
    """启用账号前的兜底校验：绑定的员工必须仍然「审核通过 + 在职」。

    员工离职 / 被反审核时会自动禁用账号，但管理员可以在用户管理里手工点「启用」——
    如果这里不拦，禁用规则就被绕过一次（人已经离职 / 未审核，账号却能登录）。

    没有绑定员工、或绑定的员工已被删除时不拦（悬空内码不阻塞账号运维）。
    """
    if not target.employee_id:
        return
    from apps.employees.models import Employee
    from apps.employees.services import binding_block_reason

    employee = Employee.objects.filter(pk=target.employee_id).first()
    if employee is None:
        return
    reason = binding_block_reason(employee, action="启用")
    if reason:
        raise BadRequest(reason)


def assert_employee_in_enterprise(employee, enterprise_id: str) -> None:
    """绑定员工前校验：该员工必须属于操作人**当前企业**。

    「员工属于哪家企业」以 ``dbo.employee.ENTERPRISE_ID`` 为**唯一事实来源**
    （员工表已加企业列，不再经部门 / 桥表反推）。前端下拉只列本企业，但服务端必须再拦一次，
    否则管理员可以给自己企业的账号绑上别家企业的员工。

    判定一律 fail-closed：

    * 操作人没有企业 → ``BadRequest``（调用方会先拦，这里再兜一层）；
    * 员工没有企业归属（空串，历史数据）→ ``Forbidden``：无法证明归属，不猜；
    * 员工属于别家企业 → ``Forbidden``。

    错误信息只说明「不属于当前企业」，不回显对方企业名或占用账号，
    避免跨企业探测时泄露信息。
    """
    enterprise_id = (enterprise_id or "").strip()
    if not enterprise_id:
        raise BadRequest("当前账号未绑定企业，无法绑定员工；请先绑定或切换到目标企业")

    own = (getattr(employee, "enterprise_id", "") or "").strip()
    if not own:
        raise Forbidden("该员工未归属任何企业，无法绑定；请先在员工管理里补全企业归属")
    if own != enterprise_id:
        raise Forbidden(
            f"该员工不属于当前企业（{enterprise_id}），已拒绝绑定；"
            "请切换到该员工所属企业后再建号"
        )


def assert_username_available(
    username: str, target: User | None, enterprise_id: str = "", role: str = ""
) -> None:
    """账号唯一性：**企业内唯一，且大小写敏感**。

    * ``AA`` 与 ``aa`` 是两个不同账号（库上 ``username`` 列为 CS 排序规则）；
    * 不同企业可以存在完全相同的账号名（唯一键 ``(username, enterprise_id)``）；
    * **超管账号名全局独占**：某个用户名一旦属于超级管理员，其它任何企业都不能再用；
      反过来创建 / 改名成超级管理员时，该名字也不能已被任何账号占用。
      这类冲突统一提示「超级管理员账号不允许使用」，避免出现「A 企业超管、
      B 企业同名普通账号」这种权限边界说不清的组合。
    """
    queryset = User.objects.filter(
        username=username, enterprise_id=(enterprise_id or "")
    )
    if target is not None and target.pk:
        queryset = queryset.exclude(pk=target.pk)
    if queryset.exists():
        raise BadRequest(f"账号「{username}」已存在，请换一个")

    # 该名字已被某个超级管理员占用 -> 任何企业都不许再用
    super_owner = User.objects.filter(username=username, role=ROLE_SUPER)
    if target is not None and target.pk:
        super_owner = super_owner.exclude(pk=target.pk)
    if super_owner.exists():
        raise BadRequest(f"「{username}」是超级管理员账号，超级管理员账号不允许使用")

    # 要创建 / 改成超级管理员：该名字不能已被任何账号占用（含别家企业）
    if role == ROLE_SUPER:
        occupied = User.objects.filter(username=username)
        if target is not None and target.pk:
            occupied = occupied.exclude(pk=target.pk)
        if occupied.exists():
            raise BadRequest(f"「{username}」已被其它账号使用，超级管理员账号不允许重名")


def employee_summary(employee, depa: dict | None = None) -> dict:
    """员工绑定回显：只带账号 / 昵称来源需要的字段（不含身份证等敏感列）。

    额外带 ``state`` / ``audited`` / ``bindable`` / ``bindBlockReason``：
    编辑抽屉回显「当前绑的是谁」时，如果该员工已被反审核或离职，
    要能直接告诉管理员「账号为什么被禁用了」，而不是只显示一个员工号。
    """
    from apps.employees.services import bindable_state_reason  # 局部导入：避免模块级互引
    from apps.departments.services import is_audited

    matched = (depa or {}).get(getattr(employee, "depa_id", 0) or 0) or {}
    state = (getattr(employee, "state", "") or "").strip()
    audited = is_audited(employee)
    reason = bindable_state_reason(state, audited)
    return {
        "id": employee.pk,
        "number": (employee.number or "").strip(),
        "name": (employee.name or "").strip(),
        "depaId": getattr(employee, "depa_id", 0) or 0,
        "depaName": matched.get("name", ""),
        "state": state,
        "audited": audited,
        "bindable": not reason,
        "bindBlockReason": reason,
    }


def employee_map(employee_ids) -> dict[int, dict]:
    """批量取员工回显（列表用，避免 N+1）。"""
    ids = [int(item) for item in employee_ids if item]
    if not ids:
        return {}
    from apps.employees.models import Employee
    from apps.employees.services import depa_map  # 局部导入：employees 依赖 departments，不宜模块级互引

    employees = list(Employee.objects.filter(pk__in=ids))
    depa = depa_map([item.depa_id for item in employees])
    return {item.pk: employee_summary(item, depa) for item in employees}


def user_payload(user: User) -> dict:
    """单个用户的接口载荷：员工绑定信息一并带上（编辑抽屉回显用）。"""
    data = user.to_payload()
    data["employee"] = employee_map([user.employee_id]).get(user.employee_id) if user.employee_id else None
    return data


def user_payloads(users) -> list[dict]:
    """批量版本：一次查完所有绑定员工，列表页不会因为绑定而多出 N 次查询。"""
    rows = list(users)
    mapping = employee_map([item.employee_id for item in rows])
    payload = []
    for user in rows:
        data = user.to_payload()
        data["employee"] = mapping.get(user.employee_id) if user.employee_id else None
        payload.append(data)
    return payload


def resolve_custom_role(role_id, enterprise_id: str = "") -> Role | None:
    """把前端传的 ``roleId`` 解析成自定义角色（可空）。

    只接受 ``kind='role'``：权限项（kind='permission'）是给「权限」字段用的，
    不能被当成角色绑定到用户身上，否则两个概念又混在一起。

    ``enterprise_id`` 非空时还会校验**角色归属企业**：角色是企业级配置，
    传别家企业的角色 id 会被拒绝（否则等于把别人的岗位挂到自己的用户上）。
    """
    role_id = "" if role_id is None else str(role_id).strip()
    if not role_id:
        return None
    role = Role.objects.filter(pk=role_id, kind=ROLE_KIND_ROLE).first()
    if role is None:
        raise BadRequest("角色不存在，请刷新后重新选择")
    if enterprise_id and (role.enterprise_id or "") != enterprise_id:
        raise BadRequest("该角色不属于当前企业，请刷新后重新选择")
    return role


@transaction.atomic
def register(data: dict, actor: User | None = None) -> User:
    """建号（管理端入口）。

    ``actor`` 是当前操作人，决定企业归属与可分配权限：

    * **企业归属一律取「操作人当前所在企业」**：管理员 = 自己的企业，
      超级管理员 = 当前切换到的企业（``PUT /api/enterprises/bind/`` 之后随之变化）；
      前端传的 ``enterpriseId`` 一律忽略，界面上也没有这个字段；
    * 没绑企业 → 400，提示先绑定 / 切换企业；
    * 只允许分配「管理员 / 普通用户」。

    若带 ``employeeId``（员工绑定），**账号与员工号是两件事**：前端选中员工后只是把员工号
    填进账号输入框作默认值，管理员可以改；只有没填账号时才回退成员工号。
    昵称同样以员工姓名为初始值、之后可再编辑。
    绑定时在服务端校验**员工归属**：员工的企业列必须等于操作人当前企业，
    未归属、或属于别家企业一律拒绝（见 ``assert_employee_in_enterprise``）。

    **口令**：界面路径不传 ``password`` → 服务端生成 8 位随机密码（``generate_password``），
    明文只放在返回对象的 ``initial_password`` 属性上，供创建响应回显一次，**不落库**；
    为兼容既有脚本 / 历史调用，显式传了 ``password`` 时仍按它建号（此时不回显明文）。
    """
    employee = resolve_employee(data.get("employeeId"))

    if employee is not None:
        # 绑定员工只做「默认填充」：账号与员工号解耦，管理员可改。
        # * 填了账号且与员工号不同 → 按正常账号规则（4-20 位、字符集）校验；
        # * 没填 / 与员工号相同 → 用员工号（可能是纯数字或带横线，不套 4-20 规则，兼容老数据）。
        provided = normalize_str(data.get("username"), "账号", required=False, max_length=150)
        employee_no = employee_username(employee)
        username = validate_username(provided) if provided and provided != employee_no else employee_no
        nickname = normalize_str(
            data.get("nickname"), "昵称", required=False, max_length=32
        ) or employee_nickname(employee)
    else:
        # 长度上限交给 validate_username 统一报错（这里的 64 只是防超长字符串进正则的兜底，
        # 真正的 4-20 规则只在一个地方定义，避免出现两套提示文案）
        username = validate_username(normalize_str(data.get("username"), "账号"))
        nickname = normalize_str(data.get("nickname"), "昵称", max_length=32)

    phone = validate_optional_phone(normalize_str(data.get("phone"), "手机号", required=False, max_length=32))
    email = validate_optional_email(normalize_str(data.get("email"), "邮箱", required=False, max_length=254))

    raw_password = str(data.get("password") or "")
    if raw_password:
        # 兼容路径（脚本 / 历史调用方）：仍允许指定口令，但不会回显明文
        validate_password_strength(raw_password)
        confirm = str(data.get("confirmPassword") or "")
        if confirm and confirm != raw_password:
            raise BadRequest("两次输入的密码不一致")
        password, generated_password = raw_password, ""
    else:
        # 界面路径：管理员不再输入密码，服务端生成 8 位随机密码
        password = generate_password()
        generated_password = password

    role = str(data.get("role") or ROLE_USER).strip()
    if role not in ASSIGNABLE_ROLES:
        raise BadRequest("权限只能选择「管理员」或「普通用户」")

    if actor is None:
        # 只有脚本 / 内部直调会走到这里：没有操作人就没有「当前企业」，只能显式给
        enterprise_id = normalize_str(data.get("enterpriseId"), "所属企业", max_length=64)
        _require_enterprise(enterprise_id)
    else:
        # 管理员与超级管理员同一套规则：落到操作人**当前所在企业**。
        # 超管想给别人家企业建号，就先在企业页切换过去再建（切完 enterprise_id 已更新）。
        enterprise_id = (actor.enterprise_id or "").strip()
        if not enterprise_id:
            raise BadRequest("当前账号未绑定企业，无法新增用户；请先绑定或切换到目标企业")
        _ensure_enterprise(enterprise_id, actor.nickname)

    if employee is not None:
        # 绑定员工的两道校验必须在企业确定之后做：
        # ① 归属（员工部门所属企业 == 当前企业）——员工主数据全局可见，不能只靠前端过滤；
        # ② 占用（一个员工只能绑一个账号）。
        # 顺序刻意先归属后占用：跨企业探测时不应先暴露「这个员工已被谁绑了」。
        assert_employee_in_enterprise(employee, enterprise_id)
        assert_employee_bindable(employee, None)

    # 唯一性：本企业内大小写敏感（与改名 / 员工绑定走同一个函数，口径只有一份）；
    # 超管账号名额外做全局独占校验
    assert_username_available(username, None, enterprise_id, role)

    # 「角色」与「权限」互不影响：角色可以留空，建号时也可以直接选一个自定义角色
    custom_role = resolve_custom_role(data.get("roleId"), enterprise_id)

    # 「个人文件」目录先行：先落磁盘，成功后再写用户档案。
    # 失败会抛 500，外层事务回滚（已建的 scope/锚点记录一并撤销），不会出现「有账号没目录」。
    user_id = gen_id()
    probe = User(id=user_id, username=username, nickname=nickname, enterprise_id=enterprise_id)
    _ensure_personal_folder(probe)

    try:
        user = User.objects.create_user(
            id=user_id,
            username=username,
            password=password,
            nickname=nickname,
            enterprise_id=enterprise_id,
            phone=phone,
            email=email,
            role=role,
            custom_role=custom_role,
            # 绑定员工时落内码；未绑定就是 NULL（前端「员工绑定」为空）
            employee_id=employee.pk if employee is not None else None,
            # 走「界面路径」= 服务端生成随机密码 → 首次登录必须先改密；
            # 显式传 password 的兼容路径（脚本）不强制，避免测试账号被拦。
            must_change_password=not bool(raw_password),
            is_staff=False,
            is_superuser=False,
        )
    except IntegrityError as exc:
        # 并发下两个请求可能同时通过上面的存在性检查，这里兜住数据库唯一约束
        raise BadRequest(f"账号「{username}」已存在，请换一个") from exc
    # 仅供「创建用户」响应回显一次；属性挂在实例上，不写库、不进日志
    user.initial_password = generated_password
    return user


def _ensure_personal_folder(user) -> None:
    """建号前预建「个人文件」根目录（失败即中断建号）。

    注意：磁盘目录先于用户入库创建，目录失败时抛 500，用户档案不会写入；
    脚本里可以把本函数替换成 no-op 来跳过磁盘准备（见 check_enterprise_isolation）。
    """
    enterprise_id = (getattr(user, "enterprise_id", "") or "").strip()
    if not enterprise_id:
        return
    try:
        from apps.filestore import scopes as file_scopes

        file_scopes.ensure_personal_root_for(user, enterprise_id)
    except Exception as exc:  # noqa: BLE001 - 统一转成可读的 500
        logger.warning(
            "个人文件目录创建失败，已停止建号：%s（%s）",
            getattr(user, "username", ""), exc, exc_info=True,
        )
        raise ServerException(
            "个人文件目录创建失败，账号未创建，请检查文件存储后重试", code=500
        ) from exc


# ---------------------------------------------------------------------------
# 编辑用户（管理端「编辑」抽屉）
# ---------------------------------------------------------------------------
def can_edit_user(actor: User, target: User) -> bool:
    """能否在用户管理里编辑这个人（列表用它决定「编辑」按钮是否可点）。

    超管谁都能编；管理员只能编本企业、且不是超管的账号。
    """
    if actor.role == ROLE_SUPER:
        return True
    if target.role == ROLE_SUPER:
        return False
    return (target.enterprise_id or "") == (actor.enterprise_id or "")


def assert_user_security_manager(actor: User) -> None:
    """权限/状态调整只允许 superuser 与 admin 发起；普通用户一律 403。"""
    if actor.role not in (ROLE_SUPER, ROLE_ADMIN):
        raise Forbidden("只有超级管理员或管理员可以调整用户权限与账号状态")


def _assert_target_manageable(actor: User, target: User) -> None:
    """统一的目标用户范围校验（fail-closed）。

    * superuser：全部用户；
    * admin：只能操作**本企业**、且角色不是 superuser 的账号；
    * 其它角色：403。
    """
    assert_user_security_manager(actor)
    if actor.role == ROLE_SUPER:
        return
    enterprise = (actor.enterprise_id or "").strip()
    if not enterprise:
        raise Forbidden("当前管理员未绑定企业，不能操作其它用户")
    if target.role == ROLE_SUPER:
        raise Forbidden("管理员不能操作超级管理员账号")
    if (target.enterprise_id or "").strip() != enterprise:
        raise Forbidden("管理员只能管理本企业用户，已拒绝跨企业操作")


def assert_role_change(actor: User, target: User, role: str) -> None:
    """调整登录权限前的完整校验（角色 / 状态共用）。"""
    if role not in VALID_ROLES:
        raise BadRequest("权限不合法")
    _assert_target_manageable(actor, target)
    if target.id == actor.id:
        raise BadRequest("不能修改自己的权限")
    if actor.role != ROLE_SUPER and role not in ASSIGNABLE_ROLES:
        raise Forbidden("管理员只能授予「管理员」或「普通用户」")
    if target.role == ROLE_SUPER and role != ROLE_SUPER:
        if _active_super_count() <= 1:
            raise BadRequest("至少需要保留一个超级管理员")


def assert_status_change(actor: User, target: User, is_active: bool) -> None:
    """启用 / 禁用账号前的完整校验。"""
    _assert_target_manageable(actor, target)
    if target.id == actor.id:
        raise BadRequest(f"不能{'禁用' if not is_active else '启用'}自己的账号")
    if not is_active and target.role == ROLE_SUPER:
        if _active_super_count() <= 1:
            raise BadRequest("至少需要保留一个启用状态的超级管理员")


def _active_super_count() -> int:
    return User.objects.filter(role=ROLE_SUPER, is_active=True).count()


@transaction.atomic
def update_user(actor: User, target: User, data: dict) -> User:
    """编辑用户：**昵称 / 权限 / 角色 / 在职状态**。

    两条硬规则（前后端同时校验，这里是不被界面绕过的兜底）：

    * **账号创建后不可修改**：``username`` 传了与原值不同的值 → 400（账号与员工号已解耦，
      改名需求请新建账号）；
    * **员工绑定可修改、可解绑**：``employeeId`` 传新值 = 换绑（校验归属 + 占用），
      传空 / 0 = 解绑；与原值相同视为幂等。解绑只清 ``employee_id``，不动账号与昵称。

    昵称始终可改（绑定员工的昵称只是**初始**取员工姓名，之后允许调整）。
    """
    if not can_edit_user(actor, target):
        raise Forbidden("没有编辑该用户的权限")

    update_fields: list[str] = []

    # ---- 账号：不可修改（允许原值回传，保持幂等） ----
    if "username" in data:
        incoming_username = normalize_str(
            data.get("username"), "账号", required=False, max_length=150
        )
        if incoming_username and incoming_username != (target.username or ""):
            raise BadRequest("账号创建后不可修改；如需变更请新建账号")

    # ---- 员工绑定：可换绑 / 可解绑（同一员工仍只能绑一个账号） ----
    if "employeeId" in data:
        incoming_employee = _norm_employee_id(data.get("employeeId"))
        current_employee = target.employee_id or None
        if incoming_employee != current_employee:
            if incoming_employee is None:
                # 解绑：只清关系，账号 / 昵称保持不变
                target.employee_id = None
            else:
                employee = resolve_employee(incoming_employee)
                target_enterprise = (target.enterprise_id or "").strip()
                # 先归属后占用：跨企业探测时不应先暴露「这个员工已被谁绑了」
                assert_employee_in_enterprise(employee, target_enterprise)
                assert_employee_bindable(employee, target)
                target.employee_id = employee.pk
            update_fields.append("employee_id")

    # ---- 昵称：始终可改 ----
    if "nickname" in data:
        new_nickname = normalize_str(data.get("nickname"), "昵称", max_length=32)
        if new_nickname != (target.nickname or ""):
            target.nickname = new_nickname
            update_fields.append("nickname")

    # ---- 权限 ----
    raw_role = data.get("permission", data.get("role"))
    if raw_role not in (None, ""):
        role = str(raw_role).strip()
        if role != target.role:
            assert_role_change(actor, target, role)
            target.role = role
            # 超管同步 Django 标记，便于 django-admin 兜底运维
            target.is_superuser = role == ROLE_SUPER
            target.is_staff = role == ROLE_SUPER or target.is_staff
            update_fields += ["role", "is_superuser", "is_staff"]

    # ---- 角色（自定义岗位，可空） ----
    if "roleId" in data:
        target.custom_role = resolve_custom_role(data.get("roleId"), (actor.enterprise_id or "").strip())
        update_fields.append("custom_role")

    # ---- 状态（正常 / 禁用） ----
    # 列表操作列的「禁用 / 启用」走 /status/ 接口；这里保留同样的能力，
    # 便于脚本与历史调用方，取值只认 active / disabled。
    raw_status = data.get("workStatus")
    if raw_status not in (None, ""):
        status = str(raw_status).strip()
        if status not in WORK_STATUS_LABELS:
            raise BadRequest("状态不合法（只能是「正常」或「禁用」）")
        if status != target.work_status:
            is_active = status not in WORK_STATUS_BLOCKED
            assert_status_change(actor, target, is_active)
            # 从「禁用」恢复成「正常」时，绑定的员工必须仍满足审核通过 + 在职，
            # 否则「离职 / 反审核联动禁用」会被一次手工启用绕过
            if is_active:
                assert_bound_employee_usable(target)
            target.work_status = status
            # is_active 由状态派生：禁用即停用，正常即可登录
            target.is_active = is_active
            update_fields += ["work_status", "is_active"]

    if update_fields:
        update_fields.append("updated_at")
        target.save(update_fields=update_fields)
    return target


# ---------------------------------------------------------------------------
# 删除（硬删除）
# ---------------------------------------------------------------------------
def revoke_user_sessions(user) -> int:
    """吊销某账号**全部未退出**的会话，并把登录日志收尾为「账号注销」。

    会话按 sid 存在缓存里，没有 user → sid 的反向索引，所以先用登录日志
    （``logout_at IS NULL``）拿到该账号当前所有 sid 逐个销毁；同一批日志行回填
    ``logout_at`` 与 ``logout_type='deleted'``，避免账号删掉后日志里仍显示「在线」。
    返回被吊销的会话数（= 收尾的日志行数）。
    """
    from apps.accounts import tokens
    from apps.system.models import LOGOUT_TYPE_DELETED, LoginLog

    rows = LoginLog.objects.filter(user_id=user.pk, logout_at__isnull=True)
    sids = list(rows.values_list("session_id", flat=True))
    for sid in sids:
        tokens.revoke_session(sid)
    if sids:
        now = timezone.now()
        rows.update(logout_at=now, logout_type=LOGOUT_TYPE_DELETED, updated_at=now)
    return len(sids)


def _delete_user_row(target: User) -> None:
    """只负责删行：原生 SQL 删 ``T_ACCOUNT_USER``。

    不用 ORM ``delete()``：Django 的删除会先级联收集 ``django_admin_log``
    与两张 M2M 中间表的关联行，而按「清理空表」的要求这些框架空表已从库里删除，
    ORM 会报 42S02「对象名无效」。
    """
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM T_ACCOUNT_USER WHERE id = %s", [target.pk])


def delete_user(actor: User | None, target: User) -> None:
    """硬删除：把 ``T_ACCOUNT_USER`` 里这条记录彻底删掉（不是禁用、不是软删）。

    **删除前先吊销该账号的全部会话**（``revoke_user_sessions``）：否则已签发的
    access token 在剩余有效期内仍能通过鉴权，出现「账号已删、人还在线」的窗口。

    **同时清理个人文件**（``filestore.scopes.purge_personal_root``）：删掉该用户在
    企业目录下的 ``u-<密文>`` 根目录与 ``T_FILE_PERSONAL`` 锚点。这一步**失败只记日志**，
    不影响删号（文件被占用时不能把人留在系统里；重建账号会生成新目录）。

    **不存在的账号**在视图层已 404；这里只处理「能不能删」的业务规则：

    * 不能删自己（避免把自己锁在系统外）；
    * 不能删掉最后一个可用的超级管理员；
    * ``can_edit_user`` 之外的人（跨企业 / 管理员的超管目标）不能删。

    ``actor=None`` 是**内部联动调用**（如删除员工时连带删账号）：没有操作人就没有
    「删自己」的问题，也不做 can_edit_user 判定，但「最后一个超管」的保护仍然生效。

    ``T_USER_REF``（创建人 / 审核人桥接表）里的历史记录**保留**：
    部门、员工上的「创建人」是审计信息，不因为账号被删就变成空白。
    """
    if actor is not None:
        if not can_edit_user(actor, target):
            raise Forbidden("没有删除该用户的权限")
        if target.pk == actor.pk:
            raise BadRequest("不能删除自己的账号")
    if target.role == ROLE_SUPER and _active_super_count() <= 1:
        raise BadRequest("至少需要保留一个可用的超级管理员")

    revoke_user_sessions(target)
    # 个人文件：先删目录、再删锚点。**失败只记日志，不阻断删号** ——
    # 与「建号必须先建出目录」相反：删号是清理动作，文件被占用不该把人留在系统里。
    try:
        from apps.filestore import scopes as file_scopes  # 局部导入：accounts 是底层 app

        purged = file_scopes.purge_personal_root(target)
        if purged["path"] and not purged["removed"]:
            logger.warning(
                "个人文件目录未能删除（账号仍会删除）：%s user=%s",
                purged["path"], target.username,
            )
    except Exception:  # noqa: BLE001 - 清理失败不影响删号
        logger.exception("清理个人文件失败（账号仍会删除）：%s", target.username)

    _delete_user_row(target)


# ---------------------------------------------------------------------------
# 登录
# ---------------------------------------------------------------------------
def _fail_key(username: str, ip: str, enterprise_id: str = "") -> str:
    # 企业必须进 key：账号已改为企业内唯一，A 企业的人被撞库不该连累 B 企业的同名账号
    return FAIL_KEY.format(
        scope="login", key=f"{enterprise_id or ''}|{username}|{ip}"
    )


def assert_not_locked(username: str, ip: str, enterprise_id: str = "") -> None:
    failures = cache.get(_fail_key(username, ip, enterprise_id), 0)
    if failures >= settings.LOGIN_MAX_FAILURES:
        raise TooManyRequests("登录失败次数过多，请 10 分钟后再试")


def mark_login_failure(username: str, ip: str, enterprise_id: str = "") -> None:
    key = _fail_key(username, ip, enterprise_id)
    # 用 add + incr 保证首次写入就带过期时间，避免计数器永不过期
    cache.add(key, 0, timeout=settings.LOGIN_FAILURE_WINDOW)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=settings.LOGIN_FAILURE_WINDOW)


def clear_login_failure(username: str, ip: str, enterprise_id: str = "") -> None:
    cache.delete(_fail_key(username, ip, enterprise_id))


def resolve_login_enterprise(value) -> str:
    """把登录页填的企业（编号或名称）解析成企业编号；空串表示「未选择」。

    * 先按**编号**精确匹配（登录页下拉选中后传的就是编号）；
    * 再按**名称**忽略大小写匹配：名称不唯一时必须让用户回下拉里选，不能猜；
    * 找不到 -> 400，提示重新选择（不暴露「这家企业不存在」之外的任何信息）。
    """
    text = "" if value is None else str(value).strip()
    if not text:
        return ""
    from apps.enterprises.models import Enterprise

    code = Enterprise.objects.filter(code=text).values_list("code", flat=True).first()
    if code:
        return code
    matches = list(
        Enterprise.objects.filter(name__iexact=text).values_list("code", flat=True)[:2]
    )
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise BadRequest("存在多家同名企业，请从下拉列表中选择具体企业")
    raise BadRequest("企业不存在，请从下拉列表中选择")


def _enterprise_mismatch_hint(username: str, password: str, enterprise_id: str) -> str:
    """账号密码正确、但不属于所选企业时，给出可操作的提示。

    账号已改为企业内唯一，选了别家企业就只能得到「账号或密码错误」，用户会误以为
    账号坏了。这里只在**密码确实匹配另一家企业的同名账号**时才返回提示：

    * 密码不对时仍走通用的「账号或密码错误」，与原来一致；
    * 普通账号只说「不属于所选企业」，不指出具体企业（不把归属暴露给只拿到账号的人）；
    * **超管例外**：超管本来就是平台级账号，直接告诉它「属于哪家企业」最省事，
      且必须同时密码正确才会走到这里，泄露面可忽略。
    """
    if not enterprise_id:
        return ""
    candidates = (
        User.objects.filter(username=username)
        .exclude(enterprise_id=enterprise_id)
        .only("id", "password", "enterprise_id", "role")[:5]
    )
    for candidate in candidates:
        if not candidate.check_password(password):
            continue
        if candidate.role == ROLE_SUPER:
            from apps.enterprises.models import Enterprise

            name = (
                Enterprise.objects.filter(code=candidate.enterprise_id)
                .values_list("name", flat=True)
                .first()
                or ""
            )
            label = (
                f"{name}（{candidate.enterprise_id}）" if name else candidate.enterprise_id
            )
            return f"该账号属于企业「{label}」，请重新选择后再登录"
        return "该账号不属于所选企业，请重新选择企业后再登录"
    return ""


def login(username: str, password: str, ip: str = "", enterprise: str = "") -> User:
    """账号密码登录。

    ``enterprise`` 是登录页选择的企业（编号或名称）。账号已改为**企业内唯一**，
    所以企业是消歧的必要信息：

    * 企业是**必填**：没传就直接 400，不存在「账号全库唯一就放行」的兜底；
    * 传了企业只在该企业内校验账号密码，绝不跨企业猜账号。
    """
    username = normalize_str(username, "账号", max_length=32)
    password = str(password or "")
    if not password:
        raise BadRequest("密码不能为空")

    enterprise_id = resolve_login_enterprise(enterprise)
    if not enterprise_id:
        raise BadRequest("请先选择所属企业再登录")

    assert_not_locked(username, ip, enterprise_id)

    user = authenticate(
        username=username, password=password, enterprise_id=enterprise_id
    )
    if user is None:
        mark_login_failure(username, ip, enterprise_id)
        hint = _enterprise_mismatch_hint(username, password, enterprise_id)
        raise BadRequest(hint or "账号或密码错误")
    if not user.is_active:
        raise BadRequest("账号已停用（离职），请联系管理员")

    # 登录次数用 F 表达式自增，避免并发登录互相覆盖；
    # 只有走到这里（账号密码校验通过）才 +1，刷新令牌 / 验证码 / 失败重试都不算。
    User.objects.filter(pk=user.pk).update(
        last_login=timezone.now(),
        last_login_ip=ip or None,
        login_count=F("login_count") + 1,
    )
    user.refresh_from_db(fields=["last_login", "last_login_ip", "login_count"])
    clear_login_failure(username, ip, enterprise_id)
    return user


def get_active_user(user_id: str) -> User:
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist as exc:
        raise Unauthorized("用户不存在或已被删除") from exc
    if not user.is_active:
        raise Unauthorized("账号已停用（离职）")
    return user


# ---------------------------------------------------------------------------
# 资料与口令
# ---------------------------------------------------------------------------
def update_profile(user: User, data: dict) -> User:
    user.nickname = normalize_str(data.get("nickname", user.nickname), "昵称", max_length=32)
    user.phone = validate_optional_phone(normalize_str(data.get("phone"), "手机号", required=False, max_length=32))
    user.email = validate_optional_email(normalize_str(data.get("email"), "邮箱", required=False, max_length=254))
    if "enterpriseId" in data:
        incoming = normalize_str(data.get("enterpriseId"), "企业ID", required=False, max_length=64)
        if incoming and incoming != (user.enterprise_id or ""):
            # 企业归属是账号的硬属性：只在建号时按操作人所在企业确定，
            # 之后只能由超管在企业页「切换企业」改变自己的当前企业，不能靠改资料换归属。
            raise BadRequest("企业归属在创建账号时确定，不能自行修改")
    user.save(update_fields=["nickname", "phone", "email", "enterprise_id", "updated_at"])
    return user


def change_initial_password(user: User, new_password: str, confirm: str) -> None:
    """首次登录「设置新密码」：**不校验原密码**。

    只在 ``must_change_password`` 为真时可用（建号 / 管理员重置后，
    初始密码由服务端随机生成并只在创建响应里展示一次，用户自己并不一定记得）；
    标记为假时说明账号已正常使用，改密必须走 ``change_password``（要验原密码），
    避免拿到会话的人绕过原密码直接改口令。

    仍然会拦「新密码 = 当前初始密码」：哈希在库里，不需要用户再输一遍原密码。
    """
    if not getattr(user, "must_change_password", False):
        raise BadRequest("当前账号无需设置初始密码；如需修改密码，请到个人中心并输入原密码")
    new_password = str(new_password or "")
    validate_password_strength(new_password)
    if new_password != confirm:
        raise BadRequest("两次输入的新密码不一致")
    if user.check_password(new_password):
        raise BadRequest("新密码不能与初始密码相同")
    user.set_password(new_password)
    user.must_change_password = False
    user.save(update_fields=["password", "must_change_password", "updated_at"])


def change_password(user: User, old_password: str, new_password: str, confirm: str) -> None:
    if not user.check_password(str(old_password or "")):
        raise BadRequest("原密码不正确")
    validate_password_strength(str(new_password or ""))
    if new_password != confirm:
        raise BadRequest("两次输入的新密码不一致")
    if new_password == old_password:
        raise BadRequest("新密码不能与原密码相同")
    user.set_password(new_password)
    # 改密成功即视为「首次登录已完成」，解除强制改密
    user.must_change_password = False
    user.save(update_fields=["password", "must_change_password", "updated_at"])
