# 数据库重构设计：接入 sys_operator / right_group / sys_companyinfo

> 状态：**设计已落地为脚本并执行**（新表已建在 `database` 库里）。
> **应用代码尚未切换**，系统当前仍读写旧表（`T_ACCOUNT_USER` / `T_MENU_*`）。
> 切换属于破坏性变更，需确认后再做，见第 6 节。

---

## 1. 先说结论：三处硬冲突

DBA 给的三张表是**老 ERP 的表**，和现有项目的用户模型有几处对不上的地方。
表名/字段名不动的前提下，只能这样取舍：

| # | 冲突 | 现状 | 方案 | 影响 |
|---|---|---|---|---|
| 1 | `sys_operator.password` 只有 `nvarchar(30)` | Django `pbkdf2_sha256` 哈希是 88 字符 | 存 `P:` + `base64(pbkdf2_sha256(pwd, salt=usersn, 120000))[:28]`，正好 30 字符；同时兼容"老明文"并首次登录自动升级 | 安全性低于标准 PBKDF2 全量哈希，但远好于明文。要上完整 PBKDF2 必须扩列到 128（= 改表） |
| 2 | `sys_operator` **没有企业归属列** | `User.enterprise_id` 直接存企业编号 | 新增绑定表 `sys_operator_company(operatorid PK, companyid)` | 多一次 join；比塞进 `memo` 干净 |
| 3 | `sys_operator` 没有昵称/手机/邮箱/创建时间/启用状态 | 用户管理页都有 | 昵称回落到 `usersn`；手机/邮箱与创建时间**下线**；启用状态用遗留列 `status('1'/'0')` | 前端要删 3 个输入框和 1 列表格 |

如果这三条里有一条不能接受（尤其是密码强度），需要回去和 DBA 谈扩列 —— 那是唯一干净的解法。

---

## 2. 现有结构 vs 目标结构

| 现有表 | 目标表 | 处理方式 |
|---|---|---|
| `T_ACCOUNT_USER`（Django `AbstractUser` + 5 个扩展列 + 2 张 M2M） | **`sys_operator`**（12 列） + `right_group` | 新建表，改造模型；旧表保留为备份 |
| `T_MENU_ITEM`（18 列，char32 主键） | **`sys_menu`**（16 列，int 自增） | 重新设计 |
| `T_MENU_TOPBAR`（8 列） | **`sys_topbar`**（8 列，int 自增） | 重新设计 |
| `T_MENU_TOPBAR_ITEM`（7 列） | **`sys_topbar_item`**（7 列） | 重新设计 |
| 无 | **`sys_menu_right`**（菜单 × 权限组） | 新增，取代代码里写死的 `ROLE_GATED_PREFIXES` |
| 无 | **`sys_operator_company`**（操作员 × 企业） | 新增，补 `sys_operator` 缺失的企业归属 |
| `sys_companyinfo`（17 列，`managed=False`） | 不变 | 上一轮已完成 |

语义没有丢，只是换承载方式：

| 业务能力 | 旧承载 | 新承载 |
|---|---|---|
| 登录账号 | `username` | `sys_operator.usersn` |
| 密码校验 | Django hash（88 字符） | `sys_operator.password`（30 字符，见 1.1） |
| 三档角色 | `role` 枚举 | `sys_operator.operategroup` → `right_group` |
| 账号启停 | `is_active` | `sys_operator.status`（`'1'`启用 / `'0'`停用 / NULL 视为启用） |
| 所属企业 | `enterprise_id` | `sys_operator_company.companyid` |
| 菜单可见性 | 代码里按路径前缀硬编码 | `sys_menu_right` 数据驱动 |
| 在线状态 | 无 | `sys_operator.online`（登录置 `'1'`，仅展示/审计，不作鉴权依据） |
| 界面语言 | 无 | `sys_operator.lang`（`jt` 简体 / `ft` 繁体 / `Eng`） |

---

## 3. 目标表结构

建表脚本（可直接执行，已跑过）：

```
docs/sql/sqlserver/
├─ 01_sys_companyinfo.sql        DBA 原始脚本（逐字未改）
├─ 02_sys_operator.sql           DBA 原始脚本（逐字未改）
├─ 03_right_group.sql            DBA 原始脚本（逐字未改）
├─ 04_menu_topbar.sql            我方设计：sys_topbar / sys_menu / sys_topbar_item / sys_menu_right
├─ 05_sys_operator_company.sql   我方设计：sys_operator_company
└─ 06_seed_right_group.sql       权限组种子（SYSADMIN / ADMIN / USER，MERGE 幂等）
```

