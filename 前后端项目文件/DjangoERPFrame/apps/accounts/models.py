"""用户模型。

**权限（permission）与角色（role）是两件事**：

* 权限：超级管理员 / 管理员 / 普通用户，存在 ``User.role`` 这个枚举列里，
  决定「能不能进系统管理」。所有鉴权（can_manage、菜单角色门控、路由 meta.roles）
  都只看它，因此这部分**保持原样**，接口与既有逻辑零改动。
* 角色：业务自定义的岗位/身份（如「财务主管」「库管员」），存在 ``Role`` 表里
  （``kind='role'``），通过 ``User.custom_role`` 绑定，可空，**不参与鉴权**。

``Role`` 表同时承载「权限项」和「角色」两类数据（``kind`` 区分），
这样权限下拉与角色下拉**共用同一数据来源**：权限项由数据迁移内置、不可增删，
角色由「角色管理」页面自由新增。
"""
from __future__ import annotations

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

from apps.common.models import gen_id

ROLE_SUPER = "superuser"
ROLE_ADMIN = "admin"
ROLE_USER = "user"

ROLE_CHOICES = (
    (ROLE_SUPER, "超级管理员"),
    (ROLE_ADMIN, "管理员"),
    (ROLE_USER, "普通用户"),
)

ROLE_LABELS = dict(ROLE_CHOICES)
MANAGE_ROLES = (ROLE_SUPER, ROLE_ADMIN)


def enterprise_name_of(enterprise_id: str) -> str:
    """企业编号 → 企业名称（侧边栏顶部展示用）。

    * 数据来源单一：``apps.enterprises.names`` 的缓存映射（60 秒），不在这里自己查库，
      避免用户列表这类「一行一次 payload」的场景变成 N+1；
    * 取不到（未绑企业 / 企业已删 / 缓存层异常）一律返回空串，由前端决定兜底文案，
      绝不让「显示一个名字」这种展示性需求影响登录、列表等主流程。
    """
    code = (enterprise_id or "").strip()
    if not code:
        return ""
    try:
        from apps.enterprises.names import name_of

        return name_of(code)
    except Exception:  # noqa: BLE001 - 展示字段取不到不影响业务
        return ""


# 「状态」：在职 / 离职 / 休假，取代原来的「启用 / 禁用」两态。
# 状态只有两档：正常 / 禁用（第 73 轮收敛）。
# is_active 仍是 Django 的登录闸门，由本字段派生（禁用 → 不可登录、已有令牌也失效），
# 这样既有鉴权链路（authenticate / get_active_user / 中间件）完全不用改。
# 历史数据：resigned / leave 在迁移 0011 里统一折算为 disabled。
WORK_STATUS_ACTIVE = "active"
WORK_STATUS_DISABLED = "disabled"
WORK_STATUS_CHOICES = (
    (WORK_STATUS_ACTIVE, "正常"),
    (WORK_STATUS_DISABLED, "禁用"),
)
WORK_STATUS_LABELS = dict(WORK_STATUS_CHOICES)
# 这些状态下账号不可登录（目前只有「禁用」）
WORK_STATUS_BLOCKED = (WORK_STATUS_DISABLED,)


ROLE_KIND_PERMISSION = "permission"
ROLE_KIND_ROLE = "role"
ROLE_KIND_CHOICES = (
    (ROLE_KIND_PERMISSION, "权限项"),
    (ROLE_KIND_ROLE, "角色"),
)


# 「操作权限」：这个角色在管理菜单里能做什么（增 / 删 / 改 / 审核 / 反审核）。
# 界面上叫「操作权限」。**只对普通用户生效**——管理员/超管默认拥有全部权限，不看这些位。
# 存逗号分隔的短码（如 "add,delete,edit,audit"），读取时按固定顺序归一化。
ACTION_ADD = "add"
ACTION_DELETE = "delete"
ACTION_EDIT = "edit"
# 审核 / 反审核：部门、员工列表的「审核」「批量审核」「反审核」「批量反审核」按它们放行
ACTION_AUDIT = "audit"
ACTION_UNAUDIT = "unaudit"
ACTION_CHOICES = (
    (ACTION_ADD, "增"),
    (ACTION_DELETE, "删"),
    (ACTION_EDIT, "改"),
    (ACTION_AUDIT, "审"),
    (ACTION_UNAUDIT, "反审"),
)
ACTION_LABELS = dict(ACTION_CHOICES)
ALL_ACTIONS = (ACTION_ADD, ACTION_DELETE, ACTION_EDIT, ACTION_AUDIT, ACTION_UNAUDIT)
# 新建角色的默认权限：仍是「增删改」三项——审核 / 反审核涉及单据状态流转，
# 不给默认值，需要时在「配置操作权限」里显式勾选（老角色也不会因为这个改动被放权）。
DEFAULT_ACTIONS = "add,delete,edit"


