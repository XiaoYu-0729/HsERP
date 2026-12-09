"""登录「企业选错」诊断回归。

背景：账号改为企业内唯一后，选错企业只会得到「账号或密码错误」，用户会误以为账号失效
（超级管理员 admin 实际归属 ERP-DEMO，选 HsERP-001 就会撞上）。本脚本锁定：

1. 密码正确但企业不对 → 400「该账号不属于所选企业」，而不是笼统的密码错误；
2. 密码错误 → 仍返回「账号或密码错误」（不泄露企业信息）；
3. 企业不存在 / 多企业同名未选企业 → 各自的明确提示；
4. 选对企业后 HTTP 登录成功，返回的用户带正确 enterpriseId；
5. 真实超管账号：按自身企业可登录、按另一家企业得到企业不匹配提示。

    python manage.py shell -c "exec(open('scripts/check_login_enterprise_hint.py', encoding='utf-8').read())"
"""
import json
import uuid

from django.db import transaction
from django.test import Client, override_settings

from apps.accounts import services as account_services
from apps.accounts.models import User
from apps.common.exceptions import ServerException
from apps.enterprises.models import Enterprise

PASSWORD = "QaLogin123456"
ENT_A = "QA-LOGIN-A"
ENT_B = "QA-LOGIN-B"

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


def make_user(username, enterprise):
    user = User(
        id=uuid.uuid4().hex,
        username=username,
        nickname=username,
        role="admin",
        enterprise_id=enterprise,
        work_status="active",
        is_active=True,
    )
    user.set_password(PASSWORD)
    user.save()
    return user


def attempt(fn):
    try:
        return fn(), None
    except ServerException as exc:
        return None, exc


def post_login(client, payload):
    response = client.post(
        "/api/auth/login/", data=json.dumps(payload), content_type="application/json"
    )
    return response.status_code, json.loads(response.content.decode("utf-8"))


def main():
    try:
        with transaction.atomic():
            Enterprise.objects.create(code=ENT_A, name="登录自检A")
            Enterprise.objects.create(code=ENT_B, name="登录自检B")
            make_user("qa_login_same", ENT_A)
            make_user("qa_login_same", ENT_B)

            print("\n1) 服务层：企业选错 / 密码错误 / 企业不存在")
            _, exc = attempt(lambda: account_services.login("qa_login_same", PASSWORD, "", ENT_B))
            # 两家企业都有同名账号且密码相同：按 ENT_B 应命中 B，不该报错
            check("同名两企业按各自企业均可登录", exc is None, getattr(exc, "message", ""))

            user, exc = attempt(
                lambda: account_services.login("qa_login_same", PASSWORD, "", "QA-NO-ENT")
            )
            check("企业不存在 400", getattr(exc, "code", None) == 400, getattr(exc, "message", ""))

            _, exc = attempt(lambda: account_services.login("qa_login_same", "WrongPass1", "", ENT_A))
            check(
                "密码错误仍是通用提示",
                getattr(exc, "code", None) == 400 and "账号或密码错误" == getattr(exc, "message", ""),
                getattr(exc, "message", ""),
            )

            # 只在一家企业有账号：拿另一家企业去登录 -> 企业不匹配提示
            make_user("qa_login_only_a", ENT_A)
            _, exc = attempt(lambda: account_services.login("qa_login_only_a", PASSWORD, "", ENT_B))
            check("密码对但企业不对 400", getattr(exc, "code", None) == 400, getattr(exc, "message", ""))
            check(
                "提示指向企业选择问题",
                exc is not None and "不属于所选企业" in getattr(exc, "message", ""),
                getattr(exc, "message", ""),
            )

            print("\n2) HTTP 登录（关闭验证码）")
            client = Client()
            with override_settings(AUTH_CAPTCHA_ENABLED=False):
                status, body = post_login(
                    client,
                    {"enterprise": ENT_A, "username": "qa_login_only_a", "password": PASSWORD},
                )
                check("选对企业登录成功", status == 200 and body.get("code") == 200, f"{status}/{body.get('code')}")
                check(
                    "返回用户带正确 enterpriseId",
                    (body.get("data") or {}).get("user", {}).get("enterpriseId") == ENT_A,
                    str((body.get("data") or {}).get("user", {}).get("enterpriseId")),
                )

                status, body = post_login(
                    client,
                    {"enterprise": ENT_B, "username": "qa_login_only_a", "password": PASSWORD},
                )
                check("选错企业返回企业不匹配提示", body.get("code") == 400, str(body.get("code")))
                check(
                    "HTTP 层提示文案正确",
                    "不属于所选企业" in (body.get("msg") or ""),
                    body.get("msg", ""),
                )

            print("\n3) 真实超管账号（admin）")
            admin = User.objects.filter(username="admin", role="superuser").first()
            if admin is None:
                check("存在超管账号", False, "库里没有 admin")
            else:
                own = admin.enterprise_id
                user, exc = attempt(lambda: account_services.login("admin", "Admin123456", "", own))
                check(f"按自身企业（{own}）可登录", exc is None, getattr(exc, "message", ""))
                other = "HsERP-001" if own != "HsERP-001" else "ERP-DEMO"
                _, exc = attempt(lambda: account_services.login("admin", "Admin123456", "", other))
                msg = getattr(exc, "message", "")
                check(
                    f"超管按另一家企业（{other}）登录被拒且给出所属企业",
                    exc is not None and "属于企业" in msg and own in msg,
                    msg,
                )

            raise Rollback()
    except Rollback:
        pass

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
