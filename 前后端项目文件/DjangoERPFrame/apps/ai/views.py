"""AI 助手接口。

端点一览：

===============================  ======  ============================================
路径                              方法    说明
===============================  ======  ============================================
`/api/ai/meta/`                  GET     页面初始化：能不能用、哪个库、示例问题、网关状态
`/api/ai/conversations/`         GET     历史会话列表（当前用户 + 当前企业）
`                                 POST    新建会话（可空，真正开聊时也会自动建）
`/api/ai/conversations/<id>/`    GET     会话详情：标题 + 全部消息
`                                 DELETE  删除会话（连带消息）
`/api/ai/chat/`                  POST    提交问题（**不阻塞**，立即返回 taskId + conversationId）
`/api/ai/chat/<taskId>/`         GET     查询任务结果（running / done + 回答文本，done 时落库）
`/api/ai/chat/<taskId>/cancel/`  POST    取消任务
`/api/ai/balance/`               GET     当前余额 + 计费口径（超管标记 unlimited）
`/api/ai/recharge/`              POST    充值（**演示用，直接改库，无真实支付**）
===============================  ======  ============================================

**为什么提交与查询分开**：Harness 的一次问答要跑模型 + 调 MCP 查库，实测十秒级，
可能更久。放在一个请求里同步等，前端 axios 的 20 秒超时先炸，网关的 keep-alive
也容易断。改成「提交拿 id → 前端轮询」，超时由前端控制，网关侧任务不受影响。

**只读约束不在这一层做校验**：约束写在提示词里，由智能体执行；这里只负责把
``prompts.build_prompt()`` 的结果原样转发。真正的写保护在 Harness 的 MCP 连接
与数据库账号权限上（本项目不修改 Harness）。
"""
from __future__ import annotations

import logging
import re
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt

from apps.ai import billing, endpoint, isolation, prompts, services
from apps.ai.identity import build_prompt_identity, identity_json
from apps.ai.facade import FacadeClient
from apps.ai.gateway import GatewayError, bind_request_cookie, reset_request_cookie
from apps.ai.models import ROLE_ASSISTANT, ROLE_USER, AiMessage
from apps.common.api import ApiView
from apps.common.responses import fail, ok

logger = logging.getLogger(__name__)

#: 网关生成的任务号形如 ``task-mwj9rfwf-v8ctcf9b``：只允许这个形状，
#: 避免把用户可控字符串直接拼进网关 URL（路径穿越 / 意外端点）
TASK_ID_PATTERN = re.compile(r"^task-[A-Za-z0-9_-]{4,80}$")

#: 页面上的示例问题（贴近本项目的数据结构，点一下就能试）
EXAMPLES = [
    "数据库里有哪些用户表？按名称列出即可",
    "部门表里现在有多少个部门？",
    "最近 7 天的登录日志有多少条？",
    "T_ACCOUNT_USER 表有哪些字段？各自是什么类型？",
]

#: 角色白名单（空 = 所有登录用户）。类属性在导入期取一次，改 `.env` 需重启后端
ALLOWED_ROLES = tuple(getattr(settings, "AI_CHAT_ROLES", []) or ())


def _max_question() -> int:
    return int(getattr(settings, "AI_CHAT_MAX_QUESTION", 2000) or 2000)


def _fmt(value) -> str:
    """时间统一按本地时区输出（`USE_TZ=True` 下直接 strftime 会拿到 UTC）。"""
    if not value:
        return ""
    return timezone.localtime(value).strftime("%Y-%m-%d %H:%M:%S")


def _gateway_state(client: FacadeClient) -> dict:
    """页面加载时检查固定 9000 端口的连接状态（失败原因随 meta 返回）。

    新版 DSH web 会在网关插件之前做全局启动令牌认证，因此 ``/_gw`` 可能返回
    401/403。HTTP 错误响应本身已经证明端口和 HTTP 服务可达，不能再归类为
    「无法连接」；此时业务开关状态未知，用 ``None`` 表示，而不是误判为未启用。
    """
    state = {
        "reachable": False,
        "enabled": None,
        "version": "",
        # apiKey / workspaceId 只回「有没有配」，绝不回显具体值
        "configured": client.configured,
        "baseUrl": client.base_url,
        "source": "",
        "error": "",
        "httpStatus": 0,
        "authRequired": False,
    }
    try:
        info = client.gateway_info()
        state["reachable"] = True
        state["enabled"] = bool(info.get("enabled"))
        state["version"] = str(info.get("version") or "")
    except GatewayError as exc:
        state["error"] = exc.message
        state["httpStatus"] = exc.status
        if exc.status in {401, 403}:
            state["reachable"] = True
            state["authRequired"] = True
    # 地址固定为 9000；健康检查可能刚完成密钥自助发放，这里回读最新配置状态。
    state["baseUrl"] = client.base_url
    state["configured"] = client.configured
    endpoint_state = endpoint.current_state()
    state["source"] = endpoint_state.get("source") or ""
    return state


