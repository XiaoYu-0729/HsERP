"""系统域模型：登录日志。

设计取舍（与 ``User`` / ``Menu`` 的表约定保持一致）：

* 表名 ``T_SYS_LOGIN_LOG``（``T_`` 大写前缀），主键继承 ``BaseModel`` 的 32 位 UUID；
* **不建外键**：日志要「删号之后还能查」。账号被删除 / 改名后，历史日志仍按登录当时的
  账号与昵称作快照展示，避免 JOIN 到已消失的行（也不给 ``T_ACCOUNT_USER`` 增加级联负担）；
* 一条日志 = 一次登录会话（sid），登出时回填 ``logout_at``，不做行内多样本累加；
* 企业编号一并快照：系统管理是「按企业隔离」的，管理员只看本企业的登录日志，
  与用户列表的口径一致（见 ``apps/accounts/views_user.py``）；
* **角色统一用 ``role`` 快照（superuser / admin / user）**：超管切企业时会在原企业收尾、在新企业另起一条，
  这类记录不混入任何企业的登录日志列表。

``logout_type`` 区分退出方式，便于排查「为什么会被踢下线」：

====================  ==================================================
manual                用户主动点「退出登录」
forced                改密 / 首次设置密码后会话被销毁
expired               会话超过绝对有效期（登录 + 7 天），前端刷新时被清
switch                超级管理员切换企业（原企业这条按退出收尾）
====================  ==================================================
"""
from __future__ import annotations

from django.db import models

from apps.common.models import BaseModel
# 操作类型复用 accounts 的权限动作常量（增/删/改/审核/反审核），
# 保证「操作权限位」与「审计类型」永远用同一套 code，不会各写一份而漂移。
from apps.accounts.models import (
    ACTION_ADD,
    ACTION_AUDIT,
    ACTION_DELETE,
    ACTION_EDIT,
    ACTION_UNAUDIT,
)

LOGOUT_TYPE_MANUAL = "manual"
LOGOUT_TYPE_FORCED = "forced"
LOGOUT_TYPE_EXPIRED = "expired"
# 账号被删除（员工档案删除时的连带注销 / 管理员删号）：会话在删除前统一吊销
LOGOUT_TYPE_DELETED = "deleted"
# 切换企业：超管在原企业的那条日志按「切换企业」收尾，并在新企业另起一条登录日志
LOGOUT_TYPE_SWITCH = "switch"
LOGOUT_TYPE_CHOICES = (
    (LOGOUT_TYPE_MANUAL, "主动退出"),
    (LOGOUT_TYPE_FORCED, "改密强制下线"),
    (LOGOUT_TYPE_EXPIRED, "会话过期"),
    (LOGOUT_TYPE_DELETED, "账号注销"),
    (LOGOUT_TYPE_SWITCH, "切换企业"),
)
LOGOUT_TYPE_LABELS = dict(LOGOUT_TYPE_CHOICES)


