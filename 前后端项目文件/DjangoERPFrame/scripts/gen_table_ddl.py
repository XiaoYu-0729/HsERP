"""把库里的业务表导出成 ``docs/sql/sqlserver/*.sql``（CREATE TABLE + 主键 + 索引）。

为什么要这个脚本：这些业务表已改为 ``managed = False``（Django 不建表、不改表），
表结构的唯一来源就是 SQL 文件。手工维护 16 张表既容易漏列，也和库上实际结构脱节，
所以按 ``sys.columns / sys.indexes`` 生成一次，之后改表时手写增量 SQL。

只导出**业务表**：Django 自带的框架表（``django_*`` / ``auth_*``）仍由 migrate 管理。

    python manage.py shell < scripts/gen_table_ddl.py        # 直接写文件
    python manage.py shell -c "exec(open('scripts/gen_table_ddl.py',encoding='utf-8').read())"
"""
from pathlib import Path

from django.conf import settings
from django.db import connection

#: 业务表 → 输出文件（编号决定 init_sqlserver 的执行顺序；表间没有外键，顺序仅为可读性）
TABLES: list[tuple[str, str]] = [
    ("T_ACCOUNT_ROLE", "20_account_role.sql"),
    ("T_ACCOUNT_USER", "21_account_user.sql"),
    ("T_USER_REF", "22_user_ref.sql"),
    ("T_MENU_ITEM", "23_menu_item.sql"),
    ("T_MENU_TOPBAR", "24_menu_topbar.sql"),
    ("T_MENU_TOPBAR_ITEM", "25_menu_topbar_item.sql"),
    ("T_ROLE_MENU", "26_role_menu.sql"),
    ("T_ROLE_TOPBAR_ITEM", "27_role_topbar_item.sql"),
    ("T_ROLE_ACTION_SCOPE", "28_role_action_scope.sql"),
    ("T_SYS_LOGIN_LOG", "29_sys_login_log.sql"),
    ("T_SYS_OPERATION_LOG", "30_sys_operation_log.sql"),
    ("T_FILE_SCOPE", "31_file_scope.sql"),
    ("T_FILE_PERSONAL", "32_file_personal.sql"),
    ("T_AI_BALANCE", "33_ai_balance.sql"),
    ("T_AI_CONVERSATION", "34_ai_conversation.sql"),
    ("T_AI_MESSAGE", "35_ai_message.sql"),
]

OUT_DIR = Path(settings.BASE_DIR) / "docs" / "sql" / "sqlserver"

TYPE_SQL = {
    "nvarchar": lambda c: f"nvarchar({ 'max' if c['max_length'] == -1 else c['max_length'] // 2 })",
    "varchar": lambda c: f"varchar({ 'max' if c['max_length'] == -1 else c['max_length'] })",
    "nchar": lambda c: f"nchar({c['max_length'] // 2})",
    "char": lambda c: f"char({c['max_length']})",
    "varbinary": lambda c: f"varbinary({ 'max' if c['max_length'] == -1 else c['max_length'] })",
    "decimal": lambda c: f"decimal({c['precision']},{c['scale']})",
    "numeric": lambda c: f"numeric({c['precision']},{c['scale']})",
    "datetime2": lambda c: f"datetime2({c['scale']})",
    "datetimeoffset": lambda c: f"datetimeoffset({c['scale']})",
    "time": lambda c: f"time({c['scale']})",
}


def _type_sql(col: dict) -> str:
    maker = TYPE_SQL.get(col["type"])
    return maker(col) if maker else col["type"]


def _columns(cursor, table: str) -> list[dict]:
    cursor.execute(
        """
        SELECT c.name, t.name AS type, c.max_length, c.precision, c.scale,
               c.is_nullable, c.is_identity, c.collation_name,
               dc.name AS default_name, dc.definition AS default_def
        FROM sys.columns c
        JOIN sys.types t ON c.user_type_id = t.user_type_id
        LEFT JOIN sys.default_constraints dc
               ON dc.parent_object_id = c.object_id AND dc.parent_column_id = c.column_id
        WHERE c.object_id = OBJECT_ID(%s)
        ORDER BY c.column_id
        """,
        [f"dbo.{table}"],
    )
    keys = ["name", "type", "max_length", "precision", "scale",
            "is_nullable", "is_identity", "collation", "default_name", "default_def"]
    return [dict(zip(keys, row)) for row in cursor.fetchall()]