def _gateway_verdict(client: FacadeClient, gateway: dict) -> tuple[bool, str]:
    """根据页面加载时的连接结果计算就绪状态与准确原因。"""
    if not getattr(settings, "AI_GATEWAY_ENABLED", True):
        return False, "AI 助手已在服务端关闭（AI_GATEWAY_ENABLED=0）"
    if not gateway["reachable"]:
        return False, gateway["error"] or "连接不上 dsh-api-gateway（127.0.0.1:9000）"
    if gateway.get("authRequired"):
        return False, (
            "DSH Web 认证未通过（HTTP 401）：当前 9000 端口已连通，"
            "但需要浏览器完成 DSH 启动令牌认证；请打开 DSH 启动终端打印的带 token 的 URL，"
            "或改用无需 Web 全局认证的 DSH 运行方式后重启后端"
        )
    if gateway["enabled"] is False:
        return False, "网关的业务端点未启用（在 DSH 侧栏图标或设置页里点「启用」）"
    if not client.configured:
        return False, (
            "缺少 facade API Key（AI_FACADE_API_KEY / .facade-key）；"
            "请保持浏览器已登录 DSH web，刷新页面让后端自动领取，"
            "或在 DSH 门面设置里重置密钥后写入环境变量"
        )
    return True, ""


def _conversation_payload(conversation) -> dict:
    return {
        "id": conversation.id,
        "title": conversation.title or "未命名会话",
        "messageCount": conversation.message_count,
        "lastMessageAt": _fmt(conversation.last_message_at),
        "createdAt": _fmt(conversation.created_at),
    }


def _owned_task(user, task_id: str):
    """这个任务是否属于「当前用户 + 当前企业」，返回对应的用户消息（None = 无权）。

    **为什么必须前置**：网关侧是按 apiKey 认人的，而本项目全系统共用一个 apiKey，
    所以 `GET /task/<id>` 对网关来说"谁问都一样"。归属只能由本项目的会话表来判，
    而且要在调网关**之前**判 —— 否则回答已经取回来了，再拦截就是自欺欺人。
    """
    rows = AiMessage.objects.filter(
        task_id=(task_id or "").strip(),
        role=ROLE_USER,
        conversation__user_id=getattr(user, "id", "") or "",
    )
    if not services.is_super_user(user):
        # 普通用户按企业收窄；超管的数据范围不受企业限制
        rows = rows.filter(conversation__enterprise_id=(getattr(user, "enterprise_id", "") or "").strip())
    return rows.select_related("conversation").first()


def _message_payload(message: AiMessage) -> dict:
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "taskId": message.task_id,
        "createdAt": _fmt(message.created_at),
    }


@method_decorator(csrf_exempt, name="dispatch")
class _AiGatewayCookieMixin:
    """把浏览器已认证的 DSH Web Cookie 绑定到本次请求的网关调用链。

    **必须重新标记 csrf_exempt**：覆盖 ``dispatch`` 会绕过 `ApiView` 上
    ``method_decorator(csrf_exempt, name="dispatch")`` 的标记，Django 的
    ``View.as_view`` 从子类 dispatch 复制属性时拿不到它，浏览器带 Origin 的
    POST 会被 CSRF 中间件直接 403（AI 提问真实踩过）。
    """

    def dispatch(self, request, *args, **kwargs):
        token = bind_request_cookie(request.headers.get("Cookie", ""))
        try:
            return super().dispatch(request, *args, **kwargs)
        finally:
            reset_request_cookie(token)


