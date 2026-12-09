# SQL Server 建表脚本

这个目录里的 `*.sql` 是 **表结构的唯一来源**：外部表（DBA 定义）+ 本项目全部业务表。
**所有业务表对应的 Django 模型都是 `managed = False`** —— Django 既不建表也不改表，只做字段映射；
`migrate` 只负责 Django 框架表（`django_*` / `auth_*`）。

- `01` ~ `19`：外部表与历史遗留表（`sys_companyinfo` / `department` / `employee` 在用；
  `sys_operator` / `right_group` / `sys_topbar` / `sys_menu` 等为**旧设计遗留**，当前代码不再读写）；
- `20` ~ `35`：本项目业务表（账号 / 菜单 / 顶栏 / 角色 / 日志 / 文件 / AI），由 `scripts/gen_table_ddl.py`
  从库上导出生成，含主键、唯一约束、普通索引与**过滤唯一索引**、以及**列排序规则**（`username` 必须是
  `Chinese_PRC_CS_AS`，否则账号大小写敏感会静默失效）。

## 文件

| 文件 | 用途 | 是否由 `init_sqlserver` 执行 |
|---|---|---|
| `01_sys_companyinfo.sql` | 企业信息表 `dbo.sys_companyinfo`（DBA 提供，逐字未改） | ✅ 缺表时执行 |
| `02_sys_operator.sql` | 操作员/登录表 `dbo.sys_operator`（DBA 提供，逐字未改） | ✅ 缺表时执行 |
| `03_right_group.sql` | 权限组 `dbo.right_group`（DBA 提供，逐字未改） | ✅ 缺表时执行 |
| `04_sys_topbar.sql` | 顶栏 `sys_topbar` | ✅ 缺表时执行 |
| `05_sys_menu.sql` | 侧边栏菜单 `sys_menu` | ✅ 缺表时执行 |
| `06_sys_topbar_item.sql` | 顶栏导航项 `sys_topbar_item`（最多三级，自关联） | ✅ 缺表时执行 |
| `07_sys_menu_right.sql` | 菜单 × 权限组 `sys_menu_right` | ✅ 缺表时执行 |
| `08_sys_operator_company.sql` | 操作员×企业绑定 `sys_operator_company` | ✅ 缺表时执行 |
| `09_seed_right_group.sql` | 权限组种子（SYSADMIN/ADMIN/USER），MERGE 幂等 | ✅ 每次执行 |
| `10_department.sql` | 部门表 `dbo.department`（DBA 提供，34 列；主键非自增、编号/名称唯一） | ✅ 缺表时执行 |
| `11_employee.sql` | 职员档案表 `dbo.employee`（DBA 提供，47 列；主键 `bigint` 非自增、编号唯一） | ✅ 缺表时执行 |
| `dba_create_database.sql` | 建库 + 建登录 + 授权（需 sysadmin） | ❌ 手动执行 |

> `04` ~ `09` 是本项目设计的新表，字段含义与表间关系见
> [`docs/db/refactor-design.md`](../../db/refactor-design.md)。

## 执行顺序（新环境）

```bash
cd D:\PyCharm\PythonProject\Django\DjangoERPFrame

# ① 建库与账号（只在库/登录不存在时需要，用 sysadmin 执行）
sqlcmd -S 127.0.0.1,1433 -U sa -P <sysadmin密码> -i docs\sql\sqlserver\dba_create_database.sql

# ② 按 DBA 脚本建表（幂等：表已存在就跳过）
.venv\Scripts\python.exe manage.py init_sqlserver

# ③ 迁移只补框架表（业务表已由 ② 建好；历史 CreateModel 已标 managed=False，不会重复建表）
.venv\Scripts\python.exe manage.py migrate

# ④ 初始化内置菜单与超级管理员
.venv\Scripts\python.exe manage.py seed_menus --with-admin
```

> ② 必须在 ③ 之前。`enterprises.0002_backfill_from_users` 会读 `sys_companyinfo`，
> 脚本里做了「表不存在就跳过」的保护，但顺序正确才不会漏回填。
>
> **改表流程**：`managed = False` 之后 `makemigrations` 不会再产出 `AddField`/`AlterField`。
> 加列 / 改类型要：① 改这里的 SQL（新库用）② 写增量脚本（存量库用）③ 补一个空迁移
> （`SeparateDatabaseAndState` 或 `RunSQL`）让迁移状态与库一致。

## `dbo.sys_companyinfo` 字段

