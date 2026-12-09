"""生产环境配置：安全项全部收紧，变量必须通过环境注入。"""
from .base import *  # noqa: F401,F403

DEBUG = False

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")  # noqa: F405
if not ALLOWED_HOSTS:
    raise ValueError("生产环境必须配置 DJANGO_ALLOWED_HOSTS")

# HTTPS 相关（反向代理终止 TLS 时开启）
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = env_bool("COOKIE_SECURE", True)  # noqa: F405
CSRF_COOKIE_SECURE = env_bool("COOKIE_SECURE", True)  # noqa: F405
JWT_REFRESH_COOKIE_SECURE = env_bool("COOKIE_SECURE", True)  # noqa: F405
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
X_FRAME_OPTIONS = "DENY"

# 生产环境必须使用 Redis，否则多进程下刷新令牌会话互不可见
if not REDIS_URL:  # noqa: F405
    raise ValueError("生产环境必须配置 REDIS_URL")

# 生产环境强制位图验证码：SVG 是矢量文本，字符可直接被解析出来，不适合线上
AUTH_CAPTCHA_FORMAT = "png"
