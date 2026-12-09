"""建号 / 编辑用户时「员工绑定」的企业归属、审核状态与解绑规则回归。

规则（本轮定稿）：

1. 员工归属的**唯一事实来源是 ``dbo.employee.ENTERPRISE_ID``**（不再经部门 / 桥表推导）；
2. 只能绑定**本企业**员工；跨企业 403；未归属（空串）403（不猜企业）；
3. **只有「审核通过 + 在职」的员工能被绑定**（未审核 400、离职 400）；
4. 账号与员工号**已解耦**：绑定员工只是默认填充员工号，可改成自定义账号；
5. 编辑用户可**换绑 / 解绑**（同一员工仍只能绑一个账号）；
6. 员工改成离职 **或 被反审核** → **联动禁用**其绑定账号（只禁用，不解绑、不删除）；
7. 被联动禁用的账号**手工启用会被拒**，直到员工重新审核通过 / 改回在职；
8. **删除员工 → 连带删除并注销其绑定账号**（吊销会话 + 登录日志收尾 `deleted`）；
   会删到操作人自己 / 最后一个可用超管时整体回滚，员工也不会被删。

    python manage.py shell -c "exec(open('scripts/check_employee_binding_enterprise.py', encoding='utf-8').read())"
"""
import json
import uuid

from django.db import transaction
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts import services as account_services
from apps.accounts.models import User
from apps.accounts.views_user import UserListView
from apps.common.exceptions import ServerException
from apps.departments import services as department_services
from apps.departments.models import Department
from apps.employees import services as employee_services
from apps.employees.models import Employee

ENT_A = "QA-BIND-A"
ENT_B = "QA-BIND-B"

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


def make_user(username, role, enterprise):
    user = User(
        id=uuid.uuid4().hex,
        username=username,
        nickname=username,
        role=role,
        enterprise_id=enterprise,
        work_status="active",
        is_active=True,
    )
    user.set_unusable_password()
    user.save()
    return user


def make_dept(number, name, enterprise=""):
    dept = Department(
        id=department_services._next_id(), number=number, name=name, enterprise_id=enterprise
    )
    dept.save(force_insert=True)
    return dept


def make_employee(number, name, depa_id, enterprise="", state="1", audited=True):
    """``audited=True`` 时直接写成「审核通过」（FCheck=FCheckDate 有值），
    模拟「已经走完审核流程」的员工；``audited=False`` 是待审核档案。"""
    emp = Employee(
        id=employee_services._next_id(),
        number=number,
        name=name,
        depa_id=depa_id,
        job_id=0,
        kind_id=0,
        state=state,
        enterprise_id=enterprise,
        checker=1 if audited else 0,
        check_date=timezone.now() if audited else None,
    )
    emp.save(force_insert=True)
    return emp


def attempt(payload, actor):
    """调一次建号，返回 (成功用户 | None, 异常 | None)。"""
    try:
        return account_services.register(payload, actor=actor), None
    except ServerException as exc:
        return None, exc


