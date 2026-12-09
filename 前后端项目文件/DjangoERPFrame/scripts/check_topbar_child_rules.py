"""顶栏导航项「添加子菜单」规则自检（三类菜单项的判定 + 边界）。

用法::

    ./.venv/Scripts/python.exe scripts/check_topbar_child_rules.py

规则（与前端 ``TopbarDialog.canAddChild`` 同一口径，后端实现见
``apps/menus/services.py::_assert_child_rules``）：

==============  ====================================  ========
类型            判定依据                              可加子级
==============  ====================================  ========
系统节点项      ``is_system=True`` 且 ``path`` 留空   ✅
自定义菜单项    ``is_system=False``（叶子/节点均可）  ✅
系统菜单项      ``is_system=True`` 且 ``path`` 非空   ❌
==============  ====================================  ========

边界：类型识别异常（请求带 id 但库里没有这条记录）→ 400；层级超过三级 → 400。

脚本会临时创建「系统节点项」做正向验证，结束时把系统顶栏与示例导航还原成原结构，
不残留任何测试数据；任一断言失败返回非 0。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from apps.common.exceptions import BadRequest  # noqa: E402
from apps.menus import services  # noqa: E402
from apps.menus.models import TopBar, TopBarItem  # noqa: E402

# 示例导航（demo-nav）的原始结构：用于还原，不依赖运行时的 id
ORIGINAL_FREE_ITEMS = [
    {"title": "表单示例", "path": "/demo/form", "icon": "EditPen"},
    {"title": "表格示例", "path": "/demo/table", "icon": "Grid"},
    {
        "title": "示例分组", "path": "", "icon": "Files",
        "children": [
            {"title": "三级页面", "path": "/demo/nested/level3", "icon": "Document"},
            {"title": "报表示例", "path": "/report/sales", "icon": "TrendCharts"},
        ],
    },
]

PASSED: list[str] = []
FAILED: list[tuple[str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    if ok:
        PASSED.append(name)
        print(f"  [PASS] {name}")
    else:
        FAILED.append((name, detail))
        print(f"  [FAIL] {name}  {detail}")


def flatten_top(bar: TopBar) -> list[dict]:
    """把一组顶栏的一级项（含子级）转成接口入参结构。"""

    def nodes(parent=None):
        return [
            {
                "id": item.id,
                "title": item.title,
                "path": item.path or "",
                "icon": item.icon or "",
                **({"children": nodes(item)} if item.children.exists() else {}),
            }
            for item in bar.items.filter(parent=parent).order_by("sort")
        ]

    return nodes()


def expect_error(fn) -> str:
    """执行并返回错误信息；没报错返回空串。"""
    try:
        fn()
    except BadRequest as exc:
        return str(exc)
    except Exception as exc:  # noqa: BLE001 - 只为打印，不吞逻辑异常的类型判断
        return f"{type(exc).__name__}: {exc}"
    return ""


def main() -> int:
    sys_bar = TopBar.objects.get(code="sys-menu-nav")
    free_bar = TopBar.objects.get(code="demo-nav")
    sys_items = flatten_top(sys_bar)
    free_items = flatten_top(free_bar)

    print("\n== 1. 系统菜单项（系统 + 有路径）：禁止加子菜单 ==")
    leaf = next((i for i in sys_items if i["path"]), None)
    if leaf is None:
        check("准备：系统菜单项存在", False, "系统顶栏没有带路径的项")
    else:
        msg = expect_error(
            lambda: services.replace_topbar_items(
                sys_bar,
                [dict(leaf, children=[{"title": "越权子项", "path": "/qa/forbidden"}])]
                + [i for i in sys_items if i["id"] != leaf["id"]],
            )
        )
        check(
            "系统菜单项加子级被拒（400，提示系统菜单项）",
            "系统菜单项" in msg and "不支持添加子菜单" in msg,
            msg or "未拦截",
        )

    print("\n== 2. 系统节点项（系统 + 路径留空）：允许加子菜单 ==")
    node = TopBarItem.objects.create(
        topbar=sys_bar, parent=None, level=1, is_system=True,
        title="自检系统节点", path="", icon="Files", sort=98,
    )
    try:
        result = expect_error(
            lambda: services.replace_topbar_items(
                sys_bar,
                sys_items
                + [
                    {
                        "id": node.id,
                        "title": "自检系统节点",
                        "path": "",
                        "icon": "Files",
                        "children": [{"title": "自检自定义子项", "path": "/qa/system-node-child"}],
                    }
                ],
            )
        )
        kids = list(node.children.values_list("title", "path", "is_system"))
        check(
            "系统节点项加子级成功（200，子项为自定义）",
            not result and kids == [("自检自定义子项", "/qa/system-node-child", False)],
            result or str(kids),
        )

        # 系统节点项本身仍然只读：改标题要被拒
        renamed = {
            "id": node.id,
            "title": "改过的系统节点",
            "path": "",
            "icon": "Files",
            "children": [{"title": "自检自定义子项", "path": "/qa/system-node-child"}],
        }
        modify_msg = expect_error(
            lambda: services.replace_topbar_items(sys_bar, [renamed, *sys_items])
        )
        check("系统节点项自身仍不可改名（400）", "不可修改" in modify_msg, modify_msg or "未拦截")
    finally:
        # 摘掉 is_system 才能被整组替换删除；随后按原结构还原
        TopBarItem.objects.filter(topbar=sys_bar, title__startswith="自检").update(is_system=False)
        services.replace_topbar_items(sys_bar, sys_items)
    check("系统顶栏已还原为原始结构", [i.title for i in sys_bar.items.order_by("sort")] == ["侧边栏管理", "顶栏组管理"],
          str(list(sys_bar.items.values_list("title", flat=True))))

    print("\n== 3. 自由组：自定义菜单项（叶子 / 节点）都允许加子菜单 ==")
    # 注意：整组替换会重建自定义项，id 会变 —— 每步都重新取快照，别用旧 id
    fresh = flatten_top(free_bar)
    custom_leaf = next((i for i in fresh if i["title"] == "表单示例"), None)
    try:
        msg = expect_error(
            lambda: services.replace_topbar_items(
                free_bar,
                [dict(custom_leaf, children=[{"title": "自检叶子子项", "path": "/qa/leaf-child"}])
                 if i["title"] == "表单示例" else i for i in fresh],
            )
        )
        leaf_kids = list(
            TopBarItem.objects.filter(topbar=free_bar, title="表单示例").first().children.values_list("title", flat=True)
        )
        check("自定义叶子项加子级成功（200）", not msg and "自检叶子子项" in leaf_kids, msg or str(leaf_kids))

        fresh2 = flatten_top(free_bar)
        custom_node = next((i for i in fresh2 if i["title"] == "示例分组"), None)
        msg = expect_error(
            lambda: services.replace_topbar_items(
                free_bar,
                [dict(custom_node, children=[
                    {"title": "自检节点子项", "path": "/qa/node-child"},
                    *[{"title": c["title"], "path": c["path"], "icon": c.get("icon", "")}
                      for c in custom_node.get("children", [])],
                ]) if i["title"] == "示例分组" else i for i in fresh2],
            )
        )
        node_kids = list(
            TopBarItem.objects.filter(topbar=free_bar, title="示例分组").first().children.values_list("title", flat=True)
        )
        check("自定义节点项加子级成功（200）", not msg and "自检节点子项" in node_kids, msg or str(node_kids))
    finally:
        services.replace_topbar_items(free_bar, ORIGINAL_FREE_ITEMS)
    check("示例导航已还原为原始结构",
          sorted(i.title for i in free_bar.items.all()) == sorted(["表单示例", "表格示例", "示例分组", "三级页面", "报表示例"]),
          str(list(free_bar.items.values_list("title", flat=True))))

    print("\n== 4. 边界：类型识别异常 / 层级上限 ==")
    ghost = expect_error(
        lambda: services.replace_topbar_items(
            free_bar,
            flatten_top(free_bar) + [{
                "id": "ffffffffffffffffffffffffffffffff",
                "title": "幽灵节点", "path": "",
                "children": [{"title": "幽灵子项", "path": "/qa/ghost"}],
            }],
        )
    )
    check("带不存在的 id → 400（类型识别异常，不静默当新项）", "已不存在" in ghost, ghost or "未拦截")

    too_deep = expect_error(
        lambda: services.replace_topbar_items(
            free_bar,
            [{
                "title": "L1", "path": "",
                "children": [{
                    "title": "L2", "path": "",
                    "children": [{
                        "title": "L3", "path": "",
                        "children": [{"title": "L4", "path": "/qa/l4"}],
                    }],
                }],
            }],
        )
    )
    check("超过三级 → 400（先于类型判定）", "三级" in too_deep, too_deep or "未拦截")

    print("\n== 5. 清理核对 ==")
    services.replace_topbar_items(free_bar, ORIGINAL_FREE_ITEMS)
    check("无自检残留数据", TopBarItem.objects.filter(title__startswith="自检").count() == 0,
          str(TopBarItem.objects.filter(title__startswith="自检").count()))
    check("系统顶栏仍为两个内置项",
          list(sys_bar.items.order_by("sort").values_list("title", "is_system"))
          == [("侧边栏管理", True), ("顶栏组管理", True)],
          str(list(sys_bar.items.values_list("title", "is_system"))))

    total = len(PASSED) + len(FAILED)
    print(f"\n结果：{len(PASSED)}/{total} 通过")
    if FAILED:
        for name, detail in FAILED:
            print(f"  - {name}: {detail}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
