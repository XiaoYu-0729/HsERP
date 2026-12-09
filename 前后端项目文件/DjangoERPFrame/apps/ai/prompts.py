"""AI 助手提示词：把「只读数据库」的红线固化在发给智能体的指令里。

**为什么约束写在提示词里、而不是只靠网关**：dsh-api-gateway 只负责把 ``prompt``
转给 DeepSeek Harness，Harness 本身并不知道业务系统希望「只读」。所以每次提问都必须
带上这份约束，且约束段放在问题之前、标明优先级——模型对「最高优先级」这类显式声明
比散落的措辞更稳。

**数据库类型可配置**：``AI_DB_TYPE`` 决定方言、元数据查询写法与可用的 MCP 工具前缀；
``AI_DB_CONNECTION_MODE`` 预留 ``direct``（业务侧直连）等后续扩展，当前只有 ``mcp``。
换库时只改环境变量，提示词会自动切换成对应的工具与方言建议。
"""
from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings

#: 所有写操作 / 结构变更的关键字（提示词里逐条点名，比「禁止写操作」这种概括更有效）
FORBIDDEN_SQL_KEYWORDS = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "UPSERT",
    "TRUNCATE",
    "DROP",
    "ALTER",
    "CREATE",
    "RENAME",
    "GRANT",
    "REVOKE",
    "EXEC",
    "CALL",
)


@dataclass(frozen=True)
class DbDialect:
    """一种数据库方言的说明（决定提示词里的工具名与元数据查法）。"""

    key: str
    label: str
    #: Harness 里 MCP 工具名前缀（与 DSH 插件注册的工具名一致）
    mcp_prefix: str
    #: 查看「有哪些表」的标准查询
    list_tables_sql: str


DIALECTS: dict[str, DbDialect] = {
    "sqlserver": DbDialect(
        key="sqlserver",
        label="SQL Server",
        mcp_prefix="mcp__sqlserver__",
        list_tables_sql=(
            "SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
            "WHERE TABLE_TYPE = 'BASE TABLE' ORDER BY TABLE_SCHEMA, TABLE_NAME"
        ),
    ),
    "oracle": DbDialect(
        key="oracle",
        label="Oracle",
        mcp_prefix="mcp__oracle__",
        list_tables_sql=(
            "SELECT OWNER, TABLE_NAME FROM ALL_TABLES ORDER BY OWNER, TABLE_NAME"
        ),
    ),
    "postgresql": DbDialect(
        key="postgresql",
        label="PostgreSQL",
        mcp_prefix="mcp__postgresql__",
        list_tables_sql=(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_type = 'BASE TABLE' ORDER BY table_schema, table_name"
        ),
    ),
    "mysql": DbDialect(
        key="mysql",
        label="MySQL",
        mcp_prefix="mcp__mysql__",
        list_tables_sql=(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_type = 'BASE TABLE' ORDER BY table_schema, table_name"
        ),
    ),
}

DEFAULT_DIALECT = "sqlserver"

#: 连接方式：决定提示词里怎么描述「怎么查」。
#: ``direct`` 是为「业务侧直连数据库」预留的口子，目前没有实现，落到提示词里也会降级说明。
CONNECTION_MODES = {
    "mcp": "通过 Harness 里已配置的 MCP 工具查询（工具名前缀 `{prefix}`）",
    "direct": "业务侧直连数据库（预留能力，当前未启用；若工具不可用请说明）",
}


def current_dialect() -> DbDialect:
    """取当前配置的方言；配错了回落到 SQL Server（默认库）。"""
    key = (getattr(settings, "AI_DB_TYPE", DEFAULT_DIALECT) or DEFAULT_DIALECT).strip().lower()
    return DIALECTS.get(key, DIALECTS[DEFAULT_DIALECT])


def current_mode() -> str:
    mode = (getattr(settings, "AI_DB_CONNECTION_MODE", "mcp") or "mcp").strip().lower()
    return mode if mode in CONNECTION_MODES else "mcp"


def db_summary() -> dict:
    """给前端「元信息」接口用的数据库口径（不含任何连接串 / 口令）。"""
    dialect = current_dialect()
    mode = current_mode()
    return {
        "type": dialect.key,
        "label": dialect.label,
        "connectionMode": mode,
        "connectionLabel": "MCP 只读工具" if mode == "mcp" else "直连（预留）",
        "description": getattr(settings, "AI_DB_DESCRIPTION", "") or "",
        "mcpPrefix": dialect.mcp_prefix,
    }


