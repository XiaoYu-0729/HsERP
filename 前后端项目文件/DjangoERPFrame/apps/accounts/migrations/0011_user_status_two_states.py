"""用户状态收敛为「正常 / 禁用」两档。

改动内容：

* ``work_status`` 的 choices 从「在职 / 离职 / 休假」改为「正常 / 禁用」；
* 存量数据折算：``resigned``、``leave`` 以及任何非法值 → ``disabled``，
  同时把 ``is_active`` 置为 False（禁用即不能登录）；
* 反向迁移：``disabled`` 回到 ``resigned``（历史口径里最接近的一档），``active`` 保持不变。

保留 ``work_status`` 字段而不直接删列，是因为列表状态列、编辑抽屉摘要、
以及供应商脚本都还在读它；只是取值范围收窄，不需要破坏性 DDL。
"""
from django.db import migrations, models


def forwards(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    User.objects.exclude(work_status="active").update(work_status="disabled", is_active=False)


def backwards(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    User.objects.filter(work_status="disabled").update(work_status="resigned")


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0010_user_login_count"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="work_status",
            field=models.CharField(
                choices=[("active", "正常"), ("disabled", "禁用")],
                db_index=True,
                default="active",
                max_length=16,
                verbose_name="在职状态",
            ),
        ),
        migrations.RunPython(forwards, backwards),
    ]
