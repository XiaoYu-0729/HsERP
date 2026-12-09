"""只读盘点：所有带企业归属的表、行数、系统/自定义构成。

不删除、不修改任何数据。
"""

from django.db import connection

#: 判定「企业维度列」的候选列名
COLUMNS = ("ENTERPRISE_ID", "ENTERPRISE_CODE", "COMPANYID")

with connection.cursor() as c:
    c.execute(
        "SELECT t.name, col.name FROM sys.tables t "
        "JOIN sys.columns col ON col.object_id = t.object_id "
        f"WHERE col.name IN ({','.join(['%s'] * len(COLUMNS))}) "
        "ORDER BY t.name",
        list(COLUMNS),
    )
    tables = c.fetchall()

print(f"带企业维度的表：{len(tables)} 张")
for table, column in tables:
    with connection.cursor() as c:
        c.execute(f"SELECT COUNT(*) FROM [{table}]")
        total = c.fetchone()[0]
        c.execute(f"SELECT [{column}], COUNT(*) FROM [{table}] GROUP BY [{column}] ORDER BY 1")
        groups = c.fetchall()
    detail = ", ".join(f"{code or '(空)'}={n}" for code, n in groups[:12])
    more = "" if len(groups) <= 12 else f" …共 {len(groups)} 组"
    print(f"  {table:<28} {column:<16} 总 {total:>5} 行 | {detail}{more}")

print("\n--- 系统/自定义构成（菜单与顶栏）")
for table, col in (("T_MENU_ITEM", "MENU_TYPE"), ("T_MENU_TOPBAR", "IS_SYSTEM"),
                   ("T_MENU_TOPBAR_ITEM", "IS_SYSTEM")):
    with connection.cursor() as c:
        c.execute(f"SELECT [{col}], COUNT(*) FROM [{table}] GROUP BY [{col}]")
        print(f"  {table}: {c.fetchall()}")

print("\n--- 用户 / 角色")
with connection.cursor() as c:
    c.execute("SELECT ROLE, COUNT(*) FROM T_ACCOUNT_USER GROUP BY ROLE")
    print("  T_ACCOUNT_USER.ROLE:", c.fetchall())
    c.execute("SELECT COUNT(*) FROM T_ACCOUNT_ROLE")
    print("  T_ACCOUNT_ROLE 行数:", c.fetchone()[0])

print("\n--- 文件作用域 / 个人锚点")
with connection.cursor() as c:
    c.execute("SELECT [path], COUNT(*) FROM T_FILE_SCOPE GROUP BY [path]")
    print("  T_FILE_SCOPE:", c.fetchall())
    c.execute("SELECT COUNT(*) FROM T_FILE_PERSONAL")
    print("  T_FILE_PERSONAL 行数:", c.fetchone()[0])
