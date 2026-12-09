"""新增「首次登录须改密」标记。

背景：建号时密码由服务端随机生成、只在创建响应里展示一次，用户第一次登录后
必须自己改掉（否则管理员能一直知道他的密码）。

* 建号走「界面路径」（不传 password → 随机生成）→ 置 True；
* 显式传 password 的兼容路径（脚本 / 历史调用方）→ 保持 False，避免测试账号被拦；
* 管理员重置密码（同样是随机口令）→ 重新置 True；
* 用户改密成功 → 清零。

存量账号默认 False，不追溯（没有「初始密码」概念的账号不该被强制）。
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0011_user_status_two_states"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="must_change_password",
            field=models.BooleanField(default=False, verbose_name="首次登录须改密"),
        ),
    ]
