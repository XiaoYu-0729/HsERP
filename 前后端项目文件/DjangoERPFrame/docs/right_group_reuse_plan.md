# 角色表复用 right_group：改造方案

> 目标：把「角色/权限项」字典从自建表 `T_ACCOUNT_ROLE` 迁到遗留表 `right_group`，
> 菜单权限绑定从 `T_ROLE_MENU` 迁到 `sys_menu_right`，用户挂组从 `CUSTOM_ROLE_ID` 迁到 `CUSTOM_GROUP`。
> 本文只描述改造；执行顺序见文末「实施阶段」。

---

## 0. 结论先行

| 维度 | 现状 | 改造后 |
|---|---|---|
| 角色/权限项字典 | 自建 `T_ACCOUNT_ROLE`（id 32 位 hex） | **`right_group`**（`group_name` 业务主键） |
| 菜单权限绑定 | 自建 `T_ROLE_MENU(ROLE_ID, MENU_ID)` | **`sys_menu_right(group_name, menuid)`** |
| 用户挂角色 | `T_ACCOUNT_USER.CUSTOM_ROLE_ID`（char32，物理 FK） | `T_ACCOUNT_USER.CUSTOM_GROUP`（nvarchar80，FK → `right_group.group_name`） |
| 鉴权 | `User.role` 枚举 | **不变**（`right_group` 只是字典，不参与鉴权） |

**不做的三件事**（避免顺手改坏）：

1. 不动 `User.role` 枚举与 `can_manage`；权限项只是字典里的 `kind='permission'` 行。
2. 不动侧边栏过滤算法（`selectors._visible_for` / `role_menu.scope_for`），只换数据来源。
3. 不动 `Menu` / `T_MENU_ITEM`（菜单主键仍是 32 位 hex），改的是绑定表列类型。

---

## 1. 现状核对（决定方案的三处硬约束）

| # | 事实 | 影响 |
|---|---|---|
| 1 | `right_group(group_name nvarchar(50), group_info nvarchar(50))` 只有 2 列，`group_name` **无主键/唯一约束** | 不能直接做 FK 目标，也没地方放 kind/企业/排序/"不限制"开关 → 这就是"只能存三条权限"的根因 |
| 2 | `sys_menu_right(menuid **int**, group_name nvarchar(50))`，`FK menuid → sys_menu(id)`，而 **`sys_menu` 0 行**；我们的菜单在 `T_MENU_ITEM`，主键是 **char(32) hex** | 两边菜单主键不同域，直接写会类型不匹配 + FK 失败，必须改列型与 FK 目标 |
| 3 | 旧注释「`sys_menu_right` 空表 = 不限制」 | 是 **fail-open** 语义，与现有 `menu_scope`（all/custom）冲突；必须把开关显式存到 `right_group`，绝不能靠"0 条"判断 |

补充事实（用于迁移脚本）：

* `right_group` 现有 3 行：`SYSADMIN / ADMIN / USER`（**大写**），而 `User.role` 枚举是 `superuser / admin / user`（小写）。
* `T_ACCOUNT_ROLE` 现有 6 行：3 条权限项（`superuser/admin/user`，builtin）+ 3 条自定义角色
  （`role_c4eaf8e5 财务主管`、`cs1 测试主管`、`role_0f1cb6c7 库管员`）。
* `T_ROLE_MENU` 6 行；`demo` 挂了 `role_c4eaf8e5`。

---

## 2. 表结构调整（DDL）

### 2.1 `right_group` 扩展为「权限组字典」

设计要点：**权限项只是其中一类行**，新增权限条目 = 插一行，不改表结构。

| 列 | 类型 | 说明 |
|---|---|---|
| `group_name` | `nvarchar(80)` (**PK**, NOT NULL) | 组编号。权限项存 `SYSADMIN/ADMIN/USER`；自定义角色存 `<企业编号>.<角色编码>` |
| `group_info` | `nvarchar(50)` | 显示名（沿用旧列名） |
| `group_kind` | `varchar(16)` | `permission`（权限项）/ `role`（角色）；预留 `post`（岗位）、`func`（功能点） |
| `is_builtin` | `bit` | 内置项，界面禁改删（对应现在的 `builtin`） |
| `enterprise_id` | `nvarchar(64)` | 企业归属；权限项为空串 = 全局 |
| `sort` | `int` | 排序（沿用现有语义） |
| `group_desc` | `nvarchar(255)` | 说明（对应 `description`） |
| `menu_scope` | `varchar(16)` | `all` 不限制 / `custom` 按 `sys_menu_right` 过滤 |
| `created_at` / `updated_at` | `datetime2(0)` | 时间戳 |

