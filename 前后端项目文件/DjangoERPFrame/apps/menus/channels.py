"""侧边栏与顶栏的「双通道（channel）」模型。

产品上只有两套互相独立的东西，一一配对：

    系统侧边栏（menu_type=system）──只能绑定──▶ 系统顶栏（TopBar.is_system=True）
    自定义侧边栏（menu_type=custom）─只能绑定─▶ 自定义顶栏（TopBar.is_system=False）

以前这套对应关系只是「约定」：`Menu.topbar` 可以指向任意顶栏，前端只知道一个扁平的
`topbars` 字典，靠 `topbarId` 去撞。结果是任何一条跨通道绑定都会让「选中系统菜单却渲染
自定义顶栏」这种错配悄悄成立，而且没人能一眼看出哪条链属于哪套。

现在把「通道」显式化，全后端只走这两个函数：

* ``of_menu(menu)`` / ``of_topbar(bar)``：判定某个菜单/顶栏属于哪条链；
* ``ensure_binding(menu_type, bar)``：写入时的唯一校验口，跨通道一律 400。

将来要加第三套（比如「业务侧边栏 + 业务顶栏」），只需在 ``CHANNELS`` 里加一个
``Channel``，并把 ``of_topbar`` 从 `is_system` 判断换成真正的 ``TopBar.scope`` 字段——
所有调用方都通过本模块取通道，业务代码不用改。
"""
from __future__ import annotations

from dataclasses import dataclass

from apps.common.exceptions import BadRequest
from apps.menus.models import (
    MENU_TYPE_CUSTOM,
    MENU_TYPE_SYSTEM,
    Menu,
    TopBar,
)


@dataclass(frozen=True)
class Channel:
    """一条「侧边栏 ↔ 顶栏」通道。``key`` 与菜单的 ``menu_type`` 取同一个值。"""

    key: str
    label: str
    menu_type: str
    is_system_topbar: bool

    @property
    def menu_label(self) -> str:
        return "系统侧边栏" if self.is_system_topbar else "自定义侧边栏"

    @property
    def topbar_label(self) -> str:
        return "系统顶栏" if self.is_system_topbar else "自定义顶栏"

    def to_payload(self) -> dict:
        """给前端的通道元信息（前端按 key 建桶，按 label 展示文案）。"""
        return {
            "key": self.key,
            "label": self.label,
            "menuType": self.menu_type,
            "menuLabel": self.menu_label,
            "topbarLabel": self.topbar_label,
        }


SYSTEM = Channel(
    key=MENU_TYPE_SYSTEM,
    label="系统",
    menu_type=MENU_TYPE_SYSTEM,
    is_system_topbar=True,
)
CUSTOM = Channel(
    key=MENU_TYPE_CUSTOM,
    label="自定义",
    menu_type=MENU_TYPE_CUSTOM,
    is_system_topbar=False,
)

CHANNELS: tuple[Channel, ...] = (SYSTEM, CUSTOM)
_BY_KEY: dict[str, Channel] = {channel.key: channel for channel in CHANNELS}
_BY_MENU_TYPE: dict[str, Channel] = {channel.menu_type: channel for channel in CHANNELS}


def get(key: str) -> Channel | None:
    return _BY_KEY.get((key or "").strip())


def of_menu_type(menu_type: str) -> Channel:
    """未知类型按自定义处理：菜单表里只会有 system / custom 两个取值。"""
    return _BY_MENU_TYPE.get((menu_type or "").strip(), CUSTOM)


def of_menu(menu: Menu) -> Channel:
    return of_menu_type(menu.menu_type)


def of_topbar(topbar: TopBar) -> Channel:
    """顶栏的通道由 ``is_system`` 推导（历史字段，暂不新增列）。"""
    return SYSTEM if topbar.is_system else CUSTOM


def topbars_of(channel: Channel):
    """某条通道下的顶栏 queryset（查询层就隔离，跨通道的数据不会混进来）。"""
    return TopBar.objects.filter(is_system=channel.is_system_topbar)


def ensure_binding(menu_type: str, topbar: TopBar) -> None:
    """写入时的唯一校验口：菜单只能绑定同一通道的顶栏。"""
    channel = of_menu_type(menu_type)
    bar_channel = of_topbar(topbar)
    if channel.key != bar_channel.key:
        raise BadRequest(
            f"{channel.menu_label}只能绑定{channel.topbar_label}，"
            f"「{topbar.name}」属于{bar_channel.topbar_label}"
        )
