"""菜单 / 顶栏的写入逻辑与校验。

所有入口校验集中在这里，保证「接口能改」和「数据库里是什么」之间没有缝隙：

1. 系统菜单（``menu_type=system``）任何写操作都直接拒绝——只能看；
2. 最多三级，且自定义菜单只能挂在自定义菜单下（否则等于间接改系统菜单树）；
3. 启用顶栏就必须绑定一个存在的顶栏，**且必须属于同一个通道**：
   系统侧边栏只绑系统顶栏、自定义侧边栏只绑自定义顶栏（见 ``channels.py``）；
3.1 一个顶栏组只服务**一个**模块（不同模块的顶栏内容不复用）；
3.2 启用顶栏的模块，其路由路径必须取自该顶栏组内某个导航项（见 ``_assert_path_from_topbar``）；
4. 同一个路由路径不能被两个菜单占用，否则标签页标题会互相覆盖。
"""
from __future__ import annotations

import logging

from django.db import transaction
from django.db.models import Max, Q

from apps.common.exceptions import BadRequest, Forbidden, NotFound, ServerException
from apps.menus import channels, selectors, visibility
from apps.menus.models import (
    MAX_MENU_LEVEL,
    MENU_TYPE_CUSTOM,
    MENU_TYPE_SYSTEM,
    SCOPE_TYPE_MENU,
    SCOPE_TYPE_PAGE,
    Menu,
    RoleActionScope,
    TopBar,
    TopBarItem,
)

logger = logging.getLogger(__name__)


def _text(data: dict, key: str, label: str, *, required: bool = True, max_length: int = 32) -> str:
    value = data.get(key)
    text = "" if value is None else str(value).strip()
    if required and not text:
        raise BadRequest(f"{label}不能为空")
    if len(text) > max_length:
        raise BadRequest(f"{label}长度不能超过 {max_length} 个字符")
    return text


def _normalize_path(raw: str, external: bool, *, allow_blank: bool = False, label: str = "路由路径") -> str:
    """规范化菜单 / 顶栏项的路径（**允许携带查询串**，原样保存）。

    规则（侧边栏菜单与顶栏导航项**完全一致**）：

    * 外部链接：必须 ``http://`` / ``https://`` 开头；
    * 普通路径：**不得为空**，**路径部分**必须以 ``/`` 开头；
    * ``?`` 之后的查询参数**原样保留并落库**：它是页面接口扩展的参数来源，
      **不参与**路由跳转、路径匹配与菜单定位（这些判断统一用 `?` 前的路径，见
      `menus.selectors.path_only`）；
    * 只规范化**路径部分**的末尾斜杠（`/a/?x=1` → `/a?x=1`；根 `/` 除外），
      查询串本身一个字符都不改（包括空参数 `?`、多参数 `?a=1&b=2`）；
    * 唯一例外：顶栏「纯分组节点」（有子项、自身不跳转）允许留空，
      由调用方传 ``allow_blank=True``。
    """
    path = (raw or "").strip()
    if not path:
        if allow_blank:
            return ""
        raise BadRequest(f"{label}不能为空，必须以 / 开头，例如 /files/personal")
    if external:
        if not path.lower().startswith(("http://", "https://")):
            raise BadRequest("外部链接必须以 http:// 或 https:// 开头")
        return path
    # 拆成「路径 + 查询串」：只校验 / 规范化路径部分，参数原样带回去
    base, sep, query = path.partition("?")
    base = base.strip()
    if not base.startswith("/"):
        raise BadRequest(f"{label}必须以 / 开头，例如 /report/sales")
    if len(base) > 255:
        raise BadRequest(f"{label}的路径部分过长（超过 255 字符）")
    if len(base) > 1:
        base = base.rstrip("/") or "/"
    return f"{base}{sep}{query}" if sep else base



def _as_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _assert_custom(menu: Menu) -> None:
    if menu.menu_type == MENU_TYPE_SYSTEM:
        raise Forbidden("系统内置菜单不允许修改")


def current_enterprise(actor) -> str:
    """操作人当前所属企业编号（空串表示没绑企业）。"""
    return (getattr(actor, "enterprise_id", "") or "").strip()


def _assert_same_enterprise(record, actor, label: str = "菜单") -> None:
    """自定义数据只能由「所属企业」的人改；系统数据不参与企业隔离。"""
    enterprise_id = (getattr(record, "enterprise_id", "") or "").strip()
    if not enterprise_id:
        return
    if enterprise_id != current_enterprise(actor):
        raise Forbidden(f"无权操作其它企业的{label}")


def _is_platform_admin(actor) -> bool:
    """平台超管：全局（非企业）配置的唯一合法写入者。

    判据与 ``apps.ai.services.is_super_user`` 一致（只认 ``role``）；
    这里不跨模块 import，避免 menus 反向依赖 ai。
    """
    return (getattr(actor, "role", "") or "") == "superuser"


def assert_topbar_writable(topbar: TopBar, actor, *, allow_system_admin: bool = False) -> None:
    """顶栏组的统一归属护栏：**所有写入口都必须先过这里**。

    * 系统内置组是**全局**数据（``enterprise_id`` 为空、被所有企业共用）：
      默认拒绝一切写入（元数据以 seed 为准）；``allow_system_admin=True`` 时允许
      平台超管做「受保护合并」（只增自定义项，内置项仍不可改）。
    * 自定义组只能由**所属企业**的人写。这里显式挡掉 ``enterprise_id`` 为空的
      「无主组」——``_assert_same_enterprise`` 对空值是直接放行的，不能只靠它。
    """
    if topbar.is_system:
        if allow_system_admin and _is_platform_admin(actor):
            return
        raise Forbidden(
            "系统内置顶栏组是全局配置，仅平台管理员可做受保护合并；"
            "如需按企业定制，请新建本企业的顶栏组"
        )
    owner = (topbar.enterprise_id or "").strip()
    if not owner:
        raise Forbidden("该顶栏组缺少所属企业（无主数据），已锁定为只读")
    if owner != current_enterprise(actor):
        raise Forbidden("无权操作其它企业的顶栏组")


def _assert_owner_invariant(topbar: TopBar) -> None:
    """组级归属不变式：系统组必须无企业，自定义组必须有企业。

    挡住两种坏数据：``(is_system=True, enterprise_id=X)`` 和
    ``(is_system=False, enterprise_id='')``。后者尤其危险——它会让所有归属校验
    「失败即放行」，等于对全平台开放。
    """
    owner = (topbar.enterprise_id or "").strip()
    if topbar.is_system and owner:
        raise BadRequest("系统内置顶栏组不能归属某个企业")
    if not topbar.is_system and not owner:
        raise BadRequest("自定义顶栏组必须指定所属企业")


def _assert_topbar_usable(topbar: TopBar, actor) -> None:
    """菜单侧绑定顶栏组时的可用性校验。

    系统组对全局可用（通道校验已把它限定给系统菜单）；
    自定义组必须同企业，且不能是「无主组」。
    """
    if topbar.is_system:
        return
    owner = (topbar.enterprise_id or "").strip()
    if not owner:
        raise BadRequest("该顶栏组缺少所属企业，无法绑定，请重新创建")
    if actor is not None and owner != current_enterprise(actor):
        raise Forbidden("无权绑定其它企业的顶栏组")


def _require_enterprise(actor) -> str:
    """创建自定义数据时必须先绑企业，否则数据会成为「无主」状态。"""
    enterprise_id = current_enterprise(actor)
    if not enterprise_id:
        raise BadRequest("当前账号未绑定企业，无法创建自定义菜单/顶栏组")
    return enterprise_id


def _ensure_file_scopes(enterprise_id: str) -> None:
    """菜单 / 顶栏项保存后，立刻补齐它们对应的文件管理根目录；**失败即阻断本次保存**。

    规则（与 ``apps.filestore.scopes`` 一致）：任何**文件管理页**（菜单 ``component``
    或顶栏项 ``view_component`` 为 ``file-manage``）都要有了一份 ``<企业根>/<uuid>``
    管理根目录。判定**只看视图标识**，与路径写法无关 —— 自定义路径（如 ``/test``）
    的文件页同样立即建目录。

    为什么不再「只记 warning」：目录建不出来时，配置照常落库的结果是
    「菜单点得开、页面 500、还没人知道原因」。目录是文件管理的业务前置条件，
    与建企业 / 建号同口径：先建目录，建不出来就让整笔操作失败（事务回滚）。
    """
    if not enterprise_id:
        return
    from apps.filestore import scopes as file_scopes  # 局部导入：menus 是上层业务

    try:
        file_scopes.sync_route_scopes(enterprise_id, force=True)
    except ServerException:
        raise
    except Exception as exc:  # noqa: BLE001 - 统一转成可读的业务错误
        logger.warning("补建文件管理根目录失败：%s", enterprise_id, exc_info=True)
        raise ServerException(
            "文件管理目录创建失败，配置未保存；请检查文件存储根目录是否可写", code=500
        ) from exc


def _purge_file_scopes(
    enterprise_id: str,
    pages=None,
    *,
    reason: str = "",
    ignore_live: bool = False,
) -> list[str]:
    """清理「页面入口已经不在了」的文件作用域（`T_FILE_SCOPE` 行 + 磁盘目录）。

    与 ``_ensure_file_scopes`` 配对：那边负责「配了页面就建目录」，这边负责
    「页面删了 / 改路径了就收干净」。不清理会留下**看不到、也点不进**的孤儿
    UUID 目录和 `T_FILE_SCOPE` 行（删除菜单 / 顶栏项后的典型残留）。

    **按路径定向清理**（`pages` 来自被删对象自身），而不是全表猜哪些是孤儿：
    关联关系直接取自刚删掉的那几个菜单 / 顶栏项的 `path`，不受判定口径影响，
    既不会漏清，也不会误清别的页面。

    ``pages`` 为空时退回全表巡检（`purge_orphan_scopes`），供存量兜底使用。

    清理失败**不阻断**删除动作（菜单 / 顶栏项已经删了，配置残留只记 error 日志），
    所以这里统一吞异常 —— 与「建档失败要回滚」相反，删除侧不制造新的失败点。
    """
    code = (enterprise_id or "").strip()
    if not code:
        return []
    from apps.filestore import scopes as file_scopes  # 局部导入：menus 是上层业务

    try:
        if pages:
            return file_scopes.purge_scopes_for_pages(
                code, pages, reason=reason or "页面入口已删除", ignore_live=ignore_live
            )
        return file_scopes.purge_orphan_scopes(code)
    except Exception:  # noqa: BLE001 - 清残留失败不该让删除本身失败
        logger.warning("清理孤儿文件作用域失败：%s（%s）", code, reason, exc_info=True)
        return []


