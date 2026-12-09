"""部门表结构一致性核对：**SQL 脚本 / 数据库实际结构 / Django 模型** 三方逐列比对。

校验项（任一不符即 FAIL，退出码 1）：

1. 列：名称、类型、长度（nvarchar/char）、精度与标度（numeric）、可空性、默认值
2. 约束：主键名与主键列、唯一索引（``iu_number`` / ``iu_name``）、外键数量（应为 0）
3. 说明：表与 34 个列的 ``MS_Description`` 扩展属性（与脚本里的中文注释一致）
4. 模型映射：``db_column`` / ``null`` / ``max_length`` / ``decimal_places`` / 主键标记，
   且模型字段与表列一一对应（不多不少）

用法::

    python scripts/check_department.py          # 打印逐列对照表 + 结论
    python scripts/check_department.py --quiet  # 只打印结论与差异
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import django

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
django.setup()

from django.db import connection  # noqa: E402

from apps.departments.models import Department  # noqa: E402

SQL_FILE = BASE_DIR / "docs" / "sql" / "sqlserver" / "10_department.sql"
TABLE = "department"

COLUMN_RE = re.compile(
    r"^\s*(?P<name>\w+)\s+(?P<type>\w+(?:\(\s*\d+(?:\s*,\s*\d+)?\s*\))?)"
    r"\s+(?P<null>NOT\s+NULL|NULL)"
    r"(?:\s+DEFAULT\s+(?P<default>.+?))?\s*,?\s*(?:--.*)?$",
    re.IGNORECASE,
)
PK_RE = re.compile(r"CONSTRAINT\s+(?P<name>\w+)\s+PRIMARY\s+KEY\s*\((?P<cols>[^)]*)\)", re.IGNORECASE)
INDEX_RE = re.compile(
    r"CREATE\s+UNIQUE\s+INDEX\s+(?P<name>\w+)\s+ON\s+\w+\s*\((?P<cols>[^)]*)\)", re.IGNORECASE
)
VALUE_RE = re.compile(r"@value\s*=\s*N'(?P<value>[^']*)'", re.IGNORECASE)
LEVEL2_RE = re.compile(r"@level2name\s*=\s*N'(?P<column>\w+)'", re.IGNORECASE)


def warn(msg: str) -> None:
    print(f"  ! {msg}")


def parse_sql(path: Path) -> dict:
    """从建表脚本里解析出「唯一事实来源」的列定义与约束。"""
    sql = path.read_text(encoding="utf-8-sig")

    start = re.search(r"CREATE\s+TABLE\s+department\s*\(", sql, re.IGNORECASE)
    if not start:
        raise SystemExit(f"脚本里没有找到 CREATE TABLE department：{path}")
    body_start = start.end()
    body_end = sql.find("\n);", body_start)
    if body_end < 0:
        raise SystemExit("脚本里 CREATE TABLE 的定义没有正常结束（缺少 ');'）")
    body = sql[body_start:body_end]

    columns: dict[str, dict] = {}
    pk_name, pk_cols = "", []
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line.startswith("--"):
            continue
        constraint = PK_RE.search(line)
        if constraint:
            pk_name = constraint.group("name")
            pk_cols = [c.strip() for c in constraint.group("cols").split(",")]
            continue
        match = COLUMN_RE.match(raw)
        if not match:
            continue
        type_text = match.group("type").replace(" ", "")
        type_match = re.match(r"(?P<base>\w+)\((?P<args>[\d,\s]+)\)", type_text)
        base = (type_match.group("base") if type_match else type_text).lower()
        args = [int(x) for x in type_match.group("args").split(",")] if type_match else []
        default = (match.group("default") or "").strip()
        columns[match.group("name")] = {
            "type": base,
            "length": args[0] if args and base in {"nvarchar", "varchar", "char", "nchar", "varbinary"} else None,
            "precision": args[0] if args and base in {"numeric", "decimal"} else None,
            "scale": args[1] if len(args) > 1 and base in {"numeric", "decimal"} else None,
            "nullable": match.group("null").upper().startswith("NULL"),
            "default": default,
        }

    unique_indexes = {
        m.group("name"): [c.strip() for c in m.group("cols").split(",")]
        for m in INDEX_RE.finditer(sql)
    }

    # 扩展属性：表名 + 每个列的中文说明。
    # 逐条 EXEC 语句解析——不能用一条大正则跨语句匹配，否则表说明会吃掉下一列的 @level2name
    descriptions: dict[str, str] = {}
    for statement in re.split(r"EXEC\s+sp_addextendedproperty", sql, flags=re.IGNORECASE)[1:]:
        value = VALUE_RE.search(statement)
        if not value or "@level1name" not in statement.lower():
            continue
        column = LEVEL2_RE.search(statement)
        descriptions["" if column is None else column.group("column")] = value.group("value")

    return {
        "columns": columns,
        "pk_name": pk_name,
        "pk_columns": pk_cols,
        "unique_indexes": unique_indexes,
        "descriptions": descriptions,
    }


def normalize_default(value: str | None) -> str:
    """把脚本写法与 ``INFORMATION_SCHEMA`` 的写法归一化后比较。

    库里 DEFAULT (0) 显示成 ``((0))``、DEFAULT (getdate()) 显示成 ``(getdate())``、
    DEFAULT ('1') 显示成 ``('1')``，这里统一成 ``0`` / ``getdate()`` / ``'1'``。
    """
    if value is None:
        return ""
    text = str(value).strip()
    while text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    return text.lower()


def fetch_db() -> dict:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH,
                   NUMERIC_PRECISION, NUMERIC_SCALE, IS_NULLABLE, COLUMN_DEFAULT
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME = %s
            ORDER BY ORDINAL_POSITION
            """,
            [TABLE],
        )
        columns = {}
        for name, data_type, length, precision, scale, nullable, default in cursor.fetchall():
            columns[name] = {
                "type": (data_type or "").lower(),
                "length": length,
                "precision": precision if (data_type or "").lower() in {"numeric", "decimal"} else None,
                "scale": scale if (data_type or "").lower() in {"numeric", "decimal"} else None,
                "nullable": (nullable or "").upper() == "YES",
                "default": normalize_default(default),
            }
            # 长度只对字符类型有意义，数值类型的 length 恒为 NULL
            if columns[name]["type"] in {"numeric", "decimal", "int", "bigint", "datetime"}:
                columns[name]["length"] = None

        cursor.execute(
            """
            SELECT kc.name, c.name
            FROM sys.key_constraints kc
            JOIN sys.index_columns ic
              ON ic.object_id = kc.parent_object_id AND ic.index_id = kc.unique_index_id
            JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
            WHERE kc.parent_object_id = OBJECT_ID(%s) AND kc.type = 'PK'
            ORDER BY ic.key_ordinal
            """,
            [f"dbo.{TABLE}"],
        )
        pk_rows = cursor.fetchall()

        cursor.execute(
            """
            SELECT i.name, c.name
            FROM sys.indexes i
            JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id
            JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
            WHERE i.object_id = OBJECT_ID(%s) AND i.is_unique = 1 AND i.is_primary_key = 0
            ORDER BY i.name, ic.key_ordinal
            """,
            [f"dbo.{TABLE}"],
        )
        unique: dict[str, list[str]] = {}
        for index_name, column_name in cursor.fetchall():
            unique.setdefault(index_name, []).append(column_name)

        cursor.execute(
            "SELECT COUNT(*) FROM sys.foreign_keys WHERE parent_object_id = OBJECT_ID(%s)",
            [f"dbo.{TABLE}"],
        )
        fk_count = cursor.fetchone()[0]

        cursor.execute(
            """
            SELECT ep.value, c.name
            FROM sys.extended_properties ep
            LEFT JOIN sys.columns c
              ON c.object_id = ep.major_id AND c.column_id = ep.minor_id
            WHERE ep.major_id = OBJECT_ID(%s) AND ep.name = 'MS_Description'
            """,
            [f"dbo.{TABLE}"],
        )
        descriptions: dict[str, str] = {}
        for value, column_name in cursor.fetchall():
            descriptions["" if column_name is None else column_name] = value

    return {
        "columns": columns,
        "pk_name": pk_rows[0][0] if pk_rows else "",
        "pk_columns": [row[1] for row in pk_rows],
        "unique_indexes": unique,
        "foreign_keys": fk_count,
        "descriptions": descriptions,
    }