执行：`python manage.py init_sqlserver`（缺表才建、种子每次跑）。

### 3.1 表间关系

```
right_group (group_name PK逻辑)
    ▲ group_name（逻辑外键，无物理约束）
    │
sys_operator (id IDENTITY)  ──operategroup──▶ right_group.group_name
    │ id
    │（逻辑外键，无物理约束）
    ▼
sys_operator_company (operatorid PK) ──companyid──▶ sys_companyinfo.companyid（逻辑外键）

sys_topbar (id)
    │ 1
    ├──────────────▶ N sys_topbar_item (topbarid)   [物理 FK, ON DELETE CASCADE]
    │
    │ 1
    └──────────────▶ N sys_menu (topbarid)          [物理 FK, 允许 NULL]
                          │
                          ├─ parentid → sys_menu.id  [物理 FK, 自关联, 最多 3 级]
                          └─ id ← sys_menu_right.menuid [物理 FK, CASCADE]
                                     └─ group_name → right_group（逻辑外键）
```

**逻辑外键 vs 物理外键**：`sys_operator` / `right_group` / `sys_companyinfo` 三张表
**都没有物理主键或唯一约束**（DBA 脚本就是这么定义的，见 `check_sqlserver.py` 的断言）。
SQL Server 的 FK 必须指向唯一列，所以对它们只能做**逻辑外键**：约束由服务层校验，
索引由我方的表补上。我方自己设计的表之间才用物理 FK。

### 3.2 `sys_topbar`（顶栏）

| 列 | 类型 | 空 | 键 | 说明 |
|---|---|---|---|---|
| `id` | int IDENTITY | 否 | PK | 内码 |
| `topbarcode` | nvarchar(50) | 否 | UQ | 业务唯一键（原 `code`） |
| `topbarname` | nvarchar(50) | 否 | | 显示名 |
| `issystem` | bit | 否 | | 系统内置只读 |
| `sortno` | int | 否 | | 同级从 1 连续 |
| `remark` | nvarchar(200) | 是 | | 说明 |
| `createdate` / `updatedate` | datetime | 否/是 | | |

索引：`PK_sys_topbar`、`UQ_sys_topbar_code`。

### 3.3 `sys_menu`（侧边栏菜单）

| 列 | 类型 | 空 | 键 | 说明 |
|---|---|---|---|---|
| `id` | int IDENTITY | 否 | PK | 内码 |
| `parentid` | int | 是 | FK→sys_menu.id | NULL = 一级菜单 |
| `menuname` | nvarchar(50) | 否 | | 菜单名 |
| `icon` | nvarchar(50) | 是 | | Element Plus 图标名 |
| `path` | nvarchar(200) | 是 | 唯一（过滤） | 路由地址；分组节点为空 |
| `component` | nvarchar(50) | 是 | | 前端视图标识（registry key） |
| `menutype` | char(1) | 否 | CHECK('S','C') | S=系统内置只读 |
| `menulevel` | tinyint | 否 | CHECK(1..3) | 层级 |
| `sortno` | int | 否 | | 同级从 1 连续 |
| `topbarenabled` | bit | 否 | | 本菜单启用顶栏 |
| `topbarid` | int | 是 | FK→sys_topbar.id | 绑定的顶栏 |
| `isexternal` | bit | 否 | | 外链新窗口 |
| `enabled` | bit | 否 | | 停用则不下发 |
| `remark` | nvarchar(200) | 是 | | |
| `createdate` / `updatedate` | datetime | 否/是 | | |

索引：
- `IX_sys_menu_parent (parentid, sortno)` —— 建树与同级排序
- `IX_sys_menu_topbar (topbarid)` —— 顶栏删除前的引用检查
- `UX_sys_menu_path (path) WHERE path IS NOT NULL AND path <> ''` —— 路由唯一（分组节点豁免）

### 3.4 `sys_topbar_item`（顶栏导航项，最多三级）

| 列 | 类型 | 空 | 键 |
|---|---|---|---|
| `id` | int IDENTITY | 否 | PK |
| `topbarid` | int | 否 | FK→sys_topbar.id（CASCADE） |
| `parentid` | int | 是 | FK→sys_topbar_item.id（自关联，最多三级） |
| `itemlevel` | tinyint | 否 | 层级 1..3（CHECK） |
| `itemtitle` | nvarchar(50) | 否 | |
| `path` | nvarchar(200) | 是 | 叶子必填，纯分组可为空 |
| `icon` | nvarchar(50) | 是 | |
| `sortno` | int | 否 | 同级从 1 连续 |
| `menuid` | int | 是 | FK→sys_menu.id |

