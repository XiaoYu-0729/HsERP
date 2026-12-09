"""账号（username）格式规则的回归用例。

    python scripts/check_username_rules.py

覆盖需求里点名的四类场景 + 边界：

* 纯数字（工号形态）、纯符号（下划线）、字母数字混合、含非法字符；
* 长度边界（4 / 20 通过，3 / 21 拒绝）；
* 首尾是点或连字符（拒绝）；
* 空值（拒绝）、唯一性（完全同名拒绝；仅大小写不同视为两个账号）；
* 关联流程：用纯数字账号能登录、能在用户列表里被搜到。

规则来源：``apps/accounts/services.py`` 的 ``USERNAME_MIN`` / ``USERNAME_MAX`` /
``USERNAME_CHARSET_RE`` / ``USERNAME_EDGE_RE``（前端 ``src/utils/username.ts`` 是同一套规则的副本）。

脚本用超管身份走真实接口建号，结束时删除本次创建的全部账号与它们的登录日志。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django
from django.db import connection  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from django.test.utils import override_settings  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.system.models import LoginLog  # noqa: E402

PASSED, FAILED = [], []
ACCEPTED: list[str] = []      # 本次成功创建的账号（用于清理与后续关联断言）
ADMIN_PASSWORD = "Admin123456"

# (账号, 期望是否创建成功, 期望错误里包含的关键字, 场景说明)
CASES: list[tuple[str, bool, str, str]] = [
    # —— 允许：不要求包含字母 ——
    ("20260001", True, "", "纯数字（工号形态）"),
    ("____", True, "", "纯符号（下划线）"),
    ("1234_-5", True, "", "数字 + 符号混合（连字符在中间）"),
    ("erp2026", True, "", "字母 + 数字混合"),
    ("erp.2026", True, "", "含点（点不在首尾）"),
    ("1234", True, "", "最短 4 位（纯数字）"),
    ("a123456789012345678", True, "", "19 位（接近上限）"),
    ("a1234567890123456789", True, "", "最长 20 位"),
    ("_1234", True, "", "下划线开头"),
    # —— 拒绝：长度 ——
    ("123", False, "长度", "3 位（过短）"),
    ("a12345678901234567890", False, "长度", "21 位（过长）"),
    # —— 拒绝：首尾形状 ——
    (".abcd", False, "开头或结尾", "点开头"),
    ("abcd-", False, "开头或结尾", "连字符结尾"),
    # —— 拒绝：非法字符 ——
    ("abc 123", False, "仅支持", "含空格"),
    ("张三1234", False, "仅支持", "含中文"),
    ("abc@123", False, "仅支持", "含 @"),
    ("abc#123", False, "仅支持", "含 #"),
    ("abc/123", False, "仅支持", "含斜杠"),
    # —— 拒绝：空值 ——
    ("", False, "不能为空", "空值"),
    ("   ", False, "不能为空", "全空格"),
]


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


def login(username: str, password: str) -> tuple[Client, str]:
    client = Client()
    with override_settings(AUTH_CAPTCHA_ENABLED=False):
        body = client.post(
            "/api/auth/login/",
            data=json.dumps({"enterprise": _login_enterprise(username), "username": username, "password": password}),
            content_type="application/json",
        ).json()
    return client, body


def create_user(client: Client, token: str, username: str, nickname: str = "规则用例") -> dict:
    return client.post(
        "/api/auth/users/",
        data=json.dumps({"username": username, "nickname": nickname, "role": "user"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    ).json()


# 全部用例用到的账号名：清理时按这份清单删（不只是「创建成功」的那些），
# 避免「本以为会失败、结果创建成功」的用例把脏数据留在库里
ALL_TEST_NAMES = {name for name, *_ in CASES} | {"ErpCase01", "erpcase01", "20261234"}


def purge() -> None:
    """删除本次用例创建的账号（**原生 SQL**）。

    为什么不用 ``User.objects.filter(...).delete()``：``django_admin_log`` 已被 DROP，
    Django 的级联收集会去查它并抛 42S02，导致清理失败、测试账号留在库里。
    这里按「登录日志 → 数字内码桥 → 账号」顺序手工清理，避免外键残留。
    """
    targets = list(ALL_TEST_NAMES)
    if not targets:
        return
    placeholders = ",".join(["%s"] * len(targets))
    LoginLog.objects.filter(username__in=targets).delete()
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT id FROM T_ACCOUNT_USER WHERE username IN ({placeholders})", targets
        )
        ids = [row[0] for row in cursor.fetchall()]
        if ids:
            id_marks = ",".join(["%s"] * len(ids))
            cursor.execute(f"DELETE FROM T_USER_REF WHERE USER_ID IN ({id_marks})", ids)
            cursor.execute(f"DELETE FROM T_ACCOUNT_USER WHERE id IN ({id_marks})", ids)


def main() -> int:
    print("=" * 68)
    print("账号格式规则回归")
    print("=" * 68)

    purge()  # 先清一次上一轮的残留（含「本该失败却创建成功」的用例）
    client, body = login("admin", ADMIN_PASSWORD)
    if body.get("code") != 200:
        print(f"[SKIP] 超管登录失败：{body.get('msg')}")
        return 1
    token = body["data"]["accessToken"]

    print("\n== 1. 格式校验矩阵 ==")
    for username, should_pass, keyword, scene in CASES:
        result = create_user(client, token, username)
        code, msg = result.get("code"), result.get("msg", "")
        if should_pass:
            ok = code == 200
            check(f"{scene}「{username}」可创建", ok, f"code={code} msg={msg}")
            if ok:
                ACCEPTED.append(username)
        else:
            ok = code == 400 and keyword in msg
            check(f"{scene}「{username}」被拒绝", ok, f"code={code} msg={msg}")

    print("\n== 2. 唯一性（大小写敏感） ==")
    mixed = "ErpCase01"
    created = create_user(client, token, mixed)
    if created.get("code") == 200:
        ACCEPTED.append(mixed)
    check(f"先建「{mixed}」", created.get("code") == 200, created.get("msg"))
    dup_exact = create_user(client, token, mixed)
    check("同名再建被拒绝", dup_exact.get("code") == 400 and "已存在" in dup_exact.get("msg", ""), dup_exact.get("msg"))
    dup_case = create_user(client, token, mixed.lower())
    check(
        "仅大小写不同可建（AA / aa 是两个账号）",
        dup_case.get("code") == 200,
        dup_case.get("msg"),
    )
    if dup_case.get("code") == 200:
        ACCEPTED.append(mixed.lower())
    dup_digit = create_user(client, token, "20260001")
    check("纯数字账号重复被拒绝", dup_digit.get("code") == 400 and "已存在" in dup_digit.get("msg", ""), dup_digit.get("msg"))

    print("\n== 3. 关联流程：登录 ==")
    digits_pwd = None
    # 重新建一个纯数字账号，拿它的初始密码去登录（首次登录会要求改密，但登录本身应成功）
    fresh = "20261234"
    created_fresh = create_user(client, token, fresh)
    if created_fresh.get("code") == 200:
        ACCEPTED.append(fresh)
        digits_pwd = created_fresh["data"].get("initialPassword")
    check(f"纯数字账号「{fresh}」创建成功", created_fresh.get("code") == 200, created_fresh.get("msg"))
    check("创建响应回显初始密码", bool(digits_pwd))
    if digits_pwd:
        _, login_body = login(fresh, digits_pwd)
        check("纯数字账号可登录", login_body.get("code") == 200, login_body.get("msg"))
        if login_body.get("code") == 200:
            check(
                "登录成功的账号就是它",
                login_body["data"]["user"]["username"] == fresh,
                login_body["data"]["user"]["username"],
            )

    print("\n== 4. 关联流程：查询 ==")
    listed = client.get(
        "/api/auth/users/?keyword=20260001&pageSize=50",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    ).json()["data"]
    names = [item["username"] for item in listed["list"]]
    check("按纯数字关键字能搜到该账号", "20260001" in names, f"命中 {names}")

    print("\n== 5. 清理 ==")
    purge()
    left_user = User.objects.filter(username__in=list(ALL_TEST_NAMES)).count()
    left_log = LoginLog.objects.filter(username__in=list(ALL_TEST_NAMES)).count()
    print(f"  删除 {len(ACCEPTED)} 个测试账号 | 残留账号 {left_user} | 残留日志 {left_log}")

    print("\n" + "=" * 68)
    print(f"通过 {len(PASSED)} 项，失败 {len(FAILED)} 项")
    for item in FAILED:
        print("  - " + item)
    return 0 if not FAILED else 1


if __name__ == "__main__":
    raise SystemExit(main())