def compare_columns(expected: dict, actual: dict, failures: list[str], quiet: bool) -> None:
    names = list(expected)
    if not quiet:
        print("\n列对照（SQL 脚本 → 数据库）：")
        print(f"  {'列名':<10}{'类型':<16}{'可空':<7}{'默认值':<14}结果")

    missing = [n for n in names if n not in actual]
    extra = [n for n in actual if n not in names]
    if missing:
        failures.append(f"库里缺少列：{', '.join(missing)}")
    if extra:
        failures.append(f"库里有脚本未定义的列：{', '.join(extra)}")

    for name, want in expected.items():
        got = actual.get(name)
        if got is None:
            continue
        diffs = []
        if want["type"] != got["type"]:
            diffs.append(f"类型 {want['type']}≠{got['type']}")
        if want["length"] != got["length"]:
            diffs.append(f"长度 {want['length']}≠{got['length']}")
        if want["precision"] != got["precision"] or want["scale"] != got["scale"]:
            diffs.append(
                f"精度 {want['precision']},{want['scale']}≠{got['precision']},{got['scale']}"
            )
        if want["nullable"] != got["nullable"]:
            diffs.append(f"可空 {want['nullable']}≠{got['nullable']}")
        if normalize_default(want["default"]) != normalize_default(got["default"]):
            diffs.append(f"默认值 {want['default'] or 'NULL'}≠{got['default'] or 'NULL'}")

        if diffs:
            failures.append(f"列 {name} 不一致：" + "；".join(diffs))
        if not quiet:
            type_text = want["type"]
            if want["length"]:
                type_text += f"({want['length']})"
            elif want["precision"]:
                type_text += f"({want['precision']},{want['scale']})"
            print(
                f"  {name:<10}{type_text:<16}{'YES' if want['nullable'] else 'NO':<7}"
                f"{want['default'] or '-':<14}{'OK' if not diffs else 'FAIL ' + '；'.join(diffs)}"
            )


