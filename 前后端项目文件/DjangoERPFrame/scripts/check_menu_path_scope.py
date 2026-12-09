"""菜单路径唯一性：全库唯一 → (path, enterprise_id) 企业内唯一。

覆盖：
1. 不同企业可使用同一路径（A/B 各建一条成功）；
2. 同企业重复路径 → 400；
3. 自定义菜单占用系统菜单路径 → 400（系统菜单全平台共用）；
4. 空路径（纯分组节点）不受唯一约束限制；
5. 更新菜单时同样按企业判定（改成别家已用路径允许、改成本企业已用路径拒绝）；
6. 库上存在过滤唯一索引 `UQ_MENU_ENT_PATH(path, enterprise_id) WHERE path <> ''`；
7. 角色动作解析按「本企业 + 系统菜单」取菜单，不会命中别家企业的同路径菜单。

    python manage.py shell -c "exec(open('scripts/check_menu_path_scope.py', encoding='utf-8').read())"
"""
import uuid

from django.db import connection, transaction

from apps.accounts.models import Role, User
from apps.common.exceptions import ServerException
from apps.menus import role_menu, services as menu_services
from apps.menus.models import Menu, RoleActionScope
from apps.enterprises.models import Enterprise

ENT_A = "QA-MENU-A"
ENT_B = "QA-MENU-B"
PATH = "/qa/menu-same"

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


def make_user(username, enterprise):
    user = User(
        id=uuid.uuid4().hex,
        username=username,
        nickname=username,
        role="admin",
        enterprise_id=enterprise,
        work_status="active",
        is_active=True,
    )
    user.set_unusable_password()
    user.save()
    return user


def attempt(fn):
    try:
        return fn(), 200
    except ServerException as exc:
        return exc, exc.code


def main():
    try:
        with transaction.atomic():
            Enterprise.objects.create(code=ENT_A, name="菜单路径自检A")
            Enterprise.objects.create(code=ENT_B, name="菜单路径自检B")
            admin_a = make_user("qa_menu_admin_a", ENT_A)
            admin_b = make_user("qa_menu_admin_b", ENT_B)

            print("\n1) 跨企业同路径")
            menu_a, code = attempt(
                lambda: menu_services.create_menu({"name": "路径A", "path": PATH}, admin_a)
            )
            check("A 企业建路径成功", code == 200, str(code))
            menu_b, code = attempt(
                lambda: menu_services.create_menu({"name": "路径B", "path": PATH}, admin_b)
            )
            check("B 企业同路径也成功", code == 200, str(code))
            check(
                "两条记录分属不同企业",
                code == 200 and menu_a.enterprise_id == ENT_A and menu_b.enterprise_id == ENT_B,
            )

            print("\n2) 同企业重复")
            exc, code = attempt(
                lambda: menu_services.create_menu({"name": "重复", "path": PATH}, admin_a)
            )
            check("A 企业重复路径 400", code == 400, str(code))
            check(
                "提示指向本企业菜单",
                exc is not None and "本企业菜单" in getattr(exc, "message", ""),
                getattr(exc, "message", ""),
            )

            print("\n3) 占用系统菜单路径")
            exc, code = attempt(
                lambda: menu_services.create_menu({"name": "假冒首页", "path": "/dashboard"}, admin_a)
            )
            check("自定义菜单占系统路径 400", code == 400, str(code))
            check(
                "提示与系统菜单冲突",
                exc is not None and "系统菜单" in getattr(exc, "message", ""),
                getattr(exc, "message", ""),
            )

            print("\n4) 空路径（分组节点）")
            # 叶子必须有路径；只有「带子项的节点」才允许空路径，空路径不参与唯一约束
            group, code = attempt(
                lambda: menu_services.create_menu({"name": "分组", "path": "/qa/group"}, admin_a)
            )
            check("先建有路径的节点", code == 200, str(code))
            child, code = attempt(
                lambda: menu_services.create_menu(
                    {"name": "子项", "path": "/qa/group/child", "parentId": group.id}, admin_a
                )
            )
            check("节点下建子项成功", code == 200, str(code))
            _, code = attempt(lambda: menu_services.update_menu(group, {"path": ""}, admin_a))
            check("有子项的节点可清空路径", code == 200, str(code))

            print("\n5) 更新菜单同样按企业判定")
            b_only, code = attempt(
                lambda: menu_services.create_menu({"name": "B专属", "path": "/qa/b-only"}, admin_b)
            )
            check("B 建专属路径成功", code == 200, str(code))
            other_a, code = attempt(
                lambda: menu_services.create_menu({"name": "A的另一条", "path": "/qa/a-other"}, admin_a)
            )
            check("A 另建一条成功", code == 200, str(code))
            _, code = attempt(
                lambda: menu_services.update_menu(other_a, {"path": "/qa/b-only"}, admin_a)
            )
            check("改成别家已用路径允许", code == 200, str(code))

            extra, _ = attempt(
                lambda: menu_services.create_menu({"name": "A的第三条", "path": "/qa/a-third"}, admin_a)
            )
            exc, code = attempt(
                lambda: menu_services.update_menu(extra, {"path": PATH}, admin_a)
            )
            check("改成本企业已占用路径 400", code == 400, str(code))

            print("\n6) 库上过滤唯一索引")
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT i.is_unique, i.filter_definition FROM sys.indexes i "
                    "WHERE i.name = 'UQ_MENU_ENT_PATH' AND i.object_id = OBJECT_ID('T_MENU_ITEM')"
                )
                row = cursor.fetchone()
                check("索引存在且唯一", bool(row) and row[0] is True, str(row))
                check("只约束非空路径", bool(row) and "path" in (row[1] or ""), str(row))
                cursor.execute(
                    "SELECT COL_NAME(ic.object_id, ic.column_id) FROM sys.index_columns ic "
                    "JOIN sys.indexes i ON i.object_id = ic.object_id AND i.index_id = ic.index_id "
                    "WHERE i.name = 'UQ_MENU_ENT_PATH' ORDER BY ic.key_ordinal"
                )
                cols = [r[0] for r in cursor.fetchall()]
                check("列顺序为 (path, enterprise_id)", cols == ["path", "enterprise_id"], str(cols))

            print("\n7) 角色动作解析按企业取菜单")
            # 上面 other_a 已改成 PATH（允许：A 内当时只有 menu_a 占用？若被拒则仍是原路径）
            # 为了断言稳定，这里各自重新取一条确定的菜单
            role_a = Role.objects.create(
                name="路径角色A", code="qa-menu-role-a", enterprise_id=ENT_A,
                kind="role", actions="add,edit,delete",
            )
            role_b = Role.objects.create(
                name="路径角色B", code="qa-menu-role-b", enterprise_id=ENT_B,
                kind="role", actions="add,edit,delete",
            )
            RoleActionScope.objects.create(
                role=role_a, scope_type=role_menu.SCOPE_TYPE_MENU,
                scope_key=menu_a.id, actions="add",
            )
            RoleActionScope.objects.create(
                role=role_b, scope_type=role_menu.SCOPE_TYPE_MENU,
                scope_key=menu_b.id, actions="edit",
            )
            actions_a = role_menu.action_list_for(role_a, PATH)
            actions_b = role_menu.action_list_for(role_b, PATH)
            check("A 角色命中 A 企业的菜单配置", actions_a == {"add"}, str(actions_a))
            check("B 角色命中 B 企业的菜单配置", actions_b == {"edit"}, str(actions_b))

            raise Rollback()
    except Rollback:
        pass

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
