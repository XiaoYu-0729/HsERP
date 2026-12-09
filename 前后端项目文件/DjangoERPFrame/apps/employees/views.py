"""员工管理接口。

数据源是 DBA 提供的 ``dbo.employee``（结构见 ``docs/sql/sqlserver/11_employee.sql``），
模型 ``managed = False``，接口只读写，不改表。

权限口径与部门管理一致：

* **读取**：管理员及以上直接放行；普通用户看角色里有没有被授权这个菜单项
  （``role_menu.scope_for`` 里含「员工管理」菜单 id），未授权 403；
* **写入**（新增 / 修改 / 删除）要求 ``can_manage``。

说明：``employee`` 表已按企业维度增加 ``ENTERPRISE_ID`` 列（见 ``manage.py enterprise_scope_upgrade``），
接口**只读写当前企业的员工**：列表与检索按企业过滤，详情 / 修改 / 删除 / 审核对跨企业记录返回 403。
未归属（``ENTERPRISE_ID=''``）的历史员工对任何企业都不可见，系统不提供放行开关。
"""
from __future__ import annotations

from apps.accounts import permissions
from apps.common.api import ApiView
from apps.common.exceptions import Forbidden
from apps.common.responses import ok
from apps.departments import services as department_services
from apps.departments.models import Department
from apps.employees import services
from apps.employees.models import STATE_CHOICES, TYPE_CHOICES
from apps.menus import role_menu
from apps.menus.models import Menu

# 本页面在侧边栏里的路径（seed 固定），用于判断普通用户是否被授权了这个菜单项
EMPLOYEE_MENU_PATH = "/system/employee"


def _can_read(user) -> bool:
    """读权限：管理员放行；普通用户按「菜单是否对他可见」（员工在「基础资料」下，默认可见）。"""
    if bool(getattr(user, "can_manage", False)):
        return True
    menu = Menu.objects.filter(
        path=EMPLOYEE_MENU_PATH, menu_type="system"
    ).values("id", "visible").first()
    if not menu or not menu["visible"]:
        return False
    allowed = role_menu.scope_for(user)
    if allowed is None:
        return True
    return menu["id"] in set(allowed)


def _require_read(request) -> None:
    if not _can_read(request.user):
        raise Forbidden("没有员工管理权限")


def _require_write(request, action: str) -> None:
    """写操作校验：管理员全权；普通用户按角色的「增 / 删 / 改」权限位。"""
    permissions.require(request.user, action)


def _enterprise(request) -> str:
    """当前操作人所在企业（员工隔离的唯一依据，服务端取值，不信前端参数）。"""
    return (request.user.enterprise_id or "").strip()


class EmployeeCollectionView(ApiView):
    """GET 员工列表（?keyword=&state=&depaId=&page=&pageSize=）；POST 新增员工。"""

    def get(self, request):
        _require_read(request)
        keyword = (request.GET.get("keyword") or "").strip()
        state = (request.GET.get("state") or "").strip()
        depa_raw = (request.GET.get("depaId") or "").strip()
        try:
            depa_id = int(depa_raw) if depa_raw else None
        except ValueError:
            depa_id = None
        page = request.GET.get("page") or 1
        page_size = request.GET.get("pageSize") or services.PAGE_SIZE_DEFAULT
        audit_status = (request.GET.get("auditStatus") or "").strip()

        items, total = services.list_employees(
            keyword=keyword,
            state=state,
            depa_id=depa_id,
            page=page,
            page_size=page_size,
            audit_status=audit_status,
            enterprise_id=_enterprise(request),
                    )
        return ok({
            "list": services.payloads(items),
            "total": total,
            "page": int(page) if str(page).isdigit() else 1,
            "pageSize": int(page_size) if str(page_size).isdigit() else services.PAGE_SIZE_DEFAULT,
            # 审核状态下拉：与部门列表同一口径（待审核 / 审核通过）
            "auditStatuses": [
                {"value": value, "label": label} for value, label in services.AUDIT_STATUSES
            ],
        })

    def post(self, request):
        _require_write(request, permissions.ACTION_ADD)
        employee = services.create_employee(request.json, enterprise_id=_enterprise(request))
        return ok(services.payload(employee), "员工已创建")


class EmployeeDetailView(ApiView):
    """GET 详情 / PUT 修改 / DELETE 删除。"""

    def get(self, request, emp_id: str):
        _require_read(request)
        return ok(services.payload(
            services.get_employee(
                emp_id, _enterprise(request)
            )
        ))

    def put(self, request, emp_id: str):
        _require_write(request, permissions.ACTION_EDIT)
        employee = services.update_employee(
            emp_id, request.json, _enterprise(request)
        )
        return ok(services.payload(employee), "员工已更新")

    def delete(self, request, emp_id: str):
        _require_write(request, permissions.ACTION_DELETE)
        result = services.delete_employee(
            emp_id, _enterprise(request), actor=request.user
        )
        message = "员工已删除"
        if result["deletedUsers"]:
            message += (
                f"，已同步删除并注销 {result['deletedUsers']} 个绑定账号"
                f"（{'、'.join(result['usernames'])}）"
            )
        return ok(result, message)