class LoginLog(BaseModel):
    """登录日志：一次登录会话一行。"""

    # 账号快照（不建外键，见模块注释）：user_id 用于「按用户筛选」，username/nickname 用于展示
    user_id = models.CharField("用户主键", max_length=32, blank=True, default="", db_index=True)
    username = models.CharField("账号", max_length=64, db_index=True)
    nickname = models.CharField("昵称", max_length=32, blank=True, default="")
    enterprise_id = models.CharField("企业ID", max_length=64, blank=True, default="", db_index=True)

    # 会话标识（JWT sid）：登出时按它回填退出时间，一次登录一个 sid
    session_id = models.CharField("会话标识", max_length=64, blank=True, default="", db_index=True)

    login_at = models.DateTimeField("登录时间", db_index=True)
    # 会话有效期截止：登录时按用户选择的凭证有效期写入（1 天 / 7 天），
    # 与「空闲 30 分钟算离线」是两件事——空闲只影响展示，到期才真正退出。
    expires_at = models.DateTimeField("会话有效期截止", null=True, blank=True)
    logout_at = models.DateTimeField("退出时间", null=True, blank=True)
    # 最后活动时间（心跳）：只用于判定「是否还在线」与异常退出兜底。
    # 带令牌的业务请求按分钟级节流更新；关闭标签页 / 断网 / 崩溃后不再更新，
    # 超过 ``ONLINE_IDLE_SECONDS`` 未活动即视为离线（见 ``login_logs._status_of``）。
    # 历史行没有该值（NULL）时回落到 ``login_at``，行为与上线前一致。
    last_seen_at = models.DateTimeField("最后活动时间", null=True, blank=True)
    logout_type = models.CharField(
        "退出方式",
        max_length=16,
        blank=True,
        default="",
        choices=LOGOUT_TYPE_CHOICES,
    )

    login_ip = models.CharField("登录IP", max_length=64, blank=True, default="")
    # 原 login_mac（物理网卡地址）列已删除：无法稳定获取、已停用且无读取方。
    # 历史值备份在 _deprecated_backup_20261125 与 D:/HsERP_FIle/_deprecated_backup_20261125.json。
    # UA 只做排查线索，截断到 255（SQL Server nvarchar(255)）
    user_agent = models.CharField("浏览器标识", max_length=255, blank=True, default="")

    # 角色类型快照（superuser / admin / user）：列表、筛选、样式都只看这一列。
    # 登录时按账号当时的权限写一次，之后改权限不影响历史行。
    role = models.CharField("角色类型", max_length=16, blank=True, default="")

    class Meta:
        db_table = "T_SYS_LOGIN_LOG"
        verbose_name = "登录日志"
        verbose_name_plural = "登录日志"
        # 列表默认「最近的登录排最前」
        ordering = ["-login_at"]
        indexes = [
            models.Index(fields=["user_id", "login_at"], name="IDX_LOGIN_USER_TIME"),
            models.Index(fields=["enterprise_id", "login_at"], name="IDX_LOGIN_ENT_TIME"),
            models.Index(fields=["login_at"], name="IDX_LOGIN_TIME"),
        ]
        managed = False

    def __str__(self) -> str:
        return f"{self.username}@{self.login_at:%Y-%m-%d %H:%M:%S}"


# ---------------------------------------------------------------------------
# 操作日志
# ---------------------------------------------------------------------------
# 操作类型：写操作沿用 accounts 的五个动作常量（增 / 删 / 改 / 审核 / 反审核），
# 这里补上「查询 / 导出 / 切换企业」——它们不属于权限位，但审计需要区分。
OP_ACTION_QUERY = "query"
OP_ACTION_EXPORT = "export"
OP_ACTION_SWITCH = "switch"

OP_ACTION_CHOICES = (
    (ACTION_ADD, "新增"),
    (ACTION_DELETE, "删除"),
    (ACTION_EDIT, "修改"),
    (OP_ACTION_QUERY, "查询"),
    (ACTION_AUDIT, "审核"),
    (ACTION_UNAUDIT, "反审核"),
    (OP_ACTION_EXPORT, "导出"),
    (OP_ACTION_SWITCH, "切换企业"),
)
OP_ACTION_LABELS = dict(OP_ACTION_CHOICES)

OP_RESULT_SUCCESS = "success"
OP_RESULT_FAIL = "fail"
OP_RESULT_CHOICES = (
    (OP_RESULT_SUCCESS, "成功"),
    (OP_RESULT_FAIL, "失败"),
)
OP_RESULT_LABELS = dict(OP_RESULT_CHOICES)


