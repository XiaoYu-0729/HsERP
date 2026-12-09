"""开发环境配置。"""
from .base import *  # noqa: F401,F403

DEBUG = True

ALLOWED_HOSTS = ["*"]

# 开发期允许 Vite dev server 直连（通常走代理，不需要）
if not CORS_ALLOWED_ORIGINS:  # noqa: F405
    CORS_ALLOWED_ORIGINS = [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ]

# 开发期把 SQL 打到控制台，方便排查 N+1
LOGGING["loggers"]["django.db.backends"] = {  # noqa: F405
    "level": "WARNING",
    "handlers": ["console"],
    "propagate": False,
}
