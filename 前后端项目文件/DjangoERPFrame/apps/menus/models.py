"""菜单与顶栏模型。

三层结构:

``Menu``（侧边栏，最多 3 级）
  ├─ topbar_enabled + topbar → 该菜单激活时顶栏显示哪一组导航
  └─ menu_type: system（内置，只读）/ custom（用户可增删改）

``TopBar``（顶栏）
  └─ items（顶栏里的横向导航项）→ 点击后按 path 打开标签页

为什么要「菜单绑定顶栏」而不是全局一个顶栏？业务上不同模块的横向导航完全不同
（报表模块是「日报/周报/月报」，设置模块是「用户/角色/字典」），
把顶栏挂到菜单上，切换菜单时顶栏自动跟着换，是这类后台最省心的组织方式。
"""
from __future__ import annotations

from django.db import models

from apps.common.models import BaseModel

MENU_TYPE_SYSTEM = "system"
MENU_TYPE_CUSTOM = "custom"
MENU_TYPE_CHOICES = (
    (MENU_TYPE_SYSTEM, "系统侧边栏"),
    (MENU_TYPE_CUSTOM, "自定义侧边栏"),
)

MAX_MENU_LEVEL = 3


MAX_TOPBAR_LEVEL = 3


def build_item_tree(items) -> list[dict]:
    """把扁平的导航项组装成 1~3 级的嵌套结构（供接口输出）。"""
    rows = sorted(items, key=lambda item: (item.level, item.sort, item.created_at))
    nodes = {item.id: {**item.to_payload()} for item in rows}
    roots: list[dict] = []
    for item in rows:
        node = nodes[item.id]
        parent = nodes.get(item.parent_id) if item.parent_id else None
        if parent is not None:
            parent["children"].append(node)
        else:
            roots.append(node)
    return roots


class RoleMenu(BaseModel):
    """角色 × 侧边栏菜单项：**一个角色可以关联多个菜单项**（1:n）。

    用途：普通用户的侧边栏可见范围。管理员及以上不受它约束（见 ``role_menu.scope_for``）。

    设计要点：

    * **只存绑定关系**，不复制菜单/角色字段——菜单改名、改路径后自动跟随；
    * 两侧都是外键，``on_delete=CASCADE``：
      - 角色被删 → 绑定一起删（不会留孤儿）；
      - 菜单项被删 → 绑定一起删（删菜单后不会残留指向空 id 的记录）；
    * **防重复绑定**：``UniqueConstraint(role, menu)``（库上约束名 ``UQ_ROLE_MENU``），
      同一角色对同一菜单项只可能有一条记录，重复提交由数据库兜底（接口层是整体替换）；
    * 只记录**可跳转的叶子菜单**（有 path 且无子项），分组节点不入库——
      分组是靠祖先补全算出来的，单独存会让「勾了父级却没有子项」变成空目录；
    * 未配置（0 条）的含义是「不限制」，不是「什么都看不到」，避免新建角色把用户锁死。
    """

    role = models.ForeignKey(
        "accounts.Role",
        verbose_name="角色",
        on_delete=models.CASCADE,
        related_name="menu_bindings",
        db_column="ROLE_ID",
    )
    menu = models.ForeignKey(
        "Menu",  # 同 app，用字符串引用：Menu 定义在本类之后，直接写类名会 NameError
        verbose_name="侧边栏菜单项",
        on_delete=models.CASCADE,
        related_name="role_bindings",
        db_column="MENU_ID",
    )

    class Meta:
        db_table = "T_ROLE_MENU"
        verbose_name = "角色菜单权限"
        verbose_name_plural = "角色菜单权限"
        ordering = ["role_id", "menu_id"]
        constraints = [
            # 防重复绑定：同一角色 × 同一菜单项只允许一条记录（库上约束名 UQ_ROLE_MENU）
            models.UniqueConstraint(fields=["role", "menu"], name="UQ_ROLE_MENU"),
        ]
        # 不额外声明索引：两个外键 Django 已各建一个，反查「哪些角色能看到这个菜单」直接用 MENU_ID 索引
        managed = False

    def __str__(self) -> str:
        return f"{self.role_id}→{self.menu_id}"


