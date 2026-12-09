"""AI 调用计费：估算 → 校验 → 扣减（「支付壳」，不接任何真实支付渠道）。

## 为什么先估算再扣

网关是异步任务：`POST /task` 立刻返回 taskId，真正的 token 用量要等任务结束才知道，
而且网关没有把 usage 回传（`GET /task/<id>` 只有 output / messages）。
所以采用**预扣**：提交前按提示词长度估算本次花费，余额够就扣掉、再发起调用；
不够就直接阻断，把「差多少、怎么充」回给前端。

估算不是精确账单，只是一个防超额的保护阈值：
* 输入按 `字符数 / 2` 折 token（中文约 2 字符/token，英文更省，属于保守估计）；
* 输出无法预知，按 `AI_ESTIMATE_OUTPUT_TOKENS` 估一个上限；
* 两者分别乘单价求和，再夹到 `AI_MIN_CHARGE` 下限，最后两位小数。

## 谁是免费的

超级管理员（`role=superuser`）不受余额限制，也不扣费 —— 与「超管数据范围不受限」同一判据
（`services.is_super_user`）。注意这是**业务豁免**，不是"余额设为无限"：库里仍然记 0。

## 并发

扣费用 `select_for_update` 锁行 + `transaction.atomic`，同一用户并发提问不会把余额扣成负数。
"""
from __future__ import annotations

import logging
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.ai.models import AiBalance
from apps.ai.services import is_super_user

logger = logging.getLogger(__name__)

#: 金额精度：分（余额、扣费）
_CENT = Decimal("0.01")
#: 计费单位的分母：费率按"元 / 百万 token"配置
TOKENS_PER_UNIT = Decimal(1_000_000)
#: 缺记录时的默认余额（元）
ZERO = Decimal("0.00")


class InsufficientBalance(Exception):
    """余额不足：调用方捕获后返回 402 + 充值引导。"""

    def __init__(self, message: str, *, cost: Decimal, balance: Decimal):
        super().__init__(message)
        self.message = message
        self.cost = cost
        self.balance = balance


def _money(value) -> Decimal:
    """统一转成两位小数的 Decimal（float 先转字符串，避免 0.1+0.2 那种误差）。"""
    return Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)


def price_config() -> dict:
    """给前端展示的计费口径（不含任何密钥）。"""
    return {
        "inputPer1M": str(_money(getattr(settings, "AI_PRICE_INPUT_PER_1M", 3.0))),
        "outputPer1M": str(_money(getattr(settings, "AI_PRICE_OUTPUT_PER_1M", 15.0))),
        # 换算后的"每千 token"单价，方便前端按短问题估算展示
        "inputPer1k": str((Decimal(str(getattr(settings, "AI_PRICE_INPUT_PER_1M", 3.0))) / 1000).quantize(Decimal("0.0001"))),
        "outputPer1k": str((Decimal(str(getattr(settings, "AI_PRICE_OUTPUT_PER_1M", 15.0))) / 1000).quantize(Decimal("0.0001"))),
        "estimateOutputTokens": int(getattr(settings, "AI_ESTIMATE_OUTPUT_TOKENS", 800)),
        "minCharge": str(_money(getattr(settings, "AI_MIN_CHARGE", 0.01))),
        "rechargeMax": str(_money(getattr(settings, "AI_RECHARGE_MAX", 10000))),
    }