def build_prompt(
    question: str,
    identity: dict | None = None,
) -> str:
    """拼出发给智能体的完整指令：红线 → 数据范围 → 库信息 → 回答要求 → 问题。

    顺序有讲究：约束在前（模型对靠前内容权重更高），问题在最后（贴着生成位置）。

    ``identity`` 来自 ``apps.ai.identity.build_prompt_identity``：企业、用户、角色、权限、
    ``dataScope`` 的**身份快照**，不是对话上下文。
    提示词只从中取企业、数据范围等字段生成【数据范围】段；完整快照原样存档到
    ``T_AI_MESSAGE.CONTEXT_JSON``，便于事后核对「当时带的是哪家企业」，**不随提示词发送**。

    **Django 不组装、不拼接对话上下文**：一个 ERP 会话对应一个 DSH session（独立工作区），
    上下文由 DSH 侧维护；提示词里不重复注入历史（省 token，也避免两处状态不一致），
    也不注入任何会话标识或目录。
    """
    dialect = current_dialect()
    mode = current_mode()
    # 提示词只列代表性关键字（"等"已覆盖其余）；完整清单见 FORBIDDEN_SQL_KEYWORDS
    forbidden = "/".join(FORBIDDEN_SQL_KEYWORDS[:9])
    roles = getattr(settings, "AI_CHAT_ROLES", []) or []
    extra = (getattr(settings, "AI_DB_DESCRIPTION", "") or "").strip()
    mode_text = CONNECTION_MODES[mode].format(prefix=dialect.mcp_prefix)

    # 企业隔离是「强制条件」：调用方已在视图层挡掉未绑企业的账号，这里只做取值与兜底
    identity = identity or {}
    enterprise = identity.get("enterprise") or {}
    enterprise_id = str(enterprise.get("id") or "").strip()
    enterprise_name = str(enterprise.get("name") or "").strip()
    enterprise_label = f"{enterprise_id}（{enterprise_name}）" if enterprise_name else enterprise_id
    # 超管：企业范围不构成限制（见 apps/ai/identity.py::build_prompt_identity）
    data_scope = identity.get("dataScope") or {}
    is_super = bool(data_scope.get("isSuperUser") or data_scope.get("crossEnterpriseAllowed"))
    # 当前用户只写进【数据范围】段：id + 账号，便于模型在回答里定位提问人
    user = identity.get("user") or {}
    user_id = str(user.get("id") or "").strip()
    user_name = str(user.get("username") or "").strip()
    user_label = f"{user_id}（{user_name}）" if user_name else user_id

    allowed_tools = (
        f"`{dialect.mcp_prefix}execute_query`（只读 SELECT）、"
        f"`{dialect.mcp_prefix}get_tables`、`{dialect.mcp_prefix}get_table_schema`、"
        f"`{dialect.mcp_prefix}get_indexes`、`{dialect.mcp_prefix}get_constraints`"
    )
    forbidden_tools = (
        f"`{dialect.mcp_prefix}execute_update`、`{dialect.mcp_prefix}execute_batch`、"
        f"`{dialect.mcp_prefix}execute_procedure`、`{dialect.mcp_prefix}execute_function`"
    )

    # 提示词要短：模型对靠前内容权重高，冗余描述只会稀释约束。
    # 工具名只写短名，完整前缀在【数据库】段声明一次（省下 9 个重复前缀约 200 字）。
    # 只说清是什么库：工具名由 Harness 的工具列表自己暴露，提示词里重复列前缀纯属浪费
    db_line = f"【数据库】{dialect.label}。" if mode == "mcp" else f"【数据库】{dialect.label}（直连，未启用）。"

    lines = [
        "你是企业 ERP 系统的 AI 助手，回答前可用数据库工具核对真实数据。",
        "",
        "【只读红线 · 最高优先级】",
        # 不写正向白名单：用什么只读工具由模型按 Harness 提供的工具列表自行决定，
        # 提示词只约束"能做什么"（只读），不替模型挑工具。
        "1. 只查：SELECT 与表/索引/约束等元数据。",
        f"2. 禁写：{forbidden} 等一律不执行；禁用 execute_update/batch/procedure/function；"
        "不得用 SELECT INTO、临时表、存储过程、动态 SQL 变相写入。"
        "用户要求写操作时明确拒绝。",
        "3. 表名、字段先查元数据确认，不编造；查不到就说查不到。",
        "4. 结果不截断：不加 TOP/LIMIT、不写「仅展示前 N 条」，长结果用表格完整呈现。",
        "",
    ]

    # 数据范围：普通用户强制单企业；超级管理员不受范围限制（只读红线仍然适用）
    if is_super:
        lines.append(
            "【数据范围】超级管理员：可查任意企业；默认按当前企业 "
            f"{enterprise_label or '（未指定）'} 口径并注明企业名；跨企业时标明归属、不混排；"
            "权限位只控按钮，不限制查询。"
            f"当前用户：{user_label or '（未知）'}。"
        )
    else:
        lines.append(
            f"【数据范围】强制单企业：只能查 {enterprise_label}；业务表须显式按企业列过滤"
            f"（多表关联时每张表都带，形如 `<企业列> = '{enterprise_id}'`）；"
            "全局表可查但须说明，不得借它绕过隔离；严禁跨企业查询 / 汇总 / 对比。"
            f"当前用户：{user_label or '（未知）'}。"
        )

    lines.append(db_line)
    if extra:
        lines.append(f"【库说明】{extra}")
    if roles:
        lines.append(f"【提问人身份】{'/'.join(roles)}")

    lines += [
        "",
        "【回答要求】简体中文直接给结论，数据多用表格完整呈现；不输出 SQL（含代码块），"
        "用业务语言说明口径；无数据或失败如实说明、不编造；不复述约束、不加寒暄。",
        "",
        "【用户问题】",
        question.strip(),
    ]
    return "\n".join(lines)
