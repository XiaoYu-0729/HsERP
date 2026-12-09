"""初始化口径与文件目录阻断回归（09-服务启动 / 04-文件管理）。

覆盖：

1. 种子只剩系统必需数据：``seed_data`` 不再有 ``DEMO_MENUS`` / ``DEMO_TOPBARS``；
2. 文件作用域只内置 ``personal``；系统顶栏「文件管理导航」只留「个人文件」系统项；
3. 所有业务表 ``managed = False``，且 ``docs/sql/sqlserver`` 有对应的建表脚本；
4. 目录是业务前置条件，建不出来就**阻断**：
   * 建号时个人目录失败 → 账号不落库；
   * 建企业时企业目录失败 → 企业不落库；
   * 菜单指向 ``/files`` 时作用域目录失败 → 菜单不落库（整体回滚）；
5. ``enterprise_scope_upgrade --assign-unassigned``：企业不存在 / 唯一键冲突一律拒绝。

    python manage.py shell -c "exec(open('scripts/check_init_and_storage.py', encoding='utf-8').read())"
"""
import uuid
from io import StringIO
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management.base import CommandError
from django.db import transaction

from apps.accounts import services as account_services
from apps.accounts.models import User
from apps.common.exceptions import ServerException
from apps.departments import services as department_services
from apps.departments.models import Department
from apps.enterprises import services as enterprise_services
from apps.enterprises.management.commands.enterprise_scope_upgrade import Command as UpgradeCommand
from apps.enterprises.models import Enterprise
from apps.filestore import directories, scopes
from apps.menus import seed_data
from apps.menus import services as menu_services
from apps.menus.models import Menu, TopBar, TopBarItem

ENT_A = "QA-INIT-A"
PASSED = 0
FAILED = 0


def check(name, ok, detail=""):
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        FAILED += 1
        print(f"  [FAIL] {name}  {detail}")


class Rollback(Exception):
    pass


def make_user(username, role, enterprise):
    user = User(
        id=uuid.uuid4().hex, username=username, nickname=username,
        role=role, enterprise_id=enterprise, work_status="active", is_active=True,
    )
    user.set_unusable_password()
    user.save()
    return user


def expect_error(fn, types=(ServerException,)):
    try:
        fn()
    except types as exc:
        return exc
    except Exception as exc:  # noqa: BLE001 - 其它异常也返回，便于打印
        return exc
    return None