def _indexes(cursor, table: str) -> list[dict]:
    cursor.execute(
        """
        SELECT i.name, i.is_unique, i.is_primary_key, i.has_filter, i.filter_definition
        FROM sys.indexes i
        WHERE i.object_id = OBJECT_ID(%s) AND i.type > 0 AND i.name IS NOT NULL
        ORDER BY i.is_primary_key DESC, i.name
        """,
        [f"dbo.{table}"],
    )
    result = []
    for name, is_unique, is_pk, has_filter, filter_def in cursor.fetchall():
        cursor.execute(
            """
            SELECT c.name, ic.is_descending_key
            FROM sys.index_columns ic
            JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
            WHERE ic.object_id = OBJECT_ID(%s) AND ic.index_id = (
                SELECT index_id FROM sys.indexes WHERE object_id = OBJECT_ID(%s) AND name = %s
            ) AND ic.key_ordinal > 0
            ORDER BY ic.key_ordinal
            """,
            [f"dbo.{table}", f"dbo.{table}", name],
        )
        cols = [f"[{col}]{' DESC' if desc else ''}" for col, desc in cursor.fetchall()]
        result.append({
            "name": name, "unique": bool(is_unique), "primary": bool(is_pk),
            "cols": cols, "filter": filter_def if has_filter else "",
        })
    return result


def build(table: str, columns: list[dict], indexes: list[dict]) -> str:
    lines = [f"-- {table}（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）", ""]
    lines.append(f"IF OBJECT_ID(N'dbo.{table}', N'U') IS NULL")
    lines.append("BEGIN")
    lines.append(f"    CREATE TABLE dbo.[{table}] (")
    body = []
    for col in columns:
        parts = [f"        [{col['name']}]", _type_sql(col)]
        # 排序规则必须显式带出来：账号列是 Chinese_PRC_CS_AS（大小写敏感），
        # 新库若落成库默认的 CI 排序规则，账号大小写唯一性会静默失效。
        if col["collation"]:
            parts.append(f"COLLATE {col['collation']}")
        if col["is_identity"]:
            parts.append("IDENTITY(1,1)")
        if col["default_def"] is not None:
            constraint = col["default_name"] or f"DF_{table}_{col['name']}"
            parts.append(f"CONSTRAINT [{constraint}] DEFAULT {col['default_def']}")
        parts.append("NULL" if col["is_nullable"] else "NOT NULL")
        body.append(" ".join(parts))
    lines.append(",\n".join(body))
    lines.append("    );")

    for index in indexes:
        if index["primary"]:
            lines.append(
                f"    ALTER TABLE dbo.[{table}] ADD CONSTRAINT [{index['name']}] "
                f"PRIMARY KEY ({', '.join(index['cols'])});"
            )
        else:
            unique = "UNIQUE " if index["unique"] else ""
            filter_sql = f" WHERE {index['filter']}" if index["filter"] else ""
            lines.append(
                f"    CREATE {unique}INDEX [{index['name']}] ON dbo.[{table}] "
                f"({', '.join(index['cols'])}){filter_sql};"
            )
    lines.append("END")
    lines.append("GO")
    return "\n".join(lines) + "\n"


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with connection.cursor() as cursor:
        for table, filename in TABLES:
            columns = _columns(cursor, table)
            if not columns:
                print(f"[SKIP] {table} 不存在")
                continue
            indexes = _indexes(cursor, table)
            path = OUT_DIR / filename
            path.write_text(build(table, columns, indexes), encoding="utf-8")
            print(f"[OK] {table} → {filename}（{len(columns)} 列，{len(indexes)} 个索引）")
    return 0


main()
