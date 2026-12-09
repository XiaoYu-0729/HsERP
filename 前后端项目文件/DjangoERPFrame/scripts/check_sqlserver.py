"""SQL Server 连通性 + 表结构校验。

    python scripts/check_sqlserver.py

三件事：

1. 能不能连、账号什么权限、当前库有哪些表；
2. ``docs/sql/sqlserver/01_sys_companyinfo.sql`` 里的列定义，和库里实际结构是否**逐列一致**
   （列名 / 类型 / 长度 / 可空 / 自增 / 无多余列）——这是「表结构不得改动」的硬校验；
3. Django 侧能否正常连（``connection.vendor``），避免「脚本能连、Django 连不上」。
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BASE_DIR / ".env")

import pyodbc  # noqa: E402

HOST = os.getenv("DB_HOST", "127.0.0.1")
PORT = os.getenv("DB_PORT", "1433")
DATABASE = os.getenv("DB_NAME", "database")
USER = os.getenv("DB_USER", "xiaoyu")
PASSWORD = os.getenv("DB_PASSWORD", "")
DRIVER = os.getenv("DB_ODBC_DRIVER", "ODBC Driver 17 for SQL Server")

SQL_FILE = BASE_DIR / "docs" / "sql" / "sqlserver" / "01_sys_companyinfo.sql"

CREATE_BLOCK_RE = re.compile(r"CREATE\s+TABLE\s+(\w+)\s*\((.*?)\n\)", re.DOTALL | re.IGNORECASE)
COLUMN_RE = re.compile(r"^\s*(\w+)\s+(nvarchar|datetime|int)\s*(?:\((\d+)\))?(.*)$", re.IGNORECASE)

PASSED, FAILED = [], []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASSED if ok else FAILED).append(name)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name} {detail}")


def conn_str(database: str) -> str:
    return (
        f"DRIVER={{{DRIVER}}};SERVER={HOST},{PORT};DATABASE={database};"
        f"UID={USER};PWD={PASSWORD};Encrypt=no;TrustServerCertificate=yes"
    )


def parse_expected() -> tuple[str, list[tuple[str, str, int | None, bool, bool]]]:
    """从建表脚本里解析出期望的列定义。"""
    sql = SQL_FILE.read_text(encoding="utf-8-sig")
    match = CREATE_BLOCK_RE.search(sql)
    if not match:
        raise SystemExit(f"无法从 {SQL_FILE.name} 解析出 CREATE TABLE")

    table = match.group(1)
    columns: list[tuple[str, str, int | None, bool, bool]] = []
    for raw in match.group(2).splitlines():
        line = raw.split("--")[0].strip().rstrip(",")
        if not line:
            continue
        col = COLUMN_RE.match(line)
        if not col:
            continue
        name, ctype, length, rest = col.groups()
        ctype = ctype.lower()
        columns.append(
            (
                name,
                ctype,
                int(length) if length else None,
                "not null" not in rest.lower(),
                "identity" in rest.lower(),
            )
        )
    return table, columns


def main() -> int:
    print("=" * 64)
    print("SQL Server 检查")
    print("=" * 64)
    print(f"驱动   : {DRIVER}")
    print(f"服务端 : {HOST},{PORT}")
    print(f"数据库 : {DATABASE}")
    print(f"账号   : {USER}\n")

    try:
        cn = pyodbc.connect(conn_str(DATABASE), timeout=8)
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] 连接失败: {exc}")
        return 1

    cur = cn.cursor()
    cur.execute("SELECT @@VERSION")
    print("版本   :", (cur.fetchone()[0] or "").splitlines()[0].strip())
    cur.execute("SELECT DB_NAME(), USER_NAME(), IS_MEMBER('db_owner')")
    db, login, is_owner = cur.fetchone()
    print(f"上下文 : 库={db} 用户={login} db_owner={is_owner}\n")

    print("== 1. 库内表清单 ==")
    cur.execute(
        "SELECT s.name + '.' + t.name FROM sys.tables t "
        "JOIN sys.schemas s ON s.schema_id = t.schema_id ORDER BY 1"
    )
    tables = [row[0] for row in cur.fetchall()]
    for name in tables:
        print("  -", name)
    check("存在企业表 dbo.sys_companyinfo", "dbo.sys_companyinfo" in tables)

    print("\n== 2. 表结构比对（以建表脚本为准）==")
    table, expected = parse_expected()
    cur.execute(
        "SELECT c.name, t.name, c.max_length, c.is_nullable, c.is_identity "
        "FROM sys.columns c JOIN sys.types t ON t.user_type_id = c.user_type_id "
        "WHERE c.object_id = OBJECT_ID(?) ORDER BY c.column_id",
        [f"dbo.{table}"],
    )
    actual = []
    for name, ctype, max_len, nullable, identity in cur.fetchall():
        ctype = ctype.lower()
        length = max_len // 2 if ctype == "nvarchar" else None
        actual.append((name, ctype, length, nullable, identity))

    check(
        "列数量一致",
        len(actual) == len(expected),
        f"库里 {len(actual)} 列 / 脚本 {len(expected)} 列",
    )
    if len(actual) == len(expected):
        for exp, act in zip(expected, actual):
            same = exp == act
            check(f"列 {exp[0]}", same, "" if same else f"脚本 {exp} / 库里 {act}")

    cur.execute(
        "SELECT COUNT(*) FROM sys.key_constraints WHERE parent_object_id = OBJECT_ID(?)",
        [f"dbo.{table}"],
    )
    check("没有额外的主键/唯一约束（原脚本未定义）", cur.fetchone()[0] == 0)
    cur.execute(
        "SELECT COUNT(*) FROM sys.indexes WHERE object_id = OBJECT_ID(?) AND index_id > 0",
        [f"dbo.{table}"],
    )
    check("没有额外的索引（原脚本未定义）", cur.fetchone()[0] == 0)

    print("\n== 3. 中文注释（扩展属性）==")
    cur.execute(
        "SELECT COUNT(*) FROM sys.extended_properties WHERE major_id = OBJECT_ID(?)",
        [f"dbo.{table}"],
    )
    props = cur.fetchone()[0]
    check("表与列的中文注释已写入", props == len(expected) + 1, f"{props} 条")

    print("\n== 4. 数据与 Django 侧 ==")
    cur.execute(f"SELECT COUNT(*) FROM dbo.[{table}]")
    print(f"  当前行数: {cur.fetchone()[0]}")
    cn.close()

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
    try:
        import django

        django.setup()
        from django.db import connection

        connection.ensure_connection()
        check("Django 可连接（vendor=microsoft）", connection.vendor == "microsoft", connection.vendor)

        from apps.enterprises.models import Enterprise

        check("Enterprise 模型可查询", Enterprise.objects.count() >= 0)
    except Exception as exc:  # noqa: BLE001
        check("Django 可连接（vendor=microsoft）", False, str(exc))

    print("\n" + "=" * 64)
    print(f"通过 {len(PASSED)} 项，失败 {len(FAILED)} 项")
    for item in FAILED:
        print("  -", item)
    return 0 if not FAILED else 1


if __name__ == "__main__":
    raise SystemExit(main())