class RoleTopbarItem(BaseModel):
    """角色 × 顶栏导航项：控制普通用户在某个模块里能看到哪些顶栏项（1:n）。

    与 ``RoleMenu`` 同一套口径：**0 条记录 = 不限制**（存量角色行为不变），
    有记录 = 只放行这些路径。

    为什么用 ``path`` 而不是导航项 id：自定义导航项在「整组保存」时会被重建
    （id 每次变化），用 id 会让已经配好的可见范围在编辑顶栏后全部失效；
    path 是页面身份，跨重建、跨组都稳定。

    ``path`` 存**纯路径，不含 `?` 查询串**（``/files/hr``）：
    每个文件域都是独立路径（``/files/personal``、``/files/hr``…），路径本身就是
    唯一身份，可以分别配置「哪一项可见」，不需要再靠查询串区分。
    
    """

    role = models.ForeignKey(
        "accounts.Role",
        verbose_name="角色",
        on_delete=models.CASCADE,
        related_name="topbar_scope_bindings",
        db_column="ROLE_ID",
    )
    topbar = models.ForeignKey(
        "TopBar",
        verbose_name="顶栏组",
        on_delete=models.CASCADE,
        related_name="role_scope_bindings",
        db_column="TOPBAR_ID",
    )
    path = models.CharField("导航项路径", max_length=255, db_column="ITEM_PATH")

    class Meta:
        db_table = "T_ROLE_TOPBAR_ITEM"
        verbose_name = "角色顶栏项权限"
        verbose_name_plural = "角色顶栏项权限"
        ordering = ["role_id", "topbar_id", "path"]
        constraints = [
            models.UniqueConstraint(
                fields=["role", "topbar", "path"], name="UQ_ROLE_TOPBAR_ITEM"
            ),
        ]
        managed = False

    def __str__(self) -> str:
        return f"{self.role_id}->{self.topbar_id}:{self.path}"


# 操作权限的作用域类型：menu = 侧边栏菜单项（按菜单 id），page = 顶栏菜单项（按页面路径）
SCOPE_TYPE_MENU = "menu"
SCOPE_TYPE_PAGE = "page"
SCOPE_TYPE_CHOICES = (
    (SCOPE_TYPE_MENU, "侧边栏菜单项"),
    (SCOPE_TYPE_PAGE, "顶栏菜单项"),
)


class RoleActionScope(BaseModel):
    """角色 × 资源（侧边栏菜单项 / 顶栏菜单项）的「增 / 删 / 改」权限。

    ``Role.actions`` 是**全局默认**（也是没有细分记录时的回落值）；
    本表是「按菜单项细分」的覆盖层：

    * ``scope_type='menu'``：``scope_key`` 是菜单 id（侧边栏项，稳定不重建）；
    * ``scope_type='page'``：``scope_key`` 是页面路径（顶栏项；导航项整组保存会重建 id，
      用路径才不会在编辑顶栏后失效）。路径按「去掉查询串」存，与 ``RoleTopbarItem`` 同口径，
      因此同一路径的两张页面共用一份权限；
    * ``actions`` 为该资源上的动作集合，**空串 = 显式禁止**（与「没有记录 = 继承全局」区分）。

    解析顺序见 ``apps.menus.role_menu.action_list_for``：页面级 → 菜单级 → ``Role.actions``。
    """

    role = models.ForeignKey(
        "accounts.Role",
        verbose_name="角色",
        on_delete=models.CASCADE,
        related_name="action_scope_bindings",
        db_column="ROLE_ID",
    )
    scope_type = models.CharField(
        "作用域类型",
        max_length=16,
        choices=SCOPE_TYPE_CHOICES,
        default=SCOPE_TYPE_MENU,
        db_column="SCOPE_TYPE",
    )
    scope_key = models.CharField("作用域标识", max_length=255, db_column="SCOPE_KEY")
    actions = models.CharField(
        "操作权限位", max_length=64, blank=True, default="", db_column="ACTIONS"
    )

    class Meta:
        db_table = "T_ROLE_ACTION_SCOPE"
        verbose_name = "角色操作权限作用域"
        verbose_name_plural = "角色操作权限作用域"
        ordering = ["role_id", "scope_type", "scope_key"]
        constraints = [
            models.UniqueConstraint(
                fields=["role", "scope_type", "scope_key"], name="UQ_ROLE_ACTION_SCOPE"
            ),
        ]
        managed = False

    def __str__(self) -> str:
        return f"{self.role_id}:{self.scope_type}/{self.scope_key}={self.actions or '-'}"