def _local_text(value) -> str:
    """datetime → 本地时区字符串（``YYYY-MM-DD HH:mm:ss``），空值返回空串。

    ``USE_TZ=True`` 时库/内存里的值是 UTC，直接 ``strftime`` 会输出 UTC 墙钟
    （比北京时间早 8 小时）；前端把这个串原样回填再提交，就会来回漂移。
    """
    if not value:
        return ""
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.strftime("%Y-%m-%d %H:%M:%S")


class Role(models.Model):
    """角色表：**权限项 + 自定义角色共用一张表**，用 ``kind`` 区分。

    * ``kind='permission'``：内置的三条权限项，``code`` 与 ``User.role`` 枚举值一一对应，
      由数据迁移写入（``builtin=True``），接口层禁止增删改。
    * ``kind='role'``：业务自定义角色，可在「角色管理」页面新增/修改/删除。

    这样「权限下拉」和「角色下拉」读的是同一个数据源，不会出现两套口径。
    """

    id = models.CharField("主键", max_length=32, primary_key=True, default=gen_id, editable=False)
    name = models.CharField("名称", max_length=32)
    code = models.CharField("编码", max_length=40)
    # 企业归属：角色是**企业级**配置，每个企业的角色相互独立（切企业后列表随之变化）。
    # 权限项（kind=permission）是全局内置数据，这里留空串，列表里对所有企业都可见。
    enterprise_id = models.CharField(
        "企业编号", max_length=64, blank=True, default="", db_index=True, db_column="ENTERPRISE_ID"
    )
    kind = models.CharField(
        "类型", max_length=16, choices=ROLE_KIND_CHOICES, default=ROLE_KIND_ROLE, db_index=True
    )
    sort = models.IntegerField("排序", default=0)
    description = models.CharField("说明", max_length=255, blank=True, default="")
    # 内置数据（权限项）不允许在界面上删除，避免权限下拉被清空
    builtin = models.BooleanField("内置", default=False)
    # 「可见菜单项」的作用范围：
    #   all    = 不限制（默认，老数据保持原行为）
    #   custom = 只显示 T_ROLE_MENU 里绑定的菜单项
    # 为什么需要这个开关而不是「0 条绑定就当不限制」？见 apps/menus/role_menu.py 顶部说明：
    # 绑定的菜单被删光后若回退成「不限制」，等于删几个菜单就把权限放开了（fail-open）。
    menu_scope = models.CharField(
        "可见菜单范围",
        max_length=16,
        choices=(("all", "不限制"), ("custom", "指定菜单项")),
        default="all",
        db_column="MENU_SCOPE",
    )
    # 「操作权限」：增 / 删 / 改（逗号分隔短码）。只对普通用户生效，
    # 管理员与超管不受限（见 apps/accounts/permissions.py::has_action）。
    actions = models.CharField(
        "操作权限",
        max_length=64,
        blank=True,
        default=DEFAULT_ACTIONS,
        db_column="ACTIONS",
    )
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)
    class Meta:
        db_table = "T_ACCOUNT_ROLE"
        verbose_name = "角色"
        verbose_name_plural = "角色"
        ordering = ["kind", "sort", "created_at"]
        indexes = [models.Index(fields=["kind", "sort"], name="IDX_ROLE_KIND_SORT")]
        constraints = [
            # 编码在**企业内**唯一：不同企业可以各有一个 finance，互不干扰
            models.UniqueConstraint(fields=["enterprise_id", "code"], name="UQ_ROLE_ENT_CODE"),
        ]
        managed = False

    def __str__(self) -> str:
        return f"{self.name}({self.kind})"

    @property
    def action_list(self) -> list[str]:
        """归一化后的权限位（固定顺序 add→delete→edit，过滤非法值）。

        库里存的是逗号分隔文本，允许历史数据为空（空 = 一个权限都没有，fail-closed）。
        """
        raw = (self.actions or "").replace("，", ",")
        items = {item.strip().lower() for item in raw.split(",") if item.strip()}
        return [action for action in ALL_ACTIONS if action in items]

    def has_action(self, action: str) -> bool:
        return action in self.action_list

    def to_payload(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "code": self.code,
            "kind": self.kind,
            "kindLabel": dict(ROLE_KIND_CHOICES).get(self.kind, self.kind),
            "sort": self.sort,
            "description": self.description or "",
            "builtin": self.builtin,
            # 企业归属：权限项为空串（全局），自定义角色存企业编号
            "enterpriseId": self.enterprise_id or "",
            # 可见菜单范围：all=不限制，custom=按 T_ROLE_MENU 过滤（只对普通用户生效）
            "menuScope": self.menu_scope,
            # 操作权限（增 / 删 / 改）：数组 + 中文标签，界面直接回显
            "actions": self.action_list,
            "actionsLabel": "、".join(ACTION_LABELS[a] for a in self.action_list) or "无",
            # USE_TZ=True 下读回来是 UTC，直接 strftime 会比北京时间早 8 小时
            "createdAt": _local_text(self.created_at),
        }


