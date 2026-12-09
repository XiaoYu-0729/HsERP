"""DeepSeek Harness 网关的固定端点与可用性检查。

网关地址统一为 ``http://127.0.0.1:9000``。这里不读取进程列表、不扫描监听端口，
也不根据其他服务的状态推导地址；DSH 是否可用只通过固定地址的 ``/_gw`` 判断。
"""
from __future__ import annotations

import json
import urllib.request

#: 网关业务前缀（插件自己挂载，固定）
API_PREFIX = "/api/dsh"
#: ohdsh-api-facade 的路由前缀
FACADE_PREFIX = "/api-gw/v1"
#: DSH webServer 固定端口
GATEWAY_PORT = 9000
#: DSH webServer 固定地址
FIXED_BASE_URL = f"http://127.0.0.1:{GATEWAY_PORT}"
#: 单次可用性检查超时（秒）
PROBE_TIMEOUT = 0.8


def configured_base_url() -> str:
    """返回固定网关地址；保留函数名以兼容现有调用方。"""
    return FIXED_BASE_URL


def probe(timeout: float = PROBE_TIMEOUT) -> bool:
    """仅检查 9000 上的服务是否为 dsh-api-gateway。"""
    request = urllib.request.Request(f"{FIXED_BASE_URL}{API_PREFIX}/_gw", method="GET")
    request.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8", errors="ignore") or "{}")
    except Exception:  # noqa: BLE001 - 不可用由页面正常展示，不向调用方抛探测异常
        return False
    return str(data.get("name") or "") == "dsh-api-gateway"


def ensure() -> str:
    """返回固定网关地址，不执行端口发现或可用性探测。"""
    return FIXED_BASE_URL


def current() -> str:
    """返回固定网关地址；保留函数名以兼容现有调用方。"""
    return FIXED_BASE_URL


def current_state() -> dict:
    """给接口暴露的只读快照（不含任何凭证）。"""
    return {
        "baseUrl": FIXED_BASE_URL,
        "source": "fixed",
        "detail": f"固定端口 {GATEWAY_PORT}",
    }
