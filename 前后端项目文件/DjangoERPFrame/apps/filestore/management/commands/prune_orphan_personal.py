"""``python manage.py prune_orphan_personal``

清理**孤儿个人文件**：``T_FILE_PERSONAL`` 里存在、但对应账号已经不在 ``T_ACCOUNT_USER`` 的记录
（以及它们在磁盘上的 ``u-<密文>`` 目录）。

这类数据来自历史版本「删号不清理个人文件」。新版删号已在 ``accounts.services.delete_user``
里自动清理，这个命令只用于**存量**；默认演练，确认后加 ``--apply``。

    python manage.py prune_orphan_personal            # 列出孤儿（含目录是否存在 / 文件数 / 体积）
    python manage.py prune_orphan_personal --apply    # 真删目录与记录
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import connection

from apps.accounts.models import User
from apps.filestore import scopes
from apps.filestore.models import PersonalFileRoot


def _dir_stats(path) -> tuple[int, int]:
    """(文件数, 字节数)；目录不存在返回 (0, 0)。"""
    if path is None or not path.is_dir():
        return 0, 0
    files = 0
    size = 0
    for item in path.rglob("*"):
        if item.is_file():
            files += 1
            try:
                size += item.stat().st_size
            except OSError:
                pass
    return files, size


class Command(BaseCommand):
    help = "清理「账号已删除但个人文件记录/目录还在」的孤儿数据（默认演练）"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="实际删除目录与记录（不加只演练）")

    def handle(self, *args, **options):
        apply = bool(options["apply"])
        prefix = "" if apply else "[dry-run] "

        user_ids = set(User.objects.values_list("id", flat=True))
        orphans = [row for row in PersonalFileRoot.objects.all() if row.user_id not in user_ids]

        if not orphans:
            self.stdout.write(self.style.SUCCESS("没有孤儿个人文件记录。"))
            return

        self.stdout.write(f"{prefix}共 {len(orphans)} 条孤儿锚点：")
        removed = kept = 0
        for row in orphans:
            path = scopes._resolve_bound_dir(row.enterprise_code, row.container, row.dir_name)
            files, size = _dir_stats(path)
            self.stdout.write(
                f"  {row.user_id[:8]}… 企业={row.enterprise_code} "
                f"目录={'存在' if path else '不存在'} 文件 {files} 个 / {size / 1024:.1f} KB"
            )
            if path:
                self.stdout.write(f"    {path}")
            if not apply:
                continue
            if path is not None and not scopes._delete_bound_dir(path):
                kept += 1
                self.stdout.write(self.style.WARNING(f"    目录删除失败（保留记录，便于下次重试）：{path}"))
                continue
            removed += 1

        if not apply:
            self.stdout.write(self.style.WARNING(
                "\n演练结束；确认后加 --apply 删除目录与 T_FILE_PERSONAL 记录。"
            ))
            return

        # 目录已经处理完，记录统一删（删目录失败的也删：账号早就不在了，留着只会反复报警）
        with connection.cursor() as cursor:
            cursor.execute(
                f"DELETE FROM T_FILE_PERSONAL WHERE USER_ID IN ({','.join(['%s'] * len(orphans))})",
                [row.user_id for row in orphans],
            )
            deleted_rows = cursor.rowcount
        self.stdout.write(self.style.SUCCESS(
            f"\n已删除目录 {removed} 个、保留 {kept} 个（需人工处理），"
            f"清理 T_FILE_PERSONAL 记录 {deleted_rows} 条。"
        ))
