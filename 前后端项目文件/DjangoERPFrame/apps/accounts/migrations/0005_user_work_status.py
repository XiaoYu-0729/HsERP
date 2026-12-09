"""给用户表补上「在职状态」列。

原来只有 is_active 这个「启用 / 禁用」两态开关，业务上表达不了「休假」，
也看不出「禁用」到底是离职还是临时停用。这里新增 work_status 并把老数据迁移过来：

* is_active=True  → 在职
* is_active=False → 离职（历史上被禁用的账号，按离职处理最贴近真实语义）

is_active 保留为 Django 的登录闸门，由 work_status 派生，鉴权链路零改动。
"""
from django.db import migrations, models


def forwards(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    User.objects.filter(is_active=True).update(work_status="active")
    User.objects.filter(is_active=False).update(work_status="resigned")


def backwards(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    User.objects.filter(work_status="resigned").update(is_active=False)
    User.objects.exclude(work_status="resigned").update(is_active=True)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_role_menu_scope"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="work_status",
            field=models.CharField(
                choices=[("active", "在职"), ("resigned", "离职"), ("leave", "休假")],
                db_index=True,
                default="active",
                max_length=16,
                verbose_name="在职状态",
            ),
        ),
        migrations.RunPython(forwards, backwards),
    ]
