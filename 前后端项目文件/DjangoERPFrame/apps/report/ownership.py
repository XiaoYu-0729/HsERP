"""报表归属（企业隔离）的**代理层**闸门。

为什么需要这一层
----------------
积木自带的 saas 模式（`saasMode=tenant`）只覆盖**读**路径：

* 列表查询会拼 `and jr.tenant_id = :tenantId`；
* 按 id 取报表时 `SaasModeSecurityUtil` 会比对归属。

但**写**路径不校验归属 —— 实测（管理员权限 + 另一个企业）可以：

* `POST /jmreport/save` 覆盖别家企业的报表（name / json_str 被改）；
* `POST /jmreport/saveDb` 给别家企业的报表新增数据集。

所以这里在 Django 转发**之前**做一次归属判定，命中即 403，请求不会到达 Spring。

判定规则
--------
1. 从路径的各段里找形如雪花 ID 的片段（16~24 位数字），以及请求体里的
   `designerObj.id` / `reportId` / `jimuReportId`，逐个查 `jimu_report.tenant_id`；
2. 记录不存在 → 放行（新建报表时就是这种：id 由前端生成，落库发生在 save 里）；
3. 记录存在但 `tenant_id` 为空 → 拒绝（历史数据没归属，宁可拦住让人指派，
   也不能默认「谁都能改」）；`tenant_id` 与当前企业不一致 → 拒绝。

**目录（积木里叫「分类」）同样是越权重灾区**：saas 只给列表 SQL 拼了租户条件，
`category/getById` / `category/edit` / `category/deleteById` 全都不判归属——
实测另一个企业能把别家目录改名，连 `tenant_id` 都会被改写成自己。
所以这里也对 `/category/**` 做同样的归属判定（详见 `_check_directories`）。

**末级目录规则**：只有「没有子目录」的目录能作为报表的存储位置
（详见 `_check_leaf_target`）。前端已经置灰并禁止选中父目录，这里是**后端兜底**：
保存 / 移动 / 批量移动 / 导入都要过这道闸，直接构造请求也绕不过去；
目标目录的归属按**实时**查库判定（不走 30s 缓存），跨企业依旧是 403。

不做企业裁剪的路径（`EXEMPT_PREFIXES`）都是「与具体报表无关」的：票据入口、
静态资源、报表列表首屏（列表由 Spring 按租户过滤，首屏只是个空壳）。
"""
from __future__ import annotations

import json
import logging
import re
import threading

from django.db import connection

logger = logging.getLogger(__name__)

#: 路径里出现雪花 ID 的判定（积木主键是 19 位数字；留宽一点兼容早期数据）
_ID_SEGMENT = re.compile(r"^\d{16,24}$")

#: 与具体报表无关的路径前缀：不做归属校验
#:
#: 刻意**不**豁免 `show` / `loadTableData` / `save` / `saveDb` —— 这些都能间接
#: 读到或写到某一张报表，必须走归属判定（`show` 的 id 既可能在路径也可能在请求体）。
EXEMPT_PREFIXES = (
    "erp-entry",
    "list",
    "userinfo",
    # 报表列表 / 首屏：Spring 的 saas 拦截器已按 tenant_id 过滤，
    # 且这里没有 id 可判（`reportType` 是目录 id，但列表结果已被租户过滤，不会漏数据）
    "query/report/",
    "desreport_/",
)

#: 目录（`jimu_report_category`）相关路径前缀
_CATEGORY_PATH_PREFIX = "category/"

#: 可能承载**目录 id** 的键（查询串与请求体共用）。
#:
#: `reportType` 是报表列表的「按目录过滤」参数，值就是分类 id；
#: `categoryIds` 出现在批量移动 / 目录排序的请求体里（可能是数组）；
#: `type` / `toParentId` / `formParentId` 是「移动报表到某个目录」的目标 / 来源目录。
_CATEGORY_ID_KEYS = (
    "id",
    "parentId",
    "parent_id",
    "categoryId",
    "categoryIds",
    "targetId",
    "targetCategoryId",
    "folderId",
    "type",
    "toParentId",
    "formParentId",
)