class TopBar(BaseModel):
    """顶栏组：一组横向导航（最多三级），对侧边栏菜单项是 **1:n**。

    **绑定关系只有一份事实来源**：``Menu.topbar``（哪个菜单绑了哪个顶栏组）
    + ``Menu.topbar_enabled``（该菜单是否展示顶栏）。顶栏组侧不再存 ``menu_id`` ——
    历史上那一列和 ``Menu.topbar`` 双写，两个入口（菜单弹窗 / 顶栏组弹窗）
    各自改一边，必然出现「一边改了另一边没改」的覆盖问题。

    因此：
    * 一个菜单项最多绑一个顶栏组（``Menu.topbar`` 是单值外键）；
    * 一个顶栏组可以被多个菜单项关联（反查 ``bound_menus``）；
    * 一个顶栏组内可以有多条导航项（``items``，最多三级）。
    """

    name = models.CharField("顶栏组名称", max_length=32)
    code = models.CharField("顶栏组编码", max_length=64, unique=True)
    # 企业隔离：自定义顶栏组必填；系统顶栏组恒为空（全局，随系统菜单一起下发）
    enterprise_id = models.CharField("所属企业", max_length=64, blank=True, default="", db_index=True)
    description = models.CharField("描述", max_length=255, blank=True, default="")
    is_system = models.BooleanField("系统内置", default=False)
    sort = models.IntegerField("排序", default=0)

    class Meta:
        db_table = "T_MENU_TOPBAR"
        verbose_name = "顶栏组"
        verbose_name_plural = "顶栏组"
        ordering = ["sort", "created_at"]
        managed = False

    def __str__(self) -> str:
        return f"{self.name}({self.code})"

    @property
    def bound_menus(self) -> list:
        """关联到本顶栏组的侧边栏菜单项（1:n，按层级 + 排序返回）。

        以 ``Menu.topbar`` 为唯一依据：只要菜单绑了这组就算「关联」，
        是否真正展示再由 ``Menu.topbar_enabled`` 决定（前端会标注未启用的）。
        """
        return list(self.menus.select_related("parent").order_by("level", "sort"))

    def visible_items(self, enterprise_id: str | None = None) -> list["TopBarItem"]:
        """本企业能看到的导航项：系统内置项 + 归属本企业的自定义项。

        ``enterprise_id=None`` 表示不做企业裁剪（内部/系统级调用，如 seed、体检命令）。
        系统组里寄居着各企业的自定义项，因此**裁剪必须发生在项上**，
        不能只看 ``TopBar.enterprise_id``。
        """
        items = list(self.items.all())
        if enterprise_id is None:
            return items
        owner = (enterprise_id or "").strip()
        return [item for item in items if item.is_system or (item.enterprise_id or "") == owner]

    def to_payload(self, with_items: bool = False, enterprise_id: str | None = None) -> dict:
        menus = self.bound_menus
        data = {
            "id": self.id,
            "name": self.name,
            "code": self.code,
            # 可空列可能是 None，统一兜成空串给前端
            "description": self.description or "",
            "isSystem": self.is_system,
            "enterpriseId": self.enterprise_id or "",
            # 通道标识：前端按它把顶栏组分到 system / custom 两个桶（见 channels.py）
            "scope": MENU_TYPE_SYSTEM if self.is_system else MENU_TYPE_CUSTOM,
            "sort": self.sort,
            # 关联菜单项：多值（1:n）。enabled=False 的菜单仍然算关联，只是不展示顶栏
            "menuIds": [menu.id for menu in menus],
            "menuNames": [menu.name for menu in menus],
            "menuCount": len(menus),
            "itemCount": len(self.visible_items(enterprise_id)),
        }
        if with_items:
            data["items"] = build_item_tree(self.visible_items(enterprise_id))
        return data


