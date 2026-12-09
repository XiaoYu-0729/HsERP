"""AI 助手的会话、消息与网关工作区表。

**为什么会话记在 ERP 侧**：dsh-api-gateway 的持久会话 id 是按 ``mem-<userId>-<wsId>``
派生的 —— **一个 (用户 × 工作区) 只有一条会话**，既没有「多会话」概念，也没有会话列表接口。
所以「历史会话 + 选择继续 + 新建对话」这套产品能力必须落在本项目：
会话与消息存在自己的库里，网关只负责「跑一次问答」。

两张表的取舍：

* ``T_AI_CONVERSATION``：一行 = 一个会话（标题取首问截断值，可视为草稿标题），
  并且**一个会话对应一个网关工作区**（`workspace_id`），会话上下文由该 DSH session 维护；
* ``T_AI_MESSAGE``：一行 = 一条消息（user / assistant），``task_id`` 关联网关任务，
  用于「同一个任务重复轮询时不重复落库」。

企业 + 用户双字段做数据边界（与操作日志同口径）：普通用户只能看到自己的会话，
超级管理员切企业后也只看得到该企业下的会话。

余额表 ``T_AI_BALANCE`` 是「支付壳」：只记金额（元），不接任何真实支付渠道。
**无记录 = 余额 0**（新用户天然为 0，不需要在建号流程里补写）。
"""
from __future__ import annotations

from django.db import models

from apps.common.models import BaseModel

ROLE_USER = "user"
ROLE_ASSISTANT = "assistant"
ROLE_CHOICES = (
    (ROLE_USER, "用户"),
    (ROLE_ASSISTANT, "助手"),
)

#: 会话标题长度（首问截断，避免列表里一行放不下）
TITLE_MAX_LENGTH = 64


class AiConversation(BaseModel):
    """一个问答会话。"""

    user_id = models.CharField("用户主键", max_length=32, blank=True, default="", db_index=True)
    enterprise_id = models.CharField("企业编号", max_length=64, blank=True, default="", db_index=True)
    title = models.CharField("标题", max_length=TITLE_MAX_LENGTH, blank=True, default="")
    #: 本会话独占的网关工作区 id（一会话一工作区）。
    #: 网关的持久会话 id 是 `mem-<userId>-<wsId>` 派生的，只有换工作区才能换会话，
    #: 所以这个字段就是「本会话上下文」的钥匙，不能与其他会话共用。
    workspace_id = models.CharField("网关工作区", max_length=64, blank=True, default="")
    # 列表排序依据：最近一次有消息的时间（新建但没说话的不参与排序）
    last_message_at = models.DateTimeField("最近消息时间", null=True, blank=True, db_index=True)
    message_count = models.PositiveIntegerField("消息数", default=0)

    class Meta:
        db_table = "T_AI_CONVERSATION"
        verbose_name = "AI 会话"
        verbose_name_plural = "AI 会话"
        ordering = ["-last_message_at", "-created_at"]
        indexes = [
            models.Index(fields=["user_id", "last_message_at"], name="IDX_AICONV_USER_TIME"),
            models.Index(fields=["enterprise_id", "last_message_at"], name="IDX_AICONV_ENT_TIME"),
        ]
        managed = False

    def __str__(self) -> str:
        return f"{self.title or '未命名会话'}（{self.id}）"


class AiMessage(BaseModel):
    """会话里的一条消息（用户提问 / 助手回答）。"""

    conversation = models.ForeignKey(
        AiConversation,
        verbose_name="会话",
        related_name="messages",
        on_delete=models.CASCADE,
        db_column="CONVERSATION_ID",
    )
    role = models.CharField("角色", max_length=16, choices=ROLE_CHOICES, default=ROLE_USER)
    content = models.TextField("内容", blank=True, default="")
    # 网关任务号：轮询可能多次拿到 done，靠它做幂等（同一任务只落一条助手消息）
    task_id = models.CharField("任务号", max_length=64, blank=True, default="", db_index=True)
    #: 本次提问内嵌进只读提示词的**身份 / 范围快照**（企业 / 用户 / 角色 / 权限 / dataScope，JSON）。
    #: 网关只收 prompt，提示词需要的企业与数据范围只能写进文本；完整快照仅在此存档，
    #: 事后能核对「当时带的是哪家企业 / 什么角色 / 哪些权限」。
    #: 列名 ``context_json`` 沿用历史命名——它存档的是提示词附加信息，**不是对话上下文**。
    context_json = models.TextField("身份快照", blank=True, default="")

    class Meta:
        db_table = "T_AI_MESSAGE"
        verbose_name = "AI 消息"
        verbose_name_plural = "AI 消息"
        # 会话内按时间正序读，前后文才对得上
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["conversation", "created_at"], name="IDX_AIMSG_CONV_TIME"),
            models.Index(fields=["task_id"], name="IDX_AIMSG_TASK"),
        ]
        managed = False

    def __str__(self) -> str:
        return f"{self.role}: {self.content[:24]}"


class AiBalance(BaseModel):
    """用户的 AI 助手余额（单位：元）。

    * **一个用户一行**（`user_id` 唯一）—— 余额属于账号，不随企业切换而分叉；
      `enterprise_id` 只作为创建时的企业快照，便于排查；
    * 金额用 ``Decimal(12, 2)``，避免浮点误差；**禁止出现负数**（扣减前先校验）；
    * **没有记录 = 0 元**：新用户不写初始行，第一次查询/扣费时 `get_or_create` 补上即可，
      这样历史账号也不会因为漏初始化而被当成"无限余额"。
    """

    user_id = models.CharField("用户主键", max_length=32, unique=True, db_index=True)
    enterprise_id = models.CharField("企业编号", max_length=64, blank=True, default="", db_index=True)
    amount = models.DecimalField("余额（元）", max_digits=12, decimal_places=2, default=0)
    #: 最近一次充值时间（演示用，方便对账；无真实支付流水）
    last_recharge_at = models.DateTimeField("最近充值时间", null=True, blank=True)
    #: 累计充值 / 累计消费（元），只增不减，便于运营看总量
    total_recharged = models.DecimalField("累计充值", max_digits=12, decimal_places=2, default=0)
    total_spent = models.DecimalField("累计消费", max_digits=12, decimal_places=2, default=0)

    class Meta:
        db_table = "T_AI_BALANCE"
        verbose_name = "AI 余额"
        verbose_name_plural = "AI 余额"
        managed = False

    def __str__(self) -> str:
        return f"{self.user_id}: {self.amount}"
