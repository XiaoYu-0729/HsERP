"""菜单查询与组装。

* 侧边栏树（最多三级）**先按通道分组、再按 sort 排序**：系统菜单整组在最上方，
  自定义菜单紧随其后；每个节点带 ``orderKey``（``system-1`` / ``custom-1`` …），
  两组序号各自从 1 开始、互不重复，父子按渲染顺序连续编号；
* 顶栏**不做继承**：每个菜单只展示自己绑定的顶栏组（``Menu.topbar`` +
  ``topbar_enabled``）。未绑定或未启用就整条不渲染——不同叶子菜单各自对应各自的顶栏，
  不会因为上级配了顶栏就跟着出现；
* **落地路径取自顶栏**（第 52 轮）：启用顶栏的模块，``defaultPath`` 取所属顶栏组
  第一个可跳转导航项的路径（深度优先，跳过纯分组节点），保证「侧边栏点进去的页面」
  和「顶栏第一项指向的页面」是同一个；未启用顶栏的模块仍用「自己的路径 / 第一个子项」。
* 顶栏按**通道**分桶下发（`channels.system` / `channels.custom`），
  每个菜单节点自带 ``scope``，前端只用「当前节点所在通道」的顶栏，
  两套逻辑互不干扰（通道定义见 ``apps/menus/channels.py``）；
* ``defaultPath`` 让「点击一级/二级分组」也能打开标签页。
"""
from __future__ import annotations

from apps.menus import channels, role_menu, visibility
from apps.menus.models import (
    MENU_TYPE_CUSTOM,
    MENU_TYPE_SYSTEM,
    Menu,
    TopBarItem,
    build_item_tree,
)

DASHBOARD_PATH = "/dashboard"


def path_only(raw: str | None) -> str:
    """取路径部分：**统一截掉 ``?`` 及其后参数**。

    这是「跳转 / 匹配 / 菜单定位」判定的**唯一入口** —— 菜单路径允许保存完整
    路径（含查询参数，用作页面接口扩展），但判定一律只看 `?` 前的路径：

    * 跳转目标：`/files/personal?a=1` 跳 `/files/personal`；
    * 路径匹配：`/menu/topbar` 与 `/menu/topbar?x=1` 是同一个页面；
    * 菜单定位：按路径找菜单节点时忽略参数差异。

    同时统一去掉末尾多余的斜杠（`/a/` → `/a`，根 `/` 除外），
    这样「带不带尾斜杠、带不带参数」都不会造成匹配异常。
    """
    text = (raw or "").strip()
    if not text:
        return ""
    base = text.split("?", 1)[0].strip()
    if len(base) > 1:
        base = base.rstrip("/") or "/"
    return base


def param_signature(raw: str | None) -> frozenset[str]:
    """取查询参数的**签名**：参数名集合（忽略顺序、重复与取值）。

    用于「路径相同、参数集合不同」的路由判重。规则：

    * 只看**参数名**，不看取值：`/a?x=1` 与 `/a?x=2` 签名相同；
    * **忽略顺序与重复**：`/a?x=1&y=2` 与 `/a?y=2&x=1`、`/a?x=1&x=2&y=3` 都是 `{x, y}`；
    * 无名参数（`?a=1&` 里的空段）忽略；
    * 无参数 / 空参数（`/a`、`/a?`）返回空集合 —— 二者视为同一形式。

    注意：这里**不做 URL 解码**，参数名按原始字符比较（菜单路径里的键一般就是
    ASCII 标识符；如需支持中文键，前后端须保持一致口径）。
    """
    text = (raw or "").strip()
    if "?" not in text:
        return frozenset()
    query = text.split("?", 1)[1].split("#", 1)[0]
    names = set()
    for chunk in query.split("&"):
        name = chunk.split("=", 1)[0].strip()
        if name:
            names.add(name)
    return frozenset(names)


