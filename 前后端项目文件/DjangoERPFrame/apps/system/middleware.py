"""操作日志采集中间件。

**写入时机**：请求进入时只做「快照」，真正落库在**响应生成之后**（视图、权限校验、
异常兜底都跑完了），因为「操作结果 / 耗时 / HTTP 状态」只有这时候才知道。
``process_exception`` 里也兜一次，保证视图抛异常（500）同样留下审计痕迹。

**企业归属**：``enterprise_id`` 在请求**进入时**捕获，而不是写库时再读 —— 超级管理员
「切换企业」这个请求本身会在事务里改掉 ``User.enterprise_id``；如果写库时读，这条切换动作
会被记到**新企业**，而它实际发生在**原企业**。同一请求后续的其它操作才属于新企业。

**不影响业务**：所有异常都被吞掉并只记 error 日志；即使审计表不可写，接口也照常返回。
"""
from __future__ import annotations

import json
import logging
import time

from apps.system import operation_logs
from apps.system.models import OP_RESULT_FAIL, OP_RESULT_SUCCESS

logger = logging.getLogger("apps.operation")

# 响应体超过这个大小就不解析（列表接口可能很大，没必要为了取「对象名」把它全读进内存）
MAX_BODY_BYTES = 256 * 1024


class OperationLogMiddleware:
    #: 「静默」请求头：前端自动刷新 / 切换后的内部补拉会带上它，后端据此跳过采集。
    #: 只对 GET 生效 —— 写操作必须留痕，客户端无权隐藏（见 ``_is_quiet``）。
    QUIET_HEADER = "X-Quiet"

    def __init__(self, get_response):
        self.get_response = get_response

    @classmethod
    def _is_quiet(cls, request) -> bool:
        """这条请求是否属于「自动刷新」，不该记成一次人工查看。

        为什么允许前端声明：审计要记的是「人看了什么」，而不是「页面自动刷了几次」。
        操作日志页每 15 秒轮询一次、切企业后补拉列表，这些都是程序行为；
        若不排除，日志表会被自己的轮询刷满（每页每小时 240 条）。
        **安全边界**：只认 GET。POST/PUT/DELETE 即使带了 ``X-Quiet`` 也照常记，
        避免客户端藏起增删改动作。
        """
        if (request.method or "").upper() != "GET":
            return False
        return (request.headers.get(cls.QUIET_HEADER) or "").strip() == "1"

    def __call__(self, request):
        # —— 请求进入：只做一次快照（删除请求会额外查一次对象名）与计时 ——
        started = time.perf_counter()
        path = request.path or ""
        method = (request.method or "").upper()
        record = operation_logs.should_record(method, path) and not self._is_quiet(request)

        user = getattr(request, "user", None)
        snapshot = None
        if record and user is not None and getattr(user, "is_authenticated", False):
            snapshot = {
                "user": user,
                # 关键：企业取「进入请求时」的值，切换企业那条记录才归属原企业
                "enterprise_id": (getattr(user, "enterprise_id", "") or "").strip(),
                "module_path": (request.headers.get("X-Page-Path") or "").strip()[:255],
                "button": (request.headers.get("X-Action-Name") or "").strip()[:32],
                # 删除类请求：对象行马上就不在了，**删前**把中文名取好，日志里才不会只剩内码
                "target_name": self._target_name_hint(method, path),
            }

        response = self.get_response(request)

        if snapshot is not None:
            try:
                self._write(request, response, snapshot, started)
            except Exception:  # noqa: BLE001 - 采集失败绝不影响响应
                logger.exception("操作日志采集失败：%s %s", method, path)
        return response

    def process_exception(self, request, exception):  # noqa: ANN001 - Django 钩子签名
        """视图抛异常时也留一行（Django 随后会用 500 响应，但拿不到 response 对象）。"""
        if not operation_logs.should_record(
            (request.method or "").upper(), request.path or ""
        ) or self._is_quiet(request):
            return None
        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return None
        try:
            self._write(
                request,
                None,
                {
                    "user": user,
                    "enterprise_id": (getattr(user, "enterprise_id", "") or "").strip(),
                    "module_path": (request.headers.get("X-Page-Path") or "").strip()[:255],
                    "button": (request.headers.get("X-Action-Name") or "").strip()[:32],
                    "target_name": "",
                },
                None,
                error=exception,
            )
        except Exception:  # noqa: BLE001
            logger.exception("操作日志采集失败（异常路径）")
        return None

    # ------------------------------------------------------------------
    @staticmethod
    def _target_name_hint(method: str, path: str) -> str:
        """删除请求在**执行前**取一次对象中文名（取不到返回空串）。

        为什么只在删除时做：删完那一行就没了，展示时的「按内码回查名字」会落空，
        日志里就只能看到内码。新增/修改/审核的对象在写日志时仍然存在，无需提前查。
        失败一律吞掉 —— 审计取名字不能影响业务请求。
        """
        if method != "DELETE":
            return ""
        try:
            target_type = operation_logs.resource_label(path)
            target_id = operation_logs.object_id_of(path)
            return operation_logs.resolve_target_name(target_type, target_id)[:64]
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _payload_of(response) -> dict:
        """尽力解析响应体里的业务信封（``{"code":..,"msg":..,"data":..}``）。"""
        if response is None:
            return {}
        try:
            if getattr(response, "streaming", False):
                return {}
            raw = response.content or b""
            if not raw or len(raw) > MAX_BODY_BYTES:
                return {}
            data = json.loads(raw.decode("utf-8", errors="ignore"))
            return data if isinstance(data, dict) else {}
        except Exception:  # noqa: BLE001 - 非 JSON 响应（如文件下载）直接放弃解析
            return {}

    def _write(self, request, response, snapshot, started, error=None) -> None:
        # 幂等：异常路径下 __call__ 与 process_exception 可能都想写，只留第一条
        if getattr(request, "_oplog_recorded", False):
            return
        request._oplog_recorded = True

        payload = self._payload_of(response)
        http_status = int(getattr(response, "status_code", 500) if response is not None else 500)
        biz_code = int(payload.get("code", http_status) or http_status)

        # 成功判定：HTTP 2xx 且业务码 200；其余（含视图异常）都算失败
        ok = error is None and 200 <= http_status < 300 and biz_code == 200
        result = OP_RESULT_SUCCESS if ok else OP_RESULT_FAIL
        error_msg = ""
        if not ok:
            error_msg = str(payload.get("msg") or (str(error) if error else "") or "")

        method = (request.method or "").upper()
        path = request.path or ""
        action = operation_logs.infer_action(method, path)
        target_type = operation_logs.resource_label(path)
        # 模块 + 顶栏：进入的侧边栏模块若启用了顶栏，同时补上本次进入的顶栏菜单项；
        # 未启用顶栏时 topbar / topbar_item 均为空串（不添加任何顶栏信息）
        nav = operation_logs.resolve_nav(
            snapshot["module_path"], path, snapshot["enterprise_id"]
        )
        # 首页（工作台）不参与审计：与个人中心同口径，所有账号共有的门户不产生操作日志
        if operation_logs.is_ignored_module(nav["module"], snapshot["module_path"]):
            return
        target, target_id = operation_logs.target_of(
            request, payload, target_type, snapshot.get("target_name", "")
        )
        duration_ms = int((time.perf_counter() - started) * 1000) if started else 0

        operation_logs.record_operation(
            user=snapshot["user"],
            enterprise_id=snapshot["enterprise_id"],
            method=method,
            path=path,
            module=nav["module"],
            module_path=snapshot["module_path"],
            topbar=nav["topbar"],
            topbar_item=nav["topbar_item"],
            button=operation_logs.button_text(action, target_type, snapshot["button"], path),
            target_type=target_type,
            target=target,
            target_id=target_id,
            action=action,
            result=result,
            http_status=http_status,
            biz_code=biz_code,
            error_msg=error_msg,
            duration_ms=duration_ms,
            ip=_client_ip(request),
            user_agent=(request.headers.get("User-Agent") or "")[:255],
        )


def _client_ip(request) -> str:
    """来源 IP：与登录日志同一套口径（可信代理才信 XFF），这里直接复用解析器。"""
    try:
        from apps.system import client_ip as client_ip_service

        return client_ip_service.resolve(request).ip or ""
    except Exception:  # noqa: BLE001 - 取不到 IP 不影响审计
        return (request.META.get("REMOTE_ADDR") or "")[:64]
