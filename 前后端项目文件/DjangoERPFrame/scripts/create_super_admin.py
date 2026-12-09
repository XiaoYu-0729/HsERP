"""创建（或修复）一个超级管理员账号。

    python scripts/create_super_admin.py --username superadmin --password 'Super@2026'

要点：
* 只写 SQL Server 里的 ``T_ACCOUNT_USER`` 表（走 Django ORM，不裸写 SQL）；
* 幂等：账号已存在时默认只「修复」角色/状态字段，不动密码；
  需要重置密码时显式加 ``--reset-password``；
* 密码走 Django 自带校验器（长度、常见密码、纯数字），不合格直接退出；
* 建完后回读数据库校验，输出账号实际落库状态。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.contrib.auth.password_validation import validate_password  # noqa: E402
from django.core.exceptions import ValidationError  # noqa: E402

from apps.accounts.models import (  # noqa: E402
    ROLE_SUPER,
    WORK_STATUS_ACTIVE,
    User,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="创建 / 修复 ERP 超级管理员")
    parser.add_argument("--username", default="superadmin", help="登录账号（默认 superadmin）")
    parser.add_argument("--password", required=True, help="登录密码（必填）")
    parser.add_argument("--nickname", default="超级管理员", help="昵称（默认 超级管理员）")
    parser.add_argument("--enterprise", default="ERP-DEMO", help="企业编号（默认 ERP-DEMO，决定能看哪套菜单）")
    parser.add_argument("--phone", default="", help="手机号（可选）")
    parser.add_argument("--email", default="", help="邮箱（可选）")
    parser.add_argument("--reset-password", action="store_true", help="账号已存在时同时重置密码")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    username = args.username.strip()
    if not username:
        print("[FAIL] 账号不能为空")
        return 1

    # 先跑 Django 的密码校验器，避免建号成功却因弱密码埋坑
    try:
        validate_password(args.password)
    except ValidationError as exc:
        print("[FAIL] 密码不符合要求：")
        for msg in exc.messages:
            print("  -", msg)
        return 1

    user = User.objects.filter(username=username).first()
    created = False
    password_changed = False

    if user is None:
        user = User(username=username)
        created = True

    user.nickname = args.nickname
    user.enterprise_id = args.enterprise
    user.phone = args.phone
    user.email = args.email
    # 三个字段必须一起置位，缺一个都会导致「能登录但进不了系统管理」
    user.role = ROLE_SUPER
    user.is_superuser = True
    user.is_staff = True
    user.is_active = True
    user.work_status = WORK_STATUS_ACTIVE
    # 手工设密码的账号不强制首次改密（随机密码建号才需要）
    user.must_change_password = False

    if created or args.reset_password:
        user.set_password(args.password)
        password_changed = True

    user.save()

    # 回读校验：确认真的写进了 SQL Server，而不是只改了内存对象
    db_user = User.objects.get(username=username)
    checks = {
        "账号": db_user.username,
        "昵称": db_user.nickname,
        "企业": db_user.enterprise_id,
        "权限": db_user.role,
        "is_superuser": db_user.is_superuser,
        "is_staff": db_user.is_staff,
        "is_active": db_user.is_active,
        "状态": db_user.work_status,
        "密码可用": db_user.check_password(args.password) if password_changed else "(未改动)",
        "表名": User._meta.db_table,
    }
    print("=" * 56)
    print("操作结果：" + ("新建账号" if created else "已存在，字段已修复"))
    for key, value in checks.items():
        print(f"  {key:<12}: {value}")
    print("=" * 56)
    if created or password_changed:
        print(f"登录账号：{username}")
        print(f"登录密码：{args.password}")
        print("提示：这是本地开发库账号，正式环境请改用强密码并开启首次改密。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
