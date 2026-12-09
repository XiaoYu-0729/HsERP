"""一次性清理：T_FILE_SCOPE 只保留「个人文件」，删掉其余记录与对应目录。

范围（仅 HsERP-001 的这三条）：
    admin / hr / report —— 行 + 磁盘目录（<企业根>/<32位UUID>）
不动：
    personal 行与其目录、T_FILE_PERSONAL 锚点、企业根与 .enterprise、任何菜单/顶栏项

执行前把要删的行导出成 JSON 备份；删除在事务里，磁盘删除放到提交之后。
"""

import json
import shutil
from datetime import datetime
from pathlib import Path

from django.db import connection, transaction

from apps.filestore import directories
from apps.filestore.models import FileScope, PersonalFileRoot

KEEP_KEY = "/files/personal"
BACKUP = Path(r"D:\HsERP_FIle") / f"_scope_cleanup_backup_{datetime.now():%Y%m%d_%H%M%S}"


def home_of(code: str) -> Path | None:
    parent = directories.enterprise_parent()
    for entry in parent.glob("ent-*"):
        marker = entry / directories.META_FILENAME
        if not marker.is_file():
            continue
        try:
            if json.loads(marker.read_text(encoding="utf-8")).get("code") == code:
                return entry
        except Exception:  # noqa: BLE001
            continue
    return None


def main() -> None:
    rows = list(FileScope.objects.all().order_by("enterprise_id", "path"))
    keep = [r for r in rows if r.path == KEEP_KEY]
    targets = [r for r in rows if r.path != KEEP_KEY]
    print("BEFORE", [(r.enterprise_id, r.path) for r in rows])
    if not targets:
        print("没有需要清理的记录")
        return

    # 1) 备份待删行
    BACKUP.mkdir(parents=True, exist_ok=True)
    payload = [
        {"id": r.id, "enterprise_id": r.enterprise_id, "path": r.path,
         "kind": r.kind, "dir_name": r.dir_name, "title": r.title}
        for r in targets
    ]
    (BACKUP / "T_FILE_SCOPE.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("BACKUP", BACKUP)

    # 2) 记录待删目录
    doomed: list[Path] = []
    for r in targets:
        home = home_of(r.enterprise_id)
        if home is None:
            continue
        candidate = home / r.dir_name
        if candidate.is_dir() and candidate.parent == home and len(r.dir_name) == 32:
            doomed.append(candidate)

    # 3) 删记录（事务）
    ids = [r.id for r in targets]
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM T_FILE_SCOPE WHERE ID IN (" + ",".join(["%s"] * len(ids)) + ")",
                ids,
            )
    print("DELETED_ROWS", len(ids))

    # 4) 删目录（提交之后；只删 32 位 UUID 的直接子目录）
    removed = 0
    for path in doomed:
        try:
            shutil.rmtree(path)
            removed += 1
            print("DELETED_DIR", path)
        except OSError as exc:
            print("FAILED_DIR", path, exc)
    print("DELETED_DIRS", removed)

    # 5) 校验
    left = list(FileScope.objects.all().order_by("enterprise_id", "path"))
    print("AFTER", [(r.enterprise_id, r.path) for r in left])
    for r in keep:
        home = home_of(r.enterprise_id)
        exist = bool(home and (home / r.dir_name).is_dir())
        print("KEEP_CHECK", r.enterprise_id, r.path, r.dir_name, "dir_exists=", exist)
    print("PERSONAL_ANCHORS", PersonalFileRoot.objects.count())


main()