class TopBarItem(BaseModel):
    topbar = models.ForeignKey(TopBar, verbose_name="所属顶栏组", related_name="items", on_delete=models.CASCADE)
    # 顶栏导航项最多三级：一级横向排列，二级/三级为悬浮下拉
    parent = models.ForeignKey(
        "self", verbose_name="上级导航项", related_name="children",
        null=True, blank=True, on_delete=models.CASCADE,
    )
    level = models.PositiveSmallIntegerField("层级", default=1)
    title = models.CharField("标题", max_length=32)
    # 有子项的导航项自身可以不跳转（纯分组），所以允许为空
    path = models.CharField("跳转路径", max_length=255, blank=True, default="")
    icon = models.CharField("图标", max_length=64, blank=True, default="")
    # 视图标识（viewRegistry key）：该导航项指向页面的渲染视图。
    # 空 = 继承目标菜单自己的 component（再没有就是占位页）；
    # 非空 = 覆盖菜单视图，**不受「系统菜单只读」限制**（存在导航项上，不改菜单记录）。
    component = models.CharField(
        "视图标识", max_length=64, blank=True, default="", db_column="VIEW_COMPONENT",
    )
    sort = models.IntegerField("排序", default=0)
    # 是否系统内置导航项：系统顶栏组里由 seed 写入的项为 True（标题/路径/icon/父级不可改），
    # 用户在该组下新增的一级项或子项为 False（可自由编辑）。列表按它显示「系统 / 自定义」。
    is_system = models.BooleanField("系统内置", default=False, db_column="IS_SYSTEM")
    # 导航项级企业归属：**只对非系统内置项有意义**，系统内置项恒为空串（全局可见）。
    #
    # 为什么组上已有 enterprise_id 还要这一列：系统顶栏组（如 files-nav）是全局的，
    # 但允许各企业在组内追加自己的自定义项（`_assert_system_items_intact` 的「受保护合并」）。
    # 这些项寄居在全局组里，如果只看父组归属，A 企业加的项会出现在 B 企业的顶栏上。
    # 因此展示条件统一为：`is_system = 1 OR enterprise_id = 当前企业`。
    #
    # 不变式（写入侧保证，见 services._owner_of_items）：
    #   * is_system=True               → enterprise_id = ''
    #   * 父组是企业组（enterprise_id≠''）→ enterprise_id = 父组的 enterprise_id
    #   * 父组是系统组（enterprise_id=''）→ enterprise_id = 操作人当前企业
    enterprise_id = models.CharField(
        "所属企业", max_length=64, blank=True, default="", db_index=True, db_column="ENTERPRISE_ID",
    )
    # 导航项级「关联菜单」列已删除：绑定关系由 Menu.topbar（菜单 → 顶栏组）表达，
    # 顶栏项不再持有菜单外键。

    class Meta:
        db_table = "T_MENU_TOPBAR_ITEM"
        verbose_name = "顶栏导航项"
        verbose_name_plural = "顶栏导航项"
        ordering = ["sort", "created_at"]
        indexes = [
            models.Index(fields=["topbar", "parent", "sort"], name="IDX_TBI_TOPBAR_PARENT"),
        ]
        managed = False

    def __str__(self) -> str:
        return f"{self.topbar_id}:{self.title}"

    def to_payload(self) -> dict:
        return {
            "id": self.id,
            "topbarId": self.topbar_id,
            "parentId": self.parent_id or "",
            "level": self.level,
            "title": self.title,
            "path": self.path or "",
            "icon": self.icon or "",
            "component": self.component or "",
            "sort": self.sort,
            # 系统内置项只读（不能在界面改标题/路径/删除），但可以往下加自定义子项
            "isSystem": self.is_system,
            # 归属企业（空串 = 系统内置 / 全局项）。前端据此做兜底过滤，
            # 真正的裁剪在后端组装时完成（selectors.collect_channels）
            "enterpriseId": self.enterprise_id or "",
            "children": [],
        }


