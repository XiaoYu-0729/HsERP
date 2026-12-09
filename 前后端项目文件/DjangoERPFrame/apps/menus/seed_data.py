"""内置数据：系统菜单、示例顶栏、示例自定义菜单。

系统菜单是「产品内置」的：前端只能查看，接口层也会拒绝任何写操作
（``menu_type=system`` → ``Forbidden``）。这样升级模板时不会因为用户改过菜单而冲突。

既然界面上改不了，**系统菜单的绑定关系（顶栏）也只能由这里定义**：
在节点上写 ``"topbar": "<顶栏 code>"``，同步时由 ``_apply_config_bindings`` 收敛到库里。
顶栏组只能绑在叶子菜单上（有子项的分组是节点，不允许绑定顶栏），且不做继承——
每个菜单只显示自己绑的那一组（见 ``selectors.build_tree``）。

新增/删除内置菜单只需改这里的配置，然后执行 ``python manage.py seed_menus``：
配置里没有的系统菜单会被 ``_prune_system_menus`` 清掉（以代码为准，避免老库留死链）。
"""
from __future__ import annotations

from django.core.exceptions import ImproperlyConfigured
from django.db import transaction

from apps.menus import channels, visibility
from apps.menus.models import MENU_TYPE_CUSTOM, MENU_TYPE_SYSTEM, Menu, TopBar, TopBarItem