索引：`IX_sti_topbar (topbarid, sortno)`。

### 3.5 `sys_menu_right`（菜单 × 权限组）

| 列 | 类型 | 空 | 键 |
|---|---|---|---|
| `menuid` | int | 否 | PK(联合) / FK→sys_menu.id（CASCADE） |
| `group_name` | nvarchar(50) | 否 | PK(联合)，逻辑外键→right_group.group_name |

索引：`IX_smr_group (group_name)`。

**语义**：某菜单在表里**没有记录 = 所有权限组可见**；有记录 = 只对列出的组下发。

> ⚠️ 库里已有一张 **`sysright`**（`FID bigint`、`FMod`、`FZMod`、`FGNMod`、`FFormNumber`、
> `FClassID`、`FMenuName nvarchar(100)`、`group_name nvarchar(100)`，当前 0 行），
> 看起来就是老系统的「权限组 × 菜单」明细表。**如果它确实是这个用途，应该复用 `sysright`，
> 我这张 `sys_menu_right` 就是多余的**——它比 `sys_menu_right` 多了模块/窗体编号维度。
> 这条需要你或 DBA 确认后再定（见第 9 节第 3 条）。
这样"普通用户看不到系统管理"从代码常量变成一行数据：

```sql
-- 让「系统管理」及其子菜单只对 SYSADMIN / ADMIN 可见
INSERT INTO sys_menu_right (menuid, group_name)
SELECT id, 'SYSADMIN' FROM sys_menu WHERE path = '/system'
UNION ALL SELECT id, 'ADMIN' FROM sys_menu WHERE path = '/system';
```

### 3.6 `right_group`（DBA 定义，逐字未改）

| 列 | 类型 | 空 | 说明 |
|---|---|---|---|
| `group_name` | nvarchar(50) | 否 | 权限组编号（逻辑主键，**无物理约束**） |
| `group_info` | nvarchar(50) | 是 | 权限组名称 |

种子三行：`SYSADMIN`=超级管理员、`ADMIN`=管理员、`USER`=普通用户。

> 注意宽度差异：`sys_operator.operategroup` 是 **30**，`right_group.group_name` 是 **50**。
> 关联时以 30 位为准（操作员侧截断风险），组编号建议全大写短码，别超过 30。

### 3.7 `sys_operator`（DBA 定义，逐字未改）

12 列原样使用。业务读写规则：

| 列 | 读写 | 规则 |
|---|---|---|
| `id` | 只读 | 自增；接口输出转字符串 |
| `employeeid` | 只读 | `0` = 内置 system 账号；本系统暂无 employee 表，新建账号填 `0` |
| `usersn` | 读写 | 登录账号，4–18 位字母/数字/下划线，唯一性由服务层保证（无唯一索引） |
| `password` | 读写 | 见 1.1；**永不出现在任何接口响应里** |
| `operategroup` | 读写 | 权限组编号，必须存在于 `right_group` |
| `group_name` | 只写 `NULL` | 遗留列，与 `operategroup` 同义，写 NULL 避免两处不一致 |
| `operateproperty` / `ver` | 不读写 | 遗留 |
| `status` | 读写 | `'1'` 启用 / `'0'` 停用 / NULL 按启用处理 |
| `memo` | 读写 | 备注（**不再拿来存昵称**） |
| `online` | 读写 | 登录置 `'1'`、登出置 `'0'`；JWT 无状态，仅展示 |
| `lang` | 读写 | `jt` 默认 |

### 3.8 `sys_operator_company`（我方设计）

| 列 | 类型 | 空 | 键 | 说明 |
|---|---|---|---|---|
| `operatorid` | int | 否 | PK | 逻辑外键→`sys_operator.id`，一账号一家企业 |
| `companyid` | nvarchar(20) | 否 | IX | 逻辑外键→`sys_companyinfo.companyid` |
| `binddate` | datetime | 否 | | 绑定时间 |

将来要多企业：把 PK 改成 `(operatorid, companyid)` 即可，业务 SQL 不用改。

---

## 4. 硬冲突的处理细节

### 4.1 密码（`nvarchar(30)`）

存储格式：`P:` + 28 字符 = **30**，刚好占满。

