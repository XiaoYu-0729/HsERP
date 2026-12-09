"""操作日志「操作对象」与「首页不记账」的回归用例。

    python scripts/check_operation_target.py

覆盖三组口径（合计 10 + 8 项断言）：

**A. 查询记录不留空对象**（上一轮反馈）

1. 列表查询的 `target` 是「<对象类型>列表」（不带条数），不再是空串；
2. `target_type` 能识别 `/api/roles/`；
3. 「打开抽屉加载角色下拉」带 `X-Quiet: 1` 时不写日志；
4. 同样的接口不带 quiet 时照常记录。

**B. 首页不产生操作日志**

5. `GET /api/system/menu-usage/`（`X-Page-Path: /dashboard`）不产生记录；
6. 任何带 `/dashboard` 页面路径的请求都不产生记录（按模块名兜底）。

**C. 操作对象显示中文名**

7. 新增/修改用户 → `target` 是昵称（中文名），不是账号名或内码；
8. 删除用户 → `target` 是删前的昵称（删除后回查不到，靠删前快照）；
9. 员工 / 部门 / 审核等路径 → 按内码回查到中文名（单元级，不动业务数据）；
10. 历史记录（`target` 存的是账号或内码）→ 列表接口返回时也换成了中文名。

脚本用超管身份走真实请求（含中间件），结束时删除本次创建的账号与产生的日志行，
并清理临时插入的历史记录样本。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from django.test.utils import override_settings  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.system import operation_logs  # noqa: E402
from apps.system.models import LoginLog, OperationLog  # noqa: E402

PASSED, FAILED = [], []
ADMIN = ("admin", "Admin123456")
TEMP_USERNAME = "oplog_name_case"
TEMP_NICKNAME = "日志验收员"
TEMP_NICKNAME_2 = "日志验收员改"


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


def login(username: str, password: str) -> tuple[Client, str]:
    client = Client()
    with override_settings(AUTH_CAPTCHA_ENABLED=False):
        body = client.post(
            "/api/auth/login/",
            data=json.dumps({"enterprise": _login_enterprise(username), "username": username, "password": password}),
            content_type="application/json",
        ).json()
    return client, (body.get("data") or {}).get("accessToken") or ""


def newest(before: set) -> OperationLog | None:
    """本次新产生的最新一行（按写入时间）。"""
    return OperationLog.objects.exclude(id__in=before).order_by("-created_at").first()


def main() -> int:
    client, token = login(*ADMIN)
    if not token:
        print("登录失败：admin 密码与脚本里的 ADMIN 不一致，请先确认")
        return 1
    auth = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
    before = set(OperationLog.objects.values_list("id", flat=True))
    login_before = set(LoginLog.objects.values_list("id", flat=True))
    temp_user_id = ""

    try:
        # ---------------------------------------------------------------
        print("\nA1) 用户列表查询（应记录「用户列表」）")
        res = client.get(
            "/api/auth/users/", {"page": 1, "pageSize": 10}, **auth, HTTP_X_PAGE_PATH="/system/user"
        ).json()
        row = newest(before)
        check("接口返回 200", res.get("code") == 200, f"code={res.get('code')}")
        check("记录已写入", row is not None)
        if row:
            check("操作对象 = 用户列表（不带条数）", row.target == "用户列表", f"实际={row.target!r}")
            check("对象类型 = 用户", row.target_type == "用户", f"实际={row.target_type!r}")
            check("操作类型 = 查询", row.action == "query", f"实际={row.action!r}")

        print("\nA2) 抽屉里的角色下拉（带 X-Quiet，应不记录）")
        mark = set(OperationLog.objects.values_list("id", flat=True))
        client.get(
            "/api/roles/", {"kind": "role"}, **auth,
            HTTP_X_PAGE_PATH="/system/user", HTTP_X_QUIET="1",
        )
        check(
            "静默请求没有写入日志",
            not OperationLog.objects.exclude(id__in=mark).exists(),
            f"多出 {OperationLog.objects.exclude(id__in=mark).count()} 条",
        )

        print("\nA3) 角色管理页自身的查询（不带 quiet，应记录）")
        client.get("/api/roles/", {}, **auth, HTTP_X_PAGE_PATH="/system/role")
        role_row = newest(mark)
        check("角色列表已记录", role_row is not None and role_row.path == "/api/roles/")
        if role_row:
            check("操作对象 = 角色列表（不带条数）", role_row.target == "角色列表", f"实际={role_row.target!r}")
            check("对象类型 = 角色（不再为空）", role_row.target_type == "角色", f"实际={role_row.target_type!r}")
            check("模块按页面路径解析为角色管理", role_row.module == "角色管理", f"实际={role_row.module!r}")

        # ---------------------------------------------------------------
        print("\nB) 首页不产生操作日志")
        mark = set(OperationLog.objects.values_list("id", flat=True))
        res = client.get(
            "/api/system/menu-usage/", **auth, HTTP_X_PAGE_PATH="/dashboard",
            HTTP_X_ACTION_NAME="刷新",
        ).json()
        check("首页「常用菜单」接口本身返回 200", res.get("code") == 200, f"code={res.get('code')}")
        check(
            "首页接口没有写入操作日志",
            not OperationLog.objects.exclude(id__in=mark).exists(),
            f"多出 {OperationLog.objects.exclude(id__in=mark).count()} 条",
        )
        # 首页里顺带打的其它接口（如菜单树）带着 /dashboard 也不该记
        mark = set(OperationLog.objects.values_list("id", flat=True))
        client.get("/api/menus/tree/", **auth, HTTP_X_PAGE_PATH="/dashboard")
        check(
            "带 /dashboard 页面路径的其它接口也不记录",
            not OperationLog.objects.exclude(id__in=mark).exists(),
            f"多出 {OperationLog.objects.exclude(id__in=mark).count()} 条",
        )

        # ---------------------------------------------------------------
        print("\nC1) 新增用户 → 操作对象是昵称（不是账号名）")
        User.objects.filter(username=TEMP_USERNAME).delete()
        mark = set(OperationLog.objects.values_list("id", flat=True))
        res = client.post(
            "/api/auth/users/",
            data=json.dumps({"username": TEMP_USERNAME, "nickname": TEMP_NICKNAME, "role": "user"}),
            content_type="application/json",
            **auth, HTTP_X_PAGE_PATH="/system/user", HTTP_X_ACTION_NAME="新增用户",
        ).json()
        created = User.objects.filter(username=TEMP_USERNAME).first()
        temp_user_id = created.id if created else ""
        add_row = newest(mark)
        check("新增接口成功", res.get("code") == 200, f"code={res.get('code')} msg={res.get('msg')}")
        if add_row:
            check(
                "新增：对象 = 昵称",
                add_row.target == TEMP_NICKNAME,
                f"实际={add_row.target!r}（账号名={TEMP_USERNAME}）",
            )
            check("新增：对象类型 = 用户", add_row.target_type == "用户", f"实际={add_row.target_type!r}")
            check("新增：操作类型 = 新增", add_row.action == "add", f"实际={add_row.action!r}")

        print("\nC2) 修改用户 → 操作对象是改后的中文名")
        mark = set(OperationLog.objects.values_list("id", flat=True))
        res = client.put(
            f"/api/auth/users/{temp_user_id}/",
            data=json.dumps({"nickname": TEMP_NICKNAME_2}),
            content_type="application/json",
            **auth, HTTP_X_PAGE_PATH="/system/user", HTTP_X_ACTION_NAME="修改用户",
        ).json()
        edit_row = newest(mark)
        check("修改接口成功", res.get("code") == 200, f"code={res.get('code')} msg={res.get('msg')}")
        if edit_row:
            check(
                "修改：对象 = 中文名",
                edit_row.target == TEMP_NICKNAME_2,
                f"实际={edit_row.target!r}",
            )
            check("修改：对象内码已记录", edit_row.target_id == temp_user_id, f"实际={edit_row.target_id!r}")

        print("\nC3) 删除用户 → 操作对象是删前的中文名")
        mark = set(OperationLog.objects.values_list("id", flat=True))
        res = client.delete(
            f"/api/auth/users/{temp_user_id}/",
            **auth, HTTP_X_PAGE_PATH="/system/user", HTTP_X_ACTION_NAME="删除用户",
        ).json()
        delete_row = newest(mark)
        check("删除接口成功", res.get("code") == 200, f"code={res.get('code')} msg={res.get('msg')}")
        if delete_row:
            check(
                "删除：对象 = 删前中文名（不是内码）",
                delete_row.target == TEMP_NICKNAME_2,
                f"实际={delete_row.target!r}",
            )
            check("删除：对象类型 = 用户", delete_row.target_type == "用户", f"实际={delete_row.target_type!r}")
        if User.objects.filter(username=TEMP_USERNAME).exists():
            temp_user_id = ""  # 删除失败，留给 finally 清理

        print("\nC4) 历史记录（对象列存的是账号名）→ 列表展示时换成中文名")
        # 模拟一条老数据：target 写的是账号名（0001 的真实昵称是「测试」）
        legacy_user = User.objects.filter(username="0001").first()
        legacy = None
        if legacy_user:
            legacy = OperationLog.objects.create(
                user_id="", username="admin", nickname="超级管理员", role="superuser",
                enterprise_id=legacy_user.enterprise_id or "001",
                module="用户管理", module_path="/system/user", button="修改用户",
                target_type="用户", target=legacy_user.username, target_id=legacy_user.id,
                action="edit", result="success", http_status=200, biz_code=200,
                method="PUT", path=f"/api/auth/users/{legacy_user.id}/",
            )
            listing = client.get(
                "/api/system/logs/operation/", {"page": 1, "pageSize": 100}, **auth
            ).json()
            shown = next(
                (item for item in (listing.get("data") or {}).get("list", []) if item["id"] == legacy.id),
                None,
            )
            check("历史记录出现在列表里", shown is not None)
            if shown:
                check(
                    "历史记录：展示为中文名",
                    shown["target"] == (legacy_user.nickname or legacy_user.username),
                    f"实际={shown['target']!r}（库里存的是 {legacy_user.username!r}）",
                )
                check("历史记录：对象类型保留", shown["targetType"] == "用户", f"实际={shown['targetType']!r}")

        print("\nC5) 员工 / 部门 / 审核路径：按内码回查中文名（单元级）")
        from apps.employees.models import Employee

        employee = Employee.objects.order_by("id").first()
        if employee:
            request = type("Req", (), {"path": f"/api/employees/{employee.id}/audit/", "json": {}})()
            summary, target_id = operation_logs.target_of(request, {}, "员工", "")
            check(
                "审核员工：对象 = 员工姓名",
                summary == (employee.name or employee.number),
                f"实际={summary!r}（员工姓名={employee.name!r}）",
            )
            check("审核员工：对象内码取自路径中段", target_id == str(employee.id), f"实际={target_id!r}")
        else:
            print("  [SKIP] 库里没有员工数据，跳过审核路径用例")

        dept = None
        try:
            from apps.departments.models import Department

            dept = Department.objects.order_by("id").first()
        except Exception:  # noqa: BLE001
            dept = None
        if dept:
            check(
                "部门：内码 → 中文名",
                operation_logs.resolve_target_name("部门", str(dept.id)) == (dept.name or dept.number),
                f"实际={operation_logs.resolve_target_name('部门', str(dept.id))!r}",
            )
        else:
            print("  [SKIP] 库里没有部门数据，跳过部门用例")

        print("\nC6) 对象已不存在时回落到历史快照（不显示空白）")
        check(
            "查不到对象时沿用快照名",
            operation_logs.display_target(type("Row", (), {"target": "已删除的张三"})()) == "已删除的张三",
        )

    finally:
        # 清理：临时账号、本次产生的操作日志与登录日志
        if temp_user_id:
            User.objects.filter(id=temp_user_id).delete()
        created_ids = [row.id for row in OperationLog.objects.exclude(id__in=before)]
        OperationLog.objects.filter(id__in=created_ids).delete()
        LoginLog.objects.exclude(id__in=login_before).delete()
        print(f"\n已清理本次校验产生的 {len(created_ids)} 条操作日志、临时账号 {TEMP_USERNAME!r}")

    print(f"\n结果：{len(PASSED)} 通过，{len(FAILED)} 失败")
    for item in FAILED:
        print("  FAIL:", item)
    return 0 if not FAILED else 1


if __name__ == "__main__":
    raise SystemExit(main())