#: 请求体里可能带报表 id 的键（含嵌套的 designerObj.id）
_BODY_ID_KEYS = ("jimuReportId", "reportId", "id")
_BODY_NESTED = ("designerObj", "designer", "report")

#: 「报表存到哪个目录」的写接口 —— 目标必须是**末级目录**（没有子目录）。
#:
#: 为什么要在这一层管：积木自己的保存 / 移动接口不校验目标目录是不是末级，
#: 前端就算置灰了，直接构造请求仍然可以把报表塞进一个还有子目录的节点里，
#: 于是「父目录」既是容器又是存储位置，目录语义就乱了。
#:
#: 这里只做**规则**判定；跨企业的目标目录由归属判定（`_check_directories` /
#: `_check_leaf_target` 里的 owner 比较）负责，两者都不放宽。
_LEAF_TARGET_PREFIXES = (
    "save",
    "category/updateJmTypeByCategoryId",
    "category/batchMoveFilesAndFolder",
    "importReportConfig",
)

#: 表示「未归类」的取值：不是真实目录，不参与末级判定
_NO_DIR_VALUES = {"", "0", "null", "none"}

#: 请求体里可能带**数据源** id 的键。
#:
#: 数据源是「取数入口」：`loadTableData` / `queryFieldBySql` / `testConnection` 只认
#: `dbSource`，不经过报表归属校验。不单独判它的话，A 企业可以拿 B 企业的数据源 id
#: 直接查库（报表看不了，但数据能读出来）。
_BODY_SOURCE_KEYS = ("dbSource", "dataSourceId", "dbSourceId")

_CACHE: dict[str, tuple[float, str | None]] = {}
_CACHE_TTL = 30.0
_LOCK = threading.Lock()


class ReportAccessDenied(Exception):
    """跨企业访问报表 / 目录。"""

    def __init__(self, report_id: str, owner: str, mine: str, kind: str = "report") -> None:
        self.report_id = report_id
        self.owner = owner
        self.mine = mine
        self.kind = kind
        message = "无权访问其它企业的目录" if kind == "dir" else "无权访问其它企业的报表"
        super().__init__(message)


class ReportTargetInvalid(Exception):
    """目标目录不可用：不存在 / 不是末级目录。

    与 :class:`ReportAccessDenied` 分开：那个是**越权**（403，安全语义），
    这个是**业务规则**（目录还有子目录），用 200 + `success:false` 回给积木，
    前端才会把它当成一条普通错误提示展示出来，而不是「资源不可访问」。
    """

    def __init__(self, message: str, code: int = 400) -> None:
        self.message = message
        self.code = code
        super().__init__(message)


def _owner_of(report_id: str) -> str | None:
    """报表所属企业；报表不存在返回 None（与「存在但没归属」区分开）。"""
    import time

    now = time.monotonic()
    with _LOCK:
        hit = _CACHE.get(report_id)
    if hit and now - hit[0] < _CACHE_TTL:
        return hit[1]

    owner: str | None = None
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT tenant_id FROM jimu_report WHERE id = %s", [report_id])
            row = cursor.fetchone()
        if row is not None:
            owner = (row[0] or "").strip()
    except Exception:  # noqa: BLE001 - 查询失败时放行，别把报表页整挂
        logger.warning("查询报表归属失败：id=%s", report_id, exc_info=True)
        return None

    with _LOCK:
        _CACHE[report_id] = (now, owner)
    return owner


def invalidate(report_id: str) -> None:
    """报表归属发生变化（新建 / 转移）时清缓存。"""
    with _LOCK:
        _CACHE.pop(report_id, None)


