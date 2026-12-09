"""校验「AI 预算校验 / 余额拦截」：AI 助手与报表 AI 共用规则、各自单价。

覆盖：

1. **单价**：报表 AI 输入 40.5 / 输出 13.5 元每百万 token；AI 助手仍是 3 / 15（不变）；
2. **拦截**：余额 0 时 `ensure_report_ai_budget` 抛 `InsufficientBalance`，文案含「余额不足」
   与「AI助手 → 充值」，并带 `rechargePath=/ai/recharge`；
3. **放行 + 预扣**：余额够时按"输入/输出各自单价"扣费，余额同步减少；
4. **超管豁免**：`role=superuser` 不校验、不扣费（`free=True`）；
5. **接线**：代理只对 `/jmreport/ai/**` 走闸门，且闸门在转发前调用。

用法：``python scripts/check_ai_budget.py``
"""
from __future__ import annotations

import os
import sys
from decimal import Decimal
from types import SimpleNamespace

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from apps.ai import billing  # noqa: E402
from apps.ai.models import AiBalance  # noqa: E402
from apps.report import ai_budget  # noqa: E402

PASSED = 0
FAILED = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"  [PASS] {name}  {detail}".rstrip())
    else:
        FAILED += 1
        print(f"  [FAIL] {name}  {detail}".rstrip())


def main() -> int:
    print("1) 单价与成本计算")
    # 报表 AI：输入 100 万 token = 40.5 元；输出 100 万 token = 13.5 元
    cost_in = billing.cost_of(1_000_000, 0, price_in=40.5, price_out=13.5, min_charge=0)
    cost_out = billing.cost_of(0, 1_000_000, price_in=40.5, price_out=13.5, min_charge=0)
    check("报表 AI 输入 40.5 元/百万", cost_in == Decimal("40.50"), str(cost_in))
    check("报表 AI 输出 13.5 元/百万", cost_out == Decimal("13.50"), str(cost_out))
    # 助手口径不变：3 / 15
    check(
        "AI 助手仍是 3 / 15 元每百万",
        billing.cost_of(1_000_000, 0, price_in=3.0, price_out=15.0, min_charge=0) == Decimal("3.00")
        and billing.cost_of(0, 1_000_000, price_in=3.0, price_out=15.0, min_charge=0) == Decimal("15.00"),
    )

    payload = "做一个销售日报：按日期汇总订单金额，包含日期、订单数、金额三列".encode()
    tokens = billing.tokens_from_text(payload.decode())
    expected = billing.cost_of(
        tokens,
        ai_budget.settings.JIMU_AI_ESTIMATE_OUTPUT_TOKENS,
        price_in=ai_budget.settings.JIMU_AI_PRICE_INPUT_PER_1M,
        price_out=ai_budget.settings.JIMU_AI_PRICE_OUTPUT_PER_1M,
        min_charge=ai_budget.settings.AI_MIN_CHARGE,
    )
    print(f"     估算：输入 {tokens} tokens，输出 {ai_budget.settings.JIMU_AI_ESTIMATE_OUTPUT_TOKENS} tokens → {expected} 元")

    user = SimpleNamespace(id="qa-budget-report-001", enterprise_id="QA-BUDGET", role="admin")
    super_user = SimpleNamespace(id="qa-budget-super-001", enterprise_id="QA-BUDGET", role="superuser")
    AiBalance.objects.filter(user_id__in=[user.id, super_user.id]).delete()

    print("\n2) 余额为 0：必须拦截")
    try:
        ai_budget.ensure_report_ai_budget(user, payload)
        check("余额不足时抛异常", False, "没有抛 InsufficientBalance")
    except billing.InsufficientBalance as exc:
        check("余额不足被拦截", True, f"cost={exc.cost} balance={exc.balance}")
        check("提示语含「余额不足」", "余额不足" in exc.message, exc.message)
        check("提示语指向「AI助手 → 充值」", "AI助手" in exc.message and "充值" in exc.message)
        blocked = ai_budget.block_payload(exc)
        check(
            "402 响应带充值路径",
            blocked["code"] == 402
            and blocked["data"]["rechargePath"] == "/ai/recharge"
            and blocked["data"]["reason"] == "insufficient_balance",
            str(blocked["data"]),
        )

    print("\n3) 余额充足：放行并按报表单价预扣")
    AiBalance.objects.update_or_create(
        user_id=user.id, defaults={"enterprise_id": user.enterprise_id, "amount": Decimal("1.00")}
    )
    result = ai_budget.ensure_report_ai_budget(user, payload)
    row = AiBalance.objects.get(user_id=user.id)
    check("放行且返回本次费用", Decimal(result["cost"]) == expected, str(result))
    check(
        "余额按预估费用扣减",
        row.amount == billing._money(Decimal("1.00") - expected),
        f"balance={row.amount}",
    )

    print("\n4) 超管：不校验、不扣费")
    AiBalance.objects.update_or_create(
        user_id=super_user.id, defaults={"enterprise_id": super_user.enterprise_id, "amount": Decimal("0.00")}
    )
    free = ai_budget.ensure_report_ai_budget(super_user, payload)
    check("超管余额 0 也能通过", free.get("free") is True, str(free))
    check(
        "超管不被扣费",
        AiBalance.objects.get(user_id=super_user.id).amount == Decimal("0.00"),
    )

    print("\n5) AI 助手复用同一套规则（单价不变）")
    AiBalance.objects.update_or_create(
        user_id=user.id, defaults={"enterprise_id": user.enterprise_id, "amount": Decimal("0.00")}
    )
    try:
        billing.charge_for_call(user, "你好")
        check("助手在余额 0 时也会拦截", False)
    except billing.InsufficientBalance as exc:
        check("助手余额不足同样拦截", True, exc.message)

    print("\n6) 接线（代理只在 /jmreport/ai/** 前置校验）")
    proxy_src = open(os.path.join(BASE_DIR, "apps/report/proxy.py"), encoding="utf-8").read()
    check("闸门函数存在", "_ai_budget_gate" in proxy_src)
    check(
        "只在 ai/ 前缀触发",
        'startswith(ai_budget.AI_PATH_PREFIX)' in proxy_src and ai_budget.AI_PATH_PREFIX == "ai/",
    )
    check("校验发生在转发之前", proxy_src.index("_ai_budget_gate(request, identity)") < proxy_src.index("requests.request("))

    # 清理
    AiBalance.objects.filter(user_id__in=[user.id, super_user.id]).delete()

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
