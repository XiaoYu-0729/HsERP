"""菜单路径「允许带参数、判定只看路径」的完整链路回归。

覆盖四类参数形态 × 各环节：

* **无参数** `/qa/p-none`、**单参数** `/qa/p-one?a=1`、
  **多参数** `/qa/p-multi?a=1&b=2`、**空参数** `/qa/p-empty?`；
* 环节 1：**保存**（create_menu / 顶栏项）——完整路径原样落库；
* 环节 2：**更新**（update_menu）——参数改动也能落库；
* 环节 3：**跳转/定位**——`selectors.path_only` 截参数；`jumpable_item_paths` 返回纯路径；
  `_assert_path_from_topbar` 按路径部分判定（菜单带参数、顶栏项不带 → 依然算「在组内」）；
* 环节 4：**文件作用域**——`normalize_page` 截参数，带参数页面与不带参数是同一个作用域；
* 环节 5：**权限**——`action_list_for` 用带参数路径也能命中同一页面的配置；
* 环节 6：**唯一性**——`/a` 与 `/a?x=1` 视为同一页面，不能并存。

    python manage.py shell -c "exec(open('scripts/check_menu_path_params.py', encoding='utf-8').read())"
"""
import uuid

from django.db import connection, transaction

from apps.accounts.models import User
from apps.enterprises import services as enterprise_services
from apps.filestore import scopes
from apps.filestore.models import FileScope
from apps.menus import selectors
from apps.menus import services as menu_services
from apps.menus.models import Menu, TopBar

CODE = "QA-PATH-PARAM"
NAME = "路径参数自检"
PASSED = 0
FAILED = 0
CREATED_MENU_IDS: list[str] = []


def check(name, ok, detail=""):
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        FAILED += 1
        print(f"  [FAIL] {name}  {detail}")


def cleanup():
    # 顺序很关键：先断掉菜单 → 顶栏组的外键（T_MENU_ITEM.topbar_id），再删顶栏组 / 菜单，
    # 最后才删企业等独立表；否则直接 DELETE 企业表会撞引用约束。
    with connection.cursor() as c:
        c.execute(
            "UPDATE T_MENU_ITEM SET topbar_id = NULL, topbar_enabled = 0 WHERE ENTERPRISE_ID = %s",
            [CODE],
        )
        c.execute(
            "DELETE FROM T_MENU_TOPBAR_ITEM WHERE TOPBAR_ID IN "
            "(SELECT id FROM T_MENU_TOPBAR WHERE ENTERPRISE_ID = %s)",
            [CODE],
        )
        c.execute("DELETE FROM T_MENU_TOPBAR WHERE ENTERPRISE_ID = %s", [CODE])
        c.execute("DELETE FROM T_MENU_ITEM WHERE ENTERPRISE_ID = %s", [CODE])
        c.execute("DELETE FROM T_FILE_SCOPE WHERE enterprise_id = %s", [CODE])
        c.execute("DELETE FROM T_FILE_PERSONAL WHERE enterprise_code = %s", [CODE])
        c.execute("DELETE FROM T_ACCOUNT_USER WHERE ENTERPRISE_ID = %s", [CODE])
        c.execute("DELETE FROM sys_companyinfo WHERE companyid = %s", [CODE])
    scopes._sync_cache.clear()


CASES = [
    ("无参数", "/qa/p-none", "/qa/p-none"),
    ("单参数", "/qa/p-one?a=1", "/qa/p-one"),
    ("多参数", "/qa/p-multi?a=1&b=2", "/qa/p-multi"),
    ("空参数", "/qa/p-empty?", "/qa/p-empty"),
]


