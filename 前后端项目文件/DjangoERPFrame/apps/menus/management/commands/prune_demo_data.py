"""``python manage.py prune_demo_data``

清理老库里由旧版 ``seed_menus`` 写入的**演示数据**（新版种子已不再写这些）：

* 演示顶栏组：``demo-nav``（示例导航）、``report-nav``（报表导航）；
* 演示自定义菜单：「示例中心」``/demo/form``、「报表示例」``/report/sales``、「外部文档」外链；
* 报表本地根目录：``T_FILE_SCOPE.scope_key='report'``（报表模块不落本地磁盘，见 04/09 文档）。

为什么单独一个命令而不是塞进 ``seed_menus``：这些是**用户可见的业务数据**（自定义菜单/顶栏），
自动删除有误伤风险（企业可能自己建了同名菜单）。所以默认只演练，确认后加 ``--apply``。

    python manage.py prune_demo_data            # 演练，只列出将删除的记录
    python manage.py prune_demo_data --apply    # 实际删除
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.filestore.models import FileScope
from apps.menus.models import MENU_TYPE_CUSTOM, Menu, TopBar

#: 旧种子里写死的演示顶栏 code
DEMO_TOPBAR_CODES = ("demo-nav", "report-nav")

#: 旧种子里写死的演示自定义菜单：(名称, 路径)，必须两者同时匹配才删
DEMO_MENUS = (
    ("示例中心", "/demo/form"),
    ("报表示例", "/report/sales"),
    ("外部文档", "https://element-plus.org/zh-CN/component/overview.html"),
)

#: 报表模块不使用本地根目录，历史遗留的作用域行一并清掉
#: （历史写法 `scope_key='report'` 与 `path='/files?scope=report'` 都要覆盖）
LEGACY_SCOPES = ("/files?scope=report", "report", "/files/report")


class Command(BaseCommand):
    help = "清理旧版 seed_menus 写入的演示菜单/顶栏与报表本地根目录（默认演练）"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="实际删除（不加只演练）")

    def handle(self, *args, **options):
        apply = bool(options["apply"])
        prefix = "" if apply else "[dry-run] "

        topbars = list(TopBar.objects.filter(code__in=DEMO_TOPBAR_CODES, is_system=False))
        menus: list[Menu] = []
        for name, path in DEMO_MENUS:
            menus.extend(
                Menu.objects.filter(menu_type=MENU_TYPE_CUSTOM, name=name, path=path)
            )
        # 同名同路径可能跨企业各有一条，去重后按 id 处理
        menus = list({menu.id: menu for menu in menus}.values())
        scopes = list(FileScope.objects.filter(path__in=LEGACY_SCOPES))

        if not topbars and not menus and not scopes:
            self.stdout.write(self.style.SUCCESS("没有需要清理的演示数据。"))
            return

        for topbar in topbars:
            self.stdout.write(f"{prefix}顶栏组 {topbar.code}（{topbar.name}）企业={topbar.enterprise_id or '-'}")
        for menu in menus:
            self.stdout.write(f"{prefix}菜单 {menu.name}（{menu.path}）企业={menu.enterprise_id or '-'}")
        for scope in scopes:
            self.stdout.write(f"{prefix}文件作用域 {scope.enterprise_id}/{scope.path}")

        if not apply:
            self.stdout.write(self.style.WARNING(
                f"\n共 {len(topbars)} 个顶栏组、{len(menus)} 个菜单、{len(scopes)} 个作用域待删除；"
                "确认无误后加 --apply 再跑一次。"
            ))
            return

        with transaction.atomic():
            for menu in menus:
                menu.delete()
            for topbar in topbars:
                topbar.delete()
            if scopes:
                FileScope.objects.filter(pk__in=[scope.pk for scope in scopes]).delete()

        self.stdout.write(self.style.SUCCESS(
            f"已清理：顶栏组 {len(topbars)} 个、菜单 {len(menus)} 个、作用域 {len(scopes)} 个。"
        ))
