"""给用户表补「员工绑定」列（用户 ⇄ dbo.employee 的一对一关系）。

* 只存员工**内码**（``dbo.employee.id``，非自增、由员工表取号），不存员工号 / 姓名的快照：
  员工信息本身仍以员工表为唯一事实来源，避免两处各存一份、改了一处另一处过期。
* 绑定期间账号 = 员工号、昵称 = 员工姓名，由服务层在保存时强制同步；
  解绑只把这一列置空，账号 / 昵称保留原值并恢复可编辑。
* **不加唯一约束**：SQL Server 的单列唯一索引只允许一个 NULL，
  未绑定的用户会互相冲突；唯一性在 ``services.bind_employee`` 里用事务 + 查询保证。
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0008_alter_role_actions"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="employee_id",
            field=models.BigIntegerField(
                blank=True,
                db_index=True,
                null=True,
                verbose_name="绑定员工",
            ),
        ),
    ]
