"""会话服务：CRUD、提示词身份快照存档，以及「一个会话一个网关工作区」的绑定。

**工作区粒度是会话，不是用户**：

* 网关的持久会话 id 由 ``mem-<userId>-<wsId>`` 派生，一个 (用户 × 工作区) 只有一条会话，
  也没有「在同一工作区里另起会话」的接口；因此每个 ERP 会话分配自己的 DSH session / 工作区
  （``isolation.bind(conversation)``），跨会话上下文天然隔离；
* 会话上下文由 DSH 侧维护：Django **不组装、不拼接**对话历史，也不在提示词里注入历史或会话标识；
* 本项目库只存消息本身：按 ``conversation_id`` 落 ``T_AI_MESSAGE``，列表/详情都按会话过滤；
* ``T_AI_MESSAGE.CONTEXT_JSON`` 存的是提示词里内嵌的**身份 / 范围快照**（企业 / 用户 / 角色 /
  权限 / dataScope），不是对话上下文。

工作区目录与安全策略见 ``apps/ai/workspaces.py``（HMAC 目录名、白名单、越界校验）。
"""
from __future__ import annotations

import logging
from pathlib import Path

from django.utils import timezone

from apps.ai import isolation, workspaces
from apps.ai.models import (
    ROLE_ASSISTANT,
    ROLE_USER,
    TITLE_MAX_LENGTH,
    AiConversation,
    AiMessage,
)

logger = logging.getLogger(__name__)


def is_super_user(user) -> bool:
    """超级管理员：数据查看不受企业范围限制（只读红线仍然适用）。

    只认 `role`，不看 `can_manage` / 自定义角色 —— 那两者是业务权限，不是数据范围。
    """
    return (getattr(user, "role", "") or "") == "superuser"


def make_title(question: str) -> str:
    """首问做标题：压掉换行、截断。"""
    text = " ".join((question or "").split())
    return text[:TITLE_MAX_LENGTH] or "新对话"


def list_conversations(user, limit: int = 50) -> list[AiConversation]:
    """当前登录用户的会话列表。

    过滤条件是**三条一起**，缺一不可（归属关系就存在 ``T_AI_CONVERSATION.USER_ID`` 上）：

    1. ``user_id`` = 当前账号 —— 别人的会话一条都不会出现（登出/换账号后列表随之变化）；
    2. ``enterprise_id`` = 当前企业 —— 同一账号切企业后不串数据（**超管豁免**：数据范围不受企业限制）；
    3. ``message_count > 0`` —— 只列**有过问答记录**的会话，空壳（建了没说话）不占位。

    排序：最近有消息的在前（``Meta.ordering`` = ``-last_message_at``）。
    用户 id 取不到时返回空集（fail-closed，宁可不展示也不能越权）。
    """
    user_id = getattr(user, "id", "") or ""
    if not user_id:
        return []
    rows = AiConversation.objects.filter(user_id=user_id, message_count__gt=0)
    if not is_super_user(user):
        # 普通用户：会话按企业隔离；超管不受企业范围限制，切换企业时集合不变
        rows = rows.filter(enterprise_id=(getattr(user, "enterprise_id", "") or "").strip())
    return list(rows[:limit])


def create_conversation(user, title: str = "") -> AiConversation:
    return AiConversation.objects.create(
        user_id=getattr(user, "id", "") or "",
        enterprise_id=(getattr(user, "enterprise_id", "") or "").strip(),
        title=(title or "")[:TITLE_MAX_LENGTH],
    )


def get_conversation(user, conversation_id: str) -> AiConversation | None:
    """按 id 取会话，并做「属于当前用户 + 当前企业」的越权校验（失败返回 None）。"""
    if not conversation_id:
        return None
    rows = AiConversation.objects.filter(id=conversation_id, user_id=getattr(user, "id", "") or "")
    if not is_super_user(user):
        rows = rows.filter(enterprise_id=(getattr(user, "enterprise_id", "") or "").strip())
    return rows.first()


def append_message(
    conversation: AiConversation,
    role: str,
    content: str,
    task_id: str = "",
    context_json: str = "",
) -> AiMessage:
    """追加一条消息，并同步会话的计数与最近时间。"""
    message = AiMessage.objects.create(
        conversation=conversation,
        role=role,
        content=content or "",
        task_id=(task_id or "")[:64],
        context_json=context_json or "",
    )
    conversation.message_count = int(conversation.message_count or 0) + 1
    conversation.last_message_at = message.created_at or timezone.now()
    # 首问补标题：新建时标题为空（前端「新建对话」不会先建行），第一条消息进来才定标题
    if role == ROLE_USER and not conversation.title:
        conversation.title = make_title(content)
    conversation.save(update_fields=["message_count", "last_message_at", "title", "updated_at"])
    return message


def already_saved(task_id: str, role: str = ROLE_ASSISTANT) -> bool:
    """同一任务的助手回答是否已落库（轮询重复拿 done 时不重复插入）。"""
    if not task_id:
        return False
    return AiMessage.objects.filter(task_id=task_id, role=role).exists()


def prepare_workspace(conversation: AiConversation, user=None) -> tuple[str, Path | None]:
    """取该会话的隔离绑定，返回 `(workspaceId, 独占目录)`。

    真正的创建 / 复用 / 降级逻辑在 `apps/ai/isolation.py`；这里保留签名是历史调用点的入口。
    `user` 参数不再参与计算（工作区按**会话**分配），保留是为了兼容。
    """
    binding = isolation.bind(conversation)
    return binding.workspace_id, binding.directory


def release_workspace(conversation: AiConversation) -> None:
    """删会话时释放它的网关工作区（目录交给 `ai_workspace_gc` 回收）。"""
    isolation.release(conversation)
