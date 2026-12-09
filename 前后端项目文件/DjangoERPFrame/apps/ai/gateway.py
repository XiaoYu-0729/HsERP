"""dsh-api-gateway 客户端。

**只做一件事**：把 Django 侧的业务请求翻译成网关的 HTTP 调用，再原样把结果带回来。
不实现、不修改 DeepSeek Harness 本身。

网关接口（`docs/api.md`，缩写）：

============================  =======  ==============  ==========================
路径                          方法     鉴权            说明
============================  =======  ==============  ==========================
`/api/dsh/_gw`                GET      免             网关名称 / 版本 / 是否启用
`/api/dsh/_gw/status`         GET      免             启用状态 + admin token（敏感）
`/api/dsh/_gw/toggle`         POST     admin          启停业务端点
`/api/dsh/users`              GET/POST admin          列表 / 建用户（返回 apiKey）
`/api/dsh/workspaces`         GET/POST admin          列表 / 建工作区
`/api/dsh/health`             GET      免             健康检查
`/api/dsh/models`             GET      user           可用 provider / model
`/api/dsh/task`               POST     user           提交任务（异步，返回 taskId）
`/api/dsh/task/{id}`          GET      user           查询任务（running / done + output）
`/api/dsh/task/{id}/cancel`   POST     user           取消任务
============================  =======  ==============  ==========================

两个凭证是**不同量级**的权限：user apiKey 只能提任务/查自己，admin token 能建用户与
启停服务。所以运行期只用 apiKey（``AI_GATEWAY_API_KEY``）；admin token 已随旧引导命令
（``ai_gateway_setup``）一起下线，不再由本项目调用。

HTTP 客户端用标准库 ``urllib``：不引入额外依赖，也不把异步框架带进这套同步视图里。
"""
from __future__ import annotations

import json
import logging
import socket
import urllib.error
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from django.conf import settings

from apps.ai import endpoint as gateway_endpoint

logger = logging.getLogger(__name__)

#: 网关业务前缀（由插件自己挂载，固定）——与端点解析共用同一个常量
API_PREFIX = gateway_endpoint.API_PREFIX

#: DSH Web 会话 Cookie 前缀（浏览器完成启动令牌认证后由 9000 写入）
DSH_COOKIE_PREFIX = "dsh-auth-"

#: 当前请求中可透传给 DSH 的 Cookie（同一请求内的所有网关调用共享）
_REQUEST_DSH_COOKIE: ContextVar[str] = ContextVar("ai_request_dsh_cookie", default="")


def extract_dsh_cookie(cookie_header: str) -> str:
    """只保留 DSH 自己的 ``dsh-auth-*`` Cookie，绝不转发 ERP 的登录 Cookie。"""
    parts = []
    for segment in (cookie_header or "").split(";"):
        name = segment.split("=", 1)[0].strip()
        if name.startswith(DSH_COOKIE_PREFIX):
            parts.append(segment.strip())
    return "; ".join(parts)


def bind_request_cookie(cookie_header: str):
    """把本次 HTTP 请求的 DSH Cookie 放进上下文，返回用于恢复的 token。"""
    return _REQUEST_DSH_COOKIE.set(extract_dsh_cookie(cookie_header))


def reset_request_cookie(token) -> None:
    _REQUEST_DSH_COOKIE.reset(token)


@contextmanager
def request_dsh_cookie(cookie_header: str):
    token = bind_request_cookie(cookie_header)
    try:
        yield
    finally:
        reset_request_cookie(token)


class GatewayError(Exception):
    """网关不可用 / 返回错误。``status`` 为 HTTP 状态码，0 表示"连不上"。"""

    def __init__(self, message: str, *, status: int = 0):
        super().__init__(message)
        self.message = message
        self.status = status


