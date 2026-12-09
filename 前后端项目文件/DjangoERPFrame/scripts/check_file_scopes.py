"""文件作用域校验：企业密文目录 → UUID 作用域目录 →（个人）用户密文目录。

覆盖：

1. **目录结构**：企业根 `ent-<32hex>` → 作用域 `<32hex>` → 个人 `u-<32hex>`；
2. **三个内置作用域**：个人 / 行政 / 人事各有独立 UUID 目录，标题正确；
3. **作用域隔离**：A 作用域上传的文件，B 作用域看不到、也预览不到；
4. **作用域稳定**：同一企业同一作用域多次访问指向同一个 UUID 目录（不重新生成）；
5. **建号即建目录**：`accounts.services.register` 建号后个人目录已存在；
6. **自定义菜单补齐**：任何绑定到 `/files` 的非节点菜单，都会补一个管理根目录；
7. **安全边界**：跨作用域 `..`、绝对路径一律 400；响应里只有相对路径；
8. **企业隔离**：不同企业的同作用域落到不同企业目录。

    python scripts/check_file_scopes.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.core.cache import cache  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import Client, override_settings  # noqa: E402

from apps.accounts import services as account_services  # noqa: E402
from apps.accounts.models import User  # noqa: E402
from apps.filestore import directories, scopes  # noqa: E402
from apps.filestore.models import FileScope, PersonalFileRoot  # noqa: E402
from apps.menus.models import MENU_TYPE_CUSTOM, Menu  # noqa: E402

PASSED = 0
FAILED = 0
UUID32 = re.compile(r"^[0-9a-f]{32}$")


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


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        FAILED += 1
        print(f"  [FAIL] {name}  {detail}")


def payload(res):
    return json.loads(res.content.decode("utf-8"))


def login(client: Client, username: str, password: str) -> dict:
    data = payload(client.get("/api/auth/captcha/"))["data"]
    code = cache.get(f"auth:captcha:{data['captchaId']}")
    res = payload(
        client.post(
            "/api/auth/login/",
            data=json.dumps(
                {"enterprise": _login_enterprise(username), "username": username, "password": password, "captchaId": data["captchaId"], "captchaCode": code}
            ),
            content_type="application/json",
        )
    )
    if res.get("code") != 200:
        raise SystemExit(f"登录失败：{username} -> {res.get('msg')}")
    return {"HTTP_AUTHORIZATION": f"Bearer {res['data']['accessToken']}"}


def cleanup_user(username: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT ID FROM T_ACCOUNT_USER WHERE USERNAME = %s", [username])
        row = cursor.fetchone()
    if row:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM T_ACCOUNT_USER WHERE ID = %s", [row[0]])


def _rejects_unregistered(user) -> bool:
    """从未注册为文件管理页的路径必须拒绝（不允许手搓参数凭空开目录）。"""
    try:
        scopes.scope_root(user, "/qa/not-registered")
    except ValueError:
        return True
    return False


def make_user(username: str, nickname: str, enterprise_id: str) -> User:
    cleanup_user(username)
    user = User(
        username=username,
        nickname=nickname,
        # 文件写操作现在要「增/删/改」权限；本脚本验证存储与隔离，用管理员绕开权限位
        role="admin",
        enterprise_id=enterprise_id,
        must_change_password=False,
        work_status="active",
    )
    user.set_password("QaScope123456")
    user.save()
    return user


def main() -> int:
    tmp_root = tempfile.mkdtemp(prefix="erp-scope-verify-")
    try:
        with override_settings(
            FILE_STORAGE_ROOT=tmp_root,
            FILE_STORAGE_SALT="scope-verify-salt",
            FILE_UPLOAD_MAX_MB=2,
        ):
            directories.reset_cache()
            scopes._sync_cache.clear()
            print(f"\n临时根目录：{tmp_root}")
            directories.ensure_storage()

            PersonalFileRoot.objects.filter(user_id__in=["qa_scope_a", "qa_scope_b"]).delete()
            FileScope.objects.filter(enterprise_id__in=["SCOPE-CO-A", "SCOPE-CO-B"]).delete()
            user_a = make_user("qa_scope_a", "作用域A", "SCOPE-CO-A")
            user_b = make_user("qa_scope_b", "作用域B", "SCOPE-CO-B")
            client = Client()
            auth_a = login(client, "qa_scope_a", "QaScope123456")
            auth_b = login(client, "qa_scope_b", "QaScope123456")

            print("\n1) 目录结构：企业密文 → UUID → 用户密文")
            personal = scopes.scope_root(user_a, scopes.PERSONAL_PAGE)
            entity = personal.parent.parent
            check("企业目录形如 ent-<32hex>", entity.name.startswith("ent-") and len(entity.name) == 36, entity.name)
            check("个人容器是 32 位 UUID", bool(UUID32.match(personal.parent.name)), personal.parent.name)
            check(
                "用户目录形如 u-<32hex>",
                personal.name.startswith("u-") and bool(UUID32.match(personal.name[2:])),
                personal.name,
            )
            check("三层都是目录且真实存在", entity.is_dir() and personal.parent.is_dir() and personal.is_dir())
            check("用户目录名不含用户名明文", "qa_scope_a" not in personal.name)

            print("\n2) 企业级作用域的目录（行政 / 人事，先注册文件管理页菜单）")
            # 清理上一轮可能残留的菜单 / 作用域，保证每次从零开始
            Menu.objects.filter(enterprise_id__in=["SCOPE-CO-A", "SCOPE-CO-B"]).filter(
                path__in=["/files/admin", "/files/hr", "/files/contract", "/qa/proj-docs"]
            ).delete()
            Menu.objects.get_or_create(
                name="行政文件", path="/files/admin", component="file-manage",
                menu_type=MENU_TYPE_CUSTOM, enterprise_id="SCOPE-CO-A",
                defaults={"level": 1, "sort": 90},
            )
            Menu.objects.get_or_create(
                name="人事文件", path="/files/hr", component="file-manage",
                menu_type=MENU_TYPE_CUSTOM, enterprise_id="SCOPE-CO-A",
                defaults={"level": 1, "sort": 90},
            )
            scopes._sync_cache.clear()
            # 由 sync 统一建目录并写入标题（标题取菜单名）
            scopes.sync_route_scopes("SCOPE-CO-A", force=True)
            admin_root = scopes.scope_root(user_a, "/files/admin")
            hr_root = scopes.scope_root(user_a, "/files/hr")
            check("行政目录是 UUID", bool(UUID32.match(admin_root.name)), admin_root.name)
            check("人事目录是 UUID", bool(UUID32.match(hr_root.name)), hr_root.name)
            check(
                "三者目录互不相同",
                len({personal.parent.name, admin_root.name, hr_root.name}) == 3,
                f"{personal.parent.name}/{admin_root.name}/{hr_root.name}",
            )
            check("都在同一个企业目录下", admin_root.parent == entity and hr_root.parent == entity)
            info = scopes.scope_info(user_a, scopes.PERSONAL_PAGE)
            check("个人作用域标题", info["title"] == "个人文件", info["title"])
            check("行政作用域标题", scopes.scope_info(user_a, "/files/admin")["title"] == "行政文件",
                  scopes.scope_info(user_a, "/files/admin")["title"])
            check("人事作用域标题", scopes.scope_info(user_a, "/files/hr")["title"] == "人事文件",
                  scopes.scope_info(user_a, "/files/hr")["title"])
            check(
                "rootPath 是相对存储根的路径（不含盘符）",
                info["rootPath"].startswith("EnterpriseFolder/ent-")
                and ":" not in info["rootPath"]
                and not info["rootPath"].startswith("/"),
                info["rootPath"],
            )

            print("\n3) 作用域稳定（不会每次换目录）")
            again = scopes.scope_root(user_a, scopes.PERSONAL_PAGE)
            check("同一作用域重复访问同目录", again == personal, again.name)
            check(
                "记录只有一条",
                FileScope.objects.filter(enterprise_id="SCOPE-CO-A", path="/files/personal").count() == 1,
            )

            print("\n4) 作用域隔离")
            up = payload(
                client.post(
                    "/api/files/upload/",
                    data={
                        "path": "",
                        "page": "/files/admin",
                        "files": SimpleUploadedFile("行政通知.txt", b"hello", content_type="text/plain"),
                    },
                    **auth_a,
                )
            )
            check("上传到行政作用域成功", up.get("code") == 200, str(up.get("msg") or ""))
            admin_list = payload(client.get("/api/files/list/", {"page": "/files/admin"}, **auth_a))["data"]
            personal_list = payload(client.get("/api/files/list/", {"page": scopes.PERSONAL_PAGE}, **auth_a))["data"]
            check("行政里能看到", any(e["name"] == "行政通知.txt" for e in admin_list["entries"]))
            check("个人里看不到", not any(e["name"] == "行政通知.txt" for e in personal_list["entries"]))
            cross = payload(
                client.get("/api/files/preview/", {"path": "行政通知.txt", "page": scopes.PERSONAL_PAGE}, **auth_a)
            )
            check("跨作用域预览被拒（404）", cross.get("code") == 404, str(cross.get("code")))
            check("落盘位置正确", (admin_root / "行政通知.txt").is_file())

            print("\n5) 各作用域根目录互相独立（新建文件夹）")
            made = payload(
                client.post(
                    "/api/files/mkdir/", data=json.dumps({"path": "", "name": "制度", "page": "/files/hr"}),
                    content_type="application/json", **auth_a,
                )
            )
            check("在人事作用域建夹成功", made.get("code") == 200, str(made.get("msg") or ""))
            check("只存在于人事目录", (hr_root / "制度").is_dir() and not (admin_root / "制度").exists())

            print("\n6) 建号时同步生成个人目录")
            cleanup_user("qa_scope_c")
            created = account_services.register(
                {
                    "username": "qa_scope_c",
                    "nickname": "新同事",
                    "role": "user",
                    "enterpriseId": "SCOPE-CO-A",
                },
                actor=user_a,
            )
            new_root = scopes.scope_root(created, scopes.PERSONAL_PAGE)
            check("新用户个人目录已存在", new_root.is_dir(), str(new_root))
            check("新用户目录与老用户同级（同一 UUID 容器）", new_root.parent == personal.parent, new_root.parent.name)
            check("目录名不同（按用户区分）", new_root.name != personal.name)

            print("\n7) 自定义文件管理页（component=file-manage）补管理根目录")
            menu = Menu.objects.create(
                name="合同文件", path="/files/contract", component="file-manage",
                menu_type=MENU_TYPE_CUSTOM, enterprise_id="SCOPE-CO-A", level=1, sort=99,
            )
            # 新口径：路径不必是 /files 开头，自定义路径 + file-manage 视图同样是文件页
            menu2 = Menu.objects.create(
                name="项目文档", path="/qa/proj-docs", component="file-manage",
                menu_type=MENU_TYPE_CUSTOM, enterprise_id="SCOPE-CO-A", level=1, sort=98,
            )
            # 反例：同样路径但没填 file-manage 视图 → 不是文件页，不建作用域
            menu3 = Menu.objects.create(
                name="普通占位页", path="/qa/plain", component="",
                menu_type=MENU_TYPE_CUSTOM, enterprise_id="SCOPE-CO-A", level=1, sort=97,
            )
            created_scopes = scopes.sync_route_scopes("SCOPE-CO-A", force=True)
            check("扫描到 contract 作用域", "/files/contract" in created_scopes, str(created_scopes))
            check("扫描到自定义路径作用域", "/qa/proj-docs" in created_scopes, str(created_scopes))
            check("非文件页不建作用域", "/qa/plain" not in created_scopes, str(created_scopes))
            row = FileScope.objects.filter(enterprise_id="SCOPE-CO-A", path="/files/contract").first()
            check("作用域已建记录", row is not None)
            check("目录是 UUID 且真实存在", bool(row) and bool(UUID32.match(row.dir_name)) and (entity / row.dir_name).is_dir())
            check("标题取菜单名", bool(row) and row.title == "合同文件", row.title if row else "")
            info2 = scopes.scope_info(user_a, "/files/contract")
            check("页面标题=菜单名", info2["title"] == "合同文件", info2["title"])
            row2 = FileScope.objects.filter(enterprise_id="SCOPE-CO-A", path="/qa/proj-docs").first()
            check("自定义路径作用域已建记录且目录存在",
                  bool(row2) and (entity / row2.dir_name).is_dir(), str(row2))
            check("未注册页面拒绝开目录",
                  _rejects_unregistered(user_a), "")
            menu.delete()
            menu2.delete()
            menu3.delete()
            scopes._sync_cache.clear()

            print("\n8) 企业隔离")
            personal_b = scopes.scope_root(user_b, scopes.PERSONAL_PAGE)
            check("B 企业目录不同", personal_b.parent.parent != entity, personal_b.parent.parent.name)
            list_b = payload(client.get("/api/files/list/", {"page": scopes.PERSONAL_PAGE}, **auth_b))["data"]
            check("B 看不到 A 的文件", not any(e["name"] == "行政通知.txt" for e in list_b["entries"]))

            print("\n9) 安全边界")
            for bad, label in (
                ("../", "两个点"),
                ("..%2F..", "编码后的两个点"),
                ("C:/Windows", "盘符绝对路径"),
                ("/etc/passwd", "根路径"),
            ):
                res = payload(client.get("/api/files/list/", {"path": bad, "page": scopes.PERSONAL_PAGE}, **auth_a))
                check(f"{label} 被拒", res.get("code") in (400, 404), f"{res.get('code')} {res.get('msg')}")
            # 旧口径全部作废：空值 / personal / admin / hr / 裸 /files 都不能当个人文件页或兼容入口
            for old, label in (
                ("", "缺 page 参数"),
                ("personal", "personal 令牌"),
                ("admin", "admin 令牌"),
                ("hr", "hr 令牌"),
                ("bad/scope", "非法令牌"),
            ):
                res = payload(client.get("/api/files/list/", {"page": old}, **auth_a))
                check(f"{label} 被拒 400", res.get("code") == 400, f"{res.get('code')} {res.get('msg')}")
            plain_files = scopes.normalize_page("/files")
            check("裸 /files 不再归一为个人文件页", plain_files == "/files" and plain_files != scopes.PERSONAL_PAGE, plain_files)
            check("/files/hr 不再归一为个人文件页", scopes.normalize_page("/files/hr") == "/files/hr")
            dumped = json.dumps(
                payload(client.get("/api/files/list/", {"page": scopes.PERSONAL_PAGE}, **auth_a)), ensure_ascii=False
            )
            check("列表响应不含服务器绝对路径", tmp_root not in dumped)

            print("\n10) 个人文件按用户隔离（同一企业）")
            up2 = payload(
                client.post(
                    "/api/files/upload/",
                    data={
                        "path": "",
                        "page": scopes.PERSONAL_PAGE,
                        "files": SimpleUploadedFile("管理员私有.txt", b"private", content_type="text/plain"),
                    },
                    **auth_a,
                )
            )
            check("管理员个人文件上传成功", up2.get("code") == 200, str(up2.get("msg") or ""))
            other = make_user("qa_scope_d", "同企业同事", "SCOPE-CO-A")
            other.set_password("QaScope123456")
            other.save()
            auth_d = login(client, "qa_scope_d", "QaScope123456")
            list_d = payload(client.get("/api/files/list/", {"page": scopes.PERSONAL_PAGE}, **auth_d))["data"]
            check(
                "同企业其他用户的个人文件为空",
                not any(e["name"] == "管理员私有.txt" for e in list_d["entries"]),
                str([e["name"] for e in list_d["entries"]]),
            )
            own_d = scopes.scope_root(other, scopes.PERSONAL_PAGE)
            check("两人的个人目录不同", own_d != personal, f"{own_d.name} / {personal.name}")
            check("对方目录里没有这个文件", not (own_d / "管理员私有.txt").exists())
            admin_list2 = payload(client.get("/api/files/list/", {"page": scopes.PERSONAL_PAGE}, **auth_a))["data"]
            check(
                "管理员自己仍能看到",
                any(e["name"] == "管理员私有.txt" for e in admin_list2["entries"]),
            )

            print("\n11) 浏览器上传不被 CSRF 拦（带 Origin 的 multipart）")
            strict = Client(enforce_csrf_checks=True)
            strict_auth = login(strict, "qa_scope_a", "QaScope123456")
            csrf_res = strict.post(
                "/api/files/upload/",
                data={
                    "path": "",
                    "page": scopes.PERSONAL_PAGE,
                    "files": SimpleUploadedFile("csrf-check.txt", b"ok", content_type="text/plain"),
                },
                HTTP_ORIGIN="http://127.0.0.1:5173",
                **strict_auth,
            )
            check(
                "开启 CSRF 校验时上传仍成功（dispatch 保留了 csrf_exempt）",
                csrf_res.status_code == 200 and payload(csrf_res).get("code") == 200,
                f"{csrf_res.status_code} {payload(csrf_res).get('msg')}",
            )
            (personal / "csrf-check.txt").unlink(missing_ok=True)

            print("\n12) 个人文件不随企业切换（企业级作用域照常切换）")
            personal_before = scopes.scope_root(user_a, scopes.PERSONAL_PAGE)
            admin_before = scopes.scope_root(user_a, "/files/admin")
            anchor_row = PersonalFileRoot.objects.get(user_id=user_a.id)

            # 模拟超管切换企业：只改 enterprise_id，令牌不变
            # 企业级作用域跟着「页面配置」走：先在新企业里注册同一个文件管理页，
            # 并清掉节流缓存，让 page_path 校验走一次真实登记检查
            Menu.objects.get_or_create(
                name="行政文件", path="/files/admin", component="file-manage",
                menu_type=MENU_TYPE_CUSTOM, enterprise_id="SCOPE-CO-B",
                defaults={"level": 1, "sort": 90},
            )
            scopes._sync_cache.clear()
            user_a.enterprise_id = "SCOPE-CO-B"
            user_a.save(update_fields=["enterprise_id"])

            personal_after = scopes.scope_root(user_a, scopes.PERSONAL_PAGE)
            admin_after = scopes.scope_root(user_a, "/files/admin")
            check("个人文件根目录不变", personal_after == personal_before, str(personal_after.name))
            check(
                "锚点仍指向创建时企业",
                PersonalFileRoot.objects.get(user_id=user_a.id).enterprise_code == anchor_row.enterprise_code,
                PersonalFileRoot.objects.get(user_id=user_a.id).enterprise_code,
            )
            check("行政作用域换到新企业", admin_after != admin_before, f"{admin_before.name} → {admin_after.name}")

            switched_list = payload(client.get("/api/files/list/", {"page": scopes.PERSONAL_PAGE}, **auth_a))["data"]
            check(
                "切企业后个人文件仍可见",
                any(e["name"] == "管理员私有.txt" for e in switched_list["entries"]),
                str([e["name"] for e in switched_list["entries"]]),
            )
            switched_scope = payload(client.get("/api/files/scope/", {"page": scopes.PERSONAL_PAGE}, **auth_a))["data"]
            check(
                "个人页面根目录路径不变",
                switched_scope["rootPath"].endswith(personal_before.name),
                switched_scope["rootPath"],
            )
            admin_scope = payload(client.get("/api/files/scope/", {"page": "/files/admin"}, **auth_a))["data"]
            check(
                "行政页面根目录指向新企业",
                "/ent-" in admin_scope["rootPath"] and admin_scope["rootPath"].endswith(admin_after.name),
                admin_scope["rootPath"],
            )
            # 还原，后面清理按原企业算
            user_a.enterprise_id = "SCOPE-CO-A"
            user_a.save(update_fields=["enterprise_id"])

            print("\n13) 文件接口禁缓存（换账号不串数据）")
            res = client.get("/api/files/list/", {"page": scopes.PERSONAL_PAGE}, **auth_a)
            check(
                "列表响应带 no-store",
                "no-store" in (res.headers.get("Cache-Control") or ""),
                res.headers.get("Cache-Control") or "",
            )
            check("声明 Vary: Authorization", res.headers.get("Vary") == "Authorization", res.headers.get("Vary") or "")

            print("\n14) 清理")
            Menu.objects.filter(enterprise_id__in=["SCOPE-CO-A", "SCOPE-CO-B"]).delete()
            FileScope.objects.filter(enterprise_id__in=["SCOPE-CO-A", "SCOPE-CO-B"]).delete()
            PersonalFileRoot.objects.filter(
                user_id__in=[u.id for u in (user_a, user_b, other)]
            ).delete()
            for username in ("qa_scope_a", "qa_scope_b", "qa_scope_c", "qa_scope_d"):
                cleanup_user(username)
            scopes._sync_cache.clear()
            check("作用域记录已清理", FileScope.objects.filter(enterprise_id__in=["SCOPE-CO-A", "SCOPE-CO-B"]).count() == 0)
            print("\n合计 %d 项，失败 %d 项" % (PASSED + FAILED, FAILED))
            return 1 if FAILED else 0
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