```sql
/* 11_right_group_extend.sql —— 幂等，建议包在事务里执行 */
IF COL_LENGTH('dbo.right_group', 'group_name') IS NOT NULL
   AND (SELECT max_length FROM sys.columns
        WHERE object_id = OBJECT_ID('dbo.right_group') AND name = 'group_name') < 160
    ALTER TABLE dbo.right_group ALTER COLUMN group_name nvarchar(80) NOT NULL;

IF COL_LENGTH('dbo.right_group', 'group_kind') IS NULL
    ALTER TABLE dbo.right_group ADD
        group_kind    varchar(16)   NOT NULL CONSTRAINT DF_rg_kind    DEFAULT 'role',
        is_builtin    bit           NOT NULL CONSTRAINT DF_rg_builtin DEFAULT 0,
        enterprise_id nvarchar(64)  NOT NULL CONSTRAINT DF_rg_ent     DEFAULT '',
        sort          int           NOT NULL CONSTRAINT DF_rg_sort    DEFAULT 0,
        group_desc    nvarchar(255) NULL,
        menu_scope    varchar(16)   NOT NULL CONSTRAINT DF_rg_scope   DEFAULT 'all',
        created_at    datetime2(0)  NOT NULL CONSTRAINT DF_rg_created DEFAULT SYSDATETIME(),
        updated_at    datetime2(0)  NOT NULL CONSTRAINT DF_rg_updated DEFAULT SYSDATETIME();

IF NOT EXISTS (SELECT 1 FROM sys.key_constraints
               WHERE name = 'PK_right_group' AND parent_object_id = OBJECT_ID('dbo.right_group'))
    ALTER TABLE dbo.right_group ADD CONSTRAINT PK_right_group PRIMARY KEY (group_name);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_rg_kind_ent')
    CREATE INDEX IX_rg_kind_ent ON dbo.right_group(group_kind, enterprise_id, sort);

IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'CK_rg_kind')
    ALTER TABLE dbo.right_group ADD CONSTRAINT CK_rg_kind CHECK (group_kind IN ('permission','role','post','func'));
IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'CK_rg_scope')
    ALTER TABLE dbo.right_group ADD CONSTRAINT CK_rg_scope CHECK (menu_scope IN ('all','custom'));
```

### 2.2 `sys_menu_right` 改造为「组 × 菜单项」

> **状态变更（2026-11-04）**：库里 13 张空表已按需求清理，`sys_menu_right` / `sys_menu` / `sys_operator`
> / `sys_topbar*` / `sysright` 全部**已 DROP**（结构备份在 `*_bak20261104`）。
> 因此执行本方案前要用下面的 DDL **新建**该表，不要再假设它已存在；`FK_smr_menu` 也直接指向 `T_MENU_ITEM`。

```sql
/* 12_sys_menu_right_rebuild.sql —— 表已删除，这里直接按最终形态建 */
CREATE TABLE dbo.sys_menu_right (
    menuid     nvarchar(64)  NOT NULL,   -- T_MENU_ITEM.id（32 位 hex）
    group_name nvarchar(80)  NOT NULL    -- right_group.group_name
);
GO
/* 若表还在（未执行空表清理的环境），则走「先删 FK/PK → 改列型 → 重建」：
ALTER TABLE dbo.sys_menu_right DROP CONSTRAINT IF EXISTS FK_smr_menu;
ALTER TABLE dbo.sys_menu_right DROP CONSTRAINT IF EXISTS PK_sys_menu_right;   -- 主键列不能直接改型

ALTER TABLE dbo.sys_menu_right ALTER COLUMN menuid nvarchar(64) NOT NULL;      -- 存 T_MENU_ITEM.id（32 hex）
ALTER TABLE dbo.sys_menu_right ALTER COLUMN group_name nvarchar(80) NOT NULL;

ALTER TABLE dbo.sys_menu_right ADD CONSTRAINT PK_sys_menu_right PRIMARY KEY (menuid, group_name);
ALTER TABLE dbo.sys_menu_right ADD CONSTRAINT FK_smr_menu
    FOREIGN KEY (menuid) REFERENCES dbo.T_MENU_ITEM(id) ON DELETE CASCADE;
ALTER TABLE dbo.sys_menu_right ADD CONSTRAINT FK_smr_group
    FOREIGN KEY (group_name) REFERENCES dbo.right_group(group_name) ON DELETE CASCADE;
```