def _item_paths(items) -> set[str]:
    """收集一组导航项（含子项）的路径，用于删除后定向清理文件作用域。

    ``items`` 可以是 list，也可以是 ``TopBar.items`` 这类 RelatedManager（会自动求值）。
    ``children`` 同理（反查管理器），所以每一步都先 ``list()`` 再展开。
    """
    paths: set[str] = set()
    stack = list(items or [])
    while stack:
        item = stack.pop()
        path = (getattr(item, "path", "") or "").strip()
        if path:
            paths.add(path)
        children = getattr(item, "children", None)
        if children is not None:
            stack.extend(list(children.all() if hasattr(children, "all") else children))
    return paths


def _ensure_path_unique(path: str, exclude_id: str = "", enterprise_id: str = "") -> None:
    """路由在本**企业视角内**的唯一性：``(路径部分, 参数键值对)`` 不能完全重复。

    **与顶栏项判重同一口径**（`selectors.param_pairs`），2026-12-08 统一：

    * **完整路由相同才算重复**：`/test?x=2` 与 `/test?x=2`、`/test?x=2&y=3` 与 `/test?y=3&x=2`
      （参数顺序无关）→ 重复；
    * **参数值不同 → 不同路由，允许共存**：`/test?x=2` 与 `/test?x=4` ✅；
    * **参数组合不同 → 不同路由，允许共存**：`/test?x=4` 与 `/test?x=4&y=3` ✅；
    * 无参 vs 带参：`/a` 与 `/a?x=1` ✅ 可共存；`/a` 与 `/a?` ❌ 重复（空参数 = 无参数）；
    * 不同企业可用同一路由（各自的路由表互不影响）；
    * 系统菜单（``menu_type='system'``、``enterprise_id=''``）全平台共用，
      自定义菜单即便企业编号不同也**不能**占用它的同一路由。

    > 口径演进：原先是 `route_key = (路径部分, 参数名集合)`，只看参数**名**，
    > 会把 `/test?x=2` 与 `/test?x=4` 判成重复 —— 与顶栏项规则不一致，且不符合
    > "参数值不同的入口应当允许"的业务诉求。现统一为**完整路由**比较。

    注意：库上的过滤唯一索引 ``UQ_MENU_ENT_PATH(path, enterprise_id)`` 约束的是**完整串**，
    拦不住「参数顺序不同但等价」，所以这条规则只能由服务层判。
    """
    if not path:
        return
    base = selectors.path_only(path)
    if not base:
        return
    target = (base, selectors.param_pairs(path))
    queryset = Menu.objects.filter(path__startswith=base)
    if exclude_id:
        queryset = queryset.exclude(pk=exclude_id)
    if enterprise_id:
        queryset = queryset.filter(
            Q(menu_type=MENU_TYPE_SYSTEM) | Q(enterprise_id=enterprise_id)
        )
    # 前缀只是粗筛，最终按「路径部分 + 参数键值对」精确比对，避免 `/ab` 误伤 `/a`
    exists = None
    for menu in queryset:
        if (selectors.path_only(menu.path), selectors.param_pairs(menu.path)) == target:
            exists = menu
            break
    if exists:
        if exists.menu_type == MENU_TYPE_SYSTEM:
            raise BadRequest(
                f"路由「{path}」与系统菜单「{exists.name}」（{exists.path}）重复，请换一个参数值"
            )
        raise BadRequest(
            f"路由「{path}」与本企业菜单「{exists.name}」（{exists.path}）重复："
            "完整路由（含参数值）相同的条目不允许重复"
        )


def _ensure_topbar_path_not_taken_by_menu(
    path: str,
    *,
    enterprise_id: str = "",
    exclude_item_id: str = "",
    submitted_paths: dict | None = None,
) -> None:
    """**对称拦截**：顶栏项的路径部分不得与任何侧边栏菜单的默认路由相同。

    与 `_ensure_path_not_taken_by_topbar` 互为镜像 —— 那边拦"菜单抢顶栏路径"，
    这边拦"顶栏抢菜单路径"，两侧口径完全一致：**只比 `?` 之前的路径部分**。

    **唯一的例外：用于"启动顶栏"的菜单项**（`topbar_enabled=True`）。
    这类菜单的路径本来就**必须**取自顶栏组内的某个导航项
    （`_assert_path_from_topbar`），天然与顶栏项同路径 —— 不能拦，否则顶栏模块无法配置。

    ```text
    侧边栏菜单 /test（未启用顶栏）  + 顶栏项 /test          → ❌ 拒绝
    侧边栏菜单 /test（未启用顶栏）  + 顶栏项 /test?x=1      → ❌ 拒绝（路径部分相同）
    侧边栏菜单 /test/a/b            + 顶栏项 /test          → ✅ 允许（不同路径）
    侧边栏菜单 /test（启用顶栏）    + 顶栏项 /test          → ✅ 允许（启动顶栏的菜单，例外）
    ```

    企业隔离：只比同企业（或系统菜单 `enterprise_id=''`）的菜单。
    """
    base = selectors.path_only(path)
    if not base:
        return

    # 库里的菜单（排除启用顶栏的 —— 那类是"启动顶栏"的菜单项，允许同路径）
    qs = Menu.objects.filter(path__startswith=base).exclude(path="").exclude(topbar_enabled=True)
    if enterprise_id:
        qs = qs.filter(Q(enterprise_id=enterprise_id) | Q(menu_type=MENU_TYPE_SYSTEM))
    for m in qs:
        if not selectors.paths_conflict(base, m.path):
            continue
        # 系统菜单全平台共用，任何企业都不能抢
        raise BadRequest(
            f"路由「{path}」与{'系统' if m.menu_type == MENU_TYPE_SYSTEM else '本企业'}"
            f"侧边栏菜单「{m.name}」（{m.path}）路径冲突：顶栏导航项不能与侧边栏菜单共用"
            f"同一路径「{base}」，仅参数不同不能绕过。"
            "请换一条独立路径，或让该菜单启用顶栏并绑定到本顶栏组"
        )


def _ensure_path_not_taken_by_topbar(
    path: str,
    *,
    topbar: TopBar | None,
    topbar_enabled: bool,
    enterprise_id: str = "",
) -> None:
    """**未启用顶栏**的侧边栏菜单，其路由路径不得与任何顶栏项**同基础路径或互为前缀**。

    ★ 硬性隔离规则（2026-12-08 明确，取代此前的"完整路由相同才算重复"）：

    侧边栏与顶栏是**两套独立的导航体系**，同一基础路径只能归属其中一方。
    仅靠"不同查询参数"绕开校验是不允许的。

    * ❌ 顶栏已有 `/test?x=2&y=2` → 侧边栏填 `/test`、`/test?x=4`、`/test?k=9` **全部拒绝**
      （基础路径相同，参数差异不构成"另一个页面"）；
    * ❌ **前缀冲突也算**：顶栏已有 `/test`，侧边栏填 `/test/detail` 或 `/test2` 中**以 `/test` 开头**的
      —— 按路径段边界比对，`/test/detail` 冲突，`/test2` **不冲突**（不是 `/test` 的子路径）；
    * ✅ 侧边栏可以用 `/ces?y=5` 只要顶栏里没有 `/ces` 及其前缀/子路径。

    **为什么按路径段边界而不是裸字符串前缀**：
    ```text
    /test  与 /test/detail  → 冲突（后者是前者的子路径）
    /test  与 /test2        → 不冲突（`test2` 是不同的段，不是 `test` 的子路径）
    ```
    裸 `startswith` 会把 `/test2` 误判成 `/test` 的子路径，错误拦截正常路由。

    **保留的参数能力**（不受本规则影响）：
      · 侧边栏菜单之间仍可 `/a?x=1` 与 `/a?x=2` 共存（`_ensure_path_unique`，完整路由比较）；
      · 顶栏项之间仍可参数不同共存（`_ensure_topbar_item_path_unique`）；
      · 本条**只**隔离「侧边栏 ↔ 顶栏」这一对，不改变各自内部的规则。

    **绑定顶栏的菜单不受限**：那条路走 `_assert_path_from_topbar`（必须取自组内导航项），
    本来就是"复用顶栏路由"，这正是把路径交给顶栏管理的合法方式。

    企业隔离：系统顶栏组全平台共用，任何企业都不能占用其基础路径；
    企业自定义顶栏组只约束同企业。
    """
    if not path or topbar_enabled:
        return
    base = selectors.path_only(path)
    if not base:
        return

    # 只比**路径部分完全相同**（忽略 `?` 后的参数），不判父子关系：
    #   ✅ 允许：顶栏 `/test/a/b` + 侧边栏 `/test`、`/test/a`（不同页面，各自独立）
    #   ❌ 拒绝：顶栏 `/test` + 侧边栏 `/test?x=1`（路径部分都是 `/test`）
    # 粗筛用 startswith(base) 即可覆盖"顶栏路径以 base 开头"的情况；
    # 完全相同的情形下 base 必然是对方的前缀，能被命中。
    qs = TopBarItem.objects.filter(path__startswith=base).exclude(path="")
    for item_path, title, bar_name, bar_code, bar_ent in qs.values_list(
        "path", "title", "topbar__name", "topbar__code", "topbar__enterprise_id"
    ):
        if not selectors.paths_conflict(base, item_path):
            continue
        # 企业隔离：系统组对所有人可见；企业组只约束同企业
        is_system_bar = not (bar_ent or "").strip()
        if not is_system_bar and enterprise_id and bar_ent != enterprise_id:
            continue
        raise BadRequest(
            f"路由「{path}」与顶栏组「{bar_name or bar_code}」的导航项「{title}」"
            f"（{item_path}）路径冲突：未启用顶栏的侧边栏菜单不能与顶栏共用"
            f"同一路径「{base}」，仅参数不同不能绕过。"
            "请换一条独立路径，或启用顶栏并绑定到该顶栏组"
        )


