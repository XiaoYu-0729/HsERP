"""积木报表反向代理：`/jmreport/**` → Spring Boot 业务后端。

设计要点（与既有链路保持一致）：

* **登录态**：沿用 ERP 的登录结果（`tickets.COOKIE_NAME`），不引入第二套账号体系；
  Cookie 缺失 / 过期 / 账号被禁用 → 401，前端据此提示「登录已过期」。
* **鉴权**：`X-ERP-Service-Token` 是 Django 与 Spring 之间的**服务令牌**（不是用户令牌），
  浏览器永远拿不到；Spring 端只认这个头，端口也不对前端开放。
* **权限**：报表菜单的可见性在入口接口（`/api/report/entry/`）校验；代理层只做身份透传，
  避免每个静态资源都查一次角色配置。
* **链路**：请求方法 / 查询串 / 请求体 / Content-Type 原样透传，响应流式回传，
  重定向的 Location 统一改写成站内相对路径（否则浏览器会跳到 8080）。
* **可嵌入**：报表页是给 iframe 用的，所以这里显式声明 `X-Frame-Options: SAMEORIGIN`
  —— 项目的 XFrameOptionsMiddleware 默认是 DENY，不改的话 iframe 会直接被浏览器拦掉。
"""
from __future__ import annotations

import logging
from urllib.parse import quote

import requests
from django.conf import settings
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.csrf import csrf_exempt

from apps.ai import billing
from apps.report import ai_budget, ownership, tickets

logger = logging.getLogger(__name__)

#: 透传给上游的请求头（其余一律丢弃：Cookie/Authorization 属于 ERP，不能外泄）
PASS_REQUEST_HEADERS = (
    "Content-Type",
    "Accept",
    "Accept-Language",
    "X-Requested-With",
    "Range",
    "If-None-Match",
    "If-Modified-Since",
    # 积木报表的接口签名（JimuReportSignatureInterceptor）：签名放在这两个头里，
    # 路由白名单里的接口（/testConnection、/getDataSourceByPage、/queryFieldBySql、导出…）
    # 缺了它们就会报「签名验证失败: 签名参数不存在」。名字大小写按上游约定写死。
    "X-Sign",
    "X-TIMESTAMP",
)

#: 回传给浏览器的响应头（Set-Cookie 故意不放行：报表端的会话由我们自己的 Cookie 承载）
PASS_RESPONSE_HEADERS = (
    "Content-Type",
    "Content-Disposition",
    "Cache-Control",
    "ETag",
    "Last-Modified",
    "Accept-Ranges",
    "Content-Range",
)

#: 例外：允许透传给浏览器的上游 Cookie。
#:
#: `JM_TICKET_X` 是积木下发给前端的**签名票据**（base64 的加签密钥）。前端
#: `SignMd5Util.js` 里的取法就是 `document.cookie.match(/JM_TICKET_X=/)` → `atob` → 当 MD5 密钥；
#: 取不到就退回 `window._JM_CFG_T`（页面里并不注入），最终退化成空字符串。
#: 一旦丢了它，凡是需要签名的接口（数据源测试、SQL 解析、预览取数、导出、表单字段）
#: 都会报「签名校验失败，参数有误」——头里明明有 X-Sign，但签名用的是空密钥。
UPSTREAM_COOKIES = ("JM_TICKET_X",)

#: 需要「读出文本 → 改写 → 再返回」的类型。
#: **只放 HTML / CSS**：JS 里没有要改写的绝对地址，而 requests 对没有 charset 的
#: ``text/javascript`` 会按 ISO-8859-1 解码 —— 一旦走改写，中文字符串就会被转成乱码
#: （曾导致报表页的「共 N 条 / 第 N 页」显示成 å□¤）。
REWRITE_TYPES = ("text/html", "text/css")

MAX_REWRITE_BYTES = 4 * 1024 * 1024


def upstream_url(rest: str, query: str) -> str:
    base = (settings.JIMU_BASE_URL or "").rstrip("/")
    context = "/" + (settings.JIMU_CONTEXT_PATH or "/jmreport").strip("/")
    path = f"{base}{context}"
    if rest:
        path = f"{path}/{rest.lstrip('/')}"
    return f"{path}?{query}" if query else path


