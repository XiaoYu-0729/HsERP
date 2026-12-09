"""文件目录「被人为删除」后的自愈能力回归。

结论先行：文件管理的每个接口都会 `services.enterprise_root()` → `scopes.scope_root()`，
**每次取根都会 ensure 一遍**，所以目录被删后下一次访问会自动重建（内容无法恢复，只有空目录）。

覆盖：

1. 删除个人 `u-<密文>` 目录 → 再取根，目录重建且路径不变；
2. 删除 UUID 容器（企业根下那层）→ 容器与 `u-` 一起重建；
3. 删除整个企业根目录（含 `.enterprise`）→ 企业根 + 容器 + `u-` 全重建；
4. 企业级作用域（`/files/admin` 页面）的 UUID 目录被删 → 重建；
5. 锚点 `T_FILE_PERSONAL` 被删但目录还在 → 按指纹**重新认领原目录**（文件不丢）；
6. `.enterprise` 元数据被删但目录在 → 仍复用同名目录。

    python manage.py shell -c "exec(open('scripts/check_fs_recovery.py', encoding='utf-8').read())"
"""
import shutil
import uuid
from pathlib import Path

from django.db import transaction

from apps.accounts import services as account_services
from apps.accounts.models import User
from apps.enterprises import services as enterprise_services
from apps.filestore import directories, scopes
from apps.filestore.models import PersonalFileRoot

ENT = "QA-FS-RECOVER"
ENT_NAME = "兜底自检企业"
PASSED = 0
FAILED = 0


def check(name, ok, detail=""):
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        FAILED += 1
        print(f"  [FAIL] {name}  {detail}")


class Stop(Exception):
    pass


def main():
    print("\n0) 准备企业与用户（真实建目录）")
    with transaction.atomic():
        enterprise_services.create_enterprise({"code": ENT, "name": ENT_NAME})
        user = User(
            id=uuid.uuid4().hex, username="qa_fs_user", nickname="兜底自检",
            role="user", enterprise_id=ENT, work_status="active", is_active=True,
        )
        user.set_unusable_password()
        account_services._ensure_personal_folder(user)
        user.save()

        # ---------------------------------------------------------------- 1
        print("\n1) 个人目录被删 → 下次取根自动重建")
        personal = scopes.scope_root(user)  # personal
        check("初始个人目录存在", personal.is_dir(), str(personal))
        shutil.rmtree(personal)
        check("删除后确实不存在", not personal.exists())
        again = scopes.scope_root(user)
        check("自动重建且路径不变", again.is_dir() and again == personal, str(again))

        # ---------------------------------------------------------------- 2
        print("\n2) UUID 容器被删 → 容器与用户目录一起重建")
        container = personal.parent
        shutil.rmtree(container)
        check("删除后容器不存在", not container.exists())
        again = scopes.scope_root(user)
        check("容器重建", container.is_dir(), str(container))
        check("用户目录重建", again.is_dir() and again == personal, str(again))

        # ---------------------------------------------------------------- 3
        print("\n3) 整个企业根被删（含 .enterprise）→ 全链路重建")
        home = directories.enterprise_home(ENT, ENT_NAME, create=False)
        shutil.rmtree(home)
        check("删除后企业根不存在", not home.exists())
        again = scopes.scope_root(user)
        check("企业根重建", home.is_dir(), str(home))
        check("用户目录重建到底", again.is_dir() and again == personal, str(again))

        # ---------------------------------------------------------------- 4
        print("\n4) 企业级作用域目录被删 → 重建")
        from apps.menus.models import MENU_TYPE_CUSTOM, Menu

        Menu.objects.create(
            name="行政文件", path="/files/admin", component="file-manage",
            menu_type=MENU_TYPE_CUSTOM, enterprise_id=ENT, level=1, sort=90,
        )
        admin_root = scopes.scope_root(user, "/files/admin")
        check("企业级目录存在", admin_root.is_dir(), str(admin_root))
        shutil.rmtree(admin_root)
        admin_again = scopes.scope_root(user, "/files/admin")
        check("企业级目录重建且路径不变",
              admin_again.is_dir() and admin_again == admin_root, str(admin_again))

        # ---------------------------------------------------------------- 5
        print("\n5) 锚点记录被删、目录还在 → 重新认领原目录（不丢文件）")
        marker = personal / "keep.txt"
        marker.write_text("hello", encoding="utf-8")
        PersonalFileRoot.objects.filter(user_id=user.id).delete()
        claimed = scopes.scope_root(user)
        check("认出的是同一个目录", claimed == personal, f"{claimed} vs {personal}")
        check("原文件仍在", marker.exists())
        check("锚点已补回", PersonalFileRoot.objects.filter(user_id=user.id).exists())

        # ---------------------------------------------------------------- 6
        print("\n6) .enterprise 元数据被删、目录还在 → 复用同名目录")
        meta = home / directories.META_FILENAME
        if meta.exists():
            meta.unlink()
        directories.reset_cache()  # 模拟“重启后缓存为空”，才会走“遍历 meta → 算指纹”这条路径
        revived = directories.enterprise_home(ENT, ENT_NAME)
        check("复用同一企业目录", revived == home, f"{revived} vs {home}")
        check("元数据已补写", (home / directories.META_FILENAME).exists())

        raise Stop()


try:
    main()
except Stop:
    pass
finally:
    # 事务已回滚；磁盘上的自检企业目录需要手动清掉
    try:
        home = directories.enterprise_home(ENT, ENT_NAME, create=False)
        if home.is_dir():
            shutil.rmtree(home)
        directories.reset_cache()
    except Exception:  # noqa: BLE001
        pass

print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
if FAILED:
    raise SystemExit(1)
