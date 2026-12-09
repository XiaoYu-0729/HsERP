"""AI 操作日志口径 + 登录/登出在线判定 回归。

    python scripts/check_ai_and_session_logs.py

覆盖两条本轮需求（其余日志规则不变）：

A. AI 助手日志口径
   1. 轮询（GET /api/ai/chat/<task>/）不生成操作日志；
   2. 提问（POST /api/ai/chat/）与取消（POST .../cancel/）照记；
   3. 提问的操作对象是**会话内码**（不再是会话标题）；
   4. 查看历史会话（GET /api/ai/conversations/<id>/）对象显示为「会话 + 内码」，
      不再出现「记录 + 内码」；
   5. 回答落地后前端补拉会话列表（X-Quiet: 1）不写日志（中间件层面验证）。

B. 登录 / 登出与「空闲离线 vs 会话到期」
   6. 登录写 last_seen_at 与 expires_at：有效期 = 所选凭证（1 天 / 7 天），与 Cookie 同寿命；
   7. 心跳超过 30 分钟（ONLINE_IDLE_SECONDS）→ 状态 `idle`（离线），
      但**不是退出**：logout_at / logout_type 保持为空，回来还能免登录；
   8. 超过所选有效期才真正退出：状态 `expired`，
      close_expired_sessions 用「有效期截止」回填退出时间并吊销服务端会话；
   9. 刷新时已过期 → 401 + 日志同步收尾 + Cookie 清理（不会退出后还能免登录）；
  10. 列表 / 概览的在线口径一致（online_q 与 build_queryset(status=online) 同一判据）；
  11. 登出：refresh Cookie 丢失但 access token 仍带 sid 时，回填退出并吊销会话。

脚本自带清理：临时账号 ``qa_log_*`` 与其日志在结束时删除。
"""
from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from datetime import timedelta  # noqa: E402

from django.conf import settings  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.test import Client, RequestFactory  # noqa: E402
from django.test.utils import override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.accounts import tokens as token_service  # noqa: E402
from apps.accounts.models import (  # noqa: E402
    ROLE_ADMIN,
    WORK_STATUS_ACTIVE,
    User,
)
from apps.enterprises.models import Enterprise  # noqa: E402
from apps.system import login_logs, operation_logs  # noqa: E402
from apps.system.middleware import OperationLogMiddleware  # noqa: E402
from apps.system.models import (
    LOGOUT_TYPE_EXPIRED,
    LoginLog,
    OperationLog,
)

PASSED, FAILED = [], []
USER_PREFIX = "qa_log_"
PASSWORD = "Qa@123456"


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        PASSED.append(name)
        print(f"  [PASS] {name}")
    else:
        FAILED.append(f"{name} {detail}")
        print(f"  [FAIL] {name} {detail}")


def payload(response) -> dict:
    return response.json()


def login(username: str, remember: bool = False) -> tuple[Client, str, str]:
    """登录并返回 (client, access_token, sid)。``remember`` 决定 1 天 / 7 天有效期。"""
    client = Client()
    with override_settings(AUTH_CAPTCHA_ENABLED=False):
        body = payload(
            client.post(
                "/api/auth/login/",
                data=json.dumps(
                    {
                        "enterprise": Enterprise.objects.get(
                            code=User.objects.get(username=username).enterprise_id
                        ).code,
                        "username": username,
                        "password": PASSWORD,
                        "remember": remember,
                    }
                ),
                content_type="application/json",
            )
        )
    assert body["code"] == 200, body
    refresh = client.cookies[settings.JWT_REFRESH_COOKIE].value
    return client, body["data"]["accessToken"], token_service.sid_from_refresh(refresh)


def fake_payload(**data) -> dict:
    return {"code": 200, "msg": "ok", "data": data}


def run_middleware(method: str, path: str, user, *, body: dict | None = None,
                   data: dict | None = None, quiet: bool = False,
                   page_path: str = "/ai/chat"):
    """跑一次操作日志中间件，返回本次是否写入了新行（不关心结果内容）。

    用假的 get_response 直接返回业务信封，避免真的去调 AI 网关。
    """
    factory = RequestFactory()
    request = factory.get(path) if method == "GET" else factory.post(path, data=json.dumps(body or {}),
                                                                    content_type="application/json")
    request.user = user
    request.json = body or {}
    if page_path:
        request.META["HTTP_X_PAGE_PATH"] = page_path
    if quiet:
        request.META["HTTP_X_QUIET"] = "1"

    from django.http import JsonResponse

    before = OperationLog.objects.filter(user_id=user.id).count()
    middleware = OperationLogMiddleware(lambda _req: JsonResponse(fake_payload(**(data or {}))))
    middleware(request)
    return OperationLog.objects.filter(user_id=user.id).count() - before


