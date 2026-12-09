"""报表数据导出（按企业隔离，支持 CSV / XLSX）。

**导出的是「数据集数据行」**，不是积木渲染出来的版式：
表头 = 数据集查询的字段名，内容 = 该 SQL 查出来的结果行。原因：

* CSV 本身就只能是扁平表格，版式无意义；
* 版式导出（合并单元格、样式、公式）由积木自己的导出按钮负责，
  在旁边再实现一套渲染只会两边不一致。

隔离口径与报表列表/代理完全一致：只导出 ``jimu_report.tenant_id`` 等于当前企业的报表。
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, time
from decimal import Decimal

from django.db import connection
from django.utils import timezone

from apps.report import ownership
from apps.common.exceptions import BadRequest, Forbidden, NotFound

#: 单次导出的行数上限。超过就拒绝，而不是静默截断——
#: 截断会让「文件内容」与「所选报表」不一致，违背导出的可信性。
MAX_ROWS = 50_000

FORMAT_CSV = "csv"
FORMAT_XLSX = "xlsx"
ALLOWED_FORMATS = (FORMAT_CSV, FORMAT_XLSX)

CONTENT_TYPES = {
    FORMAT_CSV: "text/csv; charset=utf-8",
    FORMAT_XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

#: 前端格式选择器的数据源（顺序即默认顺序，首个 = 默认选中）。
#:
#: 放在后端而不是前端硬编码：新增一种格式时只需改这里 + ``to_xxx``，
#: 前端不需要跟着改，也就不会出现「前端写死几个选项、后端多支持一种却不显示」。
#: 注意：这里只列**表格类**格式。积木自带的「导出报表配置」是 JSON 模板，
#: 与本功能无关，不要混进来。
FORMATS = [
    {"value": FORMAT_XLSX, "label": "Excel 工作簿（.xlsx）"},
    {"value": FORMAT_CSV, "label": "CSV 文本（.csv）"},
]

#: 只允许只读查询：数据集是管理员配置的，但不能因此把 DML/DDL 放进来执行
_READONLY = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
#: 积木的模板变量（``${dbCode}`` 之类）在 Django 侧没有取值上下文，遇到就拒绝
_TEMPLATE_VAR = re.compile(r"\$\{[^}]*\}")
#: CSV 注入：以这些字符开头的单元格在 Excel 里会被当公式执行
_INJECTION_PREFIX = ("=", "+", "-", "@")
_ILLEGAL_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


class ExportError(BadRequest):
    """可预期的导出失败：返回给前端的是可读原因，不是 500。"""


def _fetch(sql: str, params: list | None = None) -> list[tuple]:
    with connection.cursor() as cursor:
        cursor.execute(sql, params or [])
        return cursor.fetchall()


def list_reports(enterprise_id: str) -> list[dict]:
    """本企业可见的报表（未删除）。``tenant_id`` 为空的历史数据不下发。"""
    owner = (enterprise_id or "").strip()
    if not owner:
        return []
    rows = _fetch(
        """
        SELECT id, name, ISNULL(note, '') AS note, update_time
        FROM jimu_report
        WHERE del_flag = 0 AND tenant_id = %s
        ORDER BY update_time DESC, name
        """,
        [owner],
    )
    return [
        {
            "id": row[0],
            "name": row[1] or "未命名报表",
            "note": row[2] or "",
            "updateTime": row[3].strftime("%Y-%m-%d %H:%M") if row[3] else "",
        }
        for row in rows
    ]


def _report_name(report_id: str) -> str:
    rows = _fetch("SELECT name FROM jimu_report WHERE id = %s AND del_flag = 0", [report_id])
    if not rows:
        raise NotFound("报表不存在或已删除")
    return rows[0][0] or "未命名报表"


def _dataset_sql(report_id: str) -> tuple[str, str]:
    """取该报表第一个有动态 SQL 的数据集，返回 ``(数据集名, SQL)``。"""
    rows = _fetch(
        """
        SELECT TOP 1 ISNULL(db_ch_name, ''), db_dyn_sql
        FROM jimu_report_db
        WHERE jimu_report_id = %s
          AND db_dyn_sql IS NOT NULL
          AND LTRIM(RTRIM(db_dyn_sql)) <> ''
        ORDER BY create_time
        """,
        [report_id],
    )
    if not rows:
        raise ExportError("该报表没有可导出的数据集（数据集为空，或只用了 API / 文件数据集）")
    return rows[0][0] or "数据集", rows[0][1]


def _assert_readonly(sql: str) -> None:
    text = sql.strip()
    if not _READONLY.match(text):
        raise ExportError("数据集不是只读查询（只允许 SELECT / WITH），为安全起见拒绝导出")
    if _TEMPLATE_VAR.search(text):
        raise ExportError("数据集包含 ${...} 参数变量，Django 侧无法取值，请先在积木里预览后再导出")
    # 单语句：防止 `select ...; delete ...` 这种堆叠
    parts = [chunk for chunk in text.split(";") if chunk.strip()]
    if len(parts) > 1:
        raise ExportError("数据集包含多条 SQL 语句，只允许单条只读查询")


def fetch_table(report_id: str) -> tuple[list[str], list[tuple]]:
    """执行数据集 SQL，返回 ``(字段名, 数据行)``。"""
    _dataset_name, sql = _dataset_sql(report_id)
    _assert_readonly(sql)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql)
            headers = [col[0] for col in cursor.description] if cursor.description else []
            if not headers:
                raise ExportError("数据集没有返回任何字段，无法导出")
            rows = cursor.fetchmany(MAX_ROWS + 1)
    except ExportError:
        raise
    except Exception as exc:  # noqa: BLE001 - 数据库错误转成可读提示
        message = str(exc).splitlines()[0][:180]
        raise ExportError(f"数据集查询失败：{message}") from exc

    if len(rows) > MAX_ROWS:
        raise ExportError(
            f"数据量超过 {MAX_ROWS} 行上限，为避免导出不完整已取消。请缩小数据范围后重试"
        )
    return headers, rows


def _csv_cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).decode("utf-8", "replace")
    elif isinstance(value, (datetime, date, time)):
        value = value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    elif isinstance(value, bool):
        value = "1" if value else "0"
    elif not isinstance(value, str):
        value = str(value)
    # 公式注入：加前导单引号，Excel 会按文本处理
    if value[:1] in _INJECTION_PREFIX:
        return "'" + value
    return value


def to_csv(headers: list[str], rows: list[tuple]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([_csv_cell(h) for h in headers])
    for row in rows:
        writer.writerow([_csv_cell(value) for value in row])
    # BOM 让 Excel 正确识别 UTF-8（否则中文乱码）
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def _xlsx_cell(value):
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", "replace")
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        # openpyxl 不接受带时区的 datetime（项目开了 USE_TZ=True，库里读出来都是 aware）
        if timezone.is_aware(value):
            value = timezone.localtime(value).replace(tzinfo=None)
        return value
    if isinstance(value, (date, time, int, float)) or value is None:
        return value
    return str(value)


def to_xlsx(headers: list[str], rows: list[tuple], sheet_title: str) -> bytes:
    from openpyxl import Workbook

    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet(title=_sheet_title(sheet_title))
    sheet.append([str(h) for h in headers])
    for row in rows:
        sheet.append([_xlsx_cell(value) for value in row])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def _sheet_title(raw: str) -> str:
    """Sheet 名不能超过 31 字符，且不能含 : \\ / ? * [ ]。"""
    cleaned = re.sub(r"[:\\/?*\[\]]", "_", (raw or "").strip()) or "数据"
    return cleaned[:31]


def safe_filename(name: str, fmt: str) -> str:
    cleaned = _ILLEGAL_FILENAME.sub("_", (name or "").strip()).strip(" .") or "报表"
    return f"{cleaned[:80]}.{fmt}"


def build(report_id: str, fmt: str, enterprise_id: str) -> tuple[str, bytes, str]:
    """生成导出文件，返回 ``(文件名, 内容, content-type)``。

    归属校验放在这里做，避免调用方漏掉；越权一律 404（不泄露报表是否存在）。
    """
    if fmt not in ALLOWED_FORMATS:
        raise BadRequest("导出格式只支持 csv / xlsx")

    owner = ownership._owner_of(report_id)
    if owner is None:
        raise NotFound("报表不存在或已删除")
    mine = (enterprise_id or "").strip()
    if owner != mine:
        raise Forbidden("该报表属于其它企业，当前账号无权导出")

    name = _report_name(report_id)
    headers, rows = fetch_table(report_id)
    content = to_csv(headers, rows) if fmt == FORMAT_CSV else to_xlsx(headers, rows, name)
    return safe_filename(name, fmt), content, CONTENT_TYPES[fmt]