def main():
    print("\n0) 准备企业 + 管理员")
    cleanup()
    enterprise_services.create_enterprise({"code": CODE, "name": NAME})
    user = User(
        id=uuid.uuid4().hex, username="qa_path_param", nickname="参数自检",
        role="admin", enterprise_id=CODE, work_status="active", is_active=True,
    )
    user.set_unusable_password()
    user.save()

    print("\n1) 保存：完整路径（含参数）原样落库")
    created: dict[str, Menu] = {}
    for label, stored, _base in CASES:
        m = menu_services.create_menu(
            {"name": f"{label}页", "path": stored, "component": "file-manage"}, user
        )
        created[label] = m
        check(f"{label} 保存后路径不变", m.path == stored, repr(m.path))

    print("\n2) 更新：改参数也能落库")
    target = created["单参数"]
    menu_services.update_menu(Menu.objects.get(pk=target.pk), {"path": "/qa/p-one?a=2&c=3"}, user)
    refreshed = Menu.objects.get(pk=target.pk)
    check("更新后为新参数", refreshed.path == "/qa/p-one?a=2&c=3", refreshed.path)

    print("\n3) 定位 / 跳转：统一截取 ? 前的路径")
    for label, stored, base in CASES:
        check(f"{label} path_only 截取正确", selectors.path_only(stored) == base, selectors.path_only(stored))
    check("带尾斜杠也归一到同一路径", selectors.path_only("/a/b/") == "/a/b", selectors.path_only("/a/b/"))
    check("根路径不受影响", selectors.path_only("/") == "/", selectors.path_only("/"))

    print("\n4) 顶栏项：jumpable_item_paths 返回纯路径")
    # ⚠ 顶栏项必须用**与菜单不重合**的路径前缀（`/qa/tb-*`）：
    #   2026-12-08 起「顶栏项不得与未启用顶栏的侧边栏菜单同路径」（双向拦截），
    #   而上面 1) 已经在 `/qa/p-*` 建了菜单，这里再用同一路径会直接被拒。
    bar = menu_services.create_topbar({"name": "参数顶栏", "code": "qa-path-param-bar"}, user)
    menu_services.replace_topbar_items(
        bar,
        [
            {"title": "无参", "path": "/qa/tb-none"},
            {"title": "单参", "path": "/qa/tb-one?from=bar"},
            {"title": "多参", "path": "/qa/tb-multi?x=1&y=2"},
        ],
        actor=user,
    )
    bar.refresh_from_db()
    jumpable = selectors.jumpable_item_paths(bar.items.all())
    check("顶栏项路径已截参数", jumpable == ["/qa/tb-none", "/qa/tb-one", "/qa/tb-multi"], str(jumpable))

    print("\n5) 保存校验：菜单带参数、顶栏项不带 → 仍算在组内")
    try:
        # 新路径 `/qa/p-bind`，顶栏项里配的是不带参数的 `/qa/p-bind`
        # 顶栏项用 `/qa/tb-*` 前缀：`/qa/p-*` 已经被 1) 的菜单占用，
        # 按 2026-12-08 的双向拦截规则不能再共用同一路径部分。
        menu_services.replace_topbar_items(
            bar,
            [
                {"title": "无参", "path": "/qa/tb-none"},
                {"title": "绑定页", "path": "/qa/tb-bind"},
            ],
            actor=user,
        )
        m = menu_services.create_menu(
            {
                "name": "带参模块", "path": "/qa/tb-bind?tab=9", "component": "",
                "topbarEnabled": True, "topbarId": bar.id,
            },
            user,
        )
        check("带参数菜单可绑定顶栏（按路径部分判定）", m.topbar_id == bar.id, str(m.topbar_id))
        CREATED_MENU_IDS.append(m.id)
    except Exception as exc:  # noqa: BLE001
        check("带参数菜单可绑定顶栏（按路径部分判定）", False, str(exc)[:80])

    print("\n6) 文件作用域：带参数与不带参数是同一个作用域")
    check(
        "normalize_page 截掉参数",
        scopes.normalize_page("/qa/p-multi?a=1&b=2") == "/qa/p-multi",
        scopes.normalize_page("/qa/p-multi?a=1&b=2"),
    )
    scope_paths = set(FileScope.objects.filter(enterprise_id=CODE).values_list("path", flat=True))
    check("作用域库里没有带参数的记录", not any("?" in p for p in scope_paths), str(sorted(scope_paths)))

    print("\n7) 唯一性：路径相同但参数集合不同的路由**允许共存**")
    # `/a`、`/a?x=1`、`/a?x=1&y=2` 是三条不同路由，可以并存
    try:
        m_none = menu_services.create_menu(
            {"name": "共存-无参", "path": "/qa/co-exist", "component": "profile"}, user
        )
        m_one = menu_services.create_menu(
            {"name": "共存-单参", "path": "/qa/co-exist?x=1", "component": "profile"}, user
        )
        m_two = menu_services.create_menu(
            {"name": "共存-多参", "path": "/qa/co-exist?x=1&y=2", "component": "profile"}, user
        )
        check(
            "无参 / 单参 / 多参三条路由并存",
            all(m.path for m in (m_none, m_one, m_two)),
            f"{m_none.path} | {m_one.path} | {m_two.path}",
        )
        CREATED_MENU_IDS.extend([m_none.id, m_one.id, m_two.id])
    except Exception as exc:  # noqa: BLE001
        check("无参 / 单参 / 多参三条路由并存", False, str(exc)[:80])

    print("\n7.1) 唯一性（完整路由口径）：顺序无关、值相同才算重复；值/组合不同应放行")
    # 拒绝：完整路由完全相同（参数顺序无关、空参数=无参数、尾斜杠归一）
    dup_cases = [
        ("参数顺序颠倒（与 /qa/co-exist?x=1&y=2 相同）", "/qa/co-exist?y=2&x=1"),
        ("空参数（与 /qa/co-exist 相同）", "/qa/co-exist?"),
        ("末尾斜杠（与 /qa/co-exist 相同）", "/qa/co-exist/"),
    ]
    for label, dup_path in dup_cases:
        try:
            menu_services.create_menu({"name": "重复页", "path": dup_path, "component": ""}, user)
            check(f"{label} 被拒绝", False, "居然保存成功了")
        except Exception as exc:  # noqa: BLE001
            check(f"{label} 被拒绝", "重复" in str(exc) or "等价" in str(exc), str(exc)[:60])

    # 允许：参数值不同 / 参数组合不同 —— 2026-12-08 与顶栏口径统一后放行
    allow_cases = [
        ("取值不同但参数名相同（与 /qa/co-exist?x=1 不同）", "/qa/co-exist?x=999"),
        ("同名参数重复（键值对为 x=1,x=2，与 {x=1} 不同）", "/qa/co-exist?x=1&x=2"),
        ("参数组合不同（多一个参数）", "/qa/co-exist?x=1&z=9"),
    ]
    allowed_ids = []
    for label, ok_path in allow_cases:
        try:
            m = menu_services.create_menu({"name": f"允许-{label[:6]}", "path": ok_path, "component": ""}, user)
            check(f"{label} → 允许", True)
            allowed_ids.append(m)
        except Exception as exc:  # noqa: BLE001
            check(f"{label} → 允许", False, str(exc)[:60])
    for m in allowed_ids:
        menu_services.delete_menu(m, user)

    print("\n7.2) 顶栏导航项：按 (路径部分, 参数键值对) 判重 —— 参数名可同、**参数值不可同**")
    from apps.menus.models import TopBar, TopBarItem

    bar = menu_services.create_topbar({"name": "路径参数顶栏", "code": f"qa-path-{uuid.uuid4().hex[:6]}"}, user)
    try:
        # 允许：参数集合或取值不同
        menu_services.replace_topbar_items(
            bar,
            [
                {"title": "A", "path": "/qa/bar-uniq"},
                {"title": "B", "path": "/qa/bar-uniq?x=1"},
                {"title": "C", "path": "/qa/bar-uniq?x=2"},
                {"title": "D", "path": "/qa/bar-uniq?x=1&y=2"},
            ],
            actor=user,
        )
        check(
            "顶栏项：参数集合/取值不同可共存",
            TopBarItem.objects.filter(topbar=bar).count() == 4,
            str(TopBarItem.objects.filter(topbar=bar).count()),
        )
    except Exception as exc:  # noqa: BLE001
        check("顶栏项：参数集合/取值不同可共存", False, str(exc)[:70])

    bar_base = [
        {"title": "A", "path": "/qa/bar-uniq"},
        {"title": "B", "path": "/qa/bar-uniq?x=1"},
        {"title": "D", "path": "/qa/bar-uniq?x=1&y=2"},
    ]
    bar_dup_cases = [
        ("参数值完全相同（?x=1&y=2 再写一次）", "/qa/bar-uniq?x=1&y=2"),
        ("顺序颠倒但值相同（?y=2&x=1）", "/qa/bar-uniq?y=2&x=1"),
        ("双 & 但值相同（?x=1&&y=2）", "/qa/bar-uniq?x=1&&y=2"),
        ("空参数（与无参 /qa/bar-uniq 重复）", "/qa/bar-uniq?"),
        ("末尾斜杠（与无参 /qa/bar-uniq 重复）", "/qa/bar-uniq/"),
        ("同名同值单参（?x=1 再写一次）", "/qa/bar-uniq?x=1"),
    ]
    for label, dup_path in bar_dup_cases:
        try:
            menu_services.replace_topbar_items(
                bar, bar_base + [{"title": "X", "path": dup_path}], actor=user
            )
            check(f"顶栏项：{label} → 被拒绝", False, "居然保存成功了")
        except Exception as exc:  # noqa: BLE001
            check(f"顶栏项：{label} → 被拒绝", "重复" in str(exc) or "等价" in str(exc), str(exc)[:55])

    # 同一次提交里写两个重复路由：库里还没有，靠提交内 seen_paths 比对
    try:
        bar2 = menu_services.create_topbar(
            {"name": "路径参数顶栏2", "code": f"qa-path2-{uuid.uuid4().hex[:6]}"}, user
        )
        menu_services.replace_topbar_items(
            bar2,
            [
                {"title": "A", "path": "/qa/bar-uniq2"},
                {"title": "B", "path": "/qa/bar-uniq2?x=1&y=2"},
                {"title": "C", "path": "/qa/bar-uniq2?y=2&x=1"},
            ],
            actor=user,
        )
        check("顶栏项：同一次提交内写两个重复路由 → 被拒绝", False, "居然保存成功了")
    except Exception as exc:  # noqa: BLE001
        check("顶栏项：同一次提交内写两个重复路由 → 被拒绝", "重复" in str(exc), str(exc)[:55])

    # ★ 跨顶栏组：同一条带参路由不能出现在两个组里（本次修复的核心）
    try:
        bar3 = menu_services.create_topbar(
            {"name": "路径参数顶栏3", "code": f"qa-path3-{uuid.uuid4().hex[:6]}"}, user
        )
        menu_services.replace_topbar_items(
            bar3, [{"title": "X", "path": "/qa/bar-uniq?x=1&y=2"}], actor=user
        )
        check("顶栏项：跨组写完全相同的路由 → 被拒绝", False, "居然保存成功了")
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        check(
            "顶栏项：跨组写完全相同的路由 → 被拒绝",
            "重复" in msg and "qa-path-" in msg,
            msg[:70],
        )

    # 跨组用**不同参数值**是允许的（参数名可相同）
    try:
        bar3 = menu_services.create_topbar(
            {"name": "路径参数顶栏3b", "code": f"qa-path3b-{uuid.uuid4().hex[:6]}"}, user
        )
        menu_services.replace_topbar_items(
            bar3, [{"title": "X", "path": "/qa/bar-uniq?x=1&y=99"}], actor=user
        )
        check(
            "顶栏项：跨组用不同参数值 → 允许",
            TopBarItem.objects.filter(topbar=bar3).count() == 1,
        )
    except Exception as exc:  # noqa: BLE001
        check("顶栏项：跨组用不同参数值 → 允许", False, str(exc)[:70])

    # 编辑已入库的项（原样保存 / 只改标题 / 改参数值）不能被自己的旧记录误伤
    try:
        before = [
            {"id": str(t.id), "title": t.title, "path": t.path, "icon": t.icon,
             "component": t.component, "isSystem": t.is_system, "children": []}
            for t in TopBarItem.objects.filter(topbar=bar, is_system=False).order_by("sort")
        ]
        menu_services.replace_topbar_items(bar, before, actor=user)
        check("顶栏项：原样重存不误报重复", True)
    except Exception as exc:  # noqa: BLE001
        check("顶栏项：原样重存不误报重复", False, str(exc)[:70])

    try:
        renamed = [
            {**it, "title": (it["title"] + "-改名")} if it["path"] == "/qa/bar-uniq?x=1" else it
            for it in before
        ]
        menu_services.replace_topbar_items(bar, renamed, actor=user)
        check("顶栏项：只改标题不误报重复", True)
    except Exception as exc:  # noqa: BLE001
        check("顶栏项：只改标题不误报重复", False, str(exc)[:70])

    try:
        repathed = [
            {**it, "path": "/qa/bar-uniq?x=1&y=777"} if it["path"] == "/qa/bar-uniq?x=1&y=2" else it
            for it in before
        ]
        menu_services.replace_topbar_items(bar, repathed, actor=user)
        check("顶栏项：改参数值不误报重复", True)
    except Exception as exc:  # noqa: BLE001
        check("顶栏项：改参数值不误报重复", False, str(exc)[:70])

    print("\n2.2) 侧边栏(未启用顶栏) 与顶栏隔离：仅**路径部分完全相同**才拒，父子路径与参数差异均放行")
    _sbar = menu_services.create_topbar(
        {"name": "占用测试组", "code": f"qa-taken-{uuid.uuid4().hex[:6]}"}, user
    )
    try:
        menu_services.replace_topbar_items(
            _sbar, [{"title": "顶栏页", "path": "/qa/taken?y=2&x=2", "component": "demo-form"}], actor=user
        )
        # 拒绝：同基础路径（含参数不同、无参、子路径）
        for _p in [
            "/qa/taken?y=2&x=2",   # 一字不差
            "/qa/taken?x=2&y=2",   # 参数顺序颠倒
            "/qa/taken?x=4",       # 值不同 —— 新规则也拒
            "/qa/taken?x=4&y=3",   # 组合不同 —— 新规则也拒
            "/qa/taken",           # 无参
        ]:
            try:
                _m = menu_services.create_menu({"name": f"冲突{_p}", "path": _p, "component": ""}, user)
                check(f"侧边栏占用顶栏路径 {_p} → 被拒绝", False, "居然创建成功")
                menu_services.delete_menu(_m, user)
            except Exception as exc:  # noqa: BLE001
                check(f"侧边栏占用顶栏路径 {_p} → 被拒绝", "冲突" in str(exc), str(exc)[:50])

        # 允许：全新且不构成前缀关系的路径（含同前缀但不同路径段的 /qa/taken2）
        _ok_ids = []
        for _p in ["/qa/taken-free", "/qa/taken2", "/qa/taken/sub", "/qa/taken/sub/deep"]:
            try:
                _m = menu_services.create_menu({"name": f"允许{_p}", "path": _p, "component": ""}, user)
                check(f"侧边栏使用独立路径 {_p} → 允许", True)
                _ok_ids.append(_m)
            except Exception as exc:  # noqa: BLE001
                check(f"侧边栏使用独立路径 {_p} → 允许", False, str(exc)[:60])
        for _m in _ok_ids:
            menu_services.delete_menu(_m, user)

        # **绑定**该顶栏组后复用组内路由 → 允许（唯一合法的复用方式）
        try:
            _b = menu_services.create_menu(
                {
                    "name": "绑定复用",
                    "path": "/qa/taken?x=9",
                    "component": "demo-form",
                    "topbarEnabled": True,
                    "topbarId": str(_sbar.id),
                },
                user,
            )
            check("绑定顶栏后复用组内路由 → 允许", True)
            menu_services.delete_menu(_b, user)
        except Exception as exc:  # noqa: BLE001
            check("绑定顶栏后复用组内路由 → 允许", False, str(exc)[:70])
    finally:
        menu_services.delete_topbar(_sbar, user)

    # 反向前缀：顶栏是子路径、侧边栏填父路径 → 同样拒绝
    _sbar2 = menu_services.create_topbar(
        {"name": "反向前缀组", "code": f"qa-pfx-{uuid.uuid4().hex[:6]}"}, user
    )
    try:
        menu_services.replace_topbar_items(
            _sbar2, [{"title": "深页", "path": "/qa/deep/a/b?k=1", "component": "demo-form"}], actor=user
        )
        # 父路径与顶栏的 `/qa/deep/a/b` 是**不同页面** → 允许
        for _p in ["/qa/deep", "/qa/deep/a"]:
            try:
                _m = menu_services.create_menu({"name": f"父{_p}", "path": _p, "component": ""}, user)
                check(f"侧边栏填顶栏的父路径 {_p} → 允许（不同路径）", True)
                menu_services.delete_menu(_m, user)
            except Exception as exc:  # noqa: BLE001
                check(f"侧边栏填顶栏的父路径 {_p} → 允许（不同路径）", False, str(exc)[:50])
        # 路径部分完全相同 → 拒绝
        for _p in ["/qa/deep/a/b", "/qa/deep/a/b?z=9"]:
            try:
                _m = menu_services.create_menu({"name": f"同{_p}", "path": _p, "component": ""}, user)
                check(f"侧边栏填顶栏同路径 {_p} → 被拒绝", False, "居然创建成功")
                menu_services.delete_menu(_m, user)
            except Exception as exc:  # noqa: BLE001
                check(f"侧边栏填顶栏同路径 {_p} → 被拒绝", "冲突" in str(exc), str(exc)[:50])
    finally:
        menu_services.delete_topbar(_sbar2, user)

    print("\n2.3) 对称拦截：顶栏项不得与**未启用顶栏**的侧边栏菜单同路径（启用顶栏的菜单豁免）")
    try:
        _sm = menu_services.create_menu({"name": "对称侧栏", "path": "/qa/sym/a?p=1"}, user)
        _sbar3 = menu_services.create_topbar(
            {"name": "对称组", "code": f"qa-sym-{uuid.uuid4().hex[:6]}"}, user
        )
        # 拒绝：路径部分相同（参数不同也算）
        for _p in ["/qa/sym/a?q=2", "/qa/sym/a"]:
            try:
                menu_services.replace_topbar_items(
                    _sbar3, [{"title": "s", "path": _p, "component": "demo-form"}], actor=user
                )
                check(f"顶栏项填侧边栏已有路径 {_p} → 被拒绝", False, "居然创建成功")
            except Exception as exc:  # noqa: BLE001
                check(f"顶栏项填侧边栏已有路径 {_p} → 被拒绝", "冲突" in str(exc), str(exc)[:50])
        # 允许：不同路径（含子路径）
        for _p in ["/qa/sym/a/b", "/qa/sym/z"]:
            try:
                menu_services.replace_topbar_items(
                    _sbar3, [{"title": "s", "path": _p, "component": "demo-form"}], actor=user
                )
                check(f"顶栏项使用独立路径 {_p} → 允许", True)
            except Exception as exc:  # noqa: BLE001
                check(f"顶栏项使用独立路径 {_p} → 允许", False, str(exc)[:50])

        # 豁免：启用顶栏的菜单（启动顶栏的入口）允许与顶栏项同路径
        menu_services.replace_topbar_items(
            _sbar3, [{"title": "落地", "path": "/qa/sym/entry", "component": "demo-form"}], actor=user
        )
        try:
            _em = menu_services.create_menu(
                {
                    "name": "启动菜单", "path": "/qa/sym/entry", "component": "demo-form",
                    "topbarEnabled": True, "topbarId": str(_sbar3.id),
                },
                user,
            )
            check("启用顶栏的菜单可与顶栏项同路径（豁免）", True)
            menu_services.delete_menu(_em, user)
        except Exception as exc:  # noqa: BLE001
            check("启用顶栏的菜单可与顶栏项同路径（豁免）", False, str(exc)[:70])

        menu_services.delete_menu(_sm, user)
        menu_services.delete_topbar(_sbar3, user)
    except Exception as exc:  # noqa: BLE001
        check("对称拦截整体执行", False, str(exc)[:90])

    print("\n7.2b) 视图跨顶栏组同步：一组改视图，其它组同基础路径的项也要跟着变")
    from apps.menus.models import TopBarItem as _TBI

    try:
        _barA = menu_services.create_topbar(
            {"name": "跨组A", "code": f"qa-syncA-{uuid.uuid4().hex[:6]}"}, user
        )
        _barB = menu_services.create_topbar(
            {"name": "跨组B", "code": f"qa-syncB-{uuid.uuid4().hex[:6]}"}, user
        )
        # A 组：/qa/sync 与 /qa/sync?x=1（同基础路径，两个入口）
        menu_services.replace_topbar_items(
            _barA,
            [
                {"title": "A1", "path": "/qa/sync", "component": "demo-form"},
                {"title": "A2", "path": "/qa/sync?x=1", "component": "demo-form"},
            ],
            actor=user,
        )
        # B 组：/qa/sync?y=1&x=2（同基础路径，不同参数）
        menu_services.replace_topbar_items(
            _barB, [{"title": "B1", "path": "/qa/sync?y=1&x=2", "component": "demo-form"}], actor=user
        )
        comps = list(
            _TBI.objects.filter(path__startswith="/qa/sync").values_list("path", "component")
        )
        check(
            "跨组同步：三个入口初始视图一致",
            len(comps) == 3 and all(c == "demo-form" for _, c in comps),
            str(comps),
        )

        # 在 A 组把 /qa/sync 改成 demo-table → B 组的 /qa/sync?y=1&x=2 必须一起变
        menu_services.replace_topbar_items(
            _barA,
            [
                {"title": "A1", "path": "/qa/sync", "component": "demo-table"},
                {"title": "A2", "path": "/qa/sync?x=1", "component": "demo-table"},
            ],
            actor=user,
        )
        comps = dict(
            _TBI.objects.filter(path__startswith="/qa/sync").values_list("path", "component")
        )
        check(
            "跨组同步：A 组改成 demo-table，B 组同路径项同步",
            comps.get("/qa/sync?y=1&x=2") == "demo-table",
            str(comps),
        )
        check(
            "跨组同步：A 组内同路径两入口也一致",
            comps.get("/qa/sync") == "demo-table" and comps.get("/qa/sync?x=1") == "demo-table",
            str(comps),
        )

        # 不同基础路径不能被误同步
        menu_services.replace_topbar_items(
            _barB,
            [
                {"title": "B1", "path": "/qa/sync?y=1&x=2"},
                {"title": "B2", "path": "/qa/other-path", "component": "demo-form"},
            ],
            actor=user,
        )
        other_comp = _TBI.objects.filter(path="/qa/other-path").values_list("component", flat=True).first()
        check("跨组同步：不同基础路径不被误同步", other_comp == "demo-form", repr(other_comp))
    except Exception as exc:  # noqa: BLE001
        check("跨组同步：整体执行", False, str(exc)[:90])

    print("\n7.2c) 视图联动：顶栏与侧边栏**两条独立通道**、各自限企业、新增不可自选")
    from apps.menus.models import TopBarItem as _T2, TopBar as _TB2, Menu as _M2

    try:
        # ── A. 顶栏通道：只联动顶栏项（跨组），不碰侧边栏 ──
        _lb1 = menu_services.create_topbar(
            {"name": "顶栏联1", "code": f"qa-tl1-{uuid.uuid4().hex[:6]}"}, user
        )
        _lb2 = menu_services.create_topbar(
            {"name": "顶栏联2", "code": f"qa-tl2-{uuid.uuid4().hex[:6]}"}, user
        )
        menu_services.replace_topbar_items(
            _lb1, [{"title": "t1", "path": "/qa/tb/p?x=2", "component": "demo-form"}], actor=user
        )
        menu_services.replace_topbar_items(
            _lb2, [{"title": "t2", "path": "/qa/tb/p?y=2", "component": "demo-form"}], actor=user
        )
        # 侧边栏用**独立路径**（不能与顶栏共用 /qa/tb/p）
        _lm1 = menu_services.create_menu({"name": "sm1", "path": "/qa/mn/p?y=5"}, user)
        _lm2 = menu_services.create_menu({"name": "sm2", "path": "/qa/mn/p?k=5"}, user)

        menu_services.replace_topbar_items(
            _lb1, [{"title": "t1", "path": "/qa/tb/p?x=2", "component": "demo-table"}], actor=user
        )
        _t = dict(_T2.objects.filter(path__startswith="/qa/tb/p").values_list("title", "component"))
        check("顶栏改视图：本组同步", _t.get("t1") == "demo-table", repr(_t.get("t1")))
        check("顶栏改视图：跨组同步", _t.get("t2") == "demo-table", repr(_t.get("t2")))
        _mn_after = list(_M2.objects.filter(path__startswith="/qa/mn/p").values_list("component", flat=True))
        check("顶栏改视图：**不影响侧边栏**", all((c or "") == "" for c in _mn_after), repr(_mn_after))

        # ── B. 侧边栏通道：只联动侧边栏菜单，不碰顶栏 ──
        menu_services.update_menu(_lm1, {"component": "profile"}, user)
        _m = dict(_M2.objects.filter(path__startswith="/qa/mn/p").values_list("name", "component"))
        check("侧边栏改视图：同路径菜单同步", _m.get("sm1") == "profile" and _m.get("sm2") == "profile", repr(_m))
        _t2_after = list(_T2.objects.filter(path__startswith="/qa/tb/p").values_list("component", flat=True))
        check("侧边栏改视图：**不影响顶栏**", all(c == "demo-table" for c in _t2_after), repr(_t2_after))

        # ── C. 新增：同路由已有未启用顶栏的菜单 → 强制跟随（锁定）──
        _lm3 = menu_services.create_menu(
            {"name": "sm3", "path": "/qa/mn/p?z=1", "component": "demo-table"}, user
        )
        check("新增：同路由已存在 → 强制跟随已有 profile", _lm3.component == "profile", repr(_lm3.component))

        # ── D. 企业隔离 ──
        _b1 = _TB2.objects.create(
            id=uuid.uuid4().hex, name="隔离E1", code=f"iso1-{uuid.uuid4().hex[:5]}",
            enterprise_id="ENT-ISO-1", is_system=False,
        )
        _b2 = _TB2.objects.create(
            id=uuid.uuid4().hex, name="隔离E2", code=f"iso2-{uuid.uuid4().hex[:5]}",
            enterprise_id="ENT-ISO-2", is_system=False,
        )
        _T2.objects.create(
            id=uuid.uuid4().hex, topbar=_b1, level=1, sort=1, title="E1项",
            path="/qa/iso?x=1", component="demo-form", is_system=False, enterprise_id="ENT-ISO-1",
        )
        _T2.objects.create(
            id=uuid.uuid4().hex, topbar=_b2, level=1, sort=1, title="E2项",
            path="/qa/iso?x=2", component="demo-table", is_system=False, enterprise_id="ENT-ISO-2",
        )
        menu_services.sync_views_by_path({"/qa/iso"}, "profile", "ENT-ISO-1", scope="topbar")
        _e1 = _T2.objects.filter(topbar=_b1).values_list("component", flat=True).first()
        _e2 = _T2.objects.filter(topbar=_b2).values_list("component", flat=True).first()
        check("联动限定企业：本企业被更新", _e1 == "profile", repr(_e1))
        check("联动限定企业：别企业不受影响", _e2 == "demo-table", repr(_e2))

        _T2.objects.filter(topbar__in=[_b1, _b2]).delete()
        _b1.delete()
        _b2.delete()
        for _mm in [_lm1, _lm2, _lm3]:
            menu_services.delete_menu(_mm, user)
        menu_services.delete_topbar(_lb1, user)
        menu_services.delete_topbar(_lb2, user)
    except Exception as exc:  # noqa: BLE001
        check("视图联动整体执行", False, str(exc)[:100])

    print("\n7.2d) 侧边栏视图约束：新增可自选、同路由锁定、编辑全解锁并同步同路由")
    try:
        # ① 全新路由 → 新增可选
        _n0 = menu_services.create_menu({"name": "n0", "path": "/qa/cse", "component": "demo-form"}, user)
        check("新增（全新路由）可自选视图", _n0.component == "demo-form", repr(_n0.component))
        # ② 同路由（参数不同）→ 强制跟随
        _n1 = menu_services.create_menu({"name": "n1", "path": "/qa/cse?x=1", "component": "demo-table"}, user)
        check("新增（同路由 ?x=1）强制跟随", _n1.component == "demo-form", repr(_n1.component))
        _n2 = menu_services.create_menu({"name": "n2", "path": "/qa/cse?y=1", "component": ""}, user)
        check("新增（同路由 ?y=1）强制跟随", _n2.component == "demo-form", repr(_n2.component))
        # ③ 不同路由 → 仍可自选
        _n3 = menu_services.create_menu({"name": "n3", "path": "/qa/cse-other", "component": "demo-table"}, user)
        check("新增（不同路由）仍可自选", _n3.component == "demo-table", repr(_n3.component))
        # ④ 编辑任一 → 同路由全同步
        menu_services.update_menu(_n2, {"component": "profile"}, user)
        _all = dict(Menu.objects.filter(path__startswith="/qa/cse").values_list("path", "component"))
        check(
            "编辑 /qa/cse?y=1 → 同路由全部同步为 profile",
            all(_all.get(p) == "profile" for p in ["/qa/cse", "/qa/cse?x=1", "/qa/cse?y=1"]),
            str(_all),
        )
        check("编辑不跨路由（/qa/cse-other 不变）", _all.get("/qa/cse-other") == "demo-table", str(_all.get("/qa/cse-other")))
        for _x in [_n0, _n1, _n2, _n3]:
            menu_services.delete_menu(_x, user)
    except Exception as exc:  # noqa: BLE001
        check("侧边栏视图约束整体执行", False, str(exc)[:100])

    print("\n7.3) 页面视图自动继承：/a 配了视图，/a?... 未填则自动填成与 /a 一致")
    base_menu = Menu.objects.get(pk=m_none.pk)
    one_menu = Menu.objects.get(pk=m_one.pk)
    two_menu = Menu.objects.get(pk=m_two.pk)
    check("/a?x=1 继承 /a 的视图", one_menu.component == base_menu.component, repr(one_menu.component))
    check("/a?x=1&y=2 继承 /a 的视图", two_menu.component == base_menu.component, repr(two_menu.component))
    # ★ 2026-12-08 规则：**新增**时若同路由已有未启用顶栏的菜单 → 强制跟随它
    #   （`/qa/co-exist?z=1` 与 `/qa/co-exist` 同路由，忽略参数差异）。
    explicit = menu_services.create_menu(
        {"name": "显式视图", "path": "/qa/co-exist?z=1", "component": "profile"}, user
    )
    check(
        "新增：同路由已存在 → 忽略传入视图，跟随已有",
        explicit.component == base_menu.component,
        f"期望 {base_menu.component!r}，实际 {explicit.component!r}",
    )
    # 编辑时才允许改：改完应落到本菜单
    menu_services.update_menu(explicit, {"component": "profile"}, user)
    explicit.refresh_from_db()
    check("编辑时可更换视图", explicit.component == "profile", repr(explicit.component))
    CREATED_MENU_IDS.append(explicit.id)

    print("\n8) 权限：带参数路径命中同一页面配置")
    # 页面级权限 key 也是「路径部分」：先用纯路径写一条，再用带参数的路径读
    from apps.accounts.models import Role
    from apps.menus import role_menu
    from apps.menus.models import RoleActionScope

    role = Role.objects.create(
        name="参数权限", code=f"qa-path-{uuid.uuid4().hex[:8]}",
        enterprise_id=CODE, kind="role", actions="add",
    )
    RoleActionScope.objects.create(
        role=role, scope_type="page", scope_key="/qa/p-none", actions="add,edit"
    )
    got_plain = role_menu.action_list_for(role, "/qa/p-none")
    got_param = role_menu.action_list_for(role, "/qa/p-none?x=1&y=2")
    check("无参数路径命中配置", got_plain == {"add", "edit"}, str(got_plain))
    check("带参数路径命中同一配置", got_param == {"add", "edit"}, str(got_param))
    role.delete()

    print("\n9) 清理")
    for m in Menu.objects.filter(enterprise_id=CODE):
        try:
            menu_services.delete_menu(m, user)
        except Exception:  # noqa: BLE001
            pass
    for b in TopBar.objects.filter(enterprise_id=CODE):
        try:
            menu_services.delete_topbar(b, user)
        except Exception:  # noqa: BLE001
            pass
    cleanup()
    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    if FAILED:
        raise SystemExit(1)


main()