# (path, name, icon, component, sort, children)
SYSTEM_MENUS: list[dict] = [
    {
        # 侧边栏 / 顶栏 / 标签栏统一叫「首页」（第 79 轮改名，原「工作台」）
        "name": "首页",
        "path": "/dashboard",
        "icon": "Odometer",
        "component": "dashboard",
        "sort": 10,
        # 首页是**叶子菜单**：点它直接进 /dashboard，不再往下挂子菜单
        "children": [],
    },
    {
        # AI助手：**一级菜单**，与「首页」同级（不挂在首页下面）。
        # 页面 /ai/chat 的视图标识 ai-chat 注册在 src/views/registry.ts，
        # 静态路由在 src/router/modules/ai.ts。
        #
        # path 指向顶栏组的第一项「智能体」——点侧边栏的「AI助手」默认落在智能体，
        # 顶栏再切到「充值」，两者都在 /ai/* 下，属于同一个模块。
        "name": "AI助手",
        "path": "/ai/chat",
        "icon": "MagicStick",
        "component": "ai-chat",
        "sort": 15,
        "topbar": "ai-nav",
    },
    {
        "name": "系统管理",
        "path": "",
        "icon": "Setting",
        "sort": 20,
        # 系统管理整块是管理员专用：显式标记「仅管理员可见」。
        # 这样弹窗里的可见性文案与侧边栏行为一致（不依赖 `/system` 角色门控这一层兜底）。
        "visible": False,
        # 分组本身不绑顶栏：顶栏与侧边栏是两件独立的事，只有真正需要横向导航的菜单才配，
        # 没配就是「不显示顶栏」（例如用户管理、企业信息）。
        "children": [
            {
                "name": "菜单管理",
                "path": "/menu/sidebar",
                "icon": "Menu",
                "component": "system-menu",
                "sort": 1,
                # 系统菜单只读，绑定只能写在种子里（见 _apply_config_bindings）
                "topbar": "sys-menu-nav",
            },
            {
                # 用户管理 / 角色管理：原挂在「人员管理」分组下，该分组已下线，
                # 两项提到系统管理下、与「菜单管理」同级。
                # 名称 / 路由 / 图标 / 视图标识（权限标识）一律保持不变。
                "name": "用户管理",
                "path": "/system/user",
                "icon": "User",
                "component": "system-user",
                "sort": 2,
            },
            {
                "name": "角色管理",
                "path": "/system/role",
                "icon": "Avatar",
                "component": "system-role",
                "sort": 3,
            },
            {
                # 企业信息：原「企业基本信息」，原来挂在「企业信息管理」分组下；
                # 该分组已下线，这一项提到系统管理下，与「菜单管理」同级。
                "name": "企业信息",
                "path": "/system/enterprise",
                "icon": "Document",
                "component": "system-enterprise",
                "sort": 4,
            },
            {
                # 系统日志：**二级分组**（无 path，不可跳转），下挂两个三级页面。
                # 分组本身不写 visible：父级「系统管理」已是「仅管理员可见」，
                # 种子收尾的 visibility.sync_hidden_from_ancestors() 会把整枝级联为不可见，
                # 与路由 meta.roles 保持一致，普通用户既看不到也进不来。
                "name": "系统日志",
                "path": "",
                "icon": "Tickets",
                "component": "",
                "sort": 5,
                "children": [
                    {
                        # 登录日志：数据源 T_SYS_LOGIN_LOG，登录/登出接口自动埋点
                        "name": "登录日志",
                        "path": "/system/log/login",
                        "icon": "Clock",
                        "component": "system-login-log",
                        "sort": 1,
                    },
                    {
                        # 操作日志：当前为占位页（视图已注册，便于后续接入真实接口）
                        "name": "操作日志",
                        "path": "/system/log/operation",
                        "icon": "Memo",
                        "component": "system-log-operation",
                        "sort": 2,
                    },
                ],
            },
            {
                # 报表设计：原**一级菜单「报表中心」**，现收进「系统管理」下（与其它系统页同级）。
                #
                # 页面本身很薄：/report/design 只负责从 `/api/report/entry/` 取一张短票，
                # 再把 iframe 指向 `/jimureport/erp-entry?ticket=...` —— 报表本体由
                # Spring Boot 业务后端（D:\IdeaProject\SpringERPBusiness，积木报表）渲染，
                # Django 只做反代与身份透传（见 apps/report）。
                #
                # 不绑顶栏组：这个模块只有一个页面，没有横向导航需求。
                # 父级「系统管理」是 visible=False（仅管理员），这里不重复写，可见性由
                # visibility.sync_hidden_from_ancestors() 级联下来，与其它系统页一致。
                "name": "报表设计",
                "path": "/report/design",
                "icon": "DataAnalysis",
                "component": "report-design",
                "sort": 6,
            },
        ],
    },
    {
        # 基础资料：与「系统管理」同级的一级菜单，**非管理员同样可见可访问**。
        # 这里只放全公司通用的主数据页面（部门 / 员工），所以不写 visible: False；
        # 子菜单会随父级一起对普通用户开放（父子可见性联动，见 apps/menus/visibility.py）。
        #
        # 「文件管理」已从这里**移出**（不再是基础资料的子项），改为它下面那条一级菜单：
        # 它是「模块入口 + 顶栏组」形态的页面，挂在分组里会多一层无意义的父子层级，
        # 也让侧边栏高亮必须落在二级项上。现在两者平级，各管各的。
        "name": "基础资料",
        "path": "",
        "icon": "Collection",
        "component": "",
        "sort": 30,
        "children": [
            {
                # 数据源是 DBA 提供的 department 表（docs/sql/sqlserver/10_department.sql）
                "name": "部门管理",
                "path": "/system/department",
                "icon": "Grid",
                "component": "system-department",
                "sort": 1,
            },
            {
                # 数据源是 DBA 提供的 employee 表（docs/sql/sqlserver/11_employee.sql）
                "name": "员工管理",
                "path": "/system/employee",
                "icon": "Postcard",
                "component": "system-employee",
                "sort": 2,
            },
        ],
    },
    {
        # 文件管理：**一级菜单**（与「基础资料」「个人中心」同级），原挂在「基础资料」下。
        #
        # 形态与「AI助手」一致：叶子菜单（有 path、无子项）+ 绑定顶栏组 ——
        # 默认落到「个人文件」（顶栏组 files-nav 的第一项），同一页面下的不同文件域
        # 各自使用独立路径（`/files/personal`、`/files/hr`…），一页一个管理根目录
        # （见 apps/filestore/scopes.py）。**路径一律不带 `?` 查询串**。
        # 目录按企业隔离，存在 D:/HsERP_FIle/EnterpriseFolder 下，见 apps/filestore。
        #
        # sort 取 35：排在「基础资料」(30) 之后、「个人中心」(90) 之前，
        # 落地后同级由 _renumber_all_sorts() 收敛为连续序号。
        "name": "文件管理",
        "path": "/files/personal",
        "icon": "FolderOpened",
        "component": "file-manage",
        "sort": 35,
        "topbar": "files-nav",
        "children": [],
    },
    {
        "name": "个人中心",
        "path": "/profile",
        "icon": "Avatar",
        "component": "profile",
        "sort": 90,
        "children": [],
    },
]

