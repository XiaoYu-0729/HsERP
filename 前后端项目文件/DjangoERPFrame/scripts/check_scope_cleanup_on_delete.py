"""删除「文件管理页」菜单 / 顶栏项时，作用域清理是否正确（含失败降级）。

覆盖两类场景：

A. **正常清理**（关联关系准确、不误删）
   A1 删除 `file-manage` 菜单 → `T_FILE_SCOPE` 行与磁盘目录都消失；
   A2 删除非文件管理页菜单 → 作用域集合不变；
   A3 删除菜单但同路径仍被顶栏项引用 → **保留**（仍有效，不能误删）；
   A4 整组替换顶栏项 / 删除整个顶栏组 → 清理，且组内仍在用的不受影响；
   A5 菜单改路径 → 旧路径清理、新路径生成；
   A6 个人文件容器全程保留（记录 + 目录）。

B. **清理失败只记日志**（不阻断菜单删除主流程）
   B1 磁盘目录删不掉（模拟 rmtree 抛 OSError）→ 菜单照删、记录保留、error 日志清晰；
   B2 记录删除失败 → 不抛异常、目录已删、记 error 日志；
   B3 清理整体抛异常 → `delete_menu` 仍正常返回。

    python manage.py shell -c "exec(open('scripts/check_scope_cleanup_on_delete.py', encoding='utf-8').read())"
"""
import logging
import shutil
import uuid
from unittest import mock

from django.db import connection

from apps.accounts.models import User
from apps.enterprises import services as enterprise_services
from apps.filestore import directories, scopes
from apps.filestore.models import FileScope
from apps.menus import services as menu_services
from apps.menus.models import Menu, TopBar

CODE = "QA-SCOPE-DEL"
NAME = "作用域清理自检"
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


def cleanup() -> None:
    with connection.cursor() as c:
        c.execute(
            "DELETE FROM T_MENU_TOPBAR_ITEM WHERE TOPBAR_ID IN "
            "(SELECT id FROM T_MENU_TOPBAR WHERE ENTERPRISE_ID = %s)",
            [CODE],
        )
        c.execute("DELETE FROM T_MENU_TOPBAR WHERE ENTERPRISE_ID = %s", [CODE])
        c.execute("DELETE FROM T_MENU_ITEM WHERE ENTERPRISE_ID = %s", [CODE])
        c.execute("DELETE FROM T_FILE_SCOPE WHERE enterprise_id = %s", [CODE])
        c.execute("DELETE FROM T_FILE_PERSONAL WHERE enterprise_code = %s", [CODE])
        c.execute("DELETE FROM T_ACCOUNT_USER WHERE ENTERPRISE_ID = %s", [CODE])
        c.execute("DELETE FROM sys_companyinfo WHERE companyid = %s", [CODE])
    directories.reset_cache()
    scopes._sync_cache.clear()


def scope_row(page):
    return FileScope.objects.filter(enterprise_id=CODE, path=page).first()


def scope_dir(page):
    row = scope_row(page)
    if not row:
        return None
    return directories.enterprise_home(CODE, NAME, create=False) / row.dir_name


def scope_paths():
    return set(FileScope.objects.filter(enterprise_id=CODE).values_list("path", flat=True))


