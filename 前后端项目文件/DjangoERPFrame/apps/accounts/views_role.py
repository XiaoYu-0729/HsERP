"""角色管理接口。

**权限项与角色共用一张表**（``T_ACCOUNT_ROLE``，``kind`` 区分），本模块只做「角色」的增删改查：

* ``kind='permission'``：超级管理员 / 管理员 / 普通用户 —— 数据迁移内置，接口层拒绝改删；
  用户管理页的「权限」下拉读的就是它们（``?kind=permission``）。
* ``kind='role'``：业务自定义角色 —— 本模块可增删改；用户管理页的「角色」下拉读它们。

权限要求：读取需要 ``can_manage``（进得了系统管理），写操作同样要求 ``can_manage``。
角色不参与鉴权，所以放开给管理员维护是安全的；真正决定「能不能进系统管理」的
永远是用户的「权限」字段（``User.role``），这里改不到。

**企业隔离**：角色是企业级配置。列表只下发「当前企业的角色 + 全局权限项」；
新增自动落到当前企业；改名 / 删除 / 改可见菜单项都要校验 ``role.enterprise_id``，
别家企业的角色一律 403（错误信息里带上当前企业编号，便于排查）。
"""
from __future__ import annotations

import re
import uuid

from django.db import IntegrityError
from django.db.models import Count, Q

from apps.accounts import permissions, services
from apps.accounts.models import DEFAULT_ACTIONS, ROLE_KIND_PERMISSION, ROLE_KIND_ROLE, Role
from apps.common.api import ApiView, body
from apps.common.exceptions import BadRequest, Forbidden
from apps.common.responses import ok
from apps.menus import role_menu

# 角色编码：3-40 位小写字母 / 数字 / 下划线。
# **不要求以字母开头**——业务上允许纯数字（如工号式编码 "0001"），
# 只要长度与字符集合法、且在企业内唯一即可（唯一性由库上 UQ_ROLE_ENT_CODE 兜底）。
CODE_RE = re.compile(r"^[a-z0-9_]{3,40}$")
CODE_RULE_TEXT = "3-40 位小写字母/数字/下划线"


def _require_manage(request):
    """读接口：能进「系统管理」才看得到角色列表。"""
    if not request.user.can_manage:
        raise Forbidden("没有角色管理权限")


def _require_write(request, action: str):
    """写接口：只有能进系统管理的 superuser/admin；普通用户即使有动作位也 403。"""
    _require_manage(request)
    permissions.require(request.user, action)


def _enterprise_of(request) -> str:
    """当前账号所属企业：角色是企业级配置，所有读写都按它过滤/校验。"""
    return (request.user.enterprise_id or "").strip()


def _get_role(role_id: str) -> Role:
    try:
        return Role.objects.get(pk=role_id)
    except Role.DoesNotExist as exc:
        raise BadRequest("角色不存在") from exc


def _assert_editable(role: Role) -> None:
    if role.kind == ROLE_KIND_PERMISSION or role.builtin:
        raise BadRequest("内置权限项不允许修改或删除")


def _assert_owned(role: Role, request) -> None:
    """企业归属校验：别家企业的角色一律拒绝，避免跨企业改名/删除/清空绑定。"""
    scope = _enterprise_of(request)
    if not scope or (role.enterprise_id or "") != scope:
        raise Forbidden(f"该角色不属于当前企业（{scope or '未绑定企业'}），已拒绝操作")


def _assert_name_available(name: str, enterprise_id: str, exclude_id: str = "") -> None:
    queryset = Role.objects.filter(kind=ROLE_KIND_ROLE, enterprise_id=enterprise_id, name=name)
    if exclude_id:
        queryset = queryset.exclude(pk=exclude_id)
    if queryset.exists():
        raise BadRequest(f"角色「{name}」已存在")


