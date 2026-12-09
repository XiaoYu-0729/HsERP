"""清理固定可见页（首页 / 个人中心）的操作权限记录。

这两个页面从「按菜单项配置操作权限」里移除：不生成权限项、不落库、不校验，
任何用户在上面都拥有全部动作。历史数据里可能还留着 ``menu:<菜单 id>`` 或
``page:/dashboard``、``page:/profile`` 的记录，这里一次性删掉，
避免接口回显里继续出现「配了也不生效」的假权限项。

幂等：找不到菜单或没有记录时什么都不做。
"""
from django.db import migrations

ALWAYS_VISIBLE_PATHS = ("/dashboard", "/profile")


def drop_fixed_page_scopes(apps, schema_editor):
    Menu = apps.get_model("menus", "Menu")
    RoleActionScope = apps.get_model("menus", "RoleActionScope")

    menu_ids = list(
        Menu.objects.filter(path__in=ALWAYS_VISIBLE_PATHS).values_list("id", flat=True)
    )
    if menu_ids:
        RoleActionScope.objects.filter(
            scope_type="menu", scope_key__in=menu_ids
        ).delete()
    RoleActionScope.objects.filter(
        scope_type="page", scope_key__in=ALWAYS_VISIBLE_PATHS
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("menus", "0010_roleactionscope"),
    ]

    operations = [
        migrations.RunPython(drop_fixed_page_scopes, migrations.RunPython.noop),
    ]