class DshGatewayClient:
    """dsh-api-gateway 的最小封装（同步、无状态，用完即弃）。"""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        workspace_id: str | None = None,
        timeout: int | None = None,
        cookie: str | None = None,
    ):
        # 所有调用点统一使用固定的 9000 端口，不接受调用方传入其他地址。
        self.base_url = gateway_endpoint.ensure()
        # DSH Web 全局认证：浏览器已认证时，将同源 dsh-auth-* Cookie 透传给网关
        self.cookie = cookie if cookie is not None else _REQUEST_DSH_COOKIE.get()
        self.api_key = api_key if api_key is not None else getattr(settings, "AI_GATEWAY_API_KEY", "")
        self.workspace_id = (
            workspace_id if workspace_id is not None else getattr(settings, "AI_GATEWAY_WORKSPACE_ID", "")
        )
        self.timeout = int(timeout or getattr(settings, "AI_GATEWAY_TIMEOUT", 30))

    # ------------------------------------------------------------------
    # 基础
    # ------------------------------------------------------------------
    @property
    def configured(self) -> bool:
        """是否已具备「提交任务」的全部条件（地址 + apiKey + 工作区）。"""
        return bool(self.base_url and self.api_key and self.workspace_id)

    def _request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        token: str | None = None,
        timeout: int | None = None,
    ) -> Any:
        url = f"{self.base_url}{API_PREFIX}{path}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        key = token if token is not None else self.api_key
        if key:
            # 文档两种头都认；x-api-key 更直观，Bearer 留给反向代理场景
            request.add_header("x-api-key", key)
        if self.cookie:
            request.add_header("Cookie", self.cookie)

        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            message = _error_message(exc)
            logger.warning("dsh-api-gateway %s %s -> %s %s", method, path, exc.code, message)
            raise GatewayError(message, status=exc.code) from exc
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            reason = getattr(exc, "reason", exc)
            logger.warning("dsh-api-gateway %s %s 连接失败：%s", method, path, reason)
            raise GatewayError(f"连接 AI 服务失败（{self.base_url}）：{reason}", status=0) from exc

        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8", errors="ignore"))
        except ValueError as exc:
            raise GatewayError("AI 服务返回了非 JSON 响应", status=502) from exc

    # ------------------------------------------------------------------
    # 免鉴权 / 控制端点
    # ------------------------------------------------------------------
    def gateway_info(self) -> dict:
        return self._request("GET", "/_gw")

    def gateway_status(self, *, token: str | None = None) -> dict:
        return self._request("GET", "/_gw/status", token=token or getattr(settings, "AI_GATEWAY_ADMIN_TOKEN", ""))

    def toggle(self, *, token: str | None = None) -> dict:
        return self._request(
            "POST", "/_gw/toggle", token=token or getattr(settings, "AI_GATEWAY_ADMIN_TOKEN", "")
        )

    def health(self) -> dict:
        return self._request("GET", "/health")

    # ------------------------------------------------------------------
    # 管理员端点（仅引导命令使用）
    # ------------------------------------------------------------------
    def list_users(self, *, token: str) -> list:
        return self._request("GET", "/users", token=token) or []

    def create_user(self, name: str, *, token: str) -> dict:
        return self._request("POST", "/users", {"name": name}, token=token)

    def list_workspaces(self, *, token: str) -> list:
        return self._request("GET", "/workspaces", token=token) or []

    def create_workspace(self, path: str, name: str, *, token: str) -> dict:
        return self._request("POST", "/workspaces", {"path": path, "name": name}, token=token)

    def delete_workspace(self, workspace_id: str, *, token: str) -> dict:
        return self._request("DELETE", f"/workspaces/{workspace_id}", token=token)

    # ------------------------------------------------------------------
    # 业务端点（用户 apiKey）
    # ------------------------------------------------------------------
    def models(self) -> dict:
        return self._request("GET", "/models")

    def submit_task(self, prompt: str, workspace_id: str | None = None) -> dict:
        """提交一次问答任务（异步）。返回 ``taskId`` / ``sessionId`` / ``model``。

        ``workspace_id`` 由调用方指定：本项目**一个会话用一个工作区** —— 网关的持久会话
        按 (用户 × 工作区) 划分，只有换工作区才能真正换掉上下文（网关的 DELETE /memory
        只是丢弃会话引用，历史仍留在 DSH 里，实测新建会话仍会带上文）。
        """
        target = (workspace_id or self.workspace_id or "").strip()
        if not target:
            raise GatewayError("AI 服务未配置工作区（AI_GATEWAY_WORKSPACE_ID）")
        if not self.api_key:
            raise GatewayError("AI 服务未配置（缺少 AI_GATEWAY_API_KEY）")
        body: dict[str, Any] = {"workspaceId": target, "prompt": prompt}
        provider = (getattr(settings, "AI_GATEWAY_PROVIDER", "") or "").strip()
        model = (getattr(settings, "AI_GATEWAY_MODEL", "") or "").strip()
        # provider / model 必须成对出现，缺一个就不传（由 Harness 用默认模型）
        if provider and model:
            body["provider"] = provider
            body["model"] = model
        return self._request("POST", "/task", body)

    def get_task(self, task_id: str) -> dict:
        return self._request("GET", f"/task/{task_id}")

    def cancel_task(self, task_id: str) -> dict:
        return self._request("POST", f"/task/{task_id}/cancel")



def _error_message(exc: urllib.error.HTTPError) -> str:
    """网关的错误体统一是 ``{"error": "..."}``；解析失败就退回状态码。"""
    try:
        raw = exc.read()
        payload = json.loads(raw.decode("utf-8", errors="ignore")) if raw else {}
        message = (payload or {}).get("error") or ""
        if message:
            return str(message)
    except Exception:  # noqa: BLE001 - 错误体解析失败不影响报错本身
        pass
    if exc.code == 401:
        return "AI 服务鉴权失败（HTTP 401：DSH Web 全局认证未通过，或网关 apiKey 无效）"
    if exc.code == 404:
        return "AI 服务端点不存在（网关未安装 / 未启用 / 路径前缀不符）"
    return f"AI 服务返回 HTTP {exc.code}"
