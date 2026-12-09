"""校验会话隔离层：一个会话一个工作区 + 一个独占目录。

覆盖：

1. **绑定**：两个会话各拿一个独立 workspaceId、各自一个目录，互不相同；
2. **复用**：同一个会话重复 bind 不会重复建工作区；
3. **状态**：`describe()` 能区分 isolated / shared，且 shared 带上原因；
4. **降级**：建工作区失败时不抛异常、回落兜底、`capability().lastError` 有记录；
5. **释放**：isolated 会话删除时调 `delete_workspace`；shared（兜底）绝不删；
6. **回收**：`orphan_directories()` 只列出没有会话引用的 `s-*` 目录；
7. **路径安全**：目录都在根目录内，名字匹配 `s-<12hex>`。

    python scripts/check_ai_isolation.py
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import cache  # noqa: E402

from apps.ai import isolation, services, workspaces  # noqa: E402
from apps.ai.gateway import GatewayError  # noqa: E402
from apps.ai.models import AiConversation  # noqa: E402

PASSED = 0
FAILED = 0
TMP_ROOT = Path(settings.AI_GATEWAY_WORKSPACE_ROOT).parent / "erp-ai-iso-verify"


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        FAILED += 1
        print(f"  [FAIL] {name}  {detail}")


class FakeClient:
    created: list[str] = []
    deleted: list[str] = []
    fail = False

    def __init__(self, *args, **kwargs):
        pass

    @property
    def api_key(self) -> str:
        return "fake-key"

    @property
    def workspace_id(self) -> str:
        return "ws-fallback"

    def create_workspace(self, path: str, name: str, *, token: str) -> dict:
        if FakeClient.fail:
            raise GatewayError("模拟建工作区失败", status=400)
        FakeClient.created.append(path)
        return {"id": f"ws-iso-{len(FakeClient.created)}"}

    def delete_workspace(self, workspace_id: str, *, token: str) -> dict:
        FakeClient.deleted.append(workspace_id)
        return {"deleted": True}


class patched_gateway:
    """替换 isolation 模块里引用的客户端。"""

    def __enter__(self):
        self.saved = isolation.DshGatewayClient
        isolation.DshGatewayClient = FakeClient
        return self

    def __exit__(self, *exc):
        isolation.DshGatewayClient = self.saved
        return False


def main() -> int:
    settings.AI_GATEWAY_WORKSPACE_ROOT = str(TMP_ROOT)
    settings.AI_GATEWAY_WORKSPACE_ID = "ws-fallback"
    shutil.rmtree(TMP_ROOT, ignore_errors=True)
    TMP_ROOT.mkdir(parents=True, exist_ok=True)

    from apps.accounts.models import User

    admin = User.objects.get(username="admin")
    created: list[str] = []

    try:
        print("\n1) 每个会话绑定独立工作区与目录")
        conv_a = services.create_conversation(admin, "隔离校验 A")
        conv_b = services.create_conversation(admin, "隔离校验 B")
        created += [conv_a.id, conv_b.id]
        FakeClient.created = []
        with patched_gateway():
            bind_a = isolation.bind(conv_a)
            bind_b = isolation.bind(conv_b)
        check("两个会话的工作区不同", bind_a.workspace_id != bind_b.workspace_id, f"{bind_a.workspace_id} / {bind_b.workspace_id}")
        check("两个会话都判定为 isolated", bind_a.isolated and bind_b.isolated)
        check("两个会话的目录不同", bind_a.directory != bind_b.directory, f"{bind_a.directory.name} / {bind_b.directory.name}")
        check("各建了一次工作区", len(FakeClient.created) == 2, f"{len(FakeClient.created)} 次")

        print("\n2) 重复 bind 复用，不重复建")
        with patched_gateway():
            again = isolation.bind(conv_a)
        check("工作区保持不变", again.workspace_id == bind_a.workspace_id, again.workspace_id)
        check("没有新增 create 调用", len(FakeClient.created) == 2, f"{len(FakeClient.created)} 次")

        print("\n3) 目录隔离与路径安全")
        root = Path(settings.AI_GATEWAY_WORKSPACE_ROOT).resolve()
        for binding in (bind_a, bind_b):
            directory = binding.directory
            check(
                f"目录位于根目录内且名字合法（{directory.name}）",
                directory is not None and directory.is_relative_to(root) and workspaces.is_dir_name(directory.name),
                str(directory),
            )
        check("目录已落盘", bind_a.directory.is_dir() and bind_b.directory.is_dir())

        print("\n3.5) 目录键与路径安全")
        key_a = workspaces.conversation_dir_name(conv_a.id)
        check("同一会话目录键稳定", key_a == workspaces.conversation_dir_name(conv_a.id), key_a)
        check("目录键不含会话 ID 原文", conv_a.id not in key_a)
        check("目录名是 12 位十六进制", workspaces.is_dir_name(key_a), key_a)
        for bad in ["..", "../etc", "s-ZZZZZZZZZZZZ", "/abs", "C:////Windows", "abc", "u-123"]:
            try:
                workspaces.safe_join(root, bad)
                check(f"safe_join 拒绝 {bad!r}", False)
            except ValueError:
                check(f"safe_join 拒绝 {bad!r}", True)

        print("\n4) 状态判定")
        described = isolation.describe(conv_a)
        check("describe 报告 isolated", described.mode == isolation.MODE_ISOLATED, described.mode)
        shared_conv = services.create_conversation(admin, "共享态校验")
        created.append(shared_conv.id)
        AiConversation.objects.filter(id=shared_conv.id).update(workspace_id="ws-fallback")
        shared_conv.refresh_from_db()
        shared_desc = isolation.describe(shared_conv)
        check("兜底工作区判定为 shared", shared_desc.mode == isolation.MODE_SHARED, shared_desc.detail)

        print("\n5) 建工作区失败时降级并记录原因")
        cache.delete("ai:isolation:last_error")
        conv_fail = services.create_conversation(admin, "降级校验")
        created.append(conv_fail.id)
        FakeClient.fail = True
        try:
            with patched_gateway():
                failed = isolation.bind(conv_fail)
            check("mode 降级为 shared", failed.mode == isolation.MODE_SHARED)
            check("detail 写明原因", "网关建工作区失败" in failed.detail, failed.detail)
            check("capability 记录 lastError", bool(isolation.capability().get("lastError")))
            check("capability.supported 变为 False", isolation.capability()["supported"] is False)
        finally:
            FakeClient.fail = False

        print("\n5.5) 严格模式：建不出工作区时拒绝而不是共用")
        conv_strict = services.create_conversation(admin, "严格模式校验")
        created.append(conv_strict.id)
        FakeClient.fail = True
        try:
            with patched_gateway():
                raised = None
                try:
                    isolation.bind(conv_strict, strict=True)
                except isolation.IsolationError as exc:
                    raised = str(exc)
                # 同样在"网关建不出来"的前提下，显式关闭严格模式应能降级而不是抛错
                degraded = isolation.bind(conv_strict, strict=False)
            check("strict=True 抛 IsolationError", bool(raised), (raised or "")[:60])
            check("错误里带原因", "网关建工作区失败" in (raised or ""), (raised or "")[:60])
            check("strict=False 降级为 shared", degraded.mode == isolation.MODE_SHARED, degraded.mode)
        finally:
            FakeClient.fail = False

        print("\n6) 释放：独立工作区删、兜底不删")
        FakeClient.deleted = []
        with patched_gateway():
            isolation.release(conv_a)
            isolation.release(shared_conv)
        check("独立的被删除", FakeClient.deleted == [bind_a.workspace_id], str(FakeClient.deleted))

        print("\n7) 回收无主目录")
        orphan = TMP_ROOT / workspaces.conversation_dir_name("f" * 32)
        orphan.mkdir(parents=True, exist_ok=True)
        ids = set(AiConversation.objects.values_list("id", flat=True))
        orphans = isolation.orphan_directories(ids)
        names = {item.name for item in orphans}
        check("识别出无主目录", orphan.name in names, str(sorted(names)))
        check("有会话引用的目录不算无主", bind_b.directory.name not in names)
        print("\n8) 并发 bind 同一会话：只建一次工作区")
        from concurrent.futures import ThreadPoolExecutor

        conv_race = services.create_conversation(admin, "并发校验")
        created.append(conv_race.id)
        FakeClient.created = []

        def worker(_):
            from django.db import close_old_connections

            close_old_connections()
            try:
                row = AiConversation.objects.get(id=conv_race.id)
                return isolation.bind(row).workspace_id
            finally:
                close_old_connections()

        with patched_gateway():
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(worker, i) for i in range(2)]
                results = [future.result(timeout=90) for future in futures]
        check("两个线程拿到同一个工作区", len(set(results)) == 1, str(results))
        check("只建了一次工作区", len(FakeClient.created) == 1, f"{len(FakeClient.created)} 次")

    finally:
        AiConversation.objects.filter(id__in=created).delete()
        cache.delete("ai:isolation:last_error")
        shutil.rmtree(TMP_ROOT, ignore_errors=True)

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
