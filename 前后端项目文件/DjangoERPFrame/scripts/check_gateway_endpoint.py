"""校验 DSH 网关固定端口与可用性检查。

覆盖：
1. 配置与所有客户端调用点统一使用 http://127.0.0.1:9000；
2. probe() 只请求固定地址的 /api/dsh/_gw，并校验网关名称；
3. 网络异常只返回 False，不向页面调用方抛探测异常；
4. 不再存在 tasklist / netstat / 进程 PID / 监听端口发现代码；
5. Django 启动期不探测，连接失败后不再重定位地址。

    python scripts/check_gateway_endpoint.py
"""
from __future__ import annotations

import inspect
import os
import sys
from pathlib import Path

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402

from apps.ai import endpoint  # noqa: E402
from apps.ai.gateway import DshGatewayClient  # noqa: E402

PASSED = 0
FAILED = 0
FIXED_URL = "http://127.0.0.1:9000"


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        FAILED += 1
        print(f"  [FAIL] {name}  {detail}")


class FakeResponse:
    def __init__(self, payload: bytes):
        self.payload = payload

    def read(self):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def main() -> int:
    print("\n1) 固定地址与客户端调用点")
    check("端口常量固定为 9000", endpoint.GATEWAY_PORT == 9000, str(endpoint.GATEWAY_PORT))
    check("固定地址正确", endpoint.FIXED_BASE_URL == FIXED_URL, endpoint.FIXED_BASE_URL)
    check("Django 配置固定为 9000", settings.AI_GATEWAY_BASE_URL == FIXED_URL, settings.AI_GATEWAY_BASE_URL)
    check("ensure() 返回固定地址", endpoint.ensure() == FIXED_URL, endpoint.ensure())
    check("current() 返回固定地址", endpoint.current() == FIXED_URL, endpoint.current())
    state = endpoint.current_state()
    check(
        "接口快照标记 fixed",
        state.get("baseUrl") == FIXED_URL and state.get("source") == "fixed",
        str(state),
    )
    client = DshGatewayClient(api_key="qa", workspace_id="qa")
    check("网关客户端统一使用固定地址", client.base_url == FIXED_URL, client.base_url)
    check("没有进程名配置", not hasattr(settings, "AI_GATEWAY_PROCESS_NAME"))

    print("\n2) 可用性检查仅针对 9000")
    requests = []

    def fake_urlopen(request, timeout=None):
        requests.append((request.full_url, timeout))
        return FakeResponse(b'{"name":"dsh-api-gateway","enabled":true}')

    original_urlopen = endpoint.urllib.request.urlopen
    try:
        endpoint.urllib.request.urlopen = fake_urlopen
        check("匹配网关名称时探活成功", endpoint.probe())
        check(
            "请求地址仅为固定 9000",
            requests == [(f"{FIXED_URL}/api/dsh/_gw", endpoint.PROBE_TIMEOUT)],
            str(requests),
        )
        endpoint.urllib.request.urlopen = lambda request, timeout=None: FakeResponse(b'{"name":"other"}')
        check("其他服务不会被当成网关", not endpoint.probe())

        def refuse(request, timeout=None):
            raise OSError("模拟连接失败")

        endpoint.urllib.request.urlopen = refuse
        check("连接失败仅返回 False", endpoint.probe() is False)
    finally:
        endpoint.urllib.request.urlopen = original_urlopen

    print("\n3) 自动发现代码已清理")
    source = inspect.getsource(endpoint)
    forbidden = ("subprocess", "tasklist", "netstat", "pids_by_name", "listening_ports", "AI_GATEWAY_PROCESS_NAME")
    check("端点模块不含系统命令与端口发现", not any(word in source for word in forbidden))
    check("进程查找函数已删除", not hasattr(endpoint, "pids_by_name"))
    check("监听端口查找函数已删除", not hasattr(endpoint, "listening_ports"))
    check("旧地址重定位函数已删除", not hasattr(endpoint, "refresh_if_stale"))

    from apps.ai.apps import AiConfig

    check("AiConfig 启动期不探测", "ready" not in vars(AiConfig))
    check("真实固定端口探活不抛异常", isinstance(endpoint.probe(), bool))

    print("\n4) 页面加载时的连接状态与就绪判断")
    from apps.ai import views as ai_views
    from apps.ai.gateway import GatewayError

    class StubClient:
        def __init__(self, *, info=None, error=None, configured=True):
            self.info = info
            self.error = error
            self.configured = configured
            self.base_url = FIXED_URL

        def gateway_info(self):
            if self.error is not None:
                raise self.error
            return self.info

    for status in (401, 403):
        client = StubClient(error=GatewayError("模拟鉴权受限", status=status))
        state = ai_views._gateway_state(client)
        ready, reason = ai_views._gateway_verdict(client, state)
        check(f"HTTP {status} 归为端口可达但需认证", state["reachable"] and state["authRequired"])
        check(f"HTTP {status} 不就绪且提示 DSH 认证", not ready and "DSH Web 认证未通过" in reason, reason)

    client = StubClient(error=GatewayError("模拟连接拒绝", status=0))
    state = ai_views._gateway_verdict(client, ai_views._gateway_state(client))
    check("连接拒绝时不就绪且返回真实原因", state == (False, "模拟连接拒绝"), str(state))

    client = StubClient(info={"enabled": False, "version": "qa"})
    state = ai_views._gateway_state(client)
    ready, reason = ai_views._gateway_verdict(client, state)
    check("业务端点明确关闭时不就绪", not ready and "业务端点未启用" in reason, reason)

    client = StubClient(info={"enabled": True, "version": "qa"})
    state = ai_views._gateway_state(client)
    ready, reason = ai_views._gateway_verdict(client, state)
    check("网关已启用且配置齐全时就绪", ready and state["reachable"] and reason == "", reason)

    client = StubClient(info={"enabled": True}, configured=False)
    ready, reason = ai_views._gateway_verdict(client, ai_views._gateway_state(client))
    check("配置缺失时显示配置原因", not ready and "facade API Key" in reason, reason)

    print("\n5) DSH Web 认证 Cookie 透传")
    from apps.ai.gateway import DshGatewayClient as RealClient
    from apps.ai.gateway import extract_dsh_cookie, request_dsh_cookie

    raw = "sessionid=erp-secret; dsh-auth-abc=token-value; theme=light; dsh-auth-def=second"
    forwarded = extract_dsh_cookie(raw)
    check("只透传 dsh-auth-* Cookie", "erp-secret" not in forwarded and "theme" not in forwarded, forwarded)
    check("保留全部 DSH Cookie", "dsh-auth-abc=token-value" in forwarded and "dsh-auth-def=second" in forwarded, forwarded)
    with request_dsh_cookie(raw):
        scoped = RealClient(api_key="qa", workspace_id="qa")
        check("请求上下文中的 Cookie 进入网关客户端", scoped.cookie == forwarded, scoped.cookie)
    check("离开请求上下文后不残留", not RealClient(api_key="qa", workspace_id="qa").cookie)

    print("\n6) 带 Origin 的 AI POST 不被 CSRF 拦截")
    import json as _json

    from django.test import Client

    check("AI 视图 dispatch 保留 csrf_exempt", getattr(ai_views.AiChatView.dispatch, "csrf_exempt", False))
    response = Client(enforce_csrf_checks=True).post(
        "/api/ai/chat/",
        data=_json.dumps({"question": "csrf 回归"}),
        content_type="application/json",
        HTTP_ORIGIN="http://127.0.0.1:5173",
        HTTP_HOST="127.0.0.1",
    )
    body = _json.loads(response.content.decode("utf-8"))
    check("HTTP 403 已消失、返回业务 401", response.status_code == 200 and body.get("code") == 401,
          f"{response.status_code}/{body.get('code')}")

    print("\n7) facade 会话契约适配")
    import tempfile

    from apps.ai.facade import FacadeClient

    with tempfile.TemporaryDirectory() as tmp:
        old_key_file = settings.AI_FACADE_KEY_FILE
        settings.AI_FACADE_KEY_FILE = f"{tmp}/.facade-key"
        try:
            health_calls = []

            def fake_request(method, path, body=None, *, with_key=True):
                health_calls.append((method, path, body, with_key))
                if path == "/health":
                    return {"status": "ok", "enabled": True, "apiKeySet": False}
                if path == "/key":
                    return {"apiKey": "facade-qa-key", "persisted": True}
                return {}

            client = FacadeClient(api_key="")
            client._request = fake_request
            info = client.gateway_info()
            check("facade 健康状态映射", info.get("enabled") is True and info.get("name") == "ohdsh-api-facade", str(info))
            check("首次自动领取 API Key", client.api_key == "facade-qa-key" and client.configured)
            check("API Key 已落盘", (Path(settings.AI_FACADE_KEY_FILE)).read_text(encoding="utf-8") == "facade-qa-key")

            calls = []
            client._call = lambda method, payload: calls.append((method, payload)) or {"sessionId": "session-qa"}
            sandbox = []
            client._request = lambda method, path, body=None, **kw: sandbox.append((path, body)) or {}
            created = client.create_workspace("D:/DSH-File/erp-ai/qa", "QA")
            check("会话创建映射为 sessionId", created.get("id") == "session-qa", str(created))
            check("创建时传入 cwd", calls and calls[0][0] == "session.create" and "cwd" in calls[0][1], str(calls))
            check("会话钉只读沙箱", any("/sandbox-mode" in path and body.get("mode") == "read-only" for path, body in sandbox), str(sandbox))

            prompts = []
            client._call = lambda method, payload: prompts.append((method, payload)) or None
            task = client.submit_task("只读查询", "session-qa")
            check("提交任务映射为 session.prompt",
                  prompts and prompts[0][0] == "session.prompt"
                  and prompts[0][1]["content"][0]["text"] == "只读查询", str(prompts))
            check("任务号符合 ERP 格式", bool(__import__("re").match(r"^task-[A-Za-z0-9_-]{4,80}$", task["taskId"])), task["taskId"])

            client._call = lambda method, payload: {"events": [
                {"event": {"type": "user/message", "data": {}}},
                {"event": {"type": "assistant/message", "data": {"message": {"content": [{"type": "text", "text": "查询中"}]}}}},
            ]}
            running = client.get_task("task-qa", session_id="session-qa")
            check("没有 turn/end 时为 running", running["status"] == "running", str(running))

            client._call = lambda method, payload: {"events": [
                {"event": {"type": "user/message", "data": {}}},
                {"event": {"type": "assistant/message", "data": {"message": {"content": [{"type": "text", "text": "共 3 条"}]}}}},
                {"event": {"type": "turn/end", "data": {"reason": "completed"}}},
            ]}
            done = client.get_task("task-qa", session_id="session-qa")
            check("turn/end 后为 done 且取回答", done["status"] == "done" and done["output"] == "共 3 条", str(done))

            cancels = []
            client._call = lambda method, payload: cancels.append((method, payload)) or None
            cancelled = client.cancel_task("task-qa", session_id="session-qa")
            check("取消映射为 session.cancel", cancelled["cancelled"] and cancels[0][0] == "session.cancel", str(cancels))
        finally:
            settings.AI_FACADE_KEY_FILE = old_key_file

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