def route_key(raw: str | None) -> tuple[str, frozenset[str]]:
    """路由的唯一身份：``(路径部分, 参数名集合)``。

    * `/a` 与 `/a?` → ``('/a', frozenset())``（同一形式）；
    * `/a?x=1` 与 `/a?x=2` → ``('/a', {'x'})``（同一形式）；
    * `/a?x=1&y=2` 与 `/a?y=2&x=1` → ``('/a', {'x','y'})``（同一形式）；
    * `/a` 与 `/a?x=1` → **不同**（``frozenset()`` vs ``{'x'}``），允许共存。

    ⚠ **已不用于判重**（2026-12-08 起判重统一用 `param_pairs`），仅保留兼容。
    """
    return path_only(raw), param_signature(raw)


def paths_conflict(base: str, other: str) -> bool:
    """两个路由路径的**路径部分是否相同**（忽略 `?` 之后的查询参数）。

    专用于「侧边栏 ↔ 顶栏」的隔离：同一**路径部分**只能归属一方，
    仅靠不同查询参数绕开是**不允许**的。

    ⚠ **只比"完全相同"，不判父子关系**（2026-12-08 调整）：
      `/test` 与 `/test/a/b` 是**不同页面**，可以分别归属侧边栏和顶栏。

    ``base`` 应是已归一的基础路径（`path_only` 的结果），``other`` 是待比对的原始路径。

    ```text
    base /test   other /test            → True   路径部分相同
    base /test   other /test?x=2&y=2    → True   参数不参与
    base /test   other /test?           → True   空参数
    base /test   other /test/           → True   尾斜杠已归一
    base /test   other /test/a          → False  不同路径（子路径是独立页面）
    base /test   other /test/a/b        → False  同上
    base /test/a other /test            → False  同上（反向也不判）
    base /test   other /test2           → False  不同路径
    ```
    """
    a = path_only(base)
    b = path_only(other)
    if not a or not b:
        return False
    return a == b


def param_pairs(raw: str | None) -> tuple[tuple[str, str], ...]:
    """取查询参数的**完整键值对**（排序后），用于「参数值也要比」的判重。

    * 顺序无关：`/a?x=1&y=2` 与 `/a?y=2&x=1` → 都是 `(('x','1'), ('y','2'))`；
    * **取值参与比较**：`/a?x=1` 与 `/a?x=2` → `(('x','1'))` vs `(('x','2'))`，**不同**；
    * 无名参数（空段）与无 `=` 的参数（`?x`）按空串值处理；
    * 同名参数重复时保留全部（`?x=1&x=2` → `(('x','1'), ('x','2'))`）。

    与 `param_signature` 的区别：那个只看**参数名**（用于菜单侧的"同一路由"判定），
    这个还看**参数值**（用于顶栏项跨组的"路径重复"判定）。
    """
    text = (raw or "").strip()
    if "?" not in text:
        return ()
    query = text.split("?", 1)[1].split("#", 1)[0]
    pairs: list[tuple[str, str]] = []
    for chunk in query.split("&"):
        if not chunk.strip():
            continue
        if "=" in chunk:
            name, value = chunk.split("=", 1)
        else:
            name, value = chunk, ""
        name = name.strip()
        if name:
            pairs.append((name, value.strip()))
    return tuple(sorted(pairs))



# 侧边栏渲染顺序：系统菜单整组在自定义菜单之前，与 sort 的具体数值无关
CHANNEL_RANK: dict[str, int] = {MENU_TYPE_SYSTEM: 0, MENU_TYPE_CUSTOM: 1}


def _render_key(menu: Menu) -> tuple:
    """同级菜单的渲染顺序：通道优先 → sort → 创建时间（最后一项保证稳定）。"""
    return (CHANNEL_RANK.get(menu.menu_type, 9), menu.sort, menu.created_at)


