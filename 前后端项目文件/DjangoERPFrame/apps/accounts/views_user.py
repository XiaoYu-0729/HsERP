"""用户管理接口。

权限分层：

* 管理员 / 超级用户：查看列表、新增用户、编辑本企业用户（权限 / 角色 / 在职状态）、重置他人密码；
* 超管可管理全部用户；管理员只能调整**本企业、非超管**账号的权限与启停状态；
* 普通用户：不能调用任何用户管理写接口（403）。

**列表一律按「当前账号所属企业」过滤**（超管也跟着当前企业走，切企业后看到的就是那家企业的人），
因此任何角色都拿不到跨企业数据。

术语：「权限」= 超级管理员/管理员/普通用户（决定能不能进系统管理）；
「角色」= 角色管理里自定义的岗位，可空，不参与鉴权。
「状态」= 正常 / 禁用（禁用即停用：不能登录，已有令牌也会立刻失效）。

这里也是**唯一的建号入口**（原公开注册接口已移除），避免匿名用户自助开号。
"""
from __future__ import annotations

from django.db.models import Q

from apps.accounts import services
from apps.accounts.models import (
    ROLE_CHOICES,
    ROLE_SUPER,
    WORK_STATUS_ACTIVE,
    WORK_STATUS_BLOCKED,
    WORK_STATUS_CHOICES,
    User,
)
from apps.common.api import ApiView, body
from apps.accounts import permissions
from apps.common.exceptions import BadRequest, Forbidden
from apps.common.responses import ok


class UserListView(ApiView):
    def get(self, request):
        if not request.user.can_manage:
            raise Forbidden("没有用户管理权限")

        keyword = (request.GET.get("keyword") or "").strip()
        # permission 是新叫法；role 保留为兼容别名（老前端/脚本仍在用）
        role = (request.GET.get("permission") or request.GET.get("role") or "").strip()
        page = max(1, int(request.GET.get("page") or 1))
        size = min(100, max(1, int(request.GET.get("pageSize") or 10)))

        queryset = User.objects.select_related("custom_role").all().order_by("-date_joined")

        # 数据范围：一律只看「当前账号所属企业」的人。
        #   管理员 / 普通用户 → 自己企业；
        #   超级管理员 → 当前正在使用的企业（在企业基本信息页切换后随之变化），
        #   因此任何角色都看不到跨企业数据。没绑企业就查不到人（宁缺勿越权）。
        scope_enterprise = (request.user.enterprise_id or "").strip()
        queryset = queryset.filter(enterprise_id=scope_enterprise) if scope_enterprise else queryset.none()

        if keyword:
            # 企业维度已经由上面的过滤锁定，关键字只匹配账号 / 昵称 / 手机
            queryset = queryset.filter(
                Q(username__icontains=keyword)
                | Q(nickname__icontains=keyword)
                | Q(phone__icontains=keyword)
            )
        if role:
            queryset = queryset.filter(role=role)

        total = queryset.count()
        rows = list(queryset[(page - 1) * size: page * size])
        # 批量补齐员工绑定回显（一次查完，不会因为绑定多出 N 次查询）
        payload = services.user_payloads(rows)
        for user, item in zip(rows, payload):
            # 列表直接告诉前端这一行能不能编辑，省得前端重复实现一遍企业隔离规则
            item["editable"] = services.can_edit_user(request.user, user)
        return ok({
            "list": payload,
            "total": total,
            "page": page,
            "pageSize": size,
            # 下拉数据源：权限项（保留 roles 键名以兼容既有前端与脚本）
            "roles": [{"value": value, "label": label} for value, label in ROLE_CHOICES],
            "permissions": [{"value": value, "label": label} for value, label in ROLE_CHOICES],
            # 在职状态下拉（在职 / 离职 / 休假）
            "workStatuses": [{"value": value, "label": label} for value, label in WORK_STATUS_CHOICES],
        })

    def post(self, request):
        """新增用户（原「注册」入口迁移到这里）。

        * 未登录 → 401（ApiView.login_required 默认拦断）
        * 普通用户 → 403
        * 管理员 → 创建成功，权限只能给「管理员 / 普通用户」，企业强制为自己所属企业
        * 超级用户 → 创建成功，企业同样取**当前绑定的企业**（切企业后再建号即落到新企业）
        * 两类角色都不接受前端传的 ``enterpriseId``：界面上已没有这个字段
        """
        # 待人的写操作同样按角色权限位拦：管理员全权，普通用户看「增/删/改」
        permissions.require(request.user, permissions.ACTION_ADD)
        services.assert_user_security_manager(request.user)
        user = services.register(request.json, actor=request.user)
        payload = services.user_payload(user)
        # 服务端生成的初始密码只在**本次创建响应**里回显一次（前端弹窗展示），不落库、不再次下发
        initial_password = getattr(user, "initial_password", "")
        if initial_password:
            payload["initialPassword"] = initial_password
        return ok(payload, "用户创建成功")


def _get_user(user_id: str) -> User:
    try:
        return User.objects.get(pk=user_id)
    except User.DoesNotExist as exc:
        raise BadRequest("用户不存在") from exc


