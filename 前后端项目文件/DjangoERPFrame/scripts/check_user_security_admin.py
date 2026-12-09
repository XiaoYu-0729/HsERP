"""用户权限 / 账号状态管理回归（superuser + admin 边界）。

覆盖：
1. admin 可调整本企业非超管账号的权限（admin/user 两档）；
2. admin 不能调整其它企业账号、不能授予超管、不能操作超管；
3. admin 可启用/禁用本企业非超管账号，跨企业与超管账号 403；
4. 普通用户调用角色/状态接口 403；
5. 通用编辑接口的 permission/workStatus 也走同一套校验，不能绕过；
6. admin 不能修改自己。

    python manage.py shell -c "exec(open('scripts/check_user_security_admin.py', encoding='utf-8').read())"
"""
import json
import uuid

from django.db import transaction
from django.test import RequestFactory

from apps.accounts.models import User
from apps.accounts.views_user import (
    UserDetailView,
    UserRoleView,
    UserStatusView,
)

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


def make_user(username, role, enterprise):
    user = User(
        id=uuid.uuid4().hex,
        username=username,
        nickname=username,
        role=role,
        enterprise_id=enterprise,
        work_status="active",
        is_active=True,
    )
    user.set_unusable_password()
    user.save()
    return user


def call(view, actor, user_id, payload, path="/api/auth/users/x/"):
    request = RequestFactory().put(path, data=json.dumps(payload), content_type="application/json")
    request.user = actor
    response = view.as_view()(request, user_id=user_id)
    return json.loads(response.content.decode("utf-8"))


def reset(user, role="user"):
    User.objects.filter(pk=user.pk).update(
        role=role, is_active=True, work_status="active", is_superuser=False, is_staff=False,
    )
    user.refresh_from_db()


def main():
    try:
        with transaction.atomic():
            super_a = make_user("qa_super_a", "superuser", "ENT-A")
            admin_a = make_user("qa_admin_a", "admin", "ENT-A")
            admin_b = make_user("qa_admin_b", "admin", "ENT-B")
            target_a = make_user("qa_target_a", "user", "ENT-A")
            target_b = make_user("qa_target_b", "user", "ENT-B")
            super_b = make_user("qa_super_b", "superuser", "ENT-B")

            print("\n1) admin 调整本企业权限")
            body = call(UserRoleView, admin_a, target_a.id, {"role": "admin"})
            check("admin 可把本企业用户提升为 admin", body["code"] == 200, body.get("msg", ""))
            check("权限已写入", User.objects.get(pk=target_a.pk).role == "admin")
            reset(target_a)
            body = call(UserRoleView, admin_a, target_a.id, {"role": "user"})
            check("admin 可把本企业 admin 降为 user", body["code"] == 200, body.get("msg", ""))

            print("\n2) admin 越权边界")
            body = call(UserRoleView, admin_a, target_b.id, {"role": "admin"})
            check("跨企业调权限 403", body["code"] == 403, body.get("msg", ""))
            body = call(UserRoleView, admin_a, target_a.id, {"role": "superuser"})
            check("admin 授予超管 403", body["code"] == 403, body.get("msg", ""))
            body = call(UserRoleView, admin_a, super_b.id, {"role": "user"})
            check("admin 操作超管 403", body["code"] == 403, body.get("msg", ""))
            body = call(UserRoleView, admin_a, admin_a.id, {"role": "user"})
            check("admin 改自己权限 400", body["code"] == 400, body.get("msg", ""))

            print("\n3) admin 启停本企业账号")
            reset(target_a)
            body = call(UserStatusView, admin_a, target_a.id, {"isActive": False})
            check("admin 可禁用本企业用户", body["code"] == 200, body.get("msg", ""))
            target_a.refresh_from_db()
            check("禁用后 work_status/is_active 同步", target_a.work_status == "disabled" and target_a.is_active is False)
            body = call(UserStatusView, admin_a, target_a.id, {"isActive": True})
            check("admin 可重新启用本企业用户", body["code"] == 200, body.get("msg", ""))
            body = call(UserStatusView, admin_a, target_b.id, {"isActive": False})
            check("跨企业启停 403", body["code"] == 403, body.get("msg", ""))
            body = call(UserStatusView, admin_a, super_b.id, {"isActive": False})
            check("启停超管 403", body["code"] == 403, body.get("msg", ""))
            body = call(UserStatusView, admin_a, admin_a.id, {"isActive": False})
            check("禁用自己 400", body["code"] == 400, body.get("msg", ""))

            print("\n4) 普通用户禁止")
            body = call(UserRoleView, target_a, target_a.id, {"role": "admin"})
            check("普通用户调权限 403", body["code"] == 403, body.get("msg", ""))
            body = call(UserStatusView, target_a, target_a.id, {"isActive": False})
            check("普通用户启停 403", body["code"] == 403, body.get("msg", ""))

            print("\n5) 通用编辑接口同样受限")
            body = call(UserDetailView, admin_a, target_b.id, {"workStatus": "disabled"})
            check("通用编辑跨企业改状态 403", body["code"] == 403, body.get("msg", ""))
            body = call(UserDetailView, admin_a, target_a.id, {"workStatus": "disabled"})
            check("通用编辑本企业改状态 200", body["code"] == 200, body.get("msg", ""))
            reset(target_a)
            body = call(UserDetailView, admin_a, target_a.id, {"permission": "superuser"})
            check("通用编辑授予超管 403", body["code"] == 403, body.get("msg", ""))
            body = call(UserDetailView, admin_a, target_a.id, {"permission": "admin"})
            check("通用编辑本企业改 admin 200", body["code"] == 200, body.get("msg", ""))

            print("\n6) superuser 全局")
            body = call(UserRoleView, super_a, target_b.id, {"role": "admin"})
            check("超管可调跨企业用户权限", body["code"] == 200, body.get("msg", ""))
            body = call(UserStatusView, super_a, target_b.id, {"isActive": False})
            check("超管可跨企业启停", body["code"] == 200, body.get("msg", ""))

            raise Rollback()
    except Rollback:
        pass

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