def _identity_headers(identity: dict) -> dict:
    """把 ERP 身份放进请求头。

    注意 HTTP 头只能是 latin-1：昵称是中文，所以用 URL 编码，Spring 侧 decode 回来。
    """
    return {
        "X-ERP-Service-Token": settings.JIMU_SERVICE_TOKEN,
        "X-ERP-User-Id": identity.get("uid", ""),
        "X-ERP-Username": identity.get("username", ""),
        "X-ERP-Nickname": quote(identity.get("nickname", ""), safe=""),
        "X-ERP-Enterprise-Id": identity.get("enterprise_id", ""),
        "X-ERP-Enterprise-Code": identity.get("enterprise_code", ""),
        # 报表引擎的 @RequiresPermissions 校验靠它区分「管理员 / 只读」；
        # 缺了它，所有写操作（建目录、保存报表、数据源查询）都会被判成 user → 提示无权限。
        "X-ERP-Can-Manage": identity.get("can_manage", ""),
    }


def _rewrite_body(text: str) -> str:
    """把上游写死的绝对地址改写成站内相对路径（同源，iframe 内才不会被拦）。"""
    base = (settings.JIMU_BASE_URL or "").rstrip("/")
    if base and base in text:
        text = text.replace(base, "")
    return text


#: 报表 AI 生成用 SSE 返回进度；其中的 previewUrl / designUrl 是上游绝对地址
#: （http://127.0.0.1:8080/...）。浏览器直连 8080 没有服务令牌，必然 401，
#: 所以边转发边把这个前缀剥掉，前端拿到的是站内相对路径（走本代理）。
SSE_TYPE = "text/event-stream"


def _iter_upstream(upstream, needle: bytes | None):
    """流式转发上游内容，顺带删掉 needle（跨块切断的前缀也不会漏），结束时关闭连接。"""
    keep = max(len(needle) - 1, 0) if needle else 0
    pending = b""
    try:
        for chunk in upstream.iter_content(chunk_size=1024):
            if not chunk:
                continue
            if not keep:
                yield chunk
                continue
            buf = pending + chunk
            if len(buf) <= keep:
                # 留到下一块再判断，避免把 needle 切碎
                pending = buf
                continue
            head, pending = buf[:-keep], buf[-keep:]
            if needle in head:
                head = head.replace(needle, b"")
            if head:
                yield head
        if pending:
            yield pending.replace(needle, b"") if needle else pending
    finally:
        upstream.close()


def _upstream_cookies(upstream) -> list[str]:
    """挑出要透传给浏览器的上游 Set-Cookie（原始串）。

    必须在读取 body 之前调用：`upstream.close()` 之后 raw headers 就不保险了。
    """
    headers = getattr(upstream.raw, "headers", None)
    if headers is None or not hasattr(headers, "getlist"):
        return []
    picked: list[str] = []
    for raw in headers.getlist("Set-Cookie"):
        name = raw.split("=", 1)[0].strip()
        if name in UPSTREAM_COOKIES:
            picked.append(raw)
    return picked


def _apply_upstream_cookies(response, cookies: list[str]) -> None:
    """把上游 Cookie 挂到响应上；解析失败只记日志，不影响主流程。"""
    for raw in cookies:
        try:
            response.cookies.load(raw)
        except Exception:  # noqa: BLE001 - Cookie 格式异常不该让整页挂掉
            logger.warning("上游 Set-Cookie 解析失败：%s", raw[:80])


def _denied(denied: "ownership.ReportAccessDenied", path: str) -> HttpResponse:
    """跨企业访问的统一响应：页面给一屏说明，接口给 JSON（前端 toast 能直接用）。"""
    logger.warning(
        "拦截跨企业访问：path=%s kind=%s id=%s owner=%s mine=%s",
        path, denied.kind, denied.report_id, denied.owner or "(空)", denied.mine or "(空)",
    )
    is_dir = denied.kind == "dir"
    message = (
        "该目录属于其它企业，当前账号无权查看或修改"
        if is_dir
        else "该报表属于其它企业，当前账号无权访问"
    )
    if (path or "").startswith(("index/", "view/")):
        html = (
            "<!doctype html><meta charset='utf-8'>"
            "<style>body{font:14px/1.7 -apple-system,'Microsoft YaHei',sans-serif;"
            "padding:48px;color:#334155}h3{color:#b91c1c;margin:0 0 12px}</style>"
            f"<h3>{message}</h3><p>如需查看，请切换到该企业后再打开报表。</p>"
        )
        return HttpResponse(html, status=403, content_type="text/html; charset=utf-8")
    return JsonResponse(
        {"code": 403, "success": False, "message": message}, status=403
    )


