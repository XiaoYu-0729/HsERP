"""回收会话工作区的「无主资源」：本地目录 + 网关侧遗留工作区。

会话被删除后，网关工作区已经由 `isolation.release()` 释放，但磁盘目录是故意保留的
（可能还有用户产物），这里做兜底回收。

用法：

    python manage.py ai_workspace_gc              # 预演：只列出，不动任何东西
    python manage.py ai_workspace_gc --apply      # 删除无主的**空**目录
    python manage.py ai_workspace_gc --apply --force   # 连非空目录一起删（会删用户产物，慎用）
    python manage.py ai_workspace_gc --gateway    # 顺带检查网关侧孤儿工作区（只列）
    python manage.py ai_workspace_gc --gateway --apply # 删除网关侧孤儿工作区

网关侧"孤儿"的判定很保守：只处理路径落在 `AI_GATEWAY_WORKSPACE_ROOT` 之下、
且不在「库中任何会话的 workspace_id」里、也不是兜底工作区的那些。
"""
from __future__ import annotations

import shutil

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.ai import isolation
from apps.ai.gateway import DshGatewayClient, GatewayError
from apps.ai.models import AiConversation


class Command(BaseCommand):
    help = "回收无主的会话工作区目录 / 网关工作区"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="真正删除（默认只预演）")
        parser.add_argument("--force", action="store_true", help="非空目录也删（会删用户产物）")
        parser.add_argument("--gateway", action="store_true", help="同时检查网关侧的孤儿工作区")
        parser.add_argument("--empty-conversations", action="store_true", help="同时清理没有消息的空会话")
        parser.add_argument("--older-than", type=int, default=60, help="空会话保留多少分钟（默认 60）")

    def handle(self, *args, **options):
        apply = bool(options["apply"])
        force = bool(options["force"])
        check_gateway = bool(options["gateway"])
        empty_conversations = bool(options["empty_conversations"])
        older_than = int(options["older_than"])
        root = (getattr(settings, "AI_GATEWAY_WORKSPACE_ROOT", "") or "").strip()

        conversation_ids = set(AiConversation.objects.values_list("id", flat=True))
        self.stdout.write(f"{'执行' if apply else '预演'}：库中会话 {len(conversation_ids)} 条，根目录 {root or '（未配置）'}")

        # ---------- 本地目录 ----------
        orphans = isolation.orphan_directories(conversation_ids)
        removed = kept = 0
        if not orphans:
            self.stdout.write("  本地目录：没有无主目录")
        for directory in orphans:
            files = list(directory.iterdir()) if directory.is_dir() else []
            empty = not files
            if not apply:
                self.stdout.write(f"  [待处理] {directory.name}（{'空' if empty else f'{len(files)} 项'}）")
                continue
            if not empty and not force:
                kept += 1
                self.stdout.write(f"  [跳过] {directory.name}：非空（{len(files)} 项），需要 --force")
                continue
            try:
                shutil.rmtree(directory)
                removed += 1
                self.stdout.write(f"  [已删除] {directory.name}")
            except OSError as exc:
                self.stdout.write(f"  [失败] {directory.name}：{exc}")

        # ---------- 空会话（点了「新建会话」但没提问）----------
        removed_conversations = 0
        if empty_conversations:
            from datetime import timedelta

            from django.utils import timezone

            cutoff = timezone.now() - timedelta(minutes=older_than)
            stale = AiConversation.objects.filter(message_count=0, created_at__lt=cutoff)
            count = stale.count()
            if not count:
                self.stdout.write(f"  空会话：没有超过 {older_than} 分钟的")
            elif not apply:
                self.stdout.write(f"  [待处理] 空会话 {count} 条（超过 {older_than} 分钟，无任何消息）")
            else:
                removed_conversations = count
                stale.delete()
                self.stdout.write(f"  [已删除] 空会话 {count} 条")

        # ---------- 网关侧孤儿工作区 ----------
        gateway_removed = 0
        if check_gateway:
            token = (getattr(settings, "AI_GATEWAY_ADMIN_TOKEN", "") or "").strip()
            if not token or not root:
                self.stdout.write("  网关：缺少 admin token 或根目录，跳过")
            else:
                used = set(AiConversation.objects.exclude(workspace_id="").values_list("workspace_id", flat=True))
                fallback = isolation.fallback_workspace_id()
                prefix = root.replace("\\", "/").rstrip("/").lower()
                try:
                    rows = DshGatewayClient().list_workspaces(token=token)
                except GatewayError as exc:
                    rows = []
                    self.stdout.write(f"  网关：读取工作区失败（{exc.message}）")
                for row in rows:
                    path = str(row.get("path") or "").replace("\\", "/").rstrip("/").lower()
                    workspace_id = str(row.get("id") or "")
                    if not path.startswith(prefix) or workspace_id in used or workspace_id == fallback:
                        continue
                    if not apply:
                        self.stdout.write(f"  [网关待处理] {workspace_id}（{row.get('name') or '-'}）")
                        continue
                    try:
                        DshGatewayClient().delete_workspace(workspace_id, token=token)
                        gateway_removed += 1
                        self.stdout.write(f"  [网关已删除] {workspace_id}")
                    except GatewayError as exc:
                        self.stdout.write(f"  [网关失败] {workspace_id}：{exc.message}")

        if apply:
            self.stdout.write(
                self.style.SUCCESS(
                    f"完成：删除目录 {removed} 个，保留非空 {kept} 个，删除网关工作区 {gateway_removed} 个，删除空会话 {removed_conversations} 条"
                )
            )
        else:
            self.stdout.write("（预演结束，加 --apply 才会真正删除）")
