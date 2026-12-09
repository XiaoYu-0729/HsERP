"""企业隔离与唯一键回归（用户 / 部门 / 员工 / 登录）。

覆盖：
A. 账号唯一键 = (username, enterprise_id)
   1. 同企业同名建号 400；2. 跨企业同名建号成功；3. 库上联合唯一索引存在；
B. 登录按企业消歧
   4. 企业编号登录；5. 企业名称登录；6. 未选企业且同名多条 → 400 明确提示；
   7. 选错企业 → 400 账号或密码错误（不泄露账号是否存在）；8. 企业不存在 → 400；
   9. 登录失败计数按企业隔离（A 企业锁定不影响 B 企业同名账号）；
C. 部门：10. 跨企业同编号/同名称成功；11. 同企业重复 400；12. 列表隔离；13. 跨企业改 403；
   14. 库上 (ENTERPRISE_ID, Number/Name) 唯一索引存在；
D. 员工：15. 跨企业同编号成功；16. 同企业重复 400；17. 列表/检索隔离；18. 跨企业详情 403；
   19. 绑定跨企业员工 403；20. 绑定本企业员工成功；21. 库上 (ENTERPRISE_ID, number) 唯一索引存在；
E. 22. 企业编号变更同步部门/员工企业列；23. 切换企业遇到同名账号 400；
F. 24. 登录页企业检索接口只回 code/name；空关键词返回初始化列表；limit 上限 50。

    python manage.py shell -c "exec(open('scripts/check_enterprise_isolation.py', encoding='utf-8').read())"
"""
import json
import uuid

from django.core.cache import cache
from django.db import connection, transaction
from django.test import RequestFactory

from apps.accounts import services as account_services
from apps.accounts.models import User
from apps.accounts.views_auth import EnterpriseSearchView
from apps.common.exceptions import ServerException
from apps.departments import services as dept_services
from apps.departments.models import Department
from apps.employees import services as emp_services
from apps.enterprises import services as ent_services
from apps.enterprises.models import Enterprise
from apps.menus.models import Menu  # noqa: F401  （确保 app 已加载）

PASSWORD = "QaPass123456"
ENT_A = "QA-ISO-A"
ENT_B = "QA-ISO-B"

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


def make_user(username, enterprise, role="admin", password=PASSWORD):
    user = User(
        id=uuid.uuid4().hex,
        username=username,
        nickname=username,
        role=role,
        enterprise_id=enterprise,
        work_status="active",
        is_active=True,
    )
    user.set_password(password)
    user.save()
    return user


def expect_code(fn):
    """执行并返回 (结果, 业务码)；成功时业务码记 200。"""
    try:
        return fn(), 200
    except ServerException as exc:
        return None, exc.code


def index_columns(table, name):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COL_NAME(ic.object_id, ic.column_id) FROM sys.index_columns ic "
            "JOIN sys.indexes i ON i.object_id = ic.object_id AND i.index_id = ic.index_id "
            f"WHERE i.name = '{name}' AND OBJECT_NAME(i.object_id) = '{table}' "
            "ORDER BY ic.key_ordinal"
        )
        return [row[0] for row in cursor.fetchall()]


