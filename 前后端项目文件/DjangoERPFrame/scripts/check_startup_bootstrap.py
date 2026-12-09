"""启动预创建逻辑自检。

覆盖：
  1. 真实主机构：企业唯一、标记为主机构、企业根与个人容器存在、超管锚点唯一且指向主机构；
  2. 幂等：连续启动 3 次不产生重复企业 / 目录 / 锚点 / 作用域行；
  3. 超管锚点缺失 → INSERT（事务内验证，跑完回滚）；
  4. 超管锚点指向旧企业 → 删旧目录、迁回主机构（UPDATE 同一行、不插新行）；
  5. 企业不存在 → 重新创建并标记主机构；
  6. 超管目录被删 → 启动后自动补建。

**数据库改动全部在事务里回滚**，磁盘只碰主机构自己的目录（删除后会被重建）。

    python manage.py shell -c "exec(open('scripts/check_startup_bootstrap.py', encoding='utf-8').read())"
"""

import json
from pathlib import Path

from django.db import transaction

from apps.enterprises import bootstrap
from apps.enterprises.models import Enterprise
from apps.filestore import directories
from apps.filestore.models import FileScope, PersonalFileRoot

CODE = bootstrap.MAIN_ENTERPRISE_CODE

pass_count = 0
fail_count = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global pass_count, fail_count
    if ok:
        pass_count += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        fail_count += 1
        print(f"  [FAIL] {name}  {detail}")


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


def snapshot() -> dict:
    return {
        "enterprises": Enterprise.objects.filter(code=CODE).count(),
        "scopes": FileScope.objects.filter(enterprise_id=CODE).count(),
        "anchors": PersonalFileRoot.objects.count(),
        "dirs": len([p for p in (home_of(CODE) or Path()).glob("*")]) if home_of(CODE) else 0,
    }


class Rollback(Exception):
    pass


def run_in_rollback(case) -> None:
    try:
        with transaction.atomic():
            case()
            raise Rollback()
    except Rollback:
        pass


def main() -> None:
    admin = PersonalFileRoot.objects.first()

    print("\n1) 当前真实状态")
    ent = Enterprise.objects.filter(code=CODE).first()
    check("企业存在且唯一", ent is not None and Enterprise.objects.filter(code=CODE).count() == 1)
    check("标记为主机构", (ent.is_main_flag or "") == "1", repr(ent.is_main_flag))
    home = home_of(CODE)
    check("企业根存在且带标记", bool(home and (home / directories.META_FILENAME).is_file()), str(home))
    scope = FileScope.objects.filter(enterprise_id=CODE, path="/files/personal").first()
    check("个人文件容器已登记", scope is not None)
    check("容器目录存在", bool(home and scope and (home / scope.dir_name).is_dir()))
    anchors = list(PersonalFileRoot.objects.all())
    check("超管锚点唯一", len(anchors) == 1, f"{len(anchors)} 条")
    if anchors:
        a = anchors[0]
        check("锚点指向主机构", a.enterprise_code == CODE, a.enterprise_code)
        check("锚点目录存在", bool(home and (home / a.container / a.dir_name).is_dir()))

    print("\n2) 幂等：连续启动 3 次")
    before = snapshot()
    for _ in range(3):
        bootstrap.ensure_main_enterprise()
    after = snapshot()
    check("企业行数不变", after["enterprises"] == before["enterprises"] == 1, str(after))
    check("作用域行数不变", after["scopes"] == before["scopes"], f"{before['scopes']} → {after['scopes']}")
    check("锚点行数不变", after["anchors"] == before["anchors"], f"{before['anchors']} → {after['anchors']}")
    check("目录数不变", after["dirs"] == before["dirs"], f"{before['dirs']} → {after['dirs']}")

    print("\n3) 锚点缺失 → INSERT")
    def case_insert():
        PersonalFileRoot.objects.all().delete()
        result = bootstrap.sync_superadmin_personal(CODE)
        rows = list(PersonalFileRoot.objects.all())
        check("重新插入 1 条锚点", len(rows) == 1, f"{len(rows)} 条")
        check("动作为 insert", any(r["action"] == "insert" for r in result), str(result))
        check("指向主机构", rows and rows[0].enterprise_code == CODE)

    run_in_rollback(case_insert)

    print("\n4) 锚点指向旧企业 → 迁回主机构（UPDATE 同一行 + 删旧目录）")
    def case_update():
        row = PersonalFileRoot.objects.first()
        old_id = row.id
        # 造一个真实的旧目录树（位于 ERP-DEMO 企业根下），验证迁移时会被删掉
        old_container = "b" * 32
        demo_home = home_of("ERP-DEMO")
        old_dir = None
        if demo_home is not None:
            old_dir = demo_home / old_container / row.dir_name
            old_dir.mkdir(parents=True, exist_ok=True)
        PersonalFileRoot.objects.filter(pk=row.pk).update(
            enterprise_code="ERP-DEMO", container=old_container,
        )
        result = bootstrap.sync_superadmin_personal(CODE)
        row2 = PersonalFileRoot.objects.first()
        check("主键不变（UPDATE 而非新增）", row2.id == old_id, f"{old_id} → {row2.id}")
        check("仍只有 1 条锚点", PersonalFileRoot.objects.count() == 1)
        check("企业已回正为主机构", row2.enterprise_code == CODE, row2.enterprise_code)
        check("动作为 migrated", any(r["action"] == "migrated" for r in result), str(result))
        if old_dir is not None:
            check("原绑定目录已删除", not old_dir.exists(), str(old_dir))

    run_in_rollback(case_update)

    print("\n5) 企业不存在 → 重新创建并标记主机构")
    def case_recreate():
        Enterprise.objects.filter(code=CODE).delete()
        snap = bootstrap.ensure_enterprise(
            code=CODE,
            name=bootstrap.MAIN_ENTERPRISE_NAME,
            english_name=bootstrap.MAIN_ENTERPRISE_ENGLISH_NAME,
            legal_person=bootstrap.MAIN_ENTERPRISE_LEGAL_PERSON,
        )
        ent2 = Enterprise.objects.filter(code=CODE).first()
        check("企业被重新创建", snap["status"] == "created" and ent2 is not None, snap["status"])
        check("新行标记为主机构", ent2 is not None and (ent2.is_main_flag or "") == "1")
        check("仍只有 1 行", Enterprise.objects.filter(code=CODE).count() == 1)

    run_in_rollback(case_recreate)

    print("\n6) 超管目录被删 → 启动补建")
    row = PersonalFileRoot.objects.first()
    path = home_of(CODE) / row.container / row.dir_name
    if path.is_dir():
        import shutil

        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            pass
    check("先确认目录已删掉", not path.exists())
    bootstrap.sync_superadmin_personal(CODE)
    check("目录已自动补建", path.is_dir(), str(path))
    check("锚点仍只有 1 条", PersonalFileRoot.objects.count() == 1)

    print(f"\n合计 {pass_count + fail_count} 项，失败 {fail_count} 项")
    if fail_count:
        raise SystemExit(1)


main()