def purge_test_data() -> None:
    """先删日志，再用原生 SQL 删账号。

    用户表不能走 ORM 删除：``django_admin_log`` 已从库里 DROP，Django 的收集器
    仍会去 DELETE 它，直接报 42S02（见项目记忆）。
    """
    LoginLog.objects.filter(username__startswith=USER_PREFIX).delete()
    OperationLog.objects.filter(username__startswith=USER_PREFIX).delete()
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM T_ACCOUNT_USER WHERE username LIKE %s", [f"{USER_PREFIX}%"]
        )
    Enterprise.objects.filter(code__startswith="QA-LOG-").delete()


def make_user(username: str, enterprise: str) -> User:
    user = User(
        id=uuid.uuid4().hex,
        username=username,
        nickname=username,
        role=ROLE_ADMIN,
        enterprise_id=enterprise,
        work_status=WORK_STATUS_ACTIVE,
        is_active=True,
    )
    user.set_password(PASSWORD)
    user.save()
    return user


def main() -> int:
    print("=" * 70)
    print("AI 操作日志口径 + 登录/登出在线判定 回归")
    print("=" * 70)

    purge_test_data()
    ent_code = f"QA-LOG-{uuid.uuid4().hex[:6]}"
    enterprise = Enterprise.objects.create(code=ent_code, name="日志口径自检")
    user = make_user(f"{USER_PREFIX}admin", ent_code)

    # ------------------------------------------------------------------
    print("\nA1. 采集范围：轮询不记，提问 / 取消照记")
    check(
        "轮询 GET /api/ai/chat/<task>/ 不采集",
        operation_logs.should_record("GET", "/api/ai/chat/task-qa1234abcd/") is False,
    )
    check(
        "提问 POST /api/ai/chat/ 采集",
        operation_logs.should_record("POST", "/api/ai/chat/") is True,
    )
    check(
        "取消 POST /api/ai/chat/<task>/cancel/ 采集",
        operation_logs.should_record("POST", "/api/ai/chat/task-qa1234abcd/cancel/") is True,
    )

    # ------------------------------------------------------------------
    print("\nA2. 对象类型与展示：会话 + 内码")
    cid = uuid.uuid4().hex
    factory = RequestFactory()

    detail_request = factory.get(f"/api/ai/conversations/{cid}/")
    detail_request.json = {}
    summary, target_id = operation_logs.target_of(
        detail_request, fake_payload(conversation={"id": cid}), "会话"
    )
    check("会话详情对象类型=会话", operation_logs.resource_label(f"/api/ai/conversations/{cid}/") == "会话")
    check("详情对象显示「会话 + 内码」", summary == f"会话 {cid[:8]}", summary)
    check("详情对象内码完整", target_id == cid, target_id)

    chat_request = factory.post("/api/ai/chat/", data=json.dumps({"question": "现在有几个用户"}),
                                content_type="application/json")
    chat_request.json = {"question": "现在有几个用户"}
    summary, target_id = operation_logs.target_of(
        chat_request,
        fake_payload(conversationId=cid, title="现在有几个用户"),
        "会话",
    )
    check("首次提问用响应里的会话内码", summary == f"会话 {cid[:8]}", summary)
    check("提问对象不再使用会话标题", "现在有几个用户" not in summary, summary)
    check("提问对象内码完整", target_id == cid, target_id)

    with_cid = factory.post("/api/ai/chat/", data=json.dumps({"question": "q", "conversationId": cid}),
                            content_type="application/json")
    with_cid.json = {"question": "q", "conversationId": cid}
    summary, _ = operation_logs.target_of(with_cid, fake_payload(conversationId=cid), "会话")
    check("追问使用请求体里的会话内码", summary == f"会话 {cid[:8]}", summary)

    check(
        "取消提问类型=查询（不记成新增）",
        operation_logs.infer_action("POST", f"/api/ai/chat/task-qa1234abcd/cancel/")
        == "query",
    )
    check(
        "取消提问按钮=取消提问",
        operation_logs.button_text(
            "query", "会话", "", f"/api/ai/chat/task-qa1234abcd/cancel/"
        ) == "取消提问",
    )

    # ------------------------------------------------------------------
    print("\nA3. 中间件端到端：轮询 / 静默补拉不写日志，提问写 1 条")
    check(
        "轮询请求写入 0 条",
        run_middleware("GET", "/api/ai/chat/task-qa1234abcd/", user) == 0,
    )
    check(
        "回答落地后的列表补拉（X-Quiet）写入 0 条",
        run_middleware("GET", "/api/ai/conversations/", user, quiet=True) == 0,
    )
    written = run_middleware(
        "POST", "/api/ai/chat/", user,
        body={"question": "现在有几个用户"},
        data={"conversationId": cid, "title": "现在有几个用户"},
    )
    check("提问写入 1 条", written == 1, f"实际 {written}")
    row = OperationLog.objects.filter(user_id=user.id, path="/api/ai/chat/").order_by("-created_at").first()
    check("提问日志对象=会话 + 内码", row is not None and row.target == f"会话 {cid[:8]}",
          row.target if row else "无记录")
    check("提问日志按钮=提问", row is not None and row.button == "提问", row.button if row else "")
    check("提问日志类型=查询", row is not None and row.action == "query", row.action if row else "")

    # 立刻点开历史会话（3 秒合并窗口内）：对象与接口都不同，必须单独成行，
    # 不能被并进上面那条「提问」
    detail_written = run_middleware("GET", f"/api/ai/conversations/{cid}/", user,
                                    data={"conversation": {"id": cid}})
    check("查看历史会话写入 1 条", detail_written == 1, f"实际 {detail_written}")
    detail_row = (
        OperationLog.objects.filter(user_id=user.id, path=f"/api/ai/conversations/{cid}/")
        .order_by("-created_at")
        .first()
    )
    check(
        "历史会话对象=会话（不是记录）",
        detail_row is not None and detail_row.target == f"会话 {cid[:8]}"
        and detail_row.target_type == "会话",
        f"{detail_row.target}/{detail_row.target_type}" if detail_row else "无记录",
    )

    # ------------------------------------------------------------------
    print("\nA4. 进入模块：对象为空的一条独立查询，不被后续点击吞掉")
    entry_idle = run_middleware("GET", "/api/ai/balance/", user)          # 页面装载：余额
    entry_list = run_middleware("GET", "/api/ai/conversations/", user)    # 页面装载：会话列表
    check("进入模块的两条装载请求合并为 1 条", entry_idle + entry_list == 1,
          f"balance={entry_idle} list={entry_list}")
    # 合并保留的是**较早**那条（余额），所以按「两条装载接口里最新的那条」取
    entry_row = (
        OperationLog.objects.filter(
            user_id=user.id, path__in=["/api/ai/balance/", "/api/ai/conversations/"]
        )
        .order_by("-created_at")
        .first()
    )
    check("进入模块记录对象为空",
          entry_row is not None and entry_row.target == "" and entry_row.target_type == "",
          f"{entry_row.target!r}/{entry_row.target_type!r}" if entry_row else "无记录")
    check("进入模块记录合并了 2 个请求",
          entry_row is not None and entry_row.request_count >= 2,
          str(entry_row.request_count) if entry_row else "")
    # 刚进入就点历史会话：两条记录都要在（进模块 / 查看会话）。换一个会话内码，
    # 避免与上面 A3 那条同对象同接口的行按合并规则归并。
    other_cid = uuid.uuid4().hex
    click_written = run_middleware("GET", f"/api/ai/conversations/{other_cid}/", user,
                                   data={"conversation": {"id": other_cid}})
    check("紧接着点历史会话另起 1 条", click_written == 1, f"实际 {click_written}")
    check("进入模块那条仍然存在",
          OperationLog.objects.filter(pk=entry_row.pk).exists() if entry_row else False)

    # ------------------------------------------------------------------
    print("\nB1. 登录：有效期 = 所选凭证（1 天 / 7 天），心跳起点就绪")
    client, token, sid = login(user.username)
    row = LoginLog.objects.filter(session_id=sid).order_by("-login_at").first()
    check("登录日志存在", row is not None)
    check("登录即写 last_seen_at", row is not None and row.last_seen_at is not None)
    check("登录即写会话有效期", row is not None and row.expires_at is not None)
    if row is not None:
        validity = (row.expires_at - row.login_at).total_seconds()
        check("默认（不记住我）有效期 = 1 天",
              abs(validity - settings.JWT_REFRESH_TTL) < 5, f"{validity}s")
    check("刚登录判定为在线", row is not None and login_logs._status_of(row) == "online")
    check(
        "在线查询包含该行",
        login_logs.build_queryset(enterprise_id=ent_code, status="online").filter(pk=row.pk).exists(),
    )

    # 勾选「记住我」：有效期应为 7 天（Cookie 同寿命）
    client_r, token_r, sid_r = login(user.username, remember=True)
    row_r = LoginLog.objects.filter(session_id=sid_r).order_by("-login_at").first()
    check("记住我登录写行", row_r is not None)
    if row_r is not None:
        validity_r = (row_r.expires_at - row_r.login_at).total_seconds()
        check("勾选记住我有效期 = 7 天",
              abs(validity_r - settings.JWT_REFRESH_TTL_REMEMBER) < 5, f"{validity_r}s")
        check("7 天会话仍在在线",
              login_logs.build_queryset(enterprise_id=ent_code, status="online").filter(pk=row_r.pk).exists())
    check("未勾选记住我 Cookie 寿命 = 1 天",
          token_service._cookie_ttl(token_service._build_session(user, False))
          == settings.JWT_REFRESH_TTL)
    check("勾选记住我 Cookie 寿命 = 7 天",
          token_service._cookie_ttl(token_service._build_session(user, True))
          == settings.JWT_REFRESH_TTL_REMEMBER)

    # ------------------------------------------------------------------
    print("\nB2. 30 分钟无心跳 = 离线，但**不是退出**（凭证未到期）")
    idle = int(getattr(settings, "ONLINE_IDLE_SECONDS", 1800) or 1800)
    check("ONLINE_IDLE_SECONDS = 30 分钟", idle == 1800, str(idle))
    stale_at = timezone.now() - timedelta(seconds=idle + 600)
    LoginLog.objects.filter(pk=row.pk).update(last_seen_at=stale_at)
    row.refresh_from_db()
    check("心跳超时状态=离线", login_logs._status_of(row) == "idle", login_logs._status_of(row))
    check("离线行仍未有退出记录", row.logout_at is None and row.logout_type == "",
          f"{row.logout_at}/{row.logout_type}")
    check(
        "在线查询排除离线行",
        not login_logs.build_queryset(enterprise_id=ent_code, status="online").filter(pk=row.pk).exists(),
    )
    check(
        "离线筛选包含该行",
        login_logs.build_queryset(enterprise_id=ent_code, status="idle").filter(pk=row.pk).exists(),
    )
    check(
        "会话过期筛选不包含离线行（未到期）",
        not login_logs.build_queryset(enterprise_id=ent_code, status="expired").filter(pk=row.pk).exists(),
    )
    check(
        "概览在线口径与列表一致",
        LoginLog.objects.filter(enterprise_id=ent_code).filter(login_logs.online_q()).count()
        == login_logs.build_queryset(enterprise_id=ent_code, status="online").count(),
    )

    # 空闲会话不会被兜底强制收尾（这是与「会话到期」的关键区别）
    closed = login_logs.close_expired_sessions(enterprise_id=ent_code)
    check("兜底不收尾未到期的离线会话", closed == 0, f"实际 {closed}")
    row.refresh_from_db()
    check("离线会话退出方式仍为空", row.logout_at is None and row.logout_type == "", row.logout_type)

    # ------------------------------------------------------------------
    print("\nB3. 心跳恢复：回来即重新在线（同一行，不新建会话）")
    cache.delete(login_logs._TOUCH_KEY.format(sid=sid))
    login_logs.touch_session(sid)
    row.refresh_from_db()
    check("touch 后重新计入在线", login_logs._status_of(row) == "online")
    check("touch 未改写退出记录", row.logout_at is None and row.logout_type == "", row.logout_type)
    check("touch 节流键已写入", cache.get(login_logs._TOUCH_KEY.format(sid=sid)) is not None)

    # ------------------------------------------------------------------
    print("\nB4. 会话到期：真正退出（回填退出时间 + 吊销服务端会话）")
    expire_at = timezone.now() - timedelta(minutes=5)
    LoginLog.objects.filter(pk=row.pk, logout_at__isnull=True).update(
        expires_at=expire_at, last_seen_at=timezone.now()
    )
    row.refresh_from_db()
    check("到期后状态=会话过期", login_logs._status_of(row) == "expired", login_logs._status_of(row))
    check(
        "在线/离线筛选都不再包含到期行",
        not login_logs.build_queryset(enterprise_id=ent_code, status="online").filter(pk=row.pk).exists()
        and not login_logs.build_queryset(enterprise_id=ent_code, status="idle").filter(pk=row.pk).exists(),
    )

    # 让服务端会话真的存在，验证兜底会吊销它
    cache.set(f"auth:sess:{sid}", {"sid": sid, "expires_at": 1}, timeout=60)
    closed = login_logs.close_expired_sessions(enterprise_id=ent_code)
    check("到期会话被兜底收尾", closed == 1, f"实际 {closed}")
    row.refresh_from_db()
    check("退出时间=有效期截止", row.logout_at is not None and abs((row.logout_at - expire_at).total_seconds()) < 2,
          str(row.logout_at))
    check("退出方式=会话过期", row.logout_type == LOGOUT_TYPE_EXPIRED, row.logout_type)
    check("服务端会话已吊销", cache.get(f"auth:sess:{sid}") is None)
    payload_row = login_logs.to_payload(row)
    check("列表状态标签=会话过期", payload_row["statusLabel"] == "会话过期", payload_row["statusLabel"])
    check("响应带 expiresAt / lastSeenAt",
          bool(payload_row.get("expiresAt")) and bool(payload_row.get("lastSeenAt")),
          str(payload_row.keys()))

    # ------------------------------------------------------------------
    print("\nB5. 登出：Cookie 丢失也能收尾，并吊销服务端会话")
    client3, token3, sid3 = login(user.username)
    cache.set(f"auth:sess:{sid3}", {"sid": sid3}, timeout=60)
    client3.cookies.pop(settings.JWT_REFRESH_COOKIE, None)   # 模拟 Cookie 被清掉
    with override_settings(AUTH_CAPTCHA_ENABLED=False):
        body = payload(client3.post("/api/auth/logout/", HTTP_AUTHORIZATION=f"Bearer {token3}"))
    check("登出接口返回成功", body.get("code") == 200, str(body.get("code")))
    closed_row = LoginLog.objects.filter(session_id=sid3).order_by("-login_at").first()
    check("按 access token 的 sid 回填退出", closed_row is not None and closed_row.logout_at is not None,
          str(closed_row.logout_at) if closed_row else "无记录")
    check("退出方式=主动退出", closed_row is not None and closed_row.logout_type == "manual",
          closed_row.logout_type if closed_row else "")
    check("登出同时吊销服务端会话", cache.get(f"auth:sess:{sid3}") is None)

    # ------------------------------------------------------------------
    print("\nB6. 超过所选有效期：刷新失败 = 自动退出，日志同步收尾")
    client6, token6, sid6 = login(user.username)
    key6 = token_service.SESSION_KEY.format(sid=sid6)
    session6 = cache.get(key6)
    session6["expires_at"] = int(time.time()) - 1
    cache.set(key6, session6, timeout=60)
    body6 = payload(client6.post("/api/auth/refresh/"))
    check("刷新返回 401", body6.get("code") == 401, str(body6.get("code")))
    row6 = LoginLog.objects.filter(session_id=sid6).order_by("-login_at").first()
    check("日志同步收尾为会话过期",
          row6 is not None and row6.logout_type == LOGOUT_TYPE_EXPIRED,
          row6.logout_type if row6 else "无记录")
    check("退出时间已回填", row6 is not None and row6.logout_at is not None,
          str(row6.logout_at) if row6 else "")
    check("服务端会话已删除", cache.get(key6) is None)
    check("刷新 Cookie 已清理",
          not client6.cookies.get(settings.JWT_REFRESH_COOKIE)
          or client6.cookies[settings.JWT_REFRESH_COOKIE].value == "")

    # ------------------------------------------------------------------
    print("\nB7. 正常在线会话不被兜底误伤")
    client4, token4, sid4 = login(user.username)
    before = LoginLog.objects.get(session_id=sid4, logout_at__isnull=True)
    login_logs.sweep_expired_sessions(enterprise_id=ent_code)
    before.refresh_from_db()
    check("刚登录的会话保持在线", before.logout_at is None and login_logs._status_of(before) == "online")

    return 0


if __name__ == "__main__":
    try:
        main()
    finally:
        purge_test_data()
        print(f"\n合计 {len(PASSED) + len(FAILED)} 项，失败 {len(FAILED)} 项")
        if FAILED:
            for item in FAILED:
                print("  -", item)
            sys.exit(1)