def main():
    original_folder = account_services._ensure_personal_folder
    account_services._ensure_personal_folder = lambda user: None
    try:
        with transaction.atomic():
            ent_a = Enterprise.objects.create(code=ENT_A, name="隔离自检企业A")
            ent_b = Enterprise.objects.create(code=ENT_B, name="隔离自检企业B")
            admin_a = make_user("qa_iso_admin_a", ENT_A)
            admin_b = make_user("qa_iso_admin_b", ENT_B)
            # 登录用例需要已知口令：单独建两条同名账号（建号接口生成的是随机口令）
            make_user("qa_iso_login", ENT_A)
            make_user("qa_iso_login", ENT_B)

            # ---------------------------------------------------------------- A
            print("\nA. 账号 (username, enterprise_id) 联合唯一")
            dup, code = expect_code(
                lambda: account_services.register(
                    {"username": "qa_iso_same", "nickname": "A", "role": "user"}, actor=admin_a
                )
            )
            check("同企业首次建号成功", code == 200, str(code))
            dup2, code = expect_code(
                lambda: account_services.register(
                    {"username": "qa_iso_same", "nickname": "A2", "role": "user"}, actor=admin_a
                )
            )
            check("同企业同名建号 400", code == 400, str(code))
            cross, code = expect_code(
                lambda: account_services.register(
                    {"username": "qa_iso_same", "nickname": "B", "role": "user"}, actor=admin_b
                )
            )
            check("跨企业同名建号成功", code == 200 and cross is not None, str(code))
            check(
                "两家企业各一条同名账号",
                User.objects.filter(username="qa_iso_same").count() == 2,
                str(User.objects.filter(username="qa_iso_same").count()),
            )
            check(
                "库上联合唯一索引存在",
                index_columns("T_ACCOUNT_USER", "UQ_USER_ENTERPRISE_USERNAME")
                == ["username", "enterprise_id"],
                str(index_columns("T_ACCOUNT_USER", "UQ_USER_ENTERPRISE_USERNAME")),
            )

            # ---------------------------------------------------------------- B
            print("\nB. 登录按企业消歧")
            user, code = expect_code(
                lambda: account_services.login("qa_iso_login", PASSWORD, "", ENT_A)
            )
            check("按企业编号登录命中 A", code == 200 and user.enterprise_id == ENT_A, str(code))
            user, code = expect_code(
                lambda: account_services.login("qa_iso_login", PASSWORD, "", "隔离自检企业B")
            )
            check("按企业名称登录命中 B", code == 200 and user.enterprise_id == ENT_B, str(code))
            user, code = expect_code(lambda: account_services.login("qa_iso_login", PASSWORD, ""))
            check("未选企业且同名多条 400", code == 400, str(code))
            user, code = expect_code(
                lambda: account_services.login("qa_iso_login", "WrongPass1", "", ENT_A)
            )
            check("密码错误 400", code == 400, str(code))
            user, code = expect_code(
                lambda: account_services.login("qa_iso_login", PASSWORD, "", "QA-NOT-EXIST")
            )
            check("企业不存在 400", code == 400, str(code))

            # 失败计数按企业隔离：先在 A 连续失败到上限
            for _ in range(6):
                expect_code(lambda: account_services.login("qa_iso_login", "WrongPass1", "9.9.9.9", ENT_A))
            _, code_a = expect_code(
                lambda: account_services.login("qa_iso_login", PASSWORD, "9.9.9.9", ENT_A)
            )
            _, code_b = expect_code(
                lambda: account_services.login("qa_iso_login", PASSWORD, "9.9.9.9", ENT_B)
            )
            check("A 企业被限流（429）", code_a == 429, str(code_a))
            check("B 企业同名账号不受影响", code_b == 200, str(code_b))
            cache.clear()

            # ---------------------------------------------------------------- C
            print("\nC. 部门：企业内唯一 + 隔离")
            dept_a, code = expect_code(
                lambda: dept_services.create_department(
                    {"number": "QA-D1", "name": "隔离部门"}, enterprise_id=ENT_A
                )
            )
            dept_b, code = expect_code(
                lambda: dept_services.create_department(
                    {"number": "QA-D1", "name": "隔离部门"}, enterprise_id=ENT_B
                )
            )
            check("跨企业同编号/同名称可建", code == 200 and dept_a and dept_b, str(code))
            _, code = expect_code(
                lambda: dept_services.create_department(
                    {"number": "QA-D1", "name": "另一个名字"}, enterprise_id=ENT_A
                )
            )
            check("同企业重复编号 400", code == 400, str(code))
            list_a = dept_services.list_departments(enterprise_id=ENT_A)
            list_b = dept_services.list_departments(enterprise_id=ENT_B)
            check(
                "部门列表按企业隔离",
                {row.pk for row in list_a}.isdisjoint({row.pk for row in list_b})
                and dept_a.pk in {row.pk for row in list_a},
            )
            _, code = expect_code(
                lambda: dept_services.update_department(dept_b.pk, {"name": "被改"}, enterprise_id=ENT_A)
            )
            check("跨企业改部门 403", code == 403, str(code))
            check(
                "iu_number 为 (ENTERPRISE_ID, Number)",
                index_columns("department", "iu_number") == ["ENTERPRISE_ID", "Number"],
                str(index_columns("department", "iu_number")),
            )
            check(
                "iu_name 为 (ENTERPRISE_ID, Name)",
                index_columns("department", "iu_name") == ["ENTERPRISE_ID", "Name"],
                str(index_columns("department", "iu_name")),
            )

            # ---------------------------------------------------------------- D
            print("\nD. 员工：企业内唯一 + 隔离 + 绑定")
            emp_a, code = expect_code(
                lambda: emp_services.create_employee(
                    {"number": "QA-E1", "name": "甲"}, enterprise_id=ENT_A
                )
            )
            emp_b, code = expect_code(
                lambda: emp_services.create_employee(
                    {"number": "QA-E1", "name": "乙"}, enterprise_id=ENT_B
                )
            )
            check("跨企业同编号可建", code == 200 and emp_a and emp_b, str(code))
            _, code = expect_code(
                lambda: emp_services.create_employee(
                    {"number": "QA-E1", "name": "丙"}, enterprise_id=ENT_A
                )
            )
            check("同企业重复编号 400", code == 400, str(code))
            items_a, _ = emp_services.list_employees(enterprise_id=ENT_A)
            items_b, _ = emp_services.list_employees(enterprise_id=ENT_B)
            check(
                "员工列表按企业隔离",
                {row.pk for row in items_a}.isdisjoint({row.pk for row in items_b})
                and emp_a.pk in {row.pk for row in items_a},
            )
            lookup_a = emp_services.lookup(keyword="QA-E1", enterprise_id=ENT_A)
            check("员工检索按企业隔离", [row["id"] for row in lookup_a] == [emp_a.pk], str(lookup_a))
            _, code = expect_code(lambda: emp_services.get_employee(emp_b.pk, ENT_A))
            check("跨企业读员工 403", code == 403, str(code))
            _, code = expect_code(
                lambda: emp_services.create_employee(
                    {"number": "QA-E2", "name": "错挂部门", "depaId": dept_b.pk},
                    enterprise_id=ENT_A,
                )
            )
            check("员工挂他企业部门 400", code == 400, str(code))
            ok_emp, code = expect_code(
                lambda: emp_services.create_employee(
                    {"number": "QA-E3", "name": "本部门", "depaId": dept_a.pk},
                    enterprise_id=ENT_A,
                )
            )
            check("员工挂本企业部门成功", code == 200 and ok_emp is not None, str(code))
            check(
                "iu_number 为 (ENTERPRISE_ID, number)",
                index_columns("employee", "iu_number") == ["ENTERPRISE_ID", "number"],
                str(index_columns("employee", "iu_number")),
            )

            # 本轮规则：**只有「审核通过 + 在职」的员工才能绑定账号**。
            # 自检里先把两名员工审核通过，否则绑定会被 400 拦下（这条规则本身另有专项脚本覆盖）。
            emp_services.audit_employee(emp_a.pk, admin_a, ENT_A)
            emp_services.audit_employee(emp_b.pk, admin_b, ENT_B)

            _, code = expect_code(
                lambda: account_services.register(
                    {"employeeId": emp_b.pk, "role": "user"}, actor=admin_a
                )
            )
            check("绑定他企业员工 403", code == 403, str(code))
            bound, code = expect_code(
                lambda: account_services.register(
                    {"employeeId": emp_a.pk, "role": "user"}, actor=admin_a
                )
            )
            check("绑定本企业员工成功", code == 200 and bound.employee_id == emp_a.pk, str(code))

            # 同一份员工信息在 B 企业另有记录（同编号），应能各自绑定本企业账号
            bound_b, code = expect_code(
                lambda: account_services.register(
                    {"employeeId": emp_b.pk, "role": "user"}, actor=admin_b
                )
            )
            check(
                "同信息员工在 B 企业也能绑号",
                code == 200 and bound_b is not None and bound_b.enterprise_id == ENT_B,
                str(code),
            )
            check(
                "两条员工记录各自绑定一个账号",
                User.objects.filter(employee_id__in=[emp_a.pk, emp_b.pk]).count() == 2,
            )

            # ---------------------------------------------------------------- E
            print("\nD2. 未归属（企业列为空）的历史数据对任何企业都不可见")
            from apps.employees.models import Employee as EmployeeModel
            from apps.employees import services as emp_services2

            orphan_emp = EmployeeModel(
                id=emp_services2._next_id(),
                number="QA-ORPHAN",
                name="未归属员工",
                enterprise_id="",
                depa_id=0,
                job_id=0,
                kind_id=0,
                state="1",
            )
            orphan_emp.save(force_insert=True)
            strict_ids = {row.pk for row in emp_services.list_employees(enterprise_id=ENT_A)[0]}
            check("未归属员工不在任何企业列表", orphan_emp.pk not in strict_ids)

            # 部门：未归属部门同样对任何企业不可见，且不再有「按桥表并集」的旁路
            orphan_dept = Department(
                id=dept_services._next_id(), number="QA-ORPHAN-D", name="未归属部门",
                enterprise_id="",
            )
            orphan_dept.save(force_insert=True)
            check(
                "未归属部门不出现在任何企业列表",
                all(
                    orphan_dept.pk not in {row.pk for row in dept_services.list_departments(enterprise_id=ent)}
                    for ent in (ENT_A, ENT_B, "HsERP-001", "ERP-DEMO")
                ),
            )
            check(
                "部门归属查询不再回退桥表（未归属返回空串）",
                dept_services.department_enterprise(orphan_dept.pk) == "",
                dept_services.department_enterprise(orphan_dept.pk),
            )

            print("\nE. 企业编号变更 / 切换冲突")
            old_code = ent_a.code
            ent_services.update_enterprise(ent_a, {"code": "QA-ISO-A2"})
            check(
                "部门企业列随编号同步",
                Department.objects.get(pk=dept_a.pk).enterprise_id == "QA-ISO-A2",
                Department.objects.get(pk=dept_a.pk).enterprise_id,
            )
            from apps.employees.models import Employee

            check(
                "员工企业列随编号同步",
                Employee.objects.get(pk=emp_a.pk).enterprise_id == "QA-ISO-A2",
                Employee.objects.get(pk=emp_a.pk).enterprise_id,
            )
            # 切回原编号，并验证「目标企业已有同名账号 → 400」
            ent_b2 = Enterprise.objects.get(code=ENT_B)
            clash_user = make_user("qa_iso_clash", "QA-ISO-A2")
            make_user("qa_iso_clash", ENT_B)
            _, code = expect_code(
                lambda: ent_services.bind_user(clash_user, ent_b2.pk)
            )
            check("切换企业遇同名账号 400", code == 400, str(code))

            # ---------------------------------------------------------------- F
            print("\nF. 登录页企业检索接口")
            request = RequestFactory().get("/api/auth/enterprises/", {"keyword": "隔离自检"})
            response = EnterpriseSearchView.as_view()(request)
            body = json.loads(response.content.decode("utf-8"))
            rows = body.get("data", {}).get("list", [])
            check("HTTP 200", response.status_code == 200, str(response.status_code))
            check(
                "只回 code/name 两列",
                bool(rows) and set(rows[0].keys()) == {"code", "name"},
                str(rows[:1]),
            )
            request2 = RequestFactory().get("/api/auth/enterprises/", {"keyword": ""})
            body2 = json.loads(EnterpriseSearchView.as_view()(request2).content.decode("utf-8"))
            rows2 = body2.get("data", {}).get("list", [])
            check("空关键词返回下拉初始化列表", bool(rows2), str(rows2[:2]))
            request3 = RequestFactory().get("/api/auth/enterprises/", {"keyword": "", "limit": 999})
            body3 = json.loads(EnterpriseSearchView.as_view()(request3).content.decode("utf-8"))
            check(
                "limit 上限收敛到 50",
                body3.get("data", {}).get("limit") == 50 and len(body3.get("data", {}).get("list", [])) <= 50,
                str(body3.get("data", {}).get("limit")),
            )

            raise Rollback()
    except Rollback:
        pass
    finally:
        account_services._ensure_personal_folder = original_folder
        cache.clear()

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
