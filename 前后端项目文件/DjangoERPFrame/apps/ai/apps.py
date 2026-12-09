"""AI 助手应用配置。

DSH 网关地址固定为 ``http://127.0.0.1:9000``，启动期不做端口扫描或可用性探测。
页面请求网关时，连接结果由 ``DshGatewayClient`` 正常返回并展示。
"""
from __future__ import annotations

from django.apps import AppConfig


class AiConfig(AppConfig):
    name = "apps.ai"
    verbose_name = "AI 助手"
