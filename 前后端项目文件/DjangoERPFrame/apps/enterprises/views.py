"""企业信息接口。

权限分层（与前端页面形态一致）：

============================  ==========  ==========  ==========
能力                          超级用户     管理员       普通用户
============================  ==========  ==========  ==========
查看企业                      全部         仅自己绑定的  仅自己绑定的
新建 / 删除 / 切换绑定          ✅           ❌ 403        ❌ 403
编辑企业资料                  任意企业      仅自己绑定的   ❌ 403
============================  ==========  ==========  ==========

为什么管理员不能切换绑定？否则他可以先把自己绑到任意企业、再编辑它，
"只能改自己企业"这条限制就形同虚设。
"""
from __future__ import annotations

from apps.common.api import ApiView, body
from apps.common.exceptions import Forbidden
from apps.accounts import permissions
from apps.accounts.views_auth import client_ip
from apps.common.responses import ok
from apps.enterprises import services


def _assert_super(user) -> None:
    """新建 / 删除 / 切换绑定：只给超级用户。"""
    if not user.is_super_role:
        raise Forbidden("只有超级管理员可以执行该操作")


def _assert_can_edit(user) -> None:
    """改企业信息：管理员全权；普通用户按角色的「改」权限位（他们通常看不到本页）。"""
    permissions.require(user, permissions.ACTION_EDIT)


class EnterpriseCollectionView(ApiView):
    """GET 企业列表；POST 新建企业（仅超级管理员）。"""

    def get(self, request):
        keyword = (request.GET.get("keyword") or "").strip()
        items = services.list_for(request.user, keyword)
        current = services.get_by_code(request.user.enterprise_id or "")
        return ok({
            "list": [item.to_payload() for item in items],
            # 当前用户绑定的企业（主键是 int，接口统一给字符串，与 list[].id 保持一致）
            "currentId": str(current.id) if current else "",
            "currentCode": current.code if current else "",
            "currentName": current.name if current else "",
            # 页面形态由这两个开关决定：
            #   canCreate=true  → 企业列表视图（超级管理员）
            #   canEdit=true    → 可编辑当前绑定企业（管理员及以上）
            "canCreate": request.user.is_super_role,
            "canEdit": permissions.can(request.user, permissions.ACTION_EDIT),
        })

    def post(self, request):
        _assert_super(request.user)
        enterprise = services.create_enterprise(request.json)
        return ok(enterprise.to_payload(), "企业已创建")


class EnterpriseDetailView(ApiView):
    def get(self, request, enterprise_id: str):
        return ok(services.get_enterprise(enterprise_id).to_payload())

    def put(self, request, enterprise_id: str):
        _assert_can_edit(request.user)
        enterprise = services.get_enterprise(enterprise_id)
        data = dict(request.json or {})

        if not request.user.is_super_role:
            # 管理员只能改自己绑定的那家；编号可以改（改完服务层会把账号/角色/菜单/部门
            # 的归属一起迁到新编号），但仍不能碰别家企业
            if enterprise.code != (request.user.enterprise_id or ""):
                raise Forbidden("只能修改当前账号绑定的企业")

        enterprise = services.update_enterprise(enterprise, data)
        return ok(enterprise.to_payload(), "企业信息已保存")

    def delete(self, request, enterprise_id: str):
        _assert_super(request.user)
        services.delete_enterprise(services.get_enterprise(enterprise_id))
        return ok(msg="企业已删除")


class EnterpriseBindView(ApiView):
    """把当前登录用户切换到指定企业（仅超级管理员）。

    切换会顺带写登录日志：原企业那条收尾为「切换企业」，新企业另起一条登录日志
    （见 ``services.bind_user`` 与 ``apps/system/login_logs.switch_enterprise``）。
    这些日志带 ``is_super`` 标记，不会混进任何企业的登录日志列表。
    """

    def put(self, request):
        _assert_super(request.user)
        enterprise_id = str(body(request, "enterpriseId", default="") or "").strip()
        # 会话标识用于把「原企业那条日志」精确收尾（同一个 sid 只对应一个开着的行）
        sid = (getattr(request, "jwt_payload", None) or {}).get("sid", "")
        enterprise = services.bind_user(
            request.user,
            enterprise_id,
            session_id=sid,
            client_ip=client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        return ok(
            {
                "enterprise": enterprise.to_payload(),
                "user": request.user.to_payload(),
            },
            f"已切换到「{enterprise.name}」",
        )
