"""给 dsh-api-gateway 打一个兼容补丁：让新版 DSH 上能创建新会话/新工作区。

## 背景

DSH 桌面端升到 `0.2.1-rc.5` 后，网关插件（23.0.3，已是最新版）在创建 session 时调用
`agents.roots()`，而新版 `agents` 服务没有这个方法，于是：

* `POST /api/dsh/workspaces` → `400 workspace ... agents.roots is not a function`
* `POST /api/dsh/task`（新用户/新工作区）→ `500 agents.roots is not a function`

插件里只有一处用到它（`host.js::donorModel`），作用只是"从已有 agent 借一个默认模型配置"。
所以改成**逐层降级**即可：`agents.roots()` → `agents.list()` → 用 Harness 默认模型。

不改 DSH 本体，只改网关插件（`~/.dsh/profiles/desktop/node_modules/dsh-api-gateway/host.js`）。

## 用法

    python scripts/patch_dsh_gateway.py --check     # 只看现状（默认）
    python scripts/patch_dsh_gateway.py --apply     # 打补丁（自动备份）
    python scripts/patch_dsh_gateway.py --revert    # 从备份还原

**打完补丁必须重启 DeepSeek Harness 桌面端**才会生效（插件代码在主进程内存里）。
npm 升级插件会覆盖此补丁，重跑 `--apply` 即可。
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

DEFAULT_TARGET = Path.home() / ".dsh" / "profiles" / "desktop" / "node_modules" / "dsh-api-gateway" / "host.js"

MARKER = "[erp-patch]"

OLD = """  const roots = agents.roots()
  const donor = roots.length > 0 ? roots[0] : (agents.list().length > 0 ? agents.list()[0] : undefined)"""

NEW = f"""  // {MARKER} DSH 0.2.1-rc.5 的 agents 服务没有 roots()（新版换了 API），
  // 这里逐层降级：roots() → list() → 用 Harness 默认模型，避免新会话直接 500
  const roots = typeof agents.roots === 'function' ? agents.roots() : []
  const list = typeof agents.list === 'function' ? agents.list() : []
  const donor = roots.length > 0 ? roots[0] : (list.length > 0 ? list[0] : undefined)"""


def status(text: str) -> None:
    print(text)


def main() -> int:
    parser = argparse.ArgumentParser(description="给 dsh-api-gateway 打 agents.roots 兼容补丁")
    parser.add_argument("--target", default=str(DEFAULT_TARGET), help="host.js 路径")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help="应用补丁")
    group.add_argument("--revert", action="store_true", help="还原到最近一次备份")
    group.add_argument("--check", action="store_true", help="只检查（默认行为）")
    args = parser.parse_args()

    target = Path(args.target)
    if not target.is_file():
        status(f"[失败] 找不到 {target}")
        return 2

    text = target.read_text(encoding="utf-8")
    patched = MARKER in text

    if args.revert:
        backups = sorted(target.parent.glob("host.js.bak.*"))
        if not backups:
            status("[失败] 没有可用备份")
            return 2
        latest = backups[-1]
        shutil.copyfile(latest, target)
        status(f"[完成] 已从 {latest.name} 还原；请重启 DeepSeek Harness 生效")
        return 0

    if not args.apply:
        status(f"目标文件：{target}")
        status(f"当前状态：{'已打补丁' if patched else '未打补丁'}")
        if patched:
            status("无需处理（如需回退：--revert）")
            return 0
        if OLD not in text:
            status("[警告] 没找到预期代码（插件版本可能已变化），请人工确认 donorModel 实现")
            return 1
        status("可以应用：--apply（会自动备份 host.js.bak.<时间戳>）")
        return 0

    if patched:
        status("[跳过] 已经打过补丁")
        return 0
    if OLD not in text:
        status("[失败] 没找到预期代码，未做任何修改")
        return 1

    backup = target.with_suffix(f".js.bak.{time.strftime('%Y%m%d-%H%M%S')}")
    shutil.copyfile(target, backup)
    target.write_text(text.replace(OLD, NEW, 1), encoding="utf-8")
    status(f"[完成] 已打补丁，备份：{backup.name}")
    status("⚠ 需要重启 DeepSeek Harness 桌面端才会生效")
    return 0


if __name__ == "__main__":
    sys.exit(main())