class AiMetaView(_AiGatewayCookieMixin, ApiView):
    """页面首屏：AI 服务是否就绪 + 数据库口径 + 示例问题。"""

    required_roles = ALLOWED_ROLES

    def get(self, request):
        client = FacadeClient()
        gateway = _gateway_state(client)
        ready, reason = _gateway_verdict(client, gateway)

        return ok({
            "ready": ready,
            "reason": reason,
            "gateway": gateway,
            # 隔离层当前是否可用（不可用时会话共用兜底工作区，也就是"共享上下文模式"）
            "isolation": isolation.capability(),
            "db": prompts.db_summary(),
            "provider": (getattr(settings, "AI_GATEWAY_PROVIDER", "") or "").strip(),
            "model": (getattr(settings, "AI_GATEWAY_MODEL", "") or "").strip(),
            "maxQuestion": _max_question(),
            "timeoutSeconds": int(getattr(settings, "AI_CHAT_TIMEOUT", 180) or 180),
            "examples": EXAMPLES,
            # 余额随 meta 一起下发：进页面就知道还能不能问，省一次请求
            "balance": billing.balance_payload(request.user),
        })


class AiConversationListView(_AiGatewayCookieMixin, ApiView):
    """历史会话：列表 + 新建。"""

    required_roles = ALLOWED_ROLES

    def get(self, request):
        rows = services.list_conversations(request.user)
        return ok({"list": [_conversation_payload(item) for item in rows]})

    def post(self, request):
        """显式新建会话：**同步**建行 + 绑定工作区，并把绑定结果回给前端。

        为什么不再"懒创建"：用户点「新建会话」就应该拿到一条真实记录和一个工作区，
        而不是等第一条提问才建——否则前端拿不到 id，也没法提示"工作区没建成"。
        """
        title = (request.json or {}).get("title") or ""
        try:
            conversation = services.create_conversation(request.user, title)
        except Exception as exc:  # noqa: BLE001 - 建记录失败要让前端知道，别抛 500 裸栈
            logger.exception("新建 AI 会话失败：%s", exc)
            return fail(500, "新建会话失败，请稍后重试")

        # 隔离层：建/取该会话的独占工作区与目录。
        # 严格模式建不出来时会抛 IsolationError —— 此时不能让用户拿到一条"没有工作区"的会话，
        # 先回滚这条刚建的行再报错。
        try:
            binding = isolation.bind(conversation)
        except isolation.IsolationError as exc:
            conversation.delete()
            return fail(503, f"AI 当前无法创建独立工作区（{exc}），请稍后重试")
        return ok({
            "conversation": _conversation_payload(conversation),
            "isolation": {
                "mode": binding.mode,
                "workspaceId": binding.workspace_id,
                "detail": binding.detail,
            },
        })


class AiConversationDetailView(_AiGatewayCookieMixin, ApiView):
    """单个会话：读消息 / 删除。"""

    required_roles = ALLOWED_ROLES

    def get(self, request, conversation_id: str):
        conversation = services.get_conversation(request.user, conversation_id)
        if conversation is None:
            return fail(404, "会话不存在或不属于当前用户")
        messages = conversation.messages.order_by("created_at", "id")
        return ok({
            "conversation": _conversation_payload(conversation),
            "messages": [_message_payload(item) for item in messages],
        })

    def delete(self, request, conversation_id: str):
        conversation = services.get_conversation(request.user, conversation_id)
        if conversation is None:
            return fail(404, "会话不存在或不属于当前用户")
        # 工作区随会话走：先删网关那边的工作区（best-effort），再删本地会话（消息级联删除）
        services.release_workspace(conversation)
        conversation.delete()
        return ok({"id": conversation_id, "deleted": True})


class AiBalanceView(_AiGatewayCookieMixin, ApiView):
    """当前用户的 AI 余额与计费口径。"""

    required_roles = ALLOWED_ROLES

    def get(self, request):
        return ok(billing.balance_payload(request.user))


class AiRechargeView(_AiGatewayCookieMixin, ApiView):
    """充值（**支付壳**：只改数据库余额，不接任何真实支付渠道）。

    生产接入时这里应该是「创建支付订单 → 回调里加余额」，
    现在保留为同步加钱，方便演示与联调；`amount` 直接来自前端输入。
    """

    required_roles = ALLOWED_ROLES

    def post(self, request):
        raw = (request.json or {}).get("amount")
        try:
            amount = Decimal(str(raw))
        except (InvalidOperation, TypeError, ValueError):
            return fail(400, "充值金额不合法")
        if not amount.is_finite():
            return fail(400, "充值金额不合法")

        try:
            row = billing.recharge(request.user, amount)
        except ValueError as exc:
            return fail(400, str(exc))

        payload = billing.balance_payload(request.user)
        payload["recharged"] = str(billing._money(amount))
        logger.info("AI 充值（演示）：用户 %s 充值 %s 元", str(getattr(request.user, "id", ""))[:8], amount)
        return ok(payload)