class CaptureLog(logging.Handler):
    """收集 ERROR 日志文本，用于验证「失败时记录了清晰的错误日志」。"""

    def __init__(self):
        super().__init__(level=logging.ERROR)
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def main():
    print("\n0) 准备企业 + 管理员 + 个人文件容器")
    cleanup()
    directories.ensure_storage()
    enterprise_services.create_enterprise({"code": CODE, "name": NAME})
    user = User(
        id=uuid.uuid4().hex, username="qa_scope_del", nickname="清理自检",
        role="admin", enterprise_id=CODE, work_status="active", is_active=True,
    )
    user.set_unusable_password()
    user.save()
    scopes.scope_root_for_enterprise(CODE, scopes.PERSONAL_PAGE)
    personal_row = scope_row(scopes.PERSONAL_PAGE)
    personal_dir = directories.enterprise_home(CODE, NAME, create=False) / personal_row.dir_name
    check("个人文件容器已就绪", personal_dir.is_dir(), personal_dir.name)

    # ================================================================ A
    print("\nA1) 删除 file-manage 菜单 → 记录与目录一起清理")
    menu = menu_services.create_menu(
        {"name": "自检文件页", "path": "/qa-del-page", "component": "file-manage"}, user
    )
    d = scope_dir("/qa-del-page")
    check("作用域已生成（行 + 目录）", scope_row("/qa-del-page") is not None and bool(d) and d.is_dir())
    menu_services.delete_menu(Menu.objects.get(pk=menu.pk), user)
    check("T_FILE_SCOPE 行已删除", scope_row("/qa-del-page") is None)
    check("磁盘目录已删除", not (d and d.exists()), str(d))
    check("企业根仍存在", directories.enterprise_home(CODE, NAME, create=False).is_dir())

    print("\nA2) 删除非文件管理页菜单 → 作用域集合不变")
    before = scope_paths()
    plain = menu_services.create_menu(
        {"name": "普通页", "path": "/qa-plain", "component": "profile"}, user
    )
    menu_services.delete_menu(Menu.objects.get(pk=plain.pk), user)
    check("作用域集合不变", scope_paths() == before, f"{before} -> {scope_paths()}")
    check("普通页从未生成作用域", "/qa-plain" not in scope_paths())

    print("\nA3) 同路径仍被顶栏项引用 → 保留（不误删）")
    bar = menu_services.create_topbar({"name": "自检顶栏", "code": "qa-scope-del-bar"}, user)
    menu_services.replace_topbar_items(
        bar, [{"title": "共用页", "path": "/qa-shared", "component": "file-manage"}], actor=user
    )
    shared = menu_services.create_menu(
        {"name": "共用页菜单", "path": "/qa-shared", "component": "file-manage"}, user
    )
    shared_dir = scope_dir("/qa-shared")
    check("共用页作用域已生成", scope_row("/qa-shared") is not None and shared_dir.is_dir())
    menu_services.delete_menu(Menu.objects.get(pk=shared.pk), user)
    check("顶栏项仍在引用 → 记录保留", scope_row("/qa-shared") is not None)
    check("顶栏项仍在引用 → 目录保留", shared_dir.is_dir())

    print("\nA4) 整组替换去掉项 / 删除整个顶栏组 → 清理")
    menu_services.replace_topbar_items(
        bar,
        [
            {"title": "共用页", "path": "/qa-shared", "component": "file-manage"},
            {"title": "顶栏独有页", "path": "/qa-bar-only", "component": "file-manage"},
        ],
        actor=user,
    )
    bar_dir = scope_dir("/qa-bar-only")
    check("顶栏独有页作用域已生成", scope_row("/qa-bar-only") is not None and bar_dir.is_dir())
    menu_services.replace_topbar_items(
        bar, [{"title": "共用页", "path": "/qa-shared", "component": "file-manage"}], actor=user
    )
    check("整组替换后独有页记录已清理", scope_row("/qa-bar-only") is None)
    check("整组替换后独有页目录已清理", not (bar_dir and bar_dir.exists()))
    check("仍在组内的共用页未被误删", scope_row("/qa-shared") is not None)

    menu_services.delete_topbar(TopBar.objects.get(pk=bar.pk), user)
    check("删组后共用页记录已清理", scope_row("/qa-shared") is None)
    check("删组后共用页目录已清理", not (shared_dir and shared_dir.exists()))
    check("个人容器未受影响", scope_row(scopes.PERSONAL_PAGE) is not None and personal_dir.is_dir())

    print("\nA5) 菜单改路径 → 旧路径清理、新路径生成")
    moved = menu_services.create_menu(
        {"name": "移动前", "path": "/qa-move-old", "component": "file-manage"}, user
    )
    old_dir = scope_dir("/qa-move-old")
    menu_services.update_menu(Menu.objects.get(pk=moved.pk), {"path": "/qa-move-new"}, user)
    check("旧路径记录已清理", scope_row("/qa-move-old") is None)
    check("旧路径目录已清理", not (old_dir and old_dir.exists()))
    new_dir = scope_dir("/qa-move-new")
    check("新路径记录已生成", scope_row("/qa-move-new") is not None)
    check("新路径目录已生成", bool(new_dir) and new_dir.is_dir())

    print("\nA6) 个人文件容器全程保留")
    check("个人文件记录保留", scope_row(scopes.PERSONAL_PAGE) is not None)
    check("个人文件目录保留", personal_dir.is_dir())

    # ================================================================ B
    print("\nB1) 磁盘目录删不掉 → 菜单照删、记录保留、error 日志清晰")
    log = CaptureLog()
    scopes_logger = logging.getLogger("apps.filestore.scopes")
    scopes_logger.addHandler(log)
    try:
        bad = menu_services.create_menu(
            {"name": "删不掉的目录", "path": "/qa-locked", "component": "file-manage"}, user
        )
        locked_dir = scope_dir("/qa-locked")
        check("目录已生成", locked_dir.is_dir())
        with mock.patch(
            "apps.filestore.scopes.shutil.rmtree",
            side_effect=OSError("文件被占用（自检模拟）"),
        ):
            menu_services.delete_menu(Menu.objects.get(pk=bad.pk), user)
        check("菜单仍被删除（主流程不受影响）", not Menu.objects.filter(path="/qa-locked").exists())
        check("T_FILE_SCOPE 记录保留待人工处理", scope_row("/qa-locked") is not None)
        check("磁盘目录仍在（未被强删）", locked_dir.is_dir())
        errs = [m for m in log.messages if "清理失败" in m and "保留" in m]
        check("记录了清晰的 error 日志", bool(errs), (errs or [""])[0][:100])
        check(
            "日志含企业 / 路径 / 原因",
            bool(errs) and CODE in errs[0] and "/qa-locked" in errs[0] and "占用" in errs[0],
            (errs or [""])[0][:140],
        )
    finally:
        scopes_logger.removeHandler(log)

    print("\nB2) 记录删除失败 → 不抛异常、目录已删、记 error 日志")
    log2 = CaptureLog()
    scopes_logger.addHandler(log2)
    try:
        bad2 = menu_services.create_menu(
            {"name": "记录删不掉", "path": "/qa-rowfail", "component": "file-manage"}, user
        )
        d2 = scope_dir("/qa-rowfail")
        real_manager = FileScope.objects

        class BoomQS:
            """包装真实 QuerySet，只让 `.delete()` 失败，其它方法照常可用。"""

            def __init__(self, real):
                self._real = real

            def delete(self):
                raise RuntimeError("记录删除失败（自检模拟）")

            def __getattr__(self, name):
                return getattr(self._real, name)

        class BoomManager:
            """只替换 `FileScope.objects.filter(...)` 的返回值，查询照常走真 Manager。"""

            def filter(self, *args, **kwargs):
                return BoomQS(real_manager.filter(*args, **kwargs))

            def __getattr__(self, name):
                return getattr(real_manager, name)

        with mock.patch("apps.filestore.scopes.FileScope.objects", BoomManager()):
            menu_services.delete_menu(Menu.objects.get(pk=bad2.pk), user)
        check("菜单仍被删除", not Menu.objects.filter(path="/qa-rowfail").exists())
        check("磁盘目录已删除", not (d2 and d2.exists()))
        check(
            "记录了记录删除失败的 error 日志",
            any("T_FILE_SCOPE" in m and "删除失败" in m for m in log2.messages),
            str(log2.messages[:1]),
        )
    finally:
        scopes_logger.removeHandler(log2)

    print("\nB3) 清理整体抛异常 → delete_menu 仍成功")
    bad3 = menu_services.create_menu(
        {"name": "清理异常", "path": "/qa-boom", "component": "file-manage"}, user
    )
    with mock.patch(
        "apps.filestore.scopes.purge_scopes_for_pages",
        side_effect=RuntimeError("清理炸了（自检模拟）"),
    ):
        count = menu_services.delete_menu(Menu.objects.get(pk=bad3.pk), user)
    check("删除返回正常计数", count == 1, str(count))
    check("菜单已被删除", not Menu.objects.filter(path="/qa-boom").exists())

    # ================================================================ 收尾
    print("\n清理自检数据")
    for menu_obj in list(Menu.objects.filter(enterprise_id=CODE)):
        try:
            menu_services.delete_menu(menu_obj, user)
        except Exception:  # noqa: BLE001
            pass
    home = directories.enterprise_home(CODE, NAME, create=False)
    for row in FileScope.objects.filter(enterprise_id=CODE).exclude(kind="personal"):
        target = home / row.dir_name
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        FileScope.objects.filter(id=row.id).delete()
    cleanup()
    if home.is_dir():
        shutil.rmtree(home, ignore_errors=True)

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