# 内置顶栏：只读，不允许在界面上增删改
SYSTEM_TOPBARS: list[dict] = [
    {
        # AI 助手模块的顶栏导航：只有两个一级项（都带 path、无子项），
        # 「智能体」是模块落地页（与侧边栏 AI助手 的 path 一致）。
        "name": "AI助手导航",
        "code": "ai-nav",
        "description": "系统内置顶栏（只读）：AI 助手的智能体 / 充值",
        "items": [
            # 显式声明 component：`/ai/recharge` 在菜单表里没有自己的记录，
            # 不写会落到「默认占位页」（顶栏项视图列显示为占位）。
            {"title": "智能体", "path": "/ai/chat", "icon": "MagicStick", "component": "ai-chat"},
            {"title": "充值", "path": "/ai/recharge", "icon": "Wallet", "component": "ai-recharge"},
        ],
    },
    {
        # 文件管理的顶栏：内置只给「个人文件」一个入口 —— 其它业务域（行政 / 人事 / 合同…）
        # 业务上并不存在固定清单，由企业自己建指向 `/files/xxx` 的菜单/顶栏项，
        # 对应的磁盘管理根目录由 filestore.sync_route_scopes 按路由创建。
        "name": "文件管理导航",
        "code": "files-nav",
        "description": "系统内置顶栏（只读）：个人文件",
        "items": [
            # 显式声明 component：保险起见不依赖「同路径菜单」是否恰好被下发。
            {"title": "个人文件", "path": "/files/personal", "icon": "User", "component": "file-manage"},
        ],
    },
    {
        "name": "菜单管理导航",
        "code": "sys-menu-nav",
        "description": "系统内置顶栏（只读）：侧边栏管理 / 顶栏管理，各分「自定义」「系统」两级",
        "items": [
            # 只保留两个一级项，不再挂二级菜单：
            # 一级项自己带 path，点击直接切到对应页面（默认的「自定义」视图）；
            # 「自定义 / 系统」的切换交给页面内的页签（路由上的 ?type= 参数）。
            #
            #   侧边栏管理  → /menu/sidebar
            #   顶栏管理    → /menu/topbar
            #
            # 两个入口渲染的是**同一个页面组件**（`system-menu` → MenuManageView）。
            # `/menu/topbar` 在菜单表里没有自己的记录（侧边栏只需要一条），
            # 所以这里显式声明 component，否则会落到「默认占位页」。
            {
                "title": "侧边栏管理", "path": "/menu/sidebar",
                "icon": "Menu", "component": "system-menu",
            },
            {
                "title": "顶栏组管理", "path": "/menu/topbar",
                "icon": "Expand", "component": "system-menu",
            },
        ],
    },
]

def _create_topbar_items(topbar: TopBar, nodes: list, parent: TopBarItem | None = None,
                         level: int = 1, is_system: bool = False) -> int:
    """递归写入顶栏导航项（最多三级），返回写入的条数。

    ``is_system``：系统顶栏组的导航项标记为内置（界面只读，可在其下加自定义子项）。
    """
    total = 0
    for index, node in enumerate(nodes):
        item = TopBarItem.objects.create(
            topbar=topbar,
            parent=parent,
            level=level,
            is_system=is_system,
            title=node["title"],
            path=node.get("path", ""),
            icon=node.get("icon", ""),
            component=node.get("component", ""),
            sort=index,
        )
        total += 1
        children = node.get("children") or []
        if children:
            total += _create_topbar_items(topbar, children, item, level + 1, is_system=is_system)
    return total


