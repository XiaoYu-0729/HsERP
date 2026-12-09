"""IPv4 → MAC 解析（登录日志展示「物理网卡地址」用）。

**为什么需要单独一层**：HTTP 请求里没有物理地址，服务端只能反查系统表：

* **本机地址**（如客户端与服务同机、或经本机回环/内网 IP 访问）→ 从网卡配置里取该 IP 对应的 MAC；
* **同网段内网地址** → 从 ARP / 邻居表（``arp -a`` / ``ip neigh``）取；
* **回环 / 跨网段 / 未通信过的地址** → 查不到，返回空串，由前端按既有空值规则显示「—」。

几条工程约束：

1. **只认 IPv4**：需求只针对 IPv4；IPv6 邻居表格式差异大，一律返回空串；
2. **整表解析 + 缓存**：ARP 表一次命令就能拿到全部条目，按 IP 逐条起进程（10~50 行 × 20ms）会把
   列表接口拖成慢接口；这里一次读表缓存 60 秒，逐行只做字典查询；
3. **绝不抛异常**：日志展示是「有就锦上添花」，解析失败只是空串，不能影响登录/查询；
4. **只传校验过的 IP 给子进程且不拼 shell**：避免命令注入（``ipaddress`` 先做严格校验）。
"""
from __future__ import annotations

import ipaddress
import locale
import logging
import platform
import re
import subprocess

from django.core.cache import cache

logger = logging.getLogger(__name__)

CACHE_KEY = "sys:neighbor:table"
CACHE_TTL = 60  # 秒：ARP 表变化不频繁，1 分钟内复用足够
CMD_TIMEOUT = 2  # 秒：表读不出来就降级，不能卡住接口

# 常见 MAC 写法：aa-bb-cc-dd-ee-ff / aa:bb:cc:dd:ee:ff / aabb.ccdd.eeff
_MAC_COLON_RE = re.compile(r"\b([0-9a-f]{2}(?:[:-][0-9a-f]{2}){5})\b", re.IGNORECASE)
_IPV4_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")
# ipconfig 里「物理地址」「Physical Address」两类标签
_MAC_LABEL_RE = re.compile(r"(物理地址|Physical Address)", re.IGNORECASE)
_IPV4_LABEL_RE = re.compile(r"(IPv4 地址|IPv4 Address)", re.IGNORECASE)


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _run(command: list[str]) -> str:
    """执行系统命令并返回文本；任何异常都返回空串。

    中文 Windows 的 ``arp`` / ``ipconfig`` 输出是 GBK(cp936)，直接按 UTF-8 解会乱码甚至报错，
    所以按系统首选编码解码、失败再退回 ``replace``（我们要匹配的 IP/MAC 都是 ASCII，乱码不影响）。
    """
    try:
        completed = subprocess.run(  # noqa: S603 - 参数是固定命令 + 校验过的 IP，不经 shell
            command,
            capture_output=True,
            timeout=CMD_TIMEOUT,
            check=False,
        )
    except Exception:  # noqa: BLE001 - 命令不存在 / 超时 / 权限不足，统一降级
        return ""
    raw = completed.stdout or b""
    if not raw:
        return ""
    for encoding in (locale.getpreferredencoding(False), "cp936", "utf-8"):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def normalize_mac(value: str) -> str:
    """统一成 ``AA:BB:CC:DD:EE:FF``；无效（全 0 / 广播 / 组播 / 格式不对）返回空串。"""
    text = (value or "").strip().replace("-", ":").upper()
    if not _MAC_COLON_RE.fullmatch(text):
        return ""
    octets = [int(part, 16) for part in text.split(":")]
    if all(o == 0 for o in octets) or all(o == 0xFF for o in octets):
        return ""
    # 第一个字节最低位为 1 表示组播地址（如 01:00:5E-xx），不是单块网卡
    if octets[0] & 0x01:
        return ""
    return text


def is_ipv4(value: str) -> bool:
    try:
        ipaddress.IPv4Address((value or "").strip())
        return True
    except ipaddress.AddressValueError:
        return False


def _usable_ip(value: str) -> str:
    """回环 / 未指定 / 组播 / 保留地址不参与解析，返回空串。"""
    try:
        ip = ipaddress.IPv4Address((value or "").strip())
    except ipaddress.AddressValueError:
        return ""
    if ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_reserved:
        return ""
    return str(ip)


# ---------------------------------------------------------------------------
# 读表
# ---------------------------------------------------------------------------
def _read_arp_table() -> dict[str, str]:
    """ARP / 邻居表：``ip -> mac``。"""
    system = platform.system().lower()
    if system == "windows":
        text = _run(["arp", "-a"])
    elif system == "darwin":
        text = _run(["arp", "-an"])
    else:
        text = _run(["ip", "neigh", "show"])

    table: dict[str, str] = {}
    for line in (text or "").splitlines():
        ip_match = _IPV4_RE.search(line)
        mac_match = _MAC_COLON_RE.search(line)
        if not ip_match or not mac_match:
            continue
        ip = _usable_ip(ip_match.group(1))
        mac = normalize_mac(mac_match.group(1))
        if ip and mac:
            table[ip] = mac
    return table


