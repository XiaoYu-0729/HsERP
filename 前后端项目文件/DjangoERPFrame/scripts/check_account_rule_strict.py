"""账号三条硬规则回归：大小写敏感 / 登录必须带企业 / 超管账号名全局独占。

1. 同一企业内 ``AA`` 与 ``aa`` 是两个账号（库上 username 为 CS 排序规则）；
2. 登录**必须**带企业，不再有「账号全库唯一就放行」的兜底；
3. 超级管理员的账号名全局独占：任何企业都不能再有同名账号，反之超管也不能重名。

    python manage.py shell -c "exec(open('scripts/check_account_rule_strict.py', encoding='utf-8').read())"
"""
import json
import uuid

from django.db import transaction
from django.test import Client, override_settings

from apps.accounts import services
from apps.accounts.models import ROLE_SUPER, User
from apps.common.exceptions import ServerException
from apps.enterprises.models import Enterprise

PASSWORD = "QaStrict123456"
ENT_A = "QA-STRICT-A"
ENT_B = "QA-STRICT-B"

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


def make_user(username, enterprise, role="admin", password=PASSWORD):
    user = User(
        id=uuid.uuid4().hex, username=username, nickname=username,
        role=role, enterprise_id=enterprise, work_status="active", is_active=True,
    )
    user.set_password(password)
    user.save()
    return user


def attempt(fn):
    try:
        return fn(), None
    except ServerException as exc:
        return None, exc


def main():
    try:
        with transaction.atomic():
            Enterprise.objects.create(code=ENT_A, name="账号规则A")
            Enterprise.objects.create(code=ENT_B, name="账号规则B")
            actor = make_user("qa_strict_actor", ENT_A)
            make_user("qa_strict_actor_b", ENT_B)

            print("\n1) 大小写敏感：AaCase01 / aacase01 是两个账号")
            upper, exc = attempt(
                lambda: services.register(
                    {"username": "AaCase01", "nickname": "大写", "role": "user"}, actor=actor
                )
            )
            check("AaCase01 创建成功", exc is None, getattr(exc, "message", ""))
            lower, exc = attempt(
                lambda: services.register(
                    {"username": "aacase01", "nickname": "小写", "role": "user"}, actor=actor
                )
            )
            check("aacase01 同企业创建成功（不视为重名）", exc is None, getattr(exc, "message", ""))
            _, exc = attempt(
                lambda: services.register(
                    {"username": "AaCase01", "nickname": "重复", "role": "user"}, actor=actor
                )
            )
            check("AaCase01 重复创建 400", getattr(exc, "code", None) == 400, getattr(exc, "message", ""))

            if upper is not None:
                upper.set_password(PASSWORD)
                upper.save(update_fields=["password"])
            if lower is not None:
                lower.set_password(PASSWORD)
                lower.save(update_fields=["password"])

            print("\n2) 登录：大小写严格匹配，且必须带企业")
            for name in ("AaCase01", "aacase01"):
                user, exc = attempt(lambda n=name: services.login(n, PASSWORD, "", ENT_A))
                check(f"{name} 可登录且命中自身", exc is None and user.username == name, getattr(exc, "message", ""))
            _, exc = attempt(lambda: services.login("Aacase01", PASSWORD, "", ENT_A))
            check("Aacase01 不匹配（视为另一个账号）", getattr(exc, "code", None) == 400, getattr(exc, "message", ""))
            _, exc = attempt(lambda: services.login("AaCase01", PASSWORD, "", ""))
            check(
                "未带企业直接 400",
                getattr(exc, "code", None) == 400 and "选择所属企业" in getattr(exc, "message", ""),
                getattr(exc, "message", ""),
            )

            print("\n3) 超管账号名全局独占")
            make_user("qa_super_name", ENT_A, role=ROLE_SUPER)
            _, exc = attempt(
                lambda: services.register(
                    {"username": "qa_super_name", "nickname": "冒用", "role": "user"},
                    actor=make_user("qa_strict_actor_b2", ENT_B),
                )
            )
            check(
                "别家企业不能用超管账号名",
                getattr(exc, "code", None) == 400 and "超级管理员账号不允许使用" in getattr(exc, "message", ""),
                getattr(exc, "message", ""),
            )
            make_user("qa_taken_name", ENT_A)
            _, exc = attempt(
                lambda: services.assert_username_available("qa_taken_name", None, ENT_B, ROLE_SUPER)
            )
            check(
                "创建超管时名字已被占用 400",
                getattr(exc, "code", None) == 400 and "超级管理员账号不允许重名" in getattr(exc, "message", ""),
                getattr(exc, "message", ""),
            )
            # 同名同企业：仍先报「已存在」
            _, exc = attempt(
                lambda: services.assert_username_available("qa_super_name", None, ENT_A)
            )
            check("同企业同名仍报已存在", getattr(exc, "code", None) == 400, getattr(exc, "message", ""))

            print("\n4) HTTP 登录同样强制企业")
            client = Client()
            with override_settings(AUTH_CAPTCHA_ENABLED=False):
                no_ent = client.post(
                    "/api/auth/login/",
                    data=json.dumps({"username": "AaCase01", "password": PASSWORD}),
                    content_type="application/json",
                ).json()
                check(
                    "HTTP 无企业被拒",
                    no_ent.get("code") == 400 and "选择所属企业" in (no_ent.get("msg") or ""),
                    no_ent.get("msg", ""),
                )
                with_ent = client.post(
                    "/api/auth/login/",
                    data=json.dumps(
                        {"enterprise": ENT_A, "username": "AaCase01", "password": PASSWORD}
                    ),
                    content_type="application/json",
                ).json()
                check(
                    "HTTP 带企业登录成功",
                    with_ent.get("code") == 200
                    and (with_ent.get("data") or {}).get("user", {}).get("enterpriseId") == ENT_A,
                    str(with_ent.get("code")),
                )

            raise Rollback()
    except Rollback:
        pass

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
