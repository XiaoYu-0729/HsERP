"""校验「角色 → 顶栏项可见范围」在 bootstrap 里的过滤效果。

场景覆盖：
  1. 角色配置了顶栏项子集 → 普通用户拿到的顶栏只剩这些项（含祖先分组结构）；
  2. 只留默认项 → 只剩默认项；
  3. 角色没有顶栏项记录 → 不裁剪（兼容存量）；
  4. 未选该模块 → 顶栏组整体不下发；
  5. **同路径多作用域**（文件管理：个人 / 行政 / 人事 / 工程都是 `/files`）：
     * 默认项「个人文件」在候选里 locked=True（默认勾选、置灰不可取消），
       其余各项 locked=False（独立勾选，互不联动）；
     * 只勾「行政文件」→ 顶栏只剩 个人文件（恒可见）+ 行政文件；
     * 保存时送「个人文件」→ 静默丢弃、不落库；一项都不勾 → 写哨兵（仍是个人文件可见）；
  6. **操作权限按完整路径**：`/files/admin` 与 `/files/hr` 各自保存、各自解析，
     没配过的入口回落角色全局权限（不串用别的入口）。

用法：``python manage.py check_role_topbar_scope``
"""
from __future__ import annotations

import time

from django.core.management.base import BaseCommand
from django.db import connection

from apps.accounts.models import Role, User
from apps.menus import role_menu, selectors
from apps.menus.models import Menu, RoleActionScope, RoleTopbarItem, TopBar, TopBarItem


