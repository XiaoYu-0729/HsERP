"""文件存储目录布局自检：逐条验证「目录不存在时会不会自动创建」。

对照规则（全部以 ``D:/HsERP_FIle`` 为根）：

1. ``D:/HsERP_FIle`` 与 ``D:/HsERP_FIle/EnterpriseFolder`` —— 服务启动自建；
2. ``EnterpriseFolder/ent-<企业编号|名称 密文>/`` —— **按需**（访问 / 启动自检时自建，带 ``.enterprise``）；
3. ``…/ent-…/<uuid>/``（报表设计）—— 进报表页时自建；
4. ``…/ent-…/<uuid>/``（自定义「文件管理」菜单项）—— 建企业**不预建**，建菜单 / 打开文件页时自建；
5. ``…/ent-…/<uuid>/``（「个人文件」容器）—— 建企业**不预建**，建号 / 启动自检时自建；
6. ``…/ent-…/<uuid>/u-<用户编号|账号 密文>/`` —— 建号时自建。

脚本用一个临时企业（``QA-LAYOUT``）跑完整生命周期，跑完把数据与目录都删掉；
**只操作它自己创建的目录**，不碰其它企业。

    python manage.py shell -c "exec(open('scripts/check_storage_layout.py', encoding='utf-8').read())"
"""

import shutil
from pathlib import Path

from django.db import connection

from apps.accounts import services as account_services
from apps.accounts.models import User
from apps.enterprises import services as enterprise_services
from apps.enterprises.models import Enterprise
from apps.filestore import directories, scopes
from apps.menus import services as menu_services
from apps.menus.models import Menu, TopBar, TopBarItem
from apps.filestore.models import FileScope, PersonalFileRoot

CODE = "QA-LAYOUT"
NAME = "布局自检企业"
USERNAME = "qa_layout_user"
SCOPE_KEY = "qa-layout"
SCOPE_PAGE = f"/files/{SCOPE_KEY}"

pass_count = 0
fail_count = 0


def rm_tree(path: Path) -> None:
    """删目录；不存在就跳过。

    不用 ``shutil.rmtree(ignore_errors=True)``：本机运行时的 shutil 补丁在
    并发/目录已消失时仍会漏出 ``FileNotFoundError``。
    """
    if not path.exists():
        return
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass


def check(name: str, ok: bool, detail: str = "") -> None:
    global pass_count, fail_count
    if ok:
        pass_count += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        fail_count += 1
        print(f"  [FAIL] {name}  {detail}")


def cleanup() -> None:
    """清掉本脚本造出来的数据与目录。

    用户 / 企业走**原生 SQL**：ORM 删除会级联扫 ``django_admin_log``，
    而这张表在本项目里早就 DROP 掉了（报 42S02），不能直接 ``.delete()``。
    """
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM T_ACCOUNT_USER WHERE ENTERPRISE_ID = %s", [CODE])
        cursor.execute(
            "DELETE FROM T_MENU_TOPBAR_ITEM WHERE TOPBAR_ID IN "
            "(SELECT id FROM T_MENU_TOPBAR WHERE ENTERPRISE_ID = %s)",
            [CODE],
        )
        cursor.execute("DELETE FROM T_MENU_TOPBAR WHERE ENTERPRISE_ID = %s", [CODE])
        cursor.execute("DELETE FROM T_MENU_ITEM WHERE ENTERPRISE_ID = %s", [CODE])
        cursor.execute("DELETE FROM T_FILE_SCOPE WHERE ENTERPRISE_ID = %s", [CODE])
        cursor.execute("DELETE FROM T_FILE_PERSONAL WHERE ENTERPRISE_CODE = %s", [CODE])
        cursor.execute("DELETE FROM sys_companyinfo WHERE companyid = %s", [CODE])
    directories.reset_cache()
    # 目录名可能是「按旧名字算的密文」，两种组合都清一遍
    for name in {NAME, ""}:
        try:
            path = directories.enterprise_home(CODE, name, create=False)
        except ValueError:
            continue
        if path.is_dir():
            rm_tree(path)


def scope_dir(enterprise_code: str, page: str) -> Path:
    row = FileScope.objects.get(enterprise_id=enterprise_code, path=page)
    home = directories.enterprise_home(enterprise_code, NAME, create=False)
    return home / row.dir_name