> **方案 B（若 DBA 不允许改造遗留表）**：保留 `sys_menu_right` 原样，新建 `T_GROUP_MENU(group_name, menu_id)`
> 承载绑定。代价是与遗留"菜单可见性"体系形成两套表，需要文档标注；其余步骤完全相同。

### 2.3 用户挂组

```sql
ALTER TABLE dbo.T_ACCOUNT_USER ADD CUSTOM_GROUP nvarchar(80) NULL;
ALTER TABLE dbo.T_ACCOUNT_USER ADD CONSTRAINT FK_user_group
    FOREIGN KEY (CUSTOM_GROUP) REFERENCES dbo.right_group(group_name);  -- 不需要 ON DELETE SET NULL 时可去掉
CREATE INDEX IX_USER_CUSTOM_GROUP ON dbo.T_ACCOUNT_USER(CUSTOM_GROUP);
-- 切换完成后再执行：
-- ALTER TABLE dbo.T_ACCOUNT_USER DROP CONSTRAINT FK_..._CUSTOM_ROLE_ID;  -- 名字以实际为准
-- ALTER TABLE dbo.T_ACCOUNT_USER DROP COLUMN CUSTOM_ROLE_ID;
```

---

## 3. 数据迁移（`13_migrate_role_to_right_group.sql`）

**编码规则**（全局唯一是 `group_name` 作主键的前提）：

| 类型 | 迁移后 `group_name` | 说明 |
|---|---|---|
| 权限项 | `SYSADMIN` / `ADMIN` / `USER` | 与 `right_group` 现有 3 行对齐；代码里维护 `superuser↔SYSADMIN` 映射，**接口仍返回枚举值**，前端零改动 |
| 自定义角色 | `<企业编号>.<原 code>`，如 `ERP-DEMO.role_c4eaf8e5` | 企业内仍唯一；长度 ≤ 20+1+40 = 61 < 80 |

