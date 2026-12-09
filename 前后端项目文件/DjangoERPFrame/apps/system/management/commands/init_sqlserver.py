"""按 ``docs/sql/sqlserver/*.sql`` 创建由 DBA 定义的表（幂等）。

规则：

* 含 ``CREATE TABLE`` 的文件 → 缺表才建，已存在则跳过；
* 文件名含 ``seed`` 的文件 → **每次都执行**（脚本自身用 MERGE 保证幂等）；
* 脚本里的 ``GO`` 是 sqlcmd 的批处理分隔符，pyodbc 不认，这里按 ``GO`` 切分成多个批依次执行。

表结构的唯一来源就是这些 SQL 文件，Django 模型只做映射（``managed = False``）。

用法::

    python manage.py init_sqlserver            # 缺表才建 + 跑种子
    python manage.py init_sqlserver --dry-run  # 只打印将执行的脚本
"""
from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection, transaction

SQL_DIR = Path(settings.BASE_DIR) / "docs" / "sql" / "sqlserver"

CREATE_TABLE_RE = re.compile(r"CREATE\s+TABLE\s+(?:\[?dbo\]?\.)?\[?(\w+)\]?", re.IGNORECASE)

# 独占一行的 GO（大小写、前后空白、可选行内注释都兼容）
GO_RE = re.compile(r"^\s*GO\s*(?:--.*)?$", re.IGNORECASE | re.MULTILINE)


def split_batches(sql: str) -> list[str]:
    """按 GO 切批，丢掉空批。"""
    return [batch.strip() for batch in GO_RE.split(sql) if batch.strip()]


class Command(BaseCommand):
    help = "执行 docs/sql/sqlserver 下由 DBA 提供的建表脚本与种子（幂等）"

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="只打印将执行的脚本，不连库执行")

    def handle(self, *args, **options):
        if not SQL_DIR.exists():
            self.stdout.write(self.style.WARNING(f"目录不存在：{SQL_DIR}"))
            return

        scripts = sorted(SQL_DIR.glob("*.sql"))
        seeds: list[Path] = []
        ddl: list[tuple[Path, str]] = []

        for path in scripts:
            sql = path.read_text(encoding="utf-8-sig")
            if "seed" in path.stem.lower():
                seeds.append(path)
                continue
            # 一个脚本里可能有多张表，按「任意一张缺失就整份执行」判断
            tables = CREATE_TABLE_RE.findall(sql)
            if tables:
                ddl.append((path, tables))

        if not ddl and not seeds:
            self.stdout.write(self.style.WARNING("没有找到可执行的脚本"))
            return

        if options["dry_run"]:
            for path, tables in ddl:
                self.stdout.write(f"[dry-run] DDL  {path.name} → {', '.join(tables)}")
            for path in seeds:
                self.stdout.write(f"[dry-run] SEED {path.name}")
            return

        for path, tables in ddl:
            missing = []
            with connection.cursor() as cursor:
                for table in tables:
                    cursor.execute("SELECT OBJECT_ID(%s, 'U')", [f"dbo.{table}"])
                    if not cursor.fetchone()[0]:
                        missing.append(table)

            if not missing:
                self.stdout.write(f"已存在，跳过：{', '.join('dbo.' + t for t in tables)}")
                continue

            self._run_file(path)
            self.stdout.write(self.style.SUCCESS(f"已创建：{', '.join('dbo.' + t for t in missing)}（{path.name}）"))

        for path in seeds:
            self._run_file(path, quiet_result=True)
            self.stdout.write(self.style.SUCCESS(f"已执行种子：{path.name}"))

        self.stdout.write(self.style.SUCCESS("SQL Server 表结构初始化完成"))

    def _run_file(self, path: Path, *, quiet_result: bool = False) -> None:
        batches = split_batches(path.read_text(encoding="utf-8-sig"))
        with transaction.atomic(), connection.cursor() as cursor:
            for index, batch in enumerate(batches, start=1):
                try:
                    cursor.execute(batch)
                except Exception as exc:  # noqa: BLE001 - 带上批次信息再抛，便于定位
                    raise RuntimeError(f"{path.name} 第 {index} 批执行失败：{exc}") from exc

                # 脚本末尾常有 SELECT（看结果），消费掉避免游标状态干扰下一批
                if cursor.description:
                    rows = cursor.fetchall()
                    if not quiet_result:
                        for row in rows:
                            self.stdout.write("  " + " | ".join(str(v) for v in row))
