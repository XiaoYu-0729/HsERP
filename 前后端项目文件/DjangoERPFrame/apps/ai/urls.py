"""AI 助手路由（挂在 ``/api/ai/``）。"""
from django.urls import path

from apps.ai import views

urlpatterns = [
    # 页面初始化：网关状态 + 数据库口径 + 示例问题
    path("meta/", views.AiMetaView.as_view(), name="ai-meta"),
    # 历史会话：列表 / 新建
    path("conversations/", views.AiConversationListView.as_view(), name="ai-conversation-list"),
    # 会话详情（消息列表）/ 删除
    path(
        "conversations/<str:conversation_id>/",
        views.AiConversationDetailView.as_view(),
        name="ai-conversation-detail",
    ),
    # 提交问题（异步：立刻返回 taskId + conversationId）
    path("chat/", views.AiChatView.as_view(), name="ai-chat"),
    # 查询任务结果（前端轮询；done 时把回答落库）
    path("chat/<str:task_id>/", views.AiTaskView.as_view(), name="ai-chat-task"),
    # 取消任务
    path("chat/<str:task_id>/cancel/", views.AiCancelView.as_view(), name="ai-chat-cancel"),
    # 余额（支付壳）：查询 / 充值（充值只改库，没有真实支付）
    path("balance/", views.AiBalanceView.as_view(), name="ai-balance"),
    path("recharge/", views.AiRechargeView.as_view(), name="ai-recharge"),
]