class OperationLog(BaseModel):
    """一条操作审计 = 一次业务接口调用（谁、在哪个企业、哪个模块、点了什么、结果如何）。

    与 ``LoginLog`` 的口径一致：**只快照、不建外键**。账号改名 / 调岗 / 删号之后，
    历史操作仍按当时的账号、昵称、角色、企业展示，不会因为主数据变化而失真。

    企业归属（最关键的隔离字段）：

    * ``enterprise_id`` 是**请求进入时**所在企业的快照（见 ``apps/system/middleware.py``），
      不是响应时 —— 超级管理员「切换企业」这个动作本身归属**原企业**，
      切过去之后的后续操作才落在新企业；
    * 查询侧只按这个字段过滤，超管也没有豁免（见 ``apps/system/operation_logs.py``）。

    ``button`` 与 ``action`` 的区别：``action`` 是机器可判定的类型（增/删/改/查/审/反审…），
    ``button`` 是界面上点的那一下（如「新增用户」「保存修改」）。前端可以带
    ``X-Action-Name`` 头把按钮文案精确上报，不带时由「动作 + 对象类型」推导。
    """

    # —— 操作人快照 ——
    user_id = models.CharField("操作人内码", max_length=32, blank=True, default="", db_index=True)
    username = models.CharField("操作人账号", max_length=150, blank=True, default="")
    nickname = models.CharField("操作人昵称", max_length=32, blank=True, default="")
    role = models.CharField("操作人角色", max_length=16, blank=True, default="")

    # —— 企业快照（隔离唯一依据）——
    enterprise_id = models.CharField("所属企业编号", max_length=64, blank=True, default="", db_index=True)

    # —— 模块 / 按钮 / 对象 ——
    module = models.CharField("进入的模块", max_length=64, blank=True, default="", db_index=True)
    module_path = models.CharField("模块页面路径", max_length=255, blank=True, default="")
    # 顶栏：只有「进入的侧边栏模块启用了顶栏」时才有值，未启用的一律空串。
    #   topbar      = 该模块绑定的顶栏组名称（如「菜单管理导航」）
    #   topbar_item = 本次实际进入的那个顶栏菜单项（如「顶栏组管理」）
    # 判定口径与前端 AppTopbar 完全一致：先看页面自身是否绑定顶栏，再看顶栏项是否覆盖该路径。
    topbar = models.CharField("顶栏组", max_length=64, blank=True, default="")
    topbar_item = models.CharField("顶栏菜单项", max_length=64, blank=True, default="")
    button = models.CharField("点击的按钮", max_length=32, blank=True, default="")
    target_type = models.CharField("操作对象类型", max_length=32, blank=True, default="")
    target = models.CharField("操作对象", max_length=128, blank=True, default="")
    target_id = models.CharField("操作对象内码", max_length=64, blank=True, default="")

    # —— 类型与结果 ——
    action = models.CharField("操作类型", max_length=16, blank=True, default="", db_index=True,
                              choices=OP_ACTION_CHOICES)
    result = models.CharField("操作结果", max_length=16, default=OP_RESULT_SUCCESS,
                              choices=OP_RESULT_CHOICES)
    http_status = models.PositiveSmallIntegerField("HTTP 状态码", default=200)
    # 业务码（响应信封里的 code）：本项目接口大量「HTTP 200 + body.code=400/403」，
    # 只看 HTTP 状态会把失败记成成功，所以两个都存，失败原因按业务码排查
    biz_code = models.PositiveSmallIntegerField("业务码", default=200)
    error_msg = models.CharField("失败原因", max_length=255, blank=True, default="")
    duration_ms = models.PositiveIntegerField("耗时(毫秒)", default=0)
    # 合并次数：同一个页面的「查询」往往并发打多个接口（如菜单树 + 顶栏组），
    # 这些是**一次用户动作**，合并成一行记录，用这个计数保留「实际打了几次接口」
    request_count = models.PositiveSmallIntegerField("合并的请求数", default=1)

    # —— 请求线索 ——
    method = models.CharField("请求方法", max_length=8, blank=True, default="")
    path = models.CharField("请求路径", max_length=255, blank=True, default="")
    ip = models.CharField("来源IP", max_length=64, blank=True, default="")
    user_agent = models.CharField("浏览器标识", max_length=255, blank=True, default="")

    class Meta:
        db_table = "T_SYS_OPERATION_LOG"
        verbose_name = "操作日志"
        verbose_name_plural = "操作日志"
        # 默认「最近的操作排最前」，与页面默认排序一致
        ordering = ["-created_at", "-id"]
        indexes = [
            # 列表的主查询就是「本企业 + 时间倒序」，这个组合索引命中率最高
            models.Index(fields=["enterprise_id", "created_at"], name="IDX_OPLOG_ENT_TIME"),
            models.Index(fields=["user_id", "created_at"], name="IDX_OPLOG_USER_TIME"),
            models.Index(fields=["created_at"], name="IDX_OPLOG_TIME"),
            models.Index(fields=["module", "created_at"], name="IDX_OPLOG_MODULE_TIME"),
            models.Index(fields=["action", "created_at"], name="IDX_OPLOG_ACTION_TIME"),
        ]
        managed = False

    def __str__(self) -> str:
        return f"{self.username} {self.action} {self.module} {self.created_at:%Y-%m-%d %H:%M:%S}"
