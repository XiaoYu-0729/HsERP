"""外部表（部门 / 员工）加企业维度 + 唯一键改企业内唯一。

背景与边界
----------
``dbo.department`` / ``dbo.employee`` 是 DBA 维护的外部表（``managed=False``），Django 不参与
建表与改表；但「同一编号在不同企业可重复」必须由**库上的联合唯一索引**兜底，服务层校验
挡不住并发插入。因此本命令用幂等 DDL 完成结构升级：

1. 加列：``ENTERPRISE_ID nvarchar(64) NOT NULL DEFAULT ''``（空串 = 未归属，fail-closed）；
2. 回填：员工按 ``depaid`` 反查部门企业回填（部门的企业列由建档流程写入，不再有桥表）；
3. 索引：``iu_number`` / ``iu_name``（部门）、``iu_number``（员工）由「单列全库唯一」
   改为 ``(ENTERPRISE_ID, 编号/名称)`` 联合唯一。

为什么空串也进唯一索引：SQL Server 的唯一索引把 NULL 视为相等，且只允许一行；
统一用 ``''`` 表示未归属，语义与 ``T_ACCOUNT_USER.enterprise_id`` 一致，也避免 NULL 语义分叉。

重复执行安全：每一步都带存在性判断，已升级的环境不会重复加列 / 重复建索引 / 覆盖已回填数据。

    python manage.py enterprise_scope_upgrade            # 演练，只打印将要执行的 SQL
    python manage.py enterprise_scope_upgrade --apply    # 实际执行
"""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

# (说明, SQL)；顺序不可调换：加列 → 回填 → 删旧索引 → 建新索引
STEPS = [
    (
        "部门表加企业列",
        """IF COL_LENGTH('dbo.department','ENTERPRISE_ID') IS NULL
    ALTER TABLE dbo.department ADD ENTERPRISE_ID nvarchar(64) NOT NULL
        CONSTRAINT DF_department_enterprise DEFAULT ''""",
    ),
    (
        "员工表加企业列",
        """IF COL_LENGTH('dbo.employee','ENTERPRISE_ID') IS NULL
    ALTER TABLE dbo.employee ADD ENTERPRISE_ID nvarchar(64) NOT NULL
        CONSTRAINT DF_employee_enterprise DEFAULT ''""",
    ),
    (
        "员工企业回填（按部门）",
        """UPDATE e SET e.ENTERPRISE_ID = d.ENTERPRISE_ID
FROM dbo.employee e
JOIN dbo.department d ON d.id = e.depaid
WHERE e.ENTERPRISE_ID = '' AND d.ENTERPRISE_ID <> ''""",
    ),
    (
        "部门企业列补中文说明",
        """IF NOT EXISTS (SELECT 1 FROM sys.extended_properties ep JOIN sys.columns c
        ON c.object_id = ep.major_id AND c.column_id = ep.minor_id
    WHERE ep.name = 'MS_Description' AND ep.major_id = OBJECT_ID('dbo.department') AND c.name = 'ENTERPRISE_ID')
    EXEC sp_addextendedproperty @name = N'MS_Description',
        @value = N'企业编号（空串=未归属，与编号/名称组成企业内唯一）',
        @level0type = N'SCHEMA', @level0name = N'dbo',
        @level1type = N'TABLE', @level1name = N'department',
        @level2type = N'COLUMN', @level2name = N'ENTERPRISE_ID'""",
    ),
    (
        "员工企业列补中文说明",
        """IF NOT EXISTS (SELECT 1 FROM sys.extended_properties ep JOIN sys.columns c
        ON c.object_id = ep.major_id AND c.column_id = ep.minor_id
    WHERE ep.name = 'MS_Description' AND ep.major_id = OBJECT_ID('dbo.employee') AND c.name = 'ENTERPRISE_ID')
    EXEC sp_addextendedproperty @name = N'MS_Description',
        @value = N'企业编号（空串=未归属，与编号组成企业内唯一）',
        @level0type = N'SCHEMA', @level0name = N'dbo',
        @level1type = N'TABLE', @level1name = N'employee',
        @level2type = N'COLUMN', @level2name = N'ENTERPRISE_ID'""",
    ),
    (
        "删除部门编号全库唯一索引",
        """IF EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = OBJECT_ID('dbo.department') AND i.name = 'iu_number'
    AND (SELECT COUNT(*) FROM sys.index_columns ic WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.key_ordinal > 0) = 1)
    DROP INDEX iu_number ON dbo.department""",
    ),
    (
        "删除部门名称全库唯一索引",
        """IF EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = OBJECT_ID('dbo.department') AND i.name = 'iu_name'
    AND (SELECT COUNT(*) FROM sys.index_columns ic WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.key_ordinal > 0) = 1)
    DROP INDEX iu_name ON dbo.department""",
    ),
    (
        "删除员工编号全库唯一索引",
        """IF EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = OBJECT_ID('dbo.employee') AND i.name = 'iu_number'
    AND (SELECT COUNT(*) FROM sys.index_columns ic WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.key_ordinal > 0) = 1)
    DROP INDEX iu_number ON dbo.employee""",
    ),
    (
        "部门编号改 (企业, 编号) 唯一",
        """IF NOT EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = OBJECT_ID('dbo.department') AND i.name = 'iu_number'
    AND (SELECT COUNT(*) FROM sys.index_columns ic WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.key_ordinal > 0) = 2)
    CREATE UNIQUE INDEX iu_number ON dbo.department (ENTERPRISE_ID, Number)""",
    ),
    (
        "部门名称改 (企业, 名称) 唯一",
        """IF NOT EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = OBJECT_ID('dbo.department') AND i.name = 'iu_name'
    AND (SELECT COUNT(*) FROM sys.index_columns ic WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.key_ordinal > 0) = 2)
    CREATE UNIQUE INDEX iu_name ON dbo.department (ENTERPRISE_ID, Name)""",
    ),
    (
        "员工编号改 (企业, 编号) 唯一",
        """IF NOT EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = OBJECT_ID('dbo.employee') AND i.name = 'iu_number'
    AND (SELECT COUNT(*) FROM sys.index_columns ic WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.key_ordinal > 0) = 2)
    CREATE UNIQUE INDEX iu_number ON dbo.employee (ENTERPRISE_ID, number)""",
    ),
]

