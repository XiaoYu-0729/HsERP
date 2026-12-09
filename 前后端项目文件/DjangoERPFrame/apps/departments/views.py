"""部门管理接口。

数据源就是 ``dbo.department``（结构见 ``docs/sql/sqlserver/10_department.sql``），
模型 ``managed = False``，接口只做读写，不改表。

权限：
* **读取**：管理员及以上直接放行；普通用户则看「角色里有没有被授权这个菜单项」
  （与侧边栏同一口径 ``role_menu.scope_for``）——菜单可见即视为管理员已授权，
  不再用 ``can_manage`` 二次拦截，避免「进得去页面、列表弹无权限」的矛盾。
  未授权的人依旧 403，且列表始终按调用人所属企业过滤。
* **写入**（新增 / 修改 / 删除）依旧要求 ``can_manage``，提示与其他接口保持一致。

**企业隔离**：部门是企业级配置。列表只返回当前企业名下的部门（`department.ENTERPRISE_ID`）；
新增自动归属当前企业；改 / 删 / 查详情都要校验归属，跨企业访问返回 403 并提示当前企业。
"""
from __future__ import annotations

from apps.accounts import permissions
from apps.common.api import ApiView
from apps.common.exceptions import Forbidden
from apps.common.responses import ok
from apps.departments import services
from apps.departments.models import STATE_CHOICES
from apps.menus import role_menu
from apps.menus.models import Menu

# 本页面在侧边栏里的路径（seed 固定），用于判断普通用户是否被授权了这个菜单项
DEPARTMENT_MENU_PATH = "/system/department"


def _scope_of(request) -> str:
    """当前账号所属企业：读接口用它过滤。"""
    return (request.user.enterprise_id or "").strip()


def _can_read(user) -> bool:
    """能否读部门数据：管理员直接放行；普通用户按「菜单是否对他可见」判断。

    部门已挪到一级菜单「基础资料」下（该分组对所有人可见），所以普通用户默认就能读：
    * 菜单本身 ``visible=False`` → 谁都读不到（只有管理员例外，见上面的 return）；
    * 角色的可见范围是「不限制」（``scope_for`` 为 None）→ 菜单可见即可读；
    * 角色是「指定菜单项」→ 必须在名单里（没被授权的仍然 403）。
    """
    if bool(getattr(user, "can_manage", False)):
        return True
    menu = Menu.objects.filter(
        path=DEPARTMENT_MENU_PATH, menu_type="system"
    ).values("id", "visible").first()
    if not menu:
        return False
    if not menu["visible"]:
        # 不可见的菜单对普通用户等于不存在：看都看不到，读接口也不放行
        return False
    allowed = role_menu.scope_for(user)
    if allowed is None:
        return True
    return menu["id"] in set(allowed)


def _require_read(request) -> str:
    """读接口的统一入口：先判授权，再返回企业编号用于数据过滤。"""
    if not _can_read(request.user):
        raise Forbidden("没有部门管理权限")
    return _scope_of(request)


def _require_manage(request) -> str:
    """读接口的准入门槛：只有能进「系统管理」的账号才看得到部门列表。"""
    if not request.user.can_manage:
        raise Forbidden("没有部门管理权限")
    return _scope_of(request)


def _require_write(request, action: str) -> str:
    """写操作校验：管理员全权；普通用户按角色的「增 / 删 / 改」权限位。

    读权限（菜单可见）决定「能不能看到这个页面」，权限位决定「看到之后能做什么」，
    两者正交：可以看但不能改，也是合法组合。
    """
    permissions.require(request.user, action)
    return _scope_of(request)