class User(AbstractUser):
    id = models.CharField("主键", max_length=32, primary_key=True, default=gen_id, editable=False)

    # 唯一性口径：**企业内唯一**，即 (username, enterprise_id) 联合唯一，不再是全库唯一。
    # 覆盖 AbstractUser 的 unique=True：账号是否重复由「同企业」决定，不同企业可以重名。
    # 登录必须带企业（见 accounts.backends.EnterpriseModelBackend），否则无法消歧。
    username = models.CharField("账号", max_length=150, unique=False)

    nickname = models.CharField("昵称", max_length=32, blank=True, default="")
    enterprise_id = models.CharField("企业ID", max_length=64, blank=True, default="", db_index=True)
    phone = models.CharField("手机号", max_length=32, blank=True, default="")
    # 「权限」：决定能不能进系统管理，鉴权只看这个字段（原 role，字段名保留以兼容接口/迁移）
    role = models.CharField("权限", max_length=16, choices=ROLE_CHOICES, default=ROLE_USER, db_index=True)
    # 「角色」：业务岗位/身份，可空，不参与鉴权；选项来自「角色管理」里自定义的 kind='role'
    custom_role = models.ForeignKey(
        Role,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="users",
        db_column="CUSTOM_ROLE_ID",
        verbose_name="角色",
    )

    # 「员工绑定」：存 dbo.employee 的内码（可空）。绑定期间账号 / 昵称由员工记录带出，
    # 只读且以服务端为准；解绑后两列恢复可编辑。
    # 注意**不能加 unique**：SQL Server 的单列唯一索引只允许一个 NULL，
    # 未绑定的用户会互相冲突；「一个员工只能绑一个账号」由 services.bind_employee 在事务内校验。
    employee_id = models.BigIntegerField("绑定员工", null=True, blank=True, db_index=True)

    last_login_ip = models.GenericIPAddressField("最后登录IP", null=True, blank=True)
    # 「登录次数」：登录成功后 +1（见 services.login）。建号时恒为 0，
    # 刷新令牌 / 仅校验验证码都不加，只有「账号密码校验通过」这一次才算。
    login_count = models.BigIntegerField("登录次数", default=0)
    # 「首次登录须改密」：建号时由服务端生成随机密码 → 置 True；
    # 用户在改密页改成功后清零。为 True 期间，中间件只放行「改密 / 看自己资料 / 登出」，
    # 其余接口一律 403（前端会跳改密页），保证「不改密就用不了系统」。
    must_change_password = models.BooleanField("首次登录须改密", default=False)
    # 「状态」：正常 / 禁用。列表状态列展示它，列表操作列的「禁用 / 启用」改的就是它，
    # is_active 由它派生（见 WORK_STATUS_BLOCKED），保证两边口径一致。
    work_status = models.CharField(
        "在职状态",
        max_length=16,
        choices=WORK_STATUS_CHOICES,
        default=WORK_STATUS_ACTIVE,
        db_index=True,
    )
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        db_table = "T_ACCOUNT_USER"
        verbose_name = "用户"
        verbose_name_plural = "用户"
        indexes = [
            models.Index(fields=["enterprise_id", "role"], name="IDX_USER_ENT_ROLE"),
        ]
        constraints = [
            # 账号只在**本企业内**唯一：不同企业可以存在同名账号，互不影响
            models.UniqueConstraint(
                fields=["username", "enterprise_id"],
                name="UQ_USER_ENTERPRISE_USERNAME",
            ),
        ]
        managed = False

    REQUIRED_FIELDS = ["nickname"]

    def __str__(self) -> str:
        return f"{self.username}({self.nickname or '-'})"

    # -- 展示层 ------------------------------------------------------------
    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role)

    @property
    def is_super_role(self) -> bool:
        return self.role == ROLE_SUPER

    @property
    def can_manage(self) -> bool:
        """能否进入菜单/顶栏/用户管理页。"""
        return self.role in MANAGE_ROLES

    @property
    def display_name(self) -> str:
        return self.nickname or self.username

    @property
    def work_status_label(self) -> str:
        return WORK_STATUS_LABELS.get(self.work_status, self.work_status)

    @property
    def login_allowed(self) -> bool:
        """状态是否允许登录（禁用即停用）。"""
        return self.work_status not in WORK_STATUS_BLOCKED

    def to_payload(self) -> dict:
        """接口输出统一驼峰，直接喂给前端。

        ``or ""``：可空列读回来是 None，这里统一兜成空串，
        前端就不用到处判 null（换库后依然成立，属于防御性写法）。
        """
        return {
            "id": self.id,
            "username": self.username,
            "nickname": self.nickname or "",
            "displayName": self.display_name,
            "enterpriseId": self.enterprise_id or "",
            # 企业名称：侧边栏顶部直接显示它（超管切企业后随 user 一起刷新）。
            # 走缓存映射，不逐行查库；查不到（未绑企业 / 企业已删）为空串，前端自行兜底
            "enterpriseName": enterprise_name_of(self.enterprise_id or ""),
            "phone": self.phone or "",
            "email": self.email or "",
            # role/roleLabel 是历史字段名，语义上就是「权限」；保留以免破坏既有调用方
            "role": self.role,
            "roleLabel": self.role_label,
            # 显式别名：新代码按「权限」读这两个
            "permission": self.role,
            "permissionLabel": self.role_label,
            # 「角色」= 自定义角色（可空），与权限完全独立
            "roleId": self.custom_role_id or "",
            "roleName": self.custom_role.name if self.custom_role_id else "",
            # 操作权限位（add/delete/edit）：普通用户在管理页的按钮据此启用/禁用；
            # 管理员与超管默认全权限，前端不看这个字段
            "rolePermissions": self.custom_role.action_list if self.custom_role_id else [],
            "rolePermissionsLabel":
                "、".join(ACTION_LABELS[a] for a in self.custom_role.action_list)
                if self.custom_role_id else "",
            "canManage": self.can_manage,
            "isActive": self.is_active,
            # 「状态」：在职 / 离职 / 休假（新口径，列表与编辑抽屉都用这两个字段）
            "workStatus": self.work_status,
            "workStatusLabel": self.work_status_label,
            "lastLogin": _local_text(self.last_login),
            # 登录次数：只在密码登录成功时累加（/api/auth/login/）
            "loginCount": self.login_count or 0,
            # 首次登录是否必须先改密（前端据此强制跳转并拦截导航）
            "mustChangePassword": bool(self.must_change_password),
            # 建档时间：本地时区输出，抽屉里的「创建日期」直接展示它
            "dateJoined": _local_text(self.date_joined),
            # 员工绑定：0 = 未绑定；员工号 / 姓名 / 部门由服务层批量补齐为 employee 对象
            "employeeId": self.employee_id or 0,
            "employeeBound": bool(self.employee_id),
        }