class Command(BaseCommand):
    help = "校验角色顶栏项可见范围对 bootstrap 的裁剪效果"

    def handle(self, *args, **options):
        results: list[tuple[str, bool, str]] = []

        def check(name: str, ok: bool, detail: str = "") -> None:
            results.append((name, ok, detail))
            self.stdout.write(f"  [{'PASS' if ok else 'FAIL'}] {name}  {detail}")

        def titles(boot: dict, bar_id: str) -> list[str]:
            """该顶栏组在 bootstrap 里剩下的导航项标题（两条通道都找）。"""
            bar = None
            for channel in (boot.get("channels") or {}).values():
                bar = (channel.get("topbars") or {}).get(bar_id)
                if bar:
                    break
            if not bar:
                return []

            def walk(nodes):
                out = []
                for node in nodes or []:
                    out.append(node.get("title") or "")
                    out.extend(walk(node.get("children") or []))
                return out

            return [item for item in walk(bar.get("items") or []) if item]

        admin = User.objects.get(username="admin")
        suffix = str(int(time.time()))[-6:]
        # 清掉上一次自检中断可能留下的临时数据（同一路径会撞 UQ_MENU_ENT_PATH）
        Menu.objects.filter(name__startswith="QA中心").delete()
        Menu.objects.filter(name__startswith="QA报表").delete()
        TopBar.objects.filter(code__startswith="qa-nav-").delete()
        # 自检自带一套临时顶栏/菜单：演示数据（demo-nav / 示例中心 / 报表示例）已从种子里下架，
        # 这里现建现删，脚本不再依赖库里的演示行。
        demo = TopBar.objects.create(
            name=f"QA导航{suffix}", code=f"qa-nav-{suffix}",
            description="自检临时顶栏", is_system=False, enterprise_id=admin.enterprise_id,
        )
        for index, (title, path) in enumerate((("表单示例", "/demo/form"), ("表格示例", "/demo/table"))):
            TopBarItem.objects.create(
                topbar=demo, level=1, title=title, path=path, sort=index,
                is_system=False, enterprise_id=admin.enterprise_id,
            )
        center = Menu.objects.create(
            name=f"QA中心{suffix}", path="/demo/form", component="",
            menu_type="custom", enterprise_id=admin.enterprise_id, level=1, sort=900,
            topbar_enabled=True, topbar=demo,
        )
        report = Menu.objects.create(
            name=f"QA报表{suffix}", path="/report/sales", component="",
            menu_type="custom", enterprise_id=admin.enterprise_id, level=1, sort=901,
        )
        files_bar = TopBar.objects.get(code="files-nav")
        files_menu = Menu.objects.get(path="/files/personal")
        # 系统顶栏现在只内置「个人文件」；自检要校验「按作用域分别授权」，
        # 这里临时补两个企业级文件页项（结束后删掉）。
        files_extra = [
            TopBarItem.objects.create(
                topbar=files_bar, level=1, title="行政文件", path="/files/admin",
                sort=90, is_system=False, enterprise_id=admin.enterprise_id,
            ),
            TopBarItem.objects.create(
                topbar=files_bar, level=1, title="人事文件", path="/files/hr",
                sort=91, is_system=False, enterprise_id=admin.enterprise_id,
            ),
        ]

        username = f"qa_tb_user_{suffix}"
        role_code = f"qa_tb_scope_{suffix}"
        role = Role.objects.create(
            name=f"QA顶栏过滤{suffix}",
            code=role_code,
            kind="role",
            enterprise_id=admin.enterprise_id,
        )
        user = User.objects.create(
            username=username,
            nickname="顶栏过滤校验",
            role="user",
            enterprise_id=admin.enterprise_id,
            custom_role=role,
        )

        try:
            # 1) 配置两项 → 只剩两项
            role_menu.set_role_menus(
                role,
                [center.id],
                admin,
                "custom",
                [
                    {"topbarId": demo.id, "path": "/demo/form"},
                    {"topbarId": demo.id, "path": "/demo/table"},
                ],
            )
            boot = selectors.bootstrap(user)
            got = titles(boot, demo.id)
            check(
                "配置两项：顶栏只剩 表单示例 / 表格示例",
                got == ["表单示例", "表格示例"],
                str(got),
            )
            check(
                "roleScope 标记为受限并给出计数",
                boot["roleScope"].get("topbarRestricted") is True
                and boot["roleScope"].get("topbarItemCount") == 2,
                str({k: boot["roleScope"].get(k) for k in ("topbarRestricted", "topbarItemCount")}),
            )

            # 2) 只留默认项
            role_menu.set_role_menus(
                role,
                [center.id],
                admin,
                "custom",
                [{"topbarId": demo.id, "path": "/demo/form"}],
            )
            boot = selectors.bootstrap(user)
            check("只留默认项：顶栏只剩 表单示例", titles(boot, demo.id) == ["表单示例"], str(titles(boot, demo.id)))

            # 3) 清空顶栏记录（模拟存量角色）→ 不裁剪
            role_menu.set_role_menus(role, [center.id], admin, "custom", [])
            RoleTopbarItem.objects.filter(role=role).delete()
            boot = selectors.bootstrap(user)
            got = titles(boot, demo.id)
            check(
                "无顶栏记录：不裁剪（组内项全在）",
                got == [item.title for item in demo.items.order_by("sort", "created_at")]
                and boot["roleScope"].get("topbarRestricted") is False,
                str(got),
            )

            # 4) 未选该模块 → 顶栏组不下发
            role_menu.set_role_menus(role, [report.id], admin, "custom", [])
            boot = selectors.bootstrap(user)
            check(
                "未选示例中心：示例导航整组不下发",
                titles(boot, demo.id) == [],
                str(titles(boot, demo.id)),
            )

            # 5) 同路径多作用域（文件管理）：默认项锁定、其余各项独立勾选
            cand = {item["id"]: item for item in role_menu.candidate_payload(admin)}
            files_opt = cand.get(files_menu.id) or {}
            items = files_opt.get("topbarItems") or []
            item_paths = [item["path"] for item in items]
            locked = [item["path"] for item in items if item.get("locked")]
            exempt_items = [item["path"] for item in items if item.get("exempt")]
            # 组内全部导航项（用库里实际配置算期望，允许管理员自行加过入口）
            all_paths = [
                item.path for item in files_bar.items.order_by("sort", "created_at") if item.path
            ]
            # 同一 path 可能被多家企业各配一条（候选按 path 归一），所以用集合比
            check(
                "候选：文件管理的顶栏项 = 组内全部项（个人文件也在列，锁定展示）",
                set(item_paths) == set(all_paths) and len(item_paths) >= 3,
                f"候选={item_paths} 期望={all_paths}",
            )
            check(
                "候选：默认项（个人文件）locked=True —— 默认勾选、不可取消",
                locked == ["/files/personal"],
                str(locked),
            )
            check(
                "候选：个人文件 exempt=True —— 恒定可见、保存时不落库",
                exempt_items == ["/files/personal"],
                str(exempt_items),
            )
            check(
                "候选：除默认项外其余项都不锁（各入口独立勾选）",
                # 顺序无关、按 path 去重：同一 path 可能被多家企业各配一条，sort 也会穿插
                sorted(
                    path for path in (item["path"] for item in items if not item.get("locked") and not item.get("exempt"))
                    if path != "/files/personal"
                )
                == sorted(set(all_paths) - {"/files/personal"}),
                str([item["path"] for item in items if not item.get("locked")]),
            )

            role_menu.set_role_menus(
                role,
                [files_menu.id],
                admin,
                "custom",
                [
                    # 只勾「行政文件」：另外两个作用域应当被裁掉，个人文件恒在
                    {"topbarId": files_bar.id, "path": "/files/admin"},
                    # 恒定项照送（界面上它锁着且默认勾选）：应当被静默丢弃，不落库
                    {"topbarId": files_bar.id, "path": "/files/personal"},
                ],
            )
            boot = selectors.bootstrap(user)
            got = titles(boot, files_bar.id)
            check(
                "只勾行政文件：顶栏 = 个人文件（恒可见）+ 行政文件",
                got == ["个人文件", "行政文件"],
                str(got),
            )
            stored = set(
                RoleTopbarItem.objects.filter(role=role).values_list("path", flat=True)
            )
            check(
                "个人文件不落库（保存时按恒定项丢弃）",
                stored == {"/files/admin"},
                str(sorted(stored)),
            )

            role_menu.set_role_menus(role, [files_menu.id], admin, "custom", [])
            boot = selectors.bootstrap(user)
            got = titles(boot, files_bar.id)
            check(
                "三个作用域都不勾：只剩恒可见的个人文件（不会整组消失）",
                got == ["个人文件"],
                str(got),
            )
            stored = set(
                RoleTopbarItem.objects.filter(role=role).values_list("path", flat=True)
            )
            check(
                "「全不允许」写成哨兵而不是 0 条记录（否则会被读成不限制）",
                stored == {role_menu.TOPBAR_SCOPE_NONE}
                and "/files/personal" not in stored,
                str(sorted(stored)),
            )
            check(
                "roleScope 计数不含哨兵",
                boot["roleScope"].get("topbarItemCount") == 0,
                str(boot["roleScope"].get("topbarItemCount")),
            )
            echo = role_menu.topbar_items_map([role.id]).get(role.id) or []
            check("回显不下发哨兵 / 不含个人文件", echo == [], str(echo))

            # 6) 文件管理各入口的「增删改」按**完整路径**独立保存与解析
            role_menu.set_role_menus(
                role,
                [files_menu.id],
                admin,
                "custom",
                [
                    {"topbarId": files_bar.id, "path": "/files/admin"},
                    {"topbarId": files_bar.id, "path": "/files/hr"},
                ],
                action_scopes=[
                    {"scopeType": "page", "scopeKey": "/files/admin", "actions": ["add"]},
                    {
                        "scopeType": "page",
                        "scopeKey": "/files/hr",
                        "actions": ["add", "delete", "edit"],
                    },
                ],
            )
            scope_keys = set(
                RoleActionScope.objects.filter(role=role, scope_type="page").values_list(
                    "scope_key", flat=True
                )
            )
            check(
                "操作权限按完整路径存两条（不再并成 /files）",
                scope_keys == {"/files/admin", "/files/hr"},
                str(sorted(scope_keys)),
            )
            check(
                "行政文件只给「增」",
                role_menu.action_list_for(role, "/files/admin") == {"add"},
                str(sorted(role_menu.action_list_for(role, "/files/admin"))),
            )
            check(
                "人事文件给「增 / 删 / 改」",
                role_menu.action_list_for(role, "/files/hr") == {"add", "delete", "edit"},
                str(sorted(role_menu.action_list_for(role, "/files/hr"))),
            )
            role.refresh_from_db()
            check(
                "个人文件是「恒全权」锁定项（不参与按作用域授权）",
                role_menu.action_list_for(role, "/files/personal")
                == {"add", "delete", "edit", "audit", "unaudit"},
                str(sorted(role_menu.action_list_for(role, "/files/personal"))),
            )
            payload = role_menu.action_scope_payload(user)
            check(
                "bootstrap permissionMap 的键带查询串",
                "/files/admin" in payload and "/files/hr" in payload,
                str(sorted(payload.keys())),
            )
        finally:
            Role.objects.filter(pk=role.pk).delete()
            with connection.cursor() as cursor:
                cursor.execute(f"DELETE FROM {User._meta.db_table} WHERE USERNAME = %s", [username])
            # 清掉本次自检创建的临时顶栏 / 菜单（顶栏项随顶栏级联删除）
            Menu.objects.filter(pk__in=[center.pk, report.pk]).delete()
            TopBarItem.objects.filter(pk__in=[item.pk for item in files_extra]).delete()
            TopBar.objects.filter(pk=demo.pk).delete()

        failed = [item for item in results if not item[1]]
        self.stdout.write("")
        self.stdout.write(f"结果：{len(results) - len(failed)}/{len(results)} 通过")
        if failed:
            raise SystemExit(1)
