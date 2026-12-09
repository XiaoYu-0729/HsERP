"""给用户表补「登录次数」列。

* 建号时恒为 0（模型默认值），存量账号也统一从 0 起算——历史登录记录没有留存，
  用 last_login 推算出来的次数并不准确，不如明确「从这版开始计数」。
* 只在 **密码登录成功** 那一次 +1（``services.login``），刷新令牌、验证码校验、
  登录失败都不加；因此该值等价于「这个账号成功登录过多少次」。
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0009_user_employee_binding"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="login_count",
            field=models.BigIntegerField(default=0, verbose_name="登录次数"),
        ),
    ]