def assign_order_keys(tree: list[dict]) -> list[dict]:
    """按**层级路径**给每个节点编号（就是界面上的「排序」值）：

    * 一级：``custom-1`` / ``custom-2`` …（系统菜单同规则，前缀 ``system-``）
    * 二级：``custom-1-1`` / ``custom-1-2`` / ``custom-2-1`` …（父编号 + 同级序号）
    * 三级：``custom-1-1-1`` …

    规则要点：

    * 每一个 ``-`` 后面的数字都从 1 开始，**按父级分别计数**
      （不同上级下的子菜单各自从 1 编，所以 ``custom-1-1`` 与 ``custom-2-1`` 可以并存）；
    * 两个通道独立计数，系统编号与自定义编号永远不会撞；
    * 每次查询现算，增删/排序变化后自动连续，不需要回写数据库；
    * 只对「本次真正下发」的节点编号（被角色过滤/空分组裁剪掉的节点不占号）。
    """
    top_counters: dict[str, int] = {}

    def walk(nodes: list[dict], parent_key: str) -> None:
        for index, node in enumerate(nodes, start=1):
            if parent_key:
                key = f"{parent_key}-{index}"
            else:
                scope = node.get("scope") or MENU_TYPE_CUSTOM
                top_counters[scope] = top_counters.get(scope, 0) + 1
                key = f"{scope}-{top_counters[scope]}"
            node["orderKey"] = key
            walk(node.get("children") or [], key)

    walk(tree, "")
    return tree


def _rows(include_disabled: bool) -> list[Menu]:
    """取菜单行。

    ``visible``（非管理员是否可见）不在这里过滤：它只对普通用户生效，
    管理员在管理端仍要能看到隐藏的菜单去改。真正的判定在 ``_visible_for`` 里。
    """
    queryset = Menu.objects.select_related("topbar").all()
    if not include_disabled:
        queryset = queryset.filter(enabled=True)
    return list(queryset)


def _can_manage(viewer) -> bool:
    """管理员及以上（能进菜单管理页的人）。"""
    return bool(getattr(viewer, "can_manage", False))


def _visible_for(
    menu: Menu,
    viewer,
    admin_view: bool = False,
    allowed_ids: set | None = None,
    hidden_ids: set | None = None,
) -> bool:
    """这个菜单对 ``viewer`` 是否可见。

    ``viewer`` 为 None 表示「内部全量视角」（seed 校验、数据迁移），不过滤。

    普通用户的判定顺序（任一条不满足就不下发）：

    1. **企业隔离**：自定义菜单只对「所属企业 == 当前企业」的人可见；
    2. **非管理员是否可见**：``visible=False`` 不可见 —— 含「祖先不可见」的情况
       （``hidden_ids`` 已经把父链算进去了），**角色授权不能穿透**；
    3. **角色可见范围**（``allowed_ids`` 非 None 时生效）：普通用户所属角色只勾了部分菜单时，
       在「非管理员可见」的集合里再收一道。绑定表里存叶子，``allowed_ids`` 已补上祖先。

    管理员 / 超级管理员不受 2、3 两条约束（管理端要能看到隐藏菜单去修改）；
    「首页 / 个人中心」对所有人固定可见。

    规则单一来源是 ``Menu.visible``（见 ``apps/menus/visibility.py``）：
    以前这里还有 ``/system`` 前缀门控，且「角色授权可以跳过 visible」，
    导致候选里能选到「仅管理员可见」的菜单、普通用户被授权后又能看到它 —— 本次已移除。
    """
    if viewer is None:
        return True

    if menu.menu_type == MENU_TYPE_CUSTOM:
        if (menu.enterprise_id or "") != (getattr(viewer, "enterprise_id", "") or ""):
            return False

    # 「对所有人固定可见」的菜单（首页 / 个人中心）：不受 visible、角色范围影响。
    # 这保证角色把可见范围收到极窄时，用户仍然有地方可去（也保证首页有落点）。
    if role_menu.is_always_visible(menu):
        return True

    if not admin_view and not _can_manage(viewer):
        if hidden_ids is not None and menu.id in hidden_ids:
            return False
        if allowed_ids is not None and menu.id not in allowed_ids:
            return False
    return True