def _sync_topbar_items(topbar: TopBar, nodes: list, parent: TopBarItem | None = None,
                       level: int = 1) -> int:
    """系统顶栏导航项的**增量同步**（按标题匹配），返回新建条数。

    为什么不用「删光重建」：系统顶栏组允许用户在其下加自定义子项/一级项，
    每次 seed 都删光会把用户数据清掉。这里只同步配置里列出的系统项本身：
    * 已有同名系统项 → 更新 path/icon/层级/排序，**保留其下用户加的子项**；
    * 配置里新增的 → 创建（is_system=True）；
    * 配置里删掉的系统项 → 删除，其下的自定义子项先上提到它的父级。
    """
    created = 0
    existing = {item.title: item for item in TopBarItem.objects.filter(topbar=topbar, parent=parent)}
    for index, node in enumerate(nodes):
        item = existing.pop(node["title"], None)
        if item is None:
            item = TopBarItem.objects.create(
                topbar=topbar, parent=parent, level=level, is_system=True,
                title=node["title"], path=node.get("path", ""), icon=node.get("icon", ""), sort=index,
            )
            created += 1
        else:
            changed: list[str] = []
            if (item.path or "") != (node.get("path") or ""):
                item.path = node.get("path") or ""
                changed.append("path")
            if (item.icon or "") != (node.get("icon") or ""):
                item.icon = node.get("icon") or ""
                changed.append("icon")
            # 系统内置项也可以显式声明视图：某些页面在菜单表里没有对应记录
            # （如 `/menu/topbar` 与 `/menu/sidebar` 是同一页面的两个入口），
            # 不写就会落到「默认占位页」。界面仍然只读，只由 seed 维护。
            if (item.component or "") != (node.get("component") or ""):
                item.component = node.get("component") or ""
                changed.append("component")
            if item.level != level:
                item.level = level
                changed.append("level")
            if item.sort != index:
                item.sort = index
                changed.append("sort")
            if not item.is_system:
                item.is_system = True
                changed.append("is_system")
            if changed:
                item.save(update_fields=[*changed, "updated_at"])

        children = node.get("children") or []
        if children:
            created += _sync_topbar_items(topbar, children, item, level + 1)

    # 配置里已经没有的系统项：删除前把用户挂在它下面的自定义子项上提到本层
    for item in existing.values():
        if not item.is_system:
            continue
        for child in item.children.filter(is_system=False):
            TopBarItem.objects.filter(pk=child.pk).update(parent=parent, level=level)
        item.delete()
    return created


