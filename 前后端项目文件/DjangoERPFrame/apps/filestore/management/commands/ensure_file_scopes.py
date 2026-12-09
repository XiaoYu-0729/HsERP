"""补齐文件作用域目录（一次性 / 定期都能跑）。

做三件事：

1. 给每个有用户的企业建好**个人文件**作用域的 UUID 容器目录
   （行政 / 人事等业务作用域由企业自己建菜单/顶栏时创建，不再内置预置）；
2. 给每个用户建个人目录（企业 UUID 容器 / `u-用户密文`）—— 建号时已同步建，
   这里是为了历史账号与"建号时磁盘异常"的补偿；
3. 扫描本企业的文件管理页（`component`/`view_component` 为 `file-manage` 的
   自定义菜单与顶栏项），补齐它们各自的管理根目录。

    python manage.py ensure_file_scopes            # 补齐并打印统计
    python manage.py ensure_file_scopes --dry-run  # 只统计，不建目录
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db.models import Count

from apps.accounts.models import User
from apps.filestore import scopes


class Command(BaseCommand):
    help = "为所有企业 / 用户补齐文件管理作用域目录"

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="只统计，不创建目录")

    def handle(self, *args, **options):
        dry = bool(options["dry_run"])
        rows = (
            User.objects.exclude(enterprise_id="")
            .values("enterprise_id")
            .annotate(total=Count("id"))
            .order_by("enterprise_id")
        )

        enterprises = 0
        scope_count = 0
        user_count = 0
        for row in rows:
            code = row["enterprise_id"]
            enterprises += 1
            if dry:
                scope_count += 1
                user_count += row["total"]
                continue
            # 内置作用域只剩「个人文件」：行政 / 人事等由企业自建菜单后按需落库
            try:
                scopes.scope_root_for_enterprise(code, scopes.PERSONAL_PAGE)
                scope_count += 1
            except Exception as exc:  # noqa: BLE001
                self.stderr.write(f"  [FAIL] {code}/{scopes.PERSONAL_PAGE}: {exc}")
            # 菜单/顶栏项指向本页的作用域
            try:
                scopes.sync_route_scopes(code, force=True)
            except Exception as exc:  # noqa: BLE001
                self.stderr.write(f"  [FAIL] {code} 同步路由作用域: {exc}")
            # 每个用户的个人目录
            for user in User.objects.filter(enterprise_id=code).only("id", "username", "enterprise_id"):
                if scopes.ensure_personal_dir(user) is not None:
                    user_count += 1

        action = "待创建" if dry else "已就绪"
        self.stdout.write(
            f"{action}：企业 {enterprises} 个、作用域目录 {scope_count} 个、个人目录 {user_count} 个"
        )
        if dry:
            self.stdout.write(self.style.WARNING("这是预演；去掉 --dry-run 才会真正创建"))