def main():
    original_folder = account_services._ensure_personal_folder
    # 本脚本只验数据库规则：跳过个人目录创建，避免在磁盘留下 QA 目录
    account_services._ensure_personal_folder = lambda user: None
    try:
        with transaction.atomic():
            admin_a = make_user("qa_bind_admin_a", "admin", ENT_A)
            superuser = make_user("qa_bind_super", "superuser", ENT_A)
            no_ent = make_user("qa_bind_no_ent", "admin", "")

            dept_a = make_dept("QA-DA", "绑定自检部门A", ENT_A)
            dept_b = make_dept("QA-DB", "绑定自检部门B", ENT_B)

            emp_a = make_employee("QAEMP0001", "本企业员工", dept_a.pk, ENT_A)
            emp_b = make_employee("QAEMP0002", "跨企业员工", dept_b.pk, ENT_B)
            emp_orphan = make_employee("QAEMP0003", "未归属员工", dept_a.pk, "")
            emp_left = make_employee("QAEMP0004", "离职员工", dept_a.pk, ENT_A, state="0")
            emp_a2 = make_employee("QAEMP0005", "本企业员工二", dept_a.pk, ENT_A)
            emp_b2 = make_employee("QAEMP0006", "跨企业员工二", dept_b.pk, ENT_B)
            emp_a3 = make_employee("QAEMP0007", "本企业员工三", dept_a.pk, ENT_A)

            # ---------------------------------------------------------------- 1
            print("\n1) 本企业员工：建号成功，账号默认取员工号")
            before = User.objects.filter(enterprise_id=ENT_A).count()
            user, exc = attempt({"employeeId": emp_a.pk, "enterpriseId": ENT_B}, admin_a)
            check("建号成功", user is not None, "" if user else getattr(exc, "message", str(exc)))
            if user is not None:
                check("账号默认取员工号", user.username == emp_a.number, user.username)
                check("绑定内码已落库", user.employee_id == emp_a.pk, str(user.employee_id))
                check("企业取操作人当前企业", user.enterprise_id == ENT_A, user.enterprise_id)
                check("前端伪造的 enterpriseId 被忽略", user.enterprise_id != ENT_B, user.enterprise_id)
                check("企业内账号数 +1", User.objects.filter(enterprise_id=ENT_A).count() == before + 1)

            # ---------------------------------------------------------------- 2
            print("\n2) 账号与员工号解耦：可自定义账号")
            custom, exc = attempt(
                {"employeeId": emp_a2.pk, "username": "qa_bind_custom"}, admin_a
            )
            check("自定义账号建号成功", custom is not None, getattr(exc, "message", str(exc)))
            if custom is not None:
                check("账号使用自定义值（不是员工号）",
                      custom.username == "qa_bind_custom", custom.username)
                check("员工绑定仍然生效", custom.employee_id == emp_a2.pk, str(custom.employee_id))

            # ---------------------------------------------------------------- 3
            print("\n3) 跨企业员工：拒绝且不建号")
            before = User.objects.filter(enterprise_id=ENT_A).count()
            user, exc = attempt({"employeeId": emp_b.pk}, admin_a)
            check("跨企业绑定被拒", user is None and exc is not None)
            check("业务码 403", getattr(exc, "code", None) == 403, str(getattr(exc, "code", None)))
            check("提示明确说明不属于当前企业",
                  exc is not None and "不属于当前企业" in exc.message, getattr(exc, "message", ""))
            check("未创建账号", User.objects.filter(enterprise_id=ENT_A).count() == before)

            # ---------------------------------------------------------------- 4
            print("\n4) 员工未归属企业：403（不猜企业）")
            user, exc = attempt({"employeeId": emp_orphan.pk}, admin_a)
            check("未归属员工 403", getattr(exc, "code", None) == 403, getattr(exc, "message", ""))
            check("提示未归属企业",
                  exc is not None and "未归属" in exc.message, getattr(exc, "message", ""))

            # ---------------------------------------------------------------- 5
            print("\n5) 离职员工：不能绑定")
            user, exc = attempt({"employeeId": emp_left.pk}, admin_a)
            check("离职员工 400", getattr(exc, "code", None) == 400, getattr(exc, "message", ""))
            check("提示已离职",
                  exc is not None and "离职" in exc.message, getattr(exc, "message", ""))

            # ---------------------------------------------------------------- 6
            print("\n6) 员工不存在 / 操作人无企业")
            user, exc = attempt({"employeeId": 999999999}, admin_a)
            check("员工不存在 400", getattr(exc, "code", None) == 400, getattr(exc, "message", ""))
            user, exc = attempt({"employeeId": emp_a3.pk}, no_ent)
            check("操作人无企业 400", getattr(exc, "code", None) == 400, getattr(exc, "message", ""))

            # ---------------------------------------------------------------- 7
            print("\n7) 员工已被占用：400，提示先解绑")
            user, exc = attempt({"employeeId": emp_a.pk}, admin_a)
            check("重复绑定 400", getattr(exc, "code", None) == 400, getattr(exc, "message", ""))
            check("提示已绑定并给出占用账号",
                  exc is not None and "已绑定账号" in exc.message, getattr(exc, "message", ""))
            check("提示可以去解绑",
                  exc is not None and "解绑" in exc.message, getattr(exc, "message", ""))

            # ---------------------------------------------------------------- 8
            print("\n8) 跨企业 + 已被占用：先判归属，不泄露对方账号")
            admin_b = make_user("qa_bind_admin_b", "admin", ENT_B)
            bound_b, exc_b = attempt({"employeeId": emp_b.pk}, admin_b)
            check("B 企业已成功绑定该员工", bound_b is not None, getattr(exc_b, "message", str(exc_b)))
            user, exc = attempt({"employeeId": emp_b.pk}, admin_a)
            check("仍返回 403（归属优先于占用）", getattr(exc, "code", None) == 403, getattr(exc, "message", ""))
            leaked = bool(bound_b and exc and bound_b.username in exc.message)
            check("错误信息不含对方账号", not leaked, getattr(exc, "message", ""))
            check("错误信息不含对方企业名", exc is not None and ENT_B not in exc.message, getattr(exc, "message", ""))

            # ---------------------------------------------------------------- 9
            print("\n9) 编辑用户：换绑 / 解绑")
            editable = User.objects.filter(pk=custom.pk).first()
            swapped = account_services.update_user(admin_a, editable, {"employeeId": emp_a3.pk})
            check("换绑成功", swapped.employee_id == emp_a3.pk, str(swapped.employee_id))
            unbound = account_services.update_user(admin_a, swapped, {"employeeId": 0})
            check("解绑成功", not unbound.employee_id, str(unbound.employee_id))
            check("解绑不改账号", unbound.username == "qa_bind_custom", unbound.username)
            try:
                account_services.update_user(admin_a, unbound, {"employeeId": emp_b.pk})
            except ServerException as exc:
                check("换绑跨企业员工 403", exc.code == 403, str(exc.code))
            else:
                check("换绑跨企业员工 403", False, "未拦截")
            try:
                account_services.update_user(admin_a, unbound, {"employeeId": emp_left.pk})
            except ServerException as exc:
                check("换绑离职员工 400", exc.code == 400, str(exc.code))
            else:
                check("换绑离职员工 400", False, "未拦截")

            # --------------------------------------------------------------- 10
            print("\n10) 员工离职：联动禁用其绑定账号")
            rehired = make_employee("QAEMP0008", "待离职员工", dept_a.pk, ENT_A)
            victim, exc = attempt({"employeeId": rehired.pk}, admin_a)
            check("先建号绑定成功", victim is not None, getattr(exc, "message", str(exc)))
            if victim is not None:
                employee_services.update_employee(rehired.pk, {"state": "0"}, ENT_A)
                victim.refresh_from_db()
                check("离职后账号被禁用",
                      victim.is_active is False and victim.work_status == "disabled",
                      f"{victim.is_active}/{victim.work_status}")
                check("绑定关系保留（不自动解绑）",
                      victim.employee_id == rehired.pk, str(victim.employee_id))

            # --------------------------------------------------------------- 11
            print("\n11) 不绑定员工的建号不受影响")
            user, exc = attempt({"username": "qa_bind_free_user", "nickname": "自由建号"}, admin_a)
            check("自由建号 200", user is not None, getattr(exc, "message", str(exc)))
            check("自由建号不绑定员工",
                  user is not None and not user.employee_id, str(user.employee_id if user else ""))

            # --------------------------------------------------------------- 12
            print("\n12) 视图层：HTTP 200 + 业务码 403")
            request = RequestFactory().post(
                "/api/auth/users/",
                data=json.dumps({"employeeId": emp_b.pk}),
                content_type="application/json",
            )
            request.user = admin_a
            response = UserListView.as_view()(request)
            body = json.loads(response.content.decode("utf-8"))
            check("HTTP 200", response.status_code == 200, str(response.status_code))
            check("业务码 403", body.get("code") == 403, str(body.get("code")))
            check("返回明确错误文案", "不属于当前企业" in (body.get("msg") or ""), body.get("msg", ""))

            # --------------------------------------------------------------- 13
            print("\n13) 视图层：PUT 解绑 / 换绑")
            from apps.accounts.views_user import UserDetailView

            target = User.objects.get(pk=custom.pk)
            account_services.update_user(admin_a, target, {"employeeId": emp_a3.pk})
            request = RequestFactory().put(
                f"/api/auth/users/{target.pk}/",
                data=json.dumps({"employeeId": 0}),
                content_type="application/json",
            )
            request.user = admin_a
            response = UserDetailView.as_view()(request, user_id=target.pk)
            body = json.loads(response.content.decode("utf-8"))
            check("解绑返回 200", body.get("code") == 200, body.get("msg", ""))
            target.refresh_from_db()
            check("解绑后数据库已清空", not target.employee_id, str(target.employee_id))

            request = RequestFactory().put(
                f"/api/auth/users/{target.pk}/",
                data=json.dumps({"employeeId": emp_a3.pk}),
                content_type="application/json",
            )
            request.user = admin_a
            response = UserDetailView.as_view()(request, user_id=target.pk)
            body = json.loads(response.content.decode("utf-8"))
            check("换绑返回 200", body.get("code") == 200, body.get("msg", ""))
            target.refresh_from_db()
            check("换绑后数据库已更新", target.employee_id == emp_a3.pk, str(target.employee_id))

            # --------------------------------------------------------------- 14
            print("\n14) 待审核员工：不能绑定")
            emp_pending = make_employee(
                "QAEMP0009", "待审核员工", dept_a.pk, ENT_A, audited=False
            )
            before = User.objects.filter(enterprise_id=ENT_A).count()
            user, exc = attempt({"employeeId": emp_pending.pk}, admin_a)
            check("未审核员工 400",
                  user is None and getattr(exc, "code", None) == 400, getattr(exc, "message", ""))
            check("提示先审核通过",
                  exc is not None and "审核" in exc.message, getattr(exc, "message", ""))
            check("未创建账号", User.objects.filter(enterprise_id=ENT_A).count() == before)

            # --------------------------------------------------------------- 15
            print("\n15) 审核通过后：才能绑定")
            employee_services.audit_employee(emp_pending.pk, admin_a, ENT_A)
            pending_user, exc = attempt({"employeeId": emp_pending.pk}, admin_a)
            check("审核通过后可绑定", pending_user is not None, getattr(exc, "message", str(exc)))
            check("绑定内码已落库",
                  pending_user is not None and pending_user.employee_id == emp_pending.pk,
                  str(pending_user.employee_id if pending_user else ""))

            # --------------------------------------------------------------- 16
            print("\n16) 换绑到未审核员工：拒绝且原绑定不变")
            emp_pending2 = make_employee(
                "QAEMP0010", "待审核员工二", dept_a.pk, ENT_A, audited=False
            )
            try:
                account_services.update_user(admin_a, target, {"employeeId": emp_pending2.pk})
            except ServerException as exc:
                check("换绑未审核员工 400", exc.code == 400, str(exc.code))
                check("提示先审核通过", "审核" in exc.message, exc.message)
            else:
                check("换绑未审核员工 400", False, "未拦截")
            target.refresh_from_db()
            check("换绑被拒后仍绑原员工",
                  target.employee_id == emp_a3.pk, str(target.employee_id))

            # --------------------------------------------------------------- 17
            print("\n17) 反审核已绑定员工：联动禁用账号")
            emp_revoke = make_employee("QAEMP0011", "待反审核员工", dept_a.pk, ENT_A)
            revoke_user, exc = attempt({"employeeId": emp_revoke.pk}, admin_a)
            check("先建号绑定成功", revoke_user is not None, getattr(exc, "message", str(exc)))
            revoked = employee_services.unaudit_employee(emp_revoke.pk, ENT_A)
            check("反审核回报禁用 1 个账号",
                  getattr(revoked, "disabled_users", 0) == 1,
                  str(getattr(revoked, "disabled_users", 0)))
            if revoke_user is not None:
                revoke_user.refresh_from_db()
                check("反审核后账号被禁用",
                      revoke_user.is_active is False and revoke_user.work_status == "disabled",
                      f"{revoke_user.is_active}/{revoke_user.work_status}")
                check("绑定关系保留（不自动解绑）",
                      revoke_user.employee_id == emp_revoke.pk, str(revoke_user.employee_id))

            # --------------------------------------------------------------- 18
            print("\n18) 反审核未绑定员工：不影响任何账号")
            emp_solo = make_employee("QAEMP0012", "未绑定待反审核", dept_a.pk, ENT_A)
            solo = employee_services.unaudit_employee(emp_solo.pk, ENT_A)
            check("无绑定账号时不产生禁用",
                  getattr(solo, "disabled_users", 0) == 0,
                  str(getattr(solo, "disabled_users", 0)))

            # --------------------------------------------------------------- 19
            print("\n19) 被联动禁用的账号：启用被拒 / 重新审核后可启用")
            if revoke_user is not None:
                try:
                    account_services.update_user(admin_a, revoke_user, {"workStatus": "active"})
                except ServerException as exc:
                    check("未审核员工的账号不能启用", exc.code == 400, str(exc.code))
                    check("启用提示与绑定同口径", "审核" in exc.message, exc.message)
                else:
                    check("未审核员工的账号不能启用", False, "未拦截")
                revoke_user.refresh_from_db()
                check("启用被拒后仍是禁用", revoke_user.is_active is False, str(revoke_user.is_active))

                employee_services.audit_employee(emp_revoke.pk, admin_a, ENT_A)
                account_services.update_user(admin_a, revoke_user, {"workStatus": "active"})
                revoke_user.refresh_from_db()
                check("重新审核后可手工启用",
                      revoke_user.is_active is True and revoke_user.work_status == "active",
                      f"{revoke_user.is_active}/{revoke_user.work_status}")

            # --------------------------------------------------------------- 20
            print("\n20) 离职员工的账号：同样不能启用（与反审核同口径）")
            if victim is not None:
                try:
                    account_services.update_user(admin_a, victim, {"workStatus": "active"})
                except ServerException as exc:
                    check("离职员工账号不能启用", exc.code == 400, str(exc.code))
                    check("启用提示含「离职」", "离职" in exc.message, exc.message)
                else:
                    check("离职员工账号不能启用", False, "未拦截")

            # --------------------------------------------------------------- 21
            print("\n21) 批量反审核：逐个联动禁用")
            emp_b1 = make_employee("QAEMP0013", "批量反审核一", dept_a.pk, ENT_A)
            emp_b2 = make_employee("QAEMP0014", "批量反审核二", dept_a.pk, ENT_A)
            bu1, _ = attempt({"employeeId": emp_b1.pk}, admin_a)
            bu2, _ = attempt({"employeeId": emp_b2.pk}, admin_a)
            result = employee_services.unaudit_employees([emp_b1.pk, emp_b2.pk], ENT_A)
            check("批量反审核处理 2 条", result["updated"] == 2, str(result))
            check("回报禁用 2 个账号", result.get("disabledUsers") == 2, str(result))
            if bu1 is not None and bu2 is not None:
                bu1.refresh_from_db()
                bu2.refresh_from_db()
                check("两个账号都被禁用",
                      bu1.is_active is False and bu2.is_active is False,
                      f"{bu1.is_active}/{bu2.is_active}")

            # --------------------------------------------------------------- 22
            print("\n22) 删除员工：连带删除并注销绑定账号")
            from datetime import timedelta

            from apps.system.models import LoginLog

            emp_del = make_employee("QAEMP0015", "待删除员工", dept_a.pk, ENT_A)
            del_user, exc = attempt({"employeeId": emp_del.pk}, admin_a)
            check("删除前绑定成功", del_user is not None, getattr(exc, "message", str(exc)))
            # 造一条「在线」登录日志：删号时必须把会话吊销、日志收尾成「账号注销」
            sid_del = uuid.uuid4().hex
            LoginLog.objects.create(
                user_id=del_user.pk,
                username=del_user.username,
                enterprise_id=ENT_A,
                session_id=sid_del,
                login_at=timezone.now(),
                expires_at=timezone.now() + timedelta(hours=1),
            )
            result = employee_services.delete_employee(emp_del.pk, ENT_A, actor=admin_a)
            check("回报删除 1 个账号",
                  result["deletedUsers"] == 1, str(result))
            check("账号已从库里删除", not User.objects.filter(pk=del_user.pk).exists())
            check("员工档案已删除", not Employee.objects.filter(pk=emp_del.pk).exists())
            log_row = LoginLog.objects.filter(session_id=sid_del).first()
            check("登录日志收尾为「账号注销」",
                  log_row is not None and log_row.logout_type == "deleted"
                  and log_row.logout_at is not None,
                  f"{getattr(log_row, 'logout_type', '无日志')}")

            # --------------------------------------------------------------- 22b
            print("\n22b) 删员工的保护：绑定操作人自己 / 最后一个超管时整体回滚")
            emp_self = make_employee("QAEMP0017", "绑定操作人自己", dept_a.pk, ENT_A)
            account_services.update_user(admin_a, admin_a, {"employeeId": emp_self.pk})
            try:
                employee_services.delete_employee(emp_self.pk, ENT_A, actor=admin_a)
            except ServerException as exc:
                check("删除员工会删到自己 → 拒绝", exc.code == 400, str(exc.code))
                check("提示指向用户管理", "用户管理" in exc.message, exc.message)
            else:
                check("删除员工会删到自己 → 拒绝", False, "未拦截")
            check("员工未被删除（整体回滚）",
                  Employee.objects.filter(pk=emp_self.pk).exists())
            account_services.update_user(admin_a, admin_a, {"employeeId": 0})

            emp_super = make_employee("QAEMP0018", "绑定超管", dept_a.pk, ENT_A)
            super_bound = make_user("qa_bind_super2", "superuser", ENT_A)
            # 管理员不能编辑超管账号，所以由超管本人完成绑定（update_user 允许操作自己）
            account_services.update_user(super_bound, super_bound, {"employeeId": emp_super.pk})
            try:
                employee_services.delete_employee(emp_super.pk, ENT_A, actor=admin_a)
            except ServerException as exc:
                check("超管账号不会被连带删除", exc.code in (400, 403), str(exc.code))
            else:
                check("超管账号不会被连带删除", False, "未拦截")
            check("超管账号仍在", User.objects.filter(pk=super_bound.pk).exists())
            check("超管用例下员工也未删除",
                  Employee.objects.filter(pk=emp_super.pk).exists())

            # --------------------------------------------------------------- 23
            print("\n23) 员工检索：下发可绑状态（前端置灰依据）")
            audited_item = (employee_services.lookup("QAEMP0009", 20, ENT_A) or [{}])[0]
            check("审核通过的员工 bindable=True",
                  audited_item.get("bindable") is True, str(audited_item))
            check("审核通过的员工 audited=True",
                  audited_item.get("audited") is True, str(audited_item))
            pending_item = (employee_services.lookup("QAEMP0010", 20, ENT_A) or [{}])[0]
            check("待审核员工 bindable=False",
                  pending_item.get("bindable") is False, str(pending_item))
            check("待审核原因含「审核」",
                  "审核" in (pending_item.get("bindBlockReason") or ""),
                  str(pending_item.get("bindBlockReason")))
            left_item = (employee_services.lookup("QAEMP0004", 20, ENT_A) or [{}])[0]
            check("离职员工 bindable=False",
                  left_item.get("bindable") is False, str(left_item))

            # --------------------------------------------------------------- 24
            print("\n24) 视图层：反审核提示带上联动禁用数量")
            from apps.employees.views import EmployeeUnauditView

            emp_view = make_employee("QAEMP0016", "视图反审核", dept_a.pk, ENT_A)
            attempt({"employeeId": emp_view.pk}, admin_a)
            request = RequestFactory().post(f"/api/employees/{emp_view.pk}/unaudit/")
            request.user = admin_a
            response = EmployeeUnauditView.as_view()(request, emp_id=str(emp_view.pk))
            body = json.loads(response.content.decode("utf-8"))
            check("HTTP 200", response.status_code == 200, str(response.status_code))
            check("业务码 200", body.get("code") == 200, str(body.get("code")))
            check("提示含「禁用 1 个绑定账号」",
                  "禁用 1 个绑定账号" in (body.get("msg") or ""), body.get("msg", ""))

            # --------------------------------------------------------------- 25
            print("\n25) 视图层：删除员工提示「注销 N 个绑定账号」")
            from apps.employees.views import EmployeeDetailView

            emp_v2 = make_employee("QAEMP0019", "视图删除员工", dept_a.pk, ENT_A)
            attempt({"employeeId": emp_v2.pk}, admin_a)
            request = RequestFactory().delete(f"/api/employees/{emp_v2.pk}/")
            request.user = admin_a
            response = EmployeeDetailView.as_view()(request, emp_id=str(emp_v2.pk))
            body = json.loads(response.content.decode("utf-8"))
            check("HTTP 200", response.status_code == 200, str(response.status_code))
            check("业务码 200", body.get("code") == 200, str(body.get("code")))
            check("提示含注销数量",
                  "注销 1 个绑定账号" in (body.get("msg") or ""), body.get("msg", ""))
            check("返回已删账号名单",
                  (body.get("data") or {}).get("usernames") == ["QAEMP0019"],
                  str(body.get("data")))

            raise Rollback()
    except Rollback:
        pass
    finally:
        account_services._ensure_personal_folder = original_folder

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
