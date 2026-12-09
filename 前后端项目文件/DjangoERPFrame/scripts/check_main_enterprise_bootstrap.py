"""主机构企业启动初始化（幂等）自检。

覆盖：
  1. 真实主机构（HsERP-001 / HsERP / HsERP / 筱雨）连跑两次 —— 库里始终 1 行、目录始终 1 个；
  2. 不存在的企业 —— 第一次创建、第二次跳过，且建好企业根目录；
  3. 企业根目录被删 —— 再跑会补回来，不会新建第二个目录；
  4. 同编号但资料不一致 —— 按「mismatch」处理，不新增、不覆盖；
  5. 关闭开关（BOOTSTRAP_MAIN_ENTERPRISE=0）—— 直接跳过；
  6. 已有其它主机构 —— ensure_main_enterprise 跳过创建 HsERP-001，
     超管个人目录独立迁到当前主机构下（事务回滚，磁盘目录跑完清理）。

**只操作自检用的临时企业（QA-BOOT / QA-MAIN）与真实的 HsERP-001（只读校验）**，
除第 6 段外均直接落库，跑完清理临时数据与目录。

    python manage.py shell -c "exec(open('scripts/check_main_enterprise_bootstrap.py', encoding='utf-8').read())"
"""

import json
import os
import shutil
from pathlib import Path

from django.db import connection, transaction
from django.utils import timezone

from apps.enterprises import bootstrap
from apps.enterprises.models import Enterprise
from apps.filestore import directories

QA_CODE = "QA-BOOT"
QA_NAME = "自检主机构企业"
QA_EN = "QA Boot"
QA_LEGAL = "自检法人"
QA_MAIN = "QA-MAIN"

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


def rm_tree(path: Path) -> None:
    """删目录；不存在就跳过（本机 shutil 补丁下 rmtree(ignore_errors=True) 会漏抛异常）。"""
    if not path.exists():
        return
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass


def dirs_of(code: str) -> list[Path]:
    """存储根下属于该企业的目录（按 `.enterprise` 里的 code 认）。"""
    parent = directories.enterprise_parent()
    hits = []
    if not parent.is_dir():
        return hits
    for entry in parent.iterdir():
        if not entry.is_dir():
            continue
        marker = entry / directories.META_FILENAME
        if not marker.is_file():
            continue
        try:
            if json.loads(marker.read_text(encoding="utf-8")).get("code") == code:
                hits.append(entry)
        except Exception:  # noqa: BLE001
            continue
    return hits


def cleanup_qa(*codes: str) -> None:
    codes = codes or (QA_CODE,)
    with connection.cursor() as cursor:
        for code in codes:
            # 连带清掉自检企业的文件作用域 / 个人锚点，避免留下孤儿行
            cursor.execute("DELETE FROM T_FILE_SCOPE WHERE ENTERPRISE_ID = %s", [code])
            cursor.execute("DELETE FROM T_FILE_PERSONAL WHERE ENTERPRISE_CODE = %s", [code])
            cursor.execute("DELETE FROM sys_companyinfo WHERE companyid = %s", [code])
    directories.reset_cache()
    for code in codes:
        for path in dirs_of(code):
            rm_tree(path)