def _error(message: str, status: int = 503) -> HttpResponse:
    html = (
        "<!doctype html><meta charset='utf-8'>"
        "<style>body{font:14px/1.7 -apple-system,'Microsoft YaHei',sans-serif;"
        "padding:48px;color:#334155}h3{color:#b91c1c;margin:0 0 12px}"
        "code{background:#f1f5f9;padding:2px 6px;border-radius:4px}</style>"
        f"<h3>报表服务暂不可用</h3><p>{message}</p>"
        "<p>请确认业务后端已启动：<code>cd D:/IdeaProject/SpringERPBusiness &amp;&amp; mvn spring-boot:run</code></p>"
    )
    return HttpResponse(html, status=status, content_type="text/html; charset=utf-8")


def _ai_budget_gate(request, identity):
    """报表 AI 的预算闸门：返回 402 响应 = 已拦截；`None` = 放行。

    只拦 `POST /jmreport/ai/**`（生成 / 润色 / 处理报表）；余额、超管、充值引导
    全部复用 AI 助手那套（`apps.ai.billing.ensure_budget`），这里只换单价。
    """
    from apps.accounts.models import User

    user = (
        User.objects.filter(id=identity.get("uid"))
        .only("id", "enterprise_id", "role", "username", "nickname", "is_active")
        .first()
    )
    if user is None:
        return None
    try:
        ai_budget.ensure_report_ai_budget(user, request.body)
    except billing.InsufficientBalance as exc:
        logger.info(
            "报表 AI 被余额拦截：user=%s cost=%s balance=%s",
            str(user.id)[:8], exc.cost, exc.balance,
        )
        return JsonResponse(ai_budget.block_payload(exc), status=402)
    except Exception:  # noqa: BLE001 - 计费故障不阻断报表（只记日志）
        logger.warning("报表 AI 预算校验异常，已放行本次调用", exc_info=True)
    return None


def _invalid_target(exc: "ownership.ReportTargetInvalid") -> JsonResponse:
    """业务规则不通过（例如目标目录还有子目录）。

    故意回 **HTTP 200 + success:false**：积木的 `$http` 只对 `success:false` 弹提示
    （`showErrorMessageOnce`），回 4xx 会被 axios 的 catch 吞掉，用户什么都看不到。
    跨企业那种**越权**仍然走 403（见 :func:`_denied`），两者语义不混。
    """
    logger.info("拦截非法目录目标：%s", exc.message)
    return JsonResponse(
        {"success": False, "code": exc.code, "message": exc.message}, status=200
    )


