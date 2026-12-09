"""校验「新建会话」与工作区绑定是否同步。

覆盖：

1. **同步创建**：`POST /api/ai/conversations/` 返回会话 id 与本次隔离状态（不再懒创建）；
2. **不复用**：连点两次得到两条不同会话、两个不同目录；
3. **路由正确**：用新会话 id 提问，消息落在该会话上，不会串到旧会话；
4. **列表口径**：空会话不进列表，提问后才出现；
5. **状态一致**：响应里的 `isolation.mode` 与 `isolation.describe()` 一致；
6. **异常**：标题超长被截断而不是报错；非法 conversationId 提问返回 404。

    python scripts/check_ai_newconversation.py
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
from django.test import Client  # noqa: E402

from apps.ai import isolation, services  # noqa: E402
from apps.ai.models import TITLE_MAX_LENGTH, AiConversation  # noqa: E402

PASSED = 0
FAILED = 0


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


def main() -> int:
    client = Client()
    data = payload(client.get("/api/auth/captcha/"))["data"]
    code = cache.get(f"auth:captcha:{data['captchaId']}")
    login = payload(
        client.post(
            "/api/auth/login/",
            data=json.dumps(
                {"enterprise": _login_enterprise("admin"), "username": "admin", "password": "Admin123456", "captchaId": data["captchaId"], "captchaCode": code}
            ),
            content_type="application/json",
        )
    )
    if login.get("code") != 200:
        raise SystemExit(f"登录失败：{login}")
    auth = {"HTTP_AUTHORIZATION": f"Bearer {login['data']['accessToken']}"}

    created: list[str] = []
    try:
        print("\n1) 新建会话同步返回 id 与隔离状态")
        first = payload(client.post("/api/ai/conversations/", data=json.dumps({}), content_type="application/json", **auth))
        check("接口返回 200", first.get("code") == 200, str(first.get("code")))
        conv_a = (first.get("data") or {}).get("conversation") or {}
        check("返回了会话 id", bool(conv_a.get("id")), conv_a.get("id", "")[:8])
        check("返回了 isolation.mode", "mode" in ((first.get("data") or {}).get("isolation") or {}), str((first.get("data") or {}).get("isolation")))
        created.append(conv_a.get("id", ""))

        second = payload(client.post("/api/ai/conversations/", data=json.dumps({}), content_type="application/json", **auth))
        conv_b = (second.get("data") or {}).get("conversation") or {}
        created.append(conv_b.get("id", ""))
        check("两次新建得到不同会话", conv_a.get("id") != conv_b.get("id"), f"{conv_a.get('id', '')[:8]} vs {conv_b.get('id', '')[:8]}")

        print("\n2) 每个新会话有自己的目录（工作区建不出来时不共用目录）")
        dir_a = isolation.directory_of(conv_a["id"])
        dir_b = isolation.directory_of(conv_b["id"])
        check("目录都已创建", bool(dir_a) and bool(dir_b), f"{dir_a.name if dir_a else '-'} / {dir_b.name if dir_b else '-'}")
        check("两个会话目录不同", dir_a != dir_b)

        print("\n3) 状态一致")
        described = isolation.describe(AiConversation.objects.get(id=conv_a["id"]))
        returned = ((first.get("data") or {}).get("isolation") or {}).get("mode")
        check("响应 mode 与 describe 一致", described.mode == returned, f"{returned} / {described.mode}")

        print("\n4) 空会话不进列表")
        listed = {item["id"] for item in payload(client.get("/api/ai/conversations/", **auth))["data"]["list"]}
        check("空会话不出现在列表", conv_a["id"] not in listed and conv_b["id"] not in listed)

        print("\n5) 用新会话提问，消息归到该会话")
        asked = payload(
            client.post(
                "/api/ai/chat/",
                data=json.dumps({"question": "部门表有多少个部门？", "conversationId": conv_a["id"]}),
                content_type="application/json",
                **auth,
            )
        )
        check("提交成功", asked.get("code") == 200, str(asked.get("msg") or asked.get("code")))
        if asked.get("code") == 200:
            check("返回的 conversationId 就是新会话", asked["data"]["conversationId"] == conv_a["id"])
            task_id = asked["data"]["taskId"]
            for _ in range(40):
                time.sleep(2)
                status = payload(client.get(f"/api/ai/chat/{task_id}/", **auth)).get("data") or {}
                if status.get("status") == "done":
                    break
            conv_a_row = AiConversation.objects.get(id=conv_a["id"])
            conv_b_row = AiConversation.objects.get(id=conv_b["id"])
            check("消息计数落在 A 上", conv_a_row.message_count > 0, f"{conv_a_row.message_count}")
            check("B 没有被写入", conv_b_row.message_count == 0, f"{conv_b_row.message_count}")
            listed_after = {item["id"] for item in payload(client.get("/api/ai/conversations/", **auth))["data"]["list"]}
            check("提问后 A 出现在列表", conv_a["id"] in listed_after)

        print("\n6) 异常处理")
        long_title = "长" * 200
        truncated = payload(
            client.post("/api/ai/conversations/", data=json.dumps({"title": long_title}), content_type="application/json", **auth)
        )
        conv_long = (truncated.get("data") or {}).get("conversation") or {}
        created.append(conv_long.get("id", ""))
        check("超长标题被截断而不是报错", truncated.get("code") == 200 and len(conv_long.get("title") or "") <= TITLE_MAX_LENGTH)

        bad = payload(
            client.post(
                "/api/ai/chat/",
                data=json.dumps({"question": "测试", "conversationId": "0" * 32}),
                content_type="application/json",
                **auth,
            )
        )
        check("不存在的 conversationId 返回 404", bad.get("code") == 404, str(bad.get("code")))
    finally:
        AiConversation.objects.filter(id__in=[cid for cid in created if cid]).delete()

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
