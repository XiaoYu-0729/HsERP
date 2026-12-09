"""报表设计的对外接口（挂在 ``/api/report/`` 与 ``/jmreport/`` 下）。"""
from __future__ import annotations

import logging

import requests
from django.conf import settings
from django.http import HttpResponse, HttpResponseRedirect
from django.views.decorators.csrf import csrf_exempt

from apps.common.api import ApiView
from apps.common.exceptions import Forbidden
from apps.common.responses import ok
from apps.menus import role_menu
from apps.menus.models import Menu
from apps.report import tickets
from apps.report.proxy import _error

logger = logging.getLogger(__name__)

#: 报表设计（积木报表）在侧边栏里的路径（seed 固定），用于判断用户是否被授权了这个菜单项。
#: 该菜单挂在「系统管理」下（/system/* 同一层），改了路径要同步改这里。
REPORT_MENU_PATH = "/report/design"

#: 验票成功后跳转的落地页。
#: 积木报表的落地页是 /jmreport/list（报表列表 + 设计器入口），根路径 /jmreport/ 是 404。
ENTRY_PAGE = "/jmreport/list"

#: iframe 实际打开的地址（本站的验票入口，不是上游页面）
TICKET_PATH = "/jmreport/erp-entry"


def can_read_reports(user) -> bool:
    """读权限：管理员放行；普通用户按「菜单是否对他可见」（与其它页面同一口径）。"""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if bool(getattr(user, "can_manage", False)):
        return True
    menu = Menu.objects.filter(
        path=REPORT_MENU_PATH, menu_type="system"
    ).values("id", "visible").first()
    if not menu or not menu["visible"]:
        return False
    allowed = role_menu.scope_for(user)
    if allowed is None:
        return True
    return menu["id"] in set(allowed)


def probe_upstream(timeout: float = 1.5) -> bool:
    """业务后端是否活着。

    探 ``/actuator/health``（未授权也能访问的健康端点），
    不要探根路径 —— 那会打到报表过滤器上，每开一次页面就多一条「未授权」告警。
    """
    base = (settings.JIMU_BASE_URL or "").rstrip("/")
    if not base:
        return False
    try:
        requests.head(base + "/actuator/health", timeout=timeout, allow_redirects=False)
        return True
    except requests.RequestException:
        return False


class ReportEntryView(ApiView):
    """`GET /api/report/entry/`：返回 iframe 要打开的站内地址（带一次性短票）。

    前端拿到后直接 `<iframe :src="url">`；票据只在 URL 上停一次，
    真正的登录态由 Django 种下的 HttpOnly Cookie 承载（见 apps/report/tickets.py）。
    """

    def get(self, request):
        if not can_read_reports(request.user):
            raise Forbidden("没有报表设计的访问权限，请联系管理员在「角色管理」里开启")
        # 报表设计只用积木报表自己的库，不需要本地文件目录（已移除建目录逻辑）
        ticket = tickets.issue_ticket(request.user)
        available = probe_upstream()
        return ok(
            {
                "url": f"{TICKET_PATH}?ticket={ticket}",
                "available": available,
                "ticketTtl": int(settings.JIMU_TICKET_TTL),
                "sessionTtl": int(settings.JIMU_SESSION_TTL),
                "menuPath": REPORT_MENU_PATH,
            }
        )


@csrf_exempt
def erp_entry(request):
    """`GET /jmreport/erp-entry?ticket=...`：验票 → 种 Cookie → 跳报表首页。"""
    identity = tickets.read_ticket(request.GET.get("ticket", ""))
    if not identity:
        return _error("报表入口票据已失效，请刷新「报表设计」页面重试。", status=403)

    response = HttpResponseRedirect(ENTRY_PAGE)
    response.set_cookie(
        tickets.COOKIE_NAME,
        tickets.session_value(identity),
        max_age=int(settings.JIMU_SESSION_TTL),
        httponly=True,
        samesite="Lax",
        path=settings.JIMU_CONTEXT_PATH,
        secure=bool(getattr(settings, "JIMU_COOKIE_SECURE", False)),
    )
    return response


@csrf_exempt
def erp_logout(request):
    """`GET /jmreport/erp-logout`：清掉报表通行证（退出登录时可选调用）。"""
    response = HttpResponse(status=204)
    response.delete_cookie(tickets.COOKIE_NAME, path=settings.JIMU_CONTEXT_PATH)
    return response


class ReportListView(ApiView):
    """`GET /api/report/reports/`：本企业可导出的报表列表（导出弹窗用）。

    只返回 ``jimu_report.tenant_id`` 等于当前企业的报表；未绑企业的账号返回空列表，
    而不是把别人的报表兜出来。
    """

    def get(self, request):
        from apps.report import export

        # 与报表入口同一口径：没有「报表设计」菜单权限的人，连列表都不给
        if not can_read_reports(request.user):
            raise Forbidden("没有报表设计的访问权限，请联系管理员在「角色管理」里开启")
        enterprise = (getattr(request.user, "enterprise_id", "") or "").strip()
        # formats 一起下发：前端不再硬编码格式选项，新增格式只改后端
        return ok({"list": export.list_reports(enterprise), "formats": export.FORMATS})


class ReportExportView(ApiView):
    """`GET /api/report/reports/<id>/export/?format=csv|xlsx`：导出单张报表的数据行。

    归属校验在 ``export.build`` 里做（越权 = 403，报表不存在 = 404），
    这里只负责把字节流挂上正确的 Content-Type 与文件名。
    """

    def get(self, request, report_id: str):
        from urllib.parse import quote

        from apps.report import export

        if not can_read_reports(request.user):
            raise Forbidden("没有报表设计的访问权限，请联系管理员在「角色管理」里开启")
        fmt = (request.GET.get("format") or export.FORMAT_XLSX).strip().lower()
        filename, content, content_type = export.build(
            report_id, fmt, getattr(request.user, "enterprise_id", "")
        )
        response = HttpResponse(content, content_type=content_type)
        # 中文文件名走 RFC 5987；同时给一个 ASCII 兜底名，老客户端也不会拿到乱码
        response["Content-Disposition"] = (
            f'attachment; filename="report.{fmt}"; filename*=UTF-8\'\'{quote(filename)}'
        )
        response["Cache-Control"] = "no-store"
        return response


class ReportDirsView(ApiView):
    """`GET /api/report/dirs/`：当前企业的报表目录树（含子目录数 / 报表数）。

    企业编号**只从登录态取**，不接受查询参数——避免「传别家编号就能看到别家目录」。
    目录内容只用于界面渲染（是否显示展开按钮、删除前能否删），真正的读写仍走积木接口，
    由 `CategoryTenantGuardFilter` + `ownership._check_directories` 双层校验归属。
    """

    def get(self, request):
        from apps.report import dirs

        if not can_read_reports(request.user):
            raise Forbidden("没有报表设计的访问权限，请联系管理员在「角色管理」里开启")
        enterprise = (getattr(request.user, "enterprise_id", "") or "").strip()
        return ok(dirs.tree(enterprise))
