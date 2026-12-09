"""菜单 / 顶栏接口。"""
from __future__ import annotations

from apps.accounts import permissions
from apps.common.api import ApiView
from apps.common.exceptions import Forbidden, NotFound
from apps.common.responses import ok
from apps.menus import selectors, services
from apps.menus.models import MENU_TYPE_CUSTOM, MENU_TYPE_SYSTEM, Menu


def _msg(base: str, menu) -> str:
    """把「父子联动导致的可见性跟随」与「顶栏组绑定转移」拼进提示语。

    否则管理员会以为开关没生效 / 顶栏组凭空换了主人。
    """
    notes = [getattr(menu, "visibility_note", ""), getattr(menu, "binding_note", "")]
    merged = "；".join(note for note in notes if note)
    return f"{base}；{merged}" if merged else base


def _assert_can_manage(user) -> None:
    """系统菜单只读，但「配置自定义菜单」这个动作本身需要管理员及以上。"""
    if not user.can_manage:
        raise Forbidden("没有菜单配置权限")


def _assert_action(user, action: str) -> None:
    """写接口按角色的「增 / 删 / 改」权限位拦（管理员全权）。"""
    permissions.require(user, action)


def _viewer_enterprise(request) -> str:
    """当前登录企业的编号（空串 = 未绑企业）。

    顶栏导航项的展示裁剪要用它：系统顶栏组里可能寄居各企业的自定义项，
    只有 ``is_system=True OR enterprise_id=本企业`` 的项才下发。
    """
    return (getattr(request.user, "enterprise_id", "") or "").strip()


def _get_menu(menu_id: str) -> Menu:
    try:
        return Menu.objects.get(pk=menu_id)
    except Menu.DoesNotExist as exc:
        raise NotFound("菜单不存在") from exc


class BootstrapView(ApiView):
    """登录后的首屏数据：用户 + 侧边栏 + 顶栏 + 默认路径。"""

    def get(self, request):
        return ok(selectors.bootstrap(request.user))


class MenuTreeView(ApiView):
    """菜单管理页的完整树（含停用、隐藏的节点）。"""

    def get(self, request):
        # admin_view：不过滤「非管理员是否可见」，管理员要能看到隐藏的菜单去改；
        # 但仍按企业隔离——只能看到自己企业的自定义菜单。
        tree = selectors.build_tree(include_disabled=True, viewer=request.user, admin_view=True)
        enterprise_id = (request.user.enterprise_id or "").strip()
        custom = Menu.objects.filter(menu_type=MENU_TYPE_CUSTOM, enterprise_id=enterprise_id)
        return ok({
            "tree": tree,
            "mini": selectors.tree_mini(viewer=request.user, admin_view=True),
            "total": len(selectors.flatten(tree)),
            "systemCount": Menu.objects.filter(menu_type=MENU_TYPE_SYSTEM).count(),
            "customCount": custom.count(),
        })


class MenuCollectionView(ApiView):
    def post(self, request):
        _assert_action(request.user, permissions.ACTION_ADD)
        menu = services.create_menu(request.json, request.user)
        return ok(menu.to_payload(), _msg("菜单创建成功", menu))


class MenuDetailView(ApiView):
    def get(self, request, menu_id: str):
        menu = _get_menu(menu_id)
        # 管理员只能看自己企业的菜单（系统菜单不受限）
        services._assert_same_enterprise(menu, request.user)
        return ok(menu.to_payload())

    def put(self, request, menu_id: str):
        _assert_action(request.user, permissions.ACTION_EDIT)
        menu = services.update_menu(_get_menu(menu_id), request.json, request.user)
        return ok(menu.to_payload(), _msg("菜单更新成功", menu))

    def delete(self, request, menu_id: str):
        _assert_action(request.user, permissions.ACTION_DELETE)
        count = services.delete_menu(_get_menu(menu_id), request.user)
        return ok({"deleted": count}, f"已删除 {count} 个菜单")


class TopBarCollectionView(ApiView):
    def get(self, request):
        # 本企业的自定义组 + 系统组；同 code 时企业组覆盖系统组（优先级收在 services 里）
        enterprise_id = (request.user.enterprise_id or "").strip()
        bars = services.visible_topbars(enterprise_id)
        return ok({"list": [bar.to_payload(with_items=True, enterprise_id=_viewer_enterprise(request)) for bar in bars]})

    def post(self, request):
        _assert_action(request.user, permissions.ACTION_ADD)
        bar = services.create_topbar(request.json, request.user)
        return ok(bar.to_payload(with_items=True, enterprise_id=_viewer_enterprise(request)), "顶栏组创建成功")


class TopBarDetailView(ApiView):
    def get(self, request, topbar_id: str):
        bar = services.get_topbar(topbar_id, viewer_enterprise=request.user.enterprise_id)
        return ok(bar.to_payload(with_items=True, enterprise_id=_viewer_enterprise(request)))

    def put(self, request, topbar_id: str):
        _assert_action(request.user, permissions.ACTION_EDIT)
        bar = services.update_topbar(
            services.get_topbar(topbar_id, viewer_enterprise=request.user.enterprise_id),
            request.json,
            request.user,
        )
        return ok(
            services.get_topbar(bar.id, viewer_enterprise=request.user.enterprise_id).to_payload(
                with_items=True, enterprise_id=_viewer_enterprise(request)
            ),
            "顶栏组更新成功",
        )

    def delete(self, request, topbar_id: str):
        _assert_action(request.user, permissions.ACTION_DELETE)
        services.delete_topbar(
            services.get_topbar(topbar_id, viewer_enterprise=request.user.enterprise_id),
            request.user,
        )
        return ok(msg="顶栏组已删除")


class TopBarItemsView(ApiView):
    """整组替换顶栏导航项（前端按数组顺序提交，后端按索引重排 sort）。"""

    def put(self, request, topbar_id: str):
        _assert_action(request.user, permissions.ACTION_EDIT)
        bar = services.replace_topbar_items(
            services.get_topbar(topbar_id, viewer_enterprise=request.user.enterprise_id),
            request.json.get("items") or [],
            actor=request.user,
        )
        return ok(
            services.get_topbar(bar.id, viewer_enterprise=request.user.enterprise_id).to_payload(
                with_items=True, enterprise_id=_viewer_enterprise(request)
            ),
            "顶栏组导航已保存",
        )
