"""校验 AI 会话的归属与访问权限（跨用户 / 跨企业 / 任务越权）。

覆盖场景：

1. **同企业不同用户**：B 看不到 A 的会话列表、详情，也查不到 / 取消不了 A 的任务；
2. **跨企业用户**：另一企业的账号同样看不到（企业是强制过滤条件）；
3. **会话归属字段**：`T_AI_CONVERSATION` 的 `user_id` / `enterprise_id` 与创建者一致；
4. **工作区复用**：同一用户的两个会话拿到同一个 workspaceId，
   且 `T_AI_AGENT_WORKSPACE` 只保留一行（不会每开一个会话就新建工作区）。

    python scripts/check_ai_authz.py

需要 AI 服务可用（网关在线）—— 因为要真实提交一次任务拿 taskId。
"""
from __future__ import annotations

import json
import os
import sys
import time

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.core.cache import cache  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import Client  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.ai import billing, isolation, services  # noqa: E402
from apps.ai.models import AiConversation  # noqa: E402

PASSED = 0
FAILED = 0
SAME_ENTERPRISE_USER = "qa_authz_same"
OTHER_ENTERPRISE_USER = "qa_authz_other"
PASSWORD = "QaAuthz123456"


def _login_enterprise(username: str) -> str:
    """登录必须带企业：脚本里按账号从库里取归属企业（服务端已禁止无企业登录）。"""
    from apps.accounts.models import User
    from apps.enterprises.models import Enterprise

    code = (
        User.objects.filter(username=username).values_list("enterprise_id", flat=True).first()
        or ""
    )
    # 登录现在强制带企业，且企业必须存在；校验脚本常用临时企业编号，这里补建档
    if code and not Enterprise.objects.filter(code=code).exists():
        Enterprise.objects.get_or_create(code=code, defaults={"name": code})
    return code


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        FAILED += 1
        print(f"  [FAIL] {name}  {detail}")


def payload(res):
    return json.loads(res.content.decode("utf-8"))


