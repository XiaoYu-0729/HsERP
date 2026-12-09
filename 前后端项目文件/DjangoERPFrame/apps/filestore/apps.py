"""文件管理应用：启动时确保存储根目录存在。"""
from __future__ import annotations

import logging

from django.apps import AppConfig

logger = logging.getLogger(__name__)


class FilestoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.filestore"
    verbose_name = "文件管理"

    def ready(self) -> None:
        """启动自检：`D:/HsERP_FIle` 与 `EnterpriseFolder` 不存在就建出来。

        放在 ready 里而不是首次请求时才建：目录缺失属于部署问题，
        启动日志里直接报出来比等用户点开页面才发现要好。
        失败只记日志、不阻断启动（例如盘符不存在时仍允许其他功能可用）。
        """
        from apps.filestore import directories

        try:
            report = directories.ensure_storage()
        except OSError as exc:
            logger.error("文件存储目录初始化失败（%s）：%s", directories.root(), exc)
            return

        if report["created"]:
            logger.info("文件存储目录已创建：%s", "、".join(report["created"]))
        else:
            logger.info("文件存储目录就绪：%s", report["enterprise"])