class RoleListView(ApiView):
    """GET 列表（?kind=role|permission 过滤）、POST 新增自定义角色。"""

    def get(self, request):
        _require_manage(request)
        kind = (request.GET.get("kind") or "").strip()
        scope = _enterprise_of(request)
        queryset = Role.objects.all()
        # 数据范围：权限项（全局内置）+ 当前企业的角色；别家企业的角色不下发
        if scope:
            queryset = queryset.filter(Q(kind=ROLE_KIND_PERMISSION) | Q(enterprise_id=scope))
        else:
            queryset = queryset.filter(kind=ROLE_KIND_PERMISSION)
        if kind in (ROLE_KIND_ROLE, ROLE_KIND_PERMISSION):
            queryset = queryset.filter(kind=kind)
        rows = queryset.annotate(user_count=Count("users")).order_by("kind", "sort", "created_at")

        role_rows = list(rows)
        # 一次性取回所有角色的绑定，避免逐个角色查库
        bindings = role_menu.menu_ids_map([r.id for r in role_rows if r.kind == ROLE_KIND_ROLE])
        topbar_bindings = role_menu.topbar_items_map(
            [r.id for r in role_rows if r.kind == ROLE_KIND_ROLE]
        )
        action_bindings = role_menu.action_scope_map(
            [r.id for r in role_rows if r.kind == ROLE_KIND_ROLE]
        )

        payload = []
        for role in role_rows:
            item = role.to_payload()
            item["userCount"] = role.user_count
            # 「可见菜单项」回显：编辑弹窗直接用它勾选
            item["menuIds"] = bindings.get(role.id, [])
            item["menuCount"] = len(item["menuIds"])
            # 「顶栏项可见范围」回显：[{topbarId, path}]
            item["topbarItems"] = topbar_bindings.get(role.id, [])
            # 「按菜单项细分的操作权限」回显：[{scopeType, scopeKey, actions}]
            item["actionScopes"] = action_bindings.get(role.id, [])
            payload.append(item)

        return ok({
            "list": payload,
            "total": len(payload),
            # 两个下拉的数据源都在这里，前端不必再拼一遍枚举
            "permissions": [r.to_payload() for r in role_rows if r.kind == ROLE_KIND_PERMISSION],
            # 「可见菜单项」候选：可跳转的叶子菜单（系统 + 本企业自定义），分组节点不在其中
            "menuOptions": role_menu.candidate_payload(request.user),
        })

    def post(self, request):
        _require_write(request, permissions.ACTION_ADD)
        scope = _enterprise_of(request)
        if not scope:
            raise BadRequest("当前账号未绑定企业，无法新增角色")
        name = services.normalize_str(body(request, "name"), "角色名称", max_length=32)
        description = services.normalize_str(
            body(request, "description", default=""), "说明", required=False, max_length=255
        )
        code = str(body(request, "code", default="") or "").strip().lower()
        if code:
            if not CODE_RE.match(code):
                raise BadRequest(f"角色编码需为 {CODE_RULE_TEXT}")
            if Role.objects.filter(enterprise_id=scope, code=code).exists():
                raise BadRequest(f"角色编码「{code}」在当前企业已被占用")
        else:
            code = f"role_{uuid.uuid4().hex[:8]}"

        _assert_name_available(name, scope)

        max_sort = (
            Role.objects.filter(kind=ROLE_KIND_ROLE, enterprise_id=scope)
            .order_by("-sort")
            .values_list("sort", flat=True)
            .first()
        )
        role = Role.objects.create(
            name=name,
            code=code,
            kind=ROLE_KIND_ROLE,
            # 新建角色自动归属当前企业：前端不需要也不允许指定企业
            enterprise_id=scope,
            sort=(max_sort or 0) + 1,
            description=description,
            builtin=False,
            # 角色权限（增 / 删 / 改）：允许为空（= 只读角色，什么都不许做）；
            # 只有「压根没传这个字段」才用默认三项，显式空数组不会被补成默认值
            actions=(
                services.normalize_actions(request.json.get("actions"))
                if "actions" in request.json
                else DEFAULT_ACTIONS
            ),
        )
        # 新建流程也能直接配「可见菜单项」。
        # menuScope: all=不限制（默认）/ custom=按所选菜单过滤；不传 scope 时按「有选择 → custom」推断
        if "menuIds" in request.json or "menuScope" in request.json:
            role_menu.set_role_menus(
                role,
                request.json.get("menuIds") or [],
                request.user,
                request.json.get("menuScope"),
                request.json.get("topbarItems"),
                request.json.get("actionScopes"),
            )
        return ok(role.to_payload(), "角色已创建")


class RoleDetailView(ApiView):
    """PUT 修改 / DELETE 删除自定义角色。"""

    def put(self, request, role_id: str):
        _require_write(request, permissions.ACTION_EDIT)
        role = _get_role(role_id)
        _assert_editable(role)
        _assert_owned(role, request)

        if "name" in request.json:
            name = services.normalize_str(body(request, "name"), "角色名称", max_length=32)
            _assert_name_available(name, _enterprise_of(request), exclude_id=role.pk)
            role.name = name
        if "description" in request.json:
            role.description = services.normalize_str(
                body(request, "description"), "说明", required=False, max_length=255
            )
        # 角色权限（增 / 删 / 改）：只在显式传了 actions 时改；空数组 = 收回全部权限
        if "actions" in request.json:
            role.actions = services.normalize_actions(request.json.get("actions"))
        if "code" in request.json:
            code = str(request.json.get("code") or "").strip().lower()
            if not code:
                raise BadRequest("角色编码不能为空")
            if not CODE_RE.match(code):
                raise BadRequest(f"角色编码需为 {CODE_RULE_TEXT}")
            if code != role.code:
                # 编码是企业内唯一（库上 UQ_ROLE_ENT_CODE）。编码只用于标识：
                # 用户挂角色、菜单绑定都按主键 id 关联，所以改编码不会断任何关系
                if (
                    Role.objects.filter(enterprise_id=role.enterprise_id, code=code)
                    .exclude(pk=role.pk)
                    .exists()
                ):
                    raise BadRequest(f"角色编码「{code}」在当前企业已被占用")
                role.code = code
        try:
            role.save()
        except IntegrityError as exc:  # 并发提交同一编码时由唯一约束兜底
            raise BadRequest("角色编码已被占用，请换一个") from exc
        # 传了 menuIds 才动绑定：只改名称/说明时不会把已配的菜单清空；
        # 只传 menuScope（不传 menuIds）时仅切换档位，保留已选清单
        if "menuIds" in request.json:
            role_menu.set_role_menus(
                role,
                request.json.get("menuIds") or [],
                request.user,
                request.json.get("menuScope"),
                request.json.get("topbarItems"),
                request.json.get("actionScopes"),
            )
        elif "menuScope" in request.json:
            scope = role_menu.normalize_scope(request.json.get("menuScope"))
            if role.menu_scope != scope:
                role.menu_scope = scope
                role.save(update_fields=["menu_scope", "updated_at"])
        return ok(role.to_payload(), "角色已更新")

    def delete(self, request, role_id: str):
        _require_write(request, permissions.ACTION_DELETE)
        role = _get_role(role_id)
        _assert_editable(role)
        _assert_owned(role, request)

        in_use = role.users.count()
        if in_use:
            raise BadRequest(f"该角色下还有 {in_use} 个用户，请先调整这些用户的角色")
        role.delete()
        return ok(msg="角色已删除")