def _read_interface_table() -> dict[str, str]:
    """本机网卡表：``本机IP -> 该网卡MAC``。

    只处理 Windows / Linux / macOS 三种常见开发与部署环境；其它系统直接返回空表，
    ARP 表那一层仍然可用。
    """
    system = platform.system().lower()
    if system == "windows":
        return _parse_windows_ipconfig(_run(["ipconfig", "/all"]))
    if system == "darwin":
        return _parse_macos_ifconfig(_run(["ifconfig"]))
    return _parse_linux_addr(_run(["ip", "-o", "addr", "show"]))


def _parse_windows_ipconfig(text: str) -> dict[str, str]:
    """``ipconfig /all`` 按网卡分块解析：块内取第一个 IPv4 与第一个物理地址配对。

    注意中文 Windows 用「物理地址」「IPv4 地址」，英文系统是 ``Physical Address`` /
    ``IPv4 Address``，两种标签都要匹配（见上面的 *_LABEL_RE）。
    """
    table: dict[str, str] = {}
    current_ip, current_mac = "", ""
    for line in (text or "").splitlines():
        if _IPV4_LABEL_RE.search(line):
            ip_match = _IPV4_RE.search(line)
            if ip_match:
                current_ip = ip_match.group(1)
        elif _MAC_LABEL_RE.search(line):
            mac_match = _MAC_COLON_RE.search(line)
            if mac_match:
                current_mac = mac_match.group(1)
        elif not line.strip() and current_ip and current_mac:
            ip, mac = _usable_ip(current_ip), normalize_mac(current_mac)
            if ip and mac:
                table[ip] = mac
            current_ip, current_mac = "", ""
    # 最后一块可能没有空行结尾
    ip, mac = _usable_ip(current_ip), normalize_mac(current_mac)
    if ip and mac:
        table[ip] = mac
    return table


def _parse_linux_addr(text: str) -> dict[str, str]:
    """``ip -o addr``：一行一个地址，MAC 在 ``link/ether`` 后面。"""
    table: dict[str, str] = {}
    for line in (text or "").splitlines():
        ip_match = re.search(r"\binet (\d+\.\d+\.\d+\.\d+)", line)
        mac_match = re.search(r"link/ether ([0-9a-f:]{17})", line, re.IGNORECASE)
        if not ip_match or not mac_match:
            continue
        ip, mac = _usable_ip(ip_match.group(1)), normalize_mac(mac_match.group(1))
        if ip and mac:
            table[ip] = mac
    return table


def _parse_macos_ifconfig(text: str) -> dict[str, str]:
    """``ifconfig``：``ether`` 与 ``inet`` 同属一个网卡块，块内配对。"""
    table: dict[str, str] = {}
    current_mac = ""
    for line in (text or "").splitlines():
        if line and not line[0].isspace():
            current_mac = ""
            continue
        mac_match = re.search(r"\bether ([0-9a-f:]{17})", line, re.IGNORECASE)
        if mac_match:
            current_mac = mac_match.group(1)
            continue
        ip_match = re.search(r"\binet (\d+\.\d+\.\d+\.\d+)", line)
        if ip_match and current_mac:
            ip, mac = _usable_ip(ip_match.group(1)), normalize_mac(current_mac)
            if ip and mac:
                table[ip] = mac
    return table


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------
def neighbor_table(force: bool = False) -> dict[str, str]:
    """``ip -> mac`` 合并表（本机网卡表 + ARP 邻居表），带 60 秒缓存。"""
    if not force:
        cached = cache.get(CACHE_KEY)
        if isinstance(cached, dict):
            return cached
    try:
        table = {**_read_arp_table(), **_read_interface_table()}
    except Exception:  # noqa: BLE001 - 兜底：解析层任何意外都只降级为空表
        logger.exception("读取 MAC 邻居表失败")
        table = {}
    try:
        cache.set(CACHE_KEY, table, CACHE_TTL)
    except Exception:  # noqa: BLE001 - 缓存不可用不影响本次返回
        pass
    return table


def resolve(value: str, table: dict[str, str] | None = None) -> str:
    """单个 IPv4 → MAC；查不到返回空串（调用方按「—」展示）。"""
    ip = _usable_ip(value)
    if not ip:
        return ""
    return (table if table is not None else neighbor_table()).get(ip, "")


def resolve_many(values) -> dict[str, str]:
    """批量解析：一次读表，逐行只做字典查询（列表接口用）。"""
    table = neighbor_table()
    return {value: resolve(value, table) for value in values if value}
