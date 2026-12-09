"""角色 × 侧边栏菜单项绑定。

**只在「普通用户」的侧边栏渲染时生效**，管理员及以上完全不受约束（见 ``scope_for``）。

三条规则值得单独记一笔：

0. **候选只有「非管理员可见」的菜单**：``Menu.visible=False``（含父级隐藏、级联下来的子孙）
   一律不下发、不可选。可见性由 ``apps/menus/visibility.py`` 统一判定，
   角色授权**不能穿透**它——勾了也看不到的菜单，根本不该出现在候选里。
1. **候选只有可跳转的叶子菜单**：有 ``path``、没有子项、启用中。
   分组节点（无 path）不入库——分组是靠「祖先补全」算出来的，
   单独存分组会让「勾了父级却没有子项」变成点不开的空目录。
2. **「不限制」与「指定菜单项」是两个档，由 ``Role.menu_scope`` 明确表达**：

   * ``all``（默认）：不限制，普通用户看到**全部非管理员可见**的菜单（不是全部菜单）；
   * ``custom``：只显示绑定的菜单项。此时**允许 0 条**——表示「一个都不给看」，
     前端会展示「无可见菜单」提示页。

   为什么不把「0 条绑定」直接当成「不限制」：绑定表是外键级联删除的，
   管理员把菜单删掉几条后绑定会被动减少，如果此时回退成「不限制」，
   等于删菜单就悄悄放开了权限（fail-open）。所以「是否限制」必须由角色上的开关决定，
   绑定表只负责「限制成哪几条」。
3. **整体替换**：保存时先删后插（同一事务），前端提交的是一份完整清单，
   避免「增量 diff」在并发下出现半新半旧。
"""
from __future__ import annotations

from django.db import transaction
from django.db.models import Q

from apps.common.exceptions import BadRequest
from apps.menus import visibility
from apps.menus.models import (
    MENU_TYPE_CUSTOM,
    MENU_TYPE_SYSTEM,
    SCOPE_TYPE_MENU,
    SCOPE_TYPE_PAGE,
    Menu,
    RoleActionScope,
    RoleMenu,
    RoleTopbarItem,
    TopBar,
    TopBarItem,
)

SCOPE_LABELS = {
    MENU_TYPE_SYSTEM: "系统侧边栏",
    MENU_TYPE_CUSTOM: "自定义侧边栏",
}

# **对所有人固定可见**的菜单：首页、个人中心。
#
# 它们不参与「角色可见菜单」的取舍：即便角色的可见范围被收窄到只剩一个页面，
# 这两项也始终出现在侧边栏里（同时也保证用户永远有一个可落地的首页）。
# 角色弹窗里它们会被勾上并置灰，不能取消；保存时后端再强制补一次，
# 防止有人绕过界面直接调接口把它们删掉。
ALWAYS_VISIBLE_PATHS = ("/dashboard", "/profile")


def always_visible_ids() -> set[str]:
    """当前库中「固定可见」菜单的 id（被停用/删除时自动缺席）。"""
    return set(Menu.objects.filter(path__in=ALWAYS_VISIBLE_PATHS).values_list("id", flat=True))


def is_always_visible(menu) -> bool:
    return (getattr(menu, "path", "") or "") in ALWAYS_VISIBLE_PATHS


# **不参与操作权限配置**的菜单：与固定可见项同一批（首页、个人中心）。
#
# 规则（三条链路必须一致）：
#   * 生成：权限弹窗不为它们出行，候选载荷带 ``actionExempt``；
#   * 保存：即便老数据 / 老客户端送上来，也直接丢弃，不落库；
#   * 校验：这两个页面上任何用户都视为拥有全部动作（增 / 删 / 改），不看角色配置。
# 这样「开启 / 调整权限配置」永远不会把用户自己的首页和个人中心锁死。
ACTION_EXEMPT_PATHS = ALWAYS_VISIBLE_PATHS

# 归一化后的比较表：去查询串、去尾斜杠、小写
_ACTION_EXEMPT_KEYS = frozenset(
    path.rstrip("/").lower() for path in ACTION_EXEMPT_PATHS if path
)


def path_only(raw: str | None) -> str:
    """取路径部分：截掉 ``?`` 参数与 ``#`` 锚点，再去末尾斜杠（**保留大小写**）。

    菜单路径允许带查询参数（页面接口扩展用），但「跳转 / 匹配 / 定位菜单」
    一律只看 ``?`` 前的路径。这是 `selectors.path_only` 的同口径版本 ——
    这里单独实现一份是因为 ``selectors`` 反向 import 了本模块，不能循环依赖。
    """
    text = (raw or "").strip()
    if not text:
        return ""
    base = text.split("?", 1)[0].split("#", 1)[0].strip()
    if len(base) > 1:
        base = base.rstrip("/") or "/"
    return base


def normalize_action_path(page_path: str) -> str:
    """页面路径归一化：去掉查询串 / 锚点 / 末尾斜杠并小写，用于「固定页」判断。"""
    raw = (page_path or "").strip()
    for sep in ("#", "?"):
        raw = raw.split(sep)[0]
    raw = raw.strip().rstrip("/").lower()
    return raw or "/"


def is_action_exempt_path(page_path: str) -> bool:
    """该页面是否**不参与**操作权限配置（首页 / 个人中心）。"""
    return normalize_action_path(page_path) in _ACTION_EXEMPT_KEYS


