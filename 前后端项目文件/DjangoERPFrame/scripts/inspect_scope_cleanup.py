"""只读盘点：T_FILE_SCOPE 里非 personal 的记录，及其关联的顶栏项/菜单/磁盘目录。"""

import json
from pathlib import Path

from apps.filestore import directories
from apps.filestore.models import FileScope
from apps.menus.models import Menu, TopBarItem

KEEP_KEY = "personal"

rows = list(FileScope.objects.all().order_by("enterprise_id", "path"))
print("SCOPE_ROWS", len(rows))
for s in rows:
    mark = "KEEP" if s.path == KEEP_KEY else "DEL "
    print(f"  {mark} {s.enterprise_id:<11} {s.path:<24} {s.kind:<10} {s.dir_name}  [{s.title}]")

targets = [s for s in rows if s.path != KEEP_KEY]
print("\n待删作用域：", [(s.enterprise_id, s.path) for s in targets])
tokens = {(s.enterprise_id, s.path) for s in targets}

print("\nTOPBAR_ITEMS (/files)")
for item in TopBarItem.objects.filter(path__startswith="/files"):
    scope = (item.path or "").split("scope=")[-1] if "scope=" in (item.path or "") else "personal"
    hit = (item.enterprise_id or "", scope) in tokens or scope in {t[1] for t in tokens}
    print(f"  {'DEL' if hit else 'KEEP'} id={item.id[:8]} sys={item.is_system} ent={item.enterprise_id!r} "
          f"title={item.title!r} path={item.path!r}")

print("\nMENUS (/files)")
for m in Menu.objects.filter(path__startswith="/files"):
    scope = (m.path or "").split("scope=")[-1] if "scope=" in (m.path or "") else "personal"
    hit = scope in {t[1] for t in tokens}
    print(f"  {'DEL' if hit else 'KEEP'} type={m.menu_type} ent={m.enterprise_id!r} name={m.name!r} path={m.path!r}")

print("\nDIRS")
for s in targets:
    parent = directories.enterprise_parent()
    home = None
    for entry in parent.glob("ent-*"):
        marker = entry / directories.META_FILENAME
        if not marker.is_file():
            continue
        try:
            if json.loads(marker.read_text(encoding="utf-8")).get("code") == s.enterprise_id:
                home = entry
                break
        except Exception:  # noqa: BLE001
            continue
    target = (home / s.dir_name) if home else None
    if target is None:
        print(f"  MISS {s.path}: 企业目录不存在")
        continue
    files = [p for p in target.rglob("*") if p.is_file()] if target.is_dir() else []
    print(f"  {'EXIST' if target.is_dir() else 'MISS '} {s.path:<24} {target}  文件数={len(files)}")
