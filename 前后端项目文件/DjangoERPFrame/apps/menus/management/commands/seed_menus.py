"""``python manage.py seed_menus``

写入**系统启动必需的**内置数据：系统菜单、系统顶栏及其导航项、初始超级管理员。
不再写入任何演示菜单 / 演示顶栏（自定义菜单与顶栏由企业自己在界面上创建）。
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.accounts.models import ROLE_SUPER, User
from apps.menus import seed_data

DEFAULT_ADMIN = {
    "username": "admin",
    "password": "Admin123456",
    "nickname": "超级管理员",
    "enterprise_id": "HsERP-001",
    "email": "admin@example.com",
}


class Command(BaseCommand):
    help = "初始化系统菜单 / 系统顶栏 / 初始超级管理员（幂等）"

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="强制刷新系统菜单展示属性与顶栏导航项")
        parser.add_argument("--with-admin", action="store_true", help="无超级用户时创建初始账号 admin/Admin123456")

    def handle(self, *args, **options):
        report = seed_data.sync(force=options["force"])
        self.stdout.write(self.style.SUCCESS(
            f"菜单数据同步完成：新增菜单 {report['menus']} 个、顶栏 {report['topbars']} 个、"
            f"导航项 {report['items']} 条、清理下线菜单 {report['pruned']} 个、"
            f"清理下线顶栏 {report['prunedBars']} 个"
        ))

        if options["with_admin"] and not User.objects.filter(role=ROLE_SUPER).exists():
            User.objects.create_superuser(
                username=DEFAULT_ADMIN["username"],
                password=DEFAULT_ADMIN["password"],
                nickname=DEFAULT_ADMIN["nickname"],
                enterprise_id=DEFAULT_ADMIN["enterprise_id"],
                email=DEFAULT_ADMIN["email"],
                role=ROLE_SUPER,
            )
            self.stdout.write(self.style.WARNING(
                f"已创建初始超级用户 {DEFAULT_ADMIN['username']} / {DEFAULT_ADMIN['password']}，请首次登录后立即改密"
            ))