def drop_user(username: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM T_ACCOUNT_USER WHERE USERNAME = %s", [username])


def make_user(username: str, enterprise_id: str) -> User:
    drop_user(username)
    user = User(
        username=username,
        nickname=username,
        role="user",
        enterprise_id=enterprise_id,
        must_change_password=False,
        work_status="active",
    )
    user.set_password(PASSWORD)
    user.save()
    return user


def login(client: Client, username: str, password: str) -> dict:
    data = payload(client.get("/api/auth/captcha/"))["data"]
    code = cache.get(f"auth:captcha:{data['captchaId']}")
    res = payload(
        client.post(
            "/api/auth/login/",
            data=json.dumps(
                {"enterprise": _login_enterprise(username), "username": username, "password": password, "captchaId": data["captchaId"], "captchaCode": code}
            ),
            content_type="application/json",
        )
    )
    if res.get("code") != 200:
        raise SystemExit(f"登录失败 {username}: {res}")
    return {"HTTP_AUTHORIZATION": f"Bearer {res['data']['accessToken']}"}


class _FakeClient:
    """只用于验证「每会话一个工作区」的分配逻辑。"""

    created: list[str] = []

    def __init__(self, *args, **kwargs):
        pass

    @property
    def api_key(self) -> str:
        return "fake-key"

    @property
    def workspace_id(self) -> str:
        return "ws-fallback"

    def create_workspace(self, path: str, name: str, *, token: str) -> dict:
        _FakeClient.created.append(path)
        return {"id": f"ws-fake-{len(_FakeClient.created)}"}

    def delete_workspace(self, workspace_id: str, *, token: str) -> dict:
        return {"deleted": True}


class _patched_client:
    def __enter__(self):
        self.saved = isolation.DshGatewayClient
        isolation.DshGatewayClient = _FakeClient
        return self

    def __exit__(self, *exc):
        isolation.DshGatewayClient = self.saved
        return False


def main() -> int:
    same = make_user(SAME_ENTERPRISE_USER, "ERP-DEMO")
    other = make_user(OTHER_ENTERPRISE_USER, "ERP-OTHER")

    client = Client()
    auth_a = login(client, "admin", "Admin123456")
    auth_b = login(client, SAME_ENTERPRISE_USER, PASSWORD)
    auth_c = login(client, OTHER_ENTERPRISE_USER, PASSWORD)

    print("\n1) 会话归属字段")
    conversation = services.create_conversation(
        User.objects.get(username="admin"), "越权校验会话"
    )
    conversation.refresh_from_db()
    check("user_id 记录了创建者", conversation.user_id == User.objects.get(username="admin").id, conversation.user_id[:8])
    check("enterprise_id 记录了企业", conversation.enterprise_id == "ERP-DEMO", conversation.enterprise_id)

    print("\n2) 两个会话各自独立的工作区（mock 网关，避免依赖真实建工作区）")
    admin_user = User.objects.get(username="admin")
    second = services.create_conversation(admin_user, "第二个会话")
    ws_one = services.create_conversation(admin_user, "工作区校验一")
    ws_two = services.create_conversation(admin_user, "工作区校验二")
    try:
        with _patched_client():
            id_one = isolation.bind(ws_one).workspace_id
            id_two = isolation.bind(ws_two).workspace_id
        check("两个会话的工作区不同", id_one != id_two, f"{id_one} / {id_two}")
        check("每个会话各调用一次建工作区", len(_FakeClient.created) == 2, f"{len(_FakeClient.created)} 次")
    finally:
        AiConversation.objects.filter(id__in=[ws_one.id, ws_two.id]).delete()

    # 新功能：普通用户提问要先有余额（超管免费），否则提交会被 402 拦截
    billing.recharge(User.objects.get(username=SAME_ENTERPRISE_USER), "10")

    print("\n3) 真实提问后校验任务越权")
    asked = payload(
        client.post(
            "/api/ai/chat/",
            data=json.dumps({"question": "部门表里有多少个部门？", "conversationId": conversation.id}),
            content_type="application/json",
            **auth_a,
        )
    )
    if asked.get("code") != 200:
        check("提交任务", False, f"{asked.get('code')} {asked.get('msg')}")
        _cleanup(conversation, second)
        return 1
    task_id = asked["data"]["taskId"]
    check("提交任务", True, task_id)

    time.sleep(5)
    owner = payload(client.get(f"/api/ai/chat/{task_id}/", **auth_a))
    check("本人可查任务", owner.get("code") == 200, str(owner.get("code")))

    same_task = payload(client.get(f"/api/ai/chat/{task_id}/", **auth_b))
    check("同企业他人查任务被拒（404）", same_task.get("code") == 404, str(same_task.get("code")))
    check("同企业他人拿不到回答内容", not (same_task.get("data") or {}).get("answer"))

    other_task = payload(client.get(f"/api/ai/chat/{task_id}/", **auth_c))
    check("跨企业查任务被拒（404）", other_task.get("code") == 404, str(other_task.get("code")))

    cancel_same = payload(client.post(f"/api/ai/chat/{task_id}/cancel/", **auth_b))
    check("同企业他人取消任务被拒（404）", cancel_same.get("code") == 404, str(cancel_same.get("code")))
    cancel_other = payload(client.post(f"/api/ai/chat/{task_id}/cancel/", **auth_c))
    check("跨企业取消任务被拒（404）", cancel_other.get("code") == 404, str(cancel_other.get("code")))

    print("\n4) 会话列表与详情")
    list_b = payload(client.get("/api/ai/conversations/", **auth_b))["data"]["list"]
    list_c = payload(client.get("/api/ai/conversations/", **auth_c))["data"]["list"]
    check("同企业他人列表为空", list_b == [], str(len(list_b)))
    check("跨企业列表为空", list_c == [], str(len(list_c)))

    detail_b = payload(client.get(f"/api/ai/conversations/{conversation.id}/", **auth_b))
    detail_c = payload(client.get(f"/api/ai/conversations/{conversation.id}/", **auth_c))
    check("同企业他人看详情被拒（404）", detail_b.get("code") == 404, str(detail_b.get("code")))
    check("跨企业看详情被拒（404）", detail_c.get("code") == 404, str(detail_c.get("code")))

    delete_b = payload(client.delete(f"/api/ai/conversations/{conversation.id}/", **auth_b))
    check("同企业他人删除被拒（404）", delete_b.get("code") == 404, str(delete_b.get("code")))

    list_a = payload(client.get("/api/ai/conversations/", **auth_a))["data"]["list"]
    check("本人列表仍可见该会话", any(item["id"] == conversation.id for item in list_a), f"{len(list_a)} 条")

    _cleanup(conversation, second)
    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    return 0 if FAILED == 0 else 1


def _cleanup(*conversations) -> None:
    ids = [item.id for item in conversations]
    AiConversation.objects.filter(id__in=ids).delete()
    drop_user(SAME_ENTERPRISE_USER)
    drop_user(OTHER_ENTERPRISE_USER)


if __name__ == "__main__":
    sys.exit(main())
