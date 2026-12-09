"""公共模型基类。

主键统一用 32 位十六进制 UUID（``CharField``）而不是自增数字：

* 前端路由、接口参数不暴露连续 ID，避免被遍历；
* 后续分库分表、数据迁移不用处理主键冲突；
* 与具体数据库无关，换库时不用改主键生成方式。

注意：企业表 ``sys_companyinfo`` 是 DBA 定义的外部表，主键是 ``int IDENTITY``，
所以 ``Enterprise`` 不继承本基类，见 ``apps/enterprises/models.py``。
"""
from __future__ import annotations

import uuid

from django.db import models


def gen_id() -> str:
    return uuid.uuid4().hex


class BaseModel(models.Model):
    id = models.CharField("主键", max_length=32, primary_key=True, default=gen_id, editable=False)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        abstract = True
        ordering = ["-created_at"]
