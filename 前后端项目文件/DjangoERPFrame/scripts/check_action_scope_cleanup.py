"""角色操作权限作用域（T_ROLE_ACTION_SCOPE）的删除清理回归。

背景：`SCOPE_KEY` 没有外键——
* ``scope_type='menu'`` 存菜单 id，删菜单必须显式清理；
* ``scope_type='page'`` 存顶栏项路径（导航项整组保存会重建 id，所以用路径），
  顶栏项被删 / 路径改掉后要按「该企业当前可见的路径」清理。

覆盖：
1. 删除菜单（含子菜单）→ 指向它们的 menu 作用域被清除，无关记录保留；
2. 删菜单不影响 page 作用域；
3. 顶栏项整组替换（删掉某个路径）→ 本企业该路径的 page 作用域清除；
4. 仍存在的路径 / 别家企业的同路径记录不受影响；
5. 删除顶栏组 → 本企业页面级作用域一并清除；
6. 存「去 query 的基础路径」的行，只要仍有同基础路径的导航项，就不算失效。

    python manage.py shell -c "exec(open('scripts/check_action_scope_cleanup.py', encoding='utf-8').read())"
"""
import uuid

from django.db import transaction

from apps.accounts.models import Role, User
from apps.menus import services as menu_services
from apps.menus.models import (
    SCOPE_TYPE_MENU,
    SCOPE_TYPE_PAGE,
    Menu,
    RoleActionScope,
    TopBar,
    TopBarItem,
)
from apps.enterprises.models import Enterprise

ENT_A = "QA-SCOPE-A"
ENT_B = "QA-SCOPE-B"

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


def make_user(username, enterprise):
    user = User(
        id=uuid.uuid4().hex, username=username, nickname=username,
        role="admin", enterprise_id=enterprise, work_status="active", is_active=True,
    )
    user.set_unusable_password()
    user.save()
    return user


def make_role(name, code, enterprise):
    return Role.objects.create(
        name=name, code=code, enterprise_id=enterprise, kind="role", actions="add,edit,delete"
    )


def scope(role, scope_type, key, actions="add"):
    return RoleActionScope.objects.create(
        role=role, scope_type=scope_type, scope_key=key, actions=actions
    )


def has(role, scope_type, key) -> bool:
    return RoleActionScope.objects.filter(
        role=role, scope_type=scope_type, scope_key=key
    ).exists()


