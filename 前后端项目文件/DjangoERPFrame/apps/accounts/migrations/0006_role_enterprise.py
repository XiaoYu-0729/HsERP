"""角色表加企业归属：每个企业的角色配置相互独立。

* 新增 ``enterprise_id``（权限项 ``kind=permission`` 留空串 = 全局内置，所有企业可见）；
* ``code`` 的全局唯一改为**企业内唯一**（``UQ_ROLE_ENT_CODE``），
  否则 B 企业想建一个和 A 企业同编码的角色会被无端拦下；
* 存量自定义角色统一归到演示企业 ``ERP-DEMO``（这套数据本来就是在该企业下建的），
  不这么做的话它们会变成「没有企业」而在所有人的列表里消失。
"""
from django.db import migrations, models

DEMO_ENTERPRISE = "ERP-DEMO"


def forwards(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    # 权限项是全局的：强制留空串，避免被误归到某家企业
    Role.objects.filter(kind="permission").update(enterprise_id="")
    Role.objects.filter(kind="role").update(enterprise_id=DEMO_ENTERPRISE)


def backwards(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    Role.objects.update(enterprise_id="")


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_user_work_status"),
    ]

    operations = [
        migrations.AddField(
            model_name="role",
            name="enterprise_id",
            field=models.CharField(
                blank=True, db_column="ENTERPRISE_ID", db_index=True, default="", max_length=64,
                verbose_name="企业编号",
            ),
        ),
        migrations.RunPython(forwards, backwards),
        migrations.AlterField(
            model_name="role",
            name="code",
            field=models.CharField(max_length=40, verbose_name="编码"),
        ),
        migrations.AddConstraint(
            model_name="role",
            constraint=models.UniqueConstraint(
                fields=("enterprise_id", "code"), name="UQ_ROLE_ENT_CODE"
            ),
        ),
    ]