class AiChatView(_AiGatewayCookieMixin, ApiView):
    """提交一个问题：转发给智能体，立刻返回任务号（回答由前端轮询获取）。"""

    required_roles = ALLOWED_ROLES

    def post(self, request):
        payload = request.json or {}
        question = str(payload.get("question") or "").strip()
        if not question:
            return fail(400, "请输入要问的问题")
        limit = _max_question()
        if len(question) > limit:
            return fail(400, f"问题过长（最多 {limit} 字）")

        if not getattr(settings, "AI_GATEWAY_ENABLED", True):
            return fail(503, "AI 助手已在服务端关闭")

        # 企业是普通用户的**强制隔离条件**：没绑企业就拒绝，绝不允许退化成「查全库」。
        # 超管的数据范围不受企业限制，没绑企业也允许提问（提示词会说明「未指定当前企业」）。
        enterprise_id = (getattr(request.user, "enterprise_id", "") or "").strip()
        if not enterprise_id and not services.is_super_user(request.user):
            return fail(400, "当前账号未绑定企业：AI 助手要求按企业隔离数据，无法使用")

        raw_id = str(payload.get("conversationId") or "").strip()
        conversation = services.get_conversation(request.user, raw_id)
        if raw_id and conversation is None:
            return fail(404, "会话不存在或不属于当前用户")
        created_now = conversation is None
        if conversation is None:
            # 新建对话：第一条消息进来才建行，空会话不会出现在历史列表里
            conversation = services.create_conversation(request.user, services.make_title(question))

        client = FacadeClient()
        if not client.configured:
            return fail(
                503,
                "AI 服务尚未配置：请设置 AI_GATEWAY_API_KEY 与 AI_GATEWAY_WORKSPACE_ID"
                "（在 dsh-api-gateway 里启用业务端点并创建用户 / 工作区后，把返回值写进 .env）",
            )

        # 一、身份 / 范围快照：企业 / 用户 / 角色 / 权限 / dataScope。
        #     它只用于拼接只读提示词，**不是对话上下文**；Django 不组装、不拼接历史。
        identity = build_prompt_identity(request.user)
        identity_text = identity_json(identity)

        # 二、工作区按**会话**分配（一个 ERP 会话一个 DSH session / 独立工作区，见 isolation.py）；
        #     会话上下文由 DSH 侧维护，提示词里不注入历史
        # 走隔离层：它负责建/取该会话独占的工作区，并给出 isolated/shared 状态
        try:
            binding = isolation.bind(conversation)
        except isolation.IsolationError as exc:
            # 严格模式：宁可拒绝，也不让这次提问落到别的会话的上下文里
            if created_now and not conversation.message_count:
                conversation.delete()
            return fail(503, f"AI 当前无法创建独立工作区（{exc}），已拒绝本次提问以免与其他会话串上下文")
        workspace_id = binding.workspace_id
        # 提示词只带「问题 + 身份快照」，不带历史、不带队列/会话标识或目录
        prompt = prompts.build_prompt(question, identity)

        # 三、计费（支付壳）：先估算本次花费，余额不足直接阻断，不发起调用。
        #     超管不受余额限制（billing 内部直接放行，cost 记 0）。
        try:
            charge = billing.charge_for_call(request.user, prompt)
        except billing.InsufficientBalance as exc:
            # 会话若是这次刚建的，先删掉，避免留下一条"问了但没发出去"的空会话
            if created_now and not conversation.message_count:
                conversation.delete()
            return fail(
                402,
                exc.message,
                {
                    "reason": "insufficient_balance",
                    "cost": str(exc.cost),
                    "balance": str(exc.balance),
                    "shortage": str(exc.cost - exc.balance),
                    # 前端据此弹「去充值」并跳转
                    "rechargePath": "/ai/recharge",
                },
            )

        try:
            task = client.submit_task(prompt, workspace_id)
        except GatewayError as exc:
            return fail(502, exc.message)

        task_id = str(task.get("taskId") or "")
        if not TASK_ID_PATTERN.match(task_id):
            return fail(502, "AI 服务未返回有效的任务编号")

        # 上下文原文落在用户消息上：出问题能回溯「这次带的是哪家企业 / 什么角色 / 哪些权限」
        services.append_message(conversation, ROLE_USER, question, task_id, identity_text)
        logger.info(
            "AI 任务 %s | enterprise=%s | role=%s | actions=%s | isolation=%s | workspace=%s",
            task_id,
            enterprise_id,
            identity["user"]["role"],
            ",".join(identity["permissions"]["actions"]) or "-",
            binding.mode,
            workspace_id or "-",
        )

        return ok({
            "taskId": task_id,
            "conversationId": conversation.id,
            "title": conversation.title or services.make_title(question),
            "model": task.get("model") or {},
            "question": question,
            # isolated=会话独占工作区；shared=回落兜底（多会话共用上下文）
            "isolation": {"mode": binding.mode, "workspaceId": workspace_id, "detail": binding.detail},
            # 本次估算花费与扣后余额（free=true 表示超管免扣）
            "billing": charge,
            "db": prompts.db_summary(),
            # 回显本次提示词里的身份 / 范围快照（前端可据此提示「当前只在某企业范围内回答」）
            "identity": {
                "schemaVersion": identity["schemaVersion"],
                "enterpriseId": enterprise_id,
                "enterpriseName": identity["enterprise"]["name"],
                "role": identity["user"]["role"],
            },
        })