def _ensure_topbar_item_path_unique(
    path: str,
    topbar: TopBar,
    *,
    exclude_id: str = "",
    sibling_paths: dict[str, str] | None = None,
) -> None:
    """顶栏导航项的路径在**全平台范围内**唯一：``(路径部分, 参数键值对集合)`` 不能重复。

    **业务规则（重点）**：参数名可以相同，但**参数值不能相同**。
    同一条路由（含参数值）在任何一个顶栏组里只能出现一次，
    ——否则两个入口指向同一个"带同样参数的同一页面"，高亮、点击、面包屑全都会串。

    判重口径（``selectors.param_pairs``，比菜单侧更严，把**取值**也算进身份）：

    * ✅ 可共存：`/a`、`/a?x=1`、`/a?x=2`、`/a?x=1&y=2` —— 参数集合或取值不同；
    * ❌ 算重复：`/a?x=1` 与 `/a?x=1`（一模一样）；
    * ❌ 算重复：`/a?x=1&y=2` 与 `/a?y=2&x=1`（顺序不同，值同）；
    * ❌ 算重复：`/a?x=1&y=2` 与 `/a?x=1&&y=2`（空段被忽略）；
    * ❌ 算重复：`/a` 与 `/a?`（空参数 = 无参数）；
    * ❌ 算重复：`/a` 与 `/a/`（末尾斜杠被规范化）。
    * ⚠ **跨顶栏组同样算重复**：`files-nav` 建过 `/test?y=2&x=1`，
      `sys-menu-nav` 就**不能**再建 `/test?y=2&x=1`（这是本次修复的核心）。

    为什么必须在这里判：顶栏项**没有**库级唯一索引，而且整组替换是「先删后建」，
    只靠数据库约束的话，重复会在落库后才暴露、甚至悄悄并存。

    ``sibling_paths``：本次提交里**已经处理过的节点** ``{(路径部分, 参数键值对): 原始路径}``
    （递归时同一份，跨层级共享），拦住「同一次提交里写了两个等价路由」（此时库里还没写入）。
    """
    if not path:
        return
    # 判重身份：路径部分 + **完整参数键值对**（值也要一致才算重复）
    target = (selectors.path_only(path), selectors.param_pairs(path))
    if sibling_paths is not None:
        dup = sibling_paths.get(target)
        if dup:
            raise BadRequest(f"路径重复：「{path}」与本次提交里的「{dup}」相同，请换一个参数值")
        sibling_paths[target] = path

    # 跨顶栏组全量比对（不限本组：同一个带参路由在全平台只能有一个入口）
    queryset = TopBarItem.objects.filter(path__startswith=target[0])
    if exclude_id:
        queryset = queryset.exclude(pk=exclude_id)
    for item_path, title, bar_code in queryset.values_list("path", "title", "topbar__code"):
        same = (selectors.path_only(item_path), selectors.param_pairs(item_path)) == target
        if not same:
            continue
        where = f"顶栏组「{bar_code}」的" if bar_code else "另一个"
        raise BadRequest(
            f"路径重复：「{path}」已被{where}导航项「{title}」使用（{item_path}）；"
            "参数名可以相同，但参数值不能重复，请换一个参数值"
        )


def _resolve_parent(parent_id: str | None, current: Menu | None) -> Menu | None:
    if not parent_id:
        return None
    try:
        parent = Menu.objects.get(pk=parent_id)
    except Menu.DoesNotExist as exc:
        raise BadRequest("上级菜单不存在") from exc

    if parent.menu_type == MENU_TYPE_SYSTEM:
        # 系统**分组节点**（无路由、非外链）允许挂自定义子菜单：分组只是折叠容器，
        # 让用户在内置分组下扩展自己的页面是其设计用途；
        # 系统**叶子**（有路由）不行——再挂子项就没有可点击的落点了。
        if parent.path or parent.external:
            raise BadRequest("只能在系统「分组节点」下添加子菜单（叶子菜单不能再挂子项）")
    if parent.level >= MAX_MENU_LEVEL:
        raise BadRequest(f"最多支持 {MAX_MENU_LEVEL} 级菜单")
    if current and parent.id == current.id:
        raise BadRequest("上级菜单不能是自己")
    if current and _is_descendant(parent, current):
        raise BadRequest("上级菜单不能是自己的子菜单")
    return parent


def _is_descendant(candidate: Menu, ancestor: Menu) -> bool:
    """判断 ``candidate`` 是否是 ``ancestor`` 的子孙（最多 3 层，递归成本可忽略）。"""
    if not candidate.parent_id:
        return False
    if candidate.parent_id == ancestor.id:
        return True
    return _is_descendant(candidate.parent, ancestor)


def _next_sort(parent: Menu | None) -> int:
    """同级下一个排序值（从 1 开始）。

    新增菜单不再让用户手填排序：直接排到同级末尾，渲染序号（``custom-1-2`` 这类）
    由 ``selectors.assign_order_keys`` 按最终顺序现算，所以两者永远一致。
    """
    current = Menu.objects.filter(parent=parent).aggregate(value=Max("sort"))["value"]
    return (current or 0) + 1


def _assert_path_from_topbar(topbar: TopBar | None, path: str, menu_name: str = "") -> None:
    """启用顶栏的模块，路由路径必须取自该顶栏组内某个导航项的跳转路径。

    比较**只看路径部分**（`selectors.path_only` 截掉 `?` 参数）：
    菜单 `/files/personal?tab=1` 与顶栏项 `/files/personal` 指向同一个页面，
    参数差异不应被判成「不在组内」。参数本身不参与定位，只随菜单一起保存。
    """
    if topbar is None or not path:
        return
    allowed = set(selectors.jumpable_item_paths(topbar.items.all()))
    if selectors.path_only(path) not in allowed:
        tail = f"「{menu_name}」" if menu_name else ""
        raise BadRequest(
            f"启用顶栏后，{tail}路由路径必须取自顶栏组「{topbar.name}」内的导航项"
            f"（当前为 {path}）"
        )


def _resolve_topbar(
    data: dict,
    enabled: bool,
    menu_type: str,
    menu: Menu | None = None,
    actor=None,
) -> TopBar | None:
    """解析「绑定顶栏组」。

    * 节点菜单项（有下级的分组）不允许启用顶栏；
    * 关闭「启用顶栏」只关展示开关，**保留关联关系**——顶栏组的「关联菜单项」里
      仍然能看到它（标注未启用），再次打开时不用重新选一遍；
    * 只有同一通道的顶栏组才能绑（系统↔系统、自定义↔自定义）；
    * 自定义顶栏组只能被**本企业**的菜单绑定（``_assert_topbar_usable``），
      否则 A 企业的菜单会挂到 B 企业的顶栏上，既越权也视觉错乱；
    * **一个顶栏组可以被多个菜单共用（1:n）**：不同模块可以有各自的默认路由，
      同时共享同一条顶栏；解析时按「当前页所属模块」定位，不靠组反推模块。
    """
    if menu is not None and enabled and is_group_node(menu):
        raise BadRequest(f"「{menu.name}」是分组节点，不能启用顶栏")
    if not enabled:
        return menu.topbar if menu is not None else None
    topbar_id = data.get("topbarId") or ""
    if not topbar_id:
        raise BadRequest("启用顶栏组后必须绑定一个顶栏组")
    try:
        topbar = TopBar.objects.get(pk=topbar_id)
    except TopBar.DoesNotExist as exc:
        raise BadRequest("绑定的顶栏组不存在") from exc
    channels.ensure_binding(menu_type, topbar)
    _assert_topbar_usable(topbar, actor)
    # 1:n：同一顶栏组允许被多个菜单引用，这里不做任何排他/转移
    return topbar


@transaction.atomic
def _sync_child_visibility(menu: Menu) -> int:
    """父子联动：父级「仅管理员可见」时，自身与所有子孙一并置为不可见。

    返回被级联改动的子孙数量（0 表示没触发）。挂到 ``menu.visibility_note`` 上，
    由视图层拼进提示语，让管理员知道「我选了可见、但存下来是不可见」。
    """
    hidden = visibility.hidden_menu_ids()
    forced = bool(menu.parent_id) and menu.parent_id in hidden
    if forced and menu.visible:
        Menu.objects.filter(pk=menu.pk).update(visible=False)
        menu.visible = False

    cascaded = visibility.cascade_descendants([menu.id]) if not menu.visible else 0
    if forced:
        menu.visibility_note = "父级为「仅管理员可见」，该项已同步为「仅管理员可见」"
        if cascaded:
            menu.visibility_note += f"，并级联 {cascaded} 个子项"
    elif cascaded:
        menu.visibility_note = f"其下 {cascaded} 个子项已同步为「仅管理员可见」"
    return cascaded


