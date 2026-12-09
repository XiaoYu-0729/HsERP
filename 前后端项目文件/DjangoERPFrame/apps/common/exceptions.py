"""业务异常。由 ``ApiView.dispatch`` 统一转成 ``{code,msg}``。"""
from __future__ import annotations


class ServerException(Exception):
    """可预期的业务异常。"""

    default_code = 400

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code or self.default_code
        self.message = message


class BadRequest(ServerException):
    default_code = 400


class Unauthorized(ServerException):
    """401 仅用于「令牌缺失/无效/过期」与「刷新失败」。

    账号或密码错误刻意使用 400，避免前端拦截器把「密码错了」当成令牌过期去刷新。
    """

    default_code = 401


class Forbidden(ServerException):
    default_code = 403


class NotFound(ServerException):
    default_code = 404


class TooManyRequests(ServerException):
    default_code = 429