# **恒定全权、且不写进 T_ROLE_ACTION_SCOPE** 的页面（顶栏项）：
#
#   * AI 助手 → 智能体（``/ai/chat``）/ 充值（``/ai/recharge``）：
#     同一功能的两个入口，只给其中一个会让用户「问完问题没地方充值」；
#   * 文件管理 → 个人文件（``/files/personal``）：每个账号的私有空间，
#     同时也是模块落地页，收窄了会出现「进了模块却没有可操作项」。
#
# 三条链路必须一致（与固定可见项同款）：
#   * 保存：老数据 / 老客户端送上来也静默丢弃，不落库；
#   * 回显：历史记录不下发、不展示为可配置项；
#   * 解析：只要页面可见，直接返回全部动作，不看角色配置。
ACTION_LOCKED_PATHS = ("/ai/chat", "/ai/recharge")
ACTION_LOCKED_FULL_PATHS = ("/files/personal",)

_LOCKED_BASE_KEYS = frozenset(path.rstrip("/").lower() for path in ACTION_LOCKED_PATHS if path)
_LOCKED_FULL_KEYS = frozenset(path.strip().lower() for path in ACTION_LOCKED_FULL_PATHS if path)


def is_action_locked_path(page_path: str) -> bool:
    """该页面是否「恒为全部权限、且不参与细分配置」。

    * AI 两个入口按路径判定；
    * 个人文件按**完整页面路径** `/files/personal` 判定——同一 `/files` 下的
      行政 / 人事 / 工程文件（`/files/hr` 等）是正常可配置项，不能被一起锁掉。
    """
    raw = (page_path or "").strip()
    if not raw:
        return False
    if raw.lower() in _LOCKED_FULL_KEYS:
        return True
    return normalize_action_path(raw) in _LOCKED_BASE_KEYS


def is_action_exempt_menu(menu) -> bool:
    """该菜单是否**不参与**操作权限配置（首页 / 个人中心）。"""
    return is_action_exempt_path(getattr(menu, "path", "") or "")


# **不参与「顶栏项可见范围」配置**的顶栏导航项：(顶栏组 code, 导航项完整路径)。
#
# 目前只有「文件管理 → 个人文件」：
#   * 个人文件是每个账号的私有空间，也是「文件管理」模块的默认落地页 ——
#     侧边栏点「文件管理」就进这里，所以它对所有人**恒可见**，收窄了反而会
#     出现「进了模块但顶栏没有可高亮项」的裂口；
#   * 因此它不是可配置的权限项：候选里不出现、保存时静默丢弃、过滤时永远保留。
#     同一组的「行政 / 人事 / 工程文件」照常按角色勾选（它们各有独立目录）。
TOPBAR_SCOPE_EXEMPT: set[tuple[str, str]] = {("files-nav", "/files/personal")}


def is_topbar_item_exempt(bar_code: str, path: str) -> bool:
    """该顶栏项是否**不参与**角色配置（恒定可见）。"""
    return ((bar_code or "").strip(), (path or "").strip()) in TOPBAR_SCOPE_EXEMPT


def exempt_topbar_paths(bar_code: str) -> set[str]:
    """某个顶栏组里「恒定可见、不参与配置」的项路径。"""
    code = (bar_code or "").strip()
    return {path for group_code, path in TOPBAR_SCOPE_EXEMPT if group_code == code}


# 「这个组已配置，但一项都不允许」的**哨兵路径**。
#
# 为什么需要：`RoleTopbarItem` 的存量语义是「0 条记录 = 不限制」。当一组里
# 唯一恒定的项（个人文件）被排除在配置之外时，「三个作用域一个都不勾」会写出 0 条记录，
# 于是退化成「全部可见」—— 权限配置反而放开。写一条永远匹配不上任何导航项的哨兵，
# 既能把「已配置且全不允许」表达清楚，又不用把个人文件存成一条权限记录。
TOPBAR_SCOPE_NONE = "*"


def _is_sentinel(path: str) -> bool:
    return (path or "").strip() == TOPBAR_SCOPE_NONE



def bindable_menu_rows(viewer=None) -> list[Menu]:
    """可绑定的菜单项（按通道 → 排序返回）。

    三个硬条件，和侧边栏渲染保持同一口径：

    * **非管理员可见**（``visible=True``，且祖先链上没有不可见的）——
      「仅管理员可见」的菜单不下发、不可选，普通用户本来也看不到它；
    * 启用中、可跳转（有 path）、不是分组节点；
    * 自定义菜单只给当前企业的（``viewer`` 传 None 表示内部全量视角）。
    """
    rows = list(
        Menu.objects.filter(enabled=True)
        .exclude(path="")
        .order_by("menu_type", "sort", "created_at")
    )
    # 有子项的节点 = 分组，不可跳转
    parent_ids = set(Menu.objects.exclude(parent_id=None).values_list("parent_id", flat=True))
    hidden = visibility.hidden_menu_ids()
    enterprise_id = (getattr(viewer, "enterprise_id", "") or "").strip() if viewer else ""
    result = []
    for row in rows:
        if row.id in parent_ids:
            continue
        if row.id in hidden:
            continue
        if row.menu_type == MENU_TYPE_CUSTOM and (row.enterprise_id or "").strip() != enterprise_id:
            continue
        result.append(row)
    return result


