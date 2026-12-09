"""接口冒烟测试：不依赖外部工具，一条命令跑完认证 + 菜单主流程。

    python scripts/smoke_test.py

覆盖：验证码 → 注册 → 登录（含失败路径）→ 双令牌刷新轮换 → 会话绝对过期不变
→ 系统菜单只读保护 → 自定义菜单三级约束 → 顶栏绑定 → 登出。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.core.cache import cache  # noqa: E402
from django.test import Client  # noqa: E402

PASSED, FAILED = [], []


def _login_enterprise(username: str) -> str:
    """登录必须带企业：脚本里按账号从库里取归属企业（服务端已禁止无企业登录）。"""
    from apps.accounts.models import User
    from apps.enterprises.models import Enterprise

    code = (
        User.objects.filter(username=username).values_list("enterprise_id", flat=True).first()
        or ""
    )
    # 登录现在强制带企业，且企业必须存在；校验脚本常用临时企业编号，这里补建档
    if code and not Enterprise.objects.filter(code=code).exists():
        Enterprise.objects.get_or_create(code=code, defaults={"name": code})
    return code


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        PASSED.append(name)
        print(f"  [PASS] {name}")
    else:
        FAILED.append(f"{name} {detail}")
        print(f"  [FAIL] {name} {detail}")


def purge_users(*prefixes: str) -> int:
    """按用户名前缀清测试账号——走原生 SQL，绕开 Django 的关联收集。

    为什么不用 ORM：``User.delete()`` 会先查出 ``django_admin_log`` 与两张 M2M 中间表的关联行，
    而按「清理空表」的要求这些框架空表已从库里删除，ORM 会报 42S02「对象名无效」。
    产品代码没有删用户的入口，只有本脚本的前置/收尾清理需要。
    """
    from django.db import connection

    total = 0
    with connection.cursor() as cursor:
        for prefix in prefixes:
            safe = str(prefix).replace("'", "''")
            cursor.execute(f"DELETE FROM dbo.T_ACCOUNT_USER WHERE username LIKE '{safe}%'")
            total += cursor.rowcount
    return total

def purge_roles(*codes: str) -> int:
    """删除本脚本创建的角色（按 code），连带清掉绑定表。

    角色表是产品表，不能像用户那样直接按前缀删；这里只处理脚本自己用的固定 code。
    """
    from apps.accounts.models import Role
    from apps.menus.models import RoleMenu

    total = 0
    for code in codes:
        rows = list(Role.objects.filter(code=code))
        for role in rows:
            RoleMenu.objects.filter(role=role).delete()
            role.delete()
            total += 1
    return total


def payload(response):
    return json.loads(response.content.decode("utf-8"))


def fetch_captcha(client: Client) -> tuple[str, str]:
    data = payload(client.get("/api/auth/captcha/"))["data"]
    cid = data["captchaId"]
    code = cache.get(f"auth:captcha:{cid}")
    return cid, code


def ensure_readonly_role(client, auth, code: str) -> str:
    """建/取一个「菜单不限制、无任何操作权限」的角色，返回 id。

    第 79 轮起：既没有角色也不是管理员的账号默认只可见「首页 / 个人中心」。
    冒烟里要验证「普通用户按可见性过滤菜单 + 可读基础资料但不能写」，
    需要显式给一个 menuScope=all 的只读角色，行为才与改造前一致。
    """
    made = payload(client.post("/api/roles/", data=json.dumps({
        "name": f"冒烟只读角色 {code}",
        "code": code,
        "menuScope": "all",
        "actions": [],
    }), content_type="application/json", **auth))
    if made["code"] == 200:
        return made["data"]["id"]
    listing = payload(client.get("/api/roles/?kind=role", **auth))
    for item in (listing.get("data") or {}).get("list") or []:
        if item.get("code") == code:
            # 上一轮残留的角色可能带着权限位：拉回「菜单不限制 + 只读」
            payload(client.put(f"/api/roles/{item['id']}/", data=json.dumps({
                "menuScope": "all",
                "actions": [],
            }), content_type="application/json", **auth))
            return item["id"]
    return ""


def menu_paths(node: dict) -> list[str]:
    """把一棵菜单节点的所有 path 拉平，用于校验「某些路径不该下发」。"""
    paths = [node.get("path") or ""]
    for child in node.get("children") or []:
        paths.extend(menu_paths(child))
    return paths


def main() -> int:
    client = Client()
    admin_client = Client()
    username = "smoke_emp"

    # 上一轮残留会让「新建用户」走「已注册」分支、少验一条断言，
    # 这里先清干净，保证每次运行的用例数一致。
    # 上一轮中途失败会留下 smoke_* 账号，不清掉会让本轮「新建用户」走「已注册」分支、少验几条断言。
    # 这里用原生 SQL：Django 的 QuerySet.delete() 会先收集关联对象（django_admin_log / M2M 表），
    # 而库里这些框架空表已按「清理空表」的要求删除，走 ORM 会报「对象名无效」。
    from django.db import connection as _conn

    with _conn.cursor() as _cursor:
        _cursor.execute("DELETE FROM dbo.T_ACCOUNT_USER WHERE username LIKE 'smoke[_]%'")

    print("\n== 1. 建号入口与权限 ==")
    cid, code = fetch_captcha(client)
    check("验证码接口返回图片", code is not None and len(code) == 4)

    # 公开注册接口应已下线：现在只能由管理员在用户管理里建号
    legacy = admin_client.post("/api/auth/register/", data=json.dumps({
        "username": "should_not_exist", "nickname": "x", "enterpriseId": "ERP-DEMO",
        "password": "Abcd1234", "confirmPassword": "Abcd1234",
    }), content_type="application/json")
    check("旧的公开注册接口已下线（404）", legacy.status_code == 404, str(legacy.status_code))

    # 管理员登录，用于建号
    cid, code = fetch_captcha(admin_client)
    admin_login = payload(admin_client.post("/api/auth/login/", data=json.dumps({
        "enterprise": _login_enterprise("admin"),
        "username": "admin", "password": "Admin123456", "captchaId": cid, "captchaCode": code,
    }), content_type="application/json"))
    if admin_login["code"] != 200:
        print("  [SKIP] 演示管理员不可用，无法验证建号权限")
        return 1
    admin_auth = {"HTTP_AUTHORIZATION": f"Bearer {admin_login['data']['accessToken']}"}

    new_user = {
        "username": username, "nickname": "冒烟测试", "enterpriseId": "ERP-DEMO",
        "phone": "13800000000", "email": "smoke@example.com",
        "password": "Smoke123456", "confirmPassword": "Smoke123456",
    }

    anon_create = payload(Client().post("/api/auth/users/", data=json.dumps(new_user),
                                        content_type="application/json"))
    check("未登录新建用户被拒（401）", anon_create["code"] == 401, str(anon_create["code"]))

    created = payload(admin_client.post("/api/auth/users/", data=json.dumps(new_user),
                                 content_type="application/json", **admin_auth))
    already = created["code"] == 400 and "已被注册" in created["msg"]
    check("管理员新建用户成功", created["code"] == 200 or already, created["msg"])
    if created["code"] == 200:
        check("新建账号角色为普通用户", created["data"]["role"] == "user", created["data"].get("role"))

    # 该账号后续几节要当「普通用户」用：给它一个只读角色（否则按第 79 轮规则只看得到首页）
    readonly_role_id = ensure_readonly_role(admin_client, admin_auth, "smoke_readonly")
    check("准备只读角色（菜单不限制）", bool(readonly_role_id), readonly_role_id)
    target_user_id = (created.get("data") or {}).get("id", "")
    if not target_user_id:
        listed = payload(admin_client.get(f"/api/auth/users/?keyword={username}", **admin_auth))
        target_user_id = next(
            (u["id"] for u in (listed.get("data") or {}).get("list") or [] if u["username"] == username),
            "",
        )
    if readonly_role_id and target_user_id:
        bind = payload(admin_client.put(f"/api/auth/users/{target_user_id}/",
                                        data=json.dumps({"roleId": readonly_role_id}),
                                        content_type="application/json", **admin_auth))
        check("普通用户已绑定只读角色", bind["code"] == 200, bind.get("msg", ""))

    weak = payload(admin_client.post("/api/auth/users/", data=json.dumps({
        "username": "smoke_weak", "nickname": "弱密码", "enterpriseId": "ERP-DEMO",
        "password": "abcdefgh", "confirmPassword": "abcdefgh",
    }), content_type="application/json", **admin_auth))
    check("纯字母密码被拒绝", weak["code"] == 400 and "数字" in weak["msg"], weak["msg"])

    # ---- 登录失败路径 -----------------------------------------------------
    print("\n== 2. 登录 ==")
    cid, _ = fetch_captcha(client)
    bad_captcha = payload(client.post("/api/auth/login/", data=json.dumps({
        "enterprise": _login_enterprise(username),
        "username": username, "password": "Smoke123456", "captchaId": cid, "captchaCode": "0000",
    }), content_type="application/json"))
    check("错误验证码被拒绝", bad_captcha["code"] == 400 and "验证码" in bad_captcha["msg"], bad_captcha["msg"])

    cid, code = fetch_captcha(client)
    bad_pwd = payload(client.post("/api/auth/login/", data=json.dumps({
        "enterprise": _login_enterprise(username),
        "username": username, "password": "Wrong123456", "captchaId": cid, "captchaCode": code,
    }), content_type="application/json"))
    check("密码错误返回 400（不是 401，避免前端误触发刷新）", bad_pwd["code"] == 400, str(bad_pwd["code"]))

    cid, code = fetch_captcha(client)
    login = payload(client.post("/api/auth/login/", data=json.dumps({
        "enterprise": _login_enterprise(username),
        "username": username, "password": "Smoke123456", "captchaId": cid, "captchaCode": code,
        "remember": False,
    }), content_type="application/json"))
    check("登录成功", login["code"] == 200, login["msg"])
    access = login["data"]["accessToken"]
    check("access_token 有效期 300 秒", login["data"]["accessExpiresIn"] == 300, str(login["data"].get("accessExpiresIn")))
    session_exp = login["data"]["sessionExpiresAt"]

    # ---- 普通用户的越权尝试 ------------------------------------------------
    user_auth = {"HTTP_AUTHORIZATION": f"Bearer {access}"}
    deny_create = payload(client.post("/api/auth/users/", data=json.dumps({
        "username": "smoke_illegal", "nickname": "越权", "enterpriseId": "ERP-DEMO",
        "password": "Illegal123", "confirmPassword": "Illegal123",
    }), content_type="application/json", **user_auth))
    check("普通用户新建用户被拒（403）", deny_create["code"] == 403, str(deny_create["code"]))

    deny_list = payload(client.get("/api/auth/users/", **user_auth))
    check("普通用户查看用户列表被拒（403）", deny_list["code"] == 403, str(deny_list["code"]))

    refresh_cookie = client.cookies.get("erp_refresh_token")
    check("refresh_token 写入 HttpOnly Cookie", refresh_cookie is not None and refresh_cookie.value != "")
    check("默认 Cookie 有效期 1 天", refresh_cookie and int(refresh_cookie["max-age"]) == 86400,
          str(refresh_cookie and refresh_cookie["max-age"]))

    # ---- 鉴权 -------------------------------------------------------------
    print("\n== 3. 鉴权与首屏数据 ==")
    anon = Client()
    check("无令牌访问受保护接口返回 401", payload(anon.get("/api/auth/profile/"))["code"] == 401)
    check("无令牌访问菜单树返回 401", payload(anon.get("/api/menus/tree/"))["code"] == 401)

    boot = payload(client.get("/api/menus/bootstrap/", HTTP_AUTHORIZATION=f"Bearer {access}"))
    check("bootstrap 成功", boot["code"] == 200, boot["msg"])
    menus = boot["data"]["menus"]

    def depth(nodes, level=1):
        best = level
        for node in nodes:
            children = node.get("children") or []
            if children:
                best = max(best, depth(children, level + 1))
        return best

    # 演示数据已改成「模块入口 + 顶栏承载页面」，树只有 1~2 级；
    # 「最多三级」的硬约束由后面的「第四级被拒绝」用例验证，这里只判上限
    check("侧边栏层级不超过三级", depth(menus) <= 3, f"实际 {depth(menus)} 级")
    check("返回默认路径", boot["data"]["defaultPath"] == "/dashboard", boot["data"]["defaultPath"])
    topbars = boot["data"]["topbars"]
    check("示例菜单绑定顶栏", "示例导航" in [bar["name"] for bar in topbars.values()], str(list(topbars)))
    nested = [n for n in menus if n["name"] == "示例中心"]
    center = nested[0] if nested else None
    # 模块入口自己绑了顶栏组（页面全在顶栏里，不做继承）
    check("模块入口绑定自己的顶栏组", bool(center) and center["topbarId"] != "",
          str(center and center.get("topbarId")))
    # 页面只由顶栏承载：侧边栏模块下不再挂页面子菜单
    check("模块入口下没有页面子菜单", bool(center) and not (center.get("children") or []),
          str(center and [c["name"] for c in center.get("children", [])]))

    # ---- 双通道（系统侧边栏↔系统顶栏 / 自定义侧边栏↔自定义顶栏）-----------
    print("\n== 3.1 侧边栏与顶栏的通道配对 ==")

    def walk_nodes(nodes):
        for n in nodes:
            yield n
            yield from walk_nodes(n.get("children") or [])

    channels = boot["data"]["channels"]
    check("bootstrap 按通道下发顶栏", set(channels) == {"system", "custom"}, str(list(channels)))
    check("通道元信息完整",
          channels["custom"]["menuLabel"] == "自定义侧边栏"
          and channels["custom"]["topbarLabel"] == "自定义顶栏"
          and channels["system"]["topbarLabel"] == "系统顶栏",
          str({k: (v["menuLabel"], v["topbarLabel"]) for k, v in channels.items()}))
    # 本节的登录账号是普通用户：系统侧边栏整块不可见 → system 桶为空但必须存在
    check("普通用户 system 桶为空但仍存在",
          channels["system"]["topbars"] == {} and channels["system"]["topbarCount"] == 0,
          str(channels["system"]["topbarCount"]))
    check("自定义顶栏都在 custom 桶",
          bool(channels["custom"]["topbars"])
          and all(bar["scope"] == "custom" for bar in channels["custom"]["topbars"].values()),
          str([b["name"] for b in channels["custom"]["topbars"].values()]))
    mismatch = [
        n["name"] for n in walk_nodes(menus)
        if n["topbarId"] and n["topbarId"] not in channels[n["scope"]]["topbars"]
    ]
    check("每个菜单的有效顶栏都在自己通道里", not mismatch, str(mismatch))

    # ---- 企业隔离 + 非管理员可见性 ----------------------------------------
    print("\n== 3.2 企业隔离与可见性 ==")
    from apps.accounts.models import User as UserModel
    from apps.menus.models import Menu as MenuModel

    # 管理端另开一个 client（只用 Bearer token，不共享普通用户的会话 Cookie）
    admin = Client()
    me = UserModel.objects.get(pk=boot["data"]["user"]["id"])
    check("普通用户的视角里没有「系统管理」",
          "系统管理" not in [n["name"] for n in walk_nodes(menus)],
          str([n["name"] for n in walk_nodes(menus)][:4]))

    # 1) 自定义菜单只属于自己企业
    ent_ids = {
        n.get("enterpriseId")
        for n in walk_nodes(menus)
        if n["menuType"] == "custom"
    }
    check("侧边栏里的自定义菜单都归属当前企业",
          ent_ids == {me.enterprise_id}, f"{ent_ids} vs {me.enterprise_id}")

    # 2) 换一家企业：自定义菜单整块消失（系统菜单还在）—— 等价于「切换企业后侧边栏刷新」
    original_ent = me.enterprise_id
    try:
        me.enterprise_id = "SMOKE-OTHER-ENT"
        me.save(update_fields=["enterprise_id"])
        moved = payload(client.get("/api/menus/bootstrap/", HTTP_AUTHORIZATION=f"Bearer {access}"))["data"]
        moved_names = [n["name"] for n in walk_nodes(moved["menus"])]
        check("换企业后看不到原企业的自定义菜单",
              "示例中心" not in moved_names and "外部文档" not in moved_names,
              str(moved_names))
        check("换企业后系统菜单仍在（首页/个人中心）",
              "首页" in moved_names and "个人中心" in moved_names,
              str(moved_names))
        check("换企业后顶栏组也随之为空",
              moved["channels"]["custom"]["topbars"] == {},
              str(list(moved["channels"]["custom"]["topbars"])))
    finally:
        me.enterprise_id = original_ent
        me.save(update_fields=["enterprise_id"])

    # 3) 管理员不能改别家企业的菜单
    target = MenuModel.objects.filter(menu_type="custom").first()
    if target is not None:
        original_menu_ent = target.enterprise_id
        try:
            MenuModel.objects.filter(pk=target.pk).update(enterprise_id="SMOKE-OTHER-ENT")
            deny_foreign = payload(admin.put(
                f"/api/menus/items/{target.id}/",
                data=json.dumps({"name": target.name}),
                content_type="application/json", **admin_auth,
            ))
            check("管理员不能改别家企业的菜单（403）",
                  deny_foreign["code"] == 403, deny_foreign["msg"])
            deny_foreign_del = payload(admin.delete(f"/api/menus/items/{target.id}/", **admin_auth))
            check("管理员不能删别家企业的菜单（403）",
                  deny_foreign_del["code"] == 403, deny_foreign_del["msg"])
        finally:
            MenuModel.objects.filter(pk=target.pk).update(enterprise_id=original_menu_ent)

        # 4) 管理员新建的菜单自动归属自己企业
        created = payload(admin.post("/api/menus/items/", data=json.dumps({
            "name": "冒烟企业菜单", "path": "/smoke/ent-menu",
        }), content_type="application/json", **admin_auth))
        check("新建菜单成功", created["code"] == 200, created["msg"])
        if created["code"] == 200:
            new_id = created["data"]["id"]
            detail = payload(admin.get(f"/api/menus/items/{new_id}/", **admin_auth))["data"]
            check("新建菜单自动绑定当前企业",
                  detail.get("enterpriseId") == me.enterprise_id,
                  f"{detail.get('enterpriseId')} vs {me.enterprise_id}")
            admin.delete(f"/api/menus/items/{new_id}/", **admin_auth)

    # 5) 「非管理员是否可见」：关闭后普通用户看不到，管理员仍可见
    visible_target = MenuModel.objects.filter(menu_type="custom", enterprise_id=me.enterprise_id).first()
    if visible_target is not None:
        try:
            MenuModel.objects.filter(pk=visible_target.pk).update(visible=False)
            hidden_boot = payload(client.get("/api/menus/bootstrap/", HTTP_AUTHORIZATION=f"Bearer {access}"))["data"]
            hidden_names = [n["name"] for n in walk_nodes(hidden_boot["menus"])]
            check("设为不可见后普通用户看不到该菜单",
                  visible_target.name not in hidden_names, str(hidden_names[:5]))
            admin_tree = payload(admin.get("/api/menus/tree/", **admin_auth))["data"]
            admin_names = [n["name"] for n in walk_nodes(admin_tree["tree"])]
            check("不可见的菜单管理员仍然看得到（便于修改）",
                  visible_target.name in admin_names, str(admin_names[:5]))
        finally:
            MenuModel.objects.filter(pk=visible_target.pk).update(visible=True)

    # ---- 双令牌刷新 -------------------------------------------------------
    print("\n== 4. 双令牌刷新 ==")
    first = payload(client.post("/api/auth/refresh/"))
    check("refresh 换取新 access_token", first["code"] == 200, first["msg"])
    check("会话绝对过期时间不变", first["data"]["sessionExpiresAt"] == session_exp,
          f"{first['data'].get('sessionExpiresAt')} vs {session_exp}")
    new_access = first["data"]["accessToken"]
    check("access_token 已轮换", new_access != access)
    check("新 access_token 可用", payload(client.get("/api/auth/profile/", HTTP_AUTHORIZATION=f"Bearer {new_access}"))["code"] == 200)

    second = payload(client.post("/api/auth/refresh/"))
    check("再次刷新仍成功（Cookie 已轮换）", second["code"] == 200, second["msg"])
    check("多次刷新后绝对过期仍为登录时间+7天", second["data"]["sessionExpiresAt"] == session_exp)

    # ---- 菜单管理 ---------------------------------------------------------
    print("\n== 5. 菜单管理 ==")
    admin = Client()
    cid, code = fetch_captcha(admin)
    admin_login = payload(admin.post("/api/auth/login/", data=json.dumps({
        "enterprise": _login_enterprise("admin"),
        "username": "admin", "password": "Admin123456", "captchaId": cid, "captchaCode": code,
        "remember": True,
    }), content_type="application/json"))
    if admin_login["code"] != 200:
        print("  [SKIP] 演示管理员不可用，跳过管理端用例")
    else:
        remember_cookie = admin.cookies.get("erp_refresh_token")
        check("勾选免登录后 Cookie 有效期 7 天", int(remember_cookie["max-age"]) == 604800,
              str(remember_cookie["max-age"]))
        auth = {"HTTP_AUTHORIZATION": f"Bearer {admin_login['data']['accessToken']}"}

        tree = payload(admin.get("/api/menus/tree/", **auth))
        check("管理端菜单树可读", tree["code"] == 200, tree["msg"])
        system_menu = next(m for m in tree["data"]["tree"] if m["menuType"] == "system")
        check("系统菜单标记为只读", system_menu["readonly"] is True)

        # 管理员视角下的通道配对：系统侧边栏 → 系统顶栏（只有「菜单管理」配了顶栏）
        admin_boot = payload(admin.get("/api/menus/bootstrap/", **auth))["data"]
        sys_node = next((n for n in admin_boot["menus"] if n["name"] == "系统管理"), None)
        check("系统菜单带 scope=system", bool(sys_node) and sys_node["scope"] == "system",
              str(sys_node and sys_node.get("scope")))
        menu_node = next((n for n in walk_nodes(admin_boot["menus"]) if n["name"] == "菜单管理"), None)
        check("菜单管理绑定了系统顶栏", bool(menu_node) and menu_node["topbarEnabled"] is True,
              str(menu_node and menu_node.get("topbarId")))
        check("系统管理分组本身不绑顶栏（顶栏与侧边栏独立）",
              bool(sys_node) and sys_node["topbarEnabled"] is False and not sys_node["topbarId"],
              str(sys_node and sys_node.get("topbarId")))
        sys_bucket = admin_boot["channels"]["system"]["topbars"]
        check("系统顶栏只出现在 system 桶",
              bool(menu_node) and list(sys_bucket) == [menu_node["topbarId"]],
              f"system={[b['name'] for b in sys_bucket.values()]}")
        # 顶栏组名称允许改（显示名不是标识），这里只断言绑到了「菜单管理」那一组
        check("系统侧边栏绑到了菜单管理那一组",
              bool(sys_bucket) and any("菜单管理" in b["name"] for b in sys_bucket.values()),
              str([b["name"] for b in sys_bucket.values()]))
        check("未配顶栏的系统菜单不展示顶栏（不做继承）",
              all(not n["topbarId"] for n in walk_nodes(admin_boot["menus"])
                  if n["name"] in ("用户管理", "企业信息管理", "工作台")),
              str([(n["name"], n["topbarId"]) for n in walk_nodes(admin_boot["menus"])
                   if n["name"] in ("用户管理", "企业信息管理")]))
        check("custom 桶里没有系统顶栏",
              all(bar["scope"] == "custom" and not bar["isSystem"]
                  for bar in admin_boot["channels"]["custom"]["topbars"].values()),
              str([b["name"] for b in admin_boot["channels"]["custom"]["topbars"].values()]))
        # 顶栏"空壳"会导致前端整条不渲染（AppTopbar 的 v-if 要求 items 非空），
        # 这里兜住「导航项被清空」这类事故（曾发生过一次：顶栏突然消失）
        empty_bars = [
            bar["name"]
            for bucket in admin_boot["channels"].values()
            for bar in bucket["topbars"].values()
            if not bar["items"]
        ]
        check("被菜单引用的顶栏都有导航项", not empty_bars, str(empty_bars))

        denied = payload(admin.put(f"/api/menus/items/{system_menu['id']}/", data=json.dumps({"name": "改名"}),
                                   content_type="application/json", **auth))
        check("系统菜单禁止修改", denied["code"] == 403, denied["msg"])

        topbar_create = payload(admin.post("/api/menus/topbars/", data=json.dumps({
            "name": "冒烟顶栏", "code": "smoke-nav", "description": "冒烟测试用",
        }), content_type="application/json", **auth))
        if topbar_create["code"] == 200:
            topbar_id = topbar_create["data"]["id"]
        else:  # 已存在则复用
            bars = payload(admin.get("/api/menus/topbars/", **auth))["data"]["list"]
            topbar_id = next(b["id"] for b in bars if b["code"] == "smoke-nav")
        check("顶栏创建/复用成功", bool(topbar_id))

        items = payload(admin.put(f"/api/menus/topbars/{topbar_id}/items/", data=json.dumps({
            "items": [{"title": "冒烟页", "path": "/smoke/page", "icon": "Star"}],
        }), content_type="application/json", **auth))
        check("顶栏导航项保存成功", items["code"] == 200 and len(items["data"]["items"]) == 1, items["msg"])

        # ---- 顶栏导航最多三级 ------------------------------------------------
        three = payload(admin.put(f"/api/menus/topbars/{topbar_id}/items/", data=json.dumps({
            "items": [{
                "title": "一级分组", "path": "", "icon": "Menu",
                # 有子级的必须是节点（路径留空）：叶子挂子级会被 _assert_child_rules 拒
                "children": [{
                    "title": "二级项", "path": "",
                    "children": [{"title": "三级项", "path": "/smoke/sub"}],
                }],
            }],
        }), content_type="application/json", **auth))
        check("顶栏支持三级导航", three["code"] == 200, three["msg"])
        if three["code"] == 200:
            root = three["data"]["items"][0]
            level2 = (root.get("children") or [{}])[0]
            level3 = (level2.get("children") or [{}])[0]
            check("三级结构与 level 正确",
                  root.get("level") == 1 and level2.get("level") == 2 and level3.get("level") == 3,
                  f"{root.get('level')}/{level2.get('level')}/{level3.get('level')}")

        four = payload(admin.put(f"/api/menus/topbars/{topbar_id}/items/", data=json.dumps({
            "items": [{
                "title": "L1", "path": "",
                "children": [{
                    "title": "L2", "path": "",
                    "children": [{
                        "title": "L3", "path": "",
                        "children": [{"title": "L4", "path": "/smoke/sub"}],
                    }],
                }],
            }],
        }), content_type="application/json", **auth))
        check("顶栏超过三级被拒（400）", four["code"] == 400 and "三级" in four["msg"], four["msg"])

        leaf_no_path = payload(admin.put(f"/api/menus/topbars/{topbar_id}/items/", data=json.dumps({
            "items": [{"title": "没有路径的叶子", "path": ""}],
        }), content_type="application/json", **auth))
        check("叶子导航项必须有路径（400）", leaf_no_path["code"] == 400, leaf_no_path["msg"])

        sys_bar = next((b for b in payload(admin.get("/api/menus/topbars/", **auth))["data"]["list"]
                        if b["isSystem"]), None)
        check("存在系统顶栏（只读展示）", sys_bar is not None, str(bool(sys_bar)))
        if sys_bar:
            # 系统顶栏组：组属性与删除仍禁止，但导航项支持「受保护合并」——
            # 系统内置项不能删/改，可以在其下加自定义子项
            sys_items = sys_bar.get("items") or []
            first = sys_items[0] if sys_items else {}
            deny_modify = payload(admin.put(f"/api/menus/topbars/{sys_bar['id']}/items/", data=json.dumps({
                "items": [{"id": first.get("id"), "title": "改系统顶栏",
                           "path": first.get("path", ""), "icon": first.get("icon", "")}]
                         + [{"id": it["id"], "title": it["title"], "path": it["path"],
                             "icon": it.get("icon", "")} for it in sys_items[1:]],
            }), content_type="application/json", **auth))
            check("系统内置导航项不可修改（400）", deny_modify["code"] == 400, deny_modify["msg"])

            deny_delete_item = payload(admin.put(f"/api/menus/topbars/{sys_bar['id']}/items/", data=json.dumps({
                "items": [{"id": it["id"], "title": it["title"], "path": it["path"],
                           "icon": it.get("icon", "")} for it in sys_items[1:]],
            }), content_type="application/json", **auth))
            check("系统内置导航项不可删除（400）", deny_delete_item["code"] == 400, deny_delete_item["msg"])

            # 系统顶栏组：任何菜单项都不允许加子菜单（结构由 seed 维护）
            with_child = [{
                "id": first.get("id"), "title": first.get("title"),
                "path": first.get("path", ""), "icon": first.get("icon", ""),
                "children": [{"title": "冒烟自定义子项", "path": "/smoke/topbar-child"}],
            }] + [{"id": it["id"], "title": it["title"], "path": it["path"],
                   "icon": it.get("icon", "")} for it in sys_items[1:]]
            deny_child = payload(admin.put(f"/api/menus/topbars/{sys_bar['id']}/items/", data=json.dumps({
                "items": with_child,
            }), content_type="application/json", **auth))
            check("系统顶栏组的菜单项不可添加子菜单（400）",
                  deny_child["code"] == 400 and "不支持添加子菜单" in deny_child["msg"], deny_child["msg"])

            # 但组内仍可新增自定义一级项（只能是叶子）
            allow_leaf = payload(admin.put(f"/api/menus/topbars/{sys_bar['id']}/items/", data=json.dumps({
                "items": [{"id": it["id"], "title": it["title"], "path": it["path"],
                           "icon": it.get("icon", "")} for it in sys_items]
                         + [{"title": "冒烟一级项", "path": "/smoke/topbar-leaf"}],
            }), content_type="application/json", **auth))
            check("系统顶栏组仍可新增自定义一级项（200）", allow_leaf["code"] == 200, allow_leaf["msg"])

            # 还原：只留 seed 里的系统项，别把测试子项留在库里
            payload(admin.put(f"/api/menus/topbars/{sys_bar['id']}/items/", data=json.dumps({
                "items": [{"id": it["id"], "title": it["title"], "path": it["path"],
                           "icon": it.get("icon", "")} for it in sys_items],
            }), content_type="application/json", **auth))

            deny_del = payload(admin.delete(f"/api/menus/topbars/{sys_bar['id']}/", **auth))
            check("系统顶栏禁止删除（403）", deny_del["code"] == 403, deny_del["msg"])

        # 顶栏组导航项还原成三项：启用顶栏的模块，路由路径必须取自这里
        payload(admin.put(f"/api/menus/topbars/{topbar_id}/items/", data=json.dumps({
            "items": [
                {"title": "冒烟页", "path": "/smoke/page", "icon": "Star"},
                {"title": "冒烟页二", "path": "/smoke/page2", "icon": "Star"},
                {"title": "冒烟页三", "path": "/smoke/page3", "icon": "Star"},
            ],
        }), content_type="application/json", **auth))

        # 启用顶栏的模块：路径取顶栏组第一项（新口径，菜单不再自带任意路径）
        create_parent = payload(admin.post("/api/menus/items/", data=json.dumps({
            "name": "冒烟分组", "path": "/smoke/page", "sort": 99,
            "topbarEnabled": True, "topbarId": topbar_id,
        }), content_type="application/json", **auth))
        check("创建自定义菜单并绑定顶栏", create_parent["code"] == 200, create_parent["msg"])
        parent_id = create_parent["data"]["id"] if create_parent["code"] == 200 else ""

        if parent_id:
            bad_path = payload(admin.put(f"/api/menus/items/{parent_id}/", data=json.dumps({
                "topbarEnabled": True, "topbarId": topbar_id, "path": "/smoke/not-in-group",
            }), content_type="application/json", **auth))
            check("启用顶栏后路径必须取自顶栏组（400）",
                  bad_path["code"] == 400 and "顶栏组" in bad_path["msg"], bad_path["msg"])

            lvl2 = payload(admin.post("/api/menus/items/", data=json.dumps({
                "name": "冒烟二级", "path": "/smoke/sub", "parentId": parent_id,
            }), content_type="application/json", **auth))
            check("创建二级菜单", lvl2["code"] == 200, lvl2["msg"])
            lvl3 = payload(admin.post("/api/menus/items/", data=json.dumps({
                "name": "冒烟三级", "path": "/smoke/sub/leaf", "parentId": lvl2["data"]["id"],
            }), content_type="application/json", **auth))
            check("创建三级菜单", lvl3["code"] == 200, lvl3["msg"])
            lvl4 = payload(admin.post("/api/menus/items/", data=json.dumps({
                "name": "冒烟四级", "path": "/smoke/sub/leaf/x", "parentId": lvl3["data"]["id"],
            }), content_type="application/json", **auth))
            check("第四级被拒绝", lvl4["code"] == 400 and "3 级" in lvl4["msg"], lvl4["msg"])

            dup = payload(admin.post("/api/menus/items/", data=json.dumps({
                "name": "重复路径", "path": "/smoke/sub",
            }), content_type="application/json", **auth))
            check("重复路由被拒绝", dup["code"] == 400 and "占用" in dup["msg"], dup["msg"])

            topbar_required = payload(admin.post("/api/menus/items/", data=json.dumps({
                "name": "启用顶栏未绑定", "path": "/smoke/no-bar", "topbarEnabled": True,
            }), content_type="application/json", **auth))
            check("启用顶栏必须绑定顶栏", topbar_required["code"] == 400 and "绑定" in topbar_required["msg"],
                  topbar_required["msg"])

            # ---- 一个顶栏组只服务一个模块（顶栏内容不复用） ----
            leaf = payload(admin.post("/api/menus/items/", data=json.dumps({
                "name": "冒烟叶子", "path": "/smoke/page2",
            }), content_type="application/json", **auth))
            leaf_id = leaf["data"]["id"] if leaf["code"] == 200 else ""
            leaf2 = payload(admin.post("/api/menus/items/", data=json.dumps({
                "name": "冒烟叶子二", "path": "/smoke/leaf2",
            }), content_type="application/json", **auth))
            leaf2_id = leaf2["data"]["id"] if leaf2["code"] == 200 else ""
            # 第三个叶子：路径也在顶栏组内，用来验证「一组可以绑多个模块」
            leaf3 = payload(admin.post("/api/menus/items/", data=json.dumps({
                "name": "冒烟叶子三", "path": "/smoke/page3",
            }), content_type="application/json", **auth))
            leaf3_id = leaf3["data"]["id"] if leaf3["code"] == 200 else ""

            multi = payload(admin.put(f"/api/menus/topbars/{topbar_id}/", data=json.dumps({
                "menuIds": [leaf_id, leaf3_id],
            }), content_type="application/json", **auth))
            check("一个顶栏组可以关联多个菜单模块（200，1:n）",
                  multi["code"] == 200 and multi["data"]["menuCount"] == 2,
                  str(multi.get("data", {}).get("menuNames")))

            single = payload(admin.put(f"/api/menus/topbars/{topbar_id}/", data=json.dumps({
                "menuIds": [leaf_id],
            }), content_type="application/json", **auth))
            check("顶栏组只关联一个菜单项（200）",
                  single["code"] == 200 and single["data"]["menuCount"] == 1,
                  str(single.get("data", {}).get("menuNames")))
            check("只有被关联的菜单绑定该顶栏组",
                  payload(admin.get(f"/api/menus/items/{leaf_id}/", **auth))["data"]["topbarId"] == topbar_id
                  and not payload(admin.get(f"/api/menus/items/{leaf2_id}/", **auth))["data"]["topbarId"],
                  "菜单侧 payload")

            taken = payload(admin.put(f"/api/menus/items/{leaf3_id}/", data=json.dumps({
                "topbarEnabled": True, "topbarId": topbar_id, "path": "/smoke/page3",
            }), content_type="application/json", **auth))
            bars_after_share = payload(admin.get("/api/menus/topbars/", **auth))["data"]["list"]
            bar_after_share = next((b for b in bars_after_share if b["id"] == topbar_id), {})
            check("已被关联的顶栏组仍可共享给别的模块（200，1:n）",
                  taken["code"] == 200
                  and set(bar_after_share.get("menuIds") or []) == {leaf_id, leaf3_id},
                  f'{taken.get("msg")} / {bar_after_share.get("menuIds")}')
            # 还原：顶栏组重新只关联叶子一，后面的用例继续用它
            payload(admin.put(f"/api/menus/topbars/{topbar_id}/", data=json.dumps({
                "menuIds": [leaf_id],
            }), content_type="application/json", **auth))

            leaf2_boot = payload(admin.get("/api/menus/bootstrap/", **auth))["data"]
            leaf2_node = next((n for n in walk_nodes(leaf2_boot["menus"]) if n["name"] == "冒烟叶子二"), None)
            check("未关联顶栏组的菜单不展示顶栏",
                  bool(leaf2_node) and leaf2_node["topbarId"] == "",
                  str(leaf2_node and leaf2_node.get("topbarId")))

            # 节点不允许关联顶栏组
            node_bind = payload(admin.put(f"/api/menus/topbars/{topbar_id}/", data=json.dumps({
                "menuIds": [parent_id],
            }), content_type="application/json", **auth))
            check("分组节点不能关联顶栏组（400）",
                  node_bind["code"] == 400 and "节点" in node_bind["msg"], node_bind["msg"])
            # 节点不允许启用顶栏
            node_enable = payload(admin.put(f"/api/menus/items/{parent_id}/", data=json.dumps({
                "topbarEnabled": True, "topbarId": topbar_id,
            }), content_type="application/json", **auth))
            check("分组节点不能启用顶栏（400）",
                  node_enable["code"] == 400 and "节点" in node_enable["msg"], node_enable["msg"])
            # 加了子项的菜单自动收掉顶栏
            parent_now = payload(admin.get(f"/api/menus/items/{parent_id}/", **auth))["data"]
            check("菜单加子项变成节点后自动解绑顶栏",
                  parent_now["topbarEnabled"] is False and not parent_now["topbarId"],
                  str(parent_now.get("topbarId")))

            # 关闭启用：保留关联、只是不展示
            off = payload(admin.put(f"/api/menus/items/{leaf_id}/", data=json.dumps({
                "topbarEnabled": False,
            }), content_type="application/json", **auth))
            check("关闭启用后仍保留关联", off["code"] == 200, off["msg"])
            bar_after = payload(admin.get(f"/api/menus/topbars/{topbar_id}/", **auth))["data"]
            check("组侧仍列出该菜单（标注未启用）",
                  leaf_id in bar_after["menuIds"], str(bar_after.get("menuNames")))
            boot_off = payload(admin.get("/api/menus/bootstrap/", **auth))["data"]
            off_node = next((n for n in walk_nodes(boot_off["menus"]) if n["name"] == "冒烟叶子"), None)
            check("关闭启用后页面不再展示顶栏",
                  bool(off_node) and off_node["topbarId"] == "", str(off_node and off_node.get("topbarId")))

            # 通道隔离：自定义侧边栏不能绑系统顶栏（反之亦然）
            if sys_bar:
                cross = payload(admin.post("/api/menus/items/", data=json.dumps({
                    "name": "跨通道绑定", "path": "/smoke/cross", "topbarEnabled": True,
                    "topbarId": sys_bar["id"],
                }), content_type="application/json", **auth))
                check("自定义侧边栏不能绑系统顶栏（400）",
                      cross["code"] == 400 and "系统顶栏" in cross["msg"], cross["msg"])
                cross_put = payload(admin.put(f"/api/menus/items/{leaf_id}/", data=json.dumps({
                    "topbarEnabled": True, "topbarId": sys_bar["id"],
                }), content_type="application/json", **auth))
                check("编辑时同样拦跨通道绑定（400）",
                      cross_put["code"] == 400 and "系统顶栏" in cross_put["msg"], cross_put["msg"])

            deleted = payload(admin.delete(f"/api/menus/items/{parent_id}/", **auth))
            check("级联删除子树", deleted["code"] == 200 and deleted["data"]["deleted"] == 3,
                  str(deleted.get("data")))
            for mid in (leaf_id, leaf2_id, leaf3_id):
                if mid:
                    admin.delete(f"/api/menus/items/{mid}/", **auth)
            # 冒烟用的顶栏组也删掉，别在库里留垃圾
            admin.delete(f"/api/menus/topbars/{topbar_id}/", **auth)

    # ---- 企业信息 ---------------------------------------------------------
    print("\n== 6. 企业信息 ==")
    ent_list = payload(admin.get("/api/enterprises/", **auth))
    check("企业列表可读", ent_list["code"] == 200 and len(ent_list["data"]["list"]) >= 1,
          str(len(ent_list.get("data", {}).get("list", []))))
    check("返回当前绑定企业", bool(ent_list["data"]["currentId"]), ent_list["data"].get("currentCode", ""))

    created_ent = payload(admin.post("/api/enterprises/", data=json.dumps({
        "code": "ENT-SMOKE", "name": "冒烟测试企业", "phone": "0760-00000000",
        "legalPerson": "张三", "address": "测试地址", "isMain": False,
    }), content_type="application/json", **auth))
    if created_ent["code"] == 400 and "已存在" in created_ent["msg"]:
        ents = payload(admin.get("/api/enterprises/?keyword=ENT-SMOKE", **auth))["data"]["list"]
        ent_id = ents[0]["id"]
        created_ent = {"code": 200, "msg": "已存在，复用"}
    else:
        ent_id = created_ent.get("data", {}).get("id", "")
    check("新建企业成功", created_ent["code"] == 200 and bool(ent_id), created_ent["msg"])

    updated_ent = payload(admin.put(f"/api/enterprises/{ent_id}/", data=json.dumps({
        "name": "冒烟测试企业（已改）", "email": "ent@example.com",
    }), content_type="application/json", **auth))
    check("编辑企业信息", updated_ent["code"] == 200 and updated_ent["data"]["name"].endswith("（已改）"),
          updated_ent.get("data", {}).get("name", ""))

    dup_ent = payload(admin.post("/api/enterprises/", data=json.dumps({
        "code": "ENT-SMOKE", "name": "重复编号",
    }), content_type="application/json", **auth))
    check("企业编号重复被拒绝", dup_ent["code"] == 400 and "已存在" in dup_ent["msg"], dup_ent["msg"])

    bound = payload(admin.put("/api/enterprises/bind/", data=json.dumps({"enterpriseId": ent_id}),
                              content_type="application/json", **auth))
    check("绑定当前用户到企业", bound["code"] == 200 and bound["data"]["user"]["enterpriseId"] == "ENT-SMOKE",
          bound.get("data", {}).get("user", {}).get("enterpriseId", ""))

    # 普通用户：只看到自己绑定的企业，且不能改
    user_ents = payload(client.get("/api/enterprises/", **user_auth))
    check("普通用户只看到自己绑定的企业", user_ents["code"] == 200 and len(user_ents["data"]["list"]) == 1,
          str(len(user_ents.get("data", {}).get("list", []))))
    check("普通用户无编辑权限", user_ents["data"]["canEdit"] is False, str(user_ents["data"].get("canEdit")))

    deny_edit = payload(client.put(f"/api/enterprises/{ent_id}/", data=json.dumps({"name": "越权"}),
                                   content_type="application/json", **user_auth))
    check("普通用户编辑企业被拒（403）", deny_edit["code"] == 403, str(deny_edit["code"]))
    deny_bind = payload(client.put("/api/enterprises/bind/", data=json.dumps({"enterpriseId": ent_id}),
                                   content_type="application/json", **user_auth))
    check("普通用户切换绑定被拒（403）", deny_bind["code"] == 403, str(deny_bind["code"]))

    in_use = payload(admin.delete(f"/api/enterprises/{ent_id}/", **auth))
    check("有用户绑定的企业不能删除", in_use["code"] == 400 and "用户" in in_use["msg"], in_use["msg"])

    # 新规则：建号的企业归属 = 操作人**当前所在企业**（不再接受前端指定）。
    # 前面把超管绑到了 ENT-SMOKE 做越权测试，这里切回示例企业，
    # 下面创建的管理员才会落在 ERP-DEMO（6.2 起的断言都按这个编号写）。
    all_ents = payload(admin.get("/api/enterprises/", **auth)).get("data", {}).get("list", [])
    demo_id = next((item["id"] for item in all_ents if item.get("code") == "ERP-DEMO"), None)
    back_demo = payload(admin.put("/api/enterprises/bind/", data=json.dumps({"enterpriseId": demo_id}),
                                  content_type="application/json", **auth))
    check("切回示例企业（供后续建号使用）", back_demo["code"] == 200,
          str(back_demo.get("msg", "")))

    # ---- 管理员（非超管）只能改自己绑定的企业 -------------------------------
    print("\n== 6.1 管理员企业权限 ==")
    mgr_user = {
        "username": "smoke_mgr", "nickname": "冒烟管理员", "enterpriseId": "ERP-DEMO",
        "password": "Smoke123456", "confirmPassword": "Smoke123456",
    }
    mgr_created = payload(admin.post("/api/auth/users/", data=json.dumps(mgr_user),
                                     content_type="application/json", **auth))
    mgr_id = mgr_created.get("data", {}).get("id", "")
    if not mgr_id:
        found = payload(admin.get("/api/auth/users/?keyword=smoke_mgr", **auth))["data"]["list"]
        mgr_id = found[0]["id"] if found else ""
    # 提权为管理员（只有超管能改角色）
    payload(admin.put(f"/api/auth/users/{mgr_id}/role/", data=json.dumps({"role": "admin"}),
                      content_type="application/json", **auth))

    mgr = Client()
    cid, code = fetch_captcha(mgr)
    mgr_login = payload(mgr.post("/api/auth/login/", data=json.dumps({
        "username": "smoke_mgr", "password": "Smoke123456", "captchaId": cid, "captchaCode": code,
    }), content_type="application/json"))
    mgr_auth = {"HTTP_AUTHORIZATION": f"Bearer {mgr_login['data']['accessToken']}"}

    mgr_list = payload(mgr.get("/api/enterprises/", **mgr_auth))
    check("管理员只看到自己绑定的企业", len(mgr_list["data"]["list"]) == 1,
          str(len(mgr_list["data"]["list"])))
    check("管理员无新建权限标记（canCreate=false）", mgr_list["data"]["canCreate"] is False)
    check("管理员有编辑权限标记（canEdit=true）", mgr_list["data"]["canEdit"] is True)

    mgr_create = payload(mgr.post("/api/enterprises/", data=json.dumps({"code": "ENT-MGR", "name": "管理员建的企业"}),
                                  content_type="application/json", **mgr_auth))
    check("管理员新建企业被拒（403）", mgr_create["code"] == 403, str(mgr_create["code"]))

    own_id = mgr_list["data"]["currentId"]
    mgr_edit_own = payload(mgr.put(f"/api/enterprises/{own_id}/", data=json.dumps({
        "remark": "管理员维护的备注", "code": "MGR-CODE",
    }), content_type="application/json", **mgr_auth))
    check("管理员可编辑自己绑定的企业", mgr_edit_own["code"] == 200, mgr_edit_own["msg"])
    # 编号已放开：管理员改自己企业的编号会生效（并级联账号/角色/菜单/部门的归属）
    check("管理员可改自己企业的编号", mgr_edit_own["data"]["code"] == "MGR-CODE",
          mgr_edit_own["data"].get("code", ""))
    mgr_own_after = payload(mgr.get("/api/enterprises/", **mgr_auth))
    check("改编号后管理员归属跟着走", mgr_own_after["data"]["currentCode"] == "MGR-CODE",
          mgr_own_after["data"].get("currentCode", ""))
    # 改回 ERP-DEMO：后面 6.2 起的用例都按这个编号断言
    mgr_code_back = payload(mgr.put(f"/api/enterprises/{own_id}/", data=json.dumps({
        "code": "ERP-DEMO",
    }), content_type="application/json", **mgr_auth))
    check("管理员把编号改回来", mgr_code_back["code"] == 200 and
          mgr_code_back["data"]["code"] == "ERP-DEMO",
          mgr_code_back["data"].get("code", mgr_code_back["msg"]))

    mgr_edit_other = payload(mgr.put(f"/api/enterprises/{ent_id}/", data=json.dumps({"name": "越权改"}),
                                     content_type="application/json", **mgr_auth))
    check("管理员改不了别家企业（403）", mgr_edit_other["code"] == 403, str(mgr_edit_other["code"]))

    mgr_delete = payload(mgr.delete(f"/api/enterprises/{ent_id}/", **mgr_auth))
    check("管理员删除企业被拒（403）", mgr_delete["code"] == 403, str(mgr_delete["code"]))

    mgr_bind = payload(mgr.put("/api/enterprises/bind/", data=json.dumps({"enterpriseId": ent_id}),
                               content_type="application/json", **mgr_auth))
    check("管理员切换绑定被拒（403）", mgr_bind["code"] == 403, str(mgr_bind["code"]))

    # ---- 建号：权限与企业归属 ------------------------------------------------
    print("\n== 6.2 建号权限与企业归属 ==")
    base_sub = {
        "nickname": "下属账号",
        "password": "Smoke123456",
        "confirmPassword": "Smoke123456",
    }

    # 建号传的是「企业编号」而不是主键，这里先取出来
    ent_code = payload(admin.get(f"/api/enterprises/{ent_id}/", **auth)).get("data", {}).get("code", "")

    # 管理员建号：前端不传企业，也要自动落到自己企业
    sub = dict(base_sub, username="smoke_sub")
    sub_created = payload(mgr.post("/api/auth/users/", data=json.dumps(sub),
                                   content_type="application/json", **mgr_auth))
    check("管理员建号成功", sub_created["code"] == 200, sub_created["msg"])
    check("管理员建号默认权限为普通用户",
          sub_created.get("data", {}).get("role") == "user",
          str(sub_created.get("data", {}).get("role")))
    check("管理员建号自动绑定自己企业",
          sub_created.get("data", {}).get("enterpriseId") == "ERP-DEMO",
          str(sub_created.get("data", {}).get("enterpriseId")))

    # 第 79 轮起：既没有角色、也不是管理员的账号默认只可见「首页 / 个人中心」。
    # 下面几节要验证「普通用户按可见性过滤菜单 + 可读基础资料」，所以给它一个
    # menuScope=all 的角色（等价于改造前「普通用户看全部可见菜单」的行为）。
    smoke_role_id = ensure_readonly_role(mgr, mgr_auth, "smoke_role")
    check("建号同时准备只读角色（菜单不限制）", bool(smoke_role_id), smoke_role_id)
    if smoke_role_id and sub_created.get("data", {}).get("id"):
        bound = payload(mgr.put(f"/api/auth/users/{sub_created['data']['id']}/",
                                data=json.dumps({"roleId": smoke_role_id}),
                                content_type="application/json", **mgr_auth))
        check("普通用户已绑定该角色", bound["code"] == 200, bound.get("msg", ""))

    # 管理员强行传别家企业编号 → 被服务端忽略
    override = dict(base_sub, username="smoke_sub2", enterpriseId=ent_code, role="admin")
    over_created = payload(mgr.post("/api/auth/users/", data=json.dumps(override),
                                    content_type="application/json", **mgr_auth))
    check("管理员可分配「管理员」权限",
          over_created.get("data", {}).get("role") == "admin",
          str(over_created.get("data", {}).get("role")))
    check("管理员传别家企业被忽略",
          over_created.get("data", {}).get("enterpriseId") == "ERP-DEMO",
          str(over_created.get("data", {}).get("enterpriseId")))

    super_role = dict(base_sub, username="smoke_sub3", role="superuser")
    deny_super = payload(mgr.post("/api/auth/users/", data=json.dumps(super_role),
                                  content_type="application/json", **mgr_auth))
    check("建号不能分配超级用户（400）", deny_super["code"] == 400, deny_super["msg"])

    # 超级管理员：同样自动归属「当前绑定的企业」（前面已经把 admin 绑到 ENT-SMOKE）
    me = payload(admin.get("/api/auth/profile/", **auth))
    current_ent = me.get("data", {}).get("enterpriseId", "")

    sup_auto = payload(admin.post("/api/auth/users/", data=json.dumps(dict(base_sub, username="smoke_sup1")),
                                  content_type="application/json", **auth))
    check("超级管理员建号自动归属当前企业",
          sup_auto["code"] == 200 and sup_auto["data"]["enterpriseId"] == current_ent,
          f"{sup_auto.get('data', {}).get('enterpriseId')} vs {current_ent}")

    sup_ignore = payload(admin.post("/api/auth/users/",
                                    data=json.dumps(dict(base_sub, username="smoke_sup2",
                                                         enterpriseId="NOT-EXIST")),
                                    content_type="application/json", **auth))
    check("超级管理员传别家 / 不存在的企业也被忽略",
          sup_ignore["code"] == 200 and sup_ignore["data"]["enterpriseId"] == current_ent,
          f"{sup_ignore.get('data', {}).get('enterpriseId')} vs {current_ent}")

    sup_ok = payload(admin.post("/api/auth/users/",
                                data=json.dumps(dict(base_sub, username="smoke_sup3",
                                                     enterpriseId=ent_code, role="admin")),
                                content_type="application/json", **auth))
    check("超级管理员可分配权限，企业仍取当前企业",
          sup_ok["code"] == 200
          and sup_ok["data"]["enterpriseId"] == current_ent
          and sup_ok["data"]["role"] == "admin",
          f"{sup_ok.get('data', {}).get('enterpriseId')}/{sup_ok.get('data', {}).get('role')}")

    # ---- 普通用户看不到「系统管理」整块 --------------------------------------
    sub_client = Client()
    cid, code = fetch_captcha(sub_client)
    sub_login = payload(sub_client.post("/api/auth/login/", data=json.dumps({
        "username": "smoke_sub", "password": "Smoke123456", "captchaId": cid, "captchaCode": code,
    }), content_type="application/json"))
    if sub_login["code"] == 200:
        sub_auth = {"HTTP_AUTHORIZATION": f"Bearer {sub_login['data']['accessToken']}"}
        sub_boot = payload(sub_client.get("/api/menus/bootstrap/", **sub_auth))
        sub_menus = sub_boot["data"]["menus"]
        check("普通用户侧边栏没有「系统管理」分组",
              all(node["name"] != "系统管理" for node in sub_menus),
              "/".join(node["name"] for node in sub_menus))
        flat = [p for node in sub_menus for p in menu_paths(node)]
        # 部门 / 员工挂在「基础资料」下（对所有人可见），其余 /system 页面仍只在系统管理里（仅管理员）
        admin_only = {"/system/menu", "/system/user", "/system/role", "/system/enterprise"}
        check("普通用户能看到基础资料下的部门 / 员工",
              {"/system/department", "/system/employee"} <= set(flat), str(flat))
        check("普通用户看不到系统管理下的其它页面",
              not (set(flat) & admin_only), str(sorted(set(flat) & admin_only)))
        deny_sys = payload(sub_client.get("/api/auth/users/", **sub_auth))
        check("普通用户访问用户管理接口被拒（403）", deny_sys["code"] == 403, str(deny_sys["code"]))
    else:
        check("普通用户登录（用于菜单可见性校验）", False, sub_login["msg"])

    # =========================================================================
    print("\n== 6.3 角色管理（权限项与角色共用一张表） ==")

    role_list = payload(admin.get("/api/roles/", **auth))
    perm_rows = [r for r in role_list.get("data", {}).get("list", []) if r["kind"] == "permission"]
    check("角色接口可用", role_list["code"] == 200, role_list["msg"])
    check("内置三条权限项（超级管理员/管理员/普通用户）",
          sorted(r["code"] for r in perm_rows) == ["admin", "superuser", "user"],
          str([r["code"] for r in perm_rows]))
    check("权限项是内置的（builtin=True）", all(r["builtin"] for r in perm_rows))
    check("超级管理员改名生效",
          any(r["code"] == "superuser" and r["name"] == "超级管理员" for r in perm_rows),
          str([r["name"] for r in perm_rows]))

    created_role = payload(admin.post("/api/roles/", data=json.dumps({"name": "冒烟角色", "description": "smoke"}),
                                      content_type="application/json", **auth))
    role_id = created_role.get("data", {}).get("id", "")
    check("新增自定义角色", created_role["code"] == 200 and created_role["data"]["kind"] == "role",
          created_role["msg"])
    check("角色编码自动生成", (created_role.get("data", {}).get("code") or "").startswith("role_"),
          str(created_role.get("data", {}).get("code")))

    dup_role = payload(admin.post("/api/roles/", data=json.dumps({"name": "冒烟角色"}),
                                  content_type="application/json", **auth))
    check("同名角色被拒（400）", dup_role["code"] == 400, dup_role["msg"])

    only_roles = payload(admin.get("/api/roles/?kind=role", **auth))
    check("?kind=role 只返回自定义角色",
          all(r["kind"] == "role" for r in only_roles["data"]["list"]),
          str([r["kind"] for r in only_roles["data"]["list"]]))
    only_perms = payload(admin.get("/api/roles/?kind=permission", **auth))
    check("?kind=permission 只返回权限项",
          len(only_perms["data"]["list"]) == 3 and all(r["kind"] == "permission" for r in only_perms["data"]["list"]),
          str(len(only_perms["data"]["list"])))

    # 权限项不能被当成「角色」绑定到用户
    perm_id = perm_rows[0]["id"] if perm_rows else ""
    bad_bind = payload(admin.post("/api/auth/users/",
                                  data=json.dumps(dict(base_sub, username="smoke_role_bad",
                                                       enterpriseId=ent_code, roleId=perm_id)),
                                  content_type="application/json", **auth))
    check("权限项不能当角色绑给用户（400）", bad_bind["code"] == 400, bad_bind["msg"])

    # 建号时直接指定角色
    with_role = payload(admin.post("/api/auth/users/",
                                   data=json.dumps(dict(base_sub, username="smoke_role_user",
                                                        enterpriseId=ent_code, roleId=role_id)),
                                   content_type="application/json", **auth))
    check("建号可指定角色", with_role["code"] == 200 and with_role["data"]["roleName"] == "冒烟角色",
          f"{with_role.get('data', {}).get('roleId')}/{with_role.get('data', {}).get('roleName')}")
    check("建号指定角色不影响权限", with_role.get("data", {}).get("role") == "user",
          str(with_role.get("data", {}).get("role")))
    role_user_id = with_role.get("data", {}).get("id", "")

    # 角色被占用时不允许删除
    busy_delete = payload(admin.delete(f"/api/roles/{role_id}/", **auth))
    check("角色有用户占用时不可删除（400）", busy_delete["code"] == 400, busy_delete["msg"])

    # 清空用户角色后可以删
    clear = payload(admin.put(f"/api/auth/users/{role_user_id}/custom-role/",
                              data=json.dumps({"roleId": ""}), content_type="application/json", **auth))
    check("可以清空用户角色", clear["code"] == 200 and clear["data"]["roleName"] == "",
          clear["msg"])

    free_delete = payload(admin.delete(f"/api/roles/{role_id}/", **auth))
    check("角色空闲时可以删除", free_delete["code"] == 200, free_delete["msg"])

    builtin_edit = payload(admin.put(f"/api/roles/{perm_id}/", data=json.dumps({"name": "改名试试"}),
                                     content_type="application/json", **auth))
    check("内置权限项不可修改（400）", builtin_edit["code"] == 400, builtin_edit["msg"])
    builtin_delete = payload(admin.delete(f"/api/roles/{perm_id}/", **auth))
    check("内置权限项不可删除（400）", builtin_delete["code"] == 400, builtin_delete["msg"])

    if sub_login["code"] == 200:
        deny_roles = payload(sub_client.get("/api/roles/", **sub_auth))
        check("普通用户访问角色接口被拒（403）", deny_roles["code"] == 403, str(deny_roles["code"]))

    # =========================================================================
    print("\n== 6.4 部门管理（dbo.department，34 列） ==")

    from apps.departments.models import Department as _Department

    _Department.objects.filter(number__startswith="SMOKE-").delete()

    dept_list = payload(admin.get("/api/departments/", **auth))
    check("部门列表接口可用", dept_list["code"] == 200, dept_list["msg"])
    check("状态下拉来自后端（正常/禁用）",
          [x["value"] for x in dept_list["data"].get("states", [])] == ["1", "d"],
          str(dept_list["data"].get("states")))

    created = payload(admin.post("/api/departments/", data=json.dumps({
        "number": "SMOKE-D01", "name": "冒烟部门甲", "var1": "备用值1", "num1": "12.340000",
    }), content_type="application/json", **auth))
    dept_id = created.get("data", {}).get("id")
    check("新增部门", created["code"] == 200 and isinstance(dept_id, int), created["msg"])
    check("主键是取号生成的 int", isinstance(dept_id, int) and dept_id > 0, str(dept_id))
    check("默认状态 FState='1'", created.get("data", {}).get("state") == "1",
          str(created.get("data", {}).get("state")))
    check("默认创建人 FBiller=0", created.get("data", {}).get("biller") == 0,
          str(created.get("data", {}).get("biller")))
    check("创建日期默认取当前时间", bool(created.get("data", {}).get("billDate")),
          str(created.get("data", {}).get("billDate")))
    check("审核日期默认为空", created.get("data", {}).get("checkDate") == "",
          str(created.get("data", {}).get("checkDate")))

    # 落库列名必须与表一致：直接读原始列，确认 var1 → Fvar1、num1 → Fnum1
    from django.db import connection as _conn

    with _conn.cursor() as _cursor:
        _cursor.execute(
            "SELECT Number, Name, Fvar1, Fnum1, FState FROM dbo.department WHERE id = %s", [dept_id]
        )
        raw = _cursor.fetchone()
    check("数据写入正确的列（Number/Name/Fvar1/Fnum1/FState）",
          raw is not None and raw[0] == "SMOKE-D01" and raw[1] == "冒烟部门甲"
          and raw[2] == "备用值1" and str(raw[3]) == "12.340000" and raw[4] == "1",
          str(raw))

    dup_number = payload(admin.post("/api/departments/", data=json.dumps({
        "number": "SMOKE-D01", "name": "冒烟部门乙"}),
        content_type="application/json", **auth))
    check("编号重复被拒（400）", dup_number["code"] == 400, dup_number["msg"])

    dup_name = payload(admin.post("/api/departments/", data=json.dumps({
        "number": "SMOKE-D02", "name": "冒烟部门甲"}),
        content_type="application/json", **auth))
    check("名称重复被拒（400）", dup_name["code"] == 400, dup_name["msg"])

    too_long = payload(admin.post("/api/departments/", data=json.dumps({
        "number": "SMOKE-D03", "name": "超长" + "x" * 60}),
        content_type="application/json", **auth))
    check("名称超过 nvarchar(50) 被拒（400）", too_long["code"] == 400, too_long["msg"])

    bad_state = payload(admin.post("/api/departments/", data=json.dumps({
        "number": "SMOKE-D04", "name": "状态非法", "state": "x"}),
        content_type="application/json", **auth))
    check("状态只能是 1/d（400）", bad_state["code"] == 400, bad_state["msg"])

    bad_num = payload(admin.post("/api/departments/", data=json.dumps({
        "number": "SMOKE-D05", "name": "小数越界", "num1": "1.1234567"}),
        content_type="application/json", **auth))
    check("备用数值超过 6 位小数被拒（400）", bad_num["code"] == 400, bad_num["msg"])

    updated = payload(admin.put(f"/api/departments/{dept_id}/", data=json.dumps({
        "name": "冒烟部门甲（改）", "state": "d", "checker": 7, "checkDate": "2026-11-02 10:00:00",
        "var2": "备用值2"}),
        content_type="application/json", **auth))
    check("修改部门", updated["code"] == 200 and updated["data"]["name"] == "冒烟部门甲（改）",
          updated["msg"])
    check("改成禁用后 FState='d'", updated["data"]["state"] == "d", str(updated["data"]["state"]))
    # 审核人 / 审核日期已从表单下线：请求里带了也不报错、不落库
    check("编辑忽略审核人/审核日期（旧调用方不报错）",
          updated["data"]["checker"] == 0 and updated["data"]["checkDate"] == "",
          f'{updated["data"]["checker"]}/{updated["data"]["checkDate"]}')
    check("部分字段更新不清空其它列", updated["data"]["var1"] == "备用值1",
          str(updated["data"]["var1"]))

    # 创建人建过档之后，编辑接口即使传 creator 也不生效（前端该字段也置灰）
    keep_creator = payload(admin.put(f"/api/departments/{dept_id}/", data=json.dumps({
        "creator": "demo"}),
        content_type="application/json", **auth))
    check("编辑不接受创建人改动（200 且值不变）",
          keep_creator["code"] == 200 and keep_creator["data"]["biller"] == 0,
          f'{keep_creator["code"]}/{keep_creator.get("data", {}).get("biller")}')

    filtered = payload(admin.get("/api/departments/?state=d&keyword=SMOKE-D01", **auth))
    check("按状态 + 关键字筛选", filtered["code"] == 200 and
          any(x["id"] == dept_id for x in filtered["data"]["list"]),
          str(filtered["data"].get("total")))

    if sub_login["code"] == 200:
        # 部门已挪到「基础资料」（对所有人可见）：普通用户可读，但写仍需角色权限位
        sub_dept_read = payload(sub_client.get("/api/departments/", **sub_auth))
        check("普通用户可读部门列表（基础资料对所有人可见）",
              sub_dept_read["code"] == 200, str(sub_dept_read["code"]))
        sub_dept_write = payload(sub_client.post("/api/departments/", data=json.dumps(
            {"number": "SMOKE-SUB-1", "name": "越权部门"}), content_type="application/json", **sub_auth))
        check("普通用户写部门被拒（403）", sub_dept_write["code"] == 403, str(sub_dept_write["code"]))

    removed = payload(admin.delete(f"/api/departments/{dept_id}/", **auth))
    check("删除部门", removed["code"] == 200, removed["msg"])
    gone = payload(admin.get(f"/api/departments/{dept_id}/", **auth))
    check("删除后再查返回 404", gone["code"] == 404, str(gone["code"]))
    _Department.objects.filter(number__startswith="SMOKE-").delete()

    # =========================================================================
    print("\n== 6.5 角色 × 侧边栏菜单项绑定 ==")

    from apps.accounts.models import Role as _Role
    from apps.menus.models import Menu as _Menu
    from apps.menus.models import RoleMenu as _RoleMenu

    _RoleMenu.objects.filter(role__name__startswith="冒烟角色菜单").delete()
    _Role.objects.filter(name__startswith="冒烟角色菜单").delete()
    _Menu.objects.filter(name__startswith="冒烟").delete()
    from apps.accounts.models import User as _SectionUserForRm

    purge_users("smoke_rm")

    roles_res = payload(admin.get("/api/roles/", **auth))
    options = roles_res["data"].get("menuOptions") or []
    check("角色接口返回「可见菜单项」候选", len(options) > 0, str(len(options)))
    check("候选里都是可跳转菜单（有 path）",
          all((o.get("path") or "").strip() for o in options),
          str([o["name"] for o in options if not o.get("path")]))

    # 分组节点（有子项、无 path）不能出现在候选里
    tree_res = payload(admin.get("/api/menus/tree/", **auth))
    group_names = set()

    def _collect_groups(nodes):
        for node in nodes:
            if node.get("children"):
                group_names.add(node["name"])
                _collect_groups(node["children"])

    _collect_groups(tree_res["data"]["tree"])
    check("候选里不含分组节点",
          not (group_names & {o["name"] for o in options}),
          str(group_names & {o["name"] for o in options}))

    dashboard = _Menu.objects.filter(path="/dashboard", menu_type="system").first()
    profile_menu = _Menu.objects.filter(path="/profile", menu_type="system").first()

    # 自己造一组「分组 + 子页」，保证父子关系与所属企业都可控（不依赖演示数据）
    rm_suffix = str(int(time.time()))[-6:]
    # 注意：接口不允许直接建「空分组」（叶子必须填路由），
    # 所以先建成叶子，再给它加子项 —— 加完自动变节点，这正是真实使用路径
    rm_group = payload(admin.post("/api/menus/items/", data=json.dumps({
        "name": f"冒烟分组{rm_suffix}", "path": f"/qa/rm-{rm_suffix}-p",
        "component": "demo-placeholder",
    }), content_type="application/json", **auth))
    rm_group_id = rm_group.get("data", {}).get("id", "")
    rm_child = payload(admin.post("/api/menus/items/", data=json.dumps({
        "name": f"冒烟子页{rm_suffix}", "path": f"/qa/rm-{rm_suffix}",
        "component": "demo-placeholder", "parentId": rm_group_id,
    }), content_type="application/json", **auth))
    rm_child_id = rm_child.get("data", {}).get("id", "")
    rm_child_path = f"/qa/rm-{rm_suffix}"
    check("准备分组 + 子页（用于验证祖先补全）", bool(rm_group_id) and bool(rm_child_id),
          rm_child.get("msg", ""))

    # 建一个绑了「工作台 + 子页」的角色
    created_role = payload(admin.post("/api/roles/", data=json.dumps({
        "name": "冒烟角色菜单A", "description": "绑定两个菜单",
        "menuIds": [dashboard.id, rm_child_id, rm_child_id],  # 故意重复，验证去重
    }), content_type="application/json", **auth))
    role_a_id = created_role.get("data", {}).get("id", "")
    check("新建角色可同时写入可见菜单项", created_role["code"] == 200 and bool(role_a_id),
          created_role["msg"])

    listed = next((r for r in payload(admin.get("/api/roles/", **auth))["data"]["list"]
                   if r["id"] == role_a_id), None)
    expected_ids = sorted([dashboard.id, profile_menu.id, rm_child_id])
    check("列表回显 menuIds（重复 id 被去重，并补上固定可见项）",
          listed is not None and sorted(listed.get("menuIds") or []) == expected_ids,
          str(listed and listed.get("menuIds")))
    check("回显带 menuCount", (listed or {}).get("menuCount") == 3, str((listed or {}).get("menuCount")))

    # 编辑：改成只绑「表单示例」
    updated_role = payload(admin.put(f"/api/roles/{role_a_id}/", data=json.dumps({
        "menuIds": [rm_child_id]}), content_type="application/json", **auth))
    check("编辑角色可更新可见菜单项", updated_role["code"] == 200, updated_role["msg"])
    check("更新后绑定 = 所选 1 条 + 固定可见 2 条",
          _RoleMenu.objects.filter(role_id=role_a_id).count() == 3,
          str(_RoleMenu.objects.filter(role_id=role_a_id).count()))

    bad_ids = payload(admin.put(f"/api/roles/{role_a_id}/", data=json.dumps({
        "menuIds": [rm_child_id, "not-exist-menu"]}), content_type="application/json", **auth))
    check("不可绑定的菜单 id 被拒（400）", bad_ids["code"] == 400, bad_ids["msg"])

    # 唯一约束：绕过接口直接插重复，库上必须拦住
    dup_blocked = False
    try:
        from django.db import IntegrityError, transaction as _tx
        with _tx.atomic():
            _RoleMenu.objects.create(role_id=role_a_id, menu_id=rm_child_id)
        _RoleMenu.objects.filter(role_id=role_a_id, menu_id=rm_child_id).delete()
    except IntegrityError:
        dup_blocked = True
    check("数据库层拦截重复绑定（UQ_ROLE_MENU）", dup_blocked, "重复插入未报错")

    # 建一个绑该角色的普通用户，看侧边栏是否被过滤
    rm_user = payload(admin.post("/api/auth/users/", data=json.dumps(dict(
        base_sub, username="smoke_rm_user", enterpriseId=ent_code, roleId=role_a_id)),
        content_type="application/json", **auth))
    check("建号可绑定角色", rm_user["code"] == 200 and rm_user["data"]["roleName"] == "冒烟角色菜单A",
          rm_user["msg"])

    rm_client = Client()
    cid, code = fetch_captcha(rm_client)
    rm_login = payload(rm_client.post("/api/auth/login/", data=json.dumps({
        "username": "smoke_rm_user", "password": base_sub["password"],
        "captchaId": cid, "captchaCode": code,
    }), content_type="application/json"))
    if rm_login["code"] == 200:
        rm_auth = {"HTTP_AUTHORIZATION": f"Bearer {rm_login['data']['accessToken']}"}
        rm_boot = payload(rm_client.get("/api/menus/bootstrap/", **rm_auth))["data"]
        rm_paths = [p for node in rm_boot["menus"] for p in menu_paths(node)]
        check("普通用户侧边栏 = 角色绑定的菜单 + 固定可见项",
              rm_child_path in rm_paths and "/dashboard" in rm_paths and "/profile" in rm_paths,
              str(rm_paths))
        check("未绑定的菜单仍然不下发（示例/报表）",
              "/demo/form" not in rm_paths and "/report/sales" not in rm_paths,
              str(rm_paths))
        check("父分组因有可见子项而保留",
              any(node["name"] == f"冒烟分组{rm_suffix}" for node in rm_boot["menus"]),
              "/".join(node["name"] for node in rm_boot["menus"]))
        check("默认路径落在可见菜单上",
              rm_boot["defaultPath"] in rm_paths,
              f'{rm_boot["defaultPath"]} in {rm_paths}')
        blocked = (rm_boot["roleScope"]["blockedPaths"] or [])
        check("被过滤掉的菜单进入 blockedPaths",
              "/demo/form" in blocked and "/system/user" in blocked,
              str(blocked))
        check("固定可见项不算被挡（工作台/个人中心不在 blockedPaths）",
              "/dashboard" not in blocked and "/profile" not in blocked,
              str(blocked))
        check("roleScope 标记受限且带角色名",
              rm_boot["roleScope"]["restricted"] is True
              and rm_boot["roleScope"]["roleName"] == "冒烟角色菜单A",
              str(rm_boot["roleScope"]))

        # 「仅管理员可见」的菜单不可授权：候选里没有它，接口也会明确拒绝
        enterprise_menu = _Menu.objects.filter(path="/system/enterprise", menu_type="system").first()
        deny_grant = payload(admin.put(f"/api/roles/{role_a_id}/", data=json.dumps(
            {"menuScope": "custom", "menuIds": [enterprise_menu.id]}),
            content_type="application/json", **auth))
        check("仅管理员可见的菜单不能授权给角色（400）",
              deny_grant["code"] == 400, deny_grant["msg"])
        candidates = payload(admin.get("/api/roles/?kind=role", **auth))["data"]["menuOptions"]
        candidate_paths = {(item["path"] or "") for item in candidates}
        # 候选只收「非管理员可见」的叶子：基础资料下的部门/员工在列，系统管理下的不在
        check("角色候选包含基础资料下的部门 / 员工",
              {"/system/department", "/system/employee"} <= candidate_paths,
              str(sorted(candidate_paths)))
        check("角色候选不含系统管理下的页面",
              not (candidate_paths & {"/system/menu", "/system/user", "/system/role", "/system/enterprise"}),
              str(sorted(candidate_paths & {"/system/menu", "/system/user", "/system/role", "/system/enterprise"})))
        rm_boot_granted = payload(rm_client.get("/api/menus/bootstrap/", **rm_auth))["data"]
        granted_paths = [p for node in rm_boot_granted["menus"] for p in menu_paths(node)]
        check("普通用户拿不到 /system 下的任何页面",
              not any(p.startswith("/system") for p in granted_paths), str(granted_paths))
        check("「系统管理」分组不下发",
              "系统管理" not in [n["name"] for n in rm_boot_granted["menus"]],
              "/".join(n["name"] for n in rm_boot_granted["menus"]))
        check("固定可见项不受影响（工作台 / 个人中心仍在）",
              "/dashboard" in granted_paths and "/profile" in granted_paths, str(granted_paths))

        # 切到「不限制」档 => 全部菜单回来了
        payload(admin.put(f"/api/roles/{role_a_id}/", data=json.dumps({"menuScope": "all", "menuIds": []}),
                          content_type="application/json", **auth))
        rm_boot2 = payload(rm_client.get("/api/menus/bootstrap/", **rm_auth))["data"]
        rm_paths2 = [p for node in rm_boot2["menus"] for p in menu_paths(node)]
        check("可见范围=不限制 => 全部菜单回来（工作台在）",
              "/dashboard" in rm_paths2 and rm_boot2["roleScope"]["restricted"] is False,
              str(rm_paths2))

        # 指定菜单项但一条都没选 => 只剩「固定可见」的工作台/个人中心（其余仍然看不到）
        payload(admin.put(f"/api/roles/{role_a_id}/", data=json.dumps({"menuScope": "custom", "menuIds": []}),
                          content_type="application/json", **auth))
        rm_boot3 = payload(rm_client.get("/api/menus/bootstrap/", **rm_auth))["data"]
        rm_paths3 = [p for node in rm_boot3["menus"] for p in menu_paths(node)]
        check("指定菜单项但未选 => 只剩工作台/个人中心（固定可见）",
              sorted(rm_paths3) == ["/dashboard", "/profile"],
              str(rm_paths3))
        check("此时默认路径仍是 /dashboard（有落点，不会落到空白页）",
              rm_boot3["defaultPath"] == "/dashboard",
              rm_boot3["defaultPath"])
        check("固定可见项由后端强制补写（接口未传也会入库）",
              set(_RoleMenu.objects.filter(role_id=role_a_id)
                  .values_list("menu__path", flat=True)) == {"/dashboard", "/profile"},
              str(list(_RoleMenu.objects.filter(role_id=role_a_id)
                       .values_list("menu__path", flat=True))))
    else:
        check("绑定角色的普通用户登录", False, rm_login["msg"])

    # 管理员不受约束
    admin_boot = payload(admin.get("/api/menus/bootstrap/", **auth))["data"]
    admin_paths = [p for node in admin_boot["menus"] for p in menu_paths(node)]
    check("管理员侧边栏不受角色绑定约束",
          "/dashboard" in admin_paths and "/system/menu" in admin_paths
          and admin_boot["roleScope"]["restricted"] is False,
          str(len(admin_paths)))

    # 菜单被删除 => 绑定级联清理（删子页会连带删掉指向它的绑定）
    payload(admin.put(f"/api/roles/{role_a_id}/", data=json.dumps({"menuIds": [rm_child_id]}),
                      content_type="application/json", **auth))
    check("绑定到子页成功（含 2 个固定可见项）",
          _RoleMenu.objects.filter(role_id=role_a_id).count() == 3,
          str(_RoleMenu.objects.filter(role_id=role_a_id).count()))
    payload(admin.delete(f"/api/menus/items/{rm_child_id}/", **auth))
    check("菜单删除后绑定被级联清理", _RoleMenu.objects.filter(menu_id=rm_child_id).count() == 0,
          str(_RoleMenu.objects.filter(menu_id=rm_child_id).count()))
    after_delete = payload(admin.get("/api/menus/bootstrap/", **auth))["data"]
    check("删除菜单后管理员侧边栏仍正常", len(after_delete["menus"]) > 0,
          str(len(after_delete["menus"])))
    if rm_group_id:
        payload(admin.delete(f"/api/menus/items/{rm_group_id}/", **auth))

    _RoleMenu.objects.filter(role__name__startswith="冒烟角色菜单").delete()
    _Role.objects.filter(name__startswith="冒烟角色菜单").delete()
    _Menu.objects.filter(name__startswith="冒烟").delete()
    purge_users("smoke_rm")

    # 清理本节账号：smoke_sup3 绑在 ent_id 上，留着会让后面「删除企业」失败
    from apps.accounts.models import User as _SectionUser

    purge_users("smoke_sub", "smoke_role", "smoke_sup")
    purge_roles("smoke_readonly", "smoke_role")

    # 恢复 admin 的绑定并清理测试企业
    admin_ents = payload(admin.get("/api/enterprises/", **auth))["data"]["list"]
    origin = next((e for e in admin_ents if e["code"] == "ERP-DEMO"), None)
    if origin:
        payload(admin.put("/api/enterprises/bind/", data=json.dumps({"enterpriseId": origin["id"]}),
                          content_type="application/json", **auth))
    removed_ent = payload(admin.delete(f"/api/enterprises/{ent_id}/", **auth))
    check("解绑后可删除企业", removed_ent["code"] == 200, removed_ent["msg"])

    # 清理测试用的管理员账号（没有删除用户接口，走原生 SQL —— ORM 删用户会连带查 django_admin_log）
    purge_users("smoke_mgr")

    # ---- 登出 -------------------------------------------------------------
    print("\n== 7. 登出 ==")
    out = payload(client.post("/api/auth/logout/"))
    check("登出成功", out["code"] == 200, out["msg"])
    check("登出后 refresh 失效", payload(client.post("/api/auth/refresh/"))["code"] == 401)

    print("\n" + "=" * 60)
    print(f"通过 {len(PASSED)} 项，失败 {len(FAILED)} 项")
    for item in FAILED:
        print("  - " + item)
    return 0 if not FAILED else 1


if __name__ == "__main__":
    raise SystemExit(main())
