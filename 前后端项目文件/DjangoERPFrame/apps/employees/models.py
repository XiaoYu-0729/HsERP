"""员工档案 → SQL Server 表 ``dbo.employee``。

**表结构由 DBA 提供的建表脚本定义，模型只是它的映射**：

* 脚本：``docs/sql/sqlserver/11_employee.sql``（唯一来源，DDL 逐字照抄原文件）
* ``Meta.managed = False`` —— Django 既不建表也不改表；
* 48 列全部映射（含后加的企业列 ``ENTERPRISE_ID``），列名/类型/长度/可空性/默认值与脚本一一对应，用 ``db_column``
  映射回 ``IDcard`` / ``depaid`` / ``FBiller`` / ``Fvar1`` … 这些原生列名；
* 主键 ``id`` 是 ``bigint`` 且**非自增**（业务上「取号生成」），所以用
  ``BigIntegerField`` 而不是 ``AutoField``，由 ``services._next_id()`` 取号；
* 表里**没有外键约束**（``depaid`` / ``jobid`` 只存内码），不要凭空加 FK；
* ``number`` 的唯一性是**企业内唯一**，由库上联合唯一索引
  ``iu_number (ENTERPRISE_ID, number)`` 保证；模型侧**不写** ``unique=True``
  （那是单列全库唯一语义，会把别家企业的同号员工误判成冲突）；
* ``fre`` / ``pact`` 是遗留字段（未启用）：模型保留，界面不展示、也不写入。

改字段之前先看 ``docs/sql/sqlserver/11_employee.sql``——那份脚本是唯一事实来源。
"""
from __future__ import annotations

from django.db import models
from django.utils import timezone

# 列长度（与建表脚本一一对应）
NUMBER_MAX = 100
NAME_MAX = 255
TEXT_MAX = 100
REMARK_MAX = 255
VAR_MAX = 255
NUM_MAX_DIGITS = 19
NUM_DECIMAL_PLACES = 6
FLAG_MAX = 1

# 人员类型：1=生产人员，2=非生产人员（原表 char(1)）
TYPE_CHOICES = (
    ("1", "生产人员"),
    ("2", "非生产人员"),
)

# 状态：1=有效/在职（原表 char(1)，默认 '1'）
STATE_ACTIVE = "1"
STATE_INACTIVE = "0"
STATE_CHOICES = (
    (STATE_ACTIVE, "在职"),
    (STATE_INACTIVE, "离职"),
)