def tokens_from_text(text: str) -> int:
    """按字符数折 token：中文约 2 字符/token，英文更省，取 /2 属于保守估计。"""
    return max(1, len(text or "") // 2)


def cost_of(
    prompt_tokens: int,
    output_tokens: int,
    *,
    price_in,
    price_out,
    min_charge=None,
) -> Decimal:
    """按「输入/输出各自单价」算一次调用的费用（元），并夹到下限。

    `cost = 输入tokens/1e6 × 输入单价 + 输出tokens/1e6 × 输出单价`
    """
    cost = (
        (Decimal(int(prompt_tokens)) / TOKENS_PER_UNIT) * Decimal(str(price_in))
        + (Decimal(int(output_tokens)) / TOKENS_PER_UNIT) * Decimal(str(price_out))
    )
    floor = Decimal(str(min_charge if min_charge is not None
                        else getattr(settings, "AI_MIN_CHARGE", 0.01)))
    return _money(max(cost, floor))


def estimate_cost(prompt: str) -> Decimal:
    """AI 助手：按提示词长度估算本次提问的费用（元），口径见 `cost_of`。"""
    return cost_of(
        tokens_from_text(prompt),
        int(getattr(settings, "AI_ESTIMATE_OUTPUT_TOKENS", 800)),
        price_in=getattr(settings, "AI_PRICE_INPUT_PER_1M", 3.0),
        price_out=getattr(settings, "AI_PRICE_OUTPUT_PER_1M", 15.0),
    )


def get_balance(user) -> AiBalance:
    """取余额（无记录则补一条 0 元——新用户天然 0，不需要在建号流程里写）。"""
    user_id = getattr(user, "id", "") or ""
    row, _ = AiBalance.objects.get_or_create(
        user_id=user_id,
        defaults={"enterprise_id": (getattr(user, "enterprise_id", "") or "").strip()},
    )
    return row


def balance_payload(user) -> dict:
    """给接口用的余额快照：金额 + 是否免费 + 计费口径。"""
    is_super = is_super_user(user)
    row = get_balance(user)
    return {
        "amount": str(_money(row.amount)),
        "isSuperUser": is_super,
        # 超管显示「不受限」，前端据此隐藏充值入口的强提示
        "unlimited": is_super,
        "totalRecharged": str(_money(row.total_recharged)),
        "totalSpent": str(_money(row.total_spent)),
        "lastRechargeAt": timezone.localtime(row.last_recharge_at).strftime("%Y-%m-%d %H:%M:%S")
        if row.last_recharge_at
        else "",
        "price": price_config(),
    }


#: 余额不足时统一附带的充值引导（AI 助手与报表 AI 共用同一句话）
RECHARGE_HINT = "请前往「AI助手 → 充值」页面充值后再使用"
#: 充值页路由：402 里带给前端，点「去充值」直接跳
RECHARGE_PATH = "/ai/recharge"


def ensure_budget(
    user,
    *,
    prompt_tokens: int,
    output_tokens: int,
    price_in,
    price_out,
    min_charge=None,
    label: str = "本次调用",
) -> dict:
    """**通用**预算校验 + 预扣：AI 助手与报表 AI 走同一套规则，只有单价不同。

    * 超管：直接放行，`cost` 记 0（不扣钱，调用照常）—— 与「超管数据范围不受限」同一判据；
    * 余额不足：抛 `InsufficientBalance`（带 cost / balance / 充值引导），调用方转成 402；
    * 成功：原子扣减并累加 `total_spent`。
    """
    cost = cost_of(
        prompt_tokens,
        output_tokens,
        price_in=price_in,
        price_out=price_out,
        min_charge=min_charge,
    )
    if is_super_user(user):
        return {"cost": "0.00", "balance": None, "free": True}

    user_id = getattr(user, "id", "") or ""
    with transaction.atomic():
        row, _ = AiBalance.objects.select_for_update().get_or_create(
            user_id=user_id,
            defaults={"enterprise_id": (getattr(user, "enterprise_id", "") or "").strip()},
        )
        if row.amount < cost:
            raise InsufficientBalance(
                f"余额不足：{label}预计花费 {cost} 元，当前余额 {_money(row.amount)} 元，{RECHARGE_HINT}",
                cost=cost,
                balance=_money(row.amount),
            )
        row.amount = _money(row.amount - cost)
        row.total_spent = _money(row.total_spent + cost)
        row.save(update_fields=["amount", "total_spent", "updated_at"])
        balance = row.amount

    logger.info("%s 计费：用户 %s 扣费 %s 元，余额 %s 元", label, user_id[:8], cost, balance)
    return {"cost": str(cost), "balance": str(balance), "free": False}


def charge_for_call(user, prompt: str) -> dict:
    """AI 助手：提交前「估算 → 校验 → 预扣」（单价沿用 3 / 15 元每百万 token）。"""
    return ensure_budget(
        user,
        prompt_tokens=tokens_from_text(prompt),
        output_tokens=int(getattr(settings, "AI_ESTIMATE_OUTPUT_TOKENS", 800)),
        price_in=getattr(settings, "AI_PRICE_INPUT_PER_1M", 3.0),
        price_out=getattr(settings, "AI_PRICE_OUTPUT_PER_1M", 15.0),
        min_charge=getattr(settings, "AI_MIN_CHARGE", 0.01),
        label="本次提问",
    )


def recharge(user, amount) -> AiBalance:
    """充值（演示用：直接改库，没有任何真实支付）。"""
    value = _money(amount)
    if value <= 0:
        raise ValueError("充值金额必须大于 0")
    limit = Decimal(str(getattr(settings, "AI_RECHARGE_MAX", 10000)))
    if value > limit:
        raise ValueError(f"单笔充值不能超过 {_money(limit)} 元")

    user_id = getattr(user, "id", "") or ""
    with transaction.atomic():
        row, _ = AiBalance.objects.select_for_update().get_or_create(
            user_id=user_id,
            defaults={"enterprise_id": (getattr(user, "enterprise_id", "") or "").strip()},
        )
        row.amount = _money(row.amount + value)
        row.total_recharged = _money(row.total_recharged + value)
        row.last_recharge_at = timezone.now()
        row.save(update_fields=["amount", "total_recharged", "last_recharge_at", "updated_at"])
    logger.info("AI 充值（演示）：用户 %s 充值 %s 元，余额 %s 元", user_id[:8], value, row.amount)
    return row