| 列 | 类型 | 可空 | 说明 | 模型字段 |
|---|---|---|---|---|
| `id` | `int IDENTITY(1,1)` | 否 | 内码 | `id`（AutoField，接口输出为字符串） |
| `companyid` | `nvarchar(20)` | 否 | 编号（业务主键） | `code` |
| `company` | `nvarchar(100)` | 是 | 名称 | `name` |
| `tele` | `nvarchar(20)` | 是 | 电话 | `phone` |
| `fax` | `nvarchar(30)` | 是 | 传真 | `fax` |
| `person` | `nvarchar(40)` | 是 | 法人 | `legal_person` |
| `zipcode` | `nvarchar(10)` | 是 | 邮编 | `postcode` |
| `address` | `nvarchar(100)` | 是 | 地址 | `address` |
| `language` | `nvarchar(10)` | 是 | 语言 | `language` |
| `memo` | `nvarchar(200)` | 是 | 备注 | `remark` |
| `diffluence` | `nvarchar(20)` | 是 | 遗留字段（未启用） | `diffluence` |
| `mail` | `nvarchar(30)` | 是 | 电子邮箱 | `email` |
| `internet` | `nvarchar(30)` | 是 | 网址 | `website` |
| `englishname` | `nvarchar(100)` | 是 | 英文名 | `english_name` |
| `createtime` | `datetime` | 是 | 创建时间 | `created_at` |
| `FLogPath` | `nvarchar(255)` | 是 | LOG 图片地址 | `logo_url` |
| `FHeader` | `nvarchar(50)` | 是 | 是否主机构（`'1'`/`'0'`） | `is_main_flag`（`is_main` 属性做布尔转换） |

注意：

* 原脚本**没有主键约束、没有索引**，Django 也没有补（`managed=False`）。
  编号唯一性由服务层保证（`enterprises/services.py` 里建号前查重）；
* 没有 `updated_at` 列，所以 `Enterprise` 不能继承 `BaseModel`；
  接口里的 `updatedAt` 直接取 `createtime`，保持前端字段不缺失；
* 字段长度必须与模型里的 `max_length` 一致，否则 SQL Server 会抛截断错误
  （`services.py` 顶部有长度常量，改之前先看这张表）。

## 校验

```bash
python scripts/check_sqlserver.py     # 连通性 + 账号权限 + 表结构比对
python manage.py init_sqlserver --dry-run   # 只列出将执行的脚本
```

## `dbo.department` 字段

共 34 列：主键 + 2 个业务列 + 5 个单据列 + 20 个备用字符列 + 5 个备用数值列 + 1 个状态列。

| 列 | 类型 | 可空 | 默认值 | 说明 | 模型字段 |
|---|---|---|---|---|---|
| `id` | `int` | 否 | — | 内码（主键，**非自增**，取号生成） | `id`（IntegerField，主键） |
| `Number` | `nvarchar(50)` | 否 | — | 编号（唯一索引 `iu_number`） | `number` |
| `Name` | `nvarchar(50)` | 否 | — | 名称（唯一索引 `iu_name`） | `name` |
| `FKindid` | `int` | 是 | `0` | 分类 ID | `kind_id` |
| `FBiller` | `bigint` | 是 | `0` | 制表人 | `biller` |
| `FBillDate` | `datetime` | 是 | `getdate()` | 制表日期 | `bill_date` |
| `FCheck` | `bigint` | 是 | `0` | 审核人 | `checker` |
| `FCheckDate` | `datetime` | 是 | — | 审核日期 | `check_date` |
| `Fvar1` ~ `Fvar20` | `nvarchar(255)` | 是 | — | 备用字符列 | `var1` ~ `var20` |
| `Fnum1` ~ `Fnum5` | `numeric(19,6)` | 是 | — | 备用数值列 | `num1` ~ `num5` |
| `FState` | `char(1)` | 是 | `'1'` | 状态（`1`=正常，`d`=禁用） | `state` |

约束：主键 `PK_DEPARTMENT(id)`；唯一索引 `iu_number(Number)`、`iu_name(Name)`；
**没有外键**（`FKindid` 只存分类 ID，分类表尚未纳入，不要凭空加 FK）。

零差异核对（脚本 / 库 / 模型 三方逐列比对，含扩展属性）：

```bash
.venv\Scripts\python.exe scripts/check_department.py
# 结论：PASS —— 字段名称/类型/长度/精度/可空/默认值/主键/唯一索引/说明均与部门表脚本一致
```