def compare_constraints(expected: dict, actual: dict, failures: list[str]) -> None:
    if expected["pk_name"] != actual["pk_name"]:
        failures.append(f"主键名 {expected['pk_name']}≠{actual['pk_name']}")
    if expected["pk_columns"] != actual["pk_columns"]:
        failures.append(f"主键列 {expected['pk_columns']}≠{actual['pk_columns']}")

    want_unique = {name: cols for name, cols in expected["unique_indexes"].items()}
    got_unique = {name: cols for name, cols in actual["unique_indexes"].items()}
    if want_unique != got_unique:
        failures.append(f"唯一索引 {want_unique}≠{got_unique}")

    # 脚本里没有 FOREIGN KEY：库上也不能凭空多出来
    if actual["foreign_keys"] != 0:
        failures.append(f"脚本未定义外键，库上却有 {actual['foreign_keys']} 个")


def compare_descriptions(expected: dict, actual: dict, failures: list[str]) -> None:
    want = expected["descriptions"]
    got = actual["descriptions"]
    for column, text in want.items():
        label = "表" if column == "" else f"列 {column}"
        if column not in got:
            failures.append(f"{label} 缺少中文说明（MS_Description）")
        elif str(got[column] or "").strip() != text.strip():
            failures.append(f"{label} 中文说明不一致：{got[column]!r}≠{text!r}")
    for column in got:
        if column not in want:
            failures.append(f"多出脚本未声明的说明：{'表' if column == '' else column}")


def compare_model(expected: dict, failures: list[str]) -> None:
    """Django 模型必须是表结构的忠实映射（不多列、不少列、属性相符）。"""
    model_fields = {field.db_column or field.name: field for field in Department._meta.fields}
    table_columns = expected["columns"]

    missing = [name for name in table_columns if name not in model_fields]
    extra = [name for name in model_fields if name not in table_columns]
    if missing:
        failures.append(f"模型缺少列映射：{', '.join(missing)}")
    if extra:
        failures.append(f"模型多出表里没有的列：{', '.join(extra)}")

    from django.db import models as django_models

    for name, want in table_columns.items():
        field = model_fields.get(name)
        if field is None:
            continue
        if field.null != want["nullable"]:
            # 主键与 NOT NULL 列在 Django 侧 null 只能为 False，等价
            failures.append(f"模型 {name}.null={field.null} 与表可空性 {want['nullable']} 不一致")
        if want["type"] in {"nvarchar", "char"} and getattr(field, "max_length", None) != want["length"]:
            failures.append(
                f"模型 {name}.max_length={getattr(field, 'max_length', None)} 与列长度 {want['length']} 不一致"
            )
        if want["type"] in {"numeric", "decimal"}:
            if not isinstance(field, django_models.DecimalField):
                failures.append(f"模型 {name} 应为 DecimalField（列是 numeric）")
            else:
                if field.max_digits != want["precision"] or field.decimal_places != want["scale"]:
                    failures.append(
                        f"模型 {name} 精度 {field.max_digits},{field.decimal_places} "
                        f"与列 {want['precision']},{want['scale']} 不一致"
                    )

    if [f.db_column for f in Department._meta.fields if f.primary_key] != expected["pk_columns"]:
        failures.append("模型主键与表主键不一致")


def main() -> int:
    quiet = "--quiet" in sys.argv
    if not SQL_FILE.exists():
        raise SystemExit(f"建表脚本不存在：{SQL_FILE}")

    expected = parse_sql(SQL_FILE)
    actual = fetch_db()
    failures: list[str] = []

    print(f"脚本：{SQL_FILE.name}    表：dbo.{TABLE}")
    print(f"列数：脚本 {len(expected['columns'])} / 库 {len(actual['columns'])}")

    compare_columns(expected["columns"], actual["columns"], failures, quiet)
    compare_constraints(expected, actual, failures)
    compare_descriptions(expected, actual, failures)
    compare_model(expected, failures)

    print("\n约束：")
    print(f"  主键：{actual['pk_name']}({', '.join(actual['pk_columns'])})")
    for name, cols in sorted(actual["unique_indexes"].items()):
        print(f"  唯一索引：{name}({', '.join(cols)})")
    print(f"  外键：{actual['foreign_keys']} 个（脚本未定义外键）")
    print(f"  列中文说明：{len([k for k in actual['descriptions'] if k])} 个")

    if failures:
        print(f"\n结论：FAIL（{len(failures)} 处差异）")
        for item in failures:
            warn(item)
        return 1

    print("\n结论：PASS —— 字段名称/类型/长度/精度/可空/默认值/主键/唯一索引/说明均与部门表脚本一致，模型映射无差异")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
