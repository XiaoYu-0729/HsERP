"""ohdsh-api-facade 客户端：把 facade 的会话 API 适配成 ERP 现有「工作区 + 任务」协议。

facade 契约（``/api-gw/v1``）：

* ``GET  /health``                          状态 / 是否启用 / 是否已发 API Key
* ``POST /key``                            首次自助发放 API Key（无密钥时）
* ``POST /proxy/session.create``            建会话（一个 ERP 会话 = 一个 DSH session）
* ``POST /proxy/session.prompt``            提交问题
* ``POST /proxy/session.history``           读取会话事件，判断回合是否结束
* ``POST /proxy/session.cancel``            取消正在跑的回合
* ``POST /sessions/<id>/sandbox-mode``      会话沙箱模式（只用只读档）

ERP 侧仍沿用「提交拿 taskId → 轮询」的交互：taskId 只作幂等键，真正的会话 id
保存在 ``AiConversation.workspace_id``。
"""
from __future__ import annotations

import json
import logging
import os
import stat
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from django.conf import settings

from apps.ai import endpoint as gateway_endpoint
from apps.ai.gateway import GatewayError, _REQUEST_DSH_COOKIE

logger = logging.getLogger(__name__)

#: facade 路由前缀
FACADE_PREFIX = gateway_endpoint.FACADE_PREFIX


def _key_file() -> Path:
    raw = (getattr(settings, "AI_FACADE_KEY_FILE", "") or "").strip()
    return Path(raw) if raw else Path(settings.BASE_DIR) / ".facade-key"


def _read_key_file() -> str:
    path = _key_file()
    try:
        return path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    except OSError:
        logger.warning("读取 facade API Key 文件失败：%s", path, exc_info=True)
        return ""


def _write_key_file(key: str) -> None:
    path = _key_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(key, encoding="utf-8")
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        logger.warning("写入 facade API Key 文件失败：%s", path, exc_info=True)


