"""「操作权限」（增 / 删 / 改 / 审核 / 反审核）的统一判定与校验。

口径只有一套，前端禁用按钮与后端拦截接口都照它来，避免「界面灰着、接口能写」：

* **管理员 / 超级管理员**：默认拥有全部权限（``User.can_manage`` 为真），完全不看操作权限位；
  操作权限位共五项：增 / 删 / 改 / 审核 / 反审核（后两项用于部门、员工的单据审核流转）；
* **固定可见页（首页 / 个人中心）**：任何账号都拥有全部权限，不看角色配置
  （这两个页面不参与「配置操作权限」，见 ``role_menu.ACTION_EXEMPT_PATHS``）；
* **普通用户**：严格看所绑自定义角色的 ``actions``；
  没绑角色、操作权限位为空 → 什么都不许做（fail-closed，宁可拦错也不放过）。

用法::

    from apps.accounts import permissions

    permissions.require(request.user, permissions.ACTION_ADD)   # 无权限 → 403
    if permissions.can(request.user, permissions.ACTION_DELETE): ...

注意：这里只管「**管理类**写操作」。读权限仍由各页面自己判断（菜单可见 / 角色授权），
两者是正交的：能看 ≠ 能改。
"""
from __future__ import annotations

from apps.accounts.models import (
    ACTION_ADD,
    ACTION_AUDIT,
    ACTION_DELETE,
    ACTION_EDIT,
    ACTION_UNAUDIT,
    ALL_ACTIONS,
)
from apps.common.exceptions import Forbidden

# 提示语用的中文动作名（与角色表单里的「增 / 删 / 改 / 审核 / 反审核」一一对应）
ACTION_LABELS = {
    ACTION_ADD: "新增",
    ACTION_DELETE: "删除",
    ACTION_EDIT: "编辑",
    ACTION_AUDIT: "审核",
    ACTION_UNAUDIT: "反审核",
}


def _effective_actions(user) -> set[str]:
    """当前用户在当前页面上的动作集合。

    * 管理员 / 超管：全集；
    * 固定可见页（首页 / 个人中心）：全集（不参与配置，也不校验）；
    * 普通用户：``role_menu.action_list_for``（页面级 → 菜单级 → 角色全局默认）；
      没有绑角色 → 空集（fail-closed）。

    页面路径来自请求头 ``X-Page-Path``（前端拦截器自动带上，见 ``apps/common/middleware.py``）。
    脚本 / 三方调用不带这个头时退化为 ``Role.actions``，与改造前完全一致。
    """
    if bool(getattr(user, "can_manage", False)):
        return set(ALL_ACTIONS)
    # 局部导入：permissions 被大量视图模块导入，放模块级会拖慢启动并可能形成环
    from apps.menus import role_menu

    page_path = getattr(user, "page_path", "") or ""
    # 固定可见页（首页 / 个人中心）恒放行：谁都不能把它们锁成只读
    if role_menu.is_action_exempt_path(page_path):
        return set(ALL_ACTIONS)
    role = getattr(user, "custom_role", None)
    if role is None:
        return set()
    return role_menu.action_list_for(role, page_path)


def can(user, action: str) -> bool:
    """当前用户能否做某个动作。管理员恒真；普通用户按「当前页面的」权限位。"""
    return action in _effective_actions(user)


def actions_of(user) -> set[str]:
    """当前用户实际拥有的权限位集合（管理员返回全集，供调试/接口回显用）。"""
    return _effective_actions(user)


def require(user, action: str) -> None:
    """没有该动作权限就抛 403，提示里写清楚缺哪一项。"""
    if can(user, action):
        return
    label = ACTION_LABELS.get(action, action)
    raise Forbidden(f"当前角色没有「{label}」权限，请联系管理员在「角色管理」里开启")


__all__ = [
    "ACTION_ADD",
    "ACTION_AUDIT",
    "ACTION_DELETE",
    "ACTION_EDIT",
    "ACTION_UNAUDIT",
    "ACTION_LABELS",
    "actions_of",
    "can",
    "require",
]
