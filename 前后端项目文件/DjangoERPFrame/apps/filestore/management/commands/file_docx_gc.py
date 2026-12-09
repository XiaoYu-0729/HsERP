"""清理 `.doc → .docx` 转换留下的临时文件。

转换产物本来有 TTL，请求时会顺手清理；这个命令是**兜底**：

* 长时间没人访问的实例（清理只在下一次访问时触发）；
* 进程被 kill 时残留的锁文件与 `work/` 目录。

    python manage.py file_docx_gc              # 只报告，不动文件
    python manage.py file_docx_gc --apply      # 真删
    python manage.py file_docx_gc --apply --ttl 60
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.filestore import docxconv


class Command(BaseCommand):
    help = "清理过期的临时 docx 缓存与残留的工作目录"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="真的删除（默认只统计）")
        parser.add_argument("--ttl", type=int, default=None, help="缓存存活秒数（默认取 FILE_DOCX_CACHE_TTL）")

    def handle(self, *args, **options):
        report = docxconv.sweep(ttl=options["ttl"], apply=options["apply"])
        action = "已删除" if report["apply"] else "可删除"
        freed = report["freedBytes"] / 1024
        self.stdout.write(
            f"缓存目录：{docxconv.cache_root()}\n"
            f"{action} {report['removed']} 项（{freed:.1f} KB），保留 {report['kept']} 项在 {report['ttl']} 秒 TTL 内"
        )
        if not report["apply"] and report["removed"]:
            self.stdout.write(self.style.WARNING("这是预演；加 --apply 才会真正删除"))
