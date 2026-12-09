"""内置数据：把三条「权限项」写进角色表。

权限项与自定义角色共用 ``T_ACCOUNT_ROLE``，用 ``kind`` 区分：

* ``kind='permission'``：超级管理员 / 管理员 / 普通用户，``code`` 与 ``User.role``
  枚举值一一对应。它们**不是角色**，只是权限下拉的数据源，``builtin=True`` 不可增删改。
* ``kind='role'``：由「角色管理」页面新增，本次迁移不写入任何数据。

迁移用 ``update_or_create`` 按 code 收敛，重复执行安全（回滚时按 code 删除）。
"""
from django.db import migrations

PERMISSION_ITEMS = [
    ("superuser", "超级管理员", 1, "拥有全部权限，可管理企业、用户与菜单"),
    ("admin", "管理员", 2, "可维护菜单/顶栏组/企业与用户，不能调整他人权限"),
    ("user", "普通用户", 3, "只能看到自己有权访问的菜单"),
]


def seed_permissions(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    for code, name, sort, desc in PERMISSION_ITEMS:
        Role.objects.update_or_create(
            code=code,
            defaults={
                "name": name,
                "kind": "permission",
                "sort": sort,
                "description": desc,
                "builtin": True,
            },
        )


def unseed_permissions(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    Role.objects.filter(code__in=[item[0] for item in PERMISSION_ITEMS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0002_alter_user_role_role_user_custom_role"),
    ]

    operations = [
        migrations.RunPython(seed_permissions, unseed_permissions),
    ]
