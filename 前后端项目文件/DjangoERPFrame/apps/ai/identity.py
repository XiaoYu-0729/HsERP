"""只读提示词的**身份快照**：企业、用户、角色、权限、dataScope。

**它不是对话上下文**

会话转发到 DSH 后，上下文由该会话的 DSH session（独立工作区）自行维护；
Django **不组装、不拼接**对话历史，也不在提示词里重复注入历史或会话标识。
这里生成的只是「拼接只读提示词」要用的身份与数据范围信息。

**为什么要单独成型**

dsh-api-gateway 的 task 接口只接受 `prompt`，没有任何 metadata 字段，所以提示词需要的
企业与数据范围只能写进文本；结构化快照便于按字段取用，也便于把**原样快照**存档
（``T_AI_MESSAGE.CONTEXT_JSON``）事后审计复盘。完整快照**不随提示词发送**。

**可扩展**

整块以 ``schemaVersion`` 开头，新增字段**只追加键**（不改变已有键的含义）。
Harness 侧提示词声明「未知字段可忽略」，因此后端加字段不需要同步改提示词；
真要新增一类信息（例如部门范围），在 ``build_prompt_identity`` 里加一个顶层键即可。

**企业隔离与超管例外**

``dataScope.enterpriseId`` 是普通用户的**强制**隔离条件：为空说明账号没绑企业，
调用方必须直接拒绝请求（见 ``views.AiChatView``），不允许退化成「查全库」。

超级管理员（``role=superuser``）例外：他的数据查看不按企业收窄，
``dataScope.enforced=False`` / ``crossEnterpriseAllowed=True`` 会同时写进提示词，
让模型知道"可以跨企业查，但默认仍按当前企业视角回答"。
**只读红线不因身份放宽** —— 任何角色都只能 SELECT / 看元数据。
"""
from __future__ import annotations

import json

from django.utils import timezone

from apps.accounts import permissions
from apps.accounts.models import enterprise_name_of

#: 身份快照结构版本：新增字段时递增「小版本」也走这里（当前只有 1）
IDENTITY_SCHEMA_VERSION = 1


def build_prompt_identity(user, *, page_path: str = "/ai/chat") -> dict:
    """把当前账号整理成**身份 / 范围快照**（纯 dict，供拼接只读提示词取用并存档）。

    只含身份与数据范围，不含任何对话内容；会话上下文由 DSH session 维护。

    字段分四组：

    * ``enterprise``：企业 id + 名称（数据隔离的唯一依据）；
    * ``user``：账号与身份（含自定义角色）；
    * ``permissions``：当前页面上的操作权限位（管理员回全集）；
    * ``dataScope``：把隔离规则显式写成数据，避免只靠自然语言约束。
    """
    enterprise_id = (getattr(user, "enterprise_id", "") or "").strip()
    role = getattr(user, "custom_role", None)
    actions = sorted(permissions.actions_of(user))
    is_manager = bool(getattr(user, "can_manage", False))
    # 超级管理员：数据查看不受企业范围约束（只读红线仍然适用）
    is_super = (getattr(user, "role", "") or "") == "superuser"

    return {
        "schemaVersion": IDENTITY_SCHEMA_VERSION,
        "enterprise": {
            "id": enterprise_id,
            "name": enterprise_name_of(enterprise_id) if enterprise_id else "",
        },
        "user": {
            "id": str(getattr(user, "id", "") or ""),
            "username": getattr(user, "username", "") or "",
            "nickname": getattr(user, "nickname", "") or "",
            # 「权限」三档：superuser / admin / user（决定能不能进系统管理）
            "role": getattr(user, "role", "") or "",
            "roleLabel": getattr(user, "role_label", "") or "",
            # 「角色」是业务岗位，可空，不参与鉴权
            "roleId": str(getattr(role, "id", "") or "") if role else "",
            "roleName": getattr(role, "name", "") if role else "",
        },
        "permissions": {
            "page": page_path,
            # 当前页面上的操作权限位（增/删/改/审核/反审核）
            "actions": actions,
            "canManage": is_manager,
        },
        "dataScope": {
            # 当前视角企业；超管切到哪家就是哪家，但**不是限制条件**
            "enterpriseId": enterprise_id or None,
            # 是否强制「只能查该企业」：普通用户 True，超管 False
            "enforced": not is_super,
            # 是否可以跨企业查询：超管 True
            "crossEnterpriseAllowed": is_super,
            # 显式给出身份，模型不必再从 permissions 反推
            "isSuperUser": is_super,
            # 默认口径：都先按当前企业回答，超管被明确要求时才跨企业
            "defaultScope": "current-enterprise",
        },
        "builtAt": timezone.localtime().strftime("%Y-%m-%d %H:%M:%S"),
    }


def identity_json(identity: dict) -> str:
    """存档用：紧凑 JSON（中文不转义，便于人工看）。"""
    return json.dumps(identity or {}, ensure_ascii=False, separators=(",", ":"))
