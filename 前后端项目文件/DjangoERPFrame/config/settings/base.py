"""基础配置：所有环境共用。

配置全部来自环境变量（``.env``），代码里不出现任何密钥。
数据库**只支持 SQL Server**（mssql-django + pyodbc）：已移除其它数据库后端分支，
避免出现「本地跑一套、线上跑另一套」的行为差异。
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent

# 读取 .env（不存在也不报错，生产环境用真实环境变量注入）
load_dotenv(BASE_DIR / ".env")


def env(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def env_bool(key: str, default: bool = False) -> bool:
    raw = env(key, "1" if default else "0").lower()
    return raw in {"1", "true", "yes", "on"}


def env_int(key: str, default: int) -> int:
    raw = env(key, "")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def env_float(key: str, default: float) -> float:
    raw = env(key, "")
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def env_list(key: str) -> list[str]:
    raw = env(key, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


# ---------------------------------------------------------------------------
# 基础
# ---------------------------------------------------------------------------
SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-insecure-secret-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS") or ["127.0.0.1", "localhost"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # 业务应用
    "apps.common",
    "apps.accounts",
    "apps.enterprises",
    # 部门管理：department 表由 docs/sql/sqlserver/10_department.sql 创建，模型 managed=False
    "apps.departments",
    # 员工管理：employee 表由 docs/sql/sqlserver/11_employee.sql 创建，模型 managed=False
    "apps.employees",
    "apps.menus",
    "apps.system",
    # AI 助手：转发问题给 dsh-api-gateway → DeepSeek Harness（只读查库）
    "apps.ai",
    "apps.filestore",
    # 报表设计：把 /jmreport 反向代理到 Spring Boot 业务后端（积木报表）
    "apps.report",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    # CORS 必须在 CommonMiddleware 之前，否则预检请求会被重定向处理掉
    "apps.common.cors.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # JWT 鉴权：只解析 Bearer 令牌，不拦断；拦断策略交给 ApiView
    "apps.common.middleware.JwtAuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.common.middleware.ApiAccessLogMiddleware",
    # 操作日志采集：必须放在鉴权之后（要读 request.user），且放在最后
    # 才能看到「视图执行完」的响应与耗时（见 apps/system/middleware.py）
    "apps.system.middleware.OperationLogMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------------------
# 数据库：仅 SQL Server（mssql-django + pyodbc）
# ---------------------------------------------------------------------------
DB_ENGINE = env("DB_ENGINE", "mssql").lower()
if DB_ENGINE != "mssql":
    raise ValueError(f"本项目只支持 SQL Server，DB_ENGINE={DB_ENGINE!r} 不合法（应设为 mssql）")

DATABASES = {
    "default": {
        # mssql-django 提供的后端（pip install mssql-django）
        "ENGINE": "mssql",
        "NAME": env("DB_NAME", "HsERP"),
        "USER": env("DB_USER", "xiaoyu"),
        "PASSWORD": env("DB_PASSWORD"),
        "HOST": env("DB_HOST", "127.0.0.1"),
        "PORT": env("DB_PORT", "1433"),
        "OPTIONS": {
            # 本机装了 ODBC Driver 17；换机器时按实际驱动名改（17 / 18 均可）
            "driver": env("DB_ODBC_DRIVER", "ODBC Driver 17 for SQL Server"),
            # 明文密码：回归老版本 SQL Server / 未强制加密的实例时需要
            "extra_params": env("DB_EXTRA_PARAMS", "Encrypt=no;TrustServerCertificate=yes"),
        },
        "CONN_MAX_AGE": env_int("DB_CONN_MAX_AGE", 60),
    }
}

# ---------------------------------------------------------------------------
# 缓存：Redis 用于「刷新令牌会话」与「图形验证码」，必须跨进程共享
# ---------------------------------------------------------------------------
REDIS_URL = env("REDIS_URL")
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": env("CACHE_PREFIX", "erp"),
            "TIMEOUT": 300,
        }
    }
else:
    # 未配置 Redis 时退化为单进程内存缓存，仅够本地开发
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "erp-locmem",
            "KEY_PREFIX": env("CACHE_PREFIX", "erp"),
            "TIMEOUT": 300,
        }
    }

SESSION_ENGINE = "django.contrib.sessions.backends.cache"
SESSION_COOKIE_AGE = 60 * 60 * 8

# ---------------------------------------------------------------------------
# 认证
# ---------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"

# 账号只在企业内唯一（(username, enterprise_id) 联合唯一），不再是全库唯一。
# Django 的 auth.E003 只认「USERNAME_FIELD 单列 unique=True」，这里显式豁免：
# 唯一性由库上的联合唯一索引 + 自定义认证后端（按企业匹配）共同保证。
SILENCED_SYSTEM_CHECKS = ["auth.E003", "auth.W004"]

# 认证后端：默认 ModelBackend 假设账号全库唯一，遇到跨企业同名账号会 MultipleObjectsReturned，
# 因此统一走按企业匹配的后端（见 apps/accounts/backends.py）。
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.EnterpriseModelBackend"]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 6}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# JWT 双令牌
#   access_token : 5 分钟，随响应体返回，前端放内存 + localStorage
#   refresh_token: 放 HttpOnly Cookie，默认 1 天 / 勾选「7 天免登录」7 天
#                  每次刷新立即轮换，但整条会话的绝对过期时间固定为「登录时间 + 7 天」
# ---------------------------------------------------------------------------
JWT_SECRET = env("JWT_SECRET") or SECRET_KEY
JWT_ALGORITHM = "HS256"
JWT_ACCESS_TTL = env_int("JWT_ACCESS_TTL", 300)              # 5 分钟
JWT_REFRESH_TTL = env_int("JWT_REFRESH_TTL", 86400)           # 默认 1 天
JWT_REFRESH_TTL_REMEMBER = env_int("JWT_REFRESH_TTL_REMEMBER", 604800)  # 7 天免登录
JWT_SESSION_MAX_TTL = env_int("JWT_SESSION_MAX_TTL", 604800)  # 会话硬上限（兜底）
# 会话有效期 = 登录时选择的凭证有效期：不勾「记住我」= JWT_REFRESH_TTL（1 天），
# 勾选 = JWT_REFRESH_TTL_REMEMBER（7 天）；JWT_SESSION_MAX_TTL 只做硬上限。
# 在线判定（展示用，与有效期无关）：最后一次活动超过这个秒数即视为离线，
# 但凭证未到期时仍可免登录回来，不算退出。1800 = 30 分钟。
ONLINE_IDLE_SECONDS = env_int("ONLINE_IDLE_SECONDS", 1800)  # 30 分钟
JWT_REFRESH_COOKIE = env("JWT_REFRESH_COOKIE", "erp_refresh_token")
JWT_REFRESH_COOKIE_PATH = env("JWT_REFRESH_COOKIE_PATH", "/api/auth")
JWT_REFRESH_COOKIE_SECURE = env_bool("JWT_REFRESH_COOKIE_SECURE", False)
JWT_REFRESH_COOKIE_SAMESITE = env("JWT_REFRESH_COOKIE_SAMESITE", "Lax")

# 图形验证码
AUTH_CAPTCHA_ENABLED = env_bool("AUTH_CAPTCHA_ENABLED", True)
AUTH_CAPTCHA_TTL = env_int("AUTH_CAPTCHA_TTL", 180)
AUTH_CAPTCHA_LENGTH = env_int("AUTH_CAPTCHA_LENGTH", 4)
# 渲染格式：png（默认，抗机器识别）/ svg（矢量文本，仅供开发联调自动化使用）
AUTH_CAPTCHA_FORMAT = env("AUTH_CAPTCHA_FORMAT", "png").lower()

# 登录失败节流（同一账号 + IP，5 次 / 10 分钟）
LOGIN_MAX_FAILURES = env_int("LOGIN_MAX_FAILURES", 5)
LOGIN_FAILURE_WINDOW = env_int("LOGIN_FAILURE_WINDOW", 600)

# ---------------------------------------------------------------------------
# 跨域：默认走 Vite 代理（同源），仅在直连后端时才需要
# ---------------------------------------------------------------------------
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS")
CORS_ALLOW_CREDENTIALS = True

# ---------------------------------------------------------------------------
# 国际化 / 静态资源
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "zh-hans"
TIME_ZONE = env("TIME_ZONE", "Asia/Shanghai")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# AI 助手（侧边栏一级菜单「AI助手」→ /ai/chat）
# ---------------------------------------------------------------------------
# 调用链路（本项目不实现、也不修改 DeepSeek Harness 本身）：
#
#   浏览器 → Django（apps.ai）→ dsh-api-gateway 插件（HTTP）
#          → DeepSeek Harness（已装的 sqlserver / oracle MCP 只读查询工具）→ 回答
#
# 网关端口统一固定为 9000；不再从环境变量覆盖，也不按进程或监听端口自动发现。
# 业务端点需要先在网关里启用并创建「用户（apiKey）+ 工作区（workspaceId）」，
# 再把返回值填进 .env（不再提供一键引导命令）。
AI_GATEWAY_ENABLED = env_bool("AI_GATEWAY_ENABLED", True)
AI_GATEWAY_BASE_URL = "http://127.0.0.1:9000"
# 业务端点凭证：网关里创建用户时返回的 apiKey（dsh- 开头）
AI_GATEWAY_API_KEY = env("AI_GATEWAY_API_KEY")
# 目标工作区：**兜底**用。项目按「一个会话一个工作区」分配（见 apps/ai/isolation.py::bind），
# 某个会话的工作区建不出来时才回落到这里（此时多会话会共用上下文，日志有 warning）。
AI_GATEWAY_WORKSPACE_ID = env("AI_GATEWAY_WORKSPACE_ID")
# 用户工作区的根目录（DSH 与后端同机时才有意义；子目录 `<root>/u-<hash>/` 自动创建）
AI_GATEWAY_WORKSPACE_ROOT = env("AI_GATEWAY_WORKSPACE_ROOT", "D:/DSH-File/erp-ai")
# 工作区目录名的 HMAC 密钥：留空则用 SECRET_KEY 派生。
# 换掉它等于换掉所有用户的目录名（旧目录不再被使用，但不会被删除）。
AI_WORKSPACE_HASH_SALT = env("AI_WORKSPACE_HASH_SALT")
# 严格隔离：建不出独立工作区时是否拒绝回答（1=拒绝，0=降级共用兜底工作区）
AI_STRICT_WORKSPACE_ISOLATION = env_bool("AI_STRICT_WORKSPACE_ISOLATION", False)
# 控制端点凭证（历史引导命令遗留，当前运行时不使用；保留配置键避免旧 .env 报错）
AI_GATEWAY_ADMIN_TOKEN = env("AI_GATEWAY_ADMIN_TOKEN", "dsh-admin-2024")
# 可选：指定 provider / model（留空则由 Harness 的默认模型决定）
AI_GATEWAY_PROVIDER = env("AI_GATEWAY_PROVIDER")
AI_GATEWAY_MODEL = env("AI_GATEWAY_MODEL")
# 单次 HTTP 调用超时（秒）与前端最长等待（秒，任务在网关侧异步执行）
AI_GATEWAY_TIMEOUT = env_int("AI_GATEWAY_TIMEOUT", 30)
AI_CHAT_TIMEOUT = env_int("AI_CHAT_TIMEOUT", 180)
# 单条问题的长度上限
AI_CHAT_MAX_QUESTION = env_int("AI_CHAT_MAX_QUESTION", 2000)
# 允许使用 AI 助手的身份（逗号分隔，空 = 所有登录用户）
AI_CHAT_ROLES = env_list("AI_CHAT_ROLES")
# ohdsh-api-facade：DSH web profile 的对外门面（/api-gw/v1）。
# 首次请求时若门面尚未发过密钥，后端会用当前浏览器已认证的 Cookie 自助领取并落盘。
AI_FACADE_API_KEY = env("AI_FACADE_API_KEY")
AI_FACADE_KEY_FILE = env("AI_FACADE_KEY_FILE", str(BASE_DIR / ".facade-key"))

# ---------------------------------------------------------------------------
# 文件管理（企业独立目录）
# ---------------------------------------------------------------------------
# 根目录：启动时自动创建，缺失即补（见 apps/filestore/apps.py::ready）
FILE_STORAGE_ROOT = env("FILE_STORAGE_ROOT", "D:/HsERP_FIle")
# 各企业目录的父级
FILE_STORAGE_ENTERPRISE_DIRNAME = env("FILE_STORAGE_ENTERPRISE_DIRNAME", "EnterpriseFolder")

# ---------------------------------------------------------------------------
# 报表设计（积木报表）：Spring Boot 业务后端 + 反向代理
# ---------------------------------------------------------------------------
# 业务后端地址（浏览器不会直接访问它，统一走 Django 的 /jmreport 代理）
JIMU_BASE_URL = env("JIMU_BASE_URL", "http://127.0.0.1:8080")
# 报表在 Spring 里的路径前缀（积木报表自己的控制器就挂在 /jmreport/** 下）
JIMU_CONTEXT_PATH = env("JIMU_CONTEXT_PATH", "/jmreport")
# 服务令牌：Django → Spring 的唯一凭证；必须与 Spring 的 erp.report.service-token 相同。
# 浏览器永远拿不到它（存在服务端配置里，只加在反代请求头上）。
JIMU_SERVICE_TOKEN = env("JIMU_SERVICE_TOKEN", "erp-dev-report-token")
# 入口短票有效期（秒）：只够撑住一次 302
JIMU_TICKET_TTL = env_int("JIMU_TICKET_TTL", 60)
# 报表通行证 Cookie 有效期（秒）：默认 12 小时，与一天的工作时长对齐
JIMU_SESSION_TTL = env_int("JIMU_SESSION_TTL", 43200)
# 代理读超时（秒）：导出大报表时后端可能算得久
JIMU_TIMEOUT = env_int("JIMU_TIMEOUT", 30)
# 生产走 HTTPS 时置 1，让报表 Cookie 带 Secure
JIMU_COOKIE_SECURE = env_bool("JIMU_COOKIE_SECURE", False)
# 企业目录名 = HMAC(salt, "code|name")，salt 留空则用 SECRET_KEY 派生。
# **换掉它等于给所有企业换一个目录名**（旧目录还在，但页面会看不到），生产环境固定后不要改。
FILE_STORAGE_SALT = env("FILE_STORAGE_SALT")
# 单文件上传上限（MB）与单次最多上传个数
FILE_UPLOAD_MAX_MB = env_int("FILE_UPLOAD_MAX_MB", 100)
FILE_UPLOAD_MAX_COUNT = env_int("FILE_UPLOAD_MAX_COUNT", 20)
# 单个文件下载上限（MB）：前端是「先取 Blob 再存盘」，太大容易把标签页内存打满
FILE_DOWNLOAD_MAX_MB = env_int("FILE_DOWNLOAD_MAX_MB", 200)

# ---------------------------------------------------------------------------
# 老版 .doc → 临时 .docx（前端用 vue3-office-preview 渲染 Word）
# ---------------------------------------------------------------------------
# 引擎：auto = 有 LibreOffice 用它、否则用内置转换；也可强制 libreoffice / builtin；
# none = 关闭在线转换（.doc 预览会提示下载；.docx 不受影响）。
FILE_DOCX_ENGINE = env("FILE_DOCX_ENGINE", "auto")
# soffice 可执行文件路径（留空 = 按 PATH 与常见安装目录查找）
FILE_DOCX_SOFFICE = env("FILE_DOCX_SOFFICE", "")
# 单次转换超时（秒）与同时进行的转换数（限制并发，别把机器 CPU 打满）
FILE_DOCX_TIMEOUT = env_int("FILE_DOCX_TIMEOUT", 60)
FILE_DOCX_CONCURRENCY = env_int("FILE_DOCX_CONCURRENCY", 2)
# 临时 docx 缓存目录（留空 = <FILE_STORAGE_ROOT>/.docx-cache，不在任何企业目录里）
FILE_DOCX_CACHE_DIR = env("FILE_DOCX_CACHE_DIR", "")
# 缓存存活时间（秒）：到点后下次访问重新转换，后台由 file_docx_gc 兜底清理
FILE_DOCX_CACHE_TTL = env_int("FILE_DOCX_CACHE_TTL", 900)
# 允许在线转 .docx 的原始文件上限（MB）
FILE_DOCX_MAX_MB = env_int("FILE_DOCX_MAX_MB", 50)

# ---------------------------------------------------------------------------
# AI 计费（支付壳，不接任何真实支付渠道）
# ---------------------------------------------------------------------------
# 单价：**元 / 百万 token**（与供应商报价口径一致，避免 0.003 这种要心算的数）。
# 默认：输入 3 元/百万、输出 15 元/百万 —— 换算成"每千 token"即 0.003 / 0.015。
AI_PRICE_INPUT_PER_1M = env_float("AI_PRICE_INPUT_PER_1M", 3.0)
AI_PRICE_OUTPUT_PER_1M = env_float("AI_PRICE_OUTPUT_PER_1M", 15.0)
# 估算输出 token 数（无法预知实际输出，按经验值估上限）
AI_ESTIMATE_OUTPUT_TOKENS = env_int("AI_ESTIMATE_OUTPUT_TOKENS", 800)
# 单次调用最低扣费（元）：避免极短问题算出 0.000x 这种无意义的数
AI_MIN_CHARGE = env_float("AI_MIN_CHARGE", 0.01)

# ---------------------------------------------------------------------------
# 报表 AI（积木报表内置 AI：生成 / 处理报表）的预算校验
# ---------------------------------------------------------------------------
# 单价按「元 / 百万 token」配置，与 AI 助手分开计（助手用自己的 AI_PRICE_*）。
JIMU_AI_PRICE_INPUT_PER_1M = env_float("JIMU_AI_PRICE_INPUT_PER_1M", 40.5)
JIMU_AI_PRICE_OUTPUT_PER_1M = env_float("JIMU_AI_PRICE_OUTPUT_PER_1M", 13.5)
# 输出 token 无法预知，按上限估（报表 JSON 比普通问答长，默认 1200）
JIMU_AI_ESTIMATE_OUTPUT_TOKENS = env_int("JIMU_AI_ESTIMATE_OUTPUT_TOKENS", 1200)
# 单笔充值上限（元），纯防呆
AI_RECHARGE_MAX = env_float("AI_RECHARGE_MAX", 10000)

# 数据库访问口径：**只读**。这里决定「告诉智能体哪个库、用哪套工具、按什么方言写 SQL」，
# 换库只改环境变量，不用动代码（Harness 侧的 MCP 连接由 DSH 插件自己管）。
# * AI_DB_TYPE            —— sqlserver（默认）/ oracle / postgresql / mysql
# * AI_DB_CONNECTION_MODE —— mcp（默认，走 Harness 里已装好的 MCP 只读工具）/ direct（预留）
# * AI_DB_DESCRIPTION     —— 追加给智能体的库说明（库名、业务口径等，可空）
AI_DB_TYPE = env("AI_DB_TYPE", "sqlserver")
AI_DB_CONNECTION_MODE = env("AI_DB_CONNECTION_MODE", "mcp")
AI_DB_DESCRIPTION = env("AI_DB_DESCRIPTION")


# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------
LOG_LEVEL = env("LOG_LEVEL", "INFO")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "django.db.backends": {"level": "WARNING", "handlers": ["console"], "propagate": False},
    },
}
