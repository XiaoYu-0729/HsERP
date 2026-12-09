"""校验「超级管理员查看数据不受企业范围限制」的规则与提示词。

覆盖：

1. **身份快照**：超管 `dataScope.enforced=false` / `crossEnterpriseAllowed=true`；
   普通用户相反；
2. **提示词**：超管用「超级管理员（可跨企业）」段、不出现「严禁跨企业查询」；
   普通用户用「企业数据隔离 · 强制」段、不出现「可查询任意企业」；
3. **只读红线不因身份放宽**：超管提示词同样含"严禁任何写入或结构变更"、同样只给只读工具；
4. **会话列表**：超管能同时看到自己跨企业的会话；普通用户只看得到本企业的；
5. **切企业**：超管切企业后列表集合不变；普通用户切企业后集合随之变化；
6. **任务归属**：超管可查自己跨企业的任务，他人仍然 404。

    python scripts/check_ai_superuser_scope.py
"""
from __future__ import annotations

import json
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.core.cache import cache  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import Client  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.ai import identity as ai_identity  # noqa: E402
from apps.ai import prompts, services  # noqa: E402
from apps.ai.models import ROLE_USER, AiConversation, AiMessage  # noqa: E402

PASSED = 0
FAILED = 0
NORMAL_USER = "qa_scope_check"
PASSWORD = "QaScope123456"
OTHER_ENTERPRISE = "ERP-OTHER"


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


def make_user(username: str, role: str, enterprise_id: str) -> User:
    drop_user(username)
    user = User(
        username=username,
        nickname=username,
        role=role,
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


def main() -> int:
    admin = User.objects.get(username="admin")
    normal = make_user(NORMAL_USER, "user", "ERP-DEMO")
    created: list[str] = []

    try:
        print("\n1) 身份 / 范围快照")
        identity_super = ai_identity.build_prompt_identity(admin)
        identity_user = ai_identity.build_prompt_identity(normal)
        check("超管 crossEnterpriseAllowed=true", identity_super["dataScope"]["crossEnterpriseAllowed"] is True)
        check("超管 enforced=false", identity_super["dataScope"]["enforced"] is False)
        check("超管 isSuperUser=true", identity_super["dataScope"]["isSuperUser"] is True)
        check("普通用户 crossEnterpriseAllowed=false", identity_user["dataScope"]["crossEnterpriseAllowed"] is False)
        check("普通用户 enforced=true", identity_user["dataScope"]["enforced"] is True)
        check(
            "默认口径都是当前企业",
            identity_super["dataScope"]["defaultScope"] == identity_user["dataScope"]["defaultScope"] == "current-enterprise",
        )

        print("\n2) 提示词：企业范围段按身份切换")
        prompt_super = prompts.build_prompt("查一下所有企业的用户", identity_super)
        prompt_user = prompts.build_prompt("查一下所有企业的用户", identity_user)
        check("超管提示词声明可跨企业", "超级管理员" in prompt_super and "可查任意企业" in prompt_super)
        check(
            "超管【数据范围】带当前用户 id + 账号",
            f"当前用户：{admin.id}（{admin.username}）" in prompt_super,
        )
        check(
            "普通用户【数据范围】带当前用户 id + 账号",
            f"当前用户：{normal.id}（{normal.username}）" in prompt_user,
        )
        check("超管提示词不再出现「严禁跨企业查询」", "严禁跨企业查询" not in prompt_super)
        check("普通用户提示词仍是强制单企业", "强制单企业" in prompt_user and "严禁跨企业查询" in prompt_user)
        check("普通用户提示词不提超管", "超级管理员" not in prompt_user)

        print("\n3) 只读红线不因身份放宽")
        check("超管提示词仍禁写入", "禁写" in prompt_super and "一律不执行" in prompt_super)
        check("超管提示词仍禁用写工具", "execute_update" in prompt_super and "禁用" in prompt_super)
        check("超管提示词仍禁 DDL", all(word in prompt_super for word in ("DROP", "ALTER", "TRUNCATE")))

        print("\n4) 会话列表：超管跨企业可见，普通用户只看本企业")
        conv_demo = services.create_conversation(admin, "本企业会话")
        conv_other = services.create_conversation(admin, "其他企业会话")
        AiConversation.objects.filter(id=conv_other.id).update(enterprise_id=OTHER_ENTERPRISE)
        created += [conv_demo.id, conv_other.id]
        # 列表只显示有消息的会话
        for conv in (conv_demo, conv_other):
            AiMessage.objects.create(conversation=conv, role=ROLE_USER, content="测试")
            AiConversation.objects.filter(id=conv.id).update(message_count=1)

        ids_super = {item.id for item in services.list_conversations(admin)}
        check("超管同时看到两家企业的会话", {conv_demo.id, conv_other.id} <= ids_super, f"{len(ids_super)} 条")

        conv_normal = services.create_conversation(normal, "普通用户会话")
        created.append(conv_normal.id)
        AiMessage.objects.create(conversation=conv_normal, role=ROLE_USER, content="测试")
        AiConversation.objects.filter(id=conv_normal.id).update(message_count=1)
        ids_normal = {item.id for item in services.list_conversations(normal)}
        check("普通用户只看到自己企业的会话", conv_normal.id in ids_normal, f"{len(ids_normal)} 条")
        check("普通用户看不到其他企业的会话", conv_other.id not in ids_normal)

        print("\n5) 切企业：超管集合不变，普通用户随企业变化")
        original_enterprise = admin.enterprise_id
        User.objects.filter(id=admin.id).update(enterprise_id=OTHER_ENTERPRISE)
        admin.refresh_from_db()
        ids_after_switch = {item.id for item in services.list_conversations(admin)}
        check("超管切企业后会话集合不变", ids_after_switch == ids_super, f"{len(ids_after_switch)} vs {len(ids_super)}")
        User.objects.filter(id=admin.id).update(enterprise_id=original_enterprise)
        admin.refresh_from_db()

        User.objects.filter(id=normal.id).update(enterprise_id=OTHER_ENTERPRISE)
        normal.refresh_from_db()
        ids_normal_after = {item.id for item in services.list_conversations(normal)}
        check("普通用户切企业后看不到原企业会话", conv_normal.id not in ids_normal_after, f"{len(ids_normal_after)} 条")
        User.objects.filter(id=normal.id).update(enterprise_id="ERP-DEMO")
        normal.refresh_from_db()

        print("\n6) 任务归属：超管可查跨企业任务，他人仍 404")
        client = Client()
        auth_super = login(client, "admin", "Admin123456")
        task_id = "task-scope-test-0001"
        AiMessage.objects.create(conversation=conv_other, role=ROLE_USER, content="跨企业任务", task_id=task_id)
        own = services_is_owned(admin, task_id)
        check("超管能认领自己跨企业的任务", own is True)
        check("普通用户认领不到他人任务", services_is_owned(normal, task_id) is False)
    finally:
        AiConversation.objects.filter(id__in=created).delete()
        drop_user(NORMAL_USER)

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    return 0 if FAILED == 0 else 1


def services_is_owned(user, task_id: str) -> bool:
    """复用视图里的归属判定（保持一致，避免两套逻辑漂移）。"""
    from apps.ai.views import _owned_task

    return _owned_task(user, task_id) is not None


if __name__ == "__main__":
    sys.exit(main())
