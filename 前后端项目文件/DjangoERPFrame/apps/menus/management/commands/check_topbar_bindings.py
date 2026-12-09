"""体检 / 修复「侧边栏菜单 ↔ 顶栏组」的绑定关系。

一个顶栏组可以被**多个**菜单共用（1:n）。共用的前提是每个菜单的默认路由都落在
该组的导航项里——否则点这个菜单会被顶栏带到别的页面。

用法::

    python manage.py check_topbar_bindings          # 只体检
    python manage.py check_topbar_bindings --fix    # 关闭「路径不在组内」的启用状态

存量数据无需迁移：``Menu.topbar`` 本来就是「菜单 → 组」的多对一外键，
过去的 1:1 只是接口层的限制，放开后旧数据自动成为 1:n 的特例。
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.menus import selectors
from apps.menus.models import MENU_TYPE_CUSTOM, MENU_TYPE_SYSTEM, Menu, TopBar


class Command(BaseCommand):
    help = "体检侧边栏菜单与顶栏组的绑定（支持一个组被多个菜单共用）"

    def add_arguments(self, parser):
        parser.add_argument(
            "--fix",
            action="store_true",
            help="把「启用了顶栏但默认路由不在组内」的菜单退回未启用（保留绑定关系）",
        )

    def handle(self, *args, **options):
        fix = options["fix"]
        bars = {bar.id: bar for bar in TopBar.objects.all()}
        bar_paths: dict[str, set[str]] = {}
        for bar in bars.values():
            bar_paths[bar.id] = {
                path.split("?")[0]
                for path in selectors.jumpable_item_paths(bar.items.all())
            }

        owners: dict[str, list[str]] = {}
        problems: list[tuple[str, Menu, str]] = []
        fixed = 0

        for menu in Menu.objects.select_related("topbar").order_by("menu_type", "level", "sort"):
            if not menu.topbar_id:
                if menu.topbar_enabled:
                    problems.append(("启用但未绑定", menu, "请选择顶栏组或关闭启用"))
                continue
            bar = bars.get(menu.topbar_id)
            if bar is None:
                problems.append(("组不存在", menu, f"topbar_id={menu.topbar_id}"))
                continue
            owners.setdefault(bar.code, []).append(menu.name)
            bar_scope = MENU_TYPE_SYSTEM if bar.is_system else MENU_TYPE_CUSTOM
            if menu.menu_type != bar_scope:
                problems.append(("通道不一致", menu, f"{menu.menu_type} ↔ {bar_scope}"))
            base = (menu.path or "").split("?")[0]
            if menu.topbar_enabled and base and base not in bar_paths.get(bar.id, set()):
                if fix:
                    Menu.objects.filter(pk=menu.pk).update(topbar_enabled=False)
                    fixed += 1
                    self.stdout.write(
                        self.style.WARNING(
                            f"  修复：「{menu.name}」的默认路由 {menu.path} 不在组「{bar.name}」内，已退回未启用"
                        )
                    )
                else:
                    problems.append(
                        ("路由不在组内", menu, f"{menu.path} 不在「{bar.name}」的导航项里")
                    )

        self.stdout.write(self.style.MIGRATE_HEADING("顶栏组引用统计（1:n）"))
        for bar in bars.values():
            names = owners.get(bar.code, [])
            scope = "系统" if bar.is_system else "自定义"
            self.stdout.write(
                f"  [{scope}] {bar.code:<16} {bar.name:<10} 被 {len(names)} 个菜单引用"
                + (f"：{'、'.join(names)}" if names else "（未被引用）")
            )

        if problems:
            self.stdout.write(self.style.ERROR(f"发现 {len(problems)} 个问题："))
            for kind, menu, detail in problems:
                self.stdout.write(f"  - [{kind}] {menu.name}（{menu.path or '无路径'}）：{detail}")
            if not fix:
                self.stdout.write("加 --fix 可自动关闭「路由不在组内」的启用状态")
        else:
            self.stdout.write(self.style.SUCCESS("全部绑定合法，0 个问题"))
        if fixed:
            self.stdout.write(self.style.SUCCESS(f"已修复 {fixed} 项"))