def main() -> None:
    print("\n0) 清理上一次自检留下的数据")
    cleanup()
    check("自检企业已清理干净", not Enterprise.objects.filter(code=CODE).exists())

    print("\n1) 存储根与 EnterpriseFolder（启动自建，这里直接调 ensure_storage 验证幂等）")
    report = directories.ensure_storage()
    check("D:/HsERP_FIle 存在", directories.root().is_dir(), str(directories.root()))
    check("EnterpriseFolder 存在", directories.enterprise_parent().is_dir(), str(directories.enterprise_parent()))
    check("重复调用不再新建", report["created"] == [], str(report["created"]))

    print("\n2) 建企业：只预建企业根目录，作用域仍按需创建")
    enterprise = enterprise_services.create_enterprise({"code": CODE, "name": NAME})
    home = directories.enterprise_home(CODE, NAME, create=False)
    check("企业主目录已预建", home.is_dir(), str(home))
    seeded = list(FileScope.objects.filter(enterprise_id=CODE).values_list("path", flat=True))
    check("任何作用域都不预建", not seeded, str(seeded))

    print("\n3) 建号：个人文件根目录 = 个人文件容器 / u-<密文>（容器随之按需建好）")
    user = account_services.register(
        {"username": USERNAME, "nickname": "布局自检", "enterpriseId": CODE}, actor=None
    )
    personal_dir = scope_dir(CODE, "/files/personal")
    check("个人文件容器已按需创建", personal_dir.is_dir(), personal_dir.name)
    check("目录名是 UUID", len(personal_dir.name) == 32, personal_dir.name)
    home = directories.enterprise_home(CODE, NAME, create=False)
    check("企业主目录随之按需创建", home.is_dir(), str(home))
    check("企业主目录带 .enterprise 标记", (home / directories.META_FILENAME).is_file())
    check("企业主目录名是 ent-<32hex>", home.name.startswith("ent-") and len(home.name) == 36, home.name)
    covered = {personal_dir.name}
    expected_user_dir = personal_dir / directories.user_fingerprint(str(user.id), USERNAME)
    check("个人目录已创建", expected_user_dir.is_dir(), expected_user_dir.name)
    check("个人目录在「个人文件」容器下", expected_user_dir.parent.name == personal_dir.name)
    check("个人目录名是 u-<32hex>", expected_user_dir.name.startswith("u-"), expected_user_dir.name)
    anchor = PersonalFileRoot.objects.filter(user_id=str(user.id)).first()
    check("个人目录锚点已落库", anchor is not None and anchor.container == personal_dir.name,
          f"{getattr(anchor, 'container', '')}")

    print("\n4) 新增自定义「文件管理」菜单：立刻补管理根目录")
    menu = menu_services.create_menu(
        {"name": "自检文件页", "path": SCOPE_PAGE, "component": "file-manage"},
        actor=user,
    )
    custom_dir = scope_dir(CODE, SCOPE_PAGE)
    check("自定义文件页菜单的作用域已登记", FileScope.objects.filter(
        enterprise_id=CODE, path=SCOPE_PAGE).exists())
    check("自定义文件页菜单的根目录已创建", custom_dir.is_dir(), custom_dir.name)
    check("它也是 UUID 命名且不与别的复用", len(custom_dir.name) == 32 and custom_dir.name not in covered,
          custom_dir.name)

    print("\n5) 目录被删后能否自愈")
    rm_tree(custom_dir)
    check("先确认目录已被删掉", not custom_dir.exists())
    scopes.sync_route_scopes(CODE, force=True)
    check("打开文件页 / 保存菜单后会自动重建", custom_dir.is_dir(), str(custom_dir))

    from apps.report import views as report_views

    check("报表入口不再创建本地目录", not hasattr(report_views, "ensure_design_root"))
    check(
        "不再登记 report 作用域",
        not FileScope.objects.filter(enterprise_id=CODE, path="/files/report").exists(),
    )

    rm_tree(home)
    check("先确认企业目录已被删掉", not home.exists())
    rebuilt = directories.enterprise_home(CODE, NAME, create=True)
    check("再次访问企业目录会自动重建（含标记）", rebuilt.is_dir() and (rebuilt / directories.META_FILENAME).is_file(),
          str(rebuilt))

    print("\n5.1) 个人文件容器被删后能否自愈")
    rm_tree(personal_dir)
    check("先确认个人文件容器已被删掉", not personal_dir.exists())
    again = scopes.personal_root(user)
    check("再次访问个人文件会自动重建容器与用户目录",
          personal_dir.is_dir() and again.is_dir() and again.parent.name == personal_dir.name,
          str(again))

    print("\n6) 企业隔离：新作用域不能出现在别的企业")
    leak = FileScope.objects.filter(path=SCOPE_PAGE).exclude(enterprise_id=CODE)
    check("其它企业没有这次新建的作用域", not leak.exists(), str(list(leak.values_list("enterprise_id", flat=True))))

    print("\n7) 清理")
    cleanup()
    check("自检数据已删除", not Enterprise.objects.filter(code=CODE).exists())
    check("自检目录已删除", not home.exists())

    print(f"\n合计 {pass_count + fail_count} 项，失败 {fail_count} 项")
    if fail_count:
        raise SystemExit(1)


main()