class Menu(BaseModel):
    name = models.CharField("菜单名称", max_length=32)
    icon = models.CharField("图标", max_length=64, blank=True, default="")
    path = models.CharField("路由路径", max_length=255, blank=True, default="", db_index=True)
    component = models.CharField("前端视图标识", max_length=64, blank=True, default="")
    menu_type = models.CharField("菜单类型", max_length=16, choices=MENU_TYPE_CHOICES,
                                 default=MENU_TYPE_CUSTOM, db_index=True)
    # 企业隔离：自定义菜单必填（写创建人的企业编号），系统菜单恒为空（全局）。
    # 存企业编号而不是外键，和 User.enterprise_id 保持一致，避免企业没建档时被外键卡住。
    enterprise_id = models.CharField("所属企业", max_length=64, blank=True, default="", db_index=True)
    parent = models.ForeignKey(
        "self", verbose_name="上级菜单", related_name="children",
        null=True, blank=True, on_delete=models.CASCADE,
    )
    level = models.PositiveSmallIntegerField("层级", default=1)
    sort = models.IntegerField("排序", default=0)

    topbar_enabled = models.BooleanField("启用顶栏", default=False)
    topbar = models.ForeignKey(
        TopBar, verbose_name="绑定顶栏", related_name="menus",
        null=True, blank=True, on_delete=models.SET_NULL,
    )

    external = models.BooleanField("外部链接", default=False)
    visible = models.BooleanField("显示", default=True)
    enabled = models.BooleanField("启用", default=True)
    description = models.CharField("备注", max_length=255, blank=True, default="")

    class Meta:
        db_table = "T_MENU_ITEM"
        verbose_name = "菜单"
        verbose_name_plural = "菜单"
        ordering = ["sort", "created_at"]
        indexes = [
            models.Index(fields=["menu_type", "enabled"], name="IDX_MENU_TYPE_ENABLED"),
            models.Index(fields=["parent", "sort"], name="IDX_MENU_PARENT_SORT"),
        ]
        managed = False

    def __str__(self) -> str:
        return f"{self.name}({self.path or '分组'})"

    @property
    def is_system(self) -> bool:
        return self.menu_type == MENU_TYPE_SYSTEM

    @property
    def type_label(self) -> str:
        return "系统菜单" if self.is_system else "自定义菜单"

    def to_payload(self, topbar_id: str | None = None) -> dict:
        """``topbar_id`` 是「本菜单实际生效的顶栏组」。

        不传（``None``）表示单条读取（详情/保存回显），直接用自己绑定的那个；
        selectors 会显式传值（可能是空串，表示「没有可展示的顶栏」）。
        """
        return {
            "id": self.id,
            "name": self.name,
            "icon": self.icon or "",
            "path": self.path or "",
            "component": self.component or "",
            "menuType": self.menu_type,
            # 通道标识（与 menu_type 同值）：前端拿它决定去哪个顶栏桶里找
            "scope": self.menu_type,
            "typeLabel": self.type_label,
            "parentId": self.parent_id or "",
            "level": self.level,
            "sort": self.sort,
            "topbarEnabled": self.topbar_enabled,
            # topbarId = 实际生效的顶栏组（selectors 判过「启用 + 通道一致」）；
            # boundTopbarId = 绑定关系本身，关闭启用后仍然有值，供管理端回显「已关闭（X）」
            "topbarId": (topbar_id or "") if topbar_id is not None else (
                self.topbar_id or "" if self.topbar_enabled else ""
            ),
            "boundTopbarId": self.topbar_id or "",
            "external": self.external,
            "visible": self.visible,
            "enabled": self.enabled,
            "description": self.description or "",
            "enterpriseId": self.enterprise_id or "",
            "readonly": self.is_system,
            "createdAt": self.created_at.strftime("%Y-%m-%d %H:%M:%S") if self.created_at else "",
            "updatedAt": self.updated_at.strftime("%Y-%m-%d %H:%M:%S") if self.updated_at else "",
        }
