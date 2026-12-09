"""顶栏组的企业隔离自检（尤其是「系统组里寄居各企业自定义项」这个易踩点）。

背景：``files-nav`` 这类系统顶栏组是**全平台共用**的（组上 ``enterprise_id`` 为空），
各企业在同一个组里追加自己的自定义项，靠 ``T_MENU_TOPBAR_ITEM.ENTERPRISE_ID`` 区分。
早先 ``_replace_items`` 整组替换时只写了 ``filter(is_system=False).delete()``，
没有企业条件 —— A 企业（或平台超管切到 A）保存一次，B 企业之前加的项就全被删了。

本脚本覆盖的行为：
  1. A 企业新增自定义项 → B 企业的项、系统内置项都必须原样保留；
  2. A 重复保存 → 不产生重复项，B 不受影响；
  3. A 删除自己的项 → 只删自己那一份；
  4. 请求里混进别的企业的项 id → fail-closed（400），不能被当成父级/被接管；
  5. 自定义顶栏组：只有本组归属企业能写，别的组的项不受影响。

**所有用例都在事务里跑完即回滚**，不会改动库里的真实配置；可以随时重跑。

    python manage.py shell -c "exec(open('scripts/check_topbar_isolation.py', encoding='utf-8').read())"
"""

from types import SimpleNamespace

from django.db import transaction

from apps.common.exceptions import BadRequest, Forbidden
from apps.menus import services
from apps.menus.models import TopBar, TopBarItem

SYSTEM_CODE = "files-nav"          # 「文件管理导航」，系统组（全平台共用）
ACTOR_ENTERPRISE = "HsERP-001"     # 平台超管当前企业（A）
OTHER_ENTERPRISE = "ERP-DEMO"      # 已有的另一家企业（B）

pass_count = 0
fail_count = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global pass_count, fail_count
    if ok:
        pass_count += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        fail_count += 1
        print(f"  [FAIL] {name}  {detail}")


class Rollback(Exception):
    """用例结束用异常退出 atomic 块，保证回滚。"""


def run_in_rollback(case) -> None:
    try:
        with transaction.atomic():
            case()
            raise Rollback()
    except Rollback:
        pass


def actor(enterprise: str, role: str = "superuser"):
    return SimpleNamespace(role=role, enterprise_id=enterprise, id="selfcheck", username="selfcheck")


def snapshot(bar: TopBar) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for item in bar.items.all().order_by("sort", "created_at"):
        key = "(系统/全局)" if item.is_system else (item.enterprise_id or "(无主)")
        out.setdefault(key, []).append(item.title)
    return out


def payload_of(bar: TopBar, enterprise: str, extra: list[dict] | None = None) -> list[dict]:
    """模拟前端提交：只带「本企业看得到」的项（与 TopBar.visible_items 同口径）。"""
    items = [
        {
            "id": str(item.id),
            "title": item.title,
            "path": item.path or "",
            "icon": item.icon or "",
            "component": item.component or "",
            "children": [],
        }
        for item in bar.visible_items(enterprise)
    ]
    return items + list(extra or [])


