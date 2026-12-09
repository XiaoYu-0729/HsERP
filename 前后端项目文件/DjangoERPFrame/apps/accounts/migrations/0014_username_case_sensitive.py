"""账号大小写敏感：``T_ACCOUNT_USER.username`` 改为 CS 排序规则。

需求：同一企业内 ``AA`` 与 ``aa`` 是两个账号，不再视为重名。

只改**列级排序规则**，不改类型/长度/可空性：

* 唯一索引 ``UQ_USER_ENTERPRISE_USERNAME(username, enterprise_id)`` 会随列重建，
  因此在同一企业内可以同时存在 ``AA`` / ``aa``；
* 查询 ``WHERE username = ?`` 也按列排序规则比较，登录不会再大小写串号；
* 企业编号 ``enterprise_id`` 保持原 CI 规则（企业编号大小写不构成新企业）。

回滚会把列改回 ``Chinese_PRC_CI_AS``；若此时库里已有仅大小写不同的同名账号，
回滚会因唯一索引冲突失败——这是预期行为，需要先清理数据。
"""
from django.db import migrations

# 唯一键依赖 username 列，直接 ALTER COLUMN 会报 5074；必须先删约束、改列、再按新规则重建。
# 该唯一键由 Django 建成 **UNIQUE 约束**（不是普通索引），只能 DROP/ADD CONSTRAINT。
DROP_INDEX_SQL = "ALTER TABLE T_ACCOUNT_USER DROP CONSTRAINT UQ_USER_ENTERPRISE_USERNAME"
CREATE_INDEX_SQL = (
    "ALTER TABLE T_ACCOUNT_USER ADD CONSTRAINT UQ_USER_ENTERPRISE_USERNAME "
    "UNIQUE (username, enterprise_id)"
)

ALTER_SQL = """
ALTER TABLE T_ACCOUNT_USER
    ALTER COLUMN username nvarchar(150) COLLATE Chinese_PRC_CS_AS NOT NULL
"""

REVERT_SQL = """
ALTER TABLE T_ACCOUNT_USER
    ALTER COLUMN username nvarchar(150) COLLATE Chinese_PRC_CI_AS NOT NULL
"""


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0013_alter_user_username_user_uq_user_enterprise_username"),
    ]

    operations = [
        migrations.RunSQL(sql=DROP_INDEX_SQL, reverse_sql=CREATE_INDEX_SQL),
        migrations.RunSQL(sql=ALTER_SQL, reverse_sql=REVERT_SQL),
        migrations.RunSQL(sql=CREATE_INDEX_SQL, reverse_sql=DROP_INDEX_SQL),
    ]