class AiTaskView(_AiGatewayCookieMixin, ApiView):
    """查询任务：``status`` 为 running / done，done 时带回回答文本（并落库）。"""

    required_roles = ALLOWED_ROLES

    def get(self, request, task_id: str):
        task_id = (task_id or "").strip()
        if not TASK_ID_PATTERN.match(task_id):
            return fail(400, "任务编号不合法")

        # 归属校验必须在调网关之前：网关不认业务用户，只认 apiKey
        user_message = _owned_task(request.user, task_id)
        if user_message is None:
            return fail(404, "任务不存在或不属于当前用户")

        client = FacadeClient()
        try:
            data = client.get_task(task_id, session_id=user_message.conversation.workspace_id)
        except GatewayError as exc:
            if exc.status == 404:
                return fail(404, "任务不存在或已过期（AI 服务重启后任务记录会丢失）")
            return fail(502, exc.message)

        # 网关的 output 是最终答复；个别情况下为空（中途中断），回退到消息里最后一条助手消息
        answer = str(data.get("output") or "").strip()
        messages = data.get("messages") or []
        if not answer:
            for item in reversed(messages):
                if item.get("role") == "assistant" and (item.get("text") or "").strip():
                    answer = item["text"].strip()
                    break

        status = data.get("status") or "running"
        conversation_id = ""

        # 追问/刷新都可能把同一个任务再查一遍：用 task_id 做幂等，只落一条助手消息
        if status == "done" and answer:
            # user_message 前面已校验归属，这里直接用
            conversation = user_message.conversation
            conversation_id = conversation.id
            if not services.already_saved(task_id):
                services.append_message(conversation, ROLE_ASSISTANT, answer, task_id)

        return ok({
            "taskId": task_id,
            "status": status,
            "answer": answer,
            "conversationId": conversation_id,
            "workspaceId": data.get("workspaceId") or "",
            "submittedAt": data.get("submittedAt") or 0,
        })


class AiCancelView(_AiGatewayCookieMixin, ApiView):
    """取消一个还在跑的任务（用户点「停止」）。"""

    required_roles = ALLOWED_ROLES

    def post(self, request, task_id: str):
        task_id = (task_id or "").strip()
        if not TASK_ID_PATTERN.match(task_id):
            return fail(400, "任务编号不合法")
        # 同上：不知道任务归属就不能取消别人的任务
        user_message = _owned_task(request.user, task_id)
        if user_message is None:
            return fail(404, "任务不存在或不属于当前用户")
        client = FacadeClient()
        try:
            data = client.cancel_task(task_id, session_id=user_message.conversation.workspace_id)
        except GatewayError as exc:
            return fail(502, exc.message)
        # 带回会话内码：操作日志据此把「取消提问」的对象记成「会话 xxxxxxxx」
        return ok({
            "taskId": task_id,
            "cancelled": bool(data.get("cancelled", True)),
            "conversationId": user_message.conversation_id,
        })