def _inherit_component_from_base(
    component: str, path: str, enterprise_id: str = "", *, exclude_menu_id: str = ""
) -> str:
    """页面视图自动继承：**参数形式的路径继承其「无参数基路径」的视图标识**。

    规则：同一路径允许「无参数」与「带参数」共存（`/a` 与 `/a?x=1`），
    **参数形式本身不单独指定视图** —— 当 `/a` 存在且配了视图标识时，
    `/a?x=1` 未填视图就自动填充为 `/a` 的视图，保证「同一个页面就是同一个页面」。

    * ``component`` 已填 → 原样返回（显式指定优先，允许覆盖）；
    * 路径没有参数，或已存在同路径同参数集合的路由（属于别的用途） → 原样返回；
    * 查 `/a`（无参数形式）的视图标识：本企业自定义菜单优先，其次系统菜单；
    * 查不到就保持空（交由前端按兜底路由渲染）。

    顶栏项同理：`TopBarItem.component` 为空时本就会继承「同路径菜单」的 component，
    这里补上的是「带参数 → 无参数基路径」这一层。
    """
    comp = (component or "").strip()
    if comp:
        return comp
    base = selectors.path_only(path)
    if not base:
        return comp
    # ① 同路径**无参数形式**的菜单（`/a?x=1` 继承 `/a` 的视图）。
    #    路径本身无参数时也用 base 查自己 —— 这样 `/a` 能继承"同路径但带参数的菜单"的视图，
    #    满足「同一页面一张视图」。
    queryset = Menu.objects.filter(path__startswith=base).exclude(path="")
    if exclude_menu_id:
        queryset = queryset.exclude(pk=exclude_menu_id)
    if enterprise_id:
        queryset = queryset.filter(Q(enterprise_id=enterprise_id) | Q(menu_type=MENU_TYPE_SYSTEM))
    # 优先取**完全无参数**那条，其次是任意同基础路径的
    exact = next(
        ((row.component or "").strip() for row in queryset
         if (row.path or "").strip() == base and (row.component or "").strip()),
        "",
    )
    if exact:
        return exact
    inherited = next(
        ((row.component or "").strip() for row in queryset
         if selectors.path_only(row.path) == base and (row.component or "").strip()),
        "",
    )
    if inherited:
        return inherited
    # ② 菜单里没有 → 去**顶栏导航项**找（`/test` 这类企业自建页面，视图只存在于顶栏项）。
    #    这是联动规则的另一半：顶栏配好的视图，侧边栏新建同路径菜单时直接沿用。
    items_qs = TopBarItem.objects.filter(path__startswith=base).exclude(path="").exclude(component="")
    if enterprise_id:
        items_qs = items_qs.filter(
            Q(enterprise_id=enterprise_id) | Q(enterprise_id="")
        ).filter(Q(topbar__enterprise_id=enterprise_id) | Q(topbar__enterprise_id=""))
    for item in items_qs:
        if selectors.path_only(item.path) == base:
            comp_val = (item.component or "").strip()
            if comp_val:
                return comp_val
    return ""


def _same_route_open_menu(path: str, enterprise_id: str, menu_type: str) -> Menu | None:
    """找出**同企业、同侧边栏通道**下与 ``path`` 同路由的「未启用顶栏」菜单。

    **同路由 = 路径部分相同**（`selectors.path_only`，忽略 `?` 后的参数）：
    `/cse`、`/cse?x=1`、`/cse?x=2`、`/cse?y=1` 全算同一条路由。

    用途（2026-12-08 规则）：**新增**菜单时若同路由已有未启用顶栏的菜单，
    新菜单的视图必须与它一致（锁定，不允许自选）。

    严格限定范围，避免跨栏 / 跨企业误匹配：
      · 同 `enterprise_id`（系统菜单 `enterprise_id=''` 全平台共用，也要算进来）；
      · 同 `menu_type`（系统侧边栏 vs 自定义侧边栏各查各的）；
      · 只认 `topbar_enabled=False` —— 启用顶栏的菜单视图由顶栏组决定，不参与此规则。
    """
    base = selectors.path_only(path)
    if not base:
        return None
    qs = Menu.objects.filter(path__startswith=base).exclude(path="")
    qs = qs.exclude(topbar_enabled=True).filter(menu_type=menu_type)
    if enterprise_id:
        qs = qs.filter(Q(enterprise_id=enterprise_id) | Q(menu_type=MENU_TYPE_SYSTEM))
    for m in qs.order_by("sort", "id"):
        if selectors.path_only(m.path) == base:
            return m
    return None


@transaction.atomic
def create_menu(data: dict, actor) -> Menu:
    enterprise_id = _require_enterprise(actor)
    parent = _resolve_parent(data.get("parentId"), None)
    if parent is not None:
        _assert_same_enterprise(parent, actor)
    external = _as_bool(data.get("external"))
    # 新建的菜单永远是叶子（子项是之后单独建的），因此**路径必填**
    path = _normalize_path(_text(data, "path", "路由路径", required=False, max_length=255), external)
    _ensure_path_unique(path, enterprise_id=enterprise_id)
    # 视图标识（2026-12-08 规则）：
    #   ① 同企业、同侧边栏下**已存在同路由且未启用顶栏的菜单** → **强制与它一致**（锁定，
    #      忽略请求里传的 component）。`/cse`、`/cse?x=1` 视为同一路由。
    #   ② 否则 → **用用户选的**（新增默认允许改视图）；没选才按路径继承兜底。
    submitted_component = _text(data, "component", "视图标识", required=False, max_length=64)
    sibling = _same_route_open_menu(path, enterprise_id, MENU_TYPE_CUSTOM)
    if sibling is not None:
        component = (sibling.component or "").strip()
    else:
        component = _inherit_component_from_base(
            submitted_component, path, enterprise_id
        )

    topbar_enabled = _as_bool(data.get("topbarEnabled"))
    topbar = _resolve_topbar(data, topbar_enabled, MENU_TYPE_CUSTOM, actor=actor)
    if topbar_enabled:
        _assert_path_from_topbar(topbar, path, _text(data, "name", "菜单名称"))
    else:
        # 未绑定顶栏 → 不能占用顶栏项已用的路由（绑定了才允许复用组内路由）
        _ensure_path_not_taken_by_topbar(
            path,
            topbar=topbar,
            topbar_enabled=topbar_enabled,
            enterprise_id=enterprise_id,
        )

    menu = Menu.objects.create(
        name=_text(data, "name", "菜单名称"),
        icon=_text(data, "icon", "图标", required=False, max_length=64),
        path=path,
        component=component,
        menu_type=MENU_TYPE_CUSTOM,  # 系统菜单只能由 seed 命令写入
        # 企业隔离：自定义菜单永远归属创建人的企业，前端传什么都会被忽略
        enterprise_id=enterprise_id,
        parent=parent,
        level=(parent.level + 1) if parent else 1,
        # 不传 sort 就自动排到同级末尾（界面上的「排序」是只读编号，不再手填）
        sort=_as_int(data.get("sort"), _next_sort(parent)) if data.get("sort") is not None
        else _next_sort(parent),
        topbar_enabled=topbar_enabled,
        topbar=topbar,
        external=external,
        visible=_as_bool(data.get("visible"), True),
        enabled=_as_bool(data.get("enabled"), True),
        description=_text(data, "description", "备注", required=False, max_length=255),
    )
    if not menu.path and not menu.children.exists():
        raise BadRequest("叶子菜单必须填写路由路径")
    # 父菜单加了子项就变成「节点」，节点不允许挂顶栏 → 自动收掉
    _demote_group_node(parent)
    # 父子联动：父级仅管理员可见时，新子项也必须是不可见（否则库里出现「父隐藏子可见」）
    _sync_child_visibility(menu)
    # 文件管理页（component=file-manage）：立刻把它的管理根目录建出来（别等管理员点开文件页才建）
    from apps.filestore import scopes as file_scopes  # 局部导入：menus 是上层业务

    if file_scopes.is_file_page(menu.component, menu.path):
        _ensure_file_scopes(menu.enterprise_id)
    return menu


