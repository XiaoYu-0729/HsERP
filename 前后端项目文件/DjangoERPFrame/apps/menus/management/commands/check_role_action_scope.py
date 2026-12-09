"""自检：角色「按菜单项细分的操作权限」是否按预期解析。

只跑纯计算，不动演示数据（临时角色 / 用户 / 记录用完即删）。

    python manage.py check_role_action_scope
"""
from __future__ import annotations

import time

from django.core.management.base import BaseCommand
from django.db import connection

from apps.accounts import permissions, services
from apps.accounts.models import Role, User
from apps.common.exceptions import BadRequest
from apps.menus import role_menu
from apps.menus.models import Menu, RoleActionScope, TopBar, TopBarItem

TAG = "qa_scope_check"


class Command(BaseCommand):
    help = "自检角色操作权限（页面级 → 菜单级 → 全局默认）的解析结果"

    def handle(self, *args, **options):
        admin = User.objects.get(username="admin")
        self._cleanup()  # 先清上一次的残留，再建本次的临时菜单
        dept = Menu.objects.filter(path="/system/department").first()
        emp = Menu.objects.filter(path="/system/employee").first()
        center = Menu.objects.filter(path="/demo/form").first()
        dashboard = Menu.objects.filter(path="/dashboard").first()
        profile = Menu.objects.filter(path="/profile").first()
        # 演示菜单/顶栏已从种子里下架：自检临时建一套「示例中心 + 顶栏」用（跑完删掉）
        if center is None and dept and emp:
            suffix = str(int(time.time()))[-6:]
            act_bar = TopBar.objects.create(
                name=f"QA权限导航{suffix}", code=f"qa-act-nav-{suffix}",
                description="自检临时顶栏", is_system=False, enterprise_id=admin.enterprise_id,
            )
            for index, (title, path) in enumerate(
                (("表单示例", "/demo/form"), ("表格示例", "/demo/table"))
            ):
                TopBarItem.objects.create(
                    topbar=act_bar, level=1, title=title, path=path, sort=index,
                    is_system=False, enterprise_id=admin.enterprise_id,
                )
            center = Menu.objects.create(
                name="QA示例中心", path="/demo/form", component="",
                menu_type="custom", enterprise_id=admin.enterprise_id, level=1, sort=950,
                topbar_enabled=True, topbar=act_bar,
            )
        if not (dept and emp and center):
            self.stderr.write("缺少系统菜单（部门管理 / 员工管理），先跑 seed_menus")
            return
        if not (dashboard and profile):
            self.stderr.write("缺少固定可见菜单（首页 / 个人中心），先跑 seed_menus")
            return

        passed = 0
        failed = 0

        def check(name: str, ok: bool, detail: str = "") -> None:
            nonlocal passed, failed
            if ok:
                passed += 1
                self.stdout.write(f"  ✓ {name}")
            else:
                failed += 1
                self.stdout.write(f"  ✗ {name} {detail}")

        role = Role.objects.create(
            name="QA作用域自检",
            code=TAG,
            kind="role",
            enterprise_id=admin.enterprise_id,
            actions="add,delete,edit",
        )
        try:
            role_menu.set_role_menus(
                role,
                [dept.id, emp.id, center.id],
                admin,
                "custom",
                [],
                [
                    {"scopeType": "menu", "scopeKey": dept.id, "actions": ["add"]},
                    {"scopeType": "menu", "scopeKey": emp.id, "actions": []},
                    {"scopeType": "page", "scopeKey": "/demo/table", "actions": ["add", "edit"]},
                ],
            )
            check(
                "保存后 3 条作用域记录",
                RoleActionScope.objects.filter(role=role).count() == 3,
                str(RoleActionScope.objects.filter(role=role).count()),
            )
            check(
                "菜单级：部门管理只剩「增」",
                role_menu.action_list_for(role, "/system/department") == {"add"},
                str(role_menu.action_list_for(role, "/system/department")),
            )
            check(
                "空数组 = 显式禁止（员工管理什么都不许做）",
                role_menu.action_list_for(role, "/system/employee") == set(),
                str(role_menu.action_list_for(role, "/system/employee")),
            )
            check(
                "页面级：/demo/table 为「增 + 改」",
                role_menu.action_list_for(role, "/demo/table") == {"add", "edit"},
                str(role_menu.action_list_for(role, "/demo/table")),
            )
            check(
                "查询串不影响页面级匹配（/demo/table?page=2）",
                role_menu.action_list_for(role, "/demo/table?page=2") == {"add", "edit"},
                str(role_menu.action_list_for(role, "/demo/table?page=2")),
            )
            check(
                "没有记录的页面回落 Role.actions",
                role_menu.action_list_for(role, "/dashboard") == set(role_menu.ACTION_ORDER),
                str(role_menu.action_list_for(role, "/dashboard")),
            )

            user = User.objects.create(
                username=f"{TAG}_user",
                nickname="作用域自检",
                role="user",
                enterprise_id="ERP-DEMO",
                custom_role=role,
            )
            payload = role_menu.action_scope_payload(user)
            check(
                "bootstrap 下发的 permissionMap 含两条页面路径（菜单级转成路径）",
                payload.get("/system/department") == ["add"]
                and payload.get("/demo/table") == ["add", "edit"],
                str(payload),
            )

            # ---- 固定页（首页 / 个人中心）不参与配置：不落库、不下发、恒放行 ----
            role_menu.set_role_menus(
                role,
                [dept.id, dashboard.id, profile.id],
                admin,
                "custom",
                [],
                [
                    {"scopeType": "menu", "scopeKey": dashboard.id, "actions": []},
                    {"scopeType": "page", "scopeKey": "/profile", "actions": []},
                    {"scopeType": "menu", "scopeKey": dept.id, "actions": ["add"]},
                ],
            )
            check(
                "固定页的权限条目不会落库（只剩部门管理 1 条，且不报错）",
                RoleActionScope.objects.filter(role=role).count() == 1,
                str(list(RoleActionScope.objects.filter(role=role).values_list("scope_type", "scope_key"))),
            )
            check(
                "首页恒为全部动作（配置里写了空数组也不生效）",
                role_menu.action_list_for(role, "/dashboard") == set(role_menu.ACTION_ORDER),
                str(role_menu.action_list_for(role, "/dashboard")),
            )
            check(
                "个人中心恒为全部动作（页面级记录被忽略）",
                role_menu.action_list_for(role, "/profile") == set(role_menu.ACTION_ORDER),
                str(role_menu.action_list_for(role, "/profile")),
            )
            check(
                "带查询串同样放行（/dashboard?tab=1）",
                role_menu.action_list_for(role, "/dashboard?tab=1") == set(role_menu.ACTION_ORDER),
                str(role_menu.action_list_for(role, "/dashboard?tab=1")),
            )

            # 历史遗留记录：直接写库模拟老数据，回显与下发都要过滤掉
            legacy = RoleActionScope.objects.create(
                role=role, scope_type="menu", scope_key=dashboard.id, actions=""
            )
            check(
                "历史遗留的固定页记录不下发（action_scope_map）",
                all(item["scopeKey"] != dashboard.id for item in role_menu.action_scope_map([role.id])[role.id]),
                str(role_menu.action_scope_map([role.id])[role.id]),
            )
            check(
                "历史遗留的固定页记录不进 permissionMap",
                "/dashboard" not in role_menu.action_scope_payload(user),
                str(role_menu.action_scope_payload(user)),
            )
            legacy.delete()

            # 接口层校验：同一个账号在固定页恒放行、在其他页仍按配置收窄
            user.page_path = "/dashboard"
            check(
                "接口校验：首页不拦写操作（permissions.can 三项全真）",
                all(permissions.can(user, action) for action in ("add", "delete", "edit")),
                str(sorted(permissions.actions_of(user))),
            )
            user.page_path = "/system/department"
            check(
                "接口校验：同一账号在部门管理仍只有「增」",
                permissions.actions_of(user) == {"add"},
                str(sorted(permissions.actions_of(user))),
            )

            # ---- 空权限（只读角色）：允许存空，且任何页面都不放行 ----
            check(
                "normalize_actions 允许空（[] / '' / None 都归一成空串）",
                services.normalize_actions([]) == ""
                and services.normalize_actions("") == ""
                and services.normalize_actions(None) == "",
                f"{services.normalize_actions([])!r}/{services.normalize_actions('')!r}/{services.normalize_actions(None)!r}",
            )
            empty_role = Role.objects.create(
                name="QA空权限自检",
                code=f"{TAG}_empty",
                kind="role",
                enterprise_id="ERP-DEMO",
                actions=services.normalize_actions([]),
            )
            check("空权限角色：action_list 为空", empty_role.action_list == [], str(empty_role.action_list))
            check(
                "空权限角色：任何页面都不放行（fail-closed）",
                role_menu.action_list_for(empty_role, "/system/department") == set()
                and role_menu.action_list_for(empty_role, "/report/sales") == set(),
                str(sorted(role_menu.action_list_for(empty_role, "/system/department"))),
            )
            empty_user = User.objects.create(
                username=f"{TAG}_empty_user",
                nickname="空权限自检",
                role="user",
                enterprise_id="ERP-DEMO",
                custom_role=empty_role,
            )
            user.page_path = "/system/department"
            check(
                "接口校验：未授予 audit / unaudit 时审核类动作被拒",
                not permissions.can(user, "audit") and not permissions.can(user, "unaudit"),
                f"{sorted(permissions.actions_of(user))}",
            )
            empty_user.page_path = "/system/department"
            check(
                "空权限账号：接口层三项全禁（可以看，不能写）",
                permissions.actions_of(empty_user) == set()
                and not permissions.can(empty_user, permissions.ACTION_ADD),
                str(sorted(permissions.actions_of(empty_user))),
            )
            # 用户表有外部依赖（django_admin_log 等已下线表），只能走原生 SQL 删
            with connection.cursor() as cursor:
                cursor.execute(
                    f"DELETE FROM {User._meta.db_table} WHERE USERNAME = %s",
                    [f"{TAG}_empty_user"],
                )
            empty_role.delete()

            bad = False
            try:
                role_menu.set_role_menus(
                    role,
                    [dept.id],
                    admin,
                    "custom",
                    [],
                    [{"scopeType": "page", "scopeKey": "/not-in-bar", "actions": ["add"]}],
                )
            except BadRequest:
                bad = True
            check("不在所选模块顶栏组内的页面 → 400", bad)
        finally:
            self._cleanup()

        self.stdout.write(f"\n结果：{passed} 通过 / {failed} 失败")
        if failed:
            raise SystemExit(1)

    def _cleanup(self) -> None:
        RoleActionScope.objects.filter(role__code=TAG).delete()
        RoleActionScope.objects.filter(role__code=f"{TAG}_empty").delete()
        Role.objects.filter(code__in=[TAG, f"{TAG}_empty"]).delete()
        Menu.objects.filter(name="QA示例中心").delete()
        TopBar.objects.filter(code__startswith="qa-act-nav-").delete()
        table = User._meta.db_table
        with connection.cursor() as cursor:
            cursor.execute(f"DELETE FROM {table} WHERE USERNAME = %s", [f"{TAG}_user"])
            cursor.execute(f"DELETE FROM {table} WHERE USERNAME = %s", [f"{TAG}_empty_user"])
