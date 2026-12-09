"""企业编号 → 企业名称的轻量映射（带进程内缓存）。

**为什么需要它**

前端侧边栏顶部要显示「当前企业名称」，而用户对象里只有 ``enterprise_id``（企业编号）。
如果每渲染一次就去查一次库，用户列表这种一次几十行的接口会变成 N+1；
企业表数据量很小、变更极低频，适合整体读进缓存后按字典取。

**口径**

* 缓存整表映射（``code → name``），60 秒过期；
* 建档 / 改名 / 删除时由 ``apps.enterprises.services`` 主动失效，避免「改了名但页面还是旧名」；
* 查不到编号（未绑企业 / 企业已删）返回空串，调用方自己决定展示什么，不要抛错。
"""
from __future__ import annotations

import logging

from django.core.cache import cache

logger = logging.getLogger(__name__)

CACHE_KEY = "sys:enterprise:names"
CACHE_SECONDS = 60


def name_map() -> dict[str, str]:
    """整表 ``企业编号 → 名称`` 映射（缓存 60 秒）。"""
    cached = cache.get(CACHE_KEY)
    if cached is not None:
        return cached

    from apps.enterprises.models import Enterprise

    try:
        rows = Enterprise.objects.values_list("code", "name")
        data = {str(code): (name or "") for code, name in rows}
    except Exception:  # noqa: BLE001 - 取名字失败不能影响登录/列表等主流程
        logger.exception("读取企业名称映射失败，本次按空名处理")
        return {}

    cache.set(CACHE_KEY, data, CACHE_SECONDS)
    return data


def name_of(code: str) -> str:
    """按企业编号取名称；没有该编号返回空串。"""
    code = (code or "").strip()
    if not code:
        return ""
    return name_map().get(code, "") or ""


def invalidate() -> None:
    """企业档案变更后调用：让下一次读取重新查库。"""
    try:
        cache.delete(CACHE_KEY)
    except Exception:  # noqa: BLE001 - 缓存不可用不影响业务
        logger.exception("清理企业名称缓存失败")
