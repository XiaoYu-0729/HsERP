"""操作日志服务层：采集（写入）、查询过滤、序列化。

**分层职责**

* 写入：``apps/system/middleware.OperationLogMiddleware`` 在每个 ``/api/`` 请求**响应生成之后**
  调用 ``record_operation()``，把「谁 / 哪个企业 / 哪个模块 / 点了什么 / 结果如何」落一行；
* 查询：``build_queryset()`` 是唯一的查询入口，**第一道条件就是企业过滤**，
  超管也没有豁免（与登录日志的口径一致，见 ``apps/system/login_logs.py``）；
* 序列化：``to_payload()`` 输出驼峰字段，时间统一按本地时区格式化。

**为什么采集放在中间件而不是每个视图里**

业务接口有几十个，逐个加埋点必然会漏；而且「结果」（成功/失败/耗时）只有拿到响应才知道。
中间件在响应回来之后统一处理，天然覆盖所有现有与未来的接口，视图侧零改动。

**写入失败绝不影响业务**

与登录日志一致：``record_operation()`` 内部 try/except 到底，只记 error 日志。
审计表写不进去时，用户该保存的还得保存成功。
"""
from __future__ import annotations

import importlib
import logging
import re
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Count, Q
from django.utils import timezone

from apps.system.models import (
    OP_ACTION_CHOICES,
    OP_ACTION_EXPORT,
    OP_ACTION_LABELS,
    OP_ACTION_QUERY,
    OP_ACTION_SWITCH,
    OP_RESULT_CHOICES,
    OP_RESULT_FAIL,
    OP_RESULT_LABELS,
    OP_RESULT_SUCCESS,
    OperationLog,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 采集范围：哪些请求要记、哪些不记
# ---------------------------------------------------------------------------
# 不记的路径（精确匹配或前缀匹配）：这些请求要么是心跳/轮询，要么是「读自己」的启动流程，
# 记下来只会把审计表刷满噪音，而且无法体现任何业务动作。
IGNORED_EXACT = {
    "/api/system/health/",
    "/api/auth/captcha/",
    "/api/auth/refresh/",
    "/api/auth/login/",
    "/api/auth/logout/",
    "/api/auth/profile/",
    "/api/menus/bootstrap/",
    # 「操作日志」模块自身的查询不记账：查看/翻页/刷新审计列表属于「看日志」，
    # 不是业务操作；记下来只会让审计表被自己的翻页刷满（也正是「列表里出现
    # 两条一模一样的记录」的观感来源之一）。
    "/api/system/logs/operation/",
    # 首页「常用菜单」自身的频率查询：它只服务于门户渲染，不是业务操作；
    # 更要紧的是——若把它记下来，每打开一次首页就会给「上一次所停留的页面」加一次使用次数，
    # 频率统计会被自己的读取动作污染。与首页同口径一律不记。
    "/api/system/menu-usage/",
    # AI 助手的页面初始化（网关探活 + 示例问题）：每次进页面都会打一次，属于页面装载，
    # 不是「人问了什么」；真正的业务动作是 POST /api/ai/chat/（照常留痕）
    "/api/ai/meta/",
}

# 不记录的模块（按解析出来的模块名判断）：所有账号共有的门户/工作台，不产生业务审计。
# 只在接口黑名单里排除门户接口还不够 —— 首页加载时可能还有别的接口
# （菜单树、顶栏组等）带着 ``X-Page-Path: /dashboard`` 过来，这里按「模块 / 页面路径」统一拦掉。
IGNORED_MODULES = {"首页"}
IGNORED_PAGE_PATHS = {"/dashboard"}
IGNORED_PREFIXES: tuple[str, ...] = ()
# 说明：早前这里把 ``/api/system/logs/`` 整段排除，理由是「查日志会不断产生新日志」。
# 但现在口径变了——**查看登录日志 / 操作日志本身也是一次业务查看**，与其他模块一致要留痕。
# 自我膨胀改用另一套机制控制：前端「自动刷新/内部补拉」会带 ``X-Quiet: 1``（只在 GET 上生效），
# 中间件据此跳过采集；人主动打开页面、点「查询」「刷新」才记账。见 ``middleware``。

# 只读方法里要记的「查询」：其余 GET 一律不记（页面加载会触发若干次 GET，全记会失真）
# ——这里不做区分，统一按「GET = 查询」记录，但由前端只在用户点「查询」时才请求列表，
#   所以噪声可控；轮询类接口已在 IGNORED_EXACT 里排除。
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# ---------------------------------------------------------------------------
# 模块名：优先按前端上报的页面路径（X-Page-Path）匹配菜单名
# ---------------------------------------------------------------------------
# 导航快照缓存（菜单 + 顶栏组 + 顶栏导航项）：低频变更，1 分钟内生效足够
NAV_CACHE_KEY = "sys:oplog:nav_map"
MODULE_CACHE_SECONDS = 60

# 页面路径没上报 / 菜单里没有时，按接口前缀兜底，保证「模块」列不为空
PATH_MODULE_FALLBACK = (
    ("/api/auth/users", "用户管理"),
    ("/api/auth/roles", "角色管理"),
    ("/api/auth/profile", "个人中心"),
    ("/api/auth/password", "个人中心"),
    ("/api/menus", "菜单管理"),
    ("/api/departments", "部门管理"),
    ("/api/employees", "员工管理"),
    ("/api/enterprises", "企业信息"),
    ("/api/system/logs/login", "登录日志"),
    ("/api/system/logs/operation", "操作日志"),
)

# ---------------------------------------------------------------------------
# 资源类型：用于「操作对象类型」与按钮文案（新增用户 / 删除菜单 …）
# ---------------------------------------------------------------------------
RESOURCE_LABELS = {
    "auth/users": "用户",
    "auth/roles": "角色",
    # 角色列表接口就是 /api/roles/（前端下拉、角色管理页共用）；少了这一条时，
    # 「加载角色下拉」这类请求的 target_type 会是空串，页面上就只剩一个「—」。
    "roles": "角色",
    "auth/profile": "个人资料",
    "auth/password": "密码",
    "auth/password/initial": "初始密码",
    "menus": "菜单",
    "departments": "部门",
    "employees": "员工",
    "enterprises": "企业",
    "enterprises/bind": "企业",
    "system/logs/login": "登录日志",
    "system/logs/operation": "操作日志",
    # AI 助手：会话与提问。类型叫「会话」而不是「记录」——
    # 查看历史会话时「操作对象」要显示成「会话 xxxxxxxx」，而不是「记录 xxxxxxxx」。
    "ai/conversations": "会话",
    "ai/chat": "会话",
}

# 动作词 → 中文按钮前缀（``button`` 列的兜底值）
ACTION_BUTTON_LABELS = {
    "add": "新增",
    "delete": "删除",
    "edit": "修改",
    "query": "查询",
    "audit": "审核",
    "unaudit": "反审核",
    "export": "导出",
    "switch": "切换",
}

# 审核 / 反审核 / 导出 / 切换企业这类「方法相同但语义不同」的路径特征
_ACTION_BY_PATH = (
    # AI 助手：POST /api/ai/chat/ 是「提问」，属于查询语义（不是新增数据），
    # 放在最前面判定，避免被 POST → add 的默认规则盖掉
    (re.compile(r"/api/ai/chat/?$", re.I), OP_ACTION_QUERY),
    # 取消提问同样是查询域动作（中止一次问答），不记成「新增」
    (re.compile(r"/api/ai/chat/[^/]+/cancel/?$", re.I), OP_ACTION_QUERY),
    (re.compile(r"unapprove|unaudit|revoke", re.I), "unaudit"),
    (re.compile(r"approve|audit", re.I), "audit"),
    (re.compile(r"export|download", re.I), OP_ACTION_EXPORT),
    (re.compile(r"bind|switch", re.I), OP_ACTION_SWITCH),
)

# 请求体里可能承载「对象名」的键（按优先级），用于把「操作对象」写成「张三（zhangsan）」这种可读值
_TARGET_KEYS = ("username", "nickname", "name", "title", "label", "code", "number", "employeeNo")

#: 「POST 但按钮不叫新增」的接口 → 按钮文案（中文，只能放服务端：HTTP 头不支持非 ASCII）
_BUTTON_BY_PATH = (
    # AI 助手：提交问题是「提问」，不是新增数据
    (re.compile(r"/api/ai/chat/?$", re.I), "提问"),
    # 取消提问（中止一次问答）
    (re.compile(r"/api/ai/chat/[^/]+/cancel/?$", re.I), "取消提问"),
)

# 按对象类型区分的「取名字段」优先级（排在通用键之前）。
#
# 为什么用户要 nickname 在前：账号名只是登录标识（可能是 0001 这类工号形态），
# 界面上认的是中文名；员工/部门的 name 就是中文名，number 只是兜底。
_TARGET_KEYS_BY_TYPE = {
    "用户": ("nickname", "username"),
    "员工": ("name", "number"),
    "部门": ("name", "number"),
    "角色": ("name", "code"),
    "菜单": ("name", "title"),
}

# 对象类型 → (模型路径, 模型类名, 名称字段按优先级, 主键类型)
# 用于「按内码回查中文名」：写库时可能只拿到 ID（删除、状态切换等没有请求体），
# 展示时也可能需要把历史记录里的 ID 换成人能看懂的名字。
_TARGET_MODEL_SPECS = {
    "用户": ("apps.accounts.models", "User", ("nickname", "username"), str),
    "员工": ("apps.employees.models", "Employee", ("name", "number"), int),
    "部门": ("apps.departments.models", "Department", ("name", "number"), int),
    "角色": ("apps.accounts.models", "Role", ("name", "code"), str),
    "菜单": ("apps.menus.models", "Menu", ("name",), str),
}

# 列表响应的信封键：``{"list": [...], "total": N}``（本项目统一口径）。
# 「查询」类操作没有单个对象，用「对象类型 + 列表」表达这次查的是哪一类，
# 否则页面上就是一条「操作对象：—」的记录。
# 注意：**不显示条数** —— 「用户列表（2 条）」里的数字会随筛选/翻页变化，
# 混在「操作对象」列里既占宽又容易被误读成对象数量，按需求只保留「用户列表」。
_LIST_KEYS = ("list", "items", "rows", "records")


def _is_list_payload(payload: dict, body: dict) -> bool:
    """响应/请求体是否为列表信封（含 ``list/items/rows/records`` 数组）。

    优先看响应体；响应不可解析时再看请求体（少数导出/批量接口会回显 list）。
    """
    data = payload.get("data") if isinstance(payload, dict) else None
    for source in (data, body):
        if not isinstance(source, dict):
            continue
        for key in _LIST_KEYS:
            if isinstance(source.get(key), list):
                return True
    return False


# ---------------------------------------------------------------------------
# 采集：字段推导
# ---------------------------------------------------------------------------
def nav_map() -> dict:
    """导航快照（缓存 60 秒）：菜单 / 顶栏组 / 顶栏导航项三张表一次读齐。

    返回结构::

        {
          "menus":  {"<path>": {"name", "topbar_id", "topbar_enabled", "enterprise_id", "level", "sort"}},
          "topbars": {"<id>": {"name", "menus": ["<menu path>", …]}},
          "items":  [{"title", "path", "base", "topbar_id", "level", "sort"}, …],
        }

    为什么要连顶栏一起读：操作日志除了「进入的模块」，还要在**该模块启用了顶栏**时补上
    「本次进入的顶栏菜单项」。这些关系（菜单 → 顶栏组 → 导航项）都在菜单域，
    低频变更、读一次缓存 1 分钟即可，避免每条请求都 JOIN。
    """
    cached = cache.get(NAV_CACHE_KEY)
    if cached is not None:
        return cached

    from apps.menus.models import Menu, TopBar, TopBarItem

    data = {"menus": {}, "topbars": {}, "items": []}
    try:
        for row in Menu.objects.exclude(path="").values(
            "path", "name", "topbar_id", "topbar_enabled", "enterprise_id", "level", "sort"
        ):
            path = (row["path"] or "").split("?")[0].rstrip("/") or "/"
            data["menus"][path] = {
                "name": row["name"] or "",
                "topbar_id": row["topbar_id"] or "",
                "topbar_enabled": bool(row["topbar_enabled"]),
                "enterprise_id": row["enterprise_id"] or "",
                "level": row["level"] or 1,
                "sort": row["sort"] or 0,
                "path": path,
            }

        for bar in TopBar.objects.values("id", "name"):
            data["topbars"][bar["id"]] = {"name": bar["name"] or "", "menus": []}
        # 反向索引：顶栏组 → 绑定了它的菜单（用于「页面没有菜单节点」时反推模块）
        for menu in data["menus"].values():
            bar = data["topbars"].get(menu["topbar_id"])
            if bar is not None and menu["topbar_enabled"]:
                bar["menus"].append(menu["path"])

        for item in TopBarItem.objects.values("title", "path", "topbar_id", "level", "sort"):
            raw = item["path"] or ""
            if not raw:
                continue  # 纯分组节点（无路径）不参与匹配
            data["items"].append({
                "title": item["title"] or "",
                "path": raw,
                "base": raw.split("?")[0].rstrip("/") or "/",
                "topbar_id": item["topbar_id"] or "",
                "level": item["level"] or 1,
                "sort": item["sort"] or 0,
            })
    except Exception:  # noqa: BLE001 - 导航读失败不能影响业务请求
        logger.exception("读取导航映射失败，模块名将回落到接口前缀")
        return {"menus": {}, "topbars": {}, "items": []}

    cache.set(NAV_CACHE_KEY, data, MODULE_CACHE_SECONDS)
    return data


def _pick_item(nav: dict, path_full: str, path_base: str, topbar_id: str) -> dict | None:
    """在该顶栏组里找「当前页面」对应的导航项：先按完整路径（含查询串）精确匹配，再按去查询串匹配。"""
    candidates = [item for item in nav["items"] if item["topbar_id"] == topbar_id]
    for item in candidates:
        if item["path"] == path_full:
            return item
    for item in candidates:
        if item["base"] == path_base:
            return item
    return None


def _pick_bound_menu(nav: dict, topbar_id: str, enterprise_id: str) -> dict | None:
    """页面自身没有菜单节点时（顶栏承载的页面），反推它属于哪个侧边栏模块。

    取该顶栏组绑定的、已启用顶栏的菜单里「层级最高、排序最前」的那个；
    优先同企业（系统菜单 enterprise_id 为空，视为全局可用）。
    """
    bar = nav["topbars"].get(topbar_id)
    if not bar or not bar["menus"]:
        return None
    rows = [nav["menus"][path] for path in bar["menus"] if path in nav["menus"]]
    if not rows:
        return None

    def rank(menu: dict) -> tuple:
        same_enterprise = bool(enterprise_id) and menu["enterprise_id"] == enterprise_id
        global_menu = not menu["enterprise_id"]
        # 同企业 > 系统全局 > 其它（理论上不会出现跨企业的绑定）
        scope_rank = 0 if same_enterprise else (1 if global_menu else 2)
        return (scope_rank, menu["level"], menu["sort"], menu["path"])

    return sorted(rows, key=rank)[0]


def resolve_nav(page_path: str, api_path: str, enterprise_id: str = "") -> dict:
    """解析「进入的模块 + 顶栏 + 顶栏菜单项」。

    规则与前端 ``menuStore.topbarOf`` 一致，保证界面顶部显示的顶栏和日志记录的是同一套判断：

    1. 页面路径正好是某个**侧边栏菜单节点**：
       * 该菜单 ``topbar_enabled`` 且有绑定组 → 模块 = 菜单名，再在该组里找当前页面对应的
         顶栏菜单项（找到才有 ``topbar_item``）；
       * 未启用顶栏 → **只记模块，不补任何顶栏信息**（需求口径）；
    2. 页面不是菜单节点（顶栏承载的页面，如 /demo/table）→ 用「哪个顶栏项覆盖这个路径」
       反推顶栏组，再由顶栏组反推它绑定的侧边栏模块；
    3. 都不是 → 模块按接口前缀兜底，顶栏留空。
    """
    nav = nav_map()
    raw = (page_path or "").strip()
    base = raw.split("?")[0].rstrip("/") or "/"
    result = {"module": "", "topbar": "", "topbar_item": ""}

    if raw or base != "/":
        menu = nav["menus"].get(base)
        if menu:
            result["module"] = menu["name"][:64]
            if menu["topbar_enabled"] and menu["topbar_id"]:
                bar = nav["topbars"].get(menu["topbar_id"])
                if bar:
                    item = _pick_item(nav, raw, base, menu["topbar_id"])
                    result["topbar"] = bar["name"][:64]
                    result["topbar_item"] = (item["title"][:64] if item else "")
            return result

        # 页面不是菜单节点：先看有没有顶栏项覆盖这个路径
        hit = next((item for item in nav["items"] if item["path"] == raw), None) or next(
            (item for item in nav["items"] if item["base"] == base), None
        )
        if hit:
            bar = nav["topbars"].get(hit["topbar_id"])
            menu = _pick_bound_menu(nav, hit["topbar_id"], enterprise_id)
            result["module"] = (menu["name"][:64] if menu else "")
            result["topbar"] = (bar["name"][:64] if bar else "")
            result["topbar_item"] = hit["title"][:64]
            if result["module"] or result["topbar_item"]:
                return result

    # 兜底：接口前缀（顶栏信息保持空）
    for prefix, label in PATH_MODULE_FALLBACK:
        if api_path.startswith(prefix):
            result["module"] = label
            break
    return result


def module_name(page_path: str, api_path: str) -> str:
    """「进入的模块」：兼容旧调用（只要模块名时用它，内部走同一套 ``resolve_nav``）。"""
    return resolve_nav(page_path, api_path)["module"]


def resource_label(api_path: str) -> str:
    """「操作对象类型」：从接口路径反推（users → 用户）。"""
    for key in sorted(RESOURCE_LABELS, key=len, reverse=True):
        if f"/api/{key}" in api_path:
            return RESOURCE_LABELS[key]
    return ""


def infer_action(method: str, api_path: str) -> str:
    """操作类型：先看路径语义（审核/反审核/导出/切换），再按 HTTP 方法判定。"""
    for pattern, action in _ACTION_BY_PATH:
        if pattern.search(api_path):
            return action
    if method in WRITE_METHODS:
        return {
            "POST": "add",
            "PUT": "edit",
            "PATCH": "edit",
            "DELETE": "delete",
        }.get(method, "edit")
    return OP_ACTION_QUERY


def button_text(action: str, target_type: str, override: str = "", api_path: str = "") -> str:
    """「点击的按钮」：前端显式上报优先，其次按路径特例，最后「动作 + 对象类型」。

    **为什么中文特例放服务端**：HTTP 头只能带 ASCII，前端把「提问」塞进
    ``X-Action-Name`` 会被浏览器发成空串（实测 axios 请求头里是 ``x-action-name: ""``）。
    所以这种「POST 但按钮不叫新增」的接口，标签在 ``_BUTTON_BY_PATH`` 里按路径定。
    """
    override = (override or "").strip()
    if override:
        return override[:32]
    if api_path:
        for pattern, label in _BUTTON_BY_PATH:
            if pattern.search(api_path):
                return label
    prefix = ACTION_BUTTON_LABELS.get(action, "")
    if not prefix:
        return ""
    # 「查询」不拼对象类型（查询用户 / 查询部门都很奇怪，统一显示「查询」）
    if action == OP_ACTION_QUERY or not target_type:
        return prefix[:32]
    return f"{prefix}{target_type}"[:32]


def target_of(request, payload: dict, target_type: str, hint_name: str = "") -> tuple[str, str]:
    """返回 ``(对象摘要, 对象内码)``。

    取值优先级：

    1. 请求体里的人类可读字段 —— **按对象类型选字段**（用户取 nickname、员工/部门取 name…）；
    2. 响应 data 里的同名字段（详情 / 新增返回的单个对象）；
    3. **列表查询**（响应信封里带 list/items/rows）→ ``用户列表``，
       表达「这次查的是哪一类」，而不是留一个空白的「—」；
    4. 按内码回查主数据的中文名（``hint_name`` 优先，删除场景由中间件在删前取好）；
    5. 路径里的对象内码（32 位 UUID 或数字主键，如 ``/api/employees/12/audit/``）。
    """
    body = getattr(request, "json", None) or {}
    data = payload.get("data") if isinstance(payload, dict) else None
    data = data if isinstance(data, dict) else {}

    # 0. AI 会话：**只认会话内码，不拿标题当对象名**。
    #    提问（POST /api/ai/chat/）请求体可能没有 conversationId（首次提问由后端新建），
    #    此时优先取响应里的 conversationId；查看 / 删除历史会话则从路径里取。
    #    展示统一为「会话 xxxxxxxx」——历史记录里不再出现「记录 xxxxxxxx」。
    if target_type == "会话":
        conversation_id = ""
        for source in (body, data):
            value = source.get("conversationId") if isinstance(source, dict) else None
            if isinstance(value, str) and value.strip():
                conversation_id = value.strip()
                break
        if not conversation_id:
            # 新建会话的返回是 {"conversation": {"id": ...}, ...}
            nested = data.get("conversation") if isinstance(data, dict) else None
            if isinstance(nested, dict):
                conversation_id = str(nested.get("id") or "").strip()
        if not conversation_id:
            conversation_id = object_id_of(request.path)
        if conversation_id:
            return f"会话 {conversation_id[:8]}", conversation_id[:64]
        # 拿不到会话内码就不要退回「标题」：标题是会话名，不是审计对象
        return "", ""

    # 1/2. 人类可读字段：类型专属键优先，再退回通用键（保持原有兜底能力）
    keys: list[str] = []
    for key in (*_TARGET_KEYS_BY_TYPE.get(target_type, ()), *_TARGET_KEYS):
        if key not in keys:
            keys.append(key)

    summary = ""
    for key in keys:
        for source in (body, data):
            value = source.get(key) if isinstance(source, dict) else None
            if isinstance(value, str) and value.strip():
                summary = value.strip()[:64]
                break
        if summary:
            break

    # 4/5. 对象内码：先看请求体/响应体显式的 id，再从路径里找（末段不一定是 id，
    #      例如 /api/employees/12/audit/ 的末段是 audit）
    target_id = ""
    for source in (data, body):
        for key in ("id", "userId", "employeeId", "departmentId", "menuId"):
            value = source.get(key) if isinstance(source, dict) else None
            if value not in (None, ""):
                target_id = str(value)[:64]
                break
        if target_id:
            break
    if not target_id:
        target_id = object_id_of(request.path)

    # 列表查询：没有单个对象，就记「查的是哪一类」（如「用户列表」，不带条数）
    if not summary and _is_list_payload(payload, body) and target_type:
        summary = f"{target_type}列表"

    # 仍然没有名字（删除、状态切换等）→ 用中文名兜底，别把内码当对象写进列表
    if not summary and (hint_name or target_id):
        summary = (hint_name or resolve_target_name(target_type, target_id) or "")[:64]

    if not summary and target_id:
        summary = f"{target_type or '记录'} {target_id[:8]}"
    return summary[:128], target_id


# 路径里的对象内码：32 位 UUID（用户/角色/菜单）或纯数字主键（员工/部门）
_ID_SEGMENT_RE = re.compile(
    r"[0-9a-fA-F]{32}"
    r"|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"|\d{1,19}"
)


def object_id_of(path: str) -> str:
    """从接口路径里取对象内码：跳过 ``api/<app>`` 后第一个「像内码」的段落。

    为什么不再只看末段：``/api/employees/12/audit/``、``/api/auth/users/<id>/password/``
    的对象内码都在中间，末段是动作名（audit / password）。
    """
    parts = [part for part in (path or "").split("/") if part]
    for part in parts[2:]:
        if _ID_SEGMENT_RE.fullmatch(part):
            return part
    return ""


# ---------------------------------------------------------------------------
# 中文名回查：把 (对象类型, 内码) 还原成人能看懂的名字
# ---------------------------------------------------------------------------
def resolve_target_names(pairs) -> dict[tuple[str, str], str]:
    """批量把 ``(target_type, target_id)`` 解析成中文名（一次一类型一条 SQL）。

    取不到的键**不出现在返回里**（对象已删除 / 不是可解析的类型），调用方回落到快照。
    ``pairs`` 可以是可迭代的二元组集合，也可以是单条 ``(type, id)``。
    """
    grouped: dict[str, set[str]] = {}
    for target_type, target_id in pairs:
        spec = _TARGET_MODEL_SPECS.get((target_type or "").strip())
        if not spec or not target_id:
            continue
        grouped.setdefault(target_type, set()).add(str(target_id))

    result: dict[tuple[str, str], str] = {}
    for target_type, raw_ids in grouped.items():
        model, fields, cast = _model_of(target_type)
        keys = []
        for raw in raw_ids:
            try:
                keys.append(cast(raw))
            except (TypeError, ValueError):
                continue  # 内码类型不匹配（比如用户表里传了 "employees"）直接跳过
        if not keys:
            continue
        try:
            for obj in model.objects.filter(pk__in=keys).only("pk", *fields):
                name = _first_text(obj, fields)
                if name:
                    result[(target_type, str(getattr(obj, "pk", "")))] = name[:64]
        except Exception:  # noqa: BLE001 - 名字回查失败不能影响审计列表
            logger.exception("回查操作对象名称失败：type=%s ids=%s", target_type, len(keys))
    return result


def resolve_target_name(target_type: str, target_id: str) -> str:
    """单个对象的中文名（取不到返回空串）。"""
    if not target_type or not target_id:
        return ""
    return resolve_target_names({(target_type, str(target_id))}).get((target_type, str(target_id)), "")


def object_ids_matching(keyword: str, limit: int = 200) -> list[str]:
    """关键字命中的对象内码（按中文名模糊匹配：用户昵称/账号、员工姓名…）。

    为什么需要它：老记录的「操作对象」列可能存着内码，直接 ``target__icontains`` 搜不到
    「测试」这类中文名。这里把命中的内码找出来，让搜索与展示口径保持一致。
    只按名字查、不带企业条件 —— 结果仅用于拼 ``target_id__in``，数据边界仍由外层
    的企业过滤保证，不会因此越权。
    """
    text = (keyword or "").strip()
    if not text:
        return []
    ids: list[str] = []
    for target_type in _TARGET_MODEL_SPECS:
        model, fields, _cast = _model_of(target_type)
        condition = Q()
        for field in fields:
            condition |= Q(**{f"{field}__icontains": text})
        try:
            ids.extend(
                str(pk) for pk in model.objects.filter(condition).values_list("pk", flat=True)[:limit]
            )
        except Exception:  # noqa: BLE001 - 搜索兜底失败不影响主查询
            logger.exception("按名称搜索对象内码失败：type=%s", target_type)
    return ids


def _model_of(target_type: str):
    """按对象类型取模型类、名称字段与主键转换函数（延迟 import，避免应用加载顺序问题）。"""
    module_path, model_name, fields, cast = _TARGET_MODEL_SPECS[target_type]
    module = importlib.import_module(module_path)
    return getattr(module, model_name), fields, cast


def _first_text(obj, fields) -> str:
    """按顺序取第一个非空字符串字段。"""
    for field in fields:
        value = getattr(obj, field, "") or ""
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def display_target(row, resolved_name: str = "") -> str:
    """「操作对象」的展示值：回查到的中文名优先，取不到才用写库时的快照。

    为什么以当前名字为准：老记录里存的可能是内码或账号名（如 ``0001``），只在写入侧改
    修不好历史数据；而审计页面要回答的是「动了谁」，用主数据当前的中文名最直观。
    对象已被删除 / 改名后查不到时，自然回落到当时的快照。
    """
    name = (resolved_name or "").strip()
    return (name or (row.target or "").strip())[:128]


def should_record(method: str, path: str) -> bool:
    """是否需要采集这条请求。"""
    if not path.startswith("/api/"):
        return False
    if path in IGNORED_EXACT:
        return False
    if any(path.startswith(prefix) for prefix in IGNORED_PREFIXES):
        return False
    # AI 助手的**结果轮询**（GET /api/ai/chat/<taskId>/）不算业务动作：
    # 前端 1.5 秒问一次，等一次回答能攒出十几条「AI助手 · 查询」。
    # 只排除 GET —— 提交（POST /api/ai/chat/）与取消（POST .../cancel/）仍然留痕。
    if method == "GET" and path.startswith("/api/ai/chat/"):
        return False
    if method == "OPTIONS":
        return False
    # GET 只记「列表/详情查询」，静态与预检都已排除
    return method in WRITE_METHODS or method == "GET"


def is_ignored_module(module: str, page_path: str) -> bool:
    """这个「模块」是否不参与审计。

    首页/工作台是所有账号共有的门户（与个人中心同口径）：进去看一眼不算业务操作。
    两条判据都要有 —— 模块名兜住正常解析，页面路径兜住「模块没解析出来」的情况。
    """
    name = (module or "").strip()
    if name and name in IGNORED_MODULES:
        return True
    path = (page_path or "").split("?")[0].rstrip("/") or "/"
    return path in IGNORED_PAGE_PATHS


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------
# 「同一个页面动作」的合并窗口（秒）。
#
# 一个页面加载常常**并发**打好几个查询接口（菜单管理 = 菜单树 + 顶栏组），
# 若逐条落库，用户看到的就是「一次查询出现两条一模一样的记录」。
# 这里按「同一人 + 同一企业 + 同一页面 + 同一操作类型」在极短窗口内合并成一行。
# 窗口取 3 秒：并发请求通常在 1 秒内成对到达，而用户手动再点一次「查询」一般远大于 3 秒。
QUERY_MERGE_WINDOW_SECONDS = 3


def _collapse_query_duplicate(row: OperationLog) -> None:
    """把刚写入的「查询」并进窗口内**更早**的同组记录，然后删掉自己。

    为什么放在写入之后做：同一页面的多个接口是**并发**发出的，两个请求会同时
    「查不到已有行 → 各自插入」，先查后写根本拦不住（实测就是两条）。
    这里改成「先写、再按 (created_at, id) 顺序向前归并」：

    * 只有**较晚**的那条会被删掉，较早的那条吸收耗时与请求数；
    * 两条记录不可能互相比对方晚（严格全序），所以不会出现「互相删除」；
    * 无论并发几条，最终稳定收敛为 1 条。

    合并键：操作人 + 企业 + 页面路径 + 操作类型（**不含接口路径** ——
    tree / topbars 本来就是同一个页面动作的两半）。

    **对象也不参与合并**：页面装载时几个接口的对象通常都是空的（都是「列表查询」），
    但「进入模块」之后紧接着点开某一条记录，是**另一次动作**，不能把它并进进入模块那行
    （否则页面上只剩一条「查看某某」，看起来像没记「进入模块」）。所以：

    * 本次请求对象为空 → 只与同样没有对象的行合并（页面装载的并发查询）；
    * 本次请求有对象 → 必须同一对象且同一接口，避免把「提问」和「查看会话」并掉。
    """
    since = timezone.now() - timedelta(seconds=QUERY_MERGE_WINDOW_SECONDS)
    candidates = OperationLog.objects.filter(
        user_id=row.user_id,
        enterprise_id=row.enterprise_id,
        module_path=row.module_path,
        action=row.action,
        created_at__gte=since,
    ).exclude(pk=row.pk)
    if (row.target_id or "").strip():
        candidates = candidates.filter(target_id=row.target_id, path=row.path)
    else:
        candidates = candidates.filter(target_id="")
    candidates = candidates.order_by("created_at", "id")[:5]
    mine = (row.created_at, row.id)
    target = next((item for item in candidates if (item.created_at, item.id) < mine), None)
    if target is None:
        return

    target.duration_ms = int(target.duration_ms or 0) + int(row.duration_ms or 0)
    target.request_count = int(target.request_count or 1) + int(row.request_count or 1)
    target.http_status = row.http_status
    target.biz_code = row.biz_code
    target.error_msg = row.error_msg or target.error_msg
    # 保留行若没有对象（并发时先落库的可能是取不到对象的那个接口），用后一条补齐，
    # 避免「合并之后反而留了一条操作对象为空的记录」
    if not target.target and row.target:
        target.target = row.target
        target.target_type = target.target_type or row.target_type
        target.target_id = target.target_id or row.target_id
        target.button = target.button or row.button
    # 只要有一次失败就整体记失败，避免「合并后把失败吞掉」
    if row.result != OP_RESULT_SUCCESS:
        target.result = row.result
    target.save(update_fields=[
        "duration_ms", "request_count", "http_status", "biz_code", "error_msg", "result",
        "target", "target_type", "target_id", "button", "updated_at",
    ])
    row.delete()


def record_operation(*, user, enterprise_id: str, method: str, path: str, module: str, module_path: str,
                     topbar: str = "", topbar_item: str = "",
                     button: str, target_type: str, target: str, target_id: str, action: str,
                     result: str, http_status: int, biz_code: int, error_msg: str, duration_ms: int,
                     ip: str, user_agent: str) -> None:
    """写入一行操作日志。**失败只记日志，绝不影响业务响应**。"""
    try:
        fields = {
            "user_id": getattr(user, "id", "") or "",
            "enterprise_id": (enterprise_id or "")[:64],
            "module_path": (module_path or "")[:255],
            "action": (action or "")[:16],
            "result": result or OP_RESULT_SUCCESS,
            "http_status": int(http_status or 200),
            "biz_code": int(biz_code or 200),
            "error_msg": (error_msg or "")[:255],
            "duration_ms": max(0, int(duration_ms or 0)),
        }
        row = OperationLog.objects.create(
            user_id=fields["user_id"],
            username=getattr(user, "username", "") or "",
            nickname=getattr(user, "nickname", "") or "",
            role=getattr(user, "role", "") or "",
            # 企业：由调用方传入「请求进入时」的快照，见 middleware 注释
            enterprise_id=fields["enterprise_id"],
            module=(module or "")[:64],
            module_path=fields["module_path"],
            # 顶栏：只有启用顶栏的模块才有值，未启用时保持空串（前端不显示这一行）
            topbar=(topbar or "")[:64],
            topbar_item=(topbar_item or "")[:64],
            button=(button or "")[:32],
            target_type=(target_type or "")[:32],
            target=(target or "")[:128],
            target_id=(target_id or "")[:64],
            action=fields["action"],
            result=fields["result"],
            http_status=fields["http_status"],
            biz_code=fields["biz_code"],
            error_msg=fields["error_msg"],
            duration_ms=fields["duration_ms"],
            method=(method or "")[:8],
            path=(path or "")[:255],
            ip=(ip or "")[:64],
            user_agent=(user_agent or "")[:255],
        )
        # 只合并「查询」：增/删/改/审核是明确的一次动作，逐条记账才有审计价值
        if fields["action"] == OP_ACTION_QUERY:
            _collapse_query_duplicate(row)
    except Exception:  # noqa: BLE001 - 审计写失败不能影响业务
        logger.exception("写入操作日志失败：user=%s %s %s", getattr(user, "username", ""), method, path)


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------
def build_queryset(*, enterprise_id: str, keyword: str = "", module: str = "", action: str = "",
                   result: str = "", start=None, end=None, order: str = "desc"):
    """操作日志查询（不含分页）。

    **第一道也是唯一一道数据边界：``enterprise_id`` 必须等于查看人当前企业。**

    * 不提供任何「超管豁免 / 跨企业」分支 —— 这是与登录日志合并列表时踩过的坑：
      一旦有 ``Q(role="superuser")`` 这样的跨企业旁路，切到 B 企业还能看到 A 企业的记录；
    * 传空企业（未绑企业）直接返回空集，宁可看不到也不能越权；
    * 前端不参与企业参数，传了也无效（视图只认 ``request.user.enterprise_id``）。
    """
    queryset = OperationLog.objects.all()
    if not enterprise_id:
        return queryset.none()
    queryset = queryset.filter(enterprise_id=enterprise_id)

    if keyword:
        condition = (
            Q(username__icontains=keyword)
            | Q(nickname__icontains=keyword)
            | Q(target__icontains=keyword)
        )
        # 老记录的对象列可能只是内码，按中文名搜不到 → 把名字命中的内码一并纳入
        matched_ids = object_ids_matching(keyword)
        if matched_ids:
            condition |= Q(target_id__in=matched_ids)
        queryset = queryset.filter(condition)
    if module:
        queryset = queryset.filter(module=module)
    if action:
        queryset = queryset.filter(action=action)
    if result:
        queryset = queryset.filter(result=result)
    if start:
        queryset = queryset.filter(created_at__gte=start)
    if end:
        queryset = queryset.filter(created_at__lte=end)

    # 时间排序：默认倒序（最新在前）；正序时用 id 兜底，保证翻页不重不漏
    return queryset.order_by("created_at", "id") if order == "asc" else queryset.order_by("-created_at", "-id")


def to_payload(row: OperationLog, enterprise_name: str = "", target_name: str = "") -> dict:
    """序列化一行（驼峰），时间统一本地时区。

    ``target_name``：调用方按 ``(target_type, target_id)`` 批量回查到的中文名。
    老记录里对象列存的可能是内码/账号，靠它换成人能看懂的名字（见 ``display_target``）。
    """
    return {
        "id": row.id,
        "createdAt": _local_text(row.created_at),
        "userId": row.user_id,
        "username": row.username,
        "nickname": row.nickname or row.username,
        "role": row.role or "",
        "enterpriseId": row.enterprise_id or "",
        "enterpriseName": enterprise_name or row.enterprise_id or "",
        "module": row.module or "",
        "modulePath": row.module_path or "",
        # 顶栏组 / 顶栏菜单项：模块未启用顶栏时均为空串
        "topbar": row.topbar or "",
        "topbarItem": row.topbar_item or "",
        "button": row.button or "",
        "targetType": row.target_type or "",
        # 展示值：中文名优先（回查主数据），回查不到再用写库时的快照
        "target": display_target(row, target_name),
        "targetId": row.target_id or "",
        "action": row.action or "",
        "actionLabel": OP_ACTION_LABELS.get(row.action, row.action or ""),
        "result": row.result or OP_RESULT_SUCCESS,
        "resultLabel": OP_RESULT_LABELS.get(row.result, row.result or ""),
        "errorMsg": row.error_msg or "",
        "httpStatus": row.http_status,
        "bizCode": row.biz_code,
        "durationMs": row.duration_ms,
        "method": row.method or "",
        "path": row.path or "",
        "ip": row.ip or "",
        "userAgent": row.user_agent or "",
    }


def _local_text(value) -> str:
    """UTC → 本地时区 ``YYYY-MM-DD HH:mm:ss``（与其它 to_payload 口径一致）。"""
    if not value:
        return ""
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.strftime("%Y-%m-%d %H:%M:%S")


def filter_options(enterprise_id: str) -> dict:
    """筛选下拉的数据源。

    * 操作类型 / 结果：常量表（即使当前没有数据也能筛，避免「下拉是空的」）；
    * 模块：取**本企业**日志里实际出现过的值，按出现次数倒序 —— 只列本企业的模块，
      既避免跨企业信息泄漏，也不会出现「选了查不到」的选项。
    """
    modules = []
    if enterprise_id:
        rows = (
            OperationLog.objects.filter(enterprise_id=enterprise_id)
            .exclude(module="")
            .values("module")
            .annotate(total=Count("id"))
            .order_by("-total")[:50]
        )
        modules = [{"value": row["module"], "label": row["module"]} for row in rows]
    return {
        "modules": modules,
        "actions": [{"value": value, "label": label} for value, label in OP_ACTION_CHOICES],
        "results": [{"value": value, "label": label} for value, label in OP_RESULT_CHOICES],
    }