```sql
BEGIN TRAN;

/* 0. 备份（保留至少一个版本） */
SELECT * INTO dbo.right_group_bak_20261104 FROM dbo.right_group;
SELECT * INTO dbo.T_ACCOUNT_ROLE_bak_20261104 FROM dbo.T_ACCOUNT_ROLE;
SELECT * INTO dbo.T_ROLE_MENU_bak_20261104 FROM dbo.T_ROLE_MENU;

/* 1. 权限项：把 3 行补全成 kind=permission / builtin */
MERGE dbo.right_group AS t
USING (VALUES (N'SYSADMIN'), (N'ADMIN'), (N'USER')) AS s(group_name)
ON t.group_name = s.group_name
WHEN MATCHED THEN UPDATE SET group_kind = 'permission', is_builtin = 1, enterprise_id = '', menu_scope = 'all';

/* 2. 自定义角色：带企业前缀写入 */
INSERT INTO dbo.right_group
    (group_name, group_info, group_kind, is_builtin, enterprise_id, sort, group_desc, menu_scope, created_at, updated_at)
SELECT CONCAT(r.enterprise_id, N'.', r.code), r.name, 'role', 0, r.enterprise_id,
       r.sort, r.description, r.menu_scope, r.created_at, r.updated_at
FROM dbo.T_ACCOUNT_ROLE r
WHERE r.kind = 'role'
  AND NOT EXISTS (SELECT 1 FROM dbo.right_group g
                  WHERE g.group_name = CONCAT(r.enterprise_id, N'.', r.code));

/* 3. 菜单绑定：ROLE_ID → group_name */
INSERT INTO dbo.sys_menu_right (menuid, group_name)
SELECT m.MENU_ID, g.group_name
FROM dbo.T_ROLE_MENU m
JOIN dbo.T_ACCOUNT_ROLE r ON r.id = m.ROLE_ID
JOIN dbo.right_group g
  ON g.group_name = CASE WHEN r.kind = 'permission' THEN UPPER(r.code)
                         ELSE CONCAT(r.enterprise_id, N'.', r.code) END
WHERE NOT EXISTS (SELECT 1 FROM dbo.sys_menu_right x
                  WHERE x.menuid = m.MENU_ID AND x.group_name = g.group_name);

/* 4. 用户挂组 */
UPDATE u SET CUSTOM_GROUP = g.group_name
FROM dbo.T_ACCOUNT_USER u
JOIN dbo.T_ACCOUNT_ROLE r ON r.id = u.CUSTOM_ROLE_ID
JOIN dbo.right_group g
  ON g.group_name = CASE WHEN r.kind = 'permission' THEN UPPER(r.code)
                         ELSE CONCAT(r.enterprise_id, N'.', r.code) END
WHERE u.CUSTOM_ROLE_ID IS NOT NULL;

/* 5. 自检：数量必须一一对应，否则回滚 */
IF (SELECT COUNT(*) FROM dbo.right_group WHERE group_kind = 'role') <>
   (SELECT COUNT(*) FROM dbo.T_ACCOUNT_ROLE WHERE kind = 'role') THROW 50001, '角色条数不一致', 1;
IF (SELECT COUNT(*) FROM dbo.sys_menu_right) <> (SELECT COUNT(*) FROM dbo.T_ROLE_MENU)
   THROW 50002, '菜单绑定条数不一致', 1;
IF (SELECT COUNT(*) FROM dbo.T_ACCOUNT_USER WHERE CUSTOM_ROLE_ID IS NOT NULL) <>
   (SELECT COUNT(*) FROM dbo.T_ACCOUNT_USER WHERE CUSTOM_GROUP IS NOT NULL)
   THROW 50003, '用户挂角色条数不一致', 1;

COMMIT;
```

切读完成、观察一个版本后再执行「清理」：`DROP TABLE T_ROLE_MENU`、`DROP TABLE T_ACCOUNT_ROLE`，
保留 `*_bak_*` 备份表。**不要在同一个窗口里既切读又删旧表。**

---

## 4. 代码改动清单

### 4.1 后端

| 文件 | 改动 |
|---|---|
| `apps/accounts/models.py` | `Role` → `managed=False`，`db_table="right_group"`；`code = CharField(primary_key=True, db_column="group_name")`；`name → group_info`、`kind → group_kind`、`builtin → is_builtin`、`description → group_desc`、`created_at/updated_at` 去掉 `auto_now*`（外部表由 DB 默认值/触发器维护）；`User.custom_role` → `custom_group = CharField(..., db_column="CUSTOM_GROUP")`（或 FK `to_field="code"`），`to_payload` 的 `roleId/roleName` 语义不变 |
| `apps/accounts/services.py` | `resolve_custom_role(role_code, enterprise_id)` 入参从主键改为组编号，仍校验企业归属；`create_user/update_user` 写 `custom_group`；权限项枚举映射 `PERMISSION_GROUP`（`superuser↔SYSADMIN` 等）集中在该文件 |
| `apps/accounts/views_role.py` | 列表：`Role.objects.filter(Q(group_kind='permission') | Q(enterprise_id=scope))`；新增：`group_name = f"{企业}.{code}"`，唯一性由 PK 兜底、提示改「编码已被占用」；改名/删除/菜单绑定仍走 `_assert_owned(role, scope)`；权限项仍禁止改删（`is_builtin or kind='permission'`） |
| `apps/menus/models.py` | `RoleMenu` → `db_table="sys_menu_right"`；`role` FK → `Role`（`to_field="code"`、`db_column="group_name"`）、`menu` FK `db_column="menuid"`；唯一约束改名 `UQ_SYS_MENU_RIGHT` |
| `apps/menus/role_menu.py` | `scope_for()` 读 `viewer.custom_group` + `role.menu_scope`；`set_role_menus(role, ids, scope)` 写 `sys_menu_right`；`menu_ids_map()` 按 `group_name` 聚合；`ALWAYS_VISIBLE_PATHS` 逻辑不变 |
| `apps/menus/selectors.py` | 逻辑不变，仅确认 `_scope_ids` 取的字段来源换成 `group_kind='role'` |
| `apps/enterprises/services.py` | `_rebind_references` 增加 `right_group.enterprise_id`（企业改编号时角色也要跟着迁）——**这轮新加的第 4 张表** |
| `apps/accounts/migrations/0007_*.py` | 用 `SeparateDatabaseAndState`：`database_operations=[]`，`state_operations` 反映新模型；`RunPython` 先校验 `COL_LENGTH('right_group','group_kind')` 存在，否则 `RuntimeError('请先执行 11~13 号 SQL')`，避免状态与库脱节 |
| `scripts/smoke_test.py` | 角色段：断言 `right_group` 只有 3 条 `kind=permission`、新增角色落 `group_name` 带企业前缀、跨企业改删 403、用户挂角色读写 |
| `scripts/check_right_group.py`（新增） | 照 `check_department.py` 的做法：SQL 脚本 ⇄ 库 ⇄ 模型三方逐列核对（含 PK/索引/CHECK） |
| `docs/sql/sqlserver/03_right_group.sql` / `07_sys_menu_right.sql` / `09_seed_right_group.sql` | 改成"新建库即最终形态"：03 带扩展列，07 改 menuid 类型与 FK，09 用 MERGE 写 3 条权限项（`group_kind='permission'`） |
| `docs/sql/sqlserver/README.md` | 执行顺序补 `11/12/13`（扩表 → 改绑定表 → 迁数据） |