def _message_of(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read().decode("utf-8", errors="ignore").strip()
    except Exception:  # noqa: BLE001
        return ""
    if not raw:
        return ""
    try:
        payload = json.loads(raw)
    except ValueError:
        return raw[:200]
    return str((payload or {}).get("error") or (payload or {}).get("hint") or "")[:200]


class FacadeClient:
    """facade 的最小封装（同步、无状态，用完即弃）。"""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        timeout: int | None = None,
        cookie: str | None = None,
    ):
        self.base_url = f"{gateway_endpoint.FIXED_BASE_URL}{FACADE_PREFIX}".rstrip("/")
        self.api_key = (
            api_key
            if api_key is not None
            else (getattr(settings, "AI_FACADE_API_KEY", "") or "").strip() or _read_key_file()
        )
        self.timeout = int(timeout or getattr(settings, "AI_GATEWAY_TIMEOUT", 30))
        self.cookie = cookie if cookie is not None else _REQUEST_DSH_COOKIE.get()

    @property
    def configured(self) -> bool:
        """提交问题只需「地址 + API Key」；DSH 会话在首次提问时创建。"""
        return bool(self.base_url and self.api_key)

    # ------------------------------------------------------------------
    # HTTP
    # ------------------------------------------------------------------
    def _request(self, method: str, path: str, body: dict | None = None, *, with_key: bool = True) -> Any:
        url = f"{self.base_url}{path}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if with_key and self.api_key:
            request.add_header("x-api-key", self.api_key)
        if self.cookie:
            request.add_header("Cookie", self.cookie)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            message = _message_of(exc) or f"facade 返回 HTTP {exc.code}"
            logger.warning("ohdsh-api-facade %s %s -> %s %s", method, path, exc.code, message)
            raise GatewayError(message, status=exc.code) from exc
        except Exception as exc:  # noqa: BLE001 - 连接失败统一收敛
            logger.warning("ohdsh-api-facade %s %s 连接失败：%s", method, path, exc)
            raise GatewayError(f"连接 AI 服务失败（{self.base_url}）：{exc}", status=0) from exc
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8", errors="ignore"))
        except ValueError as exc:
            raise GatewayError("AI 服务返回了非 JSON 响应", status=502) from exc

    def _call(self, method: str, payload: dict) -> Any:
        """调用 ``/proxy/<method>``，把 server-response 的 ``result.ok`` 展开。"""
        envelope = {
            "type": "client-request",
            "rpcId": uuid.uuid4().hex,
            "method": method,
            "payload": payload,
        }
        data = self._request("POST", f"/proxy/{method}", envelope)
        result = (data or {}).get("result") or {}
        if result.get("ok") is not True:
            error = result.get("error") or {}
            raise GatewayError(
                str(error.get("message") or "AI 服务调用失败")[:300],
                status=502,
            )
        return result.get("value")

    # ------------------------------------------------------------------
    # 状态 / 密钥
    # ------------------------------------------------------------------
    def gateway_info(self) -> dict:
        """读取 facade 健康状态；首次无 Key 时自助发放并落盘。"""
        health = self._request("GET", "/health", with_key=False) or {}
        if health.get("status") == "disabled" or health.get("enabled") is False:
            return {"name": "ohdsh-api-facade", "enabled": False, "version": ""}
        if not health.get("apiKeySet"):
            # DSH 重启/换 profile 后门面可能「没有密钥」：本机旧文件已失效，重新领取。
            if self.api_key:
                logger.info("facade 当前无已发放密钥，丢弃本地旧 Key 并重新领取")
            minted = self._request("POST", "/key", {}, with_key=False) or {}
            key = str(minted.get("apiKey") or "").strip()
            if not key:
                raise GatewayError("facade 未返回 API Key（可能已关闭自助发放）", status=401)
            self.api_key = key
            _write_key_file(key)
            logger.info("已从 facade 自助发放 API Key 并写入 %s", _key_file())
        elif not self.api_key:
            raise GatewayError(
                "facade 已发放过 API Key，但本机缺少 AI_FACADE_API_KEY / .facade-key；"
                "请在 DSH 设置里重置门面密钥后写入环境变量",
                status=401,
            )
        return {
            "name": "ohdsh-api-facade",
            "enabled": bool(health.get("enabled", True)),
            "version": str(health.get("version") or ""),
            "upstream": str(health.get("upstream") or ""),
        }

    # ------------------------------------------------------------------
    # 兼容 ERP 的「工作区」映射：一个会话 = 一个 DSH session
    # ------------------------------------------------------------------
    def create_workspace(self, path: str, name: str, *, token: str | None = None) -> dict:
        value = self._call("session.create", {"cwd": str(path).replace("\\", "/")}) or {}
        session_id = str(value.get("sessionId") or "").strip()
        if not session_id:
            raise GatewayError("facade 未返回 sessionId")
        # 只读红线：会话创建后立即钉到 read-only 沙箱档；失败不阻断提问（提示词仍有只读约束）
        try:
            self._request("POST", f"/sessions/{session_id}/sandbox-mode", {"mode": "read-only"})
        except GatewayError as exc:
            logger.warning("设置 facade 会话只读沙箱失败（%s）：%s", session_id, exc.message)
        return {"id": session_id, "name": name, "path": path}

    def delete_workspace(self, workspace_id: str, *, token: str | None = None) -> dict:
        """facade 不提供会话删除；历史留在 DSH，ERP 侧只解除引用。"""
        return {"deleted": False, "id": workspace_id}

    # ------------------------------------------------------------------
    # 兼容 ERP 的「任务」映射：prompt 异步执行，轮询 history 判断回合结束
    # ------------------------------------------------------------------
    def submit_task(self, prompt: str, workspace_id: str | None = None) -> dict:
        session_id = (workspace_id or "").strip()
        if not session_id:
            raise GatewayError("AI 会话尚未创建（缺少 sessionId）")
        request_id = f"erp-{uuid.uuid4().hex}"
        self._call(
            "session.prompt",
            {
                "sessionId": session_id,
                "requestId": request_id,
                "mode": "queue",
                "content": [{"type": "text", "text": prompt}],
            },
        )
        return {
            "taskId": f"task-{uuid.uuid4().hex}",
            "sessionId": session_id,
            "requestId": request_id,
            "model": {},
        }

    @staticmethod
    def _text_of(message: dict) -> str:
        content = (message or {}).get("content")
        if isinstance(content, str):
            return content.strip()
        parts = []
        for part in content or []:
            if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                parts.append(str(part["text"]))
        return "\n".join(parts).strip()

    def get_task(self, task_id: str, *, session_id: str = "") -> dict:
        sid = (session_id or "").strip()
        if not sid:
            raise GatewayError("缺少会话 id，无法查询任务")
        value = self._call("session.history", {"sessionId": sid}) or {}
        events = list(value.get("events") or [])

        # 只统计「本回合」：最后一条用户消息之后的事件
        last_user = -1
        for index, item in enumerate(events):
            event = (item or {}).get("event") or {}
            if event.get("type") == "user/message":
                last_user = index
        turn = events[last_user + 1:] if last_user >= 0 else events

        ended = False
        texts: list[str] = []
        for item in turn:
            event = (item or {}).get("event") or {}
            if event.get("type") == "turn/end":
                ended = True
            elif event.get("type") == "assistant/message":
                text = self._text_of((event.get("data") or {}).get("message") or {})
                if text:
                    texts.append(text)

        status = "done" if ended else "running"
        return {
            "taskId": task_id,
            "status": status,
            "output": "\n\n".join(texts) if ended else "",
            "messages": [],
            "workspaceId": sid,
            "submittedAt": 0,
        }

    def cancel_task(self, task_id: str, *, session_id: str = "") -> dict:
        sid = (session_id or "").strip()
        if not sid:
            raise GatewayError("缺少会话 id，无法取消任务")
        self._call("session.cancel", {"sessionId": sid})
        return {"cancelled": True, "taskId": task_id}
