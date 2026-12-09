"""会话隔离层：**一个会话 = 一个网关工作区 + 一个独占目录**。

## 它在整条链路里的位置

主流程仍然是「方案一」：会话与消息存在 ERP 自己的库（`T_AI_CONVERSATION` / `T_AI_MESSAGE`），
对话上下文由网关侧的持久会话（`mem-<userId>-<wsId>`）保持，提示词不再重复注入历史。
本模块只负责**执行层的隔离**——把每个会话钉在
自己的工作区与目录上，让文件、上下文、临时产物互不影响。

网关的硬约束决定了必须这么做：持久会话 id 是 `mem-<userId>-<wsId>` 派生的，
**一个 (用户 × 工作区) 只有一条会话**，`POST /task` 也没有 session 参数。
所以「换会话」在网关侧等价于「换工作区」。

## 四项职责

| 职责 | 方法 | 说明 |
|---|---|---|
| 创建 / 绑定 | `bind()` | 没有工作区就建（网关 workspace + 本地目录），已有则复用 |
| 获取 / 路由 | `directory_of()` / `binding()` | 给出该会话的独占目录，交给提示词与模型使用 |
| 状态 | `describe()` / `capability()` | 报告 isolated / shared，供接口与日志判断 |
| 清理 | `release()` / `orphan_directories()` | 删会话时释放工作区；清理无主目录 |

## 降级（必须显式，不许静默）

工作区建不出来（缺 admin token、网关报错、目录不可写）时回落 `AI_GATEWAY_WORKSPACE_ID`，
此时多个会话共用一条网关会话，`mode` 会变成 `shared` 并记录原因——
调用方据此可以提示"当前为共享上下文模式"，而不是让用户以为会话是隔离的。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db import transaction

from apps.ai import workspaces
from apps.ai.facade import FacadeClient
from apps.ai.gateway import GatewayError
from apps.ai.models import AiConversation

logger = logging.getLogger(__name__)

#: 隔离模式
MODE_ISOLATED = "isolated"  # 会话独占一个网关工作区
MODE_SHARED = "shared"  # 回落到兜底工作区（多会话共用上下文）
MODE_UNKNOWN = "unknown"  # 配置齐全但还没实际建过工作区，无法判断

class IsolationError(Exception):
    """严格模式下建不出独立工作区：宁可拒绝回答，也不让不同会话共用上下文。"""


#: 最近一次建工作区失败的原因（5 分钟内有效，避免每条请求都重复报错）
_ERROR_KEY = "ai:isolation:last_error"
_SUCCESS_KEY = "ai:isolation:last_success"
_TTL = 300


@dataclass(frozen=True)
class Binding:
    """一次会话隔离绑定的结果（不可变，便于缓存与比较）。"""

    conversation_id: str
    workspace_id: str
    directory: Path | None
    mode: str
    detail: str = ""

    @property
    def isolated(self) -> bool:
        return self.mode == MODE_ISOLATED


def fallback_workspace_id() -> str:
    return (getattr(settings, "AI_GATEWAY_WORKSPACE_ID", "") or "").strip()


def _admin_token() -> str:
    return (getattr(settings, "AI_GATEWAY_ADMIN_TOKEN", "") or "").strip()


def _root() -> str:
    return (getattr(settings, "AI_GATEWAY_WORKSPACE_ROOT", "") or "").strip()


def _remember_error(message: str) -> None:
    cache.set(_ERROR_KEY, message[:300], _TTL)


def last_error() -> str:
    return cache.get(_ERROR_KEY, "") or ""


def _mark_success() -> None:
    """成功一次就清掉旧的失败记录，并留下"已验证"标记。"""
    cache.delete(_ERROR_KEY)
    cache.set(_SUCCESS_KEY, 1, _TTL)


def directory_of(conversation_id: str, *, create: bool = False) -> Path | None:
    """该会话的独占目录 `<root>/<会话ID前12位>/`（create=True 时确保存在）。

    路径经 `safe_join` 校验：名字必须在白名单内，且归一化后不得越出根目录。
    """
    root = _root()
    if not root:
        return None
    try:
        directory = workspaces.safe_join(Path(root), workspaces.conversation_dir_name(conversation_id))
    except ValueError:
        logger.warning("会话工作区目录名非法：%s", conversation_id)
        return None
    if create:
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.warning("创建会话目录失败（%s）：%s", conversation_id, exc)
            return None
        return directory
    return directory if directory.is_dir() else None


def describe(conversation: AiConversation) -> Binding:
    """只读状态：不触发任何创建，用于列表/日志展示。"""
    workspace_id = (conversation.workspace_id or "").strip()
    fallback = fallback_workspace_id()
    if not workspace_id:
        return Binding(conversation.id, fallback, None, MODE_SHARED, "尚未绑定工作区")
    mode = MODE_SHARED if fallback and workspace_id == fallback else MODE_ISOLATED
    detail = "回落兜底工作区" if mode == MODE_SHARED else ""
    return Binding(conversation.id, workspace_id, directory_of(conversation.id), mode, detail)


def strict_isolation() -> bool:
    """是否"宁可拒绝也不共用工作区"（`AI_STRICT_WORKSPACE_ISOLATION=1`）。

    默认关闭是为了让网关建不出工作区时功能仍可用（降级为 shared，并在响应里明示）；
    要求"不同用户 / 会话绝不互相干扰"的环境应当打开它 —— 此时建不出工作区直接拒绝回答。
    """
    return bool(getattr(settings, "AI_STRICT_WORKSPACE_ISOLATION", False))


def _degrade(
    conversation: AiConversation,
    reason: str,
    directory: Path | None = None,
    *,
    strict: bool | None = None,
) -> Binding:
    """统一降级入口：严格模式抛 `IsolationError`，否则回落兜底并记录原因。"""
    if strict if strict is not None else strict_isolation():
        _remember_error(reason)
        logger.error("会话隔离失败（严格模式拒绝执行，会话 %s）：%s", conversation.id, reason)
        raise IsolationError(reason)
    _remember_error(reason)
    logger.warning("会话隔离降级（%s）：%s", conversation.id, reason)
    return Binding(conversation.id, fallback_workspace_id(), directory, MODE_SHARED, reason)

def _is_facade_session(value: str) -> bool:
    """旧网关留下的是 ``ws-*`` 工作区 id；facade 会话形如 ``session-*``，不能混用。"""
    return (value or "").strip().startswith("session-")


def bind(conversation: AiConversation, *, strict: bool | None = None) -> Binding:
    """确保该会话独占一个工作区与目录，返回绑定结果。

    * 正常：`mode=isolated`，工作区与目录都只属于这一个会话；
    * 建不出来：默认降级 `mode=shared`（回落兜底工作区，多会话会共用上下文）；
      严格模式（`strict=True` 或配置开关）下抛 `IsolationError`，宁可拒绝也不共用。
    """
    current = (conversation.workspace_id or "").strip()
    fallback = fallback_workspace_id()

    # 已绑定独立工作区：直接复用，目录按需补建
    if _is_facade_session(current):
        return Binding(
            conversation.id, current, directory_of(conversation.id, create=True), MODE_ISOLATED
        )

    client = FacadeClient()
    token, root = _admin_token(), _root()
    if not client.api_key or not root:
        return _degrade(conversation, "缺少 facade apiKey / 工作区根目录", strict=strict)

    # 行锁：同一会话被两个请求同时 bind 时，只允许一个真正去建工作区。
    # 否则会建出两个工作区、后写覆盖前写，白留一个孤儿（并发下真实发生过）。
    with transaction.atomic():
        locked = AiConversation.objects.select_for_update().filter(pk=conversation.pk).first()
        if locked is None:
            return _degrade(conversation, "会话不存在", strict=strict)

        # 双重检查：等锁期间别的请求可能已经绑好了
        if _is_facade_session(locked.workspace_id):
            conversation.workspace_id = locked.workspace_id
            return Binding(
                conversation.id,
                locked.workspace_id,
                directory_of(conversation.id, create=True),
                MODE_ISOLATED,
            )

        directory = directory_of(conversation.id, create=True)
        if directory is None:
            return _degrade(conversation, "会话目录创建失败或路径非法", strict=strict)

        try:
            workspace = client.create_workspace(
                str(directory).replace("\\", "/"),
                (conversation.title or "AI 问答会话")[:40],
                token=token,
            )
        except (GatewayError, OSError, ValueError) as exc:
            return _degrade(conversation, f"网关建工作区失败：{exc}", directory, strict=strict)

        workspace_id = str((workspace or {}).get("id") or "")
        if not workspace_id:
            return _degrade(conversation, "网关未返回 workspaceId", directory, strict=strict)

        locked.workspace_id = workspace_id
        locked.save(update_fields=["workspace_id", "updated_at"])
        conversation.workspace_id = workspace_id

    _mark_success()
    logger.info("会话 %s 已绑定独立工作区 %s（目录 %s）", conversation.id, workspace_id, directory)
    return Binding(conversation.id, workspace_id, directory, MODE_ISOLATED)


def release(conversation: AiConversation) -> None:
    """删会话时释放工作区。目录**不删**（可能有用户产物），交给 `orphan_directories()` 回收。"""
    workspace_id = (conversation.workspace_id or "").strip()
    if not workspace_id:
        return
    if workspace_id == fallback_workspace_id():
        # 兜底工作区是共享的，绝对不能删
        return
    token = _admin_token()
    if not token:
        return
    try:
        FacadeClient().delete_workspace(workspace_id, token=token)
    except GatewayError as exc:
        logger.warning("删除网关工作区失败（%s）：%s", workspace_id, exc.message)


def orphan_directories(existing_conversation_ids: set[str]) -> list[Path]:
    """列出根目录下不再被任何会话引用的 `s-*` 目录（只读，不删除）。"""
    root = _root()
    if not root:
        return []
    base = Path(root)
    if not base.is_dir():
        return []
    valid: set[str] = set()
    for cid in existing_conversation_ids:
        try:
            valid.add(workspaces.conversation_dir_name(cid))
        except ValueError:
            continue
    orphans: list[Path] = []
    for entry in sorted(base.iterdir()):
        if not entry.is_dir() or not workspaces.is_dir_name(entry.name):
            continue
        if entry.name not in valid:
            orphans.append(entry)
    return orphans


def capability() -> dict:
    """给接口用的隔离能力快照（不含任何凭证）。

    三态，避免"配置齐全但实际建不出来"被误报成可用：

    * ``shared``  —— 配置缺失，或最近一次建工作区失败（`lastError` 有原因）；
    * ``unknown`` —— 配置齐全，但本进程还没实际建过工作区，无法判断；
    * ``isolated``—— 最近一次建工作区成功。
    """
    configured = bool(_admin_token()) and bool(_root())
    error = last_error()
    if not configured:
        mode = MODE_SHARED
    elif error:
        mode = MODE_SHARED
    elif cache.get(_SUCCESS_KEY):
        mode = MODE_ISOLATED
    else:
        mode = MODE_UNKNOWN
    return {
        "supported": configured and not error,
        "mode": mode,
        "fallbackWorkspaceId": fallback_workspace_id(),
        "workspaceRoot": _root(),
        "lastError": error,
    }
