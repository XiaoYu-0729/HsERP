"""菜单路径唯一性：全库唯一 → (path, enterprise_id) 企业内唯一。

为什么用**过滤唯一索引**而不是 Django 的 ``UniqueConstraint``：

* ``Menu.path`` 允许为空串（纯分组节点不跳转），同一企业下会存在多条空路径；
  普通联合唯一索引会把它们判成重复，必须排除空路径；
* SQL Server 的过滤索引（``WHERE path <> ''``）可以表达这个语义，
  而 ``UniqueConstraint(condition=...)`` 在 mssql-django 上不保证生成过滤索引。

规则边界（与服务层 ``_ensure_path_unique`` 一致）：

* 不同企业的自定义菜单可以使用同一路径；
* 同一企业内路径不得重复；
* 系统菜单（``menu_type='system'``、``enterprise_id=''``）全平台共用，自定义菜单不能占用其路径
  —— 这一条由服务层兜底（库里两条记录的 enterprise_id 不同，索引不会拦）。
"""
from django.db import migrations

CREATE_SQL = """
IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = 'UQ_MENU_ENT_PATH' AND object_id = OBJECT_ID('T_MENU_ITEM')
)
    CREATE UNIQUE INDEX UQ_MENU_ENT_PATH ON T_MENU_ITEM (path, enterprise_id) WHERE path <> ''
"""

DROP_SQL = """
IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = 'UQ_MENU_ENT_PATH' AND object_id = OBJECT_ID('T_MENU_ITEM')
)
    DROP INDEX UQ_MENU_ENT_PATH ON T_MENU_ITEM
"""


class Migration(migrations.Migration):

    dependencies = [
        ("menus", "0013_remove_deprecated_fields"),
    ]

    operations = [
        migrations.RunSQL(sql=CREATE_SQL, reverse_sql=DROP_SQL),
    ]