class Employee(models.Model):
    """对应 ``dbo.employee``（职员档案表，48 列）。"""

    id = models.BigIntegerField("内码", primary_key=True, db_column="id")
    # 唯一性口径：**企业内唯一**（库上 iu_number 已改为 (ENTERPRISE_ID, number)），
    # 不再声明 unique=True，避免模型层把「别家企业的同号员工」当成冲突。
    number = models.CharField("编号", max_length=NUMBER_MAX, db_column="number")
    # 企业归属：DBA 建表脚本新增列；空串 = 未归属（仅超管可见，且不能绑定账号）
    enterprise_id = models.CharField(
        "企业编号",
        max_length=64,
        blank=True,
        default="",
        db_index=True,
        db_column="ENTERPRISE_ID",
    )
    name = models.CharField("姓名", max_length=NAME_MAX, db_column="name")
    sex = models.CharField("性别", max_length=TEXT_MAX, null=True, blank=True, db_column="sex")
    schoolage = models.CharField("学历", max_length=TEXT_MAX, null=True, blank=True, db_column="schoolage")
    id_card = models.CharField("身份证号", max_length=TEXT_MAX, null=True, blank=True, db_column="IDcard")
    birth_date = models.DateTimeField("出生日期", null=True, blank=True, db_column="birthDate")
    id_card_date = models.DateTimeField("身份证有效期", null=True, blank=True, db_column="IDcarddate")
    province = models.CharField("省份", max_length=TEXT_MAX, null=True, blank=True, db_column="province")
    city = models.CharField("城市", max_length=TEXT_MAX, null=True, blank=True, db_column="city")
    address = models.CharField("地址", max_length=TEXT_MAX, null=True, blank=True, db_column="address")
    job_date = models.DateTimeField("入职日期", null=True, blank=True, db_column="jobdate")
    # depaid / jobid 在表上是 NOT NULL 且无默认值：新增时没选就落 0（表示「未分配」）
    depa_id = models.IntegerField("部门ID", default=0, db_column="depaid")
    depa_number = models.CharField(
        "人员部门编号", max_length=TEXT_MAX, null=True, blank=True, db_column="depanumber"
    )
    job_id = models.IntegerField("职位ID", default=0, db_column="jobid")
    bed_number = models.CharField(
        "床位编号", max_length=TEXT_MAX, null=True, blank=True, db_column="bednumber"
    )
    health_date = models.DateTimeField("健康证有效期", null=True, blank=True, db_column="healthdate")
    remark = models.CharField("备注", max_length=REMARK_MAX, null=True, blank=True, db_column="remark")
    reason = models.CharField("离职原因", max_length=TEXT_MAX, null=True, blank=True, db_column="reason")
    dimission_time = models.DateTimeField("离职日期", null=True, blank=True, db_column="dimissiontime")

    # 遗留字段：保留映射，界面不展示也不写入（值保持库里原样）
    fre = models.IntegerField("遗留字段fre", null=True, blank=True, db_column="fre")
    nation = models.CharField("民族", max_length=TEXT_MAX, null=True, blank=True, db_column="nation")
    # 原表列名 fun，注释写明「界面复用为邮件地址」
    email = models.CharField(
        "邮件地址", max_length=TEXT_MAX, null=True, blank=True, db_column="fun"
    )
    pact = models.IntegerField("遗留字段pact", null=True, blank=True, db_column="pact")

    create_date = models.DateTimeField(
        "创建日期", null=True, blank=True, default=timezone.now, db_column="createdate"
    )
    type = models.CharField(
        "人员类型", max_length=FLAG_MAX, null=True, blank=True, choices=TYPE_CHOICES, db_column="type"
    )
    kind_id = models.BigIntegerField("类别", null=True, blank=True, default=0, db_column="fkindid")

    # 制表信息：界面口径「创建人 / 创建日期」，与部门表保持一致
    biller = models.BigIntegerField("制表人", null=True, blank=True, default=0, db_column="FBiller")
    bill_date = models.DateTimeField(
        "制表日期", null=True, blank=True, default=timezone.now, db_column="FBillDate"
    )
    checker = models.BigIntegerField("审核人", null=True, blank=True, default=0, db_column="FCheck")
    check_date = models.DateTimeField("审核日期", null=True, blank=True, db_column="FCheckDate")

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

    state = models.CharField(
        "状态", max_length=FLAG_MAX, null=True, blank=True, default=STATE_ACTIVE,
        choices=STATE_CHOICES, db_column="state",
    )

    class Meta:
        managed = False  # 表由 SQL 脚本创建，Django 不参与 DDL
        db_table = "employee"
        verbose_name = "员工"
        verbose_name_plural = "员工"
        ordering = ["number"]

    def __str__(self) -> str:
        return f"{self.name}({self.number})"

    @property
    def state_label(self) -> str:
        return dict(STATE_CHOICES).get(self.state or "", "")

    @property
    def type_label(self) -> str:
        return dict(TYPE_CHOICES).get(self.type or "", "")

    def to_payload(self, depa: dict[int, dict] | None = None) -> dict:
        """接口输出（驼峰）。

        时间列必须 ``timezone.localtime()`` 再格式化：``USE_TZ=True`` 下直接
        ``strftime`` 是 UTC 墙钟，会比北京时间早 8 小时（部门表踩过这个坑）。

        ``depa``：``{部门内码: {"name": 部门名称, "number": 部门编号}}``，
        由服务层批量查好传进来，避免逐行查询。
        """

        def fmt(value):
            if not value:
                return ""
            if timezone.is_aware(value):
                value = timezone.localtime(value)
            return value.strftime("%Y-%m-%d %H:%M:%S")

        def date_only(value):
            text = fmt(value)
            return text[:10] if text else ""

        def text(value):
            return "" if value is None else str(value)

        departments = depa or {}
        depa_id = self.depa_id if self.depa_id is not None else 0
        matched = departments.get(depa_id) or {}

        payload = {
            "id": self.id,
            "number": self.number or "",
            # 企业归属（空串 = 未归属）：前端据此提示「该员工未挂靠企业」
            "enterpriseId": self.enterprise_id or "",
            "name": self.name or "",
            "sex": self.sex or "",
            "schoolage": self.schoolage or "",
            "idCard": self.id_card or "",
            "birthDate": fmt(self.birth_date),
            "idCardDate": fmt(self.id_card_date),
            "province": self.province or "",
            "city": self.city or "",
            "address": self.address or "",
            "jobDate": fmt(self.job_date),
            "depaId": depa_id,
            # 部门名称/编号来自 dbo.department 的批量反查；未分配部门时留空
            "depaName": matched.get("name", ""),
            "depaNumber": self.depa_number or matched.get("number", ""),
            "jobId": self.job_id if self.job_id is not None else 0,
            "bedNumber": self.bed_number or "",
            "healthDate": date_only(self.health_date),
            "remark": self.remark or "",
            "reason": self.reason or "",
            "dimissionTime": fmt(self.dimission_time),
            "nation": self.nation or "",
            "email": self.email or "",
            "createDate": fmt(self.create_date),
            "type": self.type or "",
            "typeLabel": self.type_label,
            "kindId": self.kind_id if self.kind_id is not None else 0,
            "biller": self.biller if self.biller is not None else 0,
            "billDate": fmt(self.bill_date),
            "checker": self.checker if self.checker is not None else 0,
            "checkDate": fmt(self.check_date),
            # 已审核 = 审核人或审核时间有值；审核人账号/姓名由服务层批量反查后补进载荷
            "audited": bool(self.check_date) or bool(self.checker),
            "state": self.state or "",
            "stateLabel": self.state_label,
            # 遗留字段：只读回显，界面上不参与编辑
            "fre": self.fre if self.fre is not None else 0,
            "pact": self.pact if self.pact is not None else 0,
        }
        for index in range(1, 6):
            value = getattr(self, f"num{index}")
            payload[f"num{index}"] = "" if value is None else str(value)
        for index in range(1, 11):
            payload[f"var{index}"] = text(getattr(self, f"var{index}"))
        return payload