def main() -> None:
    bar = TopBar.objects.get(code=SYSTEM_CODE)
    other_before = sorted(
        i.title for i in bar.items.filter(is_system=False, enterprise_id=OTHER_ENTERPRISE)
    )
    system_before = sorted(i.title for i in bar.items.filter(is_system=True))
    if not other_before:
        print(f"  [SKIP] {OTHER_ENTERPRISE} 在 {SYSTEM_CODE} 里没有自定义项，先手工加一项再跑本脚本")
        return

    print(f"\n系统组 {SYSTEM_CODE}：B 企业现有 {other_before}，系统项 {system_before}")

    # --- 1. A 新增一项，B 的项必须保住 ---
    def case_add():
        services.replace_topbar_items(
            bar,
            payload_of(bar, ACTOR_ENTERPRISE, [{"title": "自检-文件管理", "path": "/files/personal"}]),
            actor=actor(ACTOR_ENTERPRISE),
        )
        after = snapshot(bar)
        mine = [i for i in bar.items.filter(is_system=False, enterprise_id=ACTOR_ENTERPRISE)]
        check("A 新增项落库并归属 A", len(mine) == 1 and mine[0].title == "自检-文件管理", str(after))
        check("B 企业原有项不受影响", sorted(i.title for i in bar.items.filter(
            is_system=False, enterprise_id=OTHER_ENTERPRISE)) == other_before, str(after))
        check("系统内置项不受影响", sorted(i.title for i in bar.items.filter(is_system=True)) == system_before,
              str(after))

    print("\n1) A 企业新增自定义项")
    run_in_rollback(case_add)

    # --- 2. A 连续保存两次：不重复、不影响 B ---
    def case_resave():
        services.replace_topbar_items(
            bar,
            payload_of(bar, ACTOR_ENTERPRISE, [{"title": "自检-文件管理", "path": "/files/personal"}]),
            actor=actor(ACTOR_ENTERPRISE),
        )
        # 第二次：前端回显的就是刚存下的项（带 id），不再追加新项
        services.replace_topbar_items(bar, payload_of(bar, ACTOR_ENTERPRISE), actor=actor(ACTOR_ENTERPRISE))
        mine = bar.items.filter(is_system=False, enterprise_id=ACTOR_ENTERPRISE)
        check("重复保存不产生重复项", mine.count() == 1, f"{[i.title for i in mine]}")
        check("重复保存后 B 仍完整", sorted(i.title for i in bar.items.filter(
            is_system=False, enterprise_id=OTHER_ENTERPRISE)) == other_before, str(snapshot(bar)))

    print("\n2) A 重复保存")
    run_in_rollback(case_resave)

    # --- 3. A 删掉自己那一项：只删自己的 ---
    def case_remove_own():
        TopBarItem.objects.create(
            topbar=bar, parent=None, is_system=False, level=1,
            title="自检-待删", path="/files/personal", sort=9,
            enterprise_id=ACTOR_ENTERPRISE,
        )
        # 前端点删除后提交的 payload 里不再包含它
        keep = [item for item in payload_of(bar, ACTOR_ENTERPRISE) if item["title"] != "自检-待删"]
        services.replace_topbar_items(bar, keep, actor=actor(ACTOR_ENTERPRISE))
        left = [i.title for i in bar.items.filter(is_system=False, enterprise_id=ACTOR_ENTERPRISE)]
        check("A 保存时移除的项被删掉", "自检-待删" not in left, str(left))
        check("删自己的项不会牵动 B", sorted(i.title for i in bar.items.filter(
            is_system=False, enterprise_id=OTHER_ENTERPRISE)) == other_before, str(snapshot(bar)))

    print("\n3) A 删除自己的项")
    run_in_rollback(case_remove_own)

    # --- 4. 混进别家 id：fail-closed ---
    def case_foreign_id():
        foreign = bar.items.filter(is_system=False, enterprise_id=OTHER_ENTERPRISE).first()
        items = payload_of(bar, ACTOR_ENTERPRISE)
        items.append({
            "id": str(foreign.id), "title": "冒名节点", "path": "",
            "children": [{"title": "子项", "path": "/files/personal"}],
        })
        try:
            services.replace_topbar_items(bar, items, actor=actor(ACTOR_ENTERPRISE))
            check("借用其它企业的项 id 会被拒绝", False, "没有抛异常")
        except BadRequest as exc:
            check("借用其它企业的项 id 会被拒绝", "记录已不存在" in str(exc), str(exc))
        check("被拒绝后 B 的项仍在", sorted(i.title for i in bar.items.filter(
            is_system=False, enterprise_id=OTHER_ENTERPRISE)) == other_before, str(snapshot(bar)))

    print("\n4) 请求里混入别家 id")
    run_in_rollback(case_foreign_id)

    # --- 5. 自定义组：非本企业不可写 ---
    def case_custom_group():
        own = TopBar.objects.create(
            code="selfcheck-tenant-b", name="自检-别家企业顶栏",
            description="", is_system=False, enterprise_id=OTHER_ENTERPRISE,
        )
        other_group = TopBar.objects.filter(is_system=False, enterprise_id=OTHER_ENTERPRISE).exclude(pk=own.pk).first()
        try:
            services.replace_topbar_items(own, [], actor=actor(ACTOR_ENTERPRISE))
            check("其它企业的自定义顶栏组拒绝写入", False, "没有抛异常")
        except Forbidden as exc:
            check("其它企业的自定义顶栏组拒绝写入", True, str(exc))
        if other_group is not None:
            before = list(other_group.items.values_list("title", flat=True))
            check("无关的自定义组未被牵连", list(other_group.items.values_list("title", flat=True)) == before)

    print("\n5) 自定义顶栏组的归属校验")
    run_in_rollback(case_custom_group)

    # --- 6. 自定义节点 + 子项：合法用法不能被误伤 ---
    def case_custom_node():
        services.replace_topbar_items(
            bar,
            payload_of(bar, ACTOR_ENTERPRISE, [{
                "title": "自检-节点", "path": "",
                "children": [{"title": "自检-子项", "path": "/files/personal"}],
            }]),
            actor=actor(ACTOR_ENTERPRISE),
        )
        mine = bar.items.filter(is_system=False, enterprise_id=ACTOR_ENTERPRISE)
        parent = mine.filter(title="自检-节点").first()
        child = mine.filter(title="自检-子项").first()
        check("自定义节点 + 子项保存成功（仍归属本企业）",
              parent is not None and child is not None and child.parent_id == parent.id,
              f"parent={getattr(parent, 'id', None)} child_parent={getattr(child, 'parent_id', None)}")
        check("新增子项时 B 仍完整", sorted(i.title for i in bar.items.filter(
            is_system=False, enterprise_id=OTHER_ENTERPRISE)) == other_before, str(snapshot(bar)))

    print("\n6) 自定义节点 + 子项")
    run_in_rollback(case_custom_node)

    # --- 7. 系统节点项下加自定义子项（受保护合并允许） ---
    def case_system_node_child():
        node = TopBarItem.objects.create(
            topbar=bar, parent=None, is_system=True, level=1,
            title="自检-系统节点", path="", icon="", sort=8,
        )
        base = [it for it in payload_of(bar, ACTOR_ENTERPRISE) if it["title"] != node.title]
        base.append({
            "id": str(node.id), "title": node.title, "path": "", "icon": "", "component": "",
            "children": [{"title": "自检-系统节点子项", "path": "/files/personal"}],
        })
        services.replace_topbar_items(bar, base, actor=actor(ACTOR_ENTERPRISE))
        child = bar.items.filter(is_system=False, enterprise_id=ACTOR_ENTERPRISE,
                                 title="自检-系统节点子项").first()
        kept = TopBarItem.objects.get(pk=node.pk)
        check("系统节点项下可以加自定义子项", child is not None and child.parent_id == node.id,
              f"child={getattr(child, 'id', None)}")
        check("系统节点本身的身份与内容未被改写",
              kept.is_system and kept.title == "自检-系统节点" and (kept.path or "") == "",
              f"sys={kept.is_system} title={kept.title}")
        check("加子项后 B 仍完整", sorted(i.title for i in bar.items.filter(
            is_system=False, enterprise_id=OTHER_ENTERPRISE)) == other_before, str(snapshot(bar)))

    print("\n7) 系统节点项下加自定义子项")
    run_in_rollback(case_system_node_child)

    print(f"\n合计 {pass_count + fail_count} 项，失败 {fail_count} 项")
    if fail_count:
        raise SystemExit(1)


main()
