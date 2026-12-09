"""日志权限字段回归：只保留 role（superuser / admin / user），不再有 is_super。

    python manage.py shell -c "exec(open('scripts/check_log_roles.py', encoding='utf-8').read())"
"""
import uuid

from django.db import connection, transaction
from django.utils import timezone

from apps.system import login_logs, operation_logs
from apps.system.models import LoginLog, OperationLog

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


def main():
    try:
        with transaction.atomic():
            ent = f"QA-LOG-{uuid.uuid4().hex[:6]}"
            print("\n1) 表结构：is_super 已删除")
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE COLUMN_NAME='is_super'"
                    " AND TABLE_NAME IN ('T_SYS_LOGIN_LOG','T_SYS_OPERATION_LOG')"
                )
                check("两张日志表都没有 is_super 列", cursor.fetchall() == [])

            print("\n2) 登录日志按权限筛选")
            for role in ("superuser", "admin", "user"):
                LoginLog.objects.create(
                    user_id="", username=f"qa_{role}", nickname=role, enterprise_id=ent,
                    session_id=uuid.uuid4().hex, login_at=timezone.now(), role=role,
                )
            for role in ("superuser", "admin", "user"):
                rows = login_logs.build_queryset(enterprise_id=ent, role=role)
                values = list(rows.values_list("role", flat=True))
                check(f"筛选 {role} 只返回该档", values == [role], str(values))
            all_rows = login_logs.build_queryset(enterprise_id=ent)
            check("不筛选返回全部三档", all_rows.count() == 3, str(all_rows.count()))

            print("\n3) 序列化不再输出 isSuper")
            row = LoginLog.objects.filter(enterprise_id=ent, role="superuser").first()
            payload = login_logs.to_payload(row)
            check("登录日志无 isSuper", "isSuper" not in payload, str(payload.keys()))
            check("登录日志角色标签正确", payload["roleLabel"] == "超级管理员", payload["roleLabel"])

            op = OperationLog.objects.create(
                user_id="", username="qa_admin", nickname="管理员", role="admin",
                enterprise_id=ent, module="用户管理", module_path="/system/user",
                action="edit", result="success", http_status=200, biz_code=200,
            )
            op_payload = operation_logs.to_payload(op)
            check("操作日志无 isSuper", "isSuper" not in op_payload, str(op_payload.keys()))
            check("操作日志角色保留", op_payload["role"] == "admin", op_payload["role"])

            raise Rollback()
    except Rollback:
        pass

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