@csrf_exempt
@xframe_options_sameorigin
def proxy_view(request, rest: str = ""):
    """把 /jmreport/** 原样转发给 Spring Boot。"""
    identity = tickets.active_identity(request)
    if identity is None:
        return _error("登录状态已失效，请回到 ERP 重新打开「报表设计」。", status=401)

    # 请求体只读一次：下面既要做归属 / 目标目录判定，又要原样转发
    body = request.body if request.method in {"POST", "PUT", "PATCH", "DELETE"} else None
    # 导入报表是 multipart，目标目录在表单的 `type` 字段里（读完 body 后 request.POST 会用缓存解析）
    form = None
    if (request.content_type or "").startswith("multipart/"):
        try:
            form = request.POST
        except Exception:  # noqa: BLE001 - 表单解析失败不影响转发
            form = None

    # 企业隔离的**写入口**兜底：积木的 saas 模式只护读路径，save / saveDb 能改别家报表。
    # 这里在转发前判一次归属，命中直接 403，请求不会到达 Spring；
    # 目标目录不是末级目录（还有子目录）同样在这里拦下。
    try:
        ownership.check(
            rest,
            body,
            identity.get("enterprise_id", ""),
            request.META.get("QUERY_STRING", ""),
            form=form,
        )
    except ownership.ReportAccessDenied as denied:
        return _denied(denied, rest)
    except ownership.ReportTargetInvalid as invalid:
        return _invalid_target(invalid)

    # 报表 AI（生成 / 处理报表）：调用前先做预算校验，余额不足直接拦在这里，不发给上游
    if (rest or "").startswith(ai_budget.AI_PATH_PREFIX):
        blocked = _ai_budget_gate(request, identity)
        if blocked is not None:
            return blocked

    url = upstream_url(rest, request.META.get("QUERY_STRING", ""))
    headers = {
        name: request.headers[name] for name in PASS_REQUEST_HEADERS if request.headers.get(name)
    }
    headers["Accept-Encoding"] = "identity"  # 不做压缩，避免二次解码
    headers.update(_identity_headers(identity))

    timeout = (5, int(getattr(settings, "JIMU_TIMEOUT", 30)))

    try:
        upstream = requests.request(
            request.method,
            url,
            headers=headers,
            data=body,
            stream=True,
            allow_redirects=False,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        logger.warning("报表代理失败 %s %s: %s", request.method, url, exc)
        return _error("无法连接业务后端（Spring Boot :8080）。")

    content_type = upstream.headers.get("Content-Type", "")
    # 上游要下发给浏览器的 Cookie（签名票据 JM_TICKET_X）：必须在读取 body / close 之前抓
    upstream_cookies = _upstream_cookies(upstream)
    # 注意：HttpResponse 的 Content-Type 是 `content_type=` 参数，不能当普通 header 传，
    # 其余头统一放进 `headers=`（Django 4.2+ 支持）。
    extra_headers: dict[str, str] = {}
    for name in PASS_RESPONSE_HEADERS:
        if name == "Content-Type":
            continue
        value = upstream.headers.get(name)
        if value:
            extra_headers[name] = value

    location = upstream.headers.get("Location")
    if location:
        base = (settings.JIMU_BASE_URL or "").rstrip("/")
        extra_headers["Location"] = location.replace(base, "") if base else location

    # 事件流（报表 AI 生成）：URL 里带着上游地址，边转发边剥掉，前端拿到站内相对路径
    if content_type.startswith(SSE_TYPE):
        base = (settings.JIMU_BASE_URL or "").rstrip("/")
        response = StreamingHttpResponse(
            _iter_upstream(upstream, base.encode() if base else None),
            status=upstream.status_code,
            content_type=content_type,
            headers=extra_headers,
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["X-Accel-Buffering"] = "no"
        response["Cache-Control"] = "no-cache"
        _apply_upstream_cookies(response, upstream_cookies)
        return response

    # 文本类：整段改写后再返回（体积可控，且不会破坏中文编码）
    if any(content_type.startswith(kind) for kind in REWRITE_TYPES):
        raw = upstream.content
        upstream.close()
        if len(raw) <= MAX_REWRITE_BYTES:
            # 上游是 UTF-8（积木报表全站 UTF-8）。requests 对没有 charset 的 text/* 会
            # 猜 ISO-8859-1，直接用它解码会把中文变成乱码，所以先按 UTF-8 试。
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                charset = upstream.encoding or "utf-8"
                try:
                    text = raw.decode(charset, errors="replace")
                except LookupError:
                    text = raw.decode("utf-8", errors="replace")
            base_type = content_type.split(";")[0].strip() or "text/html"
            response = HttpResponse(
                _rewrite_body(text),
                status=upstream.status_code,
                content_type=f"{base_type}; charset=utf-8",
                headers=extra_headers,
            )
            _apply_upstream_cookies(response, upstream_cookies)
            return response
        response = HttpResponse(
            raw,
            status=upstream.status_code,
            content_type=content_type or "text/html; charset=utf-8",
            headers=extra_headers,
        )
        _apply_upstream_cookies(response, upstream_cookies)
        return response

    response = StreamingHttpResponse(
        upstream.iter_content(chunk_size=16 * 1024),
        status=upstream.status_code,
        content_type=content_type or "application/octet-stream",
        headers=extra_headers,
    )
    response["X-Content-Type-Options"] = "nosniff"
    _apply_upstream_cookies(response, upstream_cookies)
    return response
