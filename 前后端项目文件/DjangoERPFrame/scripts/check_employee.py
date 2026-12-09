"""员工表一致性核对：``docs/sql/sqlserver/11_employee.sql`` ⇄ 数据库 ⇄ Django 模型。

用法::

    ./.venv/Scripts/python.exe scripts/check_employee.py

核对三件事，任一处不一致就返回非 0：

1. 建表脚本里的列清单 == 数据库 ``INFORMATION_SCHEMA.COLUMNS`` 的列清单；
2. 模型每个字段的 ``db_column`` 都能在库里找到（不漏列、不写错列名）；
3. 库里的列都被模型映射到（不做「表有列、代码没读过」的悬空列）。

注意：脚本只读，不做任何 DDL。
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402

from apps.employees.models import Employee  # noqa: E402

SQL_FILE = BASE_DIR / "docs" / "sql" / "sqlserver" / "11_employee.sql"


def script_columns() -> list[str]:
    """从建表脚本里解析列名（只取 CREATE TABLE employee (...) 那一段）。"""
    text = SQL_FILE.read_text(encoding="utf-8")
    body = text.split("CREATE TABLE employee (", 1)[1].split("CONSTRAINT", 1)[0]
    columns = []
    for line in body.splitlines():
        line = line.strip()
        if not line or line.startswith("--"):
            continue
        name = line.split()[0].strip(",")
        if name:
            columns.append(name)
    return columns


def db_columns() -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_NAME = 'employee' ORDER BY ORDINAL_POSITION"
        )
        return [row[0] for row in cursor.fetchall()]


def main() -> int:
    wanted = script_columns()
    actual = db_columns()
    model_columns = [field.db_column or field.name for field in Employee._meta.local_fields]

    problems: list[str] = []
    if not actual:
        problems.append("数据库里没有 employee 表（先执行 11_employee.sql）")
    if wanted != actual:
        missing = [c for c in wanted if c not in actual]
        extra = [c for c in actual if c not in wanted]
        problems.append(f"脚本与库的列不一致：缺 {missing}；多 {extra}")
    unmapped = [c for c in actual if c not in model_columns]
    if unmapped:
        problems.append(f"库里有列没被模型映射：{unmapped}")
    unknown = [c for c in model_columns if c not in actual]
    if unknown:
        problems.append(f"模型映射了库里不存在的列：{unknown}")

    print(f"脚本列数 {len(wanted)} / 库列数 {len(actual)} / 模型映射 {len(model_columns)}")
    if problems:
        for item in problems:
            print("✗", item)
        return 1
    print("✓ 三方一致（脚本 / 数据库 / 模型）")
    # 唯一索引是结构的一部分：单独确认一次
    with connection.cursor() as cursor:
        cursor.execute("SELECT name FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.employee')")
        names = {row[0] for row in cursor.fetchall()}
    if "iu_number" not in names:
        print("✗ 缺少唯一索引 iu_number")
        return 1
    print("✓ 唯一索引 iu_number 存在")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
