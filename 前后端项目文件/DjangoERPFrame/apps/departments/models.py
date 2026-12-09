"""部门主数据 → SQL Server 表 ``dbo.department``。

**表结构由 DBA 提供的建表脚本定义，模型只是它的映射**：

* 脚本：``docs/sql/sqlserver/10_department.sql``（唯一来源，DDL 逐字照抄原文件）
* ``Meta.managed = False`` —— Django 既不建表也不改表；
* 字段名/类型/长度/可空性/默认值全部与脚本一一对应，用 ``db_column`` 映射到
  ``Number`` / ``Name`` / ``FKindid`` / ``FBiller`` / ``Fvar1`` … 这些列名；
* 主键 ``id`` 是 ``int`` 且**非自增**（业务上「取号生成」），所以用 ``IntegerField``
  而不是 ``AutoField``，由 ``services._next_id()`` 取号；
* 表里**没有外键约束**（``FKindid`` 只存分类 ID，分类表尚未纳入），不要凭空加 FK；
* 唯一约束在库上靠唯一索引 ``iu_number`` / ``iu_name`` 保证，模型侧用
  ``unique=True`` 表达同样的语义（不会产生 DDL，只是让约束在代码里也可见）。

一致性由 ``scripts/check_department.py`` 逐列核对（SQL 脚本 / 库 / 模型三方比对）。
"""
from __future__ import annotations

from django.db import models
from django.utils import timezone

# 列长度（与建表脚本一一对应；改这里之前先看 docs/sql/sqlserver/10_department.sql）
NUMBER_MAX = 50
NAME_MAX = 50
VAR_MAX = 255
NUM_MAX_DIGITS = 19
NUM_DECIMAL_PLACES = 6
STATE_MAX = 1

# 状态取值：1=正常，d=禁用（原表是 char(1)）
STATE_NORMAL = "1"
STATE_DISABLED = "d"
STATE_CHOICES = (
    (STATE_NORMAL, "正常"),
    (STATE_DISABLED, "禁用"),
)


class UserRef(models.Model):
    """ERP 用户 ↔ 遗留「数字内码」的映射（``T_USER_REF``）。

    部门表 ``FBiller``（创建人）/ ``FCheck``（审核人）在遗留系统里存的是
    ``sys_operator.id``（bigint），而本系统 ``accounts.User`` 的主键是 32 位 hex 字符串，
    **塞不进 bigint**。为了既不改外部表结构、又能真正「按用户名反查用户再落 id」，
    这里给每个用户分配一个稳定、可读的数字内码：

    * 第一次用到某个用户时分配 ``REF_ID = MAX(REF_ID)+1``（加表锁串行化，同 ``_next_id``）；
    * 一个用户一行，``USER_ID`` 唯一，用户名变了会在解析时刷新 ``USERNAME``；
    * 部门表只存 ``REF_ID``，列表/详情展示时再批量反查回用户名。

    注意：这是**桥接表**，不是权限/身份来源；用户身份仍以 ``accounts.User`` 为准。
    """

    ref_id = models.BigIntegerField("数字内码", primary_key=True, db_column="REF_ID")
    user_id = models.CharField("用户主键", max_length=32, unique=True, db_column="USER_ID")
    username = models.CharField("账号", max_length=150, db_column="USERNAME")
    created_at = models.DateTimeField("创建时间", auto_now_add=True, db_column="CREATED_AT")

    class Meta:
        db_table = "T_USER_REF"
        verbose_name = "用户数字内码"
        verbose_name_plural = "用户数字内码"
        managed = False

    def __str__(self) -> str:
        return f"{self.ref_id}->{self.username}"