> Django 迁移只切"模型状态"，DDL 全在 SQL 脚本里：与项目现有的 `dbo.department` / `sys_companyinfo` 外部表做法一致，
> DBA 能单独审 SQL，也不会让 `migrate` 在别人机器上瞎改遗留表。

### 4.2 前端（改动很小，因为 `roleId` 一直是 opaque string）

| 文件 | 改动 |
|---|---|
| `src/types/index.ts` | `Role.id` 注释改为"组编号 `group_name`"；新增可选 `groupKind`；`enterpriseId` 保留 |
| `src/views/system/RoleManageView.vue` | 列表「编码」列展示 `group_name`（可去掉企业前缀只显示短码）；新增角色抽屉里编码提示改「企业内唯一，保存后自动加企业前缀」 |
| `src/components/user/UserEditDrawer.vue` / `UserCreateDrawer.vue` | 无需改逻辑（`roleId` 值只是从 hex 变成 `ERP-DEMO.xxx`）；确认下拉过滤仍按 `kind==='role'` |
| `src/api/role.ts` | 无结构变化 |

---

## 5. 关联方式对比（这次真正变的东西）

```
改造前：  T_ACCOUNT_ROLE(id char32) ──< T_ROLE_MENU(ROLE_ID, MENU_ID)
                 ▲
                 └── T_ACCOUNT_USER.CUSTOM_ROLE_ID

改造后：  right_group(group_name nvarchar80, group_kind, enterprise_id, menu_scope …)
                 ▲                                    ▲
                 │                                    └──< sys_menu_right(group_name, menuid)
                 └── T_ACCOUNT_USER.CUSTOM_GROUP
```

* 关联键从「代理主键 id」换成「业务编码 group_name」，与遗留 `sys_operator.operategroup`（也存 group_name）对齐；
* 一个组可以挂 0..n 个菜单项；「0 条」的语义由 `right_group.menu_scope` 决定，**不再靠条数判断**，
  这样删光菜单也不会把权限放开（fail-open）；
* 新增一类权限条目（岗位、功能点）= `right_group` 插一行并给新的 `group_kind`，表结构不用动；
* 内置的 3 条权限项带 `is_builtin=1` + `group_kind='permission'`，接口层照旧禁改删。

---

## 6. 需要验证的关键点

### 6.1 迁移正确性（一次性，必须在切读前跑完）

1. 条数守恒：`right_group where group_kind='role'` == 旧 `T_ACCOUNT_ROLE where kind='role'`；
   `sys_menu_right` == 旧 `T_ROLE_MENU`；`CUSTOM_GROUP` 非空数 == 旧 `CUSTOM_ROLE_ID` 非空数。
