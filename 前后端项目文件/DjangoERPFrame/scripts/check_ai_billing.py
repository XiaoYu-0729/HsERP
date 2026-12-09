"""AI 计费校验：费率口径、输入/输出独立计价、余额拦截与充值。

费率标准（`AI_PRICE_INPUT_PER_1M` / `AI_PRICE_OUTPUT_PER_1M`，单位 **元 / 百万 token**）：

* 输入 3 元 / 百万 token
* 输出 15 元 / 百万 token
* 单次最低 `AI_MIN_CHARGE`（默认 0.01 元）

覆盖：

1. 口径换算：百万价 → 千 token 价；
2. **输入与输出独立计算**：分别把另一方置零，验证各自刚好落在 3 元 / 15 元；
3. 估算随提示词长度增长；
4. 余额 0 时提交被 402 拦截，且不创建会话、不发起调用；
5. 充值 → 扣费 → 余额与累计消费同步变化；
6. 超管免扣费、不受余额限制；
7. 充值金额校验（0 / 负数 / 非法 / 超上限）。

    python scripts/check_ai_billing.py
"""
from __future__ import annotations

import json
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from decimal import Decimal  # noqa: E402

from django.conf import settings  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import Client, override_settings  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.ai import billing, isolation  # noqa: E402
from apps.ai.models import AiBalance, AiConversation  # noqa: E402

PASSED = 0
FAILED = 0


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


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        FAILED += 1
        print(f"  [FAIL] {name}  {detail}")


def payload(res):
    return json.loads(res.content.decode("utf-8"))


def login(client: Client, username: str, password: str) -> dict:
    data = payload(client.get("/api/auth/captcha/"))["data"]
    code = cache.get(f"auth:captcha:{data['captchaId']}")
    res = payload(
        client.post(
            "/api/auth/login/",
            data=json.dumps(
                {"enterprise": _login_enterprise(username), "username": username, "password": password, "captchaId": data["captchaId"], "captchaCode": code}
            ),
            content_type="application/json",
        )
    )
    if res.get("code") != 200:
        raise SystemExit(f"登录失败：{username} -> {res.get('msg')}")
    return {"HTTP_AUTHORIZATION": f"Bearer {res['data']['accessToken']}"}