REPORT_SQL = """
SELECT 'department' AS tbl,
       SUM(CASE WHEN ENTERPRISE_ID = '' THEN 1 ELSE 0 END) AS unassigned,
       COUNT(*) AS total
FROM dbo.department
UNION ALL
SELECT 'employee', SUM(CASE WHEN ENTERPRISE_ID = '' THEN 1 ELSE 0 END), COUNT(*)
FROM dbo.employee
"""


class Command(BaseCommand):
    help = "给部门/员工外部表加企业列，并把编号/名称唯一索引改成企业内唯一（默认演练）"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="实际执行 DDL（不加只打印）")
        parser.add_argument(
            "--assign-unassigned",
            metavar="企业编号",
            default="",
            help="把 ENTERPRISE_ID='' 的历史孤儿部门/员工归入指定企业（只改表列，需配合 --apply 才真正写库）",
        )

    def handle(self, *args, **options):
        apply = bool(options["apply"])
        prefix = "" if apply else "[dry-run] "
        for index, (label, sql) in enumerate(STEPS, start=1):
            self.stdout.write(f"{prefix}{index}. {label}")
            if apply:
                with connection.cursor() as cursor:
                    cursor.execute(sql)

        assign_to = (options["assign_unassigned"] or "").strip()
        if assign_to:
            self._assign_unassigned(assign_to, apply=apply, prefix=prefix)

        if not apply:
            self.stdout.write(self.style.WARNING("\n未执行任何 DDL；确认无误后加 --apply 再跑一次。"))
            return

        with connection.cursor() as cursor:
            cursor.execute(REPORT_SQL)
            rows = cursor.fetchall()
            self.stdout.write("\n企业归属统计：")
            for table, unassigned, total in rows:
                self.stdout.write(f"  {table}: 共 {total} 行，未归属 {unassigned} 行")
            cursor.execute(
                "SELECT OBJECT_NAME(i.object_id) AS tbl, i.name, "
                "STUFF((SELECT ',' + COL_NAME(ic.object_id, ic.column_id) "
                "FROM sys.index_columns ic WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id "
                "ORDER BY ic.key_ordinal FOR XML PATH('')), 1, 1, '') AS cols "
                "FROM sys.indexes i WHERE i.is_unique = 1 "
                "AND OBJECT_NAME(i.object_id) IN ('department','employee') "
                "AND i.name IN ('iu_number','iu_name') ORDER BY tbl, i.name"
            )
            self.stdout.write("\n唯一索引：")
            for table, name, cols in cursor.fetchall():
                self.stdout.write(f"  {table}.{name} ({cols})")
        self.stdout.write(self.style.SUCCESS("\n企业维度唯一键升级完成。"))

    # ------------------------------------------------------------------
    def _assign_unassigned(self, code: str, *, apply: bool, prefix: str) -> None:
        """把 ``ENTERPRISE_ID=''`` 的历史孤儿部门 / 员工归入指定企业。

        只改这两张表的 ``ENTERPRISE_ID`` 列，**不碰任何归属桥表**（桥表已删除，
        企业归属的唯一事实来源就是列本身）。归位前先做唯一键冲突预检：
        目标企业若已存在同编号 / 同名称的部门或同编号的员工，直接整体拒绝，
        免得 UPDATE 撞上 ``iu_number`` / ``iu_name`` 后留下「一半归位」的状态。
        """
        self.stdout.write(f"\n{prefix}历史孤儿归位 → 企业 {code}")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT companyid FROM dbo.sys_companyinfo WHERE companyid = %s", [code]
            )
            if not cursor.fetchone():
                raise CommandError(f"企业「{code}」不存在，未做任何归位")

            cursor.execute(
                "SELECT COUNT(*) FROM dbo.department d WHERE d.ENTERPRISE_ID = '' "
                "AND EXISTS (SELECT 1 FROM dbo.department t "
                "            WHERE t.ENTERPRISE_ID = %s AND t.id <> d.id "
                "              AND (t.Number = d.Number OR t.Name = d.Name))",
                [code],
            )
            dept_conflicts = int(cursor.fetchone()[0])
            cursor.execute(
                "SELECT COUNT(*) FROM dbo.employee e WHERE e.ENTERPRISE_ID = '' "
                "AND EXISTS (SELECT 1 FROM dbo.employee t "
                "            WHERE t.ENTERPRISE_ID = %s AND t.id <> e.id AND t.number = e.number)",
                [code],
            )
            emp_conflicts = int(cursor.fetchone()[0])
            cursor.execute(
                "SELECT "
                " (SELECT COUNT(*) FROM dbo.department WHERE ENTERPRISE_ID = ''), "
                " (SELECT COUNT(*) FROM dbo.employee WHERE ENTERPRISE_ID = '')"
            )
            dept_left, emp_left = (int(v) for v in cursor.fetchone())

        if dept_conflicts or emp_conflicts:
            raise CommandError(
                f"目标企业「{code}」存在唯一键冲突：部门 {dept_conflicts} 条、员工 {emp_conflicts} 条"
                "（同编号或同名称已在该企业存在）。请先手工处理这些记录，再执行归位。"
            )

        self.stdout.write(f"  待归位：部门 {dept_left} 行、员工 {emp_left} 行")
        if not apply:
            return

        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE dbo.department SET ENTERPRISE_ID = %s WHERE ENTERPRISE_ID = ''", [code]
            )
            dept_done = cursor.rowcount
            cursor.execute(
                "UPDATE dbo.employee SET ENTERPRISE_ID = %s WHERE ENTERPRISE_ID = ''", [code]
            )
            emp_done = cursor.rowcount
            # 归位后员工与所属部门不在同一企业的情况（部门仍属别家）：只提示，不擅自改
            cursor.execute(
                "SELECT COUNT(*) FROM dbo.employee e JOIN dbo.department d ON d.id = e.depaid "
                "WHERE e.ENTERPRISE_ID <> d.ENTERPRISE_ID"
            )
            mismatched = int(cursor.fetchone()[0])

        self.stdout.write(self.style.SUCCESS(
            f"  已归位：部门 {dept_done} 行、员工 {emp_done} 行 → {code}"
        ))
        if mismatched:
            self.stdout.write(self.style.WARNING(
                f"  注意：仍有 {mismatched} 名员工的部门属于其它企业，请按业务手工调整"
            ))