```
P:<base64(pbkdf2_hmac('sha256', pwd, salt=usersn, iterations=120000))[:28]>
```

- **盐用 `usersn`**：列宽不允许再存随机盐；工号唯一，能挡住全局彩虹表；
  120000 轮 PBKDF2 下按用户预计算不现实。
- **兼容老数据**：值不以 `P:` 开头 → 按明文比对；命中后立刻改写为 `P:` 格式（透明升级）。
- **风险**：截断后有效强度约 168 bit（PBKDF2 输出），仍远强于 MD5/SHA1；
  但**不是**标准 Django `pbkdf2_sha256`，不能用 `check_password` 直接校验，要自己实现。

### 4.2 企业归属

`sys_operator_company`，一对一。选企业时校验 `sys_companyinfo.companyid` 存在；
删企业前先查有没有账号绑着（原逻辑保留）。

### 4.3 昵称 / 手机 / 邮箱 / 创建时间

| 字段 | 处置 | 前端影响 |
|---|---|---|
| `nickname` | 下线，显示名用 `usersn` | 新增用户抽屉删掉该输入框；列表"昵称"列改为"姓名（=工号）" |
| `phone` / `email` | 下线 | 抽屉删两个输入框；接口仍保留 key 但恒为 `""`，避免前端 undefined |
| `createdAt` | 下线（表里没有时间列） | 用户列表去掉"创建时间"列 |
| `lastLoginIp` | 下线 | 已有列只在前端个人中心展示，改为不展示 |

> 想保留这些字段，唯一干净的路是让 DBA 扩列或提供 `employee` 表 —— 需要你拍板。

---

## 5. 数据迁移

### 5.1 阶段

| 阶段 | 内容 | 可回滚 |
|---|---|---|
| P0 | 全库备份 `BACKUP DATABASE [database] TO DISK=...`；`init_sqlserver` 建新表 | 恢复备份 |
| P1 | 数据搬迁（下面 5.2 的 SQL），旧表**只读不动** | 清空新表即可 |
| P2 | 代码切换：模型改指新表 + 认证后端 + 菜单选择器改读 `sys_menu` | `git revert` + 旧表还在 |
| P3 | 回归：`smoke_test.py` 改造 + 前端联调清单（第 8 节） | — |
| P4 | 观察 2 周后把旧表改名 `T_ACCOUNT_USER_bak` 等，再 30 天后删 | 改回名字 |

### 5.2 迁移 SQL（要点）

**用户 → sys_operator**

```sql
-- 角色映射：superuser→SYSADMIN, admin→ADMIN, user→USER
INSERT INTO sys_operator (employeeid, usersn, password, operategroup, memo, status, lang, online)
SELECT
    0,
    LEFT(u.username, 18),
    u.password,                      -- 88 字标准哈希放不进 30 位，见下
    CASE WHEN u.role = 'superuser' THEN 'SYSADMIN'
         WHEN u.role = 'admin'     THEN 'ADMIN'
         ELSE 'USER' END,
    LEFT(u.nickname, 100),
    CASE WHEN u.is_active = 1 THEN '1' ELSE '0' END,
    'jt', '0'
FROM T_ACCOUNT_USER u;
```

> **密码不能直接 select 过来**：Django 的 88 字符哈希塞不进 30 位。
> 迁移分两步：① 先写占位 `P:` + 空；② 用一次性脚本**让用户首次登录时重设密码**
> （或由管理员重置）。这是列宽限制下的必然代价，需要提前和业务确认。

**企业绑定 → sys_operator_company**

```sql
INSERT INTO sys_operator_company (operatorid, companyid)
SELECT o.id, c.companyid
FROM T_ACCOUNT_USER u
JOIN sys_operator o ON o.usersn = LEFT(u.username, 18)
JOIN sys_companyinfo c ON c.companyid = u.enterprise_id
WHERE ISNULL(u.enterprise_id, '') <> '';
```

**菜单 / 顶栏**：用 `MERGE ... OUTPUT` 保留旧 id → 新 id 的映射，
按 `menulevel` 从 1 到 3 分批插入，父节点用 path 反查新 id：