def _path_ids(rest: str) -> list[str]:
    ids: list[str] = []
    for segment in (rest or "").split("/"):
        if _ID_SEGMENT.match(segment):
            ids.append(segment)
    return ids


def _body_ids(body: bytes | None) -> list[str]:
    if not body:
        return []
    try:
        payload = json.loads(body.decode("utf-8", "ignore"))
    except Exception:  # noqa: BLE001 - 非 JSON 请求体（表单等）不需要看
        return []
    ids: list[str] = []
    if isinstance(payload, dict):
        for key in _BODY_ID_KEYS:
            value = payload.get(key)
            if isinstance(value, str) and value:
                ids.append(value)
        for key in _BODY_NESTED:
            nested = payload.get(key)
            if isinstance(nested, dict):
                value = nested.get("id")
                if isinstance(value, str) and value:
                    ids.append(value)
    return ids


def _owner_of_source(source_id: str) -> str | None:
    """数据源所属企业；不存在返回 None。"""
    import time

    key = "src:" + source_id
    now = time.monotonic()
    with _LOCK:
        hit = _CACHE.get(key)
    if hit and now - hit[0] < _CACHE_TTL:
        return hit[1]

    owner: str | None = None
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT tenant_id FROM jimu_report_data_source WHERE id = %s", [source_id]
            )
            row = cursor.fetchone()
        if row is not None:
            owner = (row[0] or "").strip()
    except Exception:  # noqa: BLE001
        logger.warning("查询数据源归属失败：id=%s", source_id, exc_info=True)
        return None

    with _LOCK:
        _CACHE[key] = (now, owner)
    return owner


def _body_source_ids(body: bytes | None) -> list[str]:
    if not body:
        return []
    try:
        payload = json.loads(body.decode("utf-8", "ignore"))
    except Exception:  # noqa: BLE001
        return []
    if not isinstance(payload, dict):
        return []
    return [
        value
        for key in _BODY_SOURCE_KEYS
        if isinstance(value := payload.get(key), str) and value
    ]


def _owner_of_category(category_id: str) -> str | None:
    """目录所属企业；目录不存在返回 None。"""
    import time

    key = "cat:" + category_id
    now = time.monotonic()
    with _LOCK:
        hit = _CACHE.get(key)
    if hit and now - hit[0] < _CACHE_TTL:
        return hit[1]

    owner: str | None = None
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT tenant_id FROM jimu_report_category WHERE id = %s", [category_id]
            )
            row = cursor.fetchone()
        if row is not None:
            owner = (row[0] or "").strip()
    except Exception:  # noqa: BLE001
        logger.warning("查询目录归属失败：id=%s", category_id, exc_info=True)
        return None

    with _LOCK:
        _CACHE[key] = (now, owner)
    return owner


def invalidate_dir(category_id: str) -> None:
    """目录归属变化（新增 / 移动）后清缓存。"""
    with _LOCK:
        _CACHE.pop("cat:" + str(category_id), None)


def _json_payload(body: bytes | None):
    """把请求体解析成 dict；非 JSON 返回 None。"""
    if not body:
        return None
    try:
        payload = json.loads(body.decode("utf-8", "ignore"))
    except Exception:  # noqa: BLE001 - 非 JSON 请求体（表单等）不需要看
        return None
    return payload if isinstance(payload, dict) else None


def _collect_category_ids(container, out: list[str]) -> None:
    """从 dict / list 里递归收集目录 id（键名命中 `_CATEGORY_ID_KEYS`）。"""
    if isinstance(container, list):
        for item in container:
            _collect_category_ids(item, out)
        return
    if not isinstance(container, dict):
        return
    for key, value in container.items():
        if key in _CATEGORY_ID_KEYS:
            if isinstance(value, str):
                if _ID_SEGMENT.match(value.strip()):
                    out.append(value.strip())
            elif isinstance(value, (list, dict)):
                _collect_category_ids(value, out)
        elif isinstance(value, (list, dict)):
            _collect_category_ids(value, out)