class EmployeeAuditView(ApiView):
    """POST 审核员工：审核人 = 当前登录用户（数字内码），审核时间 = 服务器当前时间。

    与部门审核同口径：需要 ``audit`` 权限位，已审核的返回 400。
    """

    def post(self, request, emp_id: str):
        _require_write(request, permissions.ACTION_AUDIT)
        employee = services.audit_employee(
            emp_id, request.user, _enterprise(request)
        )
        return ok(services.payload(employee), "员工已审核")


class EmployeeUnauditView(ApiView):
    """POST 反审核员工：清空审核人 / 审核时间。需要 ``unaudit`` 权限位。

    反审核 = 审核状态由「通过」变「未通过」，与离职同口径：
    该员工绑定的账号会被联动禁用（只禁用，不解绑），提示里带上影响数量。
    """

    def post(self, request, emp_id: str):
        _require_write(request, permissions.ACTION_UNAUDIT)
        employee = services.unaudit_employee(
            emp_id, _enterprise(request)
        )
        disabled = getattr(employee, "disabled_users", 0)
        message = "员工已反审核"
        if disabled:
            message += f"，已同步禁用 {disabled} 个绑定账号"
        return ok(services.payload(employee), message)


def _batch_message(action_label: str, result: dict) -> str:
    parts = [f"已{action_label} {result['updated']} 条"]
    if result["skipped"]:
        parts.append(f"跳过 {result['skipped']} 条（状态已变化）")
    if result["missing"]:
        parts.append(f"{result['missing']} 条不存在")
    if result.get("disabledUsers"):
        parts.append(f"同步禁用 {result['disabledUsers']} 个绑定账号")
    return "，".join(parts)


class EmployeeBatchAuditView(ApiView):
    """POST 批量审核：``{"ids": [...]}``，只处理未审核的记录。"""

    def post(self, request):
        _require_write(request, permissions.ACTION_AUDIT)
        result = services.audit_employees(
            request.json.get("ids"),
            request.user,
            _enterprise(request),
                    )
        return ok(result, _batch_message("审核", result))


class EmployeeBatchUnauditView(ApiView):
    """POST 批量反审核：``{"ids": [...]}``，只处理已审核的记录。"""

    def post(self, request):
        _require_write(request, permissions.ACTION_UNAUDIT)
        result = services.unaudit_employees(
            request.json.get("ids"), _enterprise(request)
        )
        return ok(result, _batch_message("反审核", result))


class EmployeeLookupView(ApiView):
    """GET 员工检索：给「用户管理 → 员工绑定」的实时搜索用（?keyword=&limit=）。

    权限比员工列表**略宽**：除了「能看员工」的人，正在维护用户（有新增 / 编辑用户权限）
    的人也能查——否则只有用户管理权限的账号没法完成绑定。
    返回体只含内码 / 员工号 / 姓名 / 部门，并标注该员工是否已被某个账号占用。
    """

    def get(self, request):
        can_lookup = (
            _can_read(request.user)
            or permissions.can(request.user, permissions.ACTION_ADD)
            or permissions.can(request.user, permissions.ACTION_EDIT)
        )
        if not can_lookup:
            raise Forbidden("没有查询员工的权限")

        keyword = (request.GET.get("keyword") or "").strip()
        try:
            limit = int(request.GET.get("limit") or 20)
        except (TypeError, ValueError):
            limit = 20
        limit = min(50, max(1, limit))

        items = services.lookup(
            keyword=keyword,
            limit=limit,
            enterprise_id=_enterprise(request),
        )

        # 同一员工只能绑一个账号：这里把占用情况一起下发，前端可以直接置灰并说明被谁绑了
        bound: dict[int, dict] = {}
        employee_ids = [item["id"] for item in items]
        if employee_ids:
            from apps.accounts.models import User  # 局部导入：员工模块不依赖账号模块

            for row in User.objects.filter(employee_id__in=employee_ids).values(
                "id", "username", "nickname", "employee_id"
            ):
                bound[row["employee_id"]] = row
        for item in items:
            owner = bound.get(item["id"])
            item["bound"] = owner is not None
            item["boundUserId"] = owner["id"] if owner else ""
            item["boundUserName"] = owner["username"] if owner else ""

        return ok({
            "list": items,
            "keyword": keyword,
            "limit": limit,
            # 到上限了：前端提示「结果较多，请输入更精确的关键字」
            "hasMore": len(items) >= limit,
        })


class EmployeeOptionsView(ApiView):
    """下拉选项：部门（供表单选择）、状态、人员类型。"""

    def get(self, request):
        _require_read(request)
        # 只给本企业的部门：别家企业的部门内码不应出现在下拉里（可直接被用于提权探测）
        owned = department_services.owned_department_ids(_enterprise(request))
        departments = list(
            Department.objects.filter(id__in=owned).order_by("number").values(
                "id", "number", "name"
            )
        )
        return ok({
            "departments": [
                {"id": row["id"], "number": row["number"] or "", "name": row["name"] or ""}
                for row in departments
            ],
            "states": [{"value": value, "label": label} for value, label in STATE_CHOICES],
            "types": [{"value": value, "label": label} for value, label in TYPE_CHOICES],
        })