def row_of(code: str):
    return Enterprise.objects.filter(code=code).first()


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
    print("\n0) 清理上一次自检残留")
    cleanup_qa()
    check("临时企业已清理", row_of(QA_CODE) is None and not dirs_of(QA_CODE))

    # ------------------------------------------------------------------ 1
    print("\n1) 真实主机构：重复启动不重复创建")
    first = bootstrap.ensure_main_enterprise()
    second = bootstrap.ensure_main_enterprise()
    check("第一次返回「已存在」", first and first["status"] == "exists", str(first and first["status"]))
    check("第二次仍返回「已存在」", second and second["status"] == "exists", str(second and second["status"]))
    rows = list(Enterprise.objects.filter(code=bootstrap.MAIN_ENTERPRISE_CODE))
    check("库里只有 1 行", len(rows) == 1, f"{len(rows)} 行")
    row = rows[0]
    check("四个字段与主机构口径一致",
          (row.name or "") == bootstrap.MAIN_ENTERPRISE_NAME
          and (row.english_name or "") == bootstrap.MAIN_ENTERPRISE_ENGLISH_NAME
          and (row.legal_person or "") == bootstrap.MAIN_ENTERPRISE_LEGAL_PERSON,
          f"{row.name!r}/{row.english_name!r}/{row.legal_person!r}")
    check("标记为主机构", (row.is_main_flag or "") == "1", repr(row.is_main_flag))
    check("企业目录只有 1 个", len(dirs_of(bootstrap.MAIN_ENTERPRISE_CODE)) == 1,
          str([p.name for p in dirs_of(bootstrap.MAIN_ENTERPRISE_CODE)]))

    # ------------------------------------------------------------------ 2
    print("\n2) 不存在的企业：首次创建、再次跳过")
    created = bootstrap.ensure_enterprise(
        code=QA_CODE, name=QA_NAME, english_name=QA_EN, legal_person=QA_LEGAL
    )
    check("首次返回「created」", created["status"] == "created", str(created))
    check("库里出现该企业", row_of(QA_CODE) is not None)
    check("标记为主机构", (row_of(QA_CODE).is_main_flag or "") == "1", repr(row_of(QA_CODE).is_main_flag))
    check("企业根目录已创建", len(dirs_of(QA_CODE)) == 1, str([p.name for p in dirs_of(QA_CODE)]))
    home = Path(created["dir"])
    check("返回的目录存在且带标记", home.is_dir() and (home / directories.META_FILENAME).is_file(), str(home))
    check("目录名是 ent-<32hex>", home.name.startswith("ent-") and len(home.name) == 36, home.name)

    again = bootstrap.ensure_enterprise(
        code=QA_CODE, name=QA_NAME, english_name=QA_EN, legal_person=QA_LEGAL
    )
    check("再次调用返回「exists」", again["status"] == "exists", str(again["status"]))
    check("仍只有 1 行", Enterprise.objects.filter(code=QA_CODE).count() == 1)
    check("仍只有 1 个目录", len(dirs_of(QA_CODE)) == 1, str([p.name for p in dirs_of(QA_CODE)]))

    # ------------------------------------------------------------------ 3
    print("\n3) 企业目录被删：再次启动会补回来")
    rm_tree(home)
    check("先确认目录已删掉", not home.exists())
    rebuilt = bootstrap.ensure_enterprise(
        code=QA_CODE, name=QA_NAME, english_name=QA_EN, legal_person=QA_LEGAL
    )
    check("目录已重建", Path(rebuilt["dir"]).is_dir(), rebuilt["dir"])
    check("重建后仍只有 1 个目录", len(dirs_of(QA_CODE)) == 1)

    # ------------------------------------------------------------------ 4
    print("\n4) 同编号但资料不一致：不新增、不覆盖")
    mismatch = bootstrap.ensure_enterprise(
        code=QA_CODE, name="另一个名字", english_name=QA_EN, legal_person=QA_LEGAL
    )
    check("返回「mismatch」", mismatch["status"] == "mismatch", str(mismatch["status"]))
    check("仍只有 1 行", Enterprise.objects.filter(code=QA_CODE).count() == 1)
    check("没有覆盖原资料", (row_of(QA_CODE).name or "") == QA_NAME, repr(row_of(QA_CODE).name))

    # ------------------------------------------------------------------ 5
    print("\n5) 关闭开关：直接跳过")
    old = os.environ.get("BOOTSTRAP_MAIN_ENTERPRISE")
    os.environ["BOOTSTRAP_MAIN_ENTERPRISE"] = "0"
    try:
        skipped = bootstrap.ensure_main_enterprise()
    finally:
        if old is None:
            os.environ.pop("BOOTSTRAP_MAIN_ENTERPRISE", None)
        else:
            os.environ["BOOTSTRAP_MAIN_ENTERPRISE"] = old
    check("开关关闭时不做任何事", skipped is None, str(skipped))

    # ------------------------------------------------------------------ 6
    print("\n6) 已有其它主机构：跳过创建 HsERP-001，超管个人目录独立迁移（事务回滚）")
    # QA-BOOT（第 2 段建的，也是主机构标记）必须先清掉，否则「别家主机构」判定会被它抢走
    cleanup_qa(QA_MAIN, QA_CODE)
    check("自检企业初始不存在", row_of(QA_MAIN) is None and row_of(QA_CODE) is None)

    def case_other_main():
        # HsERP-001 降为非主机构，另立一家主机构
        Enterprise.objects.filter(code=bootstrap.MAIN_ENTERPRISE_CODE).update(is_main_flag="0")
        Enterprise.objects.create(
            code=QA_MAIN, name="别的主机构", is_main_flag="1", created_at=timezone.now(),
        )
        # 预先把超管锚点挪到 QA-MAIN 的**不存在**目录上：迁移时只会新建、不会删真实目录
        anchor = PersonalFileRoot.objects.first()
        PersonalFileRoot.objects.filter(pk=anchor.pk).update(
            enterprise_code=QA_MAIN, container="c" * 32, dir_name=anchor.dir_name,
        )
        snap = bootstrap.ensure_main_enterprise()
        check("返回「skipped」", bool(snap) and snap["status"] == "skipped",
              str(snap and snap["status"]))
        check("HsERP-001 未被重新标记为主机构",
              (row_of(bootstrap.MAIN_ENTERPRISE_CODE).is_main_flag or "") == "0",
              repr(row_of(bootstrap.MAIN_ENTERPRISE_CODE).is_main_flag))
        mains = list(Enterprise.objects.filter(is_main_flag="1"))
        check("主机构只有别家", len(mains) == 1 and mains[0].code == QA_MAIN,
              str([m.code for m in mains]))
        check("别家主机构目录已兜底", len(dirs_of(QA_MAIN)) == 1,
              str([p.name for p in dirs_of(QA_MAIN)]))
        anchor2 = PersonalFileRoot.objects.first()
        check("超管锚点迁到别家主机构", anchor2.enterprise_code == QA_MAIN,
              anchor2.enterprise_code)
        check("锚点目录已建在别家主机构下", (Path(snap["dir"]) / anchor2.container / anchor2.dir_name).is_dir(),
              str(Path(snap["dir"]) / anchor2.container / anchor2.dir_name))

    run_in_rollback(case_other_main)
    # 磁盘上 QA-MAIN 的目录是真实建出来的（事务管不到），这里收掉
    cleanup_qa(QA_MAIN)
    check("回滚后 HsERP-001 仍为主机构",
          (row_of(bootstrap.MAIN_ENTERPRISE_CODE).is_main_flag or "") == "1")

    # ------------------------------------------------------------------ 7
    print("\n7) 清理")
    cleanup_qa()
    check("临时企业已删除", row_of(QA_CODE) is None)
    check("临时目录已删除", not dirs_of(QA_CODE))
    check("真实主机构仍在", row_of(bootstrap.MAIN_ENTERPRISE_CODE) is not None)

    print(f"\n合计 {pass_count + fail_count} 项，失败 {fail_count} 项")
    if fail_count:
        raise SystemExit(1)


main()
