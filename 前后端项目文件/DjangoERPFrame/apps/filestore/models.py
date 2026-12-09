"""文件管理的「作用域」记录。

一个**作用域** = 某个文件管理页面（菜单 / 顶栏项）在磁盘上的管理根目录。
为什么要落库而不是每次现算：

* 目录名是随机 UUID，现算就每次不一样了 —— 必须记住「这个页面用的是哪个目录」；
* 同一企业下可以有多个文件管理页面（个人文件 / 行政文件 / 人事文件，以及管理员
  自己加的顶栏项或侧边栏菜单），每个页面各占一个目录，靠 `(企业, 页面路径)` 唯一约束隔离。

目录结构见 ``directories`` 模块顶部注释。

另外两张表的职责边界：

* ``FileScope``：**企业级**作用域（行政 / 人事 / 自定义页面），随企业切换而切换；
* ``PersonalFileRoot``：**个人**文件的稳定锚点，随用户走、不随企业切换 —— 见下方说明。
"""
from __future__ import annotations

from django.db import models

from apps.common.models import BaseModel

#: 个人文件：目录再按用户拆一层（`<uuid>/u-<用户密文>`）
KIND_PERSONAL = "personal"
#: 企业级文件（行政 / 人事，以及管理员自定义的文件管理页面）：一个作用域一个目录
KIND_ENTERPRISE = "enterprise"
KIND_CHOICES = [
    (KIND_PERSONAL, "个人"),
    (KIND_ENTERPRISE, "企业"),
]


class FileScope(BaseModel):
    """企业下某个「文件管理页面」对应的磁盘目录。

    ``path`` 是绑定该作用域的页面路径（菜单 / 顶栏项的 ``path``，含查询串），
    如 ``/files/personal``（个人）、``/files/hr`` 或自定义路径 ``/test``；
    判定一个页面是否为文件管理页看 ``component == 'file-manage'``，与路径写法无关。
    ``dir_name`` 是一次性生成的 UUID 目录名。

    ``kind=personal`` 的行只负责「个人文件的公共容器」（UUID 目录），
    具体用户的子目录由 ``PersonalFileRoot`` 锚定。
    """

    enterprise_id = models.CharField("所属企业", max_length=64, db_index=True)
    path = models.CharField("绑定页面路径", max_length=255)
    kind = models.CharField("类型", max_length=16, choices=KIND_CHOICES, default=KIND_ENTERPRISE)
    dir_name = models.CharField("目录名（UUID）", max_length=64)
    title = models.CharField("页面名称", max_length=32, blank=True, default="")

    class Meta:
        db_table = "T_FILE_SCOPE"
        verbose_name = "文件作用域"
        verbose_name_plural = "文件作用域"
        ordering = ["enterprise_id", "path"]
        constraints = [
            models.UniqueConstraint(
                fields=["enterprise_id", "path"], name="UQ_FILE_SCOPE_PATH"
            ),
        ]
        managed = False

    def __str__(self) -> str:
        return f"{self.enterprise_id}:{self.path}={self.dir_name}"


class PersonalFileRoot(BaseModel):
    """某个用户的个人文件根目录（跨企业唯一）。

    为什么需要它：「个人文件」绑定的是**用户**，不是企业。超管切换企业后，
    如果还按「当前企业 + 用户」现算目录，用户会看到自己的个人文件“消失”
    （被算到了另一家企业的目录下）。所以第一次落到哪个企业目录就记下来，
    之后不管当前在哪个企业，都回到同一个目录。

    企业级作用域（行政 / 人事 / 自定义路由）仍然按企业隔离，不受这张表影响。
    """

    user_id = models.CharField("用户", max_length=32, unique=True)
    #: 首次创建时所属企业（锚点，之后不随当前企业变化）
    enterprise_code = models.CharField("所属企业", max_length=64)
    #: 企业目录下的 UUID 容器（个人文件的公共父级，对应 FileScope(kind=personal)）
    container = models.CharField("企业内 UUID 容器", max_length=64)
    #: 用户专属目录名 `u-<用户id|用户名 的密文>`
    dir_name = models.CharField("用户目录名", max_length=64)

    class Meta:
        db_table = "T_FILE_PERSONAL"
        verbose_name = "个人文件根目录"
        verbose_name_plural = "个人文件根目录"
        ordering = ["-created_at"]
        managed = False

    def __str__(self) -> str:
        return f"{self.user_id}@{self.enterprise_code}/{self.container}/{self.dir_name}"