def _create_menu(node: dict, parent: Menu | None, menu_type: str, topbars: dict[str, TopBar],
                 level: int, report: dict, enterprise_id: str = "",
                 claimed: set | None = None) -> None:
    """递归写入菜单（幂等）。

    ``claimed`` 记录本次 sync 里已经被认领的菜单 id：一个节点只能被配置里的**一个**位置占用。
    否则「父节点原本占着子节点的 path」这种结构调整会互相抢同一条记录
    （例如 企业信息管理 从 /system/enterprise 改成分组、同路径挪给子节点 企业基本信息）。
    """
    if claimed is None:
        claimed = set()
    path = node.get("path") or ""
    parent_id = parent.id if parent else None

    if path:
        # 有路由的节点用 path 做幂等键（排除本次已被别的节点认领的记录）
        menu = (
            Menu.objects.filter(path=path, menu_type=menu_type)
            .exclude(pk__in=claimed)
            .first()
        )
        if (menu is None or menu.parent_id != parent_id) and menu_type == MENU_TYPE_SYSTEM:
            # 系统菜单的「同级 + 同名」老记录优先复用：配置给某个节点换了 path/父子关系时，
            # 老库里的那条记录应该跟着走，而不是新插一条、把旧记录留给 prune 删掉。
            menu = (
                Menu.objects.filter(name=node["name"], parent=parent, menu_type=menu_type)
                .exclude(pk__in=claimed)
                .first()
            ) or menu
    else:
        # 分组节点没有 path，必须用「同级 + 同名」判定，
        # 否则每次 seed 都会插入一条新的分组，菜单树里出现重复的「系统管理」
        menu = (
            Menu.objects.filter(name=node["name"], parent=parent, menu_type=menu_type)
            .exclude(pk__in=claimed)
            .first()
        )

    if menu is None:
        # 绑定关系只看本节点自己写没写 topbar，不向下传递：
        # 只写本节点自己的绑定，不向下传递：子菜单各自管各自的顶栏（selectors.build_tree）
        bar = topbars.get(node.get("topbar") or "")
        if bar is not None:
            # 种子写错通道（系统菜单挂自定义顶栏）当场报错，别留到运行期才露出来
            channels.ensure_binding(menu_type, bar)
        menu = Menu.objects.create(
            name=node["name"],
            path=path,
            icon=node.get("icon", ""),
            component=node.get("component", ""),
            menu_type=menu_type,
            # 系统菜单全局共享（空企业）；自定义示例菜单归属默认企业
            enterprise_id="" if menu_type == MENU_TYPE_SYSTEM else enterprise_id,
            parent=parent,
            level=level,
            sort=node.get("sort", 0),
            topbar_enabled=bool(bar),
            topbar=bar,
            external=bool(node.get("external")),
            # 未配置时默认「非管理员可见」；系统管理这类管理员专用的节点在种子里写 False
            visible=node.get("visible", True),
            description="内置菜单（只读）" if menu_type == MENU_TYPE_SYSTEM else "示例菜单，可自由修改",
        )
        report["menus"] += 1
    elif menu_type == MENU_TYPE_SYSTEM:
        # 系统菜单的结构以代码为准：层级、路由、组件、名称、图标全部按配置收敛。
        # 老库里「企业信息管理」原来是叶子（path=/system/enterprise），改成分组后必须把
        # path/component 清空，否则它仍会被当成可点击页面，和子项「企业基本信息」抢同一个路由。
        # 自定义菜单不动 —— 用户自己拖过的结构、填过的 path 都要保留。
        updates: list[str] = []
        if menu.parent_id != parent_id:
            menu.parent = parent
            updates.append("parent")
        if menu.level != level:
            menu.level = level
            updates.append("level")
        if (menu.path or "") != path:
            menu.path = path
            updates.append("path")
        if (menu.component or "") != (node.get("component") or ""):
            menu.component = node.get("component") or ""
            updates.append("component")
        if menu.name != node["name"]:
            menu.name = node["name"]
            updates.append("name")
        if (menu.icon or "") != (node.get("icon") or ""):
            menu.icon = node.get("icon") or ""
            updates.append("icon")
        # 排序也一起收敛：系统菜单在界面上是只读的，sort 属于代码资产；
        # 而且**换父级时旧 sort 必须重写** —— 「基础资料下的 3」搬到一级后仍是 3，
        # 会被 _renumber_all_sorts() 排到「首页」(10) 前面，菜单顺序凭空错位。
        if menu.sort != node.get("sort", 0):
            menu.sort = node.get("sort", 0)
            updates.append("sort")
        if updates:
            menu.save(update_fields=[*updates, "updated_at"])
    claimed.add(menu.id)

    for child in node.get("children", []):
        _create_menu(child, menu, menu_type, topbars, level + 1, report, enterprise_id, claimed)


def _assert_config() -> None:
    """种子自检：系统顶栏必须至少配一个导航项。

    `sync()` 对系统顶栏是「先删光导航项、再按配置重建」。如果配置里的 items 被误清空，
    结果是库里导航项全没了、重建 0 条，命令还照样报「成功」——顶栏变成空壳，
    前端 `AppTopbar` 的 `v-if` 直接不渲染，页面上整条顶栏消失。
    所以在动手之前先断言（`sync` 是事务，抛错等于什么都不改）。
    """
    for config in SYSTEM_TOPBARS:
        if not config.get("items"):
            raise ImproperlyConfigured(
                f"系统顶栏「{config['name']}」({config['code']}) 没有配置任何导航项；"
                f"如果要下线它，请从 SYSTEM_TOPBARS 里整条移除，而不是留空 items"
            )

    # 顶栏组只能绑叶子菜单：节点（有 children）不允许带 topbar，配错在这里直接拦下
    for nodes in (SYSTEM_MENUS,):
        for node in _walk_config(nodes):
            if node.get("topbar") and node.get("children"):
                raise ImproperlyConfigured(
                    f"分组节点「{node['name']}」配置了 topbar={node['topbar']!r}；"
                    f"节点菜单项不允许启用顶栏，请把绑定移到它下面的叶子菜单上"
                )