class DepartmentCollectionView(ApiView):
    """GET 部门列表（?keyword=&state=）；POST 新增部门。"""

    def get(self, request):
        # 读：管理员或被角色授权的普通用户；仍然按企业隔离
        scope = _require_read(request)
        keyword = (request.GET.get("keyword") or "").strip()
        state = (request.GET.get("state") or "").strip()
        audit_status = (request.GET.get("auditStatus") or "").strip()
        items = services.list_departments(
            keyword=keyword, state=state, enterprise_id=scope, audit_status=audit_status
        )
        return ok({
            # 创建人 / 审核人存的是数字内码，这里批量反查出用户名一起下发
            "list": services.payloads_with_users(items),
            "total": len(items),
            # 当前企业：前端标题里展示，便于确认「看到的就是这家企业的部门」
            "enterpriseId": scope,
            # 状态下拉的唯一来源，前端不用再写死一份
            "states": [{"value": value, "label": label} for value, label in STATE_CHOICES],
            # 审核状态下拉：只有「待审核 / 审核通过」两种（表里没有驳回列）
            "auditStatuses": [
                {"value": value, "label": label} for value, label in services.AUDIT_STATUSES
            ],
        })

    def post(self, request):
        scope = _require_write(request, permissions.ACTION_ADD)
        department = services.create_department(request.json, enterprise_id=scope)
        return ok(services.payload_with_users(department), "部门已创建")


class DepartmentDetailView(ApiView):
    """GET 详情 / PUT 修改 / DELETE 删除。"""

    def get(self, request, dept_id: str):
        # 读详情同口径：授权 + 企业归属校验
        scope = _require_read(request)
        return ok(services.payload_with_users(services.get_department(dept_id, scope)))

    def put(self, request, dept_id: str):
        scope = _require_write(request, permissions.ACTION_EDIT)
        department = services.update_department(dept_id, request.json, enterprise_id=scope)
        return ok(services.payload_with_users(department), "部门已更新")

    def delete(self, request, dept_id: str):
        scope = _require_write(request, permissions.ACTION_DELETE)
        services.delete_department(dept_id, enterprise_id=scope)
        return ok(msg="部门已删除")


class DepartmentAuditView(ApiView):
    """POST 审核部门：审核人 = 当前登录用户（数字内码），审核时间 = 服务器当前时间。

    需要 ``audit`` 权限位（与增删改一样的独立权限），已审核的记录返回 400。
    """

    def post(self, request, dept_id: str):
        scope = _require_write(request, permissions.ACTION_AUDIT)
        department = services.audit_department(dept_id, request.user, enterprise_id=scope)
        return ok(services.payload_with_users(department), "部门已审核")


class DepartmentUnauditView(ApiView):
    """POST 反审核：清空审核人 / 审核时间，回到待审核。需要 ``unaudit`` 权限位。"""

    def post(self, request, dept_id: str):
        scope = _require_write(request, permissions.ACTION_UNAUDIT)
        department = services.unaudit_department(dept_id, enterprise_id=scope)
        return ok(services.payload_with_users(department), "部门已反审核")


def _batch_message(action_label: str, result: dict) -> str:
    """批量结果提示：说清楚成功几条、跳过几条、哪几条不存在。"""
    parts = [f"已{action_label} {result['updated']} 条"]
    if result["skipped"]:
        parts.append(f"跳过 {result['skipped']} 条（状态已变化）")
    if result["missing"]:
        parts.append(f"{result['missing']} 条不存在或不属于当前企业")
    return "，".join(parts)


class DepartmentBatchAuditView(ApiView):
    """POST 批量审核：``{"ids": [...]}``，只处理未审核的记录。"""

    def post(self, request):
        scope = _require_write(request, permissions.ACTION_AUDIT)
        result = services.audit_departments(request.json.get("ids"), request.user, enterprise_id=scope)
        return ok(result, _batch_message("审核", result))


class DepartmentBatchUnauditView(ApiView):
    """POST 批量反审核：``{"ids": [...]}``，只处理已审核的记录。"""

    def post(self, request):
        scope = _require_write(request, permissions.ACTION_UNAUDIT)
        result = services.unaudit_departments(request.json.get("ids"), enterprise_id=scope)
        return ok(result, _batch_message("反审核", result))
