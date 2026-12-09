"""企业（机构）主数据 → SQL Server 表 ``dbo.sys_companyinfo``。

**这张表的结构由 DBA 提供的建表脚本定义，模型只是它的映射**：

* ``Meta.managed = False`` —— Django 既不建表也不改表，表由
  ``docs/sql/sqlserver/01_sys_companyinfo.sql`` 创建；
* 字段名/类型/长度/可空性全部照抄原表，用 ``db_column`` 把 Python 风格的名字
  映射到 ``companyid`` / ``company`` / ``tele`` / ``memo`` / ``FHeader`` 这些列名；
* 表里没有的列一律不要出现在模型里（例如没有 ``updated_at``，所以不能继承 ``BaseModel``）；
* 主键是 ``int IDENTITY(1,1)``，不是原先的 32 位字符串，因此 ``to_payload()`` 里
  把 id 转成字符串输出，保持接口约定不变。

与用户的关系：``User.enterprise_id`` 存的是企业**编号**（``companyid``，业务主键），
不是数据库外键——注册时用户自填的编号此刻企业可能还没建档，用外键会把流程卡死。
一致性由服务层保证（注册/建号时自动建档，绑定前校验存在）。
"""
from __future__ import annotations

from django.db import models
from django.utils import timezone


class Enterprise(models.Model):
    """对应 ``dbo.sys_companyinfo``（结构见 docs/sql/sqlserver/01_sys_companyinfo.sql）。"""

    id = models.AutoField("内码", primary_key=True, db_column="id")
    code = models.CharField("编号", max_length=20, db_column="companyid")
    name = models.CharField("名称", max_length=100, null=True, blank=True, db_column="company")

    phone = models.CharField("电话", max_length=20, null=True, blank=True, db_column="tele")
    fax = models.CharField("传真", max_length=30, null=True, blank=True, db_column="fax")
    legal_person = models.CharField("法人", max_length=40, null=True, blank=True, db_column="person")
    postcode = models.CharField("邮编", max_length=10, null=True, blank=True, db_column="zipcode")
    address = models.CharField("地址", max_length=100, null=True, blank=True, db_column="address")
    language = models.CharField("语言", max_length=10, null=True, blank=True, db_column="language")
    remark = models.CharField("备注", max_length=200, null=True, blank=True, db_column="memo")
    # 原表的遗留列，业务上未启用；保留映射只是为了「不丢列」
    diffluence = models.CharField("遗留字段", max_length=20, null=True, blank=True, db_column="diffluence")
    email = models.CharField("电子邮箱", max_length=30, null=True, blank=True, db_column="mail")
    website = models.CharField("网址", max_length=30, null=True, blank=True, db_column="internet")
    english_name = models.CharField("英文名", max_length=100, null=True, blank=True, db_column="englishname")
    created_at = models.DateTimeField("创建时间", null=True, blank=True, db_column="createtime")
    logo_url = models.CharField("LOG图片地址", max_length=255, null=True, blank=True, db_column="FLogPath")
    # 是否主机构：原表用 nvarchar(50) 存 '1'/'0'
    is_main_flag = models.CharField("是否主机构", max_length=50, null=True, blank=True, db_column="FHeader")

    class Meta:
        managed = False  # 表由 SQL 脚本创建，Django 不参与 DDL
        db_table = "sys_companyinfo"
        verbose_name = "企业信息"
        verbose_name_plural = "企业信息"
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.name or ''}({self.code})"

    @property
    def is_main(self) -> bool:
        """原表用 '1'/'0' 表示是否主机构，接口仍按布尔值输出。"""
        return (self.is_main_flag or "").strip() == "1"

    @is_main.setter
    def is_main(self, value: bool) -> None:
        self.is_main_flag = "1" if value else "0"

    def to_payload(self) -> dict:
        """接口输出与迁移前完全一致（字段名、类型都不变）。

        ``createtime`` 是 datetime 列，``USE_TZ=True`` 下读回来是 UTC：
        必须 ``localtime()`` 再格式化，否则列表里会比真实时间早 8 小时，
        用户手动填的创建时间也会「存进去就变了」。
        """
        created = ""
        if self.created_at:
            value = self.created_at
            if timezone.is_aware(value):
                value = timezone.localtime(value)
            created = value.strftime("%Y-%m-%d %H:%M:%S")
        return {
            # 表的主键是 int，接口历史上一直是字符串，这里保持字符串以兼容前端
            "id": str(self.id),
            "code": self.code or "",
            "name": self.name or "",
            "englishName": self.english_name or "",
            "phone": self.phone or "",
            "fax": self.fax or "",
            "postcode": self.postcode or "",
            "email": self.email or "",
            "website": self.website or "",
            "legalPerson": self.legal_person or "",
            "address": self.address or "",
            "remark": self.remark or "",
            "isMain": self.is_main,
            "logoUrl": self.logo_url or "",
            "createdAt": created,
            # 原表没有更新时间列，接口保留该键（值同创建时间），避免前端字段缺失
            "updatedAt": created,
        }