def main():
    with transaction.atomic():
        # ---------------------------------------------------------------- 1
        print("\n1) 种子数据：只剩系统必需内容")
        check("不再有 DEMO_MENUS", not hasattr(seed_data, "DEMO_MENUS"))
        check("不再有 DEMO_TOPBARS", not hasattr(seed_data, "DEMO_TOPBARS"))
        check("库中没有 demo-nav 顶栏",
              not TopBar.objects.filter(code__in=("demo-nav", "report-nav")).exists(),
              str(list(TopBar.objects.filter(code__in=("demo-nav", "report-nav")).values_list("code", flat=True))))

        # ---------------------------------------------------------------- 2
        print("\n2) 文件作用域 / 系统顶栏只保留 personal")
        check("内置作用域只有个人文件页", scopes.PERSONAL_PAGE == "/files/personal",
              scopes.PERSONAL_PAGE)
        check("不再有 PRESET_SCOPES 预置表", not hasattr(scopes, "PRESET_SCOPES"))
        bar = TopBar.objects.filter(code="files-nav").first()
        system_items = list(TopBarItem.objects.filter(topbar=bar, is_system=True).values_list("path", flat=True)) if bar else []
        check("files-nav 系统项只有个人文件", system_items == ["/files/personal"], str(system_items))

        # ---------------------------------------------------------------- 3
        print("\n3) 业务表全部 managed=False，且 SQL 目录有建表脚本")
        business = [
            m for m in apps.get_models()
            if not m._meta.db_table.startswith(("auth_", "django_"))
        ]
        still_managed = [m._meta.db_table for m in business if m._meta.managed]
        check("没有 managed=True 的业务表", not still_managed, str(still_managed))
        sql_dir = Path(settings.BASE_DIR) / "docs" / "sql" / "sqlserver"
        missing = [
            m._meta.db_table for m in business
            if m._meta.db_table.startswith("T_")
            and not any(m._meta.db_table in p.read_text(encoding="utf-8-sig") for p in sql_dir.glob("*.sql"))
        ]
        check("每张 T_* 表都有建表脚本", not missing, str(missing))

        # ---------------------------------------------------------------- 4
        print("\n4) 个人目录创建失败 → 建号被阻断")
        admin = make_user("qa_init_admin", "admin", ENT_A)
        original_folder = account_services._ensure_personal_folder
        original_ensure_ent = account_services._ensure_enterprise

        def boom_folder(user):
            raise ServerException("个人文件目录创建失败，账号未创建，请检查文件存储后重试", code=500)

        account_services._ensure_personal_folder = boom_folder
        account_services._ensure_enterprise = lambda *a, **k: None
        try:
            exc = expect_error(lambda: account_services.register(
                {"username": "qa_init_fail", "nickname": "自检失败号", "enterpriseId": ENT_A}, actor=admin
            ))
            check("建号抛 500", isinstance(exc, ServerException) and exc.code == 500,
                  getattr(exc, "message", str(exc)))
            check("账号未落库", not User.objects.filter(username="qa_init_fail").exists())
        finally:
            account_services._ensure_personal_folder = original_folder
            account_services._ensure_enterprise = original_ensure_ent

        # ---------------------------------------------------------------- 5
        print("\n5) 企业目录创建失败 → 建企业被阻断")
        original_home = directories.enterprise_home

        def boom_home(*args, **kwargs):
            raise OSError("磁盘不可写（自检模拟）")

        directories.enterprise_home = boom_home
        try:
            exc = expect_error(lambda: enterprise_services.create_enterprise(
                {"code": "QA-NO-DIR", "name": "目录失败企业"}
            ))
            check("建企业抛 500", isinstance(exc, ServerException) and exc.code == 500,
                  getattr(exc, "message", str(exc)))
            check("企业未落库", not Enterprise.objects.filter(code="QA-NO-DIR").exists())
        finally:
            directories.enterprise_home = original_home

        # ---------------------------------------------------------------- 6
        print("\n6) 文件页菜单：作用域目录失败 → 菜单保存被阻断")
        original_sync = scopes.sync_route_scopes

        def boom_sync(*args, **kwargs):
            raise OSError("文件作用域目录创建失败（自检模拟）")

        scopes.sync_route_scopes = boom_sync
        try:
            exc = expect_error(lambda: menu_services.create_menu(
                {"name": "QA文件页", "path": "/files/qa-init", "component": "file-manage"}, admin
            ))
            check("保存菜单抛 500", isinstance(exc, ServerException) and exc.code == 500,
                  getattr(exc, "message", str(exc)))
            check("菜单未落库", not Menu.objects.filter(path="/files/qa-init").exists())
        finally:
            scopes.sync_route_scopes = original_sync

        exc = menu_services.create_menu({"name": "QA文件页", "path": "/files/qa-init", "component": "file-manage"}, admin)
        check("目录正常时菜单可保存", exc is not None and Menu.objects.filter(pk=exc.pk).exists())

        # ---------------------------------------------------------------- 7
        print("\n7) 历史孤儿归位：企业不存在 / 唯一键冲突一律拒绝")
        cmd = UpgradeCommand(stdout=StringIO(), stderr=StringIO())
        exc = expect_error(lambda: cmd._assign_unassigned("QA-NOT-EXIST", apply=False, prefix=""), (CommandError,))
        check("企业不存在 → CommandError", isinstance(exc, CommandError), str(exc))

        # 目标企业 + 一条同编号的未归属部门 → 归位会撞 (ENTERPRISE_ID, Number) 唯一索引
        enterprise_services.create_enterprise({"code": ENT_A, "name": "自检企业A"})
        Department.objects.create(
            id=department_services._next_id(),
            number="QA-DUP-1", name="目标企业部门", enterprise_id=ENT_A,
        )
        Department.objects.create(
            id=department_services._next_id(),
            number="QA-DUP-1", name="未归属部门", enterprise_id="",
        )
        exc = expect_error(lambda: cmd._assign_unassigned(ENT_A, apply=False, prefix=""), (CommandError,))
        check("唯一键冲突 → CommandError", isinstance(exc, CommandError), str(exc))
        check("冲突提示含「唯一键冲突」",
              isinstance(exc, CommandError) and "唯一键冲突" in str(exc), str(exc))

        # 企业不在冲突集合里：可以正常归位演练
        enterprise_services.create_enterprise({"code": "QA-INIT-B", "name": "自检企业B"})
        Department.objects.create(
            id=department_services._next_id(),
            number="QA-ORPHAN-1", name="孤儿部门", enterprise_id="",
        )
        cmd._assign_unassigned("QA-INIT-B", apply=True, prefix="")
        moved = Department.objects.filter(number="QA-ORPHAN-1").values_list("enterprise_id", flat=True).first()
        check("孤儿部门归入指定企业", moved == "QA-INIT-B", str(moved))

        raise Rollback()


try:
    main()
except Rollback:
    pass
print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
if FAILED:
    raise SystemExit(1)