def cleanup_user(username: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT ID FROM T_ACCOUNT_USER WHERE USERNAME = %s", [username])
        row = cursor.fetchone()
    if not row:
        return
    user_id = row[0]
    for conversation in AiConversation.objects.filter(user_id=user_id):
        isolation.release(conversation)
        conversation.delete()
    AiBalance.objects.filter(user_id=user_id).delete()
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM T_ACCOUNT_USER WHERE ID = %s", [user_id])


def main() -> int:
    print("\n1) 费率口径")
    price = billing.price_config()
    check("输入 3 元 / 百万 token", price["inputPer1M"] == "3.00", price["inputPer1M"])
    check("输出 15 元 / 百万 token", price["outputPer1M"] == "15.00", price["outputPer1M"])
    check("换算每千 token：0.0030", price["inputPer1k"] == "0.0030", price["inputPer1k"])
    check("换算每千 token：0.0150", price["outputPer1k"] == "0.0150", price["outputPer1k"])

    print("\n2) 输入 / 输出分别独立计价")
    # 2,000,000 字符 → 1,000,000 输入 token。把输出置 0，结果应正好是 3.00 元
    with override_settings(AI_ESTIMATE_OUTPUT_TOKENS=0):
        input_only = billing.estimate_cost("a" * 2_000_000)
    check("100 万输入 token = 3.00 元", input_only == Decimal("3.00"), str(input_only))

    # 输入极小、输出 100 万 token，结果应正好是 15.00 元
    with override_settings(AI_PRICE_INPUT_PER_1M=0.0, AI_ESTIMATE_OUTPUT_TOKENS=1_000_000):
        output_only = billing.estimate_cost("a")
    check("100 万输出 token = 15.00 元", output_only == Decimal("15.00"), str(output_only))

    # 两者相加：50 万输入（1.5）+ 50 万输出（7.5）= 9.00
    with override_settings(AI_ESTIMATE_OUTPUT_TOKENS=500_000):
        mixed = billing.estimate_cost("a" * 1_000_000)
    check("输入输出叠加计费（1.5 + 7.5 = 9.00）", mixed == Decimal("9.00"), str(mixed))

    print("\n3) 估算随长度增长（最低价生效）")
    small = billing.estimate_cost("部门表有多少个部门？")
    bigger = billing.estimate_cost("部" * 2000)
    huge = billing.estimate_cost("部" * 20000)
    check("短问题走最低价 0.01", small == Decimal("0.01"), str(small))
    check("2000 字符 > 短问题", bigger >= small, f"{bigger} / {small}")
    check("20000 字符明显更高", huge > bigger, f"{huge} / {bigger}")

    cleanup_user("qa_bill")
    qa = User(
        username="qa_bill",
        nickname="计费校验",
        role="user",
        enterprise_id="ERP-DEMO",
        must_change_password=False,
        work_status="active",
    )
    qa.set_password("QaBill123456")
    qa.save()

    client = Client()
    auth_qa = login(client, "qa_bill", "QaBill123456")
    auth_admin = login(client, "admin", "Admin123456")
    created: list[str] = []

    try:
        print("\n4) 余额不足拦截")
        balance = payload(client.get("/api/ai/balance/", **auth_qa))["data"]
        check("新用户余额 0", balance["amount"] == "0.00", balance["amount"])
        check("非超管不受限标记为 false", balance["unlimited"] is False)

        res = payload(
            client.post(
                "/api/ai/chat/",
                data=json.dumps({"question": "部门表有多少个部门？"}),
                content_type="application/json",
                **auth_qa,
            )
        )
        data = res.get("data") or {}
        check("提交被 402 拦截", res.get("code") == 402, str(res.get("code")))
        check("带 reason=insufficient_balance", data.get("reason") == "insufficient_balance", str(data.get("reason")))
        check("带本次预计花费", data.get("cost") == "0.01", str(data.get("cost")))
        check("带充值引导路径", data.get("rechargePath") == "/ai/recharge", str(data.get("rechargePath")))
        check("拦截时未创建会话", AiConversation.objects.filter(user_id=qa.id).count() == 0)

        print("\n5) 充值金额校验")
        for bad, label in (("abc", "非数字"), (0, "零"), (-5, "负数"), (999999, "超上限")):
            bad_res = payload(
                client.post(
                    "/api/ai/recharge/", data=json.dumps({"amount": bad}), content_type="application/json", **auth_qa
                )
            )
            check(f"{label} 被拒（400）", bad_res.get("code") == 400, bad_res.get("msg"))

        print("\n6) 充值后扣费")
        charged = payload(
            client.post("/api/ai/recharge/", data=json.dumps({"amount": "10.00"}), content_type="application/json", **auth_qa)
        )
        check("充值 10 元成功", charged.get("code") == 200 and charged["data"]["amount"] == "10.00", charged["data"].get("amount"))

        # 直接调计费入口，不经过网关：计费正确性不该依赖 DSH 是否在线
        qa_user = User.objects.get(username="qa_bill")
        charge = billing.charge_for_call(qa_user, "请只回复两个字：收到")
        check("返回本次扣费金额", charge["cost"] == "0.01", json.dumps(charge, ensure_ascii=False))
        check("扣后余额 9.99", charge["balance"] == "9.99", str(charge["balance"]))
        row = AiBalance.objects.get(user_id=qa.id)
        check("余额已扣减", row.amount == Decimal("9.99"), str(row.amount))
        check("累计消费已累加", row.total_spent == Decimal("0.01"), str(row.total_spent))

        # 把单次最低价抬到 20 元（> 余额 9.99），验证余额不足时抛错且不扣钱
        with override_settings(AI_MIN_CHARGE=20.0):
            try:
                billing.charge_for_call(qa_user, "部")
                blocked = False
            except billing.InsufficientBalance as exc:
                blocked = True
                blocked_cost = str(exc.cost)
        check("余额不足时抛 InsufficientBalance", blocked, f"本次 {blocked_cost if blocked else '-'} 元 / 余额 9.99 元")
        check("阻断后余额未被扣", AiBalance.objects.get(user_id=qa.id).amount == Decimal("9.99"))

        print("\n7) 超管免扣费")
        admin_user = User.objects.get(username="admin")
        admin_charge = billing.charge_for_call(admin_user, "请只回复两个字：收到")
        check("超管 free=true", admin_charge["free"] is True, json.dumps(admin_charge, ensure_ascii=False))
        check("超管不计费（cost 0）", admin_charge["cost"] == "0.00", admin_charge["cost"])
        admin_row = billing.get_balance(admin_user)
        check("超管余额保持 0（不扣费）", admin_row.amount == Decimal("0.00"), str(admin_row.amount))
    finally:
        for conversation_id in created:
            if not conversation_id:
                continue
            row = AiConversation.objects.filter(id=conversation_id).first()
            if row:
                isolation.release(row)
                row.delete()
        cleanup_user("qa_bill")

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