2. 逐条映射：用 `group_name` 反查不到旧 code 的记录数 = 0；`sys_menu_right.menuid` 全部能在 `T_MENU_ITEM.id` 命中（无孤儿）。
3. 编码规则：`<企业>.<code>` 长度 ≤ 80；同一企业同 code 无重复；3 条权限项仍是 `SYSADMIN/ADMIN/USER`。
4. `menu_scope` 原值保留（`cs1` / `库管员` 仍是 `custom`，不能被默认值 `all` 冲掉）。
5. 备份表存在且行数一致；清理脚本**尚未**执行。

### 6.2 功能回归（切读后必跑）

6. 角色管理：列表 / 新增 / 改名 / 删除 / 「可见菜单项」保存与回显（含固定项置灰、取消不回写）。
7. 权限项：3 条仍不可改删；「权限」下拉值仍是 `superuser/admin/user`（映射正确，前端不用改）。
8. 用户：编辑抽屉角色下拉、保存、回显；`PUT /users/<id>/` 的 `roleId` 传 `group_name`；
   跨企业角色挂人仍 400。
9. 企业隔离：切企业后角色列表只出本企业 + 全局权限项；跨企业改删 403；角色编码同值跨企业可建（前缀不同）。
10. 侧边栏：`menu_scope=all` 出「非管理员可见」全量；`custom` 只出绑定项 + 祖先；`custom` 且 0 条 → 只剩固定项（**不能** fail-open）。
11. 鉴权不变：普通用户看不到「系统管理」；管理员/超管菜单不受 `right_group` 影响。
12. 企业改编号：`_rebind_references` 现在要多迁一张 `right_group`，切编号后角色仍属于该企业。

### 6.3 工程侧

13. `migrate` 在空库/存量库都能过：空库靠 `03/07/09`，存量库靠 `11/12/13` + `--fake` 状态迁移；
14. `scripts/check_right_group.py` 三方零差异（列/类型/可空/默认/PK/索引/CHECK）；
15. `seed_menus`、角色初始化脚本可重复执行（MERGE 幂等），重复跑不改数据；
16. 回滚演练：用 `*_bak_*` 恢复 `right_group` + `T_ROLE_MENU` + `T_ACCOUNT_USER`，确认能回到改造前；
17. 并发：`set_role_menus` 的「删旧 + 写新」必须在同一事务（现状已是 `transaction.atomic`，改造后保持）。

---

## 7. 风险与前置条件

| 风险 | 处置 |
|---|---|
| `right_group` / `sys_menu_right` 是 DBA 维护的遗留表，加列/改列型需要变更窗口 | 先提 DBA 审核；`11/12` 全部幂等、可独自执行 |
| `sys_menu_right.menuid` 由 int 改 nvarchar 可能影响老客户端 | `sys_menu` 当前 0 行，说明该表未被启用；若仍不放心，走 §2.2 的**方案 B**（新表 `T_GROUP_MENU`） |
| 权限项编码大小写不一致（`SYSADMIN` vs `superuser`） | 代码集中维护双向映射，API 对外仍返回枚举值，前端零改动 |
| 删除 `T_ACCOUNT_ROLE` 不可逆 | 分三阶段（扩表 → 切读 → 下线），每阶段保留备份表，观察一个版本再删 |
| 自定义角色编码长度（20+1+40=61）超过原 `nvarchar(50)` | `group_name` 扩到 80；`group_info` 仍 50（名称上限本就是 32，够用） |

---

## 8. 实施阶段（建议）

| 阶段 | 内容 | 可回滚 |
|---|---|---|
| **P0** | 执行 `11/12` 扩表 + `13` 迁数据（不删旧表）；新模型 `managed=False` 但**暂不切读**；`check_right_group.py` 上线 | 是（旧表仍在） |
| **P1** | 切读：模型/服务/接口全走 `right_group` + `sys_menu_right`；跑 smoke + 全部 verify 脚本 | 是（改回 `db_table` 即可） |
| **P2** | 观察一个版本后 `DROP TABLE T_ROLE_MENU / T_ACCOUNT_ROLE`、删 `CUSTOM_ROLE_ID` 列 | 否（只能靠备份表） |

> P0 与 P1 之间建议加一次「双读比对」：列表接口同时读两张表，差异写日志，确认 0 差异再切。
