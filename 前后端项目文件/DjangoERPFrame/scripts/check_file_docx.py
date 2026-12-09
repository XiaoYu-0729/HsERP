"""`.doc → 临时 .docx` 校验：引擎选择、产物结构、原文件只读、缓存与清理、接口与失败提示。

覆盖：

1. **引擎**：auto 在本机（无 LibreOffice）落到内置转换；显式 none 关闭；显式 libreoffice 缺失时回落；
2. **产物**：是合法 zip（含 `word/document.xml` / `styles.xml` / rels），正文文字进了 document.xml；
3. **passthrough**：改名的 docx（`.doc` 其实是 zip）原样复制，字节级一致；
4. **原文件只读**：转换前后大小、mtime、sha256 一致，企业目录里不多出 docx；
5. **缓存**：第二次命中；源文件改动后失效；TTL 到点被 sweep；工作目录不残留；并发只落一份；
6. **接口**：`/api/files/docx/` 回 docx 流 + `X-DOCX-Engine`/`X-DOCX-Cache`；
   预览接口对 `.docx` 返回 `kind=office, converted=false`，对 `.doc` 返回 `converted=true`；
7. **失败路径**：损坏 422、非 .doc 400、越界 400、空文件 422、超大 413、跨企业 404、未登录 401。

    python scripts/check_file_docx.py
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.core.cache import cache  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import Client, override_settings  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.filestore import directories, docxconv, services  # noqa: E402

PASSED = 0
FAILED = 0
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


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


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def document_text(blob_or_path) -> str:
    """把 docx 里 document.xml 的文字抠出来（只服务本项目的断言）。"""
    handle = zipfile.ZipFile(blob_or_path) if isinstance(blob_or_path, (str, Path)) else zipfile.ZipFile(blob_or_path)
    with handle as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    return "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))


def make_docx(path: Path, text: str) -> None:
    """捏一个合法 docx（正文 + 样式 + rels），用于 passthrough 与预览断言。"""
    body = f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "word/document.xml",
            f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{W_NS}"><w:body>{body}</w:body></w:document>',
        )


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
    sample = Path("C:/Windows/System32/MSDRM/MsoIrmProtector.doc")
    tmp_root = tempfile.mkdtemp(prefix="erp-docx-verify-")
    try:
        with override_settings(
            FILE_STORAGE_ROOT=tmp_root,
            FILE_STORAGE_SALT="verify-salt",
            FILE_DOCX_ENGINE="auto",
            FILE_DOCX_CACHE_TTL=900,
            FILE_DOCX_TIMEOUT=60,
        ):
            directories.reset_cache()
            docxconv.reset_cache()
            print(f"\n临时根目录：{tmp_root}")

            print("\n1) 引擎选择")
            info = docxconv.describe()
            check("auto 能选到引擎", info is not None, str(info))
            check("本机无 LibreOffice 时用内置转换", (info or {}).get("engine") == "builtin", str((info or {}).get("engine")))

            with override_settings(FILE_DOCX_ENGINE="none"):
                docxconv.reset_cache()
                check("none 关闭转换", docxconv.describe() is None)
                try:
                    docxconv.to_docx(Path(tmp_root) / "whatever.doc")
                except docxconv.ConversionError as exc:
                    check("关闭时转换抛 501", exc.status == 501, str(exc.status))
                else:
                    check("关闭时转换抛 501", False, "没有抛错")

            with override_settings(FILE_DOCX_ENGINE="libreoffice", FILE_DOCX_SOFFICE="C:/no/such/soffice.exe"):
                docxconv.reset_cache()
                check("显式 libreoffice 缺失时回落内置",
                      (docxconv.describe() or {}).get("engine") == "builtin", str(docxconv.describe()))
            docxconv.reset_cache()

            print("\n1.1) 缓存位置")
            default_cache = docxconv.cache_root()
            check("默认在存储根目录下的隐藏目录",
                  default_cache.name == ".docx-cache" and str(default_cache.parent) == tmp_root, str(default_cache))
            with override_settings(FILE_DOCX_CACHE_DIR=str(directories.enterprise_parent() / "evil-cache")):
                check("拒绝把缓存放进企业目录", docxconv.cache_root() == default_cache, str(docxconv.cache_root()))

            # ---- 测试账号 ----
            cleanup_user("qa_docx_a")
            cleanup_user("qa_docx_b")
            for name, nickname, code in (("qa_docx_a", "docx校验A", "ERP-DEMO"), ("qa_docx_b", "docx校验B", "VERIFY-CO")):
                user = User(
                    username=name, nickname=nickname, role="user", enterprise_id=code,
                    must_change_password=False, work_status="active",
                )
                user.set_password("QaDocx123456")
                user.save()

            home = services.enterprise_root(User.objects.get(username="qa_docx_a"))
            client = Client()
            auth_a = login(client, "qa_docx_a", "QaDocx123456")
            auth_b = login(client, "qa_docx_b", "QaDocx123456")

            print("\n2) .doc → .docx 产物")
            if sample.is_file():
                legacy = home / "旧版.doc"
                legacy.write_bytes(sample.read_bytes())
                before = (legacy.stat().st_size, legacy.stat().st_mtime_ns, digest(legacy))
                result = docxconv.to_docx(legacy)
                blob = result.path.read_bytes()
                check("第一次不是缓存", result.cached is False, str(result.cached))
                check("引擎标识正确", result.engine in docxconv.ENGINE_LABELS, result.engine)
                check("产物是 zip", zipfile.is_zipfile(result.path))
                with zipfile.ZipFile(result.path) as archive:
                    names = archive.namelist()
                for part in ("[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/_rels/document.xml.rels", "word/styles.xml"):
                    check(f"包含 {part}", part in names, str(names[:4]))
                check("正文进了 docx", "IRM protected" in document_text(result.path), document_text(result.path)[:40])
                after = (legacy.stat().st_size, legacy.stat().st_mtime_ns, digest(legacy))
                check("原文件未被修改", before == after, f"{before[2][:8]} -> {after[2][:8]}")
                check("企业目录里没有多出 docx", not list(home.glob("*.docx")), str([p.name for p in home.glob("*.docx")]))
                check("缓存目录在企业目录之外", not str(result.path).startswith(str(home)), str(result.path))
            else:
                print("  [SKIP] 没有可用的 .doc 样本")

            print("\n3) passthrough（改名的 docx）")
            renamed = home / "改名.doc"
            make_docx(renamed, "改名文档的内容")
            original_bytes = renamed.read_bytes()
            passed = docxconv.to_docx(renamed)
            check("走 passthrough 引擎", passed.engine == "passthrough", passed.engine)
            check("字节完全一致", passed.path.read_bytes() == original_bytes, f"{passed.path.stat().st_size}B")
            check("原文件未被修改", renamed.read_bytes() == original_bytes)

            print("\n4) 缓存与失效")
            if sample.is_file():
                second = docxconv.to_docx(home / "旧版.doc")
                check("第二次命中缓存", second.cached is True)
                check("缓存文件没被重写", second.path == result.path)
                # 改 mtime 触发失效（内容不可变，否则会破坏样本）
                os.utime(home / "旧版.doc", (0, 0))
                third = docxconv.to_docx(home / "旧版.doc")
                check("源文件改动后失效重转", third.cached is False and third.path != result.path,
                      f"{third.cached} {third.path.name[:8]}")

            print("\n5) 工作目录不残留")
            work_dirs = list((docxconv.cache_root() / "work").iterdir())
            check("转换完 work 目录已清空", work_dirs == [], str([p.name for p in work_dirs]))

            print("\n6) 并发（同一文档）")
            concurrent = home / "并发.doc"
            make_docx(concurrent, "并发文档")
            outcomes: list[object] = []

            def worker() -> None:
                try:
                    outcomes.append(docxconv.to_docx(concurrent))
                except Exception as exc:  # noqa: BLE001
                    outcomes.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            check("两次并发都成功", all(isinstance(item, docxconv.ConvertedDocx) for item in outcomes), str(outcomes))
            check("并发只落一份缓存",
                  len({item.path for item in outcomes if isinstance(item, docxconv.ConvertedDocx)}) == 1)

            print("\n7) 预览接口分派")
            docx_file = home / "说明.docx"
            make_docx(docx_file, "预览用 docx")
            preview = payload(client.get("/api/files/preview/", {"path": "说明.docx"}, **auth_a))
            check("docx → office 且不转换",
                  (preview.get("data") or {}).get("kind") == "office" and (preview.get("data") or {}).get("converted") is False,
                  str(preview.get("data", {}).get("kind")))
            if sample.is_file():
                legacy_preview = payload(client.get("/api/files/preview/", {"path": "旧版.doc"}, **auth_a))
                check("doc → office 且标记 converted",
                      (legacy_preview.get("data") or {}).get("kind") == "office"
                      and (legacy_preview.get("data") or {}).get("converted") is True,
                      str(legacy_preview.get("data", {}).get("converted")))
                check("doc 预览带上引擎名", bool((legacy_preview.get("data") or {}).get("engine")),
                      str((legacy_preview.get("data") or {}).get("engine")))
            check("预览响应不含本地路径", tmp_root not in json.dumps(preview, ensure_ascii=False))

            print("\n8) 转换接口")
            if sample.is_file():
                raw = client.get("/api/files/docx/", {"path": "旧版.doc"}, **auth_a)
                body = b"".join(raw.streaming_content)
                check("返回 docx 流", "wordprocessingml.document" in raw["Content-Type"], raw["Content-Type"])
                check("内容是 zip", body[:2] == b"PK")
                check("带引擎响应头", raw["X-DOCX-Engine"] in {"builtin", "libreoffice", "passthrough"},
                      raw.get("X-DOCX-Engine", ""))
                check("带缓存响应头", raw["X-DOCX-Cache"] in {"hit", "miss"}, raw.get("X-DOCX-Cache", ""))
                check("不暴露服务器路径", tmp_root.encode() not in body)
            not_doc = payload(client.get("/api/files/docx/", {"path": "说明.docx"}, **auth_a))
            check("非 .doc 后缀 400", not_doc.get("code") == 400, f"{not_doc.get('code')} {not_doc.get('msg')}")

            print("\n9) 失败路径")
            broken = home / "损坏.doc"
            broken.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600)
            # 预览只做「容器校验」（OLE 魔数），内容是否可读留给转换环节报错——避免为了预览去全量解析
            broken_preview = payload(client.get("/api/files/preview/", {"path": "损坏.doc"}, **auth_a))
            check("坏 .doc 预览先放行（容器合法）",
                  (broken_preview.get("data") or {}).get("kind") == "office",
                  str((broken_preview.get("data") or {}).get("kind")))
            broken_docx = payload(client.get("/api/files/docx/", {"path": "损坏.doc"}, **auth_a))
            check("坏 .doc 转换报 422", broken_docx.get("code") == 422, f"{broken_docx.get('code')} {broken_docx.get('msg')}")
            check("失败时带下一步建议", bool((broken_docx.get("data") or {}).get("hint")), str(broken_docx.get("data")))

            traversal = payload(client.get("/api/files/docx/", {"path": "../../etc/passwd.doc"}, **auth_a))
            check("越界路径被拒", traversal.get("code") in (400, 404), f"{traversal.get('code')} {traversal.get('msg')}")

            (home / "空.doc").write_bytes(b"")
            empty = payload(client.get("/api/files/docx/", {"path": "空.doc"}, **auth_a))
            check("空文件 422", empty.get("code") == 422, f"{empty.get('code')} {empty.get('msg')}")

            cross = payload(client.get("/api/files/docx/", {"path": "说明.docx"}, **auth_b))
            check("跨企业访问 404", cross.get("code") == 404, f"{cross.get('code')} {cross.get('msg')}")

            anonymous = payload(Client().get("/api/files/docx/", {"path": "说明.docx"}))
            check("未登录 401", anonymous.get("code") == 401, str(anonymous.get("code")))

            with override_settings(FILE_DOCX_MAX_MB=0):
                too_big = payload(client.get("/api/files/docx/", {"path": "旧版.doc"}, **auth_a))
                check("超大文件 413", too_big.get("code") == 413, f"{too_big.get('code')} {too_big.get('msg')}")

            print("\n10) 清理")
            total_before = len(list(docxconv.cache_root().glob("*.docx")))
            report = docxconv.sweep(ttl=0, apply=True)
            check("TTL=0 能删掉缓存", report["removed"] >= total_before, f"removed={report['removed']} before={total_before}")
            check("缓存目录已清空", list(docxconv.cache_root().glob("*.docx")) == [])

            again = docxconv.to_docx(concurrent)
            check("清理后仍能重新生成", again.path.exists() and again.cached is False)
            call_command("file_docx_gc", "--ttl", "0", verbosity=0)
            check("gc 预演不删文件", again.path.exists())
            call_command("file_docx_gc", "--ttl", "0", "--apply", verbosity=0)
            check("gc 实删生效", not again.path.exists())

    finally:
        cleanup_user("qa_docx_a")
        cleanup_user("qa_docx_b")
        shutil.rmtree(tmp_root, ignore_errors=True)

    print(f"\n结果：{PASSED} 通过 / {FAILED} 失败")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
