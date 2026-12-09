"""企业数据清理与重置（可重复执行；默认只报告，不删任何东西）。

    python manage.py reset_enterprise_data                    # 只报告（dry-run）
    python manage.py reset_enterprise_data --apply            # 执行
    python manage.py reset_enterprise_data --apply --include-users --include-logs

分两段，顺序即执行顺序（先子表后主表，避免残留引用）：

**A. 脏数据（关联的企业已不在 `sys_companyinfo`）**
   按「企业编号列」扫描所有带企业维度的表，凡是编号不在现存企业列表里的行，逐表删除：
   角色/用户 / 文件作用域 / 文件锚点 / 菜单 / 顶栏组与项 / AI 会话与消息 / 部门归属。

**B. 保留企业的自定义内容（默认 HsERP-001、ERP-DEMO）**
   * 菜单：只删 `MENU_TYPE='custom'`，**系统菜单（seed）一律不动**；
   * 顶栏：只删 `IS_SYSTEM=0` 的组与项，系统组/系统项一律不动；
   * 角色：只删 `BUILTIN=0` 的自定义角色（内置权限项 `kind='permission'` 不动）；
   * AI：清掉会话与消息（余额需 `--include-balance` 才动）。

**C. 需要显式开关才会动的（默认全部保留）**
   `--include-users`   删除保留企业下的非超管账号（superuser 永不删）
   `--include-logs`    清空登录日志与操作日志
   `--include-files`   清空文件作用域行与个人锚点，并删除磁盘上的作用域目录
   `--include-balance` AI 余额清零（删余额行）

保护措施：
* `sys_companyinfo` 永不删；`KEEP_CODES` 里的企业行永不删；
* 系统菜单 / 系统顶栏组 / 系统顶栏项 / 内置角色 / superuser 账号永不删；
* 任何删除前先整表备份到 `D:\\HsERP_FIle\\_reset_backup_<时间戳>\\`（`--no-backup` 可关）；
* 全部删除在**一个事务**里完成，失败整体回滚；重复执行第二次应为「0 行可删」。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import connection, transaction

KEEP_CODES = ("HsERP-001", "ERP-DEMO")
PRESET_SCOPES = ("/files/personal",)
BACKUP_ROOT = Path(r"D:\HsERP_FIle")

#: 主键列名（默认都是 id；保留该映射以便后续特殊表扩展）
PK_COLUMNS: dict[str, str] = {}


def _pk(table: str) -> str:
    return PK_COLUMNS.get(table, "id")


#: (表名, 企业维度列)
SCOPED_TABLES = (
    ("T_ACCOUNT_ROLE", "ENTERPRISE_ID"),
    ("T_ACCOUNT_USER", "ENTERPRISE_ID"),
    ("T_AI_BALANCE", "enterprise_id"),
    ("T_AI_CONVERSATION", "enterprise_id"),
    ("T_FILE_PERSONAL", "enterprise_code"),
    ("T_FILE_SCOPE", "enterprise_id"),
    ("T_MENU_ITEM", "enterprise_id"),
    ("T_MENU_TOPBAR", "enterprise_id"),
    ("T_MENU_TOPBAR_ITEM", "ENTERPRISE_ID"),
    ("T_SYS_LOGIN_LOG", "enterprise_id"),
    ("T_SYS_OPERATION_LOG", "enterprise_id"),
)


def _q(sql, params=()) -> list:
    with connection.cursor() as cursor:
        cursor.execute(sql, list(params))
        return cursor.fetchall()


def _one(sql, params=()):
    rows = _q(sql, params)
    return rows[0][0] if rows else None


def _in_clause(values) -> tuple[str, list]:
    values = list(values)
    if not values:
        return "(NULL)", []
    return "(" + ",".join(["%s"] * len(values)) + ")", values


class Command(BaseCommand):
    help = "清理已不存在企业的脏数据，并把保留企业重置为初始化状态（默认只报告）"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="真正执行（不加则只报告）")
        parser.add_argument("--keep", default=",".join(KEEP_CODES), help="要保留并重置的企业编号")
        parser.add_argument("--include-users", action="store_true", help="删除保留企业下的非超管账号")
        parser.add_argument("--include-logs", action="store_true", help="清空登录/操作日志")
        parser.add_argument("--include-files", action="store_true", help="清空文件作用域与个人锚点（含磁盘目录）")
        parser.add_argument("--include-balance", action="store_true", help="清空 AI 余额")
        parser.add_argument("--no-backup", action="store_true", help="不写备份（不推荐）")

    # ------------------------------------------------------------------ 盘点
    def _plan(self, keep: set[str], opts: dict) -> dict:
        existing = {row[0] for row in _q("SELECT companyid FROM sys_companyinfo")}
        dirty = sorted({code for code in self._all_codes() if code and code not in existing})

        plan: dict[str, dict] = {"keep": keep, "existing": sorted(existing), "dirty_codes": dirty,
                                 "action": {}, "files": []}

        def put(category: str, table: str, ids: list[str]):
            plan["action"].setdefault(category, {}).setdefault(table, [])
            plan["action"][category][table].extend(ids)

        # A. 脏数据：所有带企业维度的表
        for table, column in SCOPED_TABLES:
            if dirty:
                clause, params = _in_clause(dirty)
                ids = [r[0] for r in _q(f"SELECT [{_pk(table)}] FROM [{table}] WHERE [{column}] IN {clause}", params)]
                if ids:
                    put("A.脏数据（企业已不存在）", table, ids)

        # B. 保留企业的自定义内容
        kc, kp = _in_clause(keep)
        custom_menus = [r[0] for r in _q(
            f"SELECT {_pk('T_MENU_ITEM')} FROM T_MENU_ITEM WHERE MENU_TYPE = 'custom' AND enterprise_id IN {kc}", kp)]
        put("B.自定义菜单", "T_MENU_ITEM", custom_menus)

        custom_bars = [r[0] for r in _q(
            f"SELECT {_pk('T_MENU_TOPBAR')} FROM T_MENU_TOPBAR WHERE IS_SYSTEM = 0 AND enterprise_id IN {kc}", kp)]
        put("B.自定义顶栏组", "T_MENU_TOPBAR", custom_bars)
        custom_items = [r[0] for r in _q(
            f"SELECT {_pk('T_MENU_TOPBAR_ITEM')} FROM T_MENU_TOPBAR_ITEM WHERE IS_SYSTEM = 0 AND ENTERPRISE_ID IN {kc}", kp)]
        if custom_bars:
            bc, bp = _in_clause(custom_bars)
            custom_items += [r[0] for r in _q(
                f"SELECT {_pk('T_MENU_TOPBAR_ITEM')} FROM T_MENU_TOPBAR_ITEM WHERE TOPBAR_ID IN {bc}", bp)]
        put("B.自定义顶栏项", "T_MENU_TOPBAR_ITEM", sorted(set(custom_items)))

        custom_roles = [r[0] for r in _q(
            f"SELECT {_pk('T_ACCOUNT_ROLE')} FROM T_ACCOUNT_ROLE WHERE BUILTIN = 0 AND enterprise_id IN {kc}", kp)]
        put("B.自定义角色", "T_ACCOUNT_ROLE", custom_roles)

        conv = [r[0] for r in _q(
            f"SELECT {_pk('T_AI_CONVERSATION')} FROM T_AI_CONVERSATION WHERE enterprise_id IN {kc}", kp)]
        put("B.AI 会话", "T_AI_CONVERSATION", conv)

        # C. 显式开关
        if opts["include_users"]:
            ids = [r[0] for r in _q(
                f"SELECT {_pk('T_ACCOUNT_USER')} FROM T_ACCOUNT_USER WHERE enterprise_id IN {kc} AND ROLE <> 'superuser'", kp)]
            put("C.用户（--include-users）", "T_ACCOUNT_USER", ids)
        if opts["include_logs"]:
            for table in ("T_SYS_LOGIN_LOG", "T_SYS_OPERATION_LOG"):
                ids = [r[0] for r in _q(f"SELECT [{_pk(table)}] FROM [{table}]")]
                put("C.日志（--include-logs）", table, ids)
        if opts["include_files"]:
            # 个人锚点全部清掉
            ids = [r[0] for r in _q(
                f"SELECT [{_pk('T_FILE_PERSONAL')}] FROM T_FILE_PERSONAL WHERE enterprise_code IN {kc}", kp)]
            put("C.文件绑定（--include-files）", "T_FILE_PERSONAL", ids)
            # 预置作用域（个人文件容器）是系统派生数据，**保留行**；
            # 只删管理员自定义的页面作用域（这些才是「自定义内容」）
            pc, pp = _in_clause(PRESET_SCOPES)
            ids = [r[0] for r in _q(
                f"SELECT [{_pk('T_FILE_SCOPE')}] FROM T_FILE_SCOPE "
                f"WHERE enterprise_id IN {kc} AND [path] NOT IN {pc}", kp + pp)]
            put("C.自定义作用域（--include-files）", "T_FILE_SCOPE", ids)
            # 磁盘：清空这些企业的每个作用域目录**内容**（目录本身保留，启动自检才不会反复重建）
            plan["files"] = [str(r[0]) for r in _q(
                f"SELECT DIR_NAME FROM T_FILE_SCOPE WHERE enterprise_id IN {kc}", kp)]
        if opts["include_balance"]:
            ids = [r[0] for r in _q(f"SELECT {_pk('T_AI_BALANCE')} FROM T_AI_BALANCE WHERE enterprise_id IN {kc}", kp)]
            put("C.AI 余额（--include-balance）", "T_AI_BALANCE", ids)

        return plan

    @staticmethod
    def _all_codes() -> set[str]:
        codes: set[str] = set()
        for table, column in SCOPED_TABLES:
            for (value,) in _q(f"SELECT DISTINCT [{column}] FROM [{table}]"):
                if value:
                    codes.add(str(value).strip())
        return codes

    # ------------------------------------------------------------------ 报告
    def _report(self, plan: dict) -> int:
        self.stdout.write(f"现存企业：{plan['existing']}")
        self.stdout.write(f"保留并重置：{sorted(plan['keep'])}")
        self.stdout.write(f"待清理的孤儿企业编号：{plan['dirty_codes'] or '无'}")
        total = 0
        for category, tables in plan["action"].items():
            self.stdout.write(self.style.WARNING(f"\n[{category}]"))
            for table, ids in tables.items():
                self.stdout.write(f"  {table:<24} {len(ids):>6} 行")
                total += len(ids)
        # 连带删除（子表）：角色授权、会话消息
        role_ids = set(plan["action"].get("A.脏数据（企业已不存在）", {}).get("T_ACCOUNT_ROLE", []))
        role_ids.update(plan["action"].get("B.自定义角色", {}).get("T_ACCOUNT_ROLE", []))
        if role_ids:
            clause, params = _in_clause(role_ids)
            self.stdout.write(self.style.WARNING("\n[连带动] 角色相关的授权记录"))
            for table, column in (("T_ROLE_MENU", "role_id"), ("T_ROLE_ACTION_SCOPE", "role_id"),
                                  ("T_ROLE_TOPBAR_ITEM", "role_id")):
                count = _one(f"SELECT COUNT(*) FROM [{table}] WHERE [{column}] IN {clause}", params)
                self.stdout.write(f"  {table:<24} {count:>6} 行")
                total += count
        conv_ids = plan["action"].get("B.AI 会话", {}).get("T_AI_CONVERSATION", [])
        if conv_ids:
            clause, params = _in_clause(conv_ids)
            count = _one(f"SELECT COUNT(*) FROM T_AI_MESSAGE WHERE conversation_id IN {clause}", params)
            self.stdout.write(self.style.WARNING("\n[连带动] AI 消息"))
            self.stdout.write(f"  {'T_AI_MESSAGE':<24} {count:>6} 行")
            total += count

        if plan["files"]:
            self.stdout.write(self.style.WARNING(f"\n[磁盘目录] {len(plan['files'])} 个作用域目录待删"))
        self.stdout.write(f"\n合计待删：{total} 行（含连带）")
        return total

    # ------------------------------------------------------------------ 备份
    def _backup(self, tables: set[str]) -> Path:
        """把「即将被删的表」整表导出成 JSON（结构 + 全部行），便于回滚核对。"""
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = BACKUP_ROOT / f"_reset_backup_{stamp}"
        target.mkdir(parents=True, exist_ok=True)
        for table in sorted(tables):
            with connection.cursor() as cursor:
                cursor.execute(f"SELECT * FROM [{table}]")
                columns = [col[0] for col in cursor.description]
                rows = cursor.fetchall()
            payload = [
                {name: (None if value is None else str(value)) for name, value in zip(columns, row)}
                for row in rows
            ]
            (target / f"{table}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
            )
        return target

    # ------------------------------------------------------------------ 执行
    def handle(self, *args, **options):
        keep = {c.strip() for c in str(options["keep"]).split(",") if c.strip()}
        plan = self._plan(keep, options)
        total = self._report(plan)
        if not options["apply"]:
            self.stdout.write(self.style.NOTICE("\n这是预演（dry-run）：不加 --apply 不会删除任何东西"))
            return
        if total == 0 and not plan["files"]:
            self.stdout.write(self.style.SUCCESS("\n没有需要清理的数据（已经是初始化状态）"))
            return

        tables = {t for tables in plan["action"].values() for t in tables}
        if not options["no_backup"] and tables:
            target = self._backup(tables)
            self.stdout.write(self.style.NOTICE(f"\n已备份到：{target}"))

        with transaction.atomic():
            self._delete(plan)
        self.stdout.write(self.style.SUCCESS(f"\n完成：删除 {total} 行"))
        # 磁盘目录放在**事务提交之后**：数据库回滚时不应该已经把文件删掉
        if plan["files"]:
            self._delete_files(plan["keep"], plan["files"])

    #: 单条语句最多带多少个参数（SQL Server 上限 2100，留余量）
    BATCH = 500

    def _delete_where(self, table: str, column: str, ids) -> int:
        """按 id/列 分批删除（避免 IN 里塞几千个参数触发 07002）。"""
        values = sorted({str(v) for v in ids if v is not None})
        deleted = 0
        for offset in range(0, len(values), self.BATCH):
            chunk = values[offset: offset + self.BATCH]
            clause, params = _in_clause(chunk)
            with connection.cursor() as cursor:
                cursor.execute(f"DELETE FROM [{table}] WHERE [{column}] IN {clause}", params)
                deleted += cursor.rowcount or 0
        return deleted

    def _update_where(self, table: str, set_sql: str, column: str, ids) -> int:
        values = sorted({str(v) for v in ids if v is not None})
        updated = 0
        for offset in range(0, len(values), self.BATCH):
            chunk = values[offset: offset + self.BATCH]
            clause, params = _in_clause(chunk)
            with connection.cursor() as cursor:
                cursor.execute(f"UPDATE [{table}] SET {set_sql} WHERE [{column}] IN {clause}", params)
                updated += cursor.rowcount or 0
        return updated

    def _delete(self, plan: dict) -> None:
        # 顺序：角色授权 → 顶栏子表 → 菜单授权/菜单 → 会话消息 → 用户引用 → 其余表
        actions = plan["action"]
        role_ids = set(actions.get("A.脏数据（企业已不存在）", {}).get("T_ACCOUNT_ROLE", []))
        role_ids.update(actions.get("B.自定义角色", {}).get("T_ACCOUNT_ROLE", []))
        if role_ids:
            # 先断开用户对自定义角色的引用（外键，必须置 NULL 而不是空串）
            self._update_where("T_ACCOUNT_USER", "CUSTOM_ROLE_ID = NULL", "CUSTOM_ROLE_ID", role_ids)
            for table in ("T_ROLE_MENU", "T_ROLE_TOPBAR_ITEM", "T_ROLE_ACTION_SCOPE"):
                self._delete_where(table, "role_id", role_ids)

        conv_ids = set(actions.get("B.AI 会话", {}).get("T_AI_CONVERSATION", []))
        if conv_ids:
            self._delete_where("T_AI_MESSAGE", "conversation_id", conv_ids)

        topbar_items = set(actions.get("B.自定义顶栏项", {}).get("T_MENU_TOPBAR_ITEM", []))
        topbar_items.update(actions.get("A.脏数据（企业已不存在）", {}).get("T_MENU_TOPBAR_ITEM", []))
        topbar_groups = set(actions.get("B.自定义顶栏组", {}).get("T_MENU_TOPBAR", []))
        topbar_groups.update(actions.get("A.脏数据（企业已不存在）", {}).get("T_MENU_TOPBAR", []))
        if topbar_groups:
            self._delete_where("T_MENU_TOPBAR_ITEM", "TOPBAR_ID", topbar_groups)
        if topbar_items:
            self._delete_where("T_MENU_TOPBAR_ITEM", "id", topbar_items)
        if topbar_groups:
            self._delete_where("T_MENU_TOPBAR", "id", topbar_groups)

        menu_ids = set(actions.get("A.脏数据（企业已不存在）", {}).get("T_MENU_ITEM", []))
        menu_ids.update(actions.get("B.自定义菜单", {}).get("T_MENU_ITEM", []))
        if menu_ids:
            self._delete_where("T_ROLE_MENU", "menu_id", menu_ids)
            self._delete_where("T_MENU_ITEM", "id", menu_ids)

        user_ids = set(actions.get("C.用户（--include-users）", {}).get("T_ACCOUNT_USER", []))
        user_ids.update(actions.get("A.脏数据（企业已不存在）", {}).get("T_ACCOUNT_USER", []))
        if user_ids:
            self._delete_where("T_USER_REF", "USER_ID", user_ids)

        order = ("T_AI_CONVERSATION", "T_AI_BALANCE", "T_FILE_PERSONAL", "T_FILE_SCOPE",
                 "T_ACCOUNT_USER", "T_ACCOUNT_ROLE",
                 "T_SYS_LOGIN_LOG", "T_SYS_OPERATION_LOG")
        for table in order:
            ids: list[str] = []
            for category in actions.values():
                ids.extend(category.get(table, []))
            if not ids:
                continue
            self._delete_where(table, _pk(table), ids)

    def _delete_files(self, keep: set[str], dir_names: list[str]) -> None:
        """清空各作用域目录里的**内容**（目录本身保留）。

        只删企业根的直接子目录下的内容，不碰企业根与 `.enterprise`；
        目录保留是为了让启动自检（`_ensure_enterprise_storage`）不再反复重建，
        重复执行时这里就是「没有东西可清」。
        """
        import shutil

        from apps.filestore import directories

        removed = skipped = 0
        for code in sorted(keep):
            try:
                home = directories.enterprise_home(code, "", create=False)
            except Exception:  # noqa: BLE001
                continue
            if not home.is_dir():
                continue
            for name in dir_names:
                target = home / name
                if len(name) != 32 or not target.is_dir() or target.parent != home:
                    skipped += 1
                    continue
                for entry in list(target.iterdir()):
                    try:
                        if entry.is_dir():
                            shutil.rmtree(entry)
                        else:
                            entry.unlink()
                        removed += 1
                    except OSError:
                        skipped += 1
        self.stdout.write(f"  （磁盘：清空 {removed} 项内容，跳过 {skipped} 项）")
