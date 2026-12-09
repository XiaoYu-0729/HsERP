"""登录日志「企业隔离 + 切换企业」回归用例。

    python scripts/check_login_log_isolation.py

覆盖的规则（与需求逐条对应）：

* C1 登录记录只落在登录时所在的企业；
* C2 列表只返回**当前企业**的记录（每次查询都逐行核对 ``enterprise_id``，
  这是「切换后仍能看到原企业日志」这类越权问题的核心断言）；
* C3 切换企业：原企业那条会话**以「切换企业」收尾**（原企业只留退出记录），
  新企业**另起一条登录记录**；
* C4 原企业看不到新企业的登录行，新企业也看不到原企业的退出行；
* C5 切回原企业：链式追加，任意时刻「进行中」的记录恒为 1 条；
* C6 登出只收尾当前企业那条，历史行的退出方式不被改动；
* C7 非超管（管理员）同样只能看到本企业。

脚本自带数据清理：临时账号 ``qa_iso_*`` 及其日志在结束时全部删除。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import override_settings  # noqa: E402

from apps.accounts.models import (  # noqa: E402
    ROLE_ADMIN,
    ROLE_SUPER,
    ROLE_USER,
    WORK_STATUS_ACTIVE,
    User,
)
from apps.accounts import tokens as token_service  # noqa: E402
from apps.enterprises.models import Enterprise  # noqa: E402
from apps.system.models import LoginLog  # noqa: E402

PASSED, FAILED = [], []
USER_PREFIX = "qa_iso_"
PASSWORD = "Qa@123456"
ENTERPRISE_A = "001"         # 示例公司
ENTERPRISE_B = "HsERP-001"   # HsERP


def _login_enterprise(username: str) -> str:
    """登录必须带企业：脚本里按账号从库里取归属企业（服务端已禁止无企业登录）。"""
    from apps.accounts.models import User
    from apps.enterprises.models import Enterprise

    code = (
        User.objects.filter(username=username).values_list("enterprise_id", flat=True).first()
        or ""
    )
    # 登录现在强制带企业，且企业必须存在；校验脚本常用临时企业编号，这里补建档
    if code and not Enterprise.objects.filter(code=code).exists():
        Enterprise.objects.get_or_create(code=code, defaults={"name": code})
    return code


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        PASSED.append(name)
        print(f"  [PASS] {name}")
    else:
        FAILED.append(f"{name} {detail}")
        print(f"  [FAIL] {name} {detail}")


def payload(response) -> dict:
    return response.json()


def make_user(username: str, role: str, enterprise: str) -> User:
    user = User.objects.filter(username=username).first() or User(username=username)
    user.nickname = username
    user.role = role
    user.enterprise_id = enterprise
    user.work_status = WORK_STATUS_ACTIVE
    user.is_active = True
    user.is_superuser = role == ROLE_SUPER
    user.set_password(PASSWORD)
    user.save()
    return user


def login(username: str) -> tuple[Client, str, str]:
    """登录并返回 (client, access_token, sid)。sid 用来在库里定位这条会话的日志链。"""
    client = Client()
    with override_settings(AUTH_CAPTCHA_ENABLED=False):
        body = payload(
            client.post(
                "/api/auth/login/",
                data=json.dumps({"enterprise": _login_enterprise(username), "username": username, "password": PASSWORD}),
                content_type="application/json",
            )
        )
    assert body["code"] == 200, body
    refresh = client.cookies[settings.JWT_REFRESH_COOKIE].value
    return client, body["data"]["accessToken"], token_service.sid_from_refresh(refresh)


def list_logs(client: Client, token: str, **params) -> dict:
    query = {"pageSize": 100, **params}
    return payload(
        client.get(
            f"/api/system/logs/login/?{ '&'.join(f'{k}={v}' for k, v in query.items()) }",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )
    )["data"]


def enterprise_of(log_ids) -> set[str]:
    """把接口返回的行 id 换回库里的企业编号，用于逐行核对边界。"""
    return set(LoginLog.objects.filter(id__in=list(log_ids)).values_list("enterprise_id", flat=True))


def session_rows(sid: str) -> list[LoginLog]:
    return list(LoginLog.objects.filter(session_id=sid).order_by("login_at", "id"))


def open_rows(sid: str) -> list[LoginLog]:
    return [row for row in session_rows(sid) if row.logout_at is None]


def purge_test_data() -> None:
    """先删日志（无外键，随时可删），再删账号。"""
    LoginLog.objects.filter(username__startswith=USER_PREFIX).delete()
    User.objects.filter(username__startswith=USER_PREFIX).delete()


def main() -> int:
    print("=" * 68)
    print("登录日志企业隔离 / 切换企业 回归")
    print("=" * 68)

    if not Enterprise.objects.filter(code=ENTERPRISE_A).exists() or not Enterprise.objects.filter(
        code=ENTERPRISE_B
    ).exists():
        print(f"[SKIP] 需要两家企业：{ENTERPRISE_A} 与 {ENTERPRISE_B}")
        return 1

    ent_a = Enterprise.objects.get(code=ENTERPRISE_A)
    ent_b = Enterprise.objects.get(code=ENTERPRISE_B)
    purge_test_data()
    base_a = LoginLog.objects.filter(enterprise_id=ENTERPRISE_A).count()
    base_b = LoginLog.objects.filter(enterprise_id=ENTERPRISE_B).count()

    print("\n== C0 准备：临时超管（企业 A）==")
    make_user(f"{USER_PREFIX}super", ROLE_SUPER, ENTERPRISE_A)
    client, token, sid = login(f"{USER_PREFIX}super")
    check("登录后企业为 A", User.objects.get(username=f"{USER_PREFIX}super").enterprise_id == ENTERPRISE_A)

    # ---- C1 登录记录归属 ------------------------------------------------
    print("\n== C1 登录记录的归属企业 ==")
    rows = session_rows(sid)
    check("只生成 1 条登录记录", len(rows) == 1, f"实际 {len(rows)}")
    check("归属企业 = A", rows and rows[0].enterprise_id == ENTERPRISE_A, rows and rows[0].enterprise_id)
    check("退出时间为空", rows and rows[0].logout_at is None)

    # ---- C2 列表只返回本企业 --------------------------------------------
    print("\n== C2 列表企业边界（A）==")
    data_a = list_logs(client, token)
    ids_a = [item["id"] for item in data_a["list"]]
    check("列表包含刚才的登录记录", rows[0].id in ids_a)
    check(
        "返回的每一行都属于 A",
        enterprise_of(ids_a) == {ENTERPRISE_A},
        f"实际企业集合 {enterprise_of(ids_a)}",
    )
    check("total = A 企业行数", data_a["total"] == base_a + 1, f"接口 {data_a['total']} / 库里 {base_a + 1}")
    check("回显 enterpriseId = A", data_a.get("enterpriseId") == ENTERPRISE_A, data_a.get("enterpriseId"))

    # ---- C3 切换 A → B --------------------------------------------------
    print("\n== C3 切换企业 A→B 的日志生成 ==")
    switched = payload(
        client.put(
            "/api/enterprises/bind/",
            data=json.dumps({"enterpriseId": str(ent_b.id)}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )
    )
    check("切换成功", switched["code"] == 200, switched.get("msg"))
    check(
        "账号归属已切到 B",
        User.objects.get(username=f"{USER_PREFIX}super").enterprise_id == ENTERPRISE_B,
    )

    rows = session_rows(sid)
    a_rows = [row for row in rows if row.enterprise_id == ENTERPRISE_A]
    b_rows = [row for row in rows if row.enterprise_id == ENTERPRISE_B]
    check("A 企业保留 1 条（原会话）", len(a_rows) == 1, f"实际 {len(a_rows)}")
    check("A 企业那条已收尾为「切换企业」", bool(a_rows) and a_rows[0].logout_type == "switch", a_rows and a_rows[0].logout_type)
    check("A 企业那条已关闭（有退出时间）", bool(a_rows) and a_rows[0].logout_at is not None)
    check("B 企业新增 1 条登录记录", len(b_rows) == 1, f"实际 {len(b_rows)}")
    check("B 企业那条为进行中", bool(b_rows) and b_rows[0].logout_at is None)
    check("两条属于同一个会话 sid", bool(a_rows) and bool(b_rows) and a_rows[0].session_id == b_rows[0].session_id)
    check("进行中的记录恒为 1 条", len(open_rows(sid)) == 1, f"实际 {len(open_rows(sid))}")

    # ---- C4 切换后只看到新企业 ------------------------------------------
    print("\n== C4 切换后（B）的可见性 ==")
    data_b = list_logs(client, token)
    ids_b = [item["id"] for item in data_b["list"]]
    check("B 列表包含 B 的新登录记录", b_rows and b_rows[0].id in ids_b)
    check("B 列表不含 A 的退出记录", a_rows and a_rows[0].id not in ids_b)
    check(
        "返回的每一行都属于 B",
        enterprise_of(ids_b) == {ENTERPRISE_B},
        f"实际企业集合 {enterprise_of(ids_b)}",
    )
    check("total = B 企业行数", data_b["total"] == base_b + 1, f"接口 {data_b['total']} / 库里 {base_b + 1}")
    check("回显 enterpriseId = B", data_b.get("enterpriseId") == ENTERPRISE_B, data_b.get("enterpriseId"))

    # ---- C5 切回 A ------------------------------------------------------
    print("\n== C5 切回原企业 B→A ==")
    payload(
        client.put(
            "/api/enterprises/bind/",
            data=json.dumps({"enterpriseId": str(ent_a.id)}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )
    )
    data_a2 = list_logs(client, token)
    ids_a2 = [item["id"] for item in data_a2["list"]]
    rows = session_rows(sid)
    b_rows = [row for row in rows if row.enterprise_id == ENTERPRISE_B]
    check("B 企业那条已收尾为「切换企业」", bool(b_rows) and b_rows[-1].logout_type == "switch")
    check("A 企业重新出现进行中的记录", len([r for r in rows if r.enterprise_id == ENTERPRISE_A and r.logout_at is None]) == 1)
    check("A 列表不含 B 的记录", all(row_id not in ids_a2 for row_id in [r.id for r in b_rows]))
    check(
        "返回的每一行都属于 A",
        enterprise_of(ids_a2) == {ENTERPRISE_A},
        f"实际企业集合 {enterprise_of(ids_a2)}",
    )
    check("进行中的记录仍恒为 1 条", len(open_rows(sid)) == 1, f"实际 {len(open_rows(sid))}")

    # ---- C6 登出 --------------------------------------------------------
    print("\n== C6 登出只收尾当前企业那条 ==")
    out = payload(client.post("/api/auth/logout/", HTTP_AUTHORIZATION=f"Bearer {token}"))
    check("登出成功", out["code"] == 200, out.get("msg"))
    rows = session_rows(sid)
    a_open = [r for r in rows if r.enterprise_id == ENTERPRISE_A and r.logout_at is None]
    b_last = [r for r in rows if r.enterprise_id == ENTERPRISE_B][-1]
    check("A 无进行中记录", not a_open, f"剩余 {len(a_open)}")
    check("最后一条退出方式 = 主动退出", rows[-1].logout_type == "manual", rows[-1].logout_type)
    check("B 那条退出方式未被改动（仍是 switch）", b_last.logout_type == "switch", b_last.logout_type)

    # ---- C7 管理员同样只看到本企业 --------------------------------------
    print("\n== C7 非超管（管理员）的企业边界 ==")
    make_user(f"{USER_PREFIX}admin", ROLE_ADMIN, ENTERPRISE_A)
    admin_client, admin_token, _ = login(f"{USER_PREFIX}admin")
    data_admin = list_logs(admin_client, admin_token)
    ids_admin = [item["id"] for item in data_admin["list"]]
    check(
        "管理员返回的每一行都属于 A",
        enterprise_of(ids_admin) == {ENTERPRISE_A},
        f"实际企业集合 {enterprise_of(ids_admin)}",
    )
    check("管理员看不到 B 的记录", all(row_id not in ids_admin for row_id in [r.id for r in session_rows(sid) if r.enterprise_id == ENTERPRISE_B]))

    # ---- C8 普通用户无权访问 --------------------------------------------
    print("\n== C8 普通用户无权访问日志接口 ==")
    make_user(f"{USER_PREFIX}user", ROLE_USER, ENTERPRISE_A)
    user_client, user_token, _ = login(f"{USER_PREFIX}user")
    denied = payload(
        user_client.get("/api/system/logs/login/", HTTP_AUTHORIZATION=f"Bearer {user_token}")
    )
    check("普通用户 403", denied["code"] == 403, f"{denied['code']} {denied.get('msg')}")

    # ---- 清理 -----------------------------------------------------------
    print("\n== 清理测试数据 ==")
    purge_test_data()
    print(f"  剩余 {USER_PREFIX}* 账号 = {User.objects.filter(username__startswith=USER_PREFIX).count()}")
    print(f"  剩余 {USER_PREFIX}* 日志 = {LoginLog.objects.filter(username__startswith=USER_PREFIX).count()}")

    print("\n" + "=" * 68)
    print(f"通过 {len(PASSED)} 项，失败 {len(FAILED)} 项")
    for item in FAILED:
        print("  - " + item)
    return 0 if not FAILED else 1


if __name__ == "__main__":
    raise SystemExit(main())