@transaction.atomic
def update_menu(menu: Menu, data: dict, actor) -> Menu:
    _assert_custom(menu)
    _assert_same_enterprise(menu, actor)

    original_parent_id = menu.parent_id
    # 记下改之前的路由路径：路径被改走 / 视图标识被换成非文件页时，
    # 旧页面可能就此没有入口，需要按这条旧路径定向清理作用域。
    original_path = (menu.path or "").strip()
    # 记下改之前的视图：判断"视图是否真的变了"，只有变了才触发联动
    old_component = (menu.component or "").strip()
    parent = _resolve_parent(data.get("parentId") if "parentId" in data else menu.parent_id, menu)
    if parent is not None:
        _assert_same_enterprise(parent, actor)
    external = _as_bool(data.get("external"), menu.external)
    # 原本就是分组节点（有子项、本来没有 path）时允许继续留空；其余情况路径必填
    is_group = is_group_node(menu)
    submitted_path = str(data.get("path") or "").strip() if "path" in data else (menu.path or "").strip()
    path = _normalize_path(
        submitted_path,
        external,
        allow_blank=is_group and not submitted_path,
    )
    _ensure_path_unique(
        path,
        exclude_id=menu.id,
        enterprise_id=menu.enterprise_id or _require_enterprise(actor),
    )

    topbar_enabled = _as_bool(data.get("topbarEnabled"), menu.topbar_enabled)
    topbar = _resolve_topbar(
        {"topbarId": data.get("topbarId", menu.topbar_id)},
        topbar_enabled,
        menu.menu_type,
        menu,
        actor=actor,
    )
    # 只有本次**显式提交了路径**才强校验「路径取自顶栏组」：
    # 顶栏侧的旧入口（只传 topbarEnabled）不改路径，不应该被这条规则拦掉。
    if topbar_enabled and "path" in data:
        _assert_path_from_topbar(topbar, path, _text(data, "name", "菜单名称") if "name" in data else menu.name)
    # 未绑定顶栏的菜单不能占用顶栏项已用的路由（绑定了才允许复用组内路由）。
    # 只在"本次会改变占用关系"时判（显式提交路径，或从启用顶栏切成不启用）——
    # 避免历史数据里早已存在的冲突把无关的编辑操作全部拦死。
    elif "path" in data or (menu.topbar_enabled and not topbar_enabled):
        _ensure_path_not_taken_by_topbar(
            path,
            topbar=topbar,
            topbar_enabled=topbar_enabled,
            enterprise_id=menu.enterprise_id or _require_enterprise(actor),
        )

    menu.name = _text(data, "name", "菜单名称") if "name" in data else menu.name
    menu.icon = _text(data, "icon", "图标", required=False, max_length=64) if "icon" in data else menu.icon
    menu.path = path
    # 参数形式（`/a?x=1`）未填视图时，自动继承基路径（`/a`）的视图标识；
    # 显式提交了 component 则以提交值为准（允许覆盖继承结果）。
    submitted_component = (
        _text(data, "component", "视图标识", required=False, max_length=64) if "component" in data else menu.component
    )
    menu.component = _inherit_component_from_base(
        submitted_component, path, menu.enterprise_id or "", exclude_menu_id=menu.id
    )
    menu.parent = parent
    menu.level = (parent.level + 1) if parent else 1
    menu.sort = _as_int(data.get("sort", menu.sort), menu.sort)
    menu.topbar_enabled = topbar_enabled
    menu.topbar = topbar
    menu.external = external
    menu.visible = _as_bool(data.get("visible", menu.visible), menu.visible)
    menu.enabled = _as_bool(data.get("enabled", menu.enabled), menu.enabled)
    menu.description = (
        _text(data, "description", "备注", required=False, max_length=255)
        if "description" in data else menu.description
    )
    menu.save()

    # ★ 侧边栏**编辑时**允许改视图；改完要联动到同企业内该路径下所有顶栏项 + 侧边栏菜单。
    #   判据：本次显式提交了 component，且与库里的旧值不同（真的改了才联动，避免无谓写库）。
    #   企业范围用本菜单的归属企业，绝不跨企业。
    # ★ 侧边栏**编辑时**允许改视图；改完只联动**同企业、同侧边栏通道**内
    #   同路由（路径部分相同，忽略参数）的所有菜单项。不碰顶栏 —— 两条通道在路径层面
    #   本就互斥（`_ensure_path_not_taken_by_topbar`），混着同步会越界。
    #   只认未启用顶栏的菜单（启用顶栏的视图由顶栏组决定）。
    if "component" in data:
        old_comp = (old_component or "").strip()
        new_comp = (menu.component or "").strip()
        if new_comp != old_comp and new_comp and path:
            sync_views_by_path(
                {selectors.path_only(path)},
                new_comp,
                menu.enterprise_id or _require_enterprise(actor),
                lock_menu_ids={menu.id},
                scope="menu",
                menu_type=menu.menu_type,
            )

    # 父子联动：设为「仅管理员可见」时，子孙一并置为不可见；父级隐藏时自身也跟随
    _sync_child_visibility(menu)

    # 改层级后，所有子孙的 level 需要重算，否则三级限制会失效
    _relevel_children(menu, menu.level)
    if not menu.path and not menu.children.exists():
        raise BadRequest("叶子菜单必须填写路由路径")
    # 挂到新的上级后，新上级变成节点 → 收掉它的顶栏；本菜单若已有下级也不能留顶栏
    if parent is not None and parent.id != original_parent_id:
        _demote_group_node(parent)
    if menu.topbar_enabled and menu.children.exists():
        menu.topbar_enabled = False
        Menu.objects.filter(pk=menu.pk).update(topbar_enabled=False)
    # 路径/视图标识可能刚改成文件管理页（或从文件页改走），同步一次管理根目录
    from apps.filestore import scopes as file_scopes  # 局部导入：menus 是上层业务

    if file_scopes.is_file_page(menu.component, menu.path):
        _ensure_file_scopes(menu.enterprise_id)
    # 旧路径如果已经不再是「文件管理页」（改路径 / 改成非文件页），按旧路径定向清理
    if original_path and original_path != (menu.path or "").strip():
        _purge_file_scopes(
            menu.enterprise_id, {original_path}, reason=f"菜单改路径（{menu.name}）"
        )
    return menu


@transaction.atomic
def _relevel_children(parent: Menu, parent_level: int) -> None:
    for child in parent.children.all():
        child.level = parent_level + 1
        if child.level > MAX_MENU_LEVEL:
            raise BadRequest(f"最多支持 {MAX_MENU_LEVEL} 级菜单")
        child.save(update_fields=["level", "updated_at"])
        _relevel_children(child, child.level)


def drop_action_scopes_for_menus(menu_ids) -> int:
    """删除指向这些菜单 id 的「菜单级」操作权限（``scope_type='menu'``）。

    ``T_ROLE_ACTION_SCOPE.SCOPE_KEY`` 存菜单 id 且**没有外键**，菜单删除时数据库不会
    自动清理。不清的话会留下指向已删菜单的失效记录：角色权限页仍能读到它，
    但解析时永远命不中，既占数据又让人误以为配置还在。
    """
    ids = [str(menu_id) for menu_id in menu_ids if menu_id]
    if not ids:
        return 0
    deleted, _ = RoleActionScope.objects.filter(
        scope_type=SCOPE_TYPE_MENU, scope_key__in=ids
    ).delete()
    return deleted


def _visible_topbar_paths(enterprise_id: str) -> set[str]:
    """某企业当前可见的顶栏项路径集合（系统项 + 本企业项）。

    页面级作用域的 key 存的是**路径**，写入时允许「完整路径（含 query）」或「去 query 的
    基础路径」两种形态，判定有效性时两种都要算，否则会误删有效配置。
    """
    enterprise_id = (enterprise_id or "").strip()
    rows = (
        TopBarItem.objects.filter(Q(is_system=True) | Q(enterprise_id=enterprise_id))
        .exclude(path="")
        .values_list("path", flat=True)
    )
    # 路径是唯一身份（不含 `?`），无需再做「去查询串」的等价展开
    return {path for path in rows if path}


def drop_orphan_page_scopes(enterprise_id: str) -> int:
    """清理该企业角色里「顶栏项已经不存在」的页面级操作权限（``scope_type='page'``）。

    顶栏导航项整组保存会重建 id，所以页面级 key 用路径而不是 id；相应地，判定是否失效
    不能看 id，而要看**该企业当前仍能看到的顶栏项路径**。只清理本企业角色，
    别家企业即使配了同名路径也不受影响。
    """
    enterprise_id = (enterprise_id or "").strip()
    if not enterprise_id:
        return 0
    valid = _visible_topbar_paths(enterprise_id)
    stale = RoleActionScope.objects.filter(
        scope_type=SCOPE_TYPE_PAGE, role__enterprise_id=enterprise_id
    ).exclude(scope_key__in=valid)
    count = stale.count()
    if count:
        stale.delete()
    return count


@transaction.atomic
def delete_menu(menu: Menu, actor) -> int:
    _assert_custom(menu)
    _assert_same_enterprise(menu, actor)
    enterprise_id = (menu.enterprise_id or "").strip()
    descendants = _descendant_ids(menu)
    ids = descendants + [menu.id]
    # **必须在删之前**收集被删菜单（含子菜单）的路径：关联关系只能从这里拿到，
    # 删完再查就只剩「全表猜孤儿」这一条不可靠的路了。
    doomed_paths = {
        (p or "").strip()
        for p in Menu.objects.filter(id__in=ids).values_list("path", flat=True)
        if (p or "").strip()
    }
    # 先清「菜单级」操作权限：菜单一删，这些记录就没有任何解析意义了
    drop_action_scopes_for_menus(ids)
    Menu.objects.filter(id__in=ids).delete()
    # 菜单入口没了 → 清它对应的文件作用域（T_FILE_SCOPE 行 + 磁盘 UUID 目录）。
    # 仍被其它菜单 / 顶栏项指向的路径会由 `purge_scopes_for_pages` 自动跳过。
    _purge_file_scopes(enterprise_id, doomed_paths, reason=f"删除菜单（{menu.name}）")
    return len(ids)


def _descendant_ids(menu: Menu) -> list[str]:
    result: list[str] = []
    for child in menu.children.all():
        result.append(child.id)
        result.extend(_descendant_ids(child))
    return result


# ---------------------------------------------------------------------------
# 顶栏组
#
# 绑定关系**只有一个事实来源**：Menu.topbar（+ Menu.topbar_enabled）。
# 顶栏组侧不再存 menu_id，所以「菜单弹窗里绑」和「顶栏组弹窗里关联」写的是同一份数据，
# 不可能出现两个字段各自为政、互相覆盖的问题。
# ---------------------------------------------------------------------------
def is_group_node(menu: Menu) -> bool:
    """是否是侧边栏「节点菜单项」（有下级的分组）。

    节点只负责折叠展开，不对应任何页面，所以既不能启用顶栏，也不能被顶栏组关联。
    """
    return menu.children.exists()


def _resolve_binding_menus(data: dict, topbar: TopBar) -> list[Menu] | None:
    """解析「关联菜单项」多值。

    支持 ``menuIds``（数组，多选）与旧的单值 ``menuId``（兼容脚本）。
    两个字段都没传时返回 ``None``，表示「本次不修改关联关系」。
    """
    if "menuIds" in data:
        raw = data.get("menuIds") or []
        if not isinstance(raw, list):
            raise BadRequest("menuIds 必须是数组")
        ids = [str(item).strip() for item in raw if str(item or "").strip()]
    elif "menuId" in data:
        single = str(data.get("menuId") or "").strip()
        ids = [single] if single else []
    else:
        return None

    # 去重但保持顺序
    ordered: list[str] = []
    for menu_id in ids:
        if menu_id not in ordered:
            ordered.append(menu_id)
    if not ordered:
        return []

    menus = list(Menu.objects.filter(id__in=ordered).select_related("topbar", "parent"))
    found = {menu.id: menu for menu in menus}
    missing = [menu_id for menu_id in ordered if menu_id not in found]
    if missing:
        raise BadRequest("关联的菜单项不存在")
    return [found[menu_id] for menu_id in ordered]


