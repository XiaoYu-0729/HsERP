"""企业文件目录：命名规则、启动自检与路径安全。

## 目录结构

```
D:/HsERP_FIle/                                  ← FILE_STORAGE_ROOT
└── EnterpriseFolder/                            ← 各企业目录的父级
    └── ent-3f9a…c1/                             ← 企业根目录（ID + 企业名的密文；页面上显示为「根目录」）
        ├── .enterprise                          ← 元数据：{"code": "...", "name": "..."}
        ├── 8f14e45fceea167a5a36dedd4bea2543/    ← 个人文件的容器（UUID，作用域目录）
        │   ├── u-9b2c…/                         ← 用户专属目录（用户 id + 用户名 的密文）
        │   └── u-4d7e…/
        ├── 07c1f2b1a3d94e5f8c6a2b7d1e9f0a3c/    ← 行政文件的管理根目录（UUID）
        └── c9a1e0d5f7b34a2c8e6b1d0f5a7c3e92/    ← 人事文件的管理根目录（UUID）
```

**为什么再套一层 UUID**：企业根目录按「ID + 企业名」命名，可读性换来了信息暴露
（同一台机器上的其他进程能猜到这是哪家企业）；里面再用随机 UUID 做各业务域的根，
即使有人拿到某个文件的完整路径，也无法从目录结构反推业务含义。映射关系存在
``T_FILE_SCOPE`` 里（见 ``models.FileScope`` 与 ``scopes.py``）。

## 目录名为什么是密文

`ent-` + `HMAC-SHA256(salt, "<企业编号>|<企业名>")[:32]`：

* **不暴露企业信息**：从目录名看不出是哪家企业（服务器被人看到目录也读不懂）；
* **字符集安全**：只有 `[0-9a-f-]`，不可能出现路径分隔符、空格、中文编码问题；
* **稳定**：同一企业每次算出来完全一样，不需要额外存字段。

## 企业改名了怎么办（关键）

如果只用 `code|name` 算哈希，企业一改名目录名就变，文件看起来"消失了"。
所以每个企业目录里写一份 `.enterprise` 元数据（记录 code 与 name），解析时**先按 code 找目录**：

1. 遍历 `EnterpriseFolder/ent-*`，读 `.enterprise`，`code` 命中 → 直接用这个目录（**目录名不随改名变化**）；
2. 找不到 → 用当前 `code|name` 生成新目录名并写入元数据。

这样"目录名 = ID+企业名的密文"与"改名后仍能找到老文件"两个目标同时成立。

## 安全边界

* 当前企业由**服务端**按登录用户的 `enterprise_id` 推导，前端只能传「相对子路径」；
* 每次拼接都过 `safe_join()`：逐段校验名字 + `resolve()` 后必须仍在本企业目录内（防 `..` 与符号链接越界）。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import uuid
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

#: 企业目录前缀
ENTERPRISE_PREFIX = "ent-"
#: 哈希截断长度
FINGERPRINT_LEN = 32
#: 元数据文件名（不参与列表展示）
META_FILENAME = ".enterprise"

#: 进程内缓存：企业编号 → 目录名（避免每次请求都遍历目录）
_dir_cache: dict[str, str] = {}


def root() -> Path:
    return Path(str(getattr(settings, "FILE_STORAGE_ROOT", "D:/HsERP_FIle")))


def enterprise_parent() -> Path:
    """`<root>/EnterpriseFolder`：所有企业目录的父级。"""
    name = str(getattr(settings, "FILE_STORAGE_ENTERPRISE_DIRNAME", "EnterpriseFolder"))
    return root() / name


def ensure_storage() -> dict:
    """确保根目录与企业父目录存在（幂等，启动时调用）。

    返回 `{"root": ..., "enterprise": ..., "created": [...]}`，便于启动日志与自检脚本复用。
    """
    created: list[str] = []
    for path in (root(), enterprise_parent()):
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            created.append(str(path))
    return {"root": str(root()), "enterprise": str(enterprise_parent()), "created": created}


def _salt() -> bytes:
    salt = str(getattr(settings, "FILE_STORAGE_SALT", "") or "").strip()
    if salt:
        return salt.encode("utf-8")
    # 没单独配就派生自 SECRET_KEY：不额外引入必须配置的项，但换 SECRET_KEY 会换目录名
    return hashlib.sha256(f"filestore:{settings.SECRET_KEY}".encode("utf-8")).digest()


def enterprise_fingerprint(enterprise_code: str, enterprise_name: str = "") -> str:
    """企业 → 目录名（`ent-<32hex>`），同一 (code, name) 恒定。"""
    code = (enterprise_code or "").strip()
    if not code:
        raise ValueError("企业编号为空，无法定位文件目录")
    raw = f"{code}|{(enterprise_name or '').strip()}".encode("utf-8")
    digest = hmac.new(_salt(), raw, hashlib.sha256).hexdigest()
    return f"{ENTERPRISE_PREFIX}{digest[:FINGERPRINT_LEN]}"


def _read_meta(directory: Path) -> dict:
    try:
        with open(directory / META_FILENAME, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_meta(directory: Path, code: str, name: str) -> None:
    payload = {"code": code, "name": name}
    try:
        with open(directory / META_FILENAME, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
    except OSError as exc:  # 元数据写失败不该阻断使用，只是改名后可能找不到目录
        logger.warning("写企业目录元数据失败（%s）：%s", directory, exc)


def enterprise_home(enterprise_code: str, enterprise_name: str = "", *, create: bool = True) -> Path:
    """取（必要时创建）当前企业的根目录。

    先按 `.enterprise` 里的 `code` 找已有目录 —— 这样企业改名后仍然指向原目录，
    目录名保持首次创建时的密文，不会因为改名而"丢文件"。
    """
    code = (enterprise_code or "").strip()
    if not code:
        raise ValueError("企业编号为空，无法定位文件目录")

    parent = enterprise_parent()

    cached = _dir_cache.get(code)
    if cached:
        candidate = parent / cached
        if candidate.is_dir():
            return candidate
        _dir_cache.pop(code, None)

    if parent.is_dir():
        for entry in sorted(parent.iterdir()):
            if not entry.is_dir() or not entry.name.startswith(ENTERPRISE_PREFIX):
                continue
            if _read_meta(entry).get("code") == code:
                _dir_cache[code] = entry.name
                return entry

    directory = parent / enterprise_fingerprint(code, enterprise_name)
    if create:
        if not parent.exists():
            ensure_storage()
        directory.mkdir(parents=True, exist_ok=True)
        _write_meta(directory, code, enterprise_name or "")
        _dir_cache[code] = directory.name
    return directory


def reset_cache() -> None:
    """清进程内缓存（改名、换 salt、测试场景用）。"""
    _dir_cache.clear()


# ---------------------------------------------------------------------------
# 作用域目录（企业根目录下的一次性 UUID 目录 / 用户专属目录）
# ---------------------------------------------------------------------------

#: 用户目录前缀
USER_PREFIX = "u-"


def uuid_dir_name() -> str:
    """作用域目录名：随机 UUID（32 位十六进制）。

    只生成一次并记到 ``T_FILE_SCOPE``，之后一直用同一个 —— 每次现算的话
    目录名每次都变，文件等于"每次都换地方"。
    """
    return uuid.uuid4().hex


def user_fingerprint(user_id: str, username: str) -> str:
    """用户专属目录名：`u-<HMAC(salt, "用户id|用户名")[:32]>`。

    和企业目录同一套 salt 与截断长度；用「id + 用户名」而不是只用 id，
    是为了同一份目录清单里不会出现两个 id 相同（理论上不会）但名字不同的情况，
    也避免用户名直接出现在磁盘路径上。
    """
    uid = (str(user_id) or "").strip()
    if not uid:
        raise ValueError("用户 id 为空，无法定位个人目录")
    raw = f"{uid}|{(username or '').strip()}".encode("utf-8")
    digest = hmac.new(_salt(), raw, hashlib.sha256).hexdigest()
    return f"{USER_PREFIX}{digest[:FINGERPRINT_LEN]}"


def ensure_dir(path: Path) -> Path:
    """建目录（含父级），返回同一个路径。"""
    path.mkdir(parents=True, exist_ok=True)
    return path


def relative_to_storage(path: Path) -> str:
    """把绝对路径转成相对存储根的展示路径（`EnterpriseFolder/ent-…/…`）。

    页面要显示「根目录路径」，但**不回磁盘盘符**：相对路径足够定位，
    也避免把服务器的绝对路径写到前端。
    """
    try:
        return path.resolve().relative_to(root().resolve()).as_posix()
    except (ValueError, OSError):
        return path.name


# ---------------------------------------------------------------------------
# 路径安全
# ---------------------------------------------------------------------------

#: 文件名里禁止的字符（Windows 受限字符 + 控制字符）
_ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
#: Windows 保留设备名（不分大小写，带扩展名也不行，如 `CON.txt` 同样非法）
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *[f"COM{i}" for i in range(1, 10)],
    *[f"LPT{i}" for i in range(1, 10)],
}
#: 单个名字长度上限（Windows 255，留余量给重名后缀）
MAX_NAME_LENGTH = 120


def clean_name(raw: str) -> str:
    """校验并返回合法的文件/文件夹名，非法直接抛 `ValueError`。

    这是唯一入口：上传、新建文件夹、以及前端传来的子路径每一段都要过它。
    """
    name = (raw or "").strip()
    if not name:
        raise ValueError("名称不能为空")
    if name in {".", ".."}:
        raise ValueError("名称不能是「.」或「..」")
    if _ILLEGAL_CHARS.search(name):
        raise ValueError('名称不能包含下列字符：< > : " / \\ | ? *')
    # Windows 会静默去掉结尾的空格与点，导致"看起来同名其实不同"，这里直接拒绝
    if name != name.rstrip(" ."):
        raise ValueError("名称不能以空格或点结尾")
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError(f"名称过长（最多 {MAX_NAME_LENGTH} 个字符）")
    stem = name.split(".", 1)[0].upper()
    if stem in _RESERVED_NAMES:
        raise ValueError(f"「{name}」是系统保留名，不能使用")
    return name


def split_relative(relative: str) -> list[str]:
    """把前端传来的相对路径拆成安全的名字段（`a/b/c` → ['a','b','c']）。"""
    text = (relative or "").replace("\\", "/").strip()
    parts = [part for part in text.split("/") if part not in {"", "."}]
    if any(part == ".." for part in parts):
        raise ValueError("路径不能包含「..」")
    return [clean_name(part) for part in parts]


def safe_join(base: Path, parts: list[str]) -> Path:
    """在 `base` 下逐级拼路径，并确认最终仍在 `base` 内（防越界 / 符号链接）。"""
    resolved_base = base.resolve()
    target = resolved_base
    for part in parts:
        target = target / part
    resolved = target.resolve()
    if resolved != resolved_base and not resolved.is_relative_to(resolved_base):
        raise ValueError("路径越界：目标不在当前企业目录内")
    return target