@transaction.atomic
def sync(force: bool = False) -> dict:
    """幂等写入内置数据。

    ``force=True`` 时会把系统菜单的展示属性（名称/图标/排序）拉回代码定义，
    但仍不会删除用户自建的自定义菜单。

    不管有没有 ``force``，下面几件事每次都会做（系统菜单/顶栏在界面上是只读的，
    只能由种子收敛，否则老库会一直停在旧状态）：

    * 系统顶栏的导航项按配置重建；
    * 系统菜单的顶栏绑定按种子复位；
    * 种子里已经删掉的内置菜单、内置顶栏一并清理，避免留死链 / 孤儿顶栏。
    """
    report = {"menus": 0, "topbars": 0, "items": 0, "pruned": 0, "prunedBars": 0}
    _assert_config()

    topbars: dict[str, TopBar] = {}
    for config in SYSTEM_TOPBARS:
        topbar, created = TopBar.objects.get_or_create(
            code=config["code"],
            defaults={
                "name": config["name"],
                "description": config["description"],
                "is_system": True,
                # 系统顶栏组全平台共用（企业列为空）；自定义顶栏组由企业自己在界面上建
                "enterprise_id": "",
            },
        )
        if created:
            report["topbars"] += 1
        topbars[config["code"]] = topbar

        # 系统顶栏的导航项也是代码资产，每次都以配置为准收敛；
        # 但**不删光重建**：用户在系统顶栏组里加的自定义导航项要保留
        report["items"] += _sync_topbar_items(topbar, config["items"])

    # claimed 记录「本次配置占用了库里哪些记录」：prune 靠它判断哪些系统菜单已经下线。
    # 必须跨节点共享，否则同一条记录被两个位置抢用时会被重复认领（见 _create_menu 注释）。
    claimed: set = set()
    for node in SYSTEM_MENUS:
        _create_menu(node, None, MENU_TYPE_SYSTEM, topbars, 1, report, claimed=claimed)

    report["pruned"] = _prune_system_menus(keep_ids=claimed)
    # 系统顶栏同理：配置里删掉的（如旧的「系统导航」）连库一起清，避免留孤儿顶栏
    report["prunedBars"] = _prune_system_topbars()
    # 系统菜单的顶栏绑定以代码为准：界面上改不动，只能靠种子收敛
    _apply_config_bindings(SYSTEM_MENUS, topbars)
    # 可见性同理：系统菜单在界面上是只读的，配置里写「仅管理员可见」就必须落到库
    _apply_config_visibility(SYSTEM_MENUS)
    # 兜底：历史数据里可能残留「父隐藏子可见」，这里按祖先链全库收敛一次
    visibility.sync_hidden_from_ancestors()

    if force:
        # 系统菜单的展示属性以代码为准（避免手工改库导致文档与实现不一致）
        for node in SYSTEM_MENUS:
            if node["path"]:
                Menu.objects.filter(path=node["path"], menu_type=MENU_TYPE_SYSTEM).update(
                    name=node["name"], icon=node.get("icon", ""), sort=node.get("sort", 0)
                )
        # 分组节点没有 path，靠「父级 + 名称」定位
        _apply_config_sorts(SYSTEM_MENUS)

    # 同级排序统一收敛为 1..N（与菜单增删改时的规则保持一致）
    _renumber_all_sorts()

    return report


def _shift_subtree_level(menu: Menu, level: int) -> None:
    """把 ``menu`` 及其子孙的 ``level`` 整体改成从 ``level`` 开始（上提/下沉时用）。"""
    if menu.level != level:
        Menu.objects.filter(pk=menu.pk).update(level=level)
    for child in Menu.objects.filter(parent=menu):
        _shift_subtree_level(child, level + 1)


