"""锁定权限页（AI 两入口 / 个人文件）的保存与解析回归。

规则：
* **可见即全权**：`/ai/chat`、`/ai/recharge`、`/files/personal` 无论角色怎么配，
  解析时都返回全部动作；
* **不落库**：保存时即便前端/老客户端送上来，也静默丢弃，`T_ROLE_ACTION_SCOPE` 不留记录；
* **回显不出现**：历史遗留记录不下发、不展示为可配置项；
* **界面标记**：候选载荷里这三项带 `locked`（AI 两个入口）或 `exempt`（个人文件），
  前端据此「默认勾选 + 置灰」。

    python manage.py shell -c "exec(open('scripts/check_locked_action_scope.py', encoding='utf-8').read())"
"""
import uuid

from django.db import transaction

from apps.accounts.models import Role, User
from apps.enterprises.models import Enterprise
from apps.menus import role_menu
from apps.menus.models import SCOPE_TYPE_MENU, SCOPE_TYPE_PAGE, Menu, RoleActionScope, TopBar, TopBarItem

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


def rows_of(role) -> set[tuple[str, str]]:
    return set(
        RoleActionScope.objects.filter(role=role).values_list("scope_type", "scope_key")
    )


def main():
    ai_menu = Menu.objects.filter(path="/ai/chat").first()
    files_menu = Menu.objects.filter(path="/files/personal").first()
    if ai_menu is None or files_menu is None:
        print("缺少系统菜单（AI助手 / 文件管理），先跑 seed_menus")
        raise SystemExit(1)

    try:
        with transaction.atomic():
            # 文件管理的自定义导航项按企业归属：这里用当前挂着 /files/code 的企业
            enterprise = Enterprise.objects.get(code="ERP-DEMO")
            # 造一个**本企业的普通文件页顶栏项**（`/files/code`），
            # 用作「非锁定项」的对照组：路径即身份，必须真实存在于该顶栏组内
            files_bar = TopBar.objects.get(code="files-nav")
            TopBarItem.objects.create(
                id=uuid.uuid4().hex, topbar=files_bar, title="代码文件",
                path="/files/code", component="", level=1, sort=9,
                is_system=False, enterprise_id=enterprise.code,
            )
            admin = User(
                id=uuid.uuid4().hex, username="qa_locked_admin", nickname="qa",
                role="admin", enterprise_id=enterprise.code, work_status="active", is_active=True,
            )
            admin.set_unusable_password()
            admin.save()
            role = Role.objects.create(
                name="锁定项角色", code=f"qa-locked-{uuid.uuid4().hex[:8]}",
                enterprise_id=enterprise.code, kind="role", actions="add,edit,delete",
            )

            print("\n1) 保存：锁定项一律不落库")
            saved = role_menu._replace_action_scope(
                role,
                [
                    {"scopeType": "page", "scopeKey": "/ai/chat", "actions": "add,edit"},
                    {"scopeType": "page", "scopeKey": "/ai/recharge", "actions": ""},
                    {"scopeType": "menu", "scopeKey": ai_menu.id, "actions": "add"},
                    {"scopeType": "page", "scopeKey": "/files/personal", "actions": "add"},
                    {"scopeType": "page", "scopeKey": "/files/code", "actions": "add,edit"},
                    {"scopeType": "menu", "scopeKey": files_menu.id, "actions": "add"},
                ],
                [ai_menu, files_menu],
            )
            check("只保存了非锁定项", saved == 1, str(saved))
            check(
                "表里只有普通页面记录",
                rows_of(role) == {(SCOPE_TYPE_PAGE, "/files/code")},
                str(rows_of(role)),
            )

            print("\n2) 解析：锁定页恒为全部动作")
            all_actions = set(role_menu.ACTION_ORDER)
            for path in ("/ai/chat", "/ai/recharge", "/files/personal"):
                got = role_menu.action_list_for(role, path)
                check(f"{path} 返回全部动作", got == all_actions, str(got))
            got = role_menu.action_list_for(role, "/files/code")
            check("普通页仍按配置生效", got == {"add", "edit"}, str(got))

            print("\n3) 回显：历史遗留的锁定项不下发")
            RoleActionScope.objects.create(
                role=role, scope_type=SCOPE_TYPE_PAGE, scope_key="/ai/chat", actions="add"
            )
            mapping = role_menu.action_scope_map([role.id]).get(role.id, [])
            keys = {(row["scopeType"], row["scopeKey"]) for row in mapping}
            check("历史 /ai/chat 记录被过滤", (SCOPE_TYPE_PAGE, "/ai/chat") not in keys, str(keys))
            check("普通页记录仍下发", (SCOPE_TYPE_PAGE, "/files/code") in keys, str(keys))

            print("\n4) 候选载荷：界面标记为锁定 / 恒定")
            payload = role_menu.candidate_payload(viewer=admin)
            ai_row = next((row for row in payload if row["id"] == ai_menu.id), None)
            files_row = next((row for row in payload if row["id"] == files_menu.id), None)
            ai_items = {item["path"]: item for item in (ai_row or {}).get("topbarItems", [])}
            file_items = {item["path"]: item for item in (files_row or {}).get("topbarItems", [])}
            check("智能体标记 locked", (ai_items.get("/ai/chat") or {}).get("locked") is True, str(ai_items.get("/ai/chat")))
            check("充值标记 locked", (ai_items.get("/ai/recharge") or {}).get("locked") is True, str(ai_items.get("/ai/recharge")))
            personal = file_items.get("/files/personal") or {}
            check("个人文件标记 exempt（恒可见、不落库）", personal.get("exempt") is True, str(personal))
            check(
                "普通文件页不锁定",
                (file_items.get("/files/code") or {}).get("locked") is False,
            )

            raise Rollback()
    except Rollback:
        pass

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