class UserDetailView(ApiView):
    """编辑 / 删除单个用户。

    * ``PUT``：昵称、权限（超管全部 / 管理员限本企业 admin-user 两档）、角色、状态；账号与员工绑定创建后不可改；
    * ``DELETE``：**硬删除**，直接把 ``T_ACCOUNT_USER`` 里的记录删掉（见 services.delete_user）。

    删除要求「删」权限位，并复用 ``can_edit_user`` 的企业隔离规则：
    管理员删不了别家企业的人，也删不了超级管理员。
    """

    def put(self, request, user_id: str):
        permissions.require(request.user, permissions.ACTION_EDIT)
        services.assert_user_security_manager(request.user)
        target = _get_user(user_id)
        user = services.update_user(request.user, target, request.json)
        return ok(services.user_payload(user), "用户已更新")

    def delete(self, request, user_id: str):
        permissions.require(request.user, permissions.ACTION_DELETE)
        services.assert_user_security_manager(request.user)
        target = _get_user(user_id)
        services.delete_user(request.user, target)
        return ok(msg="用户已删除")


class UserRoleView(ApiView):
    """调整用户的**权限**（超级管理员 / 管理员 / 普通用户）。

    超管可调整全部用户；管理员只能调整本企业非超管账号，且只能在 admin/user 两档之间调整。
    URL 里的 ``role`` 是历史命名，语义上一直是「权限」，保留以免破坏调用方。
    """

    def put(self, request, user_id: str):
        role = str(body(request, "role", default="")) or str(body(request, "permission", default=""))
        role = role.strip()
        target = _get_user(user_id)
        services.assert_role_change(request.user, target, role)

        target.role = role
        # 超级用户同步 Django 的 is_superuser，便于使用 django-admin 兜底运维
        target.is_superuser = role == ROLE_SUPER
        target.is_staff = role in {ROLE_SUPER} or target.is_staff
        target.save(update_fields=["role", "is_superuser", "is_staff", "updated_at"])
        return ok(target.to_payload(), "权限已更新")


class UserCustomRoleView(ApiView):
    """调整用户的**角色**（角色管理里自定义的岗位）。

    与「权限」分开：角色不影响鉴权，所以管理员也可以调整；
    传空字符串表示清除角色（角色字段默认就是空）。
    """

    def put(self, request, user_id: str):
        permissions.require(request.user, permissions.ACTION_EDIT)
        services.assert_user_security_manager(request.user)

        target = _get_user(user_id)
        if not services.can_edit_user(request.user, target):
            raise Forbidden("没有编辑该用户的权限")
        role_id = body(request, "roleId", default="")
        target.custom_role = services.resolve_custom_role(role_id, (request.user.enterprise_id or '').strip())
        target.save(update_fields=["custom_role", "updated_at"])
        return ok(services.user_payload(target), "角色已更新")


class UserStatusView(ApiView):
    """启用 / 禁用账号（列表操作列的「禁用 / 启用」调它）。

    ``work_status`` 与 ``is_active`` 同步写，保证「状态列」与「能不能登录」永远一致。
    超管可操作全部用户；管理员只能操作本企业非超管账号。跨企业与超管账号一律 403。
    """

    def put(self, request, user_id: str):
        target = _get_user(user_id)
        is_active = body(request, "isActive", default=None)
        if is_active is None:
            raise BadRequest("缺少 isActive 参数")
        is_active = bool(is_active)
        services.assert_status_change(request.user, target, is_active)
        # 启用前兜底：绑定的员工必须仍「审核通过 + 在职」，防止绕过联动禁用
        if is_active and not target.is_active:
            services.assert_bound_employee_usable(target)

        target.is_active = is_active
        target.work_status = WORK_STATUS_ACTIVE if is_active else WORK_STATUS_BLOCKED[0]
        target.save(update_fields=["is_active", "work_status", "updated_at"])
        return ok(target.to_payload(), "账号状态已更新")


class UserResetPasswordView(ApiView):
    """给他人重置密码（自助改密走 /api/auth/password/）。

    管理员与超级管理员都可以用；管理员的范围由 ``can_edit_user`` 限定
    （只能重置本企业、且非超管的账号），与「编辑」抽屉的权限口径一致。

    **不接受前端指定的新密码**：统一由服务端生成 8 位随机密码，
    明文只在本次响应的 ``data.password`` 里回显一次（前端用强制确认的弹窗展示），
    库里只存哈希。这样管理员也就不必（也不能）自拟口令。
    """

    def put(self, request, user_id: str):
        permissions.require(request.user, permissions.ACTION_EDIT)
        services.assert_user_security_manager(request.user)
        target = _get_user(user_id)
        if not services.can_edit_user(request.user, target):
            raise Forbidden("没有重置该用户密码的权限")
        new_password = services.generate_password()
        target.set_password(new_password)
        # 管理员重置后同样是一次性随机口令：要求用户下次登录先改密
        target.must_change_password = True
        target.save(update_fields=["password", "must_change_password", "updated_at"])
        return ok(
            {"password": new_password, "username": target.username},
            "密码已重置",
        )