def _group_names() -> dict[str, str]:
    """菜单 id → 所属分组名（用**一级菜单**的名字，弹窗里按侧边栏分块）。

    例：``/demo/form`` → 「示例中心」，``/system/user`` → 「系统管理」，
    一级叶子（首页 / 外部文档）就用它自己的名字。
    """
    rows = list(Menu.objects.all().values("id", "parent_id", "name"))
    by_id = {row["id"]: row for row in rows}
    names: dict[str, str] = {}
    for row in rows:
        cursor = row["id"]
        seen: set[str] = set()
        root = row
        while True:
            if cursor in seen:
                break
            seen.add(cursor)
            node = by_id.get(cursor)
            if node is None:
                break
            root = node
            if not node["parent_id"]:
                break
            cursor = node["parent_id"]
        names[row["id"]] = root["name"]
    return names


def _bar_paths(
    bars: list[TopBar], enterprise_id: str | None = None
) -> dict[str, list[tuple[str, str]]]:
    """批量取「{顶栏组 id: [(path, title), ...]}」，按组内顺序展开（含二 / 三级）。

    **路径是唯一身份**：顶栏项路径一律是纯路径、互不重复（文件管理：`/files/personal`、
    `/files/hr`…），所以每条记录天然对应「哪一项」，不需要再靠查询串区分。
    """
    if not bars:
        return {}
    queryset = TopBarItem.objects.filter(topbar_id__in=[bar.id for bar in bars])
    if enterprise_id is not None:
        # 与展示口径完全一致：系统内置项对所有人可见，自定义项只对本企业可见。
        # 不裁剪的话，角色权限页会列出别家企业的项，授权了也不会渲染（空权限）。
        queryset = queryset.filter(
            Q(is_system=True) | Q(enterprise_id=(enterprise_id or "").strip())
        )
    rows = list(queryset.order_by("sort", "created_at"))
    by_parent: dict[tuple[str, str | None], list] = {}
    for row in rows:
        by_parent.setdefault((row.topbar_id, row.parent_id), []).append(row)

    def walk(topbar_id: str, parent_id: str | None) -> list[tuple[str, str]]:
        collected: list[tuple[str, str]] = []
        for row in by_parent.get((topbar_id, parent_id), []):
            path = (row.path or "").strip()
            if path:
                collected.append((path, row.title))
            collected.extend(walk(topbar_id, row.id))
        return collected

    return {bar.id: walk(bar.id, None) for bar in bars}


def _item_paths_by_bar(bar_ids) -> dict[str, list[str]]:
    """「{顶栏组 id: [导航项路径, ...]}」（保留查询串）。"""
    ids = [bar_id for bar_id in set(bar_ids or []) if bar_id]
    if not ids:
        return {}
    grouped: dict[str, list[str]] = {}
    for bar_id, path in TopBarItem.objects.filter(topbar_id__in=ids).values_list("topbar_id", "path"):
        text = (path or "").strip()
        if text:
            grouped.setdefault(bar_id, []).append(text)
    return grouped


