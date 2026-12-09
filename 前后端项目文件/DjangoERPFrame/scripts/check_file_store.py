"""文件管理校验：企业目录映射、上传/建夹、安全边界、企业隔离。

覆盖：

1. **启动自检**：根目录与 `EnterpriseFolder` 缺失时自动补建；
2. **企业目录密文**：目录名是 `ent-<32hex>`，不含企业编号/名称明文，且同一企业恒定；
3. **改名稳定**：企业改名后仍定位到原目录（靠 `.enterprise` 里的 code 匹配）；
4. **列目录**：文件夹在前、名称排序、返回相对路径；
5. **上传**：正常落盘、同名自动加 `(1)`、超大被拒；
6. **新建文件夹**：正常、重名 409、非法名 400；
7. **安全边界**：`..`、绝对路径、盘符、Windows 保留名一律 400；
8. **企业隔离**：A 企业上传的文件，B 企业列表里看不到；
9. **不泄露服务器路径**：所有响应里都不出现根目录字符串。

    python scripts/check_file_store.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import zipfile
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

from apps.accounts.models import User  # noqa: E402
from apps.filestore import directories, documents, scopes, services  # noqa: E402

#: 文件接口必须显式带页面路径（不再有「缺省=个人文件」的兼容）
PAGE = scopes.PERSONAL_PAGE
from apps.menus.models import Menu  # noqa: E402

PASSED = 0
FAILED = 0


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


def _write_xlsx(path: Path) -> None:
    """捏一个最小可用的 xlsx（zip + xl/workbook.xml + 一个工作表），只用于预览分派校验。"""
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    def cell(ref: str, value: str) -> str:
        return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'

    sheet = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<worksheet xmlns="{main}"><sheetData>'
        f'<row r="1">{cell("A1", "姓名")}{cell("B1", "部门")}</row>'
        f'<row r="2">{cell("A2", "张三")}{cell("B2", "研发部")}</row>'
        f"</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/workbook.xml",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<workbook xmlns="{main}" xmlns:r="{rel}">'
            '<sheets><sheet name="薪酬表" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        archive.writestr("xl/worksheets/sheet1.xml", sheet)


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


def main() -> int:
    tmp_root = tempfile.mkdtemp(prefix="erp-files-verify-")
    try:
        with override_settings(
            FILE_STORAGE_ROOT=tmp_root,
            FILE_STORAGE_SALT="verify-salt",
            FILE_UPLOAD_MAX_MB=1,
        ):
            directories.reset_cache()
            print(f"\n临时根目录：{tmp_root}")

            print("\n1) 启动自检")
            report = directories.ensure_storage()
            check("根目录已创建", os.path.isdir(os.path.join(tmp_root)), report["root"])
            check("EnterpriseFolder 已创建", os.path.isdir(os.path.join(tmp_root, "EnterpriseFolder")))
            again = directories.ensure_storage()
            check("幂等（重复调用不再创建）", again["created"] == [])

            print("\n2) 企业目录密文")
            name_a = directories.enterprise_fingerprint("ERP-DEMO", "示例科技有限公司")
            check("形如 ent-<32hex>", name_a.startswith("ent-") and len(name_a) == 36, name_a)
            check("不含企业编号明文", "ERP-DEMO" not in name_a)
            check("不含企业名明文", "示例" not in name_a)
            check("同一企业恒定", name_a == directories.enterprise_fingerprint("ERP-DEMO", "示例科技有限公司"))
            check("不同企业不同", name_a != directories.enterprise_fingerprint("VERIFY-CO", "校验公司"))

            print("\n3) 改名后仍定位到原目录")
            home = directories.enterprise_home("ERP-DEMO", "示例科技有限公司")
            renamed = directories.enterprise_home("ERP-DEMO", "示例科技（改名后）")
            check("改名后目录不变", home == renamed, renamed.name)
            (home / "改名前的文件.txt").write_text("x", encoding="utf-8")
            check("旧文件仍可见", (directories.enterprise_home("ERP-DEMO", "示例科技（改名后）") / "改名前的文件.txt").is_file())

            print("\n4) 菜单挂载")
            menu = Menu.objects.filter(path="/files/personal").first()
            check("菜单存在（默认落到个人文件）", menu is not None)
            if menu:
                check("是系统菜单", menu.menu_type == "system", menu.menu_type)
                check("一级（与「基础资料」同级）", menu.level == 1 and menu.parent_id is None,
                      f"level={menu.level} parent={menu.parent.name if menu.parent else ''}")
                top_names = list(
                    Menu.objects.filter(parent=None, menu_type="system").order_by("sort")
                    .values_list("name", flat=True)
                )
                check("排序：基础资料 → 文件管理 → 个人中心",
                      top_names.index("文件管理") == top_names.index("基础资料") + 1
                      and top_names.index("文件管理") < top_names.index("个人中心"),
                      " / ".join(top_names))
                check("「基础资料」下不再出现文件管理",
                      not Menu.objects.filter(parent__name="基础资料", name="文件管理").exists())
                check("非节点（有 path、无子项）", bool(menu.path) and menu.children.count() == 0)
                check("组件标识 file-manage", menu.component == "file-manage", menu.component)
                check("绑定文件管理顶栏组", (menu.topbar.code if menu.topbar else "") == "files-nav",
                      menu.topbar.code if menu.topbar else "")
                # 只断言三个**系统内置**项（用户可以在系统顶栏组下自建项，不能因此判失败）
                bar_items = (
                    list(menu.topbar.items.filter(is_system=True).order_by("sort").values_list("title", flat=True))
                    if menu.topbar else []
                )
                # 系统顶栏只内置「个人文件」（行政 / 人事由企业自建页面时生成）
                check("系统顶栏项：只有个人文件", bar_items == ["个人文件"], str(bar_items))

            cleanup_user("qa_files_a")
            cleanup_user("qa_files_b")
            user_a = User(
                username="qa_files_a", nickname="文件校验A", role="admin", enterprise_id="ERP-DEMO",
                must_change_password=False, work_status="active",
            )
            user_a.set_password("QaFiles123456")
            user_a.save()
            user_b = User(
                username="qa_files_b", nickname="文件校验B", role="admin", enterprise_id="VERIFY-CO",
                must_change_password=False, work_status="active",
            )
            user_b.set_password("QaFiles123456")
            user_b.save()

            client = Client()
            auth_a = login(client, "qa_files_a", "QaFiles123456")
            auth_b = login(client, "qa_files_b", "QaFiles123456")

            # 个人作用域的根目录是 企业密文/uuid/u-用户密文，把「旧文件」放到这里才看得到
            personal_root = services.enterprise_root(user_a)
            (personal_root / "改名前的文件.txt").write_text("x", encoding="utf-8")
            check("个人根目录层级（企业/UUID/用户）",
                  personal_root.parent.parent == home and personal_root.parent.name != personal_root.name,
                  str(personal_root.relative_to(home)))

            print("\n5) 列目录（根目录）")
            root_list = payload(client.get("/api/files/list/", {"page": PAGE}, **auth_a))
            check("返回 200", root_list.get("code") == 200, f"{root_list.get('code')} {root_list.get('msg')}")
            data = root_list.get("data") or {}
            check("根目录 path 为空", data.get("path") == "", repr(data.get("path")))
            check("响应不含服务器路径", tmp_root not in json.dumps(data, ensure_ascii=False))
            check("含前面写入的文件", any(e["name"] == "改名前的文件.txt" for e in data.get("entries") or []))

            print("\n6) 新建文件夹")
            made = payload(client.post("/api/files/mkdir/", data=json.dumps({"path": "", "name": "合同", "page": PAGE}), content_type="application/json", **auth_a))
            check("创建成功", made.get("code") == 200 and made["data"]["name"] == "合同", str(made.get("msg") or ""))
            dup = payload(client.post("/api/files/mkdir/", data=json.dumps({"path": "", "name": "合同", "page": PAGE}), content_type="application/json", **auth_a))
            check("重名返回 409", dup.get("code") == 409, str(dup.get("code")))
            for bad, label in (("..", "两个点"), ("a/b", "含斜杠"), ("a:b", "含冒号"), ("CON", "保留名"), ("尾部点.", "尾部点")):
                res = payload(client.post("/api/files/mkdir/", data=json.dumps({"path": "", "name": bad, "page": PAGE}), content_type="application/json", **auth_a))
                check(f"非法名（{label}）被拒 400", res.get("code") == 400, str(res.get("msg")))

            print("\n7) 上传")
            first = payload(
                client.post(
                    "/api/files/upload/",
                    data={"path": "合同", "page": PAGE, "files": SimpleUploadedFile("报表.csv", b"a,b\n1,2\n", content_type="text/csv")},
                    **auth_a,
                )
            )
            check("上传成功", first.get("code") == 200, str(first.get("msg") or ""))
            if first.get("code") == 200:
                check("落在指定目录", first["data"]["saved"][0]["path"] == "合同/报表.csv", first["data"]["saved"][0]["path"])
                check("未改名", first["data"]["saved"][0]["renamed"] is False)

            second = payload(
                client.post(
                    "/api/files/upload/",
                    data={"path": "合同", "page": PAGE, "files": SimpleUploadedFile("报表.csv", b"x", content_type="text/csv")},
                    **auth_a,
                )
            )
            check("同名自动加 (1)", second.get("code") == 200 and second["data"]["saved"][0]["name"] == "报表 (1).csv", second["data"]["saved"][0]["name"] if second.get("code") == 200 else str(second.get("msg")))

            big = SimpleUploadedFile("big.bin", b"0" * (2 * 1024 * 1024))
            too_big = payload(client.post("/api/files/upload/", data={"path": "", "page": PAGE, "files": big}, **auth_a))
            check("超大文件被拒 413", too_big.get("code") == 413, str(too_big.get("msg")))

            # 回归：multipart 请求不能被 DATA_UPLOAD_MAX_MEMORY_SIZE（默认 2.5MB）拦成原生 400。
            # 历史 bug：ApiView 解析请求体时先读 request.body，导致 >2.5MB 的上传全部 400。
            with override_settings(FILE_UPLOAD_MAX_MB=10):
                medium = SimpleUploadedFile("三点五兆.bin", b"0" * (int(3.5 * 1024 * 1024)))
                medium_res = payload(client.post("/api/files/upload/", data={"path": "", "page": PAGE, "files": medium}, **auth_a))
                check(
                    "超过 2.5MB 的文件能正常上传（不被请求体上限拦成 400）",
                    medium_res.get("code") == 200,
                    f"{medium_res.get('code')} {medium_res.get('msg')}",
                )

            wrong_field = payload(
                client.post(
                    "/api/files/upload/",
                    data={"path": "", "page": PAGE, "file[]": SimpleUploadedFile("x.txt", b"x")},
                    **auth_a,
                )
            )
            check(
                "字段名不对时给出可诊断提示",
                wrong_field.get("code") == 400 and "files" in (wrong_field.get("msg") or ""),
                str(wrong_field.get("msg")),
            )

            print("\n8) 路径越界")
            for bad_path, label in (("..", "上跳"), ("../ERP-DEMO", "带斜杠上跳"), ("C:/Windows", "盘符"), ("合同/../../x", "中间上跳")):
                res = payload(client.get("/api/files/list/", {"path": bad_path, "page": PAGE}, **auth_a))
                check(f"越界路径被拒（{label}）", res.get("code") in (400, 404), f"{res.get('code')} {res.get('msg')}")

            print("\n9) 企业隔离")
            list_b = payload(client.get("/api/files/list/", {"page": PAGE}, **auth_b))
            names_b = [e["name"] for e in (list_b.get("data") or {}).get("entries") or []]
            check("B 企业看不到 A 的文件", "改名前的文件.txt" not in names_b and "合同" not in names_b, str(names_b))
            home_a = services.enterprise_root(user_a)
            home_b = services.enterprise_root(user_b)
            check("两企业目录不同", home_a != home_b, f"{home_a.name} / {home_b.name}")
            check(
                "目录都在 EnterpriseFolder 下",
                home_a.parent.parent.parent == home_b.parent.parent.parent == directories.enterprise_parent(),
                f"{home_a.parent.parent.parent.name}",
            )
            check(
                "个人目录 = 企业密文/UUID/u-用户密文",
                home_a.parent.parent.name.startswith("ent-") and home_a.name.startswith("u-"),
                f"{home_a.parent.parent.name}/{home_a.parent.name}/{home_a.name}",
            )

            print("\n10) 下载")
            dl = client.get("/api/files/download/", {"path": "合同/报表.csv", "page": PAGE}, **auth_a)
            check("下载返回 200", dl.status_code == 200, str(dl.status_code))
            disposition = dl.headers.get("Content-Disposition", "")
            check("以附件形式下载（attachment）", disposition.startswith("attachment"), disposition[:60])
            check("文件名按 RFC 5987 编码（中文不丢）", "filename*=utf-8''" in disposition.lower(), disposition[:80])
            body = b"".join(dl.streaming_content)  # FileResponse 是流式的，只有 streaming_content
            check("下载内容与上传一致", body == b"a,b\n1,2\n", str(body[:20]))
            check(
                "下载不缓存（private, no-store）",
                "no-store" in (dl.headers.get("Cache-Control") or ""),
                dl.headers.get("Cache-Control") or "",
            )

            dl_dir = payload(client.get("/api/files/download/", {"path": "合同", "page": PAGE}, **auth_a))
            check("下载文件夹被拒 400", dl_dir.get("code") == 400, str(dl_dir.get("msg")))
            dl_missing = payload(client.get("/api/files/download/", {"path": "不存在.txt", "page": PAGE}, **auth_a))
            check("下载不存在的文件返回 404", dl_missing.get("code") == 404, str(dl_missing.get("msg")))
            dl_cross = payload(client.get("/api/files/download/", {"path": "合同/报表.csv", "page": PAGE}, **auth_b))
            check("B 企业下载 A 企业的文件返回 404（隔离）", dl_cross.get("code") == 404, str(dl_cross.get("msg")))

            print("\n11) 删除")
            # 造一个待删文件 + 一个带内容的待删文件夹
            payload(
                client.post(
                    "/api/files/upload/",
                    data={"path": "", "page": PAGE, "files": SimpleUploadedFile("待删除.txt", b"bye", content_type="text/plain")},
                    **auth_a,
                )
            )
            payload(client.post("/api/files/mkdir/", data=json.dumps({"path": "", "name": "待删目录", "page": PAGE}), content_type="application/json", **auth_a))
            payload(
                client.post(
                    "/api/files/upload/",
                    data={"path": "待删目录", "page": PAGE, "files": SimpleUploadedFile("里面.txt", b"x", content_type="text/plain")},
                    **auth_a,
                )
            )

            removed_file = payload(
                client.post("/api/files/delete/", data=json.dumps({"path": "待删除.txt", "page": PAGE}), content_type="application/json", **auth_a)
            )
            check("删除文件 200", removed_file.get("code") == 200, str(removed_file.get("msg")))
            after_delete = payload(client.get("/api/files/list/", {"page": PAGE}, **auth_a))
            names_after = [e["name"] for e in (after_delete.get("data") or {}).get("entries") or []]
            check("删除后列表里不再出现", "待删除.txt" not in names_after, str(names_after))
            check("磁盘上也删掉了", not (services.enterprise_root(user_a) / "待删除.txt").exists())

            removed_dir = payload(
                client.post("/api/files/delete/", data=json.dumps({"path": "待删目录", "page": PAGE}), content_type="application/json", **auth_a)
            )
            check("删除文件夹 200", removed_dir.get("code") == 200, str(removed_dir.get("msg")))
            check("文件夹连同内容一起删掉", not (services.enterprise_root(user_a) / "待删目录").exists())

            root_delete = payload(client.post("/api/files/delete/", data=json.dumps({"path": "", "page": PAGE}), content_type="application/json", **auth_a))
            check("拒绝删除根目录 400", root_delete.get("code") == 400, str(root_delete.get("msg")))
            bad_delete = payload(
                client.post("/api/files/delete/", data=json.dumps({"path": "../x", "page": PAGE}), content_type="application/json", **auth_a)
            )
            check("越界路径删除被拒 400", bad_delete.get("code") == 400, str(bad_delete.get("msg")))
            missing_delete = payload(
                client.post("/api/files/delete/", data=json.dumps({"path": "根本没这个.txt", "page": PAGE}), content_type="application/json", **auth_a)
            )
            check("删除不存在的文件返回 404", missing_delete.get("code") == 404, str(missing_delete.get("msg")))
            cross_delete = payload(
                client.post("/api/files/delete/", data=json.dumps({"path": "合同/报表.csv", "page": PAGE}), content_type="application/json", **auth_b)
            )
            check("B 企业删不掉 A 企业的文件（404）", cross_delete.get("code") == 404, str(cross_delete.get("msg")))
            still_there = payload(client.get("/api/files/list/", {"path": "合同", "page": PAGE}, **auth_a))
            check(
                "跨企业删除请求没有误删",
                any(e["name"] == "报表.csv" for e in (still_there.get("data") or {}).get("entries") or []),
            )

            print("\n12) 响应不含本地路径")
            listing = json.dumps(payload(client.get("/api/files/list/", {"page": PAGE}, **auth_a)), ensure_ascii=False)
            check("列表不含根目录", tmp_root not in listing)
            check("列表不含 EnterpriseFolder", "EnterpriseFolder" not in listing)
            check("列表不含 ent- 目录名", "ent-" not in listing)
            print("\n13) 渲染器分派优先级")
            user_a_row = User.objects.get(username="qa_files_a")
            home = services.enterprise_root(user_a_row)

            # 数据类文本：必须先于「代码文件」命中，否则 sql / txt 会被当普通代码
            (home / "销售.csv").write_text('编号,客户,备注\nA-001,"华东,上海",\n', encoding="utf-8")
            csv_preview = services.preview_file(user_a_row, "销售.csv")
            check("csv → rich（file-preview-lib）",
                  csv_preview["kind"] == "rich" and csv_preview.get("language") == "csv", str(csv_preview.get("kind")))
            check("csv 原样给内容", "华东,上海" in (csv_preview.get("content") or ""), (csv_preview.get("content") or "")[:30])

            (home / "gbk.csv").write_bytes("部门,人数\n销售部,12\n".encode("gbk"))
            gbk = services.preview_file(user_a_row, "gbk.csv")
            check("GBK 文件在服务端解码", "销售部" in (gbk.get("content") or ""), (gbk.get("content") or "")[:20])
            check("带上实际编码", gbk.get("encoding") in {"GBK", "GB18030"}, str(gbk.get("encoding")))

            (home / "建表.sql").write_text("CREATE TABLE T (ID INT);\n", encoding="utf-8")
            sql = services.preview_file(user_a_row, "建表.sql")
            check("sql → rich（不是 code）", sql["kind"] == "rich" and sql.get("language") == "sql", str(sql.get("kind")))

            (home / "说明.txt").write_text("纯文本\n", encoding="utf-8")
            txt = services.preview_file(user_a_row, "说明.txt")
            check("txt → rich（不是 code）", txt["kind"] == "rich" and txt.get("language") == "txt", str(txt.get("kind")))

            (home / "数据.json").write_text('{"a": 1}\n', encoding="utf-8")
            check("json → rich", services.preview_file(user_a_row, "数据.json")["kind"] == "rich")
            (home / "配置.xml").write_text("<a/>", encoding="utf-8")
            check("xml → rich", services.preview_file(user_a_row, "配置.xml")["kind"] == "rich")

            # 代码类：交给 highlight.js
            (home / "脚本.py").write_text("print('hi')\n", encoding="utf-8")
            py = services.preview_file(user_a_row, "脚本.py")
            check("py → code（highlight.js）",
                  py["kind"] == "code" and py.get("language") == "python", str(py.get("kind")))
            (home / "说明文档.md").write_text("# 标题\n", encoding="utf-8")
            md = services.preview_file(user_a_row, "说明文档.md")
            check("md → code", md["kind"] == "code" and md.get("language") == "markdown", str(md.get("kind")))
            (home / "页面.vue").write_text("<template/>", encoding="utf-8")
            check("vue → code(xml)", services.preview_file(user_a_row, "页面.vue").get("language") == "xml")

            # Word / Excel
            w_ns = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
            body = "<w:p><w:r><w:t>标题段落</w:t></w:r></w:p>"
            docx_xml = f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{w_ns}"><w:body>{body}</w:body></w:document>'
            with zipfile.ZipFile(home / "说明.docx", "w") as archive:
                archive.writestr("word/document.xml", docx_xml)
            docx_preview = services.preview_file(user_a_row, "说明.docx")
            check("docx → office（不转换）",
                  docx_preview["kind"] == "office" and docx_preview.get("converted") is False,
                  str(docx_preview.get("kind")))

            # 旧版 .doc：用系统自带的 OLE 样本（没有就跳过，不硬编码依赖）
            doc_sample = Path("C:/Windows/System32/MSDRM/MsoIrmProtector.doc")
            if doc_sample.is_file():
                (home / "旧版.doc").write_bytes(doc_sample.read_bytes())
                legacy = services.preview_file(user_a_row, "旧版.doc")
                check("doc → office（标记 converted）",
                      legacy["kind"] == "office" and legacy.get("converted") is True,
                      f"{legacy.get('kind')} {legacy.get('converted')}")
                check("doc 预览带上转换引擎", bool(legacy.get("engine")), str(legacy.get("engine")))
                legacy_blocks = documents.extract_doc_blocks(home / "旧版.doc")
                legacy_text = "".join(b.get("text", "") for b in legacy_blocks)
                check("doc 正文可读", "IRM protected" in legacy_text, legacy_text[:40])
            else:
                print("  [SKIP] 没有可用的 .doc 样本")

            # 伪 doc（其实是 docx）：直接交给组件，不需要转换
            import shutil as _shutil
            _shutil.copyfile(home / "说明.docx", home / "伪装.doc")
            fake = services.preview_file(user_a_row, "伪装.doc")
            check("伪装成 .doc 的 docx 直接渲染",
                  fake["kind"] == "office" and fake.get("converted") is False, str(fake.get("converted")))

            (home / "假doc.doc").write_bytes(b"{\\rtf1 not really}")
            rtf = services.preview_file(user_a_row, "假doc.doc")
            check("非 OLE 的 .doc 给明确说明",
                  rtf["kind"] == "binary" and "不是标准" in rtf.get("message", ""), rtf.get("message", ""))

            (home / "坏.docx").write_bytes(b"not a zip")
            broken = services.preview_file(user_a_row, "坏.docx")
            check("坏 docx 给明确说明",
                  broken["kind"] == "binary" and "无法解析" in broken.get("message", ""), broken.get("message", ""))

            (home / "未知.xyz").write_bytes(b"\x00\x01")
            unknown = services.preview_file(user_a_row, "未知.xyz")
            check("未知类型给说明而不是乱码",
                  unknown["kind"] == "binary" and "不支持在线预览" in unknown.get("message", ""),
                  unknown.get("message", ""))

            print("\n14) Excel 预览分派（交给前端组件）")
            xlsx = home / "薪酬表.xlsx"
            _write_xlsx(xlsx)
            excel = services.preview_file(user_a_row, "薪酬表.xlsx")
            check("xlsx 交给前端组件", excel["kind"] == "excel" and excel.get("sourceKind") == "xlsx", str(excel.get("kind")))
            check("xlsx 不经过服务端转换", excel.get("converted") is not True)
            check("xlsx 响应不含本地路径", tmp_root not in json.dumps(excel, ensure_ascii=False))

            (home / "坏表.xlsx").write_bytes(b"not a zip")
            bad_excel = services.preview_file(user_a_row, "坏表.xlsx")
            check("坏 xlsx 给明确说明",
                  bad_excel["kind"] == "binary" and "无法解析" in bad_excel.get("message", ""),
                  bad_excel.get("message", ""))

            # .xls 是 OLE2：这里只按魔数认，内容交给前端组件解析
            ole_head = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 504
            (home / "旧版.xls").write_bytes(ole_head)
            legacy_excel = services.preview_file(user_a_row, "旧版.xls")
            check("xls 按扩展名交给组件", legacy_excel["kind"] == "excel" and legacy_excel.get("sourceKind") == "xls",
                  str(legacy_excel.get("kind")))

            (home / "假表.xls").write_bytes(b"<html><table></table></html>")
            fake_excel = services.preview_file(user_a_row, "假表.xls")
            check("非 Excel 的 .xls 给明确说明",
                  fake_excel["kind"] == "binary" and "不是标准的 Excel" in fake_excel.get("message", ""),
                  fake_excel.get("message", ""))

    finally:
        cleanup_user("qa_files_a")
        cleanup_user("qa_files_b")
        # 本脚本用 VERIFY-CO 当「另一家企业」，只覆盖了磁盘根；DB 里的作用域/个人锚点要一起清，
        # 否则会在真实库里留下 VERIFY-CO 的孤儿行（而且它不在 sys_companyinfo 里）
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM T_FILE_SCOPE WHERE ENTERPRISE_ID = %s", ["VERIFY-CO"])
            cursor.execute("DELETE FROM T_FILE_PERSONAL WHERE ENTERPRISE_CODE = %s", ["VERIFY-CO"])
        directories.reset_cache()
        shutil.rmtree(tmp_root, ignore_errors=True)

    print(f"\n合计 {PASSED + FAILED} 项，失败 {FAILED} 项")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