def main():
    try:
        with transaction.atomic():
            Enterprise.objects.create(code=ENT_A, name="作用域自检A")
            Enterprise.objects.create(code=ENT_B, name="作用域自检B")
            admin_a = make_user("qa_scope_admin_a", ENT_A)
            admin_b = make_user("qa_scope_admin_b", ENT_B)
            role_a = make_role("作用域角色A", "qa-scope-role-a", ENT_A)
            role_b = make_role("作用域角色B", "qa-scope-role-b", ENT_B)

            print("\n1) 删除菜单：清理 menu 作用域")
            parent = menu_services.create_menu({"name": "自检父菜单", "path": "/qa/scope-parent"}, admin_a)
            child = menu_services.create_menu(
                {"name": "自检子菜单", "path": "/qa/scope-child", "parentId": parent.id}, admin_a
            )
            keep_menu = menu_services.create_menu(
                {"name": "保留菜单", "path": "/qa/scope-keep"}, admin_a
            )
            scope(role_a, SCOPE_TYPE_MENU, parent.id)
            scope(role_a, SCOPE_TYPE_MENU, child.id)
            scope(role_a, SCOPE_TYPE_MENU, keep_menu.id)
            scope(role_a, SCOPE_TYPE_PAGE, "/qa/page-x")  # 与菜单无关，应保留

            removed = menu_services.delete_menu(parent, admin_a)
            check("删除数量含子菜单", removed == 2, str(removed))
            check("父菜单作用域已清除", not has(role_a, SCOPE_TYPE_MENU, parent.id))
            check("子菜单作用域已清除", not has(role_a, SCOPE_TYPE_MENU, child.id))
            check("其它菜单作用域保留", has(role_a, SCOPE_TYPE_MENU, keep_menu.id))
            check("page 作用域不受删菜单影响", has(role_a, SCOPE_TYPE_PAGE, "/qa/page-x"))
            check("菜单确实已删除", not Menu.objects.filter(pk__in=[parent.pk, child.pk]).exists())

            print("\n2) 顶栏项替换：清理失效的 page 作用域")
            bar_a = TopBar.objects.create(name="自检顶栏A", code="qa-scope-bar-a", enterprise_id=ENT_A)
            bar_b = TopBar.objects.create(name="自检顶栏B", code="qa-scope-bar-b", enterprise_id=ENT_B)
            TopBarItem.objects.create(
                topbar=bar_a, title="页面X", path="/qa/page-x", sort=1, enterprise_id=ENT_A
            )
            TopBarItem.objects.create(
                topbar=bar_a, title="页面Y", path="/qa/page-y", sort=2, enterprise_id=ENT_A
            )
            TopBarItem.objects.create(
                topbar=bar_b, title="页面X", path="/qa/page-x", sort=1, enterprise_id=ENT_B
            )
            # B 企业也有 /qa/page-x，A 删项不应影响 B 角色的同名配置
            scope(role_b, SCOPE_TYPE_PAGE, "/qa/page-x")
            scope(role_a, SCOPE_TYPE_PAGE, "/qa/page-y")

            # 整组替换：只保留 page-y，删掉 page-x
            menu_services.replace_topbar_items(
                bar_a, [{"title": "页面Y", "path": "/qa/page-y"}], admin_a
            )
            check("被删导航项的 page 作用域已清除", not has(role_a, SCOPE_TYPE_PAGE, "/qa/page-x"))
            check("仍存在的导航项作用域保留", has(role_a, SCOPE_TYPE_PAGE, "/qa/page-y"))
            check("别家企业同路径配置保留", has(role_b, SCOPE_TYPE_PAGE, "/qa/page-x"))

            print("\n3) 基础路径形态不被误删")
            TopBarItem.objects.create(
                topbar=bar_a, title="文件页", path="/qa/page-f", sort=3, enterprise_id=ENT_A
            )
            scope(role_a, SCOPE_TYPE_PAGE, "/qa/page-f")
            menu_services.replace_topbar_items(
                bar_a,
                [
                    {"title": "页面Y", "path": "/qa/page-y"},
                    {"title": "文件页", "path": "/qa/page-f"},
                ],
                admin_a,
            )
            check("同基础路径的记录保留", has(role_a, SCOPE_TYPE_PAGE, "/qa/page-f"))

            print("\n4) 删除顶栏组：页面级作用域一并清理")
            check("删除前 /qa/page-y 记录存在", has(role_a, SCOPE_TYPE_PAGE, "/qa/page-y"))
            menu_services.delete_topbar(bar_a, admin_a)
            check("顶栏组已删除", not TopBar.objects.filter(pk=bar_a.pk).exists())
            check("组内路径的 page 作用域已清除", not has(role_a, SCOPE_TYPE_PAGE, "/qa/page-y"))
            check("组内基础路径记录已清除", not has(role_a, SCOPE_TYPE_PAGE, "/qa/page-f"))
            check("别家企业配置仍未受影响", has(role_b, SCOPE_TYPE_PAGE, "/qa/page-x"))

            print("\n5) 种子剪枝下线系统菜单：同样清理")
            real_ids = set(
                Menu.objects.filter(menu_type="system").values_list("id", flat=True)
            )
            tmp_menu = Menu.objects.create(
                name="临时系统菜单", path="/qa/tmp-sys", menu_type="system"
            )
            scope(role_a, SCOPE_TYPE_MENU, tmp_menu.id)
            from apps.menus.seed_data import _prune_system_menus

            _prune_system_menus(keep_ids=real_ids)
            check("下线系统菜单已删除", not Menu.objects.filter(pk=tmp_menu.pk).exists())
            check(
                "下线系统菜单的作用域已清除",
                not has(role_a, SCOPE_TYPE_MENU, tmp_menu.id),
            )

            raise Rollback()
    except Rollback:
        pass

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
