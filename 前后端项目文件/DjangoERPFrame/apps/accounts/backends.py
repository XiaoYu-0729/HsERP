"""账号认证：企业内唯一。

账号唯一性已从「全库唯一」改为 ``(username, enterprise_id)`` 联合唯一，因此认证必须带企业维度：

* **必须传 ``enterprise_id``**：只在该企业内匹配账号，不会命中别家企业的同名账号；
* 未传企业直接认证失败，不再有「账号全库唯一就放行」的兜底路径。

刻意**不**在认证阶段过滤 ``is_active``：登录服务需要区分「密码错误」与「账号已停用」，
停用判定留给 ``services.login``。认证成功不代表能登录，二者不要混在一起。
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


class EnterpriseModelBackend(ModelBackend):
    """按企业匹配账号的认证后端（替代默认 ModelBackend）。"""

    def authenticate(self, request, username=None, password=None, enterprise_id=None, **kwargs):
        UserModel = get_user_model()
        if username is None:
            username = kwargs.get(UserModel.USERNAME_FIELD)
        if not username or password is None:
            return None

        # 企业是必填维度：没有企业就无法消歧，直接认证失败（服务层会先给出明确提示）
        if not enterprise_id:
            return None
        queryset = UserModel._default_manager.filter(
            **{f"{UserModel.USERNAME_FIELD}": username}, enterprise_id=enterprise_id
        )

        user = queryset.first()
        if user is None:
            # 与 Django 默认后端一致：即使账号不存在也跑一次哈希，避免时序侧信道
            UserModel().set_password(password)
            return None
        if user.check_password(password):
            return user
        return None

    def get_user(self, user_id):
        UserModel = get_user_model()
        try:
            return UserModel._default_manager.get(pk=user_id)
        except UserModel.DoesNotExist:
            return None