def _own_topbar(menu: Menu) -> str:
    """菜单**自己**绑定的顶栏组 id（不看上级、不做继承）。

    未启用、未绑定、或跨通道的历史脏数据，一律按「不展示顶栏」处理。
    """
    if not (menu.topbar_enabled and menu.topbar_id):
        return ""
    bar = menu.topbar  # _rows() 已 select_related，不会额外查库
    if bar is None or channels.of_topbar(bar).key != channels.of_menu(menu).key:
        return ""
    return menu.topbar_id


def jumpable_item_paths(items) -> list[str]:
    """顶栏组里**可跳转**的导航项路径（已截掉 ``?`` 参数），按界面顺序深度优先展开。

    * 纯分组节点（``path`` 留空、有子项）自身不跳转，直接下沉到它的子项；
    * 返回顺序即「第一项 → 最后一项」，第一个元素就是该顶栏组的落地页；
    * **对外返回的是跳转用的路径**（``path_only``），所以带参数的导航项
      （`/files/personal?tab=1`）在这里表现为 `/files/personal` —— 参数不参与跳转；
    * 入参可以是 ``TopBarItem`` 列表（一次取全组，避免逐项查库）。
    """
    rows = list(items)
    children: dict[str, list] = {}
    for row in rows:
        children.setdefault(row.parent_id or "", []).append(row)
    for bucket in children.values():
        bucket.sort(key=lambda item: (item.sort, item.created_at))

    paths: list[str] = []

    def walk(parent_id: str) -> None:
        for row in children.get(parent_id, []):
            if row.path:
                paths.append(path_only(row.path))
            walk(row.id)

    walk("")
    return paths


def topbar_first_path(topbar) -> str:
    """顶栏组的落地页：第一个可跳转导航项；整组都是空分组时返回空串。"""
    if topbar is None:
        return ""
    paths = jumpable_item_paths(topbar.items.all())
    return paths[0] if paths else ""


def _first_paths_of_bars(menus: list[Menu]) -> dict[str, str]:
    """批量算「{顶栏组 id: 落地页}」，一次查询取全部导航项（不逐菜单查库）。"""
    bar_ids = {menu.topbar_id for menu in menus if menu.topbar_id}
    if not bar_ids:
        return {}
    rows = list(TopBarItem.objects.filter(topbar_id__in=bar_ids))
    grouped: dict[str, list] = {}
    for row in rows:
        grouped.setdefault(row.topbar_id, []).append(row)
    result: dict[str, dict] = {}
    for bar_id, items in grouped.items():
        paths = jumpable_item_paths(items)
        if paths:
            result[bar_id] = {
                "first": paths[0],
                # 组内全部可跳转路径（纯路径），用于判断「菜单自己配的默认路由」是否合法
                "paths": set(paths),
            }
    return result


def _scope_ids(rows: list[Menu], viewer, admin_view: bool) -> set | None:
    """算出「本次可下发的菜单 id 集合」；``None`` = 不限制。

    只对「普通用户 + 已配置菜单的角色」生效，管理端视角（``admin_view``）不参与。
    绑定表里存的是可跳转的叶子，这里补上它们的祖先，否则父分组会被空分组裁剪掉。
    """
    if admin_view:
        return None
    scope = role_menu.scope_for(viewer)
    if scope is None:
        return None
    parent_of = {row.id: row.parent_id for row in rows}
    return role_menu.expand_with_ancestors(scope, parent_of)