def _category_ids(rest: str, body: bytes | None, query: str) -> list[str]:
    """本次请求可能涉及的目录 id。

    `category/add` 的新 id 由服务端生成，请求体里只有 `parentId`——父级也要判归属，
    否则可以把新目录挂到别家的目录树下。
    """
    ids: list[str] = []
    for segment in (rest or "").split("/"):
        if _ID_SEGMENT.match(segment):
            ids.append(segment)
    for raw in _query_values(query).values():
        for value in raw:
            if _ID_SEGMENT.match(value.strip()):
                ids.append(value.strip())
    payload = _json_payload(body)
    if payload:
        _collect_category_ids(payload, ids)
    return ids


def _query_values(query: str) -> dict[str, list[str]]:
    if not query:
        return {}
    from urllib.parse import parse_qs

    return parse_qs(query, keep_blank_values=True)


def _check_directories(rest: str, body: bytes | None, mine: str, query: str) -> None:
    """目录的归属判定：命中跨企业抛 :class:`ReportAccessDenied`（kind=folder）。"""
    for category_id in set(_category_ids(rest, body, query)):
        owner = _owner_of_category(category_id)
        if owner is None:  # 还不存在：新增 / 尚未提交，放行
            continue
        if not owner:
            logger.warning("目录 %s 没有所属企业，已按「不可访问」处理", category_id)
            raise ReportAccessDenied(category_id, "", mine, kind="dir")
        if owner != mine:
            raise ReportAccessDenied(category_id, owner, mine, kind="dir")


def _child_dir_count(category_id: str, enterprise_id: str) -> int:
    """该目录下的**直接子目录**数量（只数本企业的）。

    口径与 `/api/report/dirs/` 的 `childCount` 一致：`parent_id = id` 且未删除。
    不做缓存 —— 建完子目录立刻「保存报表」时必须马上生效，
    而目录量很小、建了一条索引之外的 COUNT，代价可以忽略。
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM jimu_report_category
                WHERE parent_id = %s
                  AND tenant_id = %s
                  AND (del_flag = 0 OR del_flag IS NULL)
                """,
                [category_id, enterprise_id],
            )
            row = cursor.fetchone()
        return int(row[0]) if row else 0
    except Exception:  # noqa: BLE001 - 与其它归属查询同策略：查不到不阻断，但要留痕
        logger.warning("查询子目录数量失败：id=%s", category_id, exc_info=True)
        return 0


def _target_dir_id(path: str, payload, form) -> str:
    """本次写请求要把报表放到哪个目录；没有（未归类）返回空串。"""
    if path == "save":
        designer = (payload or {}).get("designerObj") if isinstance(payload, dict) else None
        candidates = []
        if isinstance(designer, dict):
            candidates.append(designer.get("type"))
        if isinstance(payload, dict):
            candidates.append(payload.get("type"))
        for raw in candidates:
            value = (str(raw) if raw is not None else "").strip()
            if value:
                return value
        return ""
    if path.startswith("category/updateJmTypeByCategoryId"):
        raw = (payload or {}).get("type") if isinstance(payload, dict) else None
        return (str(raw) if raw is not None else "").strip()
    if path.startswith("category/batchMoveFilesAndFolder"):
        raw = (payload or {}).get("toParentId") if isinstance(payload, dict) else None
        return (str(raw) if raw is not None else "").strip()
    if path.startswith("importReportConfig"):
        # 导入报表是 multipart 表单，目标目录在 `type` 字段里
        if form is None:
            return ""
        raw = form.get("type") if hasattr(form, "get") else None
        return (str(raw) if raw is not None else "").strip()
    return ""


