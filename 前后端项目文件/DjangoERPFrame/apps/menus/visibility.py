"""菜单可见性的**唯一判定入口**（非管理员是否可见 + 父子联动）。

单一事实来源就是 ``Menu.visible`` 这一个布尔列：

* ``visible=True``  —— 「非管理员可见」：普通用户可以看、可以进（还要再过角色可见范围那一层）；
* ``visible=False`` —— 「仅管理员可见」：普通用户**永远**看不到、进不去，
  **角色授权也不能穿透**（这一点与旧实现相反，旧的「授权优先」会绕过它，
  导致菜单管理页写着「仅管理员可见」、普通用户被授权后却看得到）。

父节点不可见时，其所有子孙一律不可见（父子联动）：

* **读**：``hidden_menu_ids()`` 按「自身 + 祖先链」算一遍，历史脏数据（父隐藏子可见）
  也不会被渲染出来；
* **写**：``cascade_descendants()`` 把子孙级联落库；
* **seed**：``sync_hidden_from_ancestors()`` 全库兜底一次，保证种子写完库内自洽。

管理员 / 超级管理员不受这套规则约束（``can_manage`` 恒可见全部菜单）。
"""
from __future__ import annotations

from collections.abc import Iterable

from django.db import transaction

from apps.menus.models import Menu


def _col(row, name: str):
    """兼容 ``Menu`` 实例与 ``values()`` 出来的 dict。"""
    return row.get(name) if isinstance(row, dict) else getattr(row, name)


def _rows(rows=None) -> list:
    if rows is not None:
        return list(rows)
    return list(Menu.objects.all().values("id", "parent_id", "visible"))


def build_parent_map(rows=None) -> dict[str, str | None]:
    return {_col(row, "id"): _col(row, "parent_id") for row in _rows(rows)}


def hidden_menu_ids(rows=None) -> set[str]:
    """对普通用户不可见的菜单 id：自身不可见 **或** 祖先链上有不可见的。

    参数可以传 ``Menu`` 列表（``build_tree`` 已经查过一次，别重复查库）或
    ``values("id", "parent_id", "visible")`` 的 dict 列表。
    """
    data = _rows(rows)
    parent = {_col(row, "id"): _col(row, "parent_id") for row in data}
    hidden_self = {_col(row, "id") for row in data if not _col(row, "visible")}

    result: set[str] = set()
    for row in data:
        menu_id = _col(row, "id")
        cursor = menu_id
        seen: set[str] = set()
        while cursor and cursor not in seen:
            seen.add(cursor)
            if cursor in hidden_self:
                result.add(menu_id)
                break
            cursor = parent.get(cursor)
    return result


def descendant_ids(menu_ids: Iterable[str], rows=None) -> set[str]:
    """这些菜单的全部子孙 id（不含自身）。"""
    data = _rows(rows)
    children: dict[str, list[str]] = {}
    for row in data:
        children.setdefault(_col(row, "parent_id") or "", []).append(_col(row, "id"))

    targets: set[str] = set()
    stack = [menu_id for menu_id in menu_ids if menu_id]
    while stack:
        current = stack.pop()
        for child in children.get(current, []):
            if child not in targets:
                targets.add(child)
                stack.append(child)
    return targets


@transaction.atomic
def cascade_descendants(menu_ids: Iterable[str]) -> int:
    """把目标菜单的子孙全部置为「仅管理员可见」，返回实际改动的行数。"""
    targets = descendant_ids(menu_ids)
    if not targets:
        return 0
    return Menu.objects.filter(id__in=targets, visible=True).update(visible=False)


@transaction.atomic
def sync_hidden_from_ancestors() -> int:
    """全库兜底：祖先不可见的菜单统一改成不可见（seed 收尾 / 历史数据修复）。"""
    hidden = hidden_menu_ids()
    if not hidden:
        return 0
    return Menu.objects.filter(id__in=hidden, visible=True).update(visible=False)