def build_tree(include_disabled: bool = False, viewer=None, admin_view: bool = False) -> list[dict]:
    rows = _rows(include_disabled)
    # 角色可见范围 / 非管理员不可见集合：都只算一次，walk 里只做集合判断
    allowed_ids = _scope_ids(rows, viewer, admin_view)
    hidden_ids = visibility.hidden_menu_ids(rows)
    # 每个顶栏组的落地页（第一个可跳转项）：启用顶栏的模块用它当 defaultPath
    first_paths = _first_paths_of_bars(rows)

    children_map: dict[str, list[Menu]] = {}
    for row in rows:
        children_map.setdefault(row.parent_id or "", []).append(row)

    # 只有「按角色过滤后的侧边栏」才裁剪空分组；
    # 管理端菜单树必须原样返回，否则刚建好还没加子项的分组会从管理页消失。
    prune_empty_groups = viewer is not None

    def walk(parent_id: str) -> list[dict]:
        result = []
        for menu in sorted(children_map.get(parent_id, []), key=_render_key):
            if not _visible_for(menu, viewer, admin_view, allowed_ids, hidden_ids):
                continue
            # 只认自己的绑定，不向下传递 —— 顶栏与侧边栏是两件独立的事
            own_topbar = _own_topbar(menu)
            children = walk(menu.id)
            # 纯分组节点（无路由、无组件、非外链）一个可见子项都没有时整枝剔除，
            # 否则普通用户会看到一个点不开的「系统管理」空目录。
            if prune_empty_groups and not children and not menu.path and not menu.component and not menu.external:
                continue
            payload = menu.to_payload(topbar_id=own_topbar)
            payload["children"] = children
            # 所属顶栏组的落地页（未启用顶栏为空）：前端做「顶栏第一项」兜底时也用它
            info = first_paths.get(own_topbar) if own_topbar else None
            topbar_home = info["first"] if info else ""
            payload["topbarHomePath"] = topbar_home
            # 自身能渲染（配了组件或外链）就用自己的路径；纯分组节点落到第一个子菜单
            first_child_path = children[0]["defaultPath"] if children else ""
            if info:
                # 模块**自己配置的默认路由**优先（保存时已校验必须落在组内）：
                # 顶栏组首项只是兜底，不能覆盖模块配置，否则配了非首项会被带到别的页面。
                # 比较用 path_only：菜单可能带参数（`/files/personal?tab=1`），
                # 而 info["paths"] 里也已是截掉参数的路径，这样才不会因参数差异判成「不在组内」。
                menu_path = path_only(menu.path)
                payload["defaultPath"] = (
                    (menu.path or "").strip() if menu_path and menu_path in info["paths"] else topbar_home
                )
            elif menu.external or menu.component:
                payload["defaultPath"] = menu.path or first_child_path
            else:
                payload["defaultPath"] = first_child_path or menu.path
            result.append(payload)
        return result

    return assign_order_keys(walk(""))


def flatten(tree: list[dict], bucket: list[dict] | None = None) -> list[dict]:
    bucket = bucket if bucket is not None else []
    for node in tree:
        bucket.append(node)
        flatten(node.get("children") or [], bucket)
    return bucket


def first_path(tree: list[dict]) -> str:
    """过滤后的树里第一个可跳转路径。

    注意**不再兜底回 /dashboard**：如果角色把首页也过滤掉了，
    回 /dashboard 会落在一个「侧边栏里根本没有」的页面上。
    空串表示「一个可跳转菜单都没有」，由前端渲染「无可见菜单」提示页。
    """
    for node in tree:
        if node.get("defaultPath"):
            return node["defaultPath"]
    return ""


def _filter_topbar_items(
    nodes: list[dict], allowed: set[str], exempt: set[str] | None = None
) -> list[dict]:
    """按「可见路径集合」裁剪顶栏项树。

    * 路径按**页面路径**比较：`/files/hr` 与 `/files/admin`
      是两个可分别授权的导航项（只比路径的话它们会一起进 / 一起出）；
    * ``exempt`` 里的项（文件管理 → 个人文件）恒定可见、不参与配置，永远保留；
    * 保留祖先分组：父项自身不可见但子项可见时，把它的 path 置空，只当容器，
      避免出现「点得进去但不在可见范围」的导航项。
    """
    always = exempt or set()
    result: list[dict] = []
    for node in nodes or []:
        children = _filter_topbar_items(node.get("children") or [], allowed, always)
        path = (node.get("path") or "").strip()
        keep = bool(path) and (path in allowed or path in always)
        if keep or children:
            copy = {**node, "children": children}
            if path and not keep:
                copy["path"] = ""
            result.append(copy)
    return result