```sql
MERGE sys_menu AS t
USING (SELECT id AS srcid, name, icon, path, component, menu_type, menulevel, sortno,
              topbarenabled, isexternal, enabled, description
       FROM T_MENU_ITEM WHERE menulevel = 1) AS s
ON 1 = 0
WHEN NOT MATCHED THEN
    INSERT (menuname, icon, path, component, menutype, menulevel, sortno, topbarenabled, isexternal, enabled, remark)
    VALUES (s.name, s.icon, NULLIF(s.path, ''), NULLIF(s.component, ''), s.menu_type, 1, s.sortno,
            s.topbarenabled, s.isexternal, s.enabled, s.description)
OUTPUT s.srcid, inserted.id INTO #map_menu (srcid, newid);
-- 二、三级：parentid = (SELECT newid FROM #map_menu WHERE srcid = 本行 parent 的旧 id)
```

**菜单可见性 → sys_menu_right**：原来是代码里 `ROLE_GATED_PREFIXES = ("/system", {superuser, admin})`，
迁成数据：给所有 `path` 以 `/system` 开头的菜单插 `SYSADMIN` / `ADMIN` 两行。

### 5.3 回滚

- 旧表在 P2/P3 期间**保持只读存在**，出问题 `git revert` + 改回旧模型即可；
- 新表数据是派生数据，`TRUNCATE` 后重跑 P1 即可；
- P0 的备份是最后一道保险。

---

## 6. 代码改动清单（待执行）

| 模块 | 改动 |
|---|---|
| `apps/accounts/models.py` | `User` 不再继承 `AbstractUser`，改为映射 `sys_operator`（`managed=False`），属性 `username/password/role/is_active` 映射到 `usersn/password/operategroup/status` |
| `apps/accounts/services.py` | 密码：`hash_operator_password` / `verify_operator_password`（含明文升级）；登录失败节流沿用 |
| `apps/accounts/backends.py`（新增） | 自定义认证后端（Django 的 `ModelBackend` 依赖 `user.password` 与 `is_active`，需适配） |
| `apps/accounts/views_user.py` | 列表/建号/改角色/启停：角色写 `operategroup`，启停写 `status` |
| `apps/enterprises/services.py` | `bind_user` / `list_for` 改读 `sys_operator_company` |
| `apps/menus/models.py` | `Menu/TopBar/TopBarItem` 改映射 `sys_menu` / `sys_topbar` / `sys_topbar_item`（`managed=False`，列名用 `db_column`） |
| `apps/menus/selectors.py` | `build_tree` 用 `sys_menu_right` 过滤，删掉 `ROLE_GATED_PREFIXES` |
| `apps/menus/seed_data.py` | 系统菜单种子改按新表结构写入 |
| 迁移文件 | `accounts` / `menus` 的迁移全部重建为 `managed=False` 的状态记录（不再建表） |
| 前端 | `UserCreateDrawer` 删昵称/手机/邮箱；`UserManageView` 去"创建时间"列；`types` 里对应字段标 optional |

---

## 7. 前后端字段映射

### 7.1 用户（`GET/POST /api/auth/users/`）

| 库列 | 后端模型属性 | 接口 JSON | 前端 `UserInfo` | 备注 |
|---|---|---|---|---|
| `id` | `id` | `id`（string） | `id` | int → 字符串，保持契约 |
| `usersn` | `username` | `username` | `username` | 唯一性服务层校验，≤18 |
| `password` | `password` | **不输出** | — | 只写 |
| `operategroup` | `operategroup` | `role` | `role` | `SYSADMIN→superuser`、`ADMIN→admin`、`USER→user` |
| `group_info`（join） | — | `roleLabel` | `roleLabel` | 中文名 |
| `status` | `status` | `isActive` | `isActive` | `'0'`→false，其余 true |
| `memo` | `memo` | `remark` | `remark`（新增可选） | 备注 |
| `lang` | `lang` | `lang` | — | 预留 |
| `online` | `online` | `online` | — | 仅展示 |
| `sys_operator_company.companyid` | `enterprise_id` | `enterpriseId` | `enterpriseId` | join 取 |
| — | — | `nickname` | `nickname` | **固定返回 `usersn`**（兼容旧字段） |
| — | — | `displayName` | `displayName` | = `usersn` |
| — | — | `phone` / `email` | 同 | **恒为 `""`**（字段保留，前端隐藏） |
| — | — | `createdAt` | 同 | **恒为 `""`**（前端不再展示） |

### 7.2 菜单（`GET /api/menus/tree/`、`bootstrap`）