def _assert_bindable(topbar: TopBar, menus: list[Menu]) -> None:
    """校验每一个要关联的菜单项。

    * 通道一致（系统顶栏组 ↔ 系统侧边栏，自定义 ↔ 自定义）；
    * 不能是节点菜单项；
    * 一个菜单项最多绑一个顶栏组：已被**其它**顶栏组占用的直接拒绝，
      避免"从这边保存把那边悄悄顶掉"；
    * 一个顶栏组**可以被多个菜单共用**（1:n）：每个菜单各自有默认路由，
      只要它落在本组导航项里即可（`_assert_path_from_topbar` 逐个校验）。
    """
    for menu in menus:
        if is_group_node(menu):
            raise BadRequest(f"「{menu.name}」是分组节点，不能关联顶栏组")
        if (menu.enterprise_id or "") != (topbar.enterprise_id or ""):
            raise BadRequest(f"「{menu.name}」与顶栏组不属于同一企业，不能关联")
        channels.ensure_binding(menu.menu_type, topbar)
        # 启用顶栏 = 模块落地页取顶栏组第一项，所以组里必须有「该菜单路径」这一项，
        # 否则侧边栏点进去会被顶栏组带到别的页面。
        _assert_path_from_topbar(topbar, menu.path, menu.name)
        if menu.topbar_id and menu.topbar_id != topbar.id:
            owner = TopBar.objects.filter(pk=menu.topbar_id).first()
            raise BadRequest(
                f"菜单项「{menu.name}」已绑定顶栏组「{owner.name if owner else '已删除'}」，"
                f"一个菜单项只能绑定一个顶栏组"
            )


def _apply_bindings(topbar: TopBar, menus: list[Menu]) -> None:
    """把「本组关联的菜单项集合」写成目标状态（增量 diff，不整表重写）。

    * 新增的菜单 → 绑到本组并启用展示；
    * 被移除的菜单 → 解绑（同时关掉启用，不留「启用但没绑」）；
    * 原本就在集合里的 → **不动**，这样菜单侧手动关掉「启用顶栏」不会被组侧保存覆盖。
    """
    target = {menu.id for menu in menus}
    current = set(Menu.objects.filter(topbar=topbar).values_list("id", flat=True))

    removed = current - target
    if removed:
        Menu.objects.filter(id__in=removed).update(topbar=None, topbar_enabled=False)

    added = [menu.id for menu in menus if menu.id not in current]
    if added:
        Menu.objects.filter(id__in=added).update(topbar=topbar, topbar_enabled=True)


def _demote_group_node(parent: Menu | None) -> None:
    """某个菜单变成「节点」后，自动收掉它自己的顶栏配置（节点不允许有顶栏）。"""
    if parent is None:
        return
    if parent.topbar_id or parent.topbar_enabled:
        Menu.objects.filter(pk=parent.pk).update(topbar=None, topbar_enabled=False)
        parent.topbar_id = None
        parent.topbar_enabled = False


@transaction.atomic
def create_topbar(data: dict, actor) -> TopBar:
    enterprise_id = _require_enterprise(actor)
    code = _text(data, "code", "顶栏组编码", max_length=64)
    if TopBar.objects.filter(code=code).exists():
        raise BadRequest("顶栏组编码已存在")
    topbar = TopBar.objects.create(
        name=_text(data, "name", "顶栏组名称"),
        code=code,
        description=_text(data, "description", "描述", required=False, max_length=255),
        is_system=False,
        enterprise_id=enterprise_id,
    )
    _assert_owner_invariant(topbar)
    # 先写导航项，再处理关联：关联校验要看「组内有没有该菜单路径的导航项」
    if "items" in data:
        _replace_items(topbar, data.get("items") or [], _owner_of_items(topbar, actor))
    menus = _resolve_binding_menus(data, topbar)
    if menus:
        _assert_bindable(topbar, menus)
        _apply_bindings(topbar, menus)
    # 组里可能已经有指向文件页的导航项：先把各自的管理根目录建好
    _ensure_file_scopes(enterprise_id)
    return topbar


@transaction.atomic
def update_topbar(topbar: TopBar, data: dict, actor) -> TopBar:
    if topbar.is_system:
        raise Forbidden("系统内置顶栏组不允许修改")
    assert_topbar_writable(topbar, actor)
    if "code" in data:
        code = _text(data, "code", "顶栏组编码", max_length=64)
        if TopBar.objects.filter(code=code).exclude(pk=topbar.id).exists():
            raise BadRequest("顶栏组编码已存在")
        topbar.code = code
    if "name" in data:
        topbar.name = _text(data, "name", "顶栏组名称")
    if "description" in data:
        topbar.description = _text(data, "description", "描述", required=False, max_length=255)
    topbar.save()
    _assert_owner_invariant(topbar)

    # 先写导航项，再处理关联：关联校验要看「组内有没有该菜单路径的导航项」
    if "items" in data:
        _replace_items(topbar, data.get("items") or [], _owner_of_items(topbar, actor))

    menus = _resolve_binding_menus(data, topbar)
    if menus is not None:
        _assert_bindable(topbar, menus)
        _apply_bindings(topbar, menus)
    _ensure_file_scopes(topbar.enterprise_id)
    return topbar


@transaction.atomic
def delete_topbar(topbar: TopBar, actor) -> None:
    if topbar.is_system:
        raise Forbidden("系统内置顶栏组不允许删除")
    assert_topbar_writable(topbar, actor)
    # 先彻底解绑：菜单侧不清会留下「启用但没绑」的半截状态
    Menu.objects.filter(topbar=topbar).update(topbar=None, topbar_enabled=False)
    enterprise_id = (topbar.enterprise_id or "").strip()
    # 删组之前收集组内导航项（含子项）的路径，删完才能定向清理它们的作用域
    doomed_paths = _item_paths(list(topbar.items.all()))
    # 导航项随组级联删除，页面级操作权限（按路径存）会跟着失效，这里一并清掉
    topbar.delete()
    drop_orphan_page_scopes(enterprise_id)
    # 组里的文件管理页导航项也没了：清掉它们的作用域记录与磁盘目录
    _purge_file_scopes(enterprise_id, doomed_paths, reason=f"删除顶栏组（{topbar.name}）")


def get_topbar(topbar_id: str, viewer_enterprise: str | None = None) -> TopBar:
    """按 id 取顶栏组。

    ``viewer_enterprise`` 非空时顺带做**读隔离**：其它企业的自定义组一律按「不存在」
    处理（不返回 403，免得用状态码就能探测别家 id 是否存在）；系统组对所有人可见。
    """
    try:
        bar = TopBar.objects.prefetch_related("items", "menus").get(pk=topbar_id)
    except TopBar.DoesNotExist as exc:
        raise NotFound("顶栏组不存在") from exc
    if viewer_enterprise is not None and not bar.is_system:
        if (bar.enterprise_id or "").strip() != (viewer_enterprise or "").strip():
            raise NotFound("顶栏组不存在")
    return bar


def visible_topbars(enterprise_id: str) -> list[TopBar]:
    """某企业可用的顶栏组：本企业的组 + 系统组，**同 code 时企业组覆盖系统组**。

    覆盖规则集中在这一个函数里。当前 ``code`` 全局唯一、还不可能出现同 code 副本，
    但一旦允许「企业按需克隆系统组、沿用原 code」，菜单绑定 / 下拉列表 / 权限计算
    都只调这里，不需要各自再判优先级（也就不会出现三处规则不一致）。
    """
    enterprise_id = (enterprise_id or "").strip()
    bars = list(
        TopBar.objects.prefetch_related("items", "menus")
        .filter(Q(is_system=True) | Q(enterprise_id=enterprise_id))
        .order_by("sort", "created_at")
    )
    owned_codes = {bar.code for bar in bars if not bar.is_system}
    return [bar for bar in bars if not (bar.is_system and bar.code in owned_codes)]


def _owner_of_items(topbar: TopBar, actor) -> str:
    """本组内「自定义项」应归属的企业（系统内置项恒为空串）。

    企业组：项归属 = 组归属，跟着父组走（组是企业独占的，项不可能属于别人）。
    系统组：组本身是全局的，项归属 = **操作人当前企业**——这样各企业在同一个
    全局组里各加各的项，彼此看不见（展示条件见 ``TopBar.visible_items``）。
    """
    if not topbar.is_system:
        return (topbar.enterprise_id or "").strip()
    return current_enterprise(actor) if actor is not None else ""


def _owned_items(topbar: TopBar, owner_enterprise: str) -> list[TopBarItem]:
    """本组里「该企业看得到、也归它管」的导航项。

    **系统顶栏组是全平台共用的**（组上 ``enterprise_id`` 为空），各企业在同一个组里
    追加自己的自定义项，靠 ``TopBarItem.enterprise_id`` 区分（见 ``_owner_of_items``）。
    因此任何「整组替换」都只能覆盖本企业那一份 —— 多删一点点，就是把别人家的顶栏项删掉。

    * 系统组：系统内置项（全局可见）+ 归属本企业的自定义项；
    * 自定义组：组本身是企业独占的，组内所有项都归它。
    """
    items = list(topbar.items.all())
    if not topbar.is_system:
        return items
    owner = (owner_enterprise or "").strip()
    return [item for item in items if item.is_system or (item.enterprise_id or "").strip() == owner]


