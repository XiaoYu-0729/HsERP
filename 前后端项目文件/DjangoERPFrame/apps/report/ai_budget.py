"""报表 AI 的预算校验（积木报表内置 AI：生成 / 处理报表前调用）。

## 为什么放在 Django

报表 AI 的请求是浏览器在 iframe 里直接打到 `/jmreport/ai/**`，由 `proxy.proxy_view`
转发给 Spring。余额（`T_AI_BALANCE`）、超管判据（`role=superuser`）、充值页路由都只在
Django 侧有，所以**在代理这一层拦一次**最省事，也天然复用了 AI 助手的那套规则
（`apps.ai.billing.ensure_budget`）：同一张余额表、同一种「估算 → 校验 → 预扣 → 402 引导」。

## 与 AI 助手的差别只有一个：单价

| 用途 | 输入（元/百万 token） | 输出（元/百万 token） |
|---|---|---|
| AI 助手 | `AI_PRICE_INPUT_PER_1M`（3.0） | `AI_PRICE_OUTPUT_PER_1M`（15.0） |
| 报表 AI | `JIMU_AI_PRICE_INPUT_PER_1M`（40.5） | `JIMU_AI_PRICE_OUTPUT_PER_1M`（13.5） |

输入 token 按请求体字符数 / 2 估算（中文约 2 字符/token，偏保守）；
输出 token 无法预知，按 `JIMU_AI_ESTIMATE_OUTPUT_TOKENS` 估上限。
"""
from __future__ import annotations

from django.conf import settings

from apps.ai import billing

#: 报表 AI 的路径前缀（`/jmreport/ai/**`）：只有这一类请求需要预算校验
AI_PATH_PREFIX = "ai/"

#: 请求体只取前这么多字符参与估算（避免超大请求把内存/耗时拖垮，200k 字符 ≈ 100k token）
MAX_ESTIMATE_CHARS = 200_000


def ensure_report_ai_budget(user, payload: bytes | str) -> dict:
    """校验并预扣本次报表 AI 调用的费用；余额不足抛 `InsufficientBalance`。

    返回 `{"cost": "0.05", "balance": "1.95", "free": False}`；超管返回 `free=True`。
    """
    text = payload.decode("utf-8", errors="ignore") if isinstance(payload, bytes) else (payload or "")
    prompt_tokens = billing.tokens_from_text(text[:MAX_ESTIMATE_CHARS])
    return billing.ensure_budget(
        user,
        prompt_tokens=prompt_tokens,
        output_tokens=int(getattr(settings, "JIMU_AI_ESTIMATE_OUTPUT_TOKENS", 1200)),
        price_in=getattr(settings, "JIMU_AI_PRICE_INPUT_PER_1M", 40.5),
        price_out=getattr(settings, "JIMU_AI_PRICE_OUTPUT_PER_1M", 13.5),
        min_charge=getattr(settings, "AI_MIN_CHARGE", 0.01),
        label="本次报表 AI 调用",
    )


def block_payload(exc: billing.InsufficientBalance) -> dict:
    """402 响应体：与 AI 助手同一形状（`reason` / `cost` / `balance` / `rechargePath`）。"""
    return {
        "success": False,
        "code": 402,
        "message": exc.message,
        "result": None,
        "data": {
            "reason": "insufficient_balance",
            "cost": str(exc.cost),
            "balance": str(exc.balance),
            "shortage": str(exc.cost - exc.balance),
            "rechargePath": billing.RECHARGE_PATH,
        },
    }