def _detach_custom_children(menu: Menu) -> int:
    """系统分组要下线时，先把挂在它下面的**自定义子菜单**上提到它的父级。

    ``Menu.parent`` 是 CASCADE：直接删系统分组会把用户在其下自建的子菜单一起删掉。
    系统菜单是代码资产，用户数据不是——所以这里保留用户数据，只把层级上移一格。
    返回被上提的子菜单数量（>0 时会在 seed 日志里体现）。
    """
    children = list(Menu.objects.filter(parent=menu, menu_type=MENU_TYPE_CUSTOM))
    if not children:
        return 0
    new_parent = menu.parent
    new_level = (new_parent.level + 1) if new_parent else 1
    for child in children:
        _shift_subtree_level(child, new_level)
        Menu.objects.filter(pk=child.pk).update(parent=new_parent)
    return len(children)


def _prune_system_menus(keep_ids: set | None = None) -> int:
    """删掉种子里已经不存在、但库里还留着的系统菜单（含其子树）。

    系统菜单完全由代码定义，配置里删一条就应该在库里消失——否则老环境会留着
    一条点进去 404 的死链（例如已下线的「顶栏管理」）。

    ``keep_ids``：本次 sync 中被配置**认领**的菜单 id（``_create_menu`` 收集）。
    用它做保留集合、而不是「配置里有 path 的那些 path」，是因为**分组节点没有 path**：
    配置里删掉一个分组（例如已下线的「企业信息管理」），旧的 path 集合永远看不见它，
    库里就会留下一个空分组 —— 在侧边栏里就是一条点不开、删不掉的孤立菜单。
    """
    if keep_ids is None:
        # 兼容旧调用：只按 path 保留（分组删不掉，仅供离线脚本使用）
        keep = {
            node["path"]
            for node in _walk_config(SYSTEM_MENUS)
            if (node.get("path") or "").strip()
        }
        stale = Menu.objects.filter(menu_type=MENU_TYPE_SYSTEM).exclude(path="").exclude(path__in=keep)
    elif not keep_ids:
        # 防御：keep_ids 为空意味着「本次配置一条系统菜单都没认领」，正常 seed 不会出现；
        # 这时按「全部删除」执行会把整棵系统菜单清空（曾因手工调用踩过），宁可不动
        return 0
    else:
        stale = Menu.objects.filter(menu_type=MENU_TYPE_SYSTEM).exclude(pk__in=set(keep_ids))
    targets = list(stale)
    if not targets:
        return 0
    # 整枝删除：先删子孙，再删自身，避免留下没有父级的孤儿节点
    removed = 0
    detached = 0
    removed_ids: list[str] = []
    for menu in targets:
        # 先把用户自建的自定义子菜单挪走，避免 CASCADE 连带删除
        detached += _detach_custom_children(menu)
        ids = _subtree_ids(menu)
        removed += Menu.objects.filter(id__in=ids).count()
        removed_ids.extend(ids)
        Menu.objects.filter(id__in=ids).delete()
    if removed_ids:
        # 菜单没了，指向它的「菜单级」操作权限（SCOPE_KEY=菜单 id，无外键）必须一起清掉
        from apps.menus import services as menu_services

        menu_services.drop_action_scopes_for_menus(removed_ids)
    if detached:
        # 只影响「系统分组被下线」的边界场景，正常 seed 不会走到这里
        print(f"提示：{detached} 个自定义子菜单已从下线的系统分组上提到上一层")
    return removed


def _walk_config(nodes: list):
    for node in nodes:
        yield node
        yield from _walk_config(node.get("children") or [])


def _prune_system_topbars() -> int:
    """删掉种子里已经不存在、但库里还留着的系统顶栏。

    系统顶栏是代码资产（只读、不能手工增删），配置里换掉一条就应该在库里消失。
    删除前先把还指向它的菜单解绑，避免留下「启用了顶栏但没绑」的半截状态；
    随后 ``_apply_config_bindings`` 会把配置里的绑定重新写对。
    """
    keep = {config["code"] for config in SYSTEM_TOPBARS}
    stale = TopBar.objects.filter(is_system=True).exclude(code__in=keep)
    if not stale.exists():
        return 0
    Menu.objects.filter(topbar__in=stale).update(topbar=None, topbar_enabled=False)
    count = stale.count()
    stale.delete()
    if count:
        # 导航项随组级联删除；页面级操作权限按路径存，清理所有配置过它的企业
        from apps.menus import services as menu_services
        from apps.menus.models import SCOPE_TYPE_PAGE, RoleActionScope

        codes = set(
            RoleActionScope.objects.filter(scope_type=SCOPE_TYPE_PAGE).values_list(
                "role__enterprise_id", flat=True
            )
        )
        for code in codes:
            menu_services.drop_orphan_page_scopes(code)
    return count


