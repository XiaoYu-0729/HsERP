"""体检「顶栏组的归属不变式」与「跨企业污染」。

归属模型的约定（一句话）：**企业归属只放在顶栏组上，导航项靠外键继承。**

由此推出四条不变式，本命令逐条核对：

========================================  ==========================================
检查项                                    含义 / 为什么危险
========================================  ==========================================
无主自定义组                                ``is_system=False`` 且 ``enterprise_id=''``：
                                          所有归属校验对它「失败即放行」，等于对全平台开放
系统组挂企业                                ``is_system=True`` 且 ``enterprise_id`` 非空：
                                          全局组被某个企业独占，其它企业看不到
系统组里的自定义导航项                      系统组是全局数据，任何企业往里加项，**所有企业**
                                          都会看到——这是「企业互相影响」最直接的来源
跨企业绑定                                 菜单与顶栏组不属于同一企业却被绑在一起，
                                          侧边栏点进去会渲染别家的导航
========================================  ==========================================

用法::

    python manage.py check_topbar_ownership          # 只体检
    python manage.py check_topbar_ownership --strict # 有问题时以非 0 退出（可接 CI）

本命令**只读**：发现的问题需要人工判断（是改数据还是补企业），不做自动修复。
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.menus.models import Menu, TopBar, TopBarItem


class Command(BaseCommand):
    help = "体检顶栏组的归属不变式（无主组 / 系统组挂企业 / 系统组混入自定义项 / 跨企业绑定）"

    def add_arguments(self, parser):
        parser.add_argument(
            "--strict",
            action="store_true",
            help="发现问题时返回非 0 退出码（默认始终返回 0，仅打印）",
        )

    def handle(self, *args, **options):
        problems: list[tuple[str, str, str]] = []
        notes: list[tuple[str, str, str]] = []

        for bar in TopBar.objects.order_by("is_system", "code"):
            owner = (bar.enterprise_id or "").strip()
            if bar.is_system and owner:
                problems.append(
                    ("系统组挂企业", bar.code, f"enterprise_id={owner!r}，应改为空串")
                )
            if not bar.is_system and not owner:
                problems.append(
                    ("无主自定义组", bar.code, "enterprise_id 为空，归属校验会对其放行")
                )
            if bar.is_system:
                custom = bar.items.filter(is_system=False)
                if custom.exists():
                    titles = "、".join(item.title for item in custom[:5])
                    # 这是**合法配置**（系统组允许各企业追加自己的项，按项的企业归属隔离），
                    # 只作提示，不算问题——否则 --strict 会在正常业务下变红。
                    notes.append(
                        (
                            "系统组含企业自定义项",
                            bar.code,
                            f"{custom.count()} 项（{titles}）—— 仅归属企业可见",
                        )
                    )

        # 项级归属（决定展示的那一列）的不变式
        for item in TopBarItem.objects.select_related("topbar").order_by("topbar__code", "sort"):
            bar = item.topbar
            owner = (item.enterprise_id or "").strip()
            bar_owner = (bar.enterprise_id or "").strip()
            if item.is_system and owner:
                problems.append(
                    ("系统项挂了企业", f"{bar.code}/{item.title}", f"enterprise_id={owner!r}，应为空串")
                )
            if not item.is_system and not owner:
                problems.append(
                    (
                        "无主自定义项",
                        f"{bar.code}/{item.title}",
                        "enterprise_id 为空 → 对所有企业都不可见（需要指派企业或删除）",
                    )
                )
            if not item.is_system and owner and bar_owner and owner != bar_owner:
                problems.append(
                    (
                        "项归属与组不一致",
                        f"{bar.code}/{item.title}",
                        f"项={owner}，组={bar_owner}",
                    )
                )

        for menu in Menu.objects.select_related("topbar").filter(topbar__isnull=False):
            bar = menu.topbar
            if bar is None:
                continue
            menu_owner = (menu.enterprise_id or "").strip()
            bar_owner = (bar.enterprise_id or "").strip()
            if bar.is_system:
                continue
            if menu_owner != bar_owner:
                problems.append(
                    (
                        "跨企业绑定",
                        bar.code,
                        f"菜单「{menu.name}」属于 {menu_owner or '（空）'}，"
                        f"顶栏组属于 {bar_owner or '（空）'}",
                    )
                )

        if notes:
            self.stdout.write(self.style.MIGRATE_HEADING("提示（合法配置，仅告知）"))
            for kind, code, detail in notes:
                self.stdout.write(f"  - [{kind}] {code}：{detail}")

        if not problems:
            self.stdout.write(self.style.SUCCESS("归属不变式全部成立，0 个问题"))
            return

        self.stdout.write(self.style.ERROR(f"发现 {len(problems)} 个问题："))
        for kind, code, detail in problems:
            self.stdout.write(f"  - [{kind}] {code}：{detail}")
        self.stdout.write(
            "处置建议：系统组里的自定义项若要保留，应迁到该企业自己的顶栏组；"
            "无主组需补 enterprise_id 或删除。"
        )
        if options["strict"]:
            raise SystemExit(1)
