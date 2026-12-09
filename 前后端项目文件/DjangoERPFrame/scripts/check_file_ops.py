"""文件管理本轮改动的回归（磁盘操作，使用临时存储根，不污染真实目录）。

覆盖：
1. 建企业时预建 `EnterpriseFolder/ent-<HMAC32>/`；
2. 主机构切换：个人目录**复制**到新锚点（不是删旧建空）；
3. 重命名 / 移动（服务层，含冲突与非法目标）；
4. 图片预览返回 `kind=image`；
5. 动作权限：普通用户只配「增」时，不能改（移动/重命名）、不能删。

    python manage.py shell -c "exec(open('scripts/check_file_ops.py', encoding='utf-8').read())"
"""
import shutil
import tempfile
import uuid
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import override_settings

from apps.accounts import permissions
from apps.accounts.models import Role, User
from apps.enterprises import services as enterprise_services
from apps.enterprises.models import Enterprise
from apps.filestore import directories, scopes, services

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


class Rollback(Exception):
    pass


def make_user(username, enterprise, role=None):
    user = User(
        id=uuid.uuid4().hex, username=username, nickname=username, role="user",
        enterprise_id=enterprise, work_status="active", is_active=True,
    )
    user.set_unusable_password()
    user.save()
    if role is not None:
        user.custom_role = role
        user.save(update_fields=["custom_role"])
    return user


def upload(user, directory, name, data=b"hello"):
    return services.save_upload(user, directory, SimpleUploadedFile(name, data))


def main():
    tmp = tempfile.mkdtemp(prefix="erp-file-ops-")
    try:
        with override_settings(FILE_STORAGE_ROOT=tmp, FILE_STORAGE_ENTERPRISE_DIRNAME="EnterpriseFolder"):
            directories._dir_cache.clear()
            try:
                with transaction.atomic():
                    ent_a = enterprise_services.create_enterprise(
                        {"code": "QA-FOPS-A", "name": "文件自检A"}
                    )
                    ent_b = enterprise_services.create_enterprise(
                        {"code": "QA-FOPS-B", "name": "文件自检B"}
                    )

                    print("\n1) 建企业预建目录")
                    home_a = directories.enterprise_home(ent_a.code, ent_a.name, create=False)
                    home_b = directories.enterprise_home(ent_b.code, ent_b.name, create=False)
                    check("A 企业目录已创建", home_a.is_dir(), str(home_a))
                    check("目录名是 ent- + 32hex", home_a.name.startswith("ent-") and len(home_a.name) == 36)
                    check("B 企业目录已创建", home_b.is_dir())

                    print("\n2) 主机构切换：个人目录复制")
                    user = make_user("qa_fops_user", ent_a.code)
                    old_path = scopes.ensure_personal_root_for(user, ent_a.code)
                    (old_path / "keep.txt").write_text("hello-personal", encoding="utf-8")
                    (old_path / "sub").mkdir()
                    (old_path / "sub" / "deep.txt").write_text("deep", encoding="utf-8")

                    new_path = scopes.ensure_personal_root_for(user, ent_b.code)
                    check("新锚点在 B 企业下", str(new_path).startswith(str(home_b)), str(new_path))
                    check("根文件已复制", (new_path / "keep.txt").read_text(encoding="utf-8") == "hello-personal")
                    check("子目录文件已复制", (new_path / "sub" / "deep.txt").exists())
                    check("旧目录已清理", not old_path.exists(), str(old_path))

                    print("\n3) 重命名 / 移动")
                    folder = services.create_folder(user, "", "合同", page="/files/personal")
                    file_info = upload(user, "", "a.txt")
                    renamed = services.rename_entry(user, file_info["path"], "b.txt", page="/files/personal")
                    check("文件重命名成功", renamed["name"] == "b.txt")
                    moved = services.move_entry(user, renamed["path"], folder["path"], page="/files/personal")
                    check("文件移动到子目录", moved["path"] == "合同/b.txt", moved["path"])
                    check("磁盘上确实在新位置", (new_path / "合同" / "b.txt").is_file())
                    try:
                        services.move_entry(user, folder["path"], folder["path"], page="/files/personal")
                    except ValueError as exc:
                        check("禁止把文件夹移进自己", "自己" in str(exc), str(exc))
                    else:
                        check("禁止把文件夹移进自己", False)
                    upload(user, "", "dup.txt")
                    upload(user, "", "dup2.txt")
                    try:
                        services.rename_entry(user, "dup2.txt", "dup.txt", page="/files/personal")
                    except services.FileConflict as exc:
                        check("同目录重名报冲突", True, str(exc))
                    else:
                        check("同目录重名报冲突", False)

                    print("\n4) 图片预览分类")
                    png = (
                        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
                        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
                        b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
                    )
                    upload(user, "", "tiny.png", png)
                    preview = services.preview_file(user, "tiny.png", page="/files/personal")
                    check("图片 kind=image", preview.get("kind") == "image", str(preview.get("kind")))
                    check("图片带 MIME", preview.get("mime") == "image/png", str(preview.get("mime")))

                    print("\n5) 动作权限（普通用户只给「增」）")
                    role = Role.objects.create(
                        name="文件只增", code="qa-file-add-only", enterprise_id=ent_a.code,
                        kind="role", actions="add",
                    )
                    limited = make_user("qa_fops_limited", ent_a.code, role=role)
                    # 用非「锁定页」的作用域：个人文件按既定规则恒全权，不适合验证配置
                    limited.page_path = "/qa-scope"
                    check("可以新增", permissions.can(limited, permissions.ACTION_ADD) is True)
                    check("不能改（移动/重命名）", permissions.can(limited, permissions.ACTION_EDIT) is False)
                    check("不能删", permissions.can(limited, permissions.ACTION_DELETE) is False)

                    # 视图层按「作用域规范路径」校验：URL 带 ?path= 也要命中页面级配置
                    from django.test import RequestFactory

                    from apps.common.exceptions import Forbidden
                    from apps.filestore import views as file_views

                    request = RequestFactory().get("/api/files/delete/?page=/qa-scope&path=a.txt")
                    request.user = limited
                    try:
                        file_views._require_action(request, permissions.ACTION_EDIT)
                    except Forbidden:
                        check("视图层拒绝「改」", True)
                    else:
                        check("视图层拒绝「改」", False)
                    try:
                        file_views._require_action(request, permissions.ACTION_ADD)
                    except Forbidden:
                        check("视图层放行「增」", False)
                    else:
                        check("视图层放行「增」", True)

                    raise Rollback()
            except Rollback:
                pass
    finally:
        directories._dir_cache.clear()
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