| 库列 | 接口 JSON | 前端 `MenuNode` |
|---|---|---|
| `id` | `id`（string） | `id` |
| `parentid` | `parentId` | `parentId` |
| `menuname` | `name` | `name` |
| `icon` | `icon` | `icon` |
| `path` | `path` | `path` |
| `component` | `component` | `component` |
| `menutype` | `menuType`（`system`/`custom`） | `menuType` |
| `menulevel` | `level` | `level` |
| `sortno` | `sort` | `sort` |
| `topbarenabled` | `topbarEnabled` | `topbarEnabled` |
| `topbarid` | `topbarId`（继承后） | `topbarId` |
| `isexternal` | `external` | `external` |
| `enabled` | `enabled` | `enabled` |
| `remark` | `description` | `description` |
| `sys_menu_right` | （服务端过滤，不下发） | — |

> 原来菜单上的 `visible_to_user`（非管理员是否可见）**由 `sys_menu_right` 取代**，
> 接口不再返回该字段；前端 `MenuDialog` 里的那个开关改为「按权限组勾选」。

### 7.3 顶栏（`GET /api/menus/topbars/`）

| 库列 | 接口 JSON | 前端 `Topbar` |
|---|---|---|
| `id` | `id`（string） | `id` |
| `topbarcode` | `code` | `code` |
| `topbarname` | `name` | `name` |
| `issystem` | `isSystem` | `isSystem` |
| `sortno` | `sort` | `sort` |
| `remark` | `description` | `description` |
| `sys_topbar_item.*` | `items[]`（`id/title/path/icon/sort/menuId`） | `items` |

---

## 8. 联调检查点

后端（`smoke_test.py` 改造后逐条断言）：

1. 用 `sys_operator` 账号登录成功；`password` 以 `P:` 开头时校验通过，明文老数据首次登录后自动改写；
2. 错误密码返回 400（不是 401）、验证码错误走原逻辑；
3. `role` 由 `operategroup` 映射正确：三个组分别拿到 `superuser/admin/user`；
4. `status='0'` 的账号登录被拒；
5. 普通用户 `bootstrap` 不含 `/system/*` 菜单（由 `sys_menu_right` 驱动，不是代码写死）；
6. 管理员能看到「系统管理」但建号仍受限（403）；
7. 企业列表 `currentId` / `currentCode` 来自 `sys_operator_company`；
8. 新建用户：管理员只能给自己企业建号，超管必须选企业（原逻辑不变）；
9. 菜单增删改后 `sys_menu.sortno` 在同级内 1..N 连续；
10. 顶栏删除时若有菜单引用（`sys_menu.topbarid`）被 FK 拦住或提示。

前端（浏览器走查）：

11. 登录 → 工作台 → 侧边栏按权限组渲染，顶栏随菜单切换；
12. 用户管理列表列不再有"创建时间"；新增用户抽屉只有 账号/权限/所属企业/密码/确认密码；
13. 个人中心显示 `usersn`，"昵称"位置显示账号；
14. 菜单管理的新建/编辑弹窗里「非管理员可见」换成权限组多选，保存后侧边栏实时生效；
15. 企业信息管理：超管列表 + 管理员详情两种形态不变。

---

## 9. 遗留问题

1. **密码强度**：30 字符列宽决定了不可能用标准 PBKDF2。已按 1.1 折中，**建议争取扩列**。
2. **`employeeid` 无对应表**：本系统没有 `employee`，全部填 `0`（原注释里 `0=system`）。
   将来接人事模块时，姓名/手机/邮箱可从 employee 取，届时把下线的字段补回来。
3. **`sys_menu_right` 可能多余**：库里已有的 `sysright` 列结构为
   `FID bigint / FMod nvarchar(200) / FZMod / FGNMod / FFormNumber nvarchar(255) /
   FClassID int / FMenuName nvarchar(100) / group_name nvarchar(100)`，0 行数据。
   它显然是「权限组 → 菜单/窗体」的映射表。两个方案：

   | 方案 | 做法 | 优点 | 缺点 |
   |---|---|---|---|
   | A（推荐先确认） | 复用 `sysright`，删掉 `sys_menu_right` | 与既有权限体系一致，DBA 已有维护工具 | 用 `FMenuName` 关联，改名即失联；字段语义需 DBA 确认 |
   | B | 保留 `sys_menu_right`（int FK 到 `sys_menu.id`） | 强关联、改名不断链、有物理 FK | 与既有表并存，两套权限数据源 |

   我按 B 建了表，但**没有写任何业务代码依赖它**，切换成本为零。
4. **旧表 `T_ACCOUNT_USER` 及两张 M2M** 在 P4 之前不删，避免无法回滚。
