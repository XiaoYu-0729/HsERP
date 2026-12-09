"""企业信息应用：启动时确保「主机构企业」存在（幂等）。"""
from __future__ import annotations

import logging

from django.apps import AppConfig

logger = logging.getLogger(__name__)


class EnterprisesConfig(AppConfig):
    name = "apps.enterprises"
    verbose_name = "企业信息"

    def ready(self) -> None:
        """启动自检：主机构企业（HsERP-001 / HsERP / HsERP / 筱雨）必须存在一份。

        放在 ready 里：服务一起来企业就在，管理员第一次进入不需要再手工建。
        `bootstrap.ensure_main_enterprise()` 内部已经吞掉所有异常（外部表可能还没建、
        数据库暂不可用等），**不会阻断启动**；重复启动只会命中「已存在」分支。

        想临时关掉：环境变量 `BOOTSTRAP_MAIN_ENTERPRISE=0`。
        """
        from apps.enterprises import bootstrap

        bootstrap.ensure_main_enterprise()