def _expand_stored_paths(rows: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """把存量记录对齐到「组内真实存在的导航项」（按**路径部分**比对）。

    菜单路径允许带查询参数，所以「这一项还在不在」不能用原串精确比较，
    统一用 `path_only` 截掉参数后比对（参数差异不影响判定）。
    不命中的记录**原样保留**，由上层按「找不到该项目 = 不显示」处理；
    **绝不**按前缀展开，否则会把别的页面一起放行（越权）。
    """
    if not rows:
        return []
    expanded: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for bar_id, stored in rows:
        path = (stored or "").strip()
        if not path:
            continue
        key = (bar_id, path)
        if key in seen:
            continue
        seen.add(key)
        expanded.append(key)
    return expanded


def topbar_items_map(role_ids: list[str]) -> dict[str, list[dict]]:
    """批量取角色的顶栏项可见范围（列表页回显用，避免 N+1）。"""
    mapping: dict[str, list[dict]] = {role_id: [] for role_id in role_ids}
    if not role_ids:
        return mapping
    rows = list(
        RoleTopbarItem.objects.filter(role_id__in=role_ids).values_list(
            "role_id", "topbar_id", "path"
        )
    )
    by_role: dict[str, list[tuple[str, str]]] = {}
    for role_id, topbar_id, path in rows:
        by_role.setdefault(role_id, []).append((topbar_id, path))
    for role_id, stored in by_role.items():
        mapping[role_id] = [
            {"topbarId": bar_id, "path": path}
            for bar_id, path in _expand_stored_paths(stored)
            # 哨兵（"已配置但一项都不允许"）不是权限项，不下发
            if not _is_sentinel(path)
        ]
    return mapping


def topbar_scope_for(viewer) -> set[str] | None:
    """当前用户被允许看到的顶栏项路径集合；``None`` = 不限制。

    与 ``scope_for`` 同一口径：管理员 / 未绑角色 / ``menu_scope != custom`` → 不限制；
    角色有记录才收紧（0 条 = 不限制，兼容存量角色）。

    路径是**完整页面路径**：同一 `/files` 下的多个顶栏项（`/files/hr` 等）
    要能分别授权。老记录（只存了 `/files`）在读取时展开成组内同 base 的全部项，
    等价于升级前的「整组可见」。
    """
    if viewer is None:
        return None
    if bool(getattr(viewer, "can_manage", False)):
        return None
    role_id = getattr(viewer, "custom_role_id", None)
    if not role_id:
        return None
    role = getattr(viewer, "custom_role", None)
    if role is None:
        from apps.accounts.models import Role

        role = Role.objects.filter(pk=role_id).only("menu_scope").first()
    if role is None or role.menu_scope != "custom":
        return None
    rows = list(
        RoleTopbarItem.objects.filter(role_id=role_id).values_list("topbar_id", "path")
    )
    paths = {path for _, path in _expand_stored_paths(rows)}
    return paths or None


# 动作固定顺序：与 Role.action_list / 前端表单保持一致（后两项用于部门、员工审核流转）
ACTION_ORDER = ("add", "delete", "edit", "audit", "unaudit")


def _normalize_actions_text(value) -> str:
    """把「增 / 删 / 改」归一化成 ``"add,delete"`` 这种固定顺序的文本。

    与 ``services.normalize_actions`` 口径一致（都**允许空**）：
    按菜单项细分时，「三项都不勾」是合法语义（这个菜单项只读），
    空串即「显式禁止」，与「没有记录 = 继承全局」区分开。
    """
    if value is None:
        return ""
    if isinstance(value, str):
        items = [item.strip() for item in value.replace("，", ",").split(",")]
    elif isinstance(value, (list, tuple, set)):
        items = [str(item).strip() for item in value]
    else:
        raise BadRequest("操作权限格式不正确（应为数组）")
    lowered = {item.lower() for item in items if item}
    unknown = sorted(lowered - set(ACTION_ORDER))
    if unknown:
        raise BadRequest(f"操作权限取值不合法：{'、'.join(unknown)}")
    return ",".join(action for action in ACTION_ORDER if action in lowered)


def _split_actions(text: str) -> set[str]:
    return {item for item in (text or "").split(",") if item}


def action_scope_map(role_ids: list[str]) -> dict[str, list[dict]]:
    """批量取角色的「按菜单项细分权限」（列表页回显用，避免 N+1）。

    固定可见项（首页 / 个人中心）的历史记录**不下发**：它们不参与权限配置，
    下发只会让弹窗回显出一行配了也没用的「假权限项」。
    """
    mapping: dict[str, list[dict]] = {role_id: [] for role_id in role_ids}
    if not role_ids:
        return mapping
    rows = list(
        RoleActionScope.objects.filter(role_id__in=role_ids).values_list(
            "role_id", "scope_type", "scope_key", "actions"
        )
    )
    menu_ids = {key for _, scope_type, key, _ in rows if scope_type == SCOPE_TYPE_MENU}
    menu_paths = (
        dict(Menu.objects.filter(id__in=menu_ids).values_list("id", "path")) if menu_ids else {}
    )
    for role_id, scope_type, scope_key, actions in rows:
        if scope_type == SCOPE_TYPE_PAGE and (
            is_action_exempt_path(scope_key) or is_action_locked_path(scope_key)
        ):
            continue
        if scope_type == SCOPE_TYPE_MENU and (
            is_action_exempt_path(menu_paths.get(scope_key, ""))
            or is_action_locked_path(menu_paths.get(scope_key, ""))
        ):
            continue
        mapping.setdefault(role_id, []).append(
            {
                "scopeType": scope_type,
                "scopeKey": scope_key,
                "actions": [item for item in ACTION_ORDER if item in _split_actions(actions)],
            }
        )
    return mapping



def _replace_action_scope(role, raw_items, selected_menus: list[Menu]) -> int:
    """整体替换角色的「按菜单项细分权限」。

    校验口径与可见范围完全一致：

    * ``scopeType='menu'`` 的 key 必须是**当前可见范围里的菜单 id**；
    * ``scopeType='page'`` 的 key 必须是这些模块顶栏组里的**可跳转路径**；
    * 传空数组 = 清空细分配置（回落到 ``Role.actions``）。

    固定可见项（首页 / 个人中心）的条目**静默丢弃**（不报 400）：
    老数据 / 老客户端还会送上来，直接拒绝会让用户「保存不了」，
    而这两个页面本就不该有权限项——丢掉即可，顺带把历史记录清干净。

    不做增量 diff：整份重写，避免并发下出现「半新半旧」。
    """
    menu_ids = {menu.id for menu in selected_menus}
    menu_paths = {menu.id: (menu.path or "") for menu in selected_menus}
    # 不依赖「是否在可见范围里」：老客户端可能送一个没勾选的固定页 id，也要照样丢掉
    exempt_menu_ids = always_visible_ids()
    bar_ids = {
        menu.topbar_id for menu in selected_menus if menu.topbar_enabled and menu.topbar_id
    }
    bars = list(TopBar.objects.filter(id__in=bar_ids)) if bar_ids else []
    # 页面作用域按**完整路径**授权：每个文件管理页都有自己的路径
    # （`/files/personal`、`/files/hr`…），可以分别配置增删改。
    all_pages = [
        item_path
        for items in _bar_paths(bars, getattr(role, "enterprise_id", "") or "").values()
        for item_path, _ in items
    ]
    # 参数不参与判定：组内路径统一截成「路径部分」，与前端提交的 scopeKey 同口径比较
    allowed_full = {path_only(p) for p in all_pages}

    wanted: dict[tuple[str, str], str] = {}
    for raw in raw_items or []:
        data = raw or {}
        scope_type = str(data.get("scopeType") or "").strip().lower()
        scope_key = str(data.get("scopeKey") or "").strip()
        if scope_type not in (SCOPE_TYPE_MENU, SCOPE_TYPE_PAGE):
            raise BadRequest("操作权限的作用域类型不合法（应为 menu / page）")
        if not scope_key:
            raise BadRequest("操作权限缺少作用域标识")
        # 固定可见项：不生成、不落库（首页 / 个人中心恒为全部动作）
        if scope_type == SCOPE_TYPE_MENU and scope_key in exempt_menu_ids:
            continue
        if scope_type == SCOPE_TYPE_PAGE and (
            is_action_exempt_path(scope_key) or is_action_locked_path(scope_key)
        ):
            continue
        if scope_type == SCOPE_TYPE_MENU and is_action_locked_path(menu_paths.get(scope_key, "")):
            # 菜单级指向的也是锁定页（如 AI 模块菜单本身）：同样不落库
            continue
        if scope_type == SCOPE_TYPE_MENU and scope_key not in menu_ids:
            raise BadRequest("操作权限只能配置在「可见范围」里已选的侧边栏菜单项上")
        if scope_type == SCOPE_TYPE_PAGE and path_only(scope_key) not in allowed_full:
            raise BadRequest(f"顶栏菜单项「{scope_key}」不在所选模块的顶栏组内")
        wanted[(scope_type, scope_key)] = _normalize_actions_text(data.get("actions"))

    RoleActionScope.objects.filter(role=role).delete()
    if not wanted:
        return 0
    RoleActionScope.objects.bulk_create(
        [
            RoleActionScope(role=role, scope_type=scope_type, scope_key=scope_key, actions=actions)
            for (scope_type, scope_key), actions in wanted.items()
        ]
    )
    return len(wanted)


def action_list_for(role, page_path: str = "") -> set[str]:
    """某个角色在**指定页面**上实际拥有的动作集合（后端唯一判定入口）。

    解析顺序（与前端 ``utils/permissions.resolveActions`` 一致）：

    1. 页面级记录（顶栏菜单项，按完整路径 → 再去掉查询串的路径匹配）；
    2. 菜单级记录（侧边栏菜单项，按页面路径反查菜单 id，并沿祖先链找模块入口）；
    3. 都没有 → ``Role.actions``（全局默认，存量角色行为不变）。

    **固定可见项（首页 / 个人中心）是例外**：不受任何配置影响，
    任何角色（含没绑角色的用户）在这两个页面上都返回全部动作——
    配置里存了它们的记录也一律忽略（见 ``ACTION_EXEMPT_PATHS``）。

    ``actions`` 为空串表示「这个菜单项什么都不许做」，与「没有记录」是两件事。
    """
    if is_action_exempt_path(page_path) or is_action_locked_path(page_path):
        # 固定页 / 锁定页（AI 两入口、个人文件）：可见即全部动作，不看角色配置
        return set(ACTION_ORDER)
    if role is None:
        return set()
    rows = list(
        RoleActionScope.objects.filter(role_id=getattr(role, "id", "")).values_list(
            "scope_type", "scope_key", "actions"
        )
    )
    if not rows:
        return set(role.action_list)

    page_map: dict[str, str] = {}
    menu_map: dict[str, str] = {}
    for scope_type, scope_key, actions in rows:
        if scope_type == SCOPE_TYPE_PAGE:
            page_map[scope_key] = actions
        elif scope_type == SCOPE_TYPE_MENU:
            menu_map[scope_key] = actions

    # 路径即身份：参数不参与判定，先截成路径部分再比对（见 menus.selectors.path_only）
    path = path_only(page_path) or "/"
    base = path
    if path:
        if path in page_map:
            return _split_actions(page_map[path])
        # 菜单级：页面 → 菜单 id → 沿祖先链找（分组节点自身不参与配置）
        # 路径已改为企业内唯一，必须限定「本企业 + 系统菜单」，否则可能命中别家企业的同名路径。
        # 库里的菜单路径可能带参数（`/files/personal?tab=1`），所以按「路径部分」匹配：
        # 先按前缀粗筛，再在 Python 里用 path_only 精确比对。
        menu_owner = (getattr(role, "enterprise_id", "") or "").strip()
        path_queryset = Menu.objects.filter(path__startswith=base)
        if menu_owner:
            path_queryset = path_queryset.filter(
                Q(menu_type="system") | Q(enterprise_id=menu_owner)
            )
        else:
            path_queryset = path_queryset.filter(menu_type="system")
        cursor = next(
            (
                menu_id
                for menu_id, stored in path_queryset.values_list("id", "path")
                if path_only(stored) == base
            ),
            None,
        )
        seen: set[str] = set()
        while cursor and cursor not in seen:
            seen.add(cursor)
            if cursor in menu_map:
                return _split_actions(menu_map[cursor])
            cursor = Menu.objects.filter(id=cursor).values_list("parent_id", flat=True).first()
    return set(role.action_list)


def action_scope_payload(user) -> dict[str, list[str]]:
    """当前用户「页面路径 → 动作集合」的覆盖表（bootstrap 下发，前端按路径取按钮状态）。

    只下发**确实配置过**的记录：没有记录的页面由前端回落到 ``rolePermissions``，
    与后端解析顺序保持一致。``menu`` 作用域会转成菜单路径；``page`` 作用域**保留查询串**
    （`/files/hr` 与 `/files/admin` 是两条不同的配置）。
    同一路径两者都有时页面级优先。固定可见项（首页 / 个人中心）不下发。
    """
    if user is None or bool(getattr(user, "can_manage", False)):
        return {}
    role = getattr(user, "custom_role", None)
    if role is None:
        return {}
    rows = list(
        RoleActionScope.objects.filter(role_id=role.id).values_list(
            "scope_type", "scope_key", "actions"
        )
    )
    if not rows:
        return {}
    menu_ids = [key for scope_type, key, _ in rows if scope_type == SCOPE_TYPE_MENU]
    menus = (
        dict(Menu.objects.filter(id__in=menu_ids).values_list("id", "path")) if menu_ids else {}
    )
    result: dict[str, list[str]] = {}
    # 先菜单级，再页面级（后者覆盖前者）
    for keep_page in (False, True):
        for scope_type, scope_key, actions in rows:
            if (scope_type == SCOPE_TYPE_PAGE) is not keep_page:
                continue
            if scope_type == SCOPE_TYPE_PAGE:
                # 页面作用域：路径即身份（纯路径，不含查询串）
                path = (scope_key or "").strip()
            else:
                path = (menus.get(scope_key, "") or "").strip()
            if not path:
                continue
            # 固定可见项不参与权限配置：下发只会让前端多出一条永远不生效的覆盖
            if is_action_exempt_path(path) or is_action_locked_path(path):
                continue
            result[path] = [item for item in ACTION_ORDER if item in _split_actions(actions)]
    return result


def _default_item_path(menu: Menu, paths: list[str]) -> str:
    """模块的「默认顶栏项」：模块自己的路由（**完整匹配，允许带查询串**）→ 否则组首项。

    完整匹配很关键：文件管理三个作用域都是 `/files`，只比路径的话
    「行政文件」也会被当成模块的默认项而被锁死。
    """
    if not paths:
        return ""
    own = (menu.path or "").strip()
    return own if own and own in paths else paths[0]


def _replace_topbar_scope(role, raw_items, selected_menus: list[Menu]) -> int:
    """整体替换角色的顶栏项可见范围（与 RoleMenu 同事务、同「整体替换」语义）。

    * 只接受「已选模块且启用顶栏」的组，路径必须在该组导航项里 → 否则 400；
    * **恒定项（`TOPBAR_SCOPE_EXEMPT`，如「个人文件」）不接受、不落库** ——
      它对所有人恒可见，收窄了反而让模块落地页没有可高亮的项；
    * **强制补齐默认项**：模块自己的路径（在组内）→ 否则组首项，
      保证「点侧边栏进入模块」时顶栏一定有一项可见；默认项本身是恒定项时跳过
      （恒定项本来就不会被过滤，补了也是一条废记录）；
    * 空集合（没有已选模块）→ 清空记录。
    """
    module_bars: dict[str, Menu] = {}
    for menu in selected_menus:
        if menu.topbar_enabled and menu.topbar_id:
            module_bars.setdefault(menu.topbar_id, menu)
    if not module_bars:
        RoleTopbarItem.objects.filter(role=role).delete()
        return 0

    bars = list(TopBar.objects.filter(id__in=module_bars.keys()))
    code_by_bar = {bar.id: (bar.code or "") for bar in bars}
    paths_by_bar = _bar_paths(bars, getattr(role, "enterprise_id", "") or "")
    wanted: list[tuple[str, str]] = []

    def add(topbar_id: str, path: str) -> None:
        if path and (topbar_id, path) not in wanted:
            wanted.append((topbar_id, path))

    for raw in raw_items or []:
        data = raw or {}
        topbar_id = str(data.get("topbarId") or "").strip()
        path = (str(data.get("path") or "")).strip()
        if topbar_id not in module_bars:
            raise BadRequest("顶栏可见范围只能配置在「已选模块」的顶栏组上")
        code = code_by_bar.get(topbar_id, "")
        if is_topbar_item_exempt(code, path):
            # 恒定项：静默丢弃（老前端 / 老数据送上来也不落库）
            continue
        # 按「路径部分」匹配（参数不参与判定）：与组内任一同路径项命中即算在组内
        allowed = {path_only(item_path) for item_path, _ in paths_by_bar.get(topbar_id, [])}
        if path_only(path) in allowed:
            add(topbar_id, path)
            continue
        raise BadRequest(f"顶栏项「{path}」不在该模块的顶栏组内")

    for topbar_id, menu in module_bars.items():
        code = code_by_bar.get(topbar_id, "")
        paths = [path_only(item_path) for item_path, _ in paths_by_bar.get(topbar_id, [])]
        default = _default_item_path(menu, paths)
        if default and not is_topbar_item_exempt(code, default):
            add(topbar_id, default)
        # 该组一条记录都没有 → 会被读成「不限制」（存量语义），
        # 于是「一个作用域都不给」变成「全部可见」。用哨兵显式表达「已配置且全不允许」。
        if not any(wanted_bar == topbar_id for wanted_bar, _ in wanted):
            wanted.append((topbar_id, TOPBAR_SCOPE_NONE))

    RoleTopbarItem.objects.filter(role=role).delete()
    RoleTopbarItem.objects.bulk_create(
        [
            RoleTopbarItem(role=role, topbar_id=topbar_id, path=path)
            for topbar_id, path in wanted
        ]
    )
    return len(wanted)


def candidate_payload(viewer=None) -> list[dict]:
    """给角色弹窗的「可见菜单项」候选（**仍然是叶子**，附祖先链供前端建树）。

    候选**只包含非管理员可见的菜单**：管理员专属（``visible=False``，含父级隐藏的子孙）
    一律不下发、不可勾选 —— 否则勾了也不会显示，保存与回显必然对不上。

    为什么要带 ``ancestorIds / ancestorNames``：前端改成了层级复选树，而分组节点
    本身不入候选（勾了会变成点不开的空目录）。带上「从根到父」的链，前端就能把
    叶子挂回真实的分组下、并支持「整组勾选」；提交时仍然只送叶子 id，与既有接口一致。
    """
    groups = _group_names()
    rows = list(Menu.objects.all().values("id", "parent_id", "name"))
    by_id = {row["id"]: row for row in rows}

    def chain_of(menu_id: str) -> tuple[list[str], list[str]]:
        """从根到**父级**的 id / 名称链（不含自己），顺序为一级 → 直接父级。"""
        ids: list[str] = []
        names: list[str] = []
        cursor = by_id.get(menu_id, {}).get("parent_id")
        seen: set[str] = set()
        while cursor and cursor not in seen:
            seen.add(cursor)
            node = by_id.get(cursor)
            if node is None:
                break
            ids.append(node["id"])
            names.append(node["name"])
            cursor = node["parent_id"]
        ids.reverse()
        names.reverse()
        return ids, names

    bindable = bindable_menu_rows(viewer)
    bar_ids = {
        row.topbar_id for row in bindable if row.topbar_enabled and row.topbar_id
    }
    bars = {bar.id: bar for bar in TopBar.objects.filter(id__in=bar_ids)} if bar_ids else {}
    bar_items = (
        _bar_paths(list(bars.values()), getattr(viewer, "enterprise_id", "") or "")
        if bars
        else {}
    )

    payload = []
    for row in bindable:
        ancestor_ids, ancestor_names = chain_of(row.id)
        bar = bars.get(row.topbar_id) if (row.topbar_enabled and row.topbar_id) else None
        bar_code = (bar.code or "") if bar else ""
        items = bar_items.get(bar.id, []) if bar else []
        exempt = exempt_topbar_paths(bar_code) if bar else set()
        default_path = _default_item_path(row, [path for path, _ in items]) if bar else ""
        payload.append(
            {
                "id": row.id,
                "name": row.name,
                "path": row.path,
                "menuType": row.menu_type,
                "scopeLabel": SCOPE_LABELS.get(row.menu_type, row.menu_type),
                # 分组名（例：「示例中心」「人员管理」），保留给旧调用方
                "groupName": groups.get(row.id, ""),
                "external": bool(row.external),
                # 固定可见：界面置灰勾选、不可取消
                "alwaysVisible": is_always_visible(row),
                # 不参与操作权限配置（首页 / 个人中心）：弹窗不为它生成权限项
                "actionExempt": is_action_exempt_menu(row),
                # 树的层级信息：直接父级、层级、从根到父的链
                "parentId": row.parent_id or "",
                "level": row.level,
                "ancestorIds": ancestor_ids,
                "ancestorNames": ancestor_names,
                # 该模块启用了顶栏时，带上组内**全部**导航项（前端做「顶栏项可见范围」）。
                # 每项带两个标记：
                #   locked = 模块默认项（落地页）+ 恒定全权页（AI 助手两入口）→ 默认勾选、置灰不可取消；
                #   exempt = 恒定可见项（文件管理 → 个人文件）→ 同样锁定，但保存时不落库。
                "topbarId": bar.id if bar else "",
                "topbarName": bar.name if bar else "",
                "topbarItems": (
                    [
                        {
                            "path": path,
                            "title": title,
                            # 锁定可见：模块默认项 + AI 助手两入口
                            # （个人文件不标 locked，它走 exempt：恒可见且不落库）
                            "locked": (bool(default_path) and path == default_path)
                            or path in ACTION_LOCKED_PATHS,
                            "exempt": path in exempt,
                        }
                        for path, title in items
                    ]
                    if bar
                    else []
                ),
                # 恒定可见、不参与配置的项（如「个人文件」）：界面用它写说明文案
                "topbarExemptItems": (
                    [{"path": path, "title": title} for path, title in items if path in exempt]
                    if bar
                    else []
                ),
                # 模块的默认顶栏项（完整路径）：不在这里的 topbarItems 中 = 它是恒定项，无需锁定
                "topbarDefaultPath": default_path,
            }
        )
    return payload


def menu_ids_of_role(role_id: str) -> list[str]:
    return list(
        RoleMenu.objects.filter(role_id=role_id)
        .order_by("menu__menu_type", "menu__sort", "menu__created_at")
        .values_list("menu_id", flat=True)
    )


def menu_ids_map(role_ids: list[str]) -> dict[str, list[str]]:
    """批量取多个角色的绑定（列表页回显用，避免 N+1）。

    会把「已经不可见 / 已停用」的旧绑定过滤掉：菜单改成「仅管理员可见」之后，
    历史绑定仍然躺在表里，但界面上它既不可选也不可见 —— 不过滤就会出现
    「列表显示 5 项、打开抽屉只有 3 项」的回显不一致。
    """
    mapping: dict[str, list[str]] = {role_id: [] for role_id in role_ids}
    if not role_ids:
        return mapping
    hidden = visibility.hidden_menu_ids()
    enabled = set(Menu.objects.filter(enabled=True).values_list("id", flat=True))
    for role_id, menu_id in RoleMenu.objects.filter(role_id__in=role_ids).values_list("role_id", "menu_id"):
        if menu_id in hidden or menu_id not in enabled:
            continue
        mapping.setdefault(role_id, []).append(menu_id)
    return mapping


def normalize_scope(value, default: str = "all") -> str:
    """把前端传的可见范围归一化：``all`` / ``custom``，其它值按默认处理。"""
    text = str(value or "").strip().lower()
    return text if text in ("all", "custom") else default


def set_role_menus(
    role,
    menu_ids,
    viewer=None,
    scope: str | None = None,
    topbar_items=None,
    action_scopes=None,
) -> int:
    """整体替换某个角色的可见菜单。

    ``scope`` 不传时按「有内容 → custom，没内容 → all」推断（兼容只传 menuIds 的调用方）。

    * ``all``：不限制，绑定清单没有意义（直接清空，切回 custom 时由界面重新选）；
    * ``custom``：按清单过滤。**固定可见项（首页/个人中心）无条件补齐**——
      界面把它们置灰，但接口不能只依赖前端；清空选择时也会留下这两条，
      否则库里没有绑定、界面却显示已勾选，回显会前后不一致。

    只接受**候选范围内**的 id：已删除 / 已停用 / 无路由 / 别家企业的自定义菜单
    一律拒绝，避免前端拿到旧列表提交后写入一条永远匹配不上的绑定。
    """
    raw = menu_ids if isinstance(menu_ids, (list, tuple, set)) else []
    wanted: list[str] = []
    for item in raw:
        text = str(item or "").strip()
        if text and text not in wanted:
            wanted.append(text)

    resolved_scope = normalize_scope(scope) if scope is not None else ("custom" if wanted else "all")

    if resolved_scope == "all":
        with transaction.atomic():
            RoleMenu.objects.filter(role=role).delete()
            # 不限制时顶栏也不限制：清掉旧的顶栏可见范围，避免切回 custom 后残留
            RoleTopbarItem.objects.filter(role=role).delete()
            if role.menu_scope != "all":
                role.menu_scope = "all"
                role.save(update_fields=["menu_scope", "updated_at"])
            # 「不限制」时权限仍然按菜单项细分：可见对象是全部候选菜单
            if action_scopes is not None:
                _replace_action_scope(role, action_scopes, bindable_menu_rows(viewer))
        return 0

    allowed_rows = bindable_menu_rows(viewer)
    allowed = {row.id for row in allowed_rows}
    for row in allowed_rows:
        if is_always_visible(row) and row.id not in wanted:
            wanted.append(row.id)

    invalid = [menu_id for menu_id in wanted if menu_id not in allowed]
    if invalid:
        raise BadRequest(
            f"有 {len(invalid)} 个菜单项不可选（仅管理员可见、已停用、已删除或没有可跳转的路由），"
            "请刷新后重新选择"
        )

    with transaction.atomic():
        RoleMenu.objects.filter(role=role).delete()
        # 先删后插 + 去重过的 id 列表，正常路径不会撞 UQ_ROLE_MENU；
        # 不用 ignore_conflicts（SQL Server 后端不保证支持），让唯一约束真正当兜底
        RoleMenu.objects.bulk_create([RoleMenu(role=role, menu_id=menu_id) for menu_id in wanted])
        if role.menu_scope != "custom":
            role.menu_scope = "custom"
            role.save(update_fields=["menu_scope", "updated_at"])
        # 顶栏项可见范围：只在显式传了字段时替换（不传 = 保持原值 / 存量不限制）
        selected = [row for row in allowed_rows if row.id in set(wanted)]
        if topbar_items is not None:
            _replace_topbar_scope(role, topbar_items, selected)
        # 按菜单项细分的「增 / 删 / 改」：同样只在显式传了字段时替换
        if action_scopes is not None:
            _replace_action_scope(role, action_scopes, selected)
    return len(wanted)


def scope_for(viewer) -> set[str] | None:
    """当前用户被允许看到的菜单 id 集合；``None`` 表示不限制。

    返回 ``set()``（空集合）也是一种明确结果：**一条都不给看**，
    侧边栏为空，前端落「无可见菜单」页。

    不限制（``None``）的三种情况：

    * 内部视角（``viewer is None``，seed / 迁移 / 管理端全量）；
    * 超级管理员与管理员（``can_manage``）—— 需求要求他们始终看到完整侧边栏；
    * 角色的 ``menu_scope='all'``（默认档：不限制）。

    **没有绑定角色的普通用户不再「看全部」**：默认只给固定可见的首页与个人中心
    （``ALWAYS_VISIBLE_PATHS``）。放在这里而不是前端过滤，是因为同一份结果同时驱动
    侧边栏树、`blockedPaths`（地址栏直访拦截）和顶栏裁剪，前端绕不过去。
    """
    if viewer is None:
        return None
    if bool(getattr(viewer, "can_manage", False)):
        return None
    role_id = getattr(viewer, "custom_role_id", None)
    if not role_id:
        # 既不是管理员、也没有角色 → 只保留首页 + 个人中心（其余不可见、不可访问）
        return always_visible_ids()
    # 只有 custom 档才做过滤；all 档即便有历史绑定记录也忽略（以角色上的开关为准）
    role = getattr(viewer, "custom_role", None)
    if role is not None and role.menu_scope != "custom":
        return None
    if role is None:
        from apps.accounts.models import Role

        role = Role.objects.filter(pk=role_id).only("menu_scope").first()
        if role is None or role.menu_scope != "custom":
            return None
    return set(RoleMenu.objects.filter(role_id=role_id).values_list("menu_id", flat=True))


def expand_with_ancestors(menu_ids: set[str], parent_of: dict[str, str | None]) -> set[str]:
    """把「允许的叶子」补上它的所有祖先，否则父分组不渲染、子项也显示不出来。

    只补祖先，**不补兄弟**：父分组因「有可见子项」而出现，兄弟菜单仍然不可见。
    """
    allowed = set(menu_ids)
    for menu_id in list(menu_ids):
        cursor = parent_of.get(menu_id)
        # parent_of 里没有的 id（脏数据 / 已被删）直接跳过，不会死循环
        while cursor and cursor not in allowed:
            allowed.add(cursor)
            cursor = parent_of.get(cursor)
    return allowed
