"""会话工作区目录：命名与路径校验。

## 命名

目录名 = **会话 ID 的前 12 位**（会话主键是 32 位十六进制 UUID）：

* 确定性：不占数据库字段，重启后能重新算出同一个目录；
* 天然安全：只有 `[0-9a-f]`，不可能出现 `..`、`/`、`\\`、`:`、NUL；
* 不含任何"会话标识"语义——目录只是工作区的物理路径，
  **不会出现在提示词里，也不会出现在回答里**（早先的 `s-<hash>` 标识已移除）。

## 越权边界

目录由服务端按会话行推导，不接受前端传入的路径；`safe_join()` 再做一次
「必须严格落在根目录内」的校验（fail-closed）。

## 兼容

早期版本的目录名带 `s-` 前缀（`s-<12hex>`）。白名单仍然接受这种形式，
只用于识别和回收旧目录，不再新建。
"""
from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings

#: 目录名取会话 ID 的前几位
CONVERSATION_DIR_HEX = 12
#: 会话主键格式（32 位十六进制）
_CONVERSATION_ID = re.compile(r"^[0-9a-f]{32}$")
#: 新目录名：纯 12 位十六进制
_DIR_NAME = re.compile(rf"^[0-9a-f]{{{CONVERSATION_DIR_HEX}}}$")
#: 旧目录名：`s-` + 12 位十六进制（仅用于识别与回收）
_LEGACY_DIR_NAME = re.compile(rf"^s-[0-9a-f]{{{CONVERSATION_DIR_HEX}}}$")


def root_directory() -> Path:
    """工作区根目录（`AI_GATEWAY_WORKSPACE_ROOT`）。"""
    return Path((getattr(settings, "AI_GATEWAY_WORKSPACE_ROOT", "") or "").strip() or ".")


def conversation_dir_name(conversation_id: str) -> str:
    """会话 ID → 目录名（会话 ID 前 12 位，确定性）。"""
    conversation_id = (conversation_id or "").strip()
    if not _CONVERSATION_ID.match(conversation_id):
        raise ValueError(f"非法会话 ID：{conversation_id!r}")
    return conversation_id[:CONVERSATION_DIR_HEX]


def is_dir_name(name: str) -> bool:
    """是否是合法的会话目录名（新命名或旧命名）。"""
    name = name or ""
    return bool(_DIR_NAME.match(name) or _LEGACY_DIR_NAME.match(name))


def safe_join(root: Path, *names: str) -> Path:
    """在 `root` 下拼目录，并做两道校验（白名单 + 归一化后不得越出根目录）。"""
    resolved_root = Path(root).expanduser().resolve()
    for name in names:
        if not is_dir_name(name):
            raise ValueError(f"非法目录名：{name!r}")
    resolved = resolved_root.joinpath(*names).resolve()
    if resolved == resolved_root or not resolved.is_relative_to(resolved_root):
        raise ValueError("目录越界（不在工作区根目录内）")
    return resolved