def _subtree_ids(menu: Menu) -> list[str]:
    ids = [menu.id]
    for child in menu.children.all():
        ids.extend(_subtree_ids(child))
    return ids


def _apply_config_bindings(nodes: list, topbars: dict[str, TopBar], parent: Menu | None = None) -> None:
    """把种子里声明的顶栏绑定写回库（系统菜单只读，界面改不了）。

    定位方式与 ``_apply_config_sorts`` 一致：叶子按 path、分组按「同级 + 名称」。
    """
    for node in nodes:
        path = (node.get("path") or "").strip()
        siblings = Menu.objects.filter(parent=parent)
        target = (siblings.filter(path=path).first() if path else siblings.filter(name=node["name"]).first())
        if target is None:
            continue
        bar = topbars.get(node.get("topbar") or "")
        enabled = bar is not None
        if bar is not None:
            channels.ensure_binding(target.menu_type, bar)
        if target.topbar_enabled != enabled or target.topbar_id != (bar.id if bar else None):
            target.topbar_enabled = enabled
            target.topbar = bar
            target.save(update_fields=["topbar_enabled", "topbar", "updated_at"])
        _apply_config_bindings(node.get("children") or [], topbars, target)


def _apply_config_visibility(nodes: list, parent: Menu | None = None, parent_hidden: bool = False) -> None:
    """按种子配置复位系统菜单的「非管理员是否可见」。

    只处理系统菜单：自定义菜单的可见性由管理员在界面上控制，不能被种子覆盖。
    定位规则与 ``_apply_config_sorts`` 一致（有 path 用 path，分组用「父级 + 名称」）。

    **父子联动**：父级被标成「仅管理员可见」时，子项一律写成不可见 ——
    即使种子配置里没这么写，也不让库里出现「父隐藏子可见」的脏数据。
    """
    for node in nodes:
        path = (node.get("path") or "").strip()
        siblings = Menu.objects.filter(parent=parent, menu_type=MENU_TYPE_SYSTEM)
        target = siblings.filter(path=path).first() if path else siblings.filter(name=node["name"]).first()
        if target is None:
            # 库里还没有这条（首次 seed 由 _create_menu 写入），别拿空 parent 去误匹配同名子节点
            continue
        visible = bool(node.get("visible", True)) and not parent_hidden
        if target.visible != visible:
            Menu.objects.filter(pk=target.pk).update(visible=visible)
        _apply_config_visibility(node.get("children") or [], target, parent_hidden or not visible)


def _apply_config_sorts(nodes: list, parent: Menu | None = None) -> None:
    """按种子配置里的 sort 复位菜单顺序。

    叶子节点按 path 定位，分组节点（path 为空）按「父级 + 名称」定位，
    否则分组会保留历史 sort，导致一级菜单顺序漂移。
    """
    for node in nodes:
        path = (node.get("path") or "").strip()
        siblings = Menu.objects.filter(parent=parent)
        target = (siblings.filter(path=path).first() if path else siblings.filter(name=node["name"]).first())
        if target is None:
            continue
        Menu.objects.filter(pk=target.pk).update(sort=node.get("sort", 0))
        _apply_config_sorts(node.get("children") or [], target)


def _renumber_all_sorts() -> None:
    """把每个父级下的兄弟菜单重排为 1..N，保证「同级连续、唯一、有序」。"""
    parent_ids = set(Menu.objects.values_list("parent_id", flat=True))
    for parent_id in parent_ids:
        siblings = list(Menu.objects.filter(parent_id=parent_id).order_by("sort", "created_at"))
        for index, menu in enumerate(siblings, start=1):
            if menu.sort != index:
                Menu.objects.filter(pk=menu.pk).update(sort=index)