@transaction.atomic
def _replace_items(topbar: TopBar, items: list, owner_enterprise: str = "") -> None:
    """整组替换导航项（内部实现，不做只读校验）。

    入参是**嵌套结构**：``[{title, path, icon, children: [...]}, ...]``，
    最多三级；有子项的节点允许 ``path`` 为空（纯分组，点击只展开下拉）。
    导航项不再挂「关联菜单」——关联关系在顶栏组上（``TopBar.menu``），一组一个。

    ``owner_enterprise``：新建的自定义项要落的归属企业（见 ``_owner_of_items``）。
    系统内置项永远是空串，不受它影响。

    **替换范围只限归属该企业的那一份**：系统组里其它企业的项必须原样留着，
    否则「A 企业往全局组里加一项」会把 B 企业之前加的项全部清空。
    """
    if not isinstance(items, list):
        raise BadRequest("items 必须是数组")

    total = _count_items(items)
    if total > MAX_TOPBAR_ITEMS:
        raise BadRequest(f"单个顶栏组最多配置 {MAX_TOPBAR_ITEMS} 个导航项")
    _assert_depth(items, 1)
    owner = (owner_enterprise or "").strip()
    # 子菜单准入（分组 + 节点类型）：create / update / 单独存导航项三个入口都走这里
    _assert_child_rules(topbar, items, owner)

    # 先记下现有项：系统内置项要**原地保留**（id 稳定，界面上的只读标识和父子关系都靠它），
    # 只把「本企业可见的自定义项」删掉重建。
    existing = {str(item.id): item for item in _owned_items(topbar, owner)}
    doomed_items = [item for item in existing.values() if not item.is_system]
    # 删之前收集路径（含子项）：这一批导航项消失后，它们的页面可能就没入口了
    doomed_paths = _item_paths(doomed_items)
    if doomed_items:
        TopBarItem.objects.filter(id__in=[item.id for item in doomed_items]).delete()

    # 本次提交涉及的所有路径：用于 ① 提交内查重 ② 保存后跨组广播视图
    submitted_paths: list[str] = []

    def _collect_raw_paths(nodes: list) -> None:
        for raw in nodes or []:
            if not isinstance(raw, dict):
                continue
            p = (raw.get("path") or "").strip()
            if p:
                submitted_paths.append(p)
            _collect_raw_paths(raw.get("children") or [])

    _collect_raw_paths(items)
    # 同一份 seen_paths 走完整棵树：拦住「同一次提交里写了两个等价路由」
    # （此时库里还没写入，只能靠这份内存表比对）
    seen_paths: dict[tuple, str] = {}

    _create_items(
        topbar, items, parent=None, level=1, existing=existing,
        owner_enterprise=owner,
        # 同一份 seen_paths 传下去：整棵树共享「已占用路由」，拦住同一次提交内的重复
        seen_paths=seen_paths,
    )
    # ★ 视图是**路径的属性**：本组刚确定的视图要联动到**同企业内**所有同路径的
    #   顶栏项（跨顶栏组）与侧边栏菜单。否则 `files-nav` 把 /test 改成 A 之后，
    #   `sys-menu-nav` 的 /test?x=99、侧边栏里 /test?y=2 仍渲染旧视图 B。
    #
    #   取值方式：**从库里读回本组刚写入的结果**（`_create_items` 已处理了「参数形式继承基路径视图」），
    #   不自己再算一遍，避免两边口径漂移。
    #   只处理本次提交涉及的路径，不扫全库。
    _sync_submitted_views(topbar, submitted_paths, owner)
    # 被删掉 / 改路径的导航项会让「页面级」操作权限失效（key 是路径，数据库没有外键）
    drop_orphan_page_scopes(owner)
    # 同时清掉这些被删导航项对应的文件作用域（`T_FILE_SCOPE` 行 + 磁盘 UUID 目录）。
    # 按**刚删掉的项自身路径**定向清理：仍在菜单里被引用的路径会被自动跳过。
    _purge_file_scopes(owner, doomed_paths, reason=f"顶栏组「{topbar.name}」导航项变更")


def _sync_submitted_views(topbar: TopBar, submitted_paths: list[str], owner: str) -> int:
    """保存导航项后，把本次提交涉及的路径视图**联动到同企业内的顶栏项与侧边栏菜单**。

    为什么"从库里读回"而不是直接用请求体里的 component：
      `_create_items` 会对参数形式路径做「继承基路径视图」（`/a?x=1` 没填就沿用 `/a` 的），
      请求体里可能是空值。读库能拿到**最终落库值**，与界面显示一致。

    同一基础路径在本组内可能有多条（`/test?x=1`、`/test?y=2`），取**第一条有值**的作为目标值 ——
    同组内本来就该一致（`_replace_items` 之前的组内归一保证了这点）。

    只处理 ``submitted_paths``（本次提交涉及），不扫全库。
    """
    bases = {selectors.path_only(p) for p in submitted_paths if p}
    if not bases:
        return 0

    # 读回本组刚写入的结果：基础路径 → 视图（取第一条有值的）
    rows = (
        TopBarItem.objects.filter(topbar=topbar)
        .exclude(path="")
        .exclude(component="")
        .values_list("path", "component")
    )
    target: dict[str, str] = {}
    for p, comp in rows:
        base = selectors.path_only(p)
        if base in bases and base not in target and (comp or "").strip():
            target[base] = (comp or "").strip()
    if not target:
        return 0

    changed = 0
    for base, comp in target.items():
        # 只联动**顶栏通道**：保存的是顶栏导航项，就只改顶栏项，不碰侧边栏菜单。
        changed += sync_views_by_path({base}, comp, owner, scope="topbar")
    return changed


def _flatten_items(nodes: list, parent_id: str = ""):
    """把请求里的嵌套导航项拉平成 ``(节点, 父节点 id)``，用于校验系统项是否被改动。"""
    for raw in nodes or []:
        if not isinstance(raw, dict):
            continue
        yield raw, parent_id
        yield from _flatten_items(raw.get("children") or [], str(raw.get("id") or ""))


def _assert_child_rules(topbar: TopBar, items: list, owner_enterprise: str = "") -> None:
    """导航项「子菜单」的准入规则（与前端 ``TopbarDialog.canAddChild`` 同一口径）。

    判定**只看菜单项自身的类型 + 是否节点**，与它挂在系统组还是自由组无关：

    ==============  ==========================================  ========
    类型            判定依据                                    可加子级
    ==============  ==========================================  ========
    系统节点项      ``is_system=True`` 且 ``path`` 留空         ✅
    自定义菜单项    ``is_system=False``（叶子/节点都算）        ✅
    系统菜单项      ``is_system=True`` 且 ``path`` 非空         ❌
    ==============  ==========================================  ========

    实现上按**库里记录的** ``is_system`` 判定（请求里的 id 反查），不信任客户端传来的类型，
    避免伪造 ``isSystem`` 绕过校验。同一条记录类型缺失（库里不会有，字段带默认值）或
    id 找不到时按系统菜单项处理（fail-closed）。

    反查范围限定在**本企业可见的项**（``_owned_items``）：别人企业寄居在同一系统组里的
    自定义项，对本企业来说就等于不存在，不能拿来当父级。

    层级深度（最多三级）由 ``_assert_depth`` 统一拦，这里只管项类型。
    """
    existing = {str(item.id): item for item in _owned_items(topbar, owner_enterprise)}
    for raw, _parent in _flatten_items(items):
        if not raw.get("children"):
            continue
        title = str(raw.get("title") or "").strip() or "（未命名）"
        node_id = str(raw.get("id") or "")
        source = existing.get(node_id)
        if node_id and source is None:
            # 类型识别异常：带了 id 但库里没有这条记录 —— 不能静默当成新项（会丢类型信息）
            raise BadRequest(f"导航项「{title}」的记录已不存在（id={node_id}），请刷新后重试")

        # 只有「系统菜单项」（系统 + 有路径）禁止挂子级；新加的自定义项、系统节点都允许
        is_system = bool(source.is_system) if source is not None else False
        path = str(raw.get("path") or "").strip()
        if is_system and path:
            raise BadRequest(
                f"系统菜单项「{title}」不支持添加子菜单"
                f"（如需扩展，请在系统节点或自定义菜单项下添加）"
            )


def _assert_system_items_intact(topbar: TopBar, items: list) -> None:
    """系统顶栏组的「受保护合并」校验：内置导航项不能删、不能改、不能移动。

    允许的是：在组内新增自定义项（一级或子级），以及给**系统节点项**（路径留空）
    添加自定义子项 —— 系统菜单项（有路径的叶子）不能挂子级，由 ``_assert_child_rules`` 拦。
    """
    existing = {str(item.id): item for item in topbar.items.filter(is_system=True)}
    if not existing:
        return
    submitted: dict[str, tuple[dict, str]] = {}
    for raw, parent_id in _flatten_items(items):
        node_id = str(raw.get("id") or "")
        if node_id:
            submitted[node_id] = (raw, parent_id)

    for item_id, item in existing.items():
        if item_id not in submitted:
            raise BadRequest(f"系统内置导航项「{item.title}」不可删除")
        raw, parent_id = submitted[item_id]
        title = str(raw.get("title") or "").strip()
        path = str(raw.get("path") or "").strip()
        icon = str(raw.get("icon") or "").strip()
        # 视图标识同样属于「系统菜单项固定」：系统内置项一律保持继承菜单视图
        component = str(raw.get("component") or "").strip()
        if title != item.title or path != (item.path or "") or icon != (item.icon or ""):
            raise BadRequest(f"系统内置导航项「{item.title}」不可修改")
        if component != (item.component or ""):
            raise BadRequest(f"系统内置导航项「{item.title}」的视图标识不可修改（由菜单决定）")
        if (parent_id or "") != (item.parent_id or ""):
            raise BadRequest(f"系统内置导航项「{item.title}」不可移动")


def replace_topbar_items(topbar: TopBar, items: list, actor=None) -> TopBar:
    """整组替换导航项。

    自定义顶栏组（自由组）：整组替换；只有节点（路径留空）能挂子菜单，最多三级。
    系统顶栏组：**受保护合并** —— 系统内置项原样保留（不可改/删/移动），
    允许新增自定义一级项，但**不允许任何子菜单**（结构由 seed 维护）。

    写入口必须校验归属：系统组是全局数据，只有平台超管能动（否则 A 企业往
    ``files-nav`` 里加一项，B 企业也会看到 —— 这正是「企业互相影响」的来源）。
    """
    if actor is not None:
        assert_topbar_writable(topbar, actor, allow_system_admin=True)
    elif not topbar.is_system:
        # 无操作人的内部调用只允许出现在系统组（seed 场景）；
        # 自定义组必须带 actor，否则无法判断归属，宁可拒绝。
        raise Forbidden("顶栏导航项写入必须携带操作人")
    if topbar.is_system:
        _assert_system_items_intact(topbar, items)
    _replace_items(topbar, items, _owner_of_items(topbar, actor))
    # 导航项里可能有新的文件管理页（view_component=file-manage）：立刻补它在本企业的管理根目录
    _ensure_file_scopes(_owner_of_items(topbar, actor))
    return topbar


MAX_TOPBAR_ITEMS = 20
MAX_TOPBAR_LEVEL = 3


def _count_items(nodes: list) -> int:
    total = 0
    for raw in nodes:
        total += 1
        children = raw.get("children") if isinstance(raw, dict) else None
        if children:
            total += _count_items(children)
    return total