class Department(models.Model):
    """对应 ``dbo.department``（结构见 docs/sql/sqlserver/10_department.sql）。

    界面口径：``FBiller`` 叫「创建人」、``FBillDate`` 叫「创建日期」、``FCheck`` 叫「审核人」。
    列名沿用原表（外部表不能改），只改展示与录入方式（人来录、id 落库）。
    """

    id = models.IntegerField("内码", primary_key=True, db_column="id")
    # 唯一性口径：**企业内唯一**（库上唯一索引 iu_number / iu_name 已改为
    # (ENTERPRISE_ID, Number) / (ENTERPRISE_ID, Name)），所以这里不再声明 unique=True
    # ——Django 的 unique 只能表达「单列全库唯一」，会把跨企业同号误判成冲突。
    number = models.CharField("编号", max_length=NUMBER_MAX, db_column="Number")
    name = models.CharField("名称", max_length=NAME_MAX, db_column="Name")
    # 企业归属：DBA 建表脚本新增列（原表由外部系统维护，这里只是映射）。
    # 空串表示「未归属任何企业」，对任何企业都不可见（fail-closed，与旧桥表口径一致）。
    enterprise_id = models.CharField(
        "企业编号",
        max_length=64,
        blank=True,
        default="",
        db_index=True,
        db_column="ENTERPRISE_ID",
    )

    kind_id = models.IntegerField("分类ID", null=True, blank=True, default=0, db_column="FKindid")
    biller = models.BigIntegerField("制表人", null=True, blank=True, default=0, db_column="FBiller")
    # 原列默认 getdate()：Django 在 INSERT 时总会带上所有字段，DB 默认值不会被触发，
    # 所以模型侧用 timezone.now 提供同样的「建单即当前时间」效果（库上的默认值保持不变）
    bill_date = models.DateTimeField(
        "制表日期", null=True, blank=True, default=timezone.now, db_column="FBillDate"
    )
    checker = models.BigIntegerField("审核人", null=True, blank=True, default=0, db_column="FCheck")
    check_date = models.DateTimeField("审核日期", null=True, blank=True, db_column="FCheckDate")

    var1 = models.CharField("备用字符1", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar1")
    var2 = models.CharField("备用字符2", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar2")
    var3 = models.CharField("备用字符3", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar3")
    var4 = models.CharField("备用字符4", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar4")
    var5 = models.CharField("备用字符5", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar5")
    var6 = models.CharField("备用字符6", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar6")
    var7 = models.CharField("备用字符7", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar7")
    var8 = models.CharField("备用字符8", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar8")
    var9 = models.CharField("备用字符9", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar9")
    var10 = models.CharField("备用字符10", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar10")
    var11 = models.CharField("备用字符11", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar11")
    var12 = models.CharField("备用字符12", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar12")
    var13 = models.CharField("备用字符13", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar13")
    var14 = models.CharField("备用字符14", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar14")
    var15 = models.CharField("备用字符15", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar15")
    var16 = models.CharField("备用字符16", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar16")
    var17 = models.CharField("备用字符17", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar17")
    var18 = models.CharField("备用字符18", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar18")
    var19 = models.CharField("备用字符19", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar19")
    var20 = models.CharField("备用字符20", max_length=VAR_MAX, null=True, blank=True, db_column="Fvar20")

    num1 = models.DecimalField(
        "备用数值1", max_digits=NUM_MAX_DIGITS, decimal_places=NUM_DECIMAL_PLACES,
        null=True, blank=True, db_column="Fnum1",
    )
    num2 = models.DecimalField(
        "备用数值2", max_digits=NUM_MAX_DIGITS, decimal_places=NUM_DECIMAL_PLACES,
        null=True, blank=True, db_column="Fnum2",
    )
    num3 = models.DecimalField(
        "备用数值3", max_digits=NUM_MAX_DIGITS, decimal_places=NUM_DECIMAL_PLACES,
        null=True, blank=True, db_column="Fnum3",
    )
    num4 = models.DecimalField(
        "备用数值4", max_digits=NUM_MAX_DIGITS, decimal_places=NUM_DECIMAL_PLACES,
        null=True, blank=True, db_column="Fnum4",
    )
    num5 = models.DecimalField(
        "备用数值5", max_digits=NUM_MAX_DIGITS, decimal_places=NUM_DECIMAL_PLACES,
        null=True, blank=True, db_column="Fnum5",
    )

    state = models.CharField(
        "状态", max_length=STATE_MAX, null=True, blank=True, default=STATE_NORMAL,
        choices=STATE_CHOICES, db_column="FState",
    )

    class Meta:
        managed = False  # 表由 SQL 脚本创建，Django 不参与 DDL
        db_table = "department"
        verbose_name = "部门"
        verbose_name_plural = "部门"
        ordering = ["number"]

    def __str__(self) -> str:
        return f"{self.name}({self.number})"

    @property
    def state_label(self) -> str:
        return dict(STATE_CHOICES).get(self.state or "", "")

    def to_payload(self, user_names: dict[int, str] | None = None) -> dict:
        """接口输出（驼峰），与表列一一对应，便于前端/核对脚本对照。

        时间列必须转成本地时区再格式化：``USE_TZ=True`` 时库/内存里的值是 UTC，
        直接 ``strftime`` 会输出 UTC 墙钟（比北京时间少 8 小时）；前端把这个字符串
        原样回传后又会再被当成北京时间解析，一来一回就漂移 8 小时。

        ``user_names``：``{数字内码: 用户名}``（服务层批量查好传进来，避免 N+1）。
        ``biller`` / ``checker`` 仍是**数字内码**（脚本与老调用方在用），
        另外给 ``creator`` / ``auditor`` 两个**用户名**字段供界面展示。
        """
        def fmt(value):
            if not value:
                return ""
            if timezone.is_aware(value):
                value = timezone.localtime(value)
            return value.strftime("%Y-%m-%d %H:%M:%S")

        def text(value):
            return "" if value is None else str(value)

        def decimal(value):
            return "" if value is None else str(value)

        names = user_names or {}
        biller = self.biller if self.biller is not None else 0
        checker = self.checker if self.checker is not None else 0

        def user_of(ref_id: int) -> dict:
            """数字内码 → {username, name}；查不到就是空字典。"""
            if not ref_id:
                return {}
            return names.get(ref_id) or {}

        creator = user_of(biller)
        auditor = user_of(checker)

        payload = {
            "id": self.id,
            "number": self.number or "",
            "name": self.name or "",
            "kindId": self.kind_id if self.kind_id is not None else 0,
            "biller": biller,
            "billDate": fmt(self.bill_date),
            "checker": checker,
            "checkDate": fmt(self.check_date),
            # 账号（反查自 T_USER_REF）与姓名（昵称优先）分开给：
            # 界面展示用 creatorName，编辑只读时要显示「人」而不是一串账号；查不到退化成空串
            "creator": creator.get("username", ""),
            "creatorName": creator.get("name", ""),
            "auditor": auditor.get("username", ""),
            "auditorName": auditor.get("name", ""),
            # 已审核 = 审核人或审核时间有值（列表里「审核」按钮按它显示/隐藏）
            "audited": bool(self.check_date) or bool(checker),
            "state": self.state or "",
            "stateLabel": self.state_label,
        }
        for index in range(1, 21):
            payload[f"var{index}"] = text(getattr(self, f"var{index}"))
        for index in range(1, 6):
            payload[f"num{index}"] = decimal(getattr(self, f"num{index}"))
        return payload
