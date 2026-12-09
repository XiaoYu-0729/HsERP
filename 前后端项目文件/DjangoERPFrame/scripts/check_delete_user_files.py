"""删号时清理个人文件（目录 + 锚点）回归。

规则（与「创建」相反：创建失败要阻断，删除失败不阻断）：

1. 删除用户 → 先删企业目录下的 `u-<密文>` 个人根目录，再删 `T_FILE_PERSONAL` 锚点；
2. 目录删不掉（占用 / 权限）→ **只记日志**，账号照删，锚点行也照删（不留悬空记录）；
3. 删员工连带删号同样会清理个人文件（复用同一条链路）；
4. 重建账号会生成新锚点与新目录，不复用旧目录。

    python manage.py shell -c "exec(open('scripts/check_delete_user_files.py', encoding='utf-8').read())"
"""
import shutil
import uuid
from pathlib import Path

from django.db import transaction

from apps.accounts import services as account_services
from apps.accounts.models import User
from apps.enterprises import services as enterprise_services
from apps.filestore import scopes
from apps.filestore.models import PersonalFileRoot

ENT = "QA-DEL-FILES"
PASSED = 0
FAILED = 0
created_enterprise = False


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


def make_admin(username, enterprise):
    user = User(
        id=uuid.uuid4().hex, username=username, nickname=username,
        role="admin", enterprise_id=enterprise, work_status="active", is_active=True,
    )
    user.set_unusable_password()
    user.save()
    return user


def new_user(username, enterprise):
    """走真实建号链路（会真的建个人目录）。"""
    user = User(
        id=uuid.uuid4().hex, username=username, nickname=username,
        role="user", enterprise_id=enterprise, work_status="active", is_active=True,
    )
    user.set_unusable_password()
    account_services._ensure_personal_folder(user)
    user.save()
    return user


def personal_dir_of(user):
    row = PersonalFileRoot.objects.filter(user_id=user.id).first()
    if row is None:
        return None
    return scopes._resolve_bound_dir(row.enterprise_code, row.container, row.dir_name)


def main():
    global created_enterprise
    print("\n0) 准备企业与管理员")
    enterprise_services.create_enterprise({"code": ENT, "name": "删号文件自检企业"})
    created_enterprise = True

    with transaction.atomic():
        # 管理员放在事务里：自检结束整体回滚，不会在库里留下同名账号
        admin = make_admin("qa_del_admin", ENT)
        # ---------------------------------------------------------------- 1
        print("\n1) 建号会建出个人目录 + 锚点")
        user = new_user("qa_del_user", ENT)
        directory = personal_dir_of(user)
        check("锚点记录存在", PersonalFileRoot.objects.filter(user_id=user.id).exists())
        check("目录已建出", directory is not None and directory.is_dir(),
              str(directory))

        # ---------------------------------------------------------------- 2
        print("\n2) 删号 → 目录与锚点一起清掉")
        target_dir = Path(str(directory))
        account_services.delete_user(admin, user)
        check("账号已删除", not User.objects.filter(pk=user.pk).exists())
        check("锚点已删除", not PersonalFileRoot.objects.filter(user_id=user.id).exists())
        check("目录已删除", not target_dir.exists(), str(target_dir))

        # ---------------------------------------------------------------- 3
        print("\n3) 目录删除失败：只记日志，账号仍然删除、锚点仍清理")
        user2 = new_user("qa_del_user2", ENT)
        directory2 = Path(str(personal_dir_of(user2)))
        original_rmtree = shutil.rmtree

        def boom_rmtree(*args, **kwargs):
            raise OSError("文件被占用（自检模拟）")

        shutil.rmtree = boom_rmtree
        try:
            account_services.delete_user(admin, user2)
        finally:
            shutil.rmtree = original_rmtree
        check("账号已删除（不阻断）", not User.objects.filter(pk=user2.pk).exists())
        check("锚点仍被清理",
              not PersonalFileRoot.objects.filter(user_id=user2.id).exists())
        check("目录保留（留给运维清理）", directory2.exists(), str(directory2))
        # 手动收尾，避免留下测试目录
        if directory2.exists():
            original_rmtree(directory2)

        # ---------------------------------------------------------------- 4
        print("\n4) 删员工连带删号：个人文件同样清理")
        from apps.departments import services as department_services
        from apps.departments.models import Department
        from apps.employees import services as employee_services

        dept = Department(
            id=department_services._next_id(), number="QA-DEL-D1",
            name="删号自检部门", enterprise_id=ENT,
        )
        dept.save(force_insert=True)
        from django.utils import timezone

        from apps.employees.models import Employee

        emp = Employee(
            id=employee_services._next_id(), number="QA-DEL-E1", name="删号自检员工",
            depa_id=dept.pk, job_id=0, kind_id=0, state="1", enterprise_id=ENT,
            checker=1, check_date=timezone.now(),
        )
        emp.save(force_insert=True)

        emp_user = new_user("qa_del_user3", ENT)
        emp_user.employee_id = emp.pk
        emp_user.save(update_fields=["employee_id"])
        emp_dir = Path(str(personal_dir_of(emp_user)))
        result = employee_services.delete_employee(emp.pk, ENT, actor=admin)
        check("员工删号回报 1 个账号", result["deletedUsers"] == 1, str(result))
        check("账号已删除", not User.objects.filter(pk=emp_user.pk).exists())
        check("锚点已删除",
              not PersonalFileRoot.objects.filter(user_id=emp_user.id).exists())
        check("目录已删除", not emp_dir.exists(), str(emp_dir))

        raise Rollback()


try:
    main()
except Rollback:
    pass
finally:
    # 事务已回滚，但磁盘与企业在自检里是真实创建的：清理企业目录与目录行
    try:
        from apps.filestore import directories

        home = directories.enterprise_home(ENT, "删号文件自检企业", create=False)
        if home.is_dir():
            shutil.rmtree(home)
        from apps.enterprises.models import Enterprise

        Enterprise.objects.filter(code=ENT).delete()
        directories.reset_cache()
    except Exception:  # noqa: BLE001 - 自检清理失败不影响结果
        pass

print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
if FAILED:
    raise SystemExit(1)