def _assert_depth(nodes: list, level: int) -> None:
    if level > MAX_TOPBAR_LEVEL:
        raise BadRequest(f"顶栏导航最多三级（{MAX_TOPBAR_LEVEL} 级）")
    for raw in nodes:
        if not isinstance(raw, dict):
            raise BadRequest("导航项格式不正确")
        children = raw.get("children") or []
        if children and not isinstance(children, list):
            raise BadRequest("导航项子级格式不正确")
        if children:
            _assert_depth(children, level + 1)


def _create_items(
    topbar: TopBar,
    nodes: list,
    parent: TopBarItem | None,
    level: int,
    existing: dict[str, TopBarItem] | None = None,
    owner_enterprise: str = "",
    seen_paths: dict[str, str] | None = None,
) -> None:
    """写入导航项树。

    ``existing``：替换前的 ``{id: item}``。请求里带了 ``id`` 的节点会继承原记录的
    ``is_system`` 标记（系统组里「系统内置项」的身份靠它保留，其余一律 False）。

    ``owner_enterprise``：新建自定义项的归属企业。系统内置项**永远不写**这一列，
    恒为空串（全局可见）——沿用原行时也不动它，避免把系统项误挂到某企业名下。

    ``seen_paths``：本次提交已占用的 ``{(路径部分, 参数键值对): 原始路径}``。整棵树的兄弟 / 侄子节点
    共用同一份（递归时往下传），用于拦住「同一次提交里写了两个等价路由」。
    """
    if seen_paths is None:
        seen_paths = {}
    for index, raw in enumerate(nodes):
        title = _text(raw, "title", "导航项标题", max_length=32)
        has_children = bool(raw.get("children"))
        # 路径规则与侧边栏菜单一致：**必须非空且以 / 开头**。
        # 唯一例外是「纯分组节点」（有子项、自身只负责展开下拉），允许留空。
        path = _normalize_path(
            _text(raw, "path", "导航项路径", required=False, max_length=255),
            False,
            allow_blank=has_children,
            label="导航项路径",
        )
        if not path and not has_children:
            raise BadRequest(f"导航项「{title}」是叶子节点，必须填写路径")

        # 路由唯一：`(路径部分, 完整参数键值对)` 在全平台不能重复 ——
        # **参数名可以相同，参数值不能相同**（`/a?x=1` 与 `/a?x=2` 共存，
        # 但 `/a?x=1` 与另一个组里的 `/a?x=1` 算「路径重复」）。
        # 既查库里所有顶栏组的已有项，也查本次提交里已处理过的兄弟/侄子节点，
        # 避免「先删后建」过程中把两个重复路由一起写进去。
        _ensure_topbar_item_path_unique(
            path,
            topbar,
            exclude_id=str(raw.get("id") or ""),
            sibling_paths=seen_paths,
        )
        # ★ 对称拦截：顶栏项的路径部分不得与任何**未启用顶栏**的侧边栏菜单相同。
        #   启用顶栏的菜单是"启动顶栏"的入口，路径本来就取自本组导航项，豁免（见函数注释）。
        #   只看 `?` 之前的部分 —— 与 `_ensure_path_not_taken_by_topbar` 完全同口径。
        _ensure_topbar_path_not_taken_by_menu(path, enterprise_id=owner_enterprise or "")

        source = (existing or {}).get(str(raw.get("id") or ""))
        # 视图标识：导航项自己的渲染视图（空 = 继承目标菜单的 component）。
        # 参数形式（`/a?x=1`）同样继承基路径（`/a`）的视图，保证「同一页面同一视图」。
        component = _inherit_component_from_base(
            _text(raw, "component", "视图标识", required=False, max_length=64),
            path,
            owner_enterprise,
        )
        if source is not None and source.is_system:
            # 系统内置项：**原地复用**，不删除重建（保持 id），只校准层级/排序后继续处理它的子项。
            # 标题/路径/图标的改动已在 _assert_system_items_intact 里被拦下；
            # 「视图标识」不在受保护字段里 —— 系统菜单只读，但导航项的视图可以配。
            updates: list[str] = []
            if source.parent_id != (parent.id if parent else None):
                source.parent = parent
                updates.append("parent")
            if source.level != level:
                source.level = level
                updates.append("level")
            if source.sort != index:
                source.sort = index
                updates.append("sort")
            # 「视图标识」不动：系统内置项的视图由菜单决定（界面只读，接口也在上面拦了）
            if updates:
                source.save(update_fields=[*updates, "updated_at"])
            item = source
        else:
            item = TopBarItem.objects.create(
                topbar=topbar,
                parent=parent,
                # 新加的项永远是自定义
                is_system=False,
                level=level,
                title=title,
                path=path,
                icon=_text(raw, "icon", "图标", required=False, max_length=64),
                component=component,
                sort=index,
                # 归属：系统组里各企业各加各的，靠这一列在展示时隔离
                enterprise_id=(owner_enterprise or "").strip(),
            )
        if has_children:
            _create_items(
                topbar, raw["children"], item, level + 1,
                existing=existing, owner_enterprise=owner_enterprise,
                # 同一份 seen_paths 往下传：整棵树共享「已占用路由」，跨层级也查重
                seen_paths=seen_paths,
            )


def sync_views_by_path(
    base_paths: set[str],
    component: str,
    enterprise_id: str = "",
    *,
    lock_menu_ids: set[str] | None = None,
    scope: str = "both",
    menu_type: str = "",
) -> int:
    """**企业内**按路由路径联动视图 —— 顶栏与侧边栏**分属两条独立通道**。

    业务规则（2026-12-08 明确，取代此前"顶栏+侧边栏混在一起同步"）：

    * **视图是"路径的属性"**：`/test`、`/test?x=1`、`/test?y=2` 都算 `/test` 这一页 ——
      比对时**忽略查询参数**（`selectors.path_only`）；
    * **两条通道互不串味**：
      - 改**顶栏项**的视图 → 只联动**同企业内所有同路径的顶栏项**（跨顶栏组）；
      - 改**侧边栏菜单**的视图 → 只联动**同企业内所有同路径的侧边栏菜单**。
      两侧基础路径本就互斥（`_ensure_path_not_taken_by_topbar` 硬隔离），所以不会出现
      "改顶栏把侧边栏也带跑"的越界行为。
    * **企业隔离是硬约束**：查询与写入都限定 `enterprise_id`，绝不跨企业。

    参数：
      ``base_paths``：要联动的基础路径集合（`/test` 这种，已归一）。
      ``component``：目标视图标识（**调用方显式给出的新值**，不从"最近更新"猜）。
      ``enterprise_id``：企业范围。空串表示系统侧（seed 等）调用，此时不限企业。
      ``lock_menu_ids``：额外要写入的菜单 id（兜住"路径匹配不到"的边缘情况）。
      ``scope``：``'topbar'`` 只联动顶栏项 / ``'menu'`` 只联动侧边栏菜单 /
        ``'both'`` 两者都联动（**仅系统侧 seed 维护时使用**，业务操作不要传 both）。

    返回被改写的**行数**。
    """
    bases = {b for b in (base_paths or set()) if b}
    if not bases:
        return 0
    comp = (component or "").strip()
    owner = (enterprise_id or "").strip()
    do_topbar = scope in ("both", "topbar")
    do_menu = scope in ("both", "menu")

    # 粗筛：用 startswith 覆盖 `/test?x=1` 这类，再在 Python 里按 path_only 精确比对
    q = Q()
    for base in bases:
        q |= Q(path__startswith=base)

    changed = 0
    menu_ids: list[str] = []

    # ── 1) 顶栏导航项（跨顶栏组，全部同企业）──
    if do_topbar:
        items_qs = TopBarItem.objects.filter(q).exclude(path="")
        if owner:
            # 企业隔离：只动本企业的自定义项；系统内置项（enterprise_id=''）也属于
            # "本企业视角内可见的配置"，允许一起改视图（视图是页面属性，不涉归属）
            items_qs = items_qs.filter(
                Q(enterprise_id=owner) | Q(enterprise_id="")
            ).filter(
                # 顶栏组本身也要属于本企业或系统组，避免摸到别家企业的组
                Q(topbar__enterprise_id=owner) | Q(topbar__enterprise_id="")
            )
        targets: dict[str, list[str]] = {}
        for item in items_qs:
            base = selectors.path_only(item.path)
            if base in bases:
                targets.setdefault(base, []).append(item.id)
        all_item_ids = [i for ids in targets.values() for i in ids]
        if all_item_ids:
            changed += TopBarItem.objects.filter(id__in=all_item_ids).exclude(
                component=comp
            ).update(component=comp)

    # ── 2) 侧边栏菜单（同企业 + **同侧边栏通道**；系统菜单只读，不写）──
    if do_menu:
        menu_qs = Menu.objects.filter(q).exclude(path="")
        if owner:
            menu_qs = menu_qs.filter(
                Q(menu_type=MENU_TYPE_SYSTEM) | Q(enterprise_id=owner)
            )
        # `menu_type` 限定"当前侧边栏"：系统侧边栏与自定义侧边栏各自独立，不跨栏同步
        if menu_type:
            menu_qs = menu_qs.filter(menu_type=menu_type)
        for m in menu_qs:
            # 系统菜单由 seed 维护，视图跟随页面，不在这里改（写进去也会被 seed 覆盖）
            if m.menu_type == MENU_TYPE_SYSTEM:
                continue
            if selectors.path_only(m.path) in bases:
                menu_ids.append(m.id)
        if menu_ids:
            changed += Menu.objects.filter(id__in=menu_ids).exclude(
                component=comp
            ).update(component=comp)

    # ── 3) 兜底：调用方指定的菜单 id（路径匹配不到的边缘情况）──
    if lock_menu_ids and do_menu:
        extra = [mid for mid in lock_menu_ids if mid and mid not in menu_ids]
        if extra:
            changed += Menu.objects.filter(id__in=extra).exclude(
                menu_type=MENU_TYPE_SYSTEM
            ).exclude(component=comp).update(component=comp)

    return changed