def _has_jumpable(nodes: list[dict]) -> bool:
    for node in nodes or []:
        if node.get("path"):
            return True
        if _has_jumpable(node.get("children") or []):
            return True
    return False


def collect_channels(
    tree: list[dict], topbar_paths: set[str] | None = None, enterprise_id: str | None = None
) -> dict[str, dict]:
    """把「被菜单真正引用到的顶栏」按通道分桶。

    每个桶形如::

        {"key": "system", "label": "系统", "menuType": "system",
         "menuLabel": "系统侧边栏", "topbarLabel": "系统顶栏",
         "topbarCount": 1, "topbars": {id: {...}}}

    查询时就用 ``is_system`` 过滤，所以即便库里存在跨通道的脏绑定，
    某个顶栏也不会漏进另一条链的桶里。

    ``enterprise_id``：导航项的**企业裁剪**。系统顶栏组是全局的，但组内可以寄居
    各企业自定义的项；这里按 ``is_system=True OR enterprise_id=当前企业`` 过滤，
    确保 A 企业加的项不会出现在 B 企业的顶栏上。``None`` = 不裁剪（内部调用）。
    """
    referenced: dict[str, set[str]] = {}
    for node in flatten(tree):
        if node.get("topbarId"):
            referenced.setdefault(node.get("scope") or "", set()).add(node["topbarId"])

    payload: dict[str, dict] = {}
    for channel in channels.CHANNELS:
        ids = referenced.get(channel.key) or set()
        bars = (
            channels.topbars_of(channel).filter(id__in=ids).prefetch_related("items")
            if ids
            else []
        )
        items_payload: dict[str, dict] = {}
        for bar in bars:
            # 含 scope / isSystem / itemCount，与顶栏列表接口同构（itemCount 按企业裁剪后计）
            data = bar.to_payload(enterprise_id=enterprise_id)
            tree_items = build_item_tree(bar.visible_items(enterprise_id))
            if topbar_paths is not None:
                # 「恒定可见、不参与配置」的项（文件管理 → 个人文件）永远保留：
                # 角色把同组其它作用域都关掉时，模块落地页仍要有可高亮的项
                tree_items = _filter_topbar_items(
                    tree_items, topbar_paths, role_menu.exempt_topbar_paths(bar.code)
                )
                # 该组对当前角色一个可跳转项都没有 → 整组不下发（菜单找不到组就不渲染顶栏）
                if not _has_jumpable(tree_items):
                    continue
            data["items"] = tree_items
            items_payload[bar.id] = data
        payload[channel.key] = {
            **channel.to_payload(),
            "topbarCount": len(items_payload),
            "topbars": items_payload,
        }
    return payload


def collect_topbars(tree: list[dict]) -> dict[str, dict]:
    """两条通道合并后的扁平视图（兼容老前端 / 调试用）。"""
    merged: dict[str, dict] = {}
    for channel_payload in collect_channels(tree).values():
        merged.update(channel_payload["topbars"])
    return merged