def _category_owner_fresh(category_id: str) -> str | None:
    """目录归属，**不复用 30s 缓存**。

    保存 / 移动的目标目录必须按「此刻」的归属判定：缓存是给列表这类高频读用的，
    把缓存用在写入口上会留出一个最长 30 秒的窗口（目录刚被划走仍按旧归属放行）。
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT tenant_id FROM jimu_report_category WHERE id = %s", [category_id]
            )
            row = cursor.fetchone()
    except Exception:  # noqa: BLE001
        logger.warning("查询目录归属失败：id=%s", category_id, exc_info=True)
        return None
    if row is None:
        return None
    return (row[0] or "").strip()


def _check_leaf_target(path: str, body: bytes | None, form, mine: str) -> None:
    """「报表只能存到末级目录」的后端闸门。

    判定顺序（任何一步不过就抛异常，请求不会到达 Spring）：

    1. 取目标目录 id（保存 / 移动 / 批量移动 / 导入各取各的字段）；
    2. 空值或 `'0'` = 未归类，不属于「存到有子目录的节点」，跳过；
    3. 目标目录必须存在，且**属于当前企业**（不存在 → 400；不属于 → 403 越权）；
    4. 目标目录不能有直接子目录，否则 400。
    """
    if not any(path.startswith(prefix) for prefix in _LEAF_TARGET_PREFIXES):
        return

    target = _target_dir_id(path, _json_payload(body), form)
    if target.strip().lower() in _NO_DIR_VALUES:
        return
    if not _ID_SEGMENT.match(target):
        raise ReportTargetInvalid("目标目录无效，请重新选择目录后再保存")
    if not mine:
        raise ReportTargetInvalid("当前账号未绑定企业，无法保存报表")

    owner = _category_owner_fresh(target)
    if owner is None:
        raise ReportTargetInvalid("目标目录不存在，请刷新页面后重新选择")
    if not owner:
        logger.warning("目标目录 %s 没有所属企业，已拒绝保存", target)
        raise ReportTargetInvalid("目标目录没有所属企业，已拒绝本次操作")
    if owner != mine:
        # 越权：按跨企业访问处理（403），不走业务提示
        raise ReportAccessDenied(target, owner, mine, kind="dir")

    if _child_dir_count(target, mine) > 0:
        raise ReportTargetInvalid("该目录下还有子目录，报表只能保存到没有子目录的末级目录")


def check(
    rest: str,
    body: bytes | None,
    enterprise_id: str,
    query: str = "",
    form=None,
) -> None:
    """命中跨企业访问 / 非法目标目录时抛异常；否则静默返回。

    `form` 只在 multipart 请求（导入报表）里用得上，传 `request.POST` 即可。
    """
    path = (rest or "").lstrip("/")
    if any(path.startswith(prefix) for prefix in EXEMPT_PREFIXES):
        return
    mine = (enterprise_id or "").strip()

    # 目录先判：category/edit 之类的请求体里没有报表 id，
    # 但如果把 `id` 当报表 id 去查，会得到「报表不存在 → 放行」，等于没判。
    if path.startswith(_CATEGORY_PATH_PREFIX):
        _check_directories(path, body, mine, query)
        _check_leaf_target(path, body, form, mine)
        return

    for report_id in {*_path_ids(path), *_body_ids(body)}:
        owner = _owner_of(report_id)
        if owner is None:  # 报表还不存在：新建，放行（落库时才写归属）
            continue
        if not owner:
            logger.warning("报表 %s 没有所属企业，已按「不可访问」处理", report_id)
            raise ReportAccessDenied(report_id, "", mine)
        if owner != mine:
            raise ReportAccessDenied(report_id, owner, mine)

    for source_id in _body_source_ids(body):
        owner = _owner_of_source(source_id)
        if owner is None:  # 数据源不存在（或还没建）：交给上游报错
            continue
        if owner != mine:
            raise ReportAccessDenied(source_id, owner, mine)

    # 保存 / 导入：报表要落到哪个目录，也必须是本企业的末级目录
    _check_leaf_target(path, body, form, mine)

