"""把已有用户自填的企业编号回填成企业记录。

背景：``User.enterprise_id`` 里存的是用户/管理员填的编号字符串，企业表是后加的。
不回填的话，「企业信息管理」的下拉框会漏掉这些企业，用户就绑不回去。

两处与 Oracle 时代的差异：

* 表由 ``init_sqlserver`` 创建（模型 ``managed = False``），所以先判表在不在——
  顺序搞反（先 migrate 后建表）时直接跳过，不阻断迁移；
* ``companyid`` 只有 20 位，回填时按列宽截断；``createtime`` 没有默认值，显式写入。
"""
from __future__ import annotations

from django.db import migrations
from django.utils import timezone

CODE_MAX = 20


def forwards(apps, schema_editor):
    if "sys_companyinfo" not in schema_editor.connection.introspection.table_names():
        print("\n    跳过企业回填：sys_companyinfo 尚未创建（请先执行 init_sqlserver）")
        return

    User = apps.get_model("accounts", "User")
    Enterprise = apps.get_model("enterprises", "Enterprise")

    codes = {code for code in User.objects.values_list("enterprise_id", flat=True) if code}
    created = 0
    for code in sorted(codes):
        code = code[:CODE_MAX]
        if not Enterprise.objects.filter(code=code).exists():
            # 历史数据只有编号没有名称，先用编号占位，管理员在企业信息页补全
            Enterprise.objects.create(code=code, name=code, created_at=timezone.now())
            created += 1

    if created:
        print(f"\n    已从用户表回填 {created} 家企业记录")


def backwards(apps, schema_editor):
    """回滚时只删掉「名称等于编号」的占位记录，避免误删人工维护过的企业。"""
    if "sys_companyinfo" not in schema_editor.connection.introspection.table_names():
        return

    Enterprise = apps.get_model("enterprises", "Enterprise")
    from django.db.models import F

    Enterprise.objects.filter(name=F("code")).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("enterprises", "0001_initial"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