def bootstrap(user) -> dict:
    """首页初始化：一次请求拿齐「用户 + 侧边栏 + 两套顶栏 + 默认路径」。

    侧边栏按当前角色过滤：无权限的菜单不下发，避免用户点进去撞 403。
    侧边栏是两套菜单合并后的一棵树（保持用户看到的排序不变），
    但每个节点带 ``scope``、顶栏按 ``channels[scope]`` 分桶，
    前端「选中哪个菜单 → 取它所在通道的顶栏」，两套互不串味。
    """
    tree = build_tree(viewer=user)
    # 顶栏项可见范围（None = 不限制）：管理员 / 未绑角色 / all 档都不裁剪
    topbar_paths = role_menu.topbar_scope_for(user)
    channel_payload = collect_channels(
        tree, topbar_paths=topbar_paths, enterprise_id=(user.enterprise_id or "").strip()
    )
    # 角色-菜单绑定：front-end 拿来展示「你的可见范围来自角色」并按路径拦截直接输 URL
    scope = role_menu.scope_for(user)
    scope_payload = {
        "restricted": scope is not None,
        "roleId": getattr(user, "custom_role_id", None) or "",
        "roleName": getattr(getattr(user, "custom_role", None), "name", "") or "",
        # 固定可见项（首页/个人中心）也会显示，计数时算进去更符合所见
        "menuCount": len((scope or set()) | role_menu.always_visible_ids()) if scope is not None else 0,
        "blockedPaths": blocked_paths(user),
        # 顶栏项可见范围是否收紧（前端提示 / 调试用）；哨兵不算一项权限
        "topbarRestricted": topbar_paths is not None,
        "topbarItemCount": (
            len(topbar_paths - {role_menu.TOPBAR_SCOPE_NONE}) if topbar_paths is not None else 0
        ),
    }
    # 「页面路径 → 动作集合」的覆盖表：前端按当前路由取按钮状态，没配过就回落 rolePermissions
    user_payload = user.to_payload()
    user_payload["permissionMap"] = role_menu.action_scope_payload(user)
    return {
        "user": user_payload,
        "menus": tree,
        "channels": channel_payload,
        # 兼容字段：channels 的合并视图，等价于老的扁平 topbars
        "topbars": {
            bar_id: bar
            for channel_payload in channel_payload.values()
            for bar_id, bar in channel_payload["topbars"].items()
        },
        "defaultPath": first_path(tree),
        "roleScope": scope_payload,
        "permissions": {
            "canManageMenu": user.can_manage,
            "canManageTopbar": user.can_manage,
            # 管理员及以上都能进用户管理并新增用户；改角色/启停用仍限超级用户
            "canManageUser": user.can_manage,
        },
    }


def blocked_paths(viewer) -> list[str]:
    """被角色配置挡在门外、但确实存在且启用的菜单路径。

    前端路由守卫用它拦「直接输入 URL 访问」，避免侧边栏藏起来、地址栏却能进。
    """
    allowed_ids = _scope_ids(_rows(include_disabled=False), viewer, admin_view=False)
    if allowed_ids is None:
        return []
    rows = Menu.objects.filter(enabled=True).exclude(path="")
    return sorted({(row.path or "").strip() for row in rows if row.id not in allowed_ids and row.path})


def tree_mini(viewer=None, admin_view: bool = False) -> list[dict]:
    """给「上级菜单」「绑定菜单」下拉用的轻量树（只含 id/name/level/type）。

    传 ``viewer`` 时按企业隔离，只给「自己企业的自定义菜单 + 系统菜单」，
    避免管理员的上级菜单下拉里出现别家企业的节点。
    """
    rows = Menu.objects.all().order_by("sort", "created_at")
    if viewer is not None:
        enterprise_id = (getattr(viewer, "enterprise_id", "") or "").strip()
        rows = [
            row for row in rows
            if row.menu_type != MENU_TYPE_CUSTOM or (row.enterprise_id or "") == enterprise_id
        ]
    children_map: dict[str, list[Menu]] = {}
    for row in rows:
        children_map.setdefault(row.parent_id or "", []).append(row)

    def walk(parent_id: str) -> list[dict]:
        return [
            {
                "id": menu.id,
                "name": menu.name,
                "level": menu.level,
                "menuType": menu.menu_type,
                "path": menu.path,
                "children": walk(menu.id),
            }
            for menu in children_map.get(parent_id, [])
        ]

    return walk("")
