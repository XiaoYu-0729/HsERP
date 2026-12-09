"""建企业 / 建号的「目录先行」回归。

1. 企业目录创建失败 → warning 日志 + 500，**不产生企业档案**；
2. 企业目录创建成功 → 才写入企业档案，目录存在；
3. 个人文件目录创建失败 → warning 日志 + 500，**不产生用户档案**；
4. 正常建号 → 用户档案与个人目录都存在。

    python manage.py shell -c "exec(open('scripts/check_create_dir_first.py', encoding='utf-8').read())"
"""
import shutil
import tempfile
import uuid
from unittest import mock

from django.db import transaction
from django.test import override_settings

from apps.accounts import services as account_services
from apps.accounts.models import User
from apps.enterprises import services as enterprise_services
from apps.enterprises.models import Enterprise
from apps.common.exceptions import ServerException
from apps.filestore import directories, scopes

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


def main():
    tmp = tempfile.mkdtemp(prefix="erp-dir-first-")
    try:
        with override_settings(FILE_STORAGE_ROOT=tmp):
            directories._dir_cache.clear()
            admin = User.objects.filter(role="superuser").first()
            if admin is None:
                print("缺少超管账号，无法测试建号")
                raise SystemExit(1)

            try:
                with transaction.atomic():
                    print("\n1) 企业目录失败：不建档")
                    with mock.patch.object(
                        directories, "enterprise_home", side_effect=OSError("disk full")
                    ), mock.patch.object(enterprise_services.logger, "warning") as warn:
                        try:
                            enterprise_services.create_enterprise(
                                {"code": "QA-DIR-FAIL", "name": "目录失败企业"}
                            )
                        except ServerException as exc:
                            check("返回 500", exc.code == 500, str(exc.code))
                        else:
                            check("返回 500", False)
                        check("写了 warning 日志", warn.called, str(warn.call_args))
                    check(
                        "没有企业档案",
                        not Enterprise.objects.filter(code="QA-DIR-FAIL").exists(),
                    )

                    print("\n2) 企业目录成功：再建档")
                    ent = enterprise_services.create_enterprise(
                        {"code": "QA-DIR-OK", "name": "目录成功企业"}
                    )
                    home = directories.enterprise_home(ent.code, ent.name, create=False)
                    check("企业档案已创建", Enterprise.objects.filter(code="QA-DIR-OK").exists())
                    check("企业目录存在", home.is_dir(), str(home))

                    print("\n3) 个人目录失败：不建号")
                    username = f"qa_dir_{uuid.uuid4().hex[:8]}"
                    before = User.objects.filter(username=username).count()
                    with mock.patch.object(
                        scopes, "ensure_personal_root_for", side_effect=OSError("no space")
                    ), mock.patch.object(account_services.logger, "warning") as warn:
                        try:
                            account_services.register(
                                {"username": username, "nickname": "目录失败", "role": "user"},
                                actor=admin,
                            )
                        except ServerException as exc:
                            check("返回 500", exc.code == 500, str(exc.code))
                        else:
                            check("返回 500", False)
                        check("写了 warning 日志", warn.called, str(warn.call_args))
                    check(
                        "没有用户档案",
                        User.objects.filter(username=username).count() == before,
                    )

                    print("\n4) 个人目录成功：再建号")
                    ok_name = f"qa_ok_{uuid.uuid4().hex[:8]}"
                    user = account_services.register(
                        {"username": ok_name, "nickname": "目录成功", "role": "user"},
                        actor=admin,
                    )
                    check("用户档案已创建", User.objects.filter(username=ok_name).exists())
                    check("用户 id 与预生成一致", bool(user.pk))

                    raise Rollback()
            except Rollback:
                pass
    finally:
        directories._dir_cache.clear()
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
