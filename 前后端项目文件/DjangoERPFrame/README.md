# DjangoERPFrame · 后端（HsERP）

Django 5 + SQL Server 的**纯 API 后端**，与前端 `D:\MyNode\Vue3ERPFrame` 以前后端分离方式协作。
提供 JWT 双令牌认证、图形验证码、三级菜单、菜单级顶栏、用户角色管理。

---

## 1. 目录结构

```
DjangoERPFrame/
├─ manage.py
├─ requirements.txt
├─ .env.example                 # 配置模板（复制为 .env）
├─ .env                         # 本地配置（SQL Server + 进程内缓存），已 gitignore
├─ config/
│  ├─ settings/
│  │  ├─ base.py                # 全部配置项，环境变量驱动；固定 SQL Server
│  │  ├─ dev.py                 # 开发：DEBUG、宽松 ALLOWED_HOSTS、CORS
│  │  └─ prod.py                # 生产：强制 HTTPS Cookie、强制 Redis、HSTS
│  ├─ urls.py                   # /api/auth、/api/menus、/api/system、/admin
│  ├─ wsgi.py / asgi.py
├─ apps/
│  ├─ common/
│  │  ├─ api.py                 # ApiView 基类：解析 Body、鉴权、角色校验、异常兜底
│  │  ├─ responses.py           # {code,msg,data} 统一信封
│  │  ├─ exceptions.py          # 400/401/403/404/429 业务异常
│  │  ├─ middleware.py          # JWT 鉴权中间件 + 慢接口日志
│  │  ├─ cors.py                # 可选 CORS（默认走前端代理，不需要）
│  │  └─ models.py              # BaseModel：32 位 UUID 主键 + 时间戳
│  ├─ accounts/
│  │  ├─ models.py              # User：账号/昵称/企业ID/电话/邮箱/角色
│  │  ├─ tokens.py              # ★ JWT 双令牌：签发、轮换、会话绝对过期、Cookie
│  │  ├─ captcha.py             # 图形验证码（Pillow → PNG，缺失时降级 SVG）
│  │  ├─ services.py            # 注册/登录/改密/失败节流/字段校验
│  │  ├─ views_auth.py          # 验证码、注册、登录、刷新、登出、资料、改密
│  │  ├─ views_user.py          # 用户列表、新建用户（唯一建号入口）、改角色、启停用、重置密码
│  │  └─ urls.py
│  ├─ enterprises/
│  │  ├─ models.py              # ★ Enterprise：编号/名称/联系方式/法人/地址/主机构/LOGO
│  │  ├─ services.py            # 建档、CRUD、用户绑定
│  │  ├─ views.py               # 列表、详情、新建编辑删除、绑定
│  │  └─ migrations/0002_*      # 把历史用户自填的企业编号回填成企业记录
│  ├─ menus/
│  │  ├─ models.py              # ★ Menu（三级/系统只读/绑定顶栏）、TopBar、TopBarItem
│  │  ├─ selectors.py           # 菜单树、顶栏分桶、bootstrap 聚合
│  │  ├─ services.py            # ★ 菜单/顶栏写入校验（层级、路径唯一、系统只读）
│  │  ├─ views.py
│  │  ├─ seed_data.py           # 内置系统菜单 + 演示顶栏/菜单（幂等）
│  │  └─ management/commands/seed_menus.py
│  └─ system/
│     ├─ views.py               # 工作台统计、健康检查
│     └─ urls.py
└─ scripts/
   └─ smoke_test.py             # 37 项接口冒烟测试（注册→登录→刷新→菜单→登出）
```

## 2. 启动

```bash
cd D:\PyCharm\PythonProject\Django\DjangoERPFrame

# 1) 虚拟环境（已创建则跳过）
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 2) 配置
copy .env.example .env      # 按需改 SQL Server 连接串 / Redis 地址

# 3) 建表 + 初始化内置菜单
python manage.py migrate
python manage.py seed_menus --with-admin    # 创建演示超级用户 admin / Admin123456

# 4) 启动
python manage.py runserver 127.0.0.1:8000
```

预期输出：`Starting development server at http://127.0.0.1:8000/`
健康检查：`curl http://127.0.0.1:8000/api/system/health/` → `{"code":200,...,"vendor":"microsoft"}`

## 2.1 SQL Server 接入

当前默认连**本地 SQL Server 2022**（库 `database`，账号 `xiaoyu`），已实跑迁移与全量接口验证。

### 依赖

| 层 | 需要什么 | 说明 |
|---|---|---|
| 系统 | ODBC Driver 17 或 18 for SQL Server | 本机装的是 17；换机器按实际驱动名改 `DB_ODBC_DRIVER` |
| Python | `mssql-django` + `pyodbc` | `mssql-django` 提供 Django 的 `mssql` 后端，`pyodbc` 负责 ODBC 连接 |

### 连接配置（`.env`）

```ini
DB_ENGINE=mssql              # 唯一合法值，填其它会直接抛 ValueError
DB_NAME=database
DB_HOST=127.0.0.1
DB_PORT=1433
DB_USER=xiaoyu
DB_PASSWORD=***
DB_ODBC_DRIVER=ODBC Driver 17 for SQL Server
DB_EXTRA_PARAMS=Encrypt=no;TrustServerCertificate=yes
```

`DB_EXTRA_PARAMS` 说明：老实例/自签证书场景要关加密，否则 pyodbc 会报 SSL 错误；
正式环境如果证书正规，改成 `Encrypt=yes` 即可。

### 建库与初始化（四步）

```bash
cd D://PyCharm//PythonProject//Django//DjangoERPFrame

# ① 建库 + 建登录 + 授权（需 sysadmin，仅在库/账号不存在时执行）
sqlcmd -S 127.0.0.1,1433 -U sa -P <sysadmin密码> -i docs\sql\sqlserver\dba_create_database.sql

# ② 按 DBA 脚本建表（企业表 / 部门表；幂等，已存在则跳过）
.venv\Scripts\python.exe manage.py init_sqlserver

# ③ 其余表由迁移创建（账号/菜单/顶栏/会话等）
.venv\Scripts\python.exe manage.py migrate

# ④ 初始化内置菜单 + 演示超级用户
.venv\Scripts\python.exe manage.py seed_menus --with-admin
```

预期输出：

```
已创建：dbo.sys_companyinfo（01_sys_companyinfo.sql）
已创建：dbo.department（10_department.sql）
已创建：dbo.employee（11_employee.sql）
Applying accounts.0001_initial... OK
Applying menus.0001_initial... OK
菜单数据同步完成：新增菜单 16 个、顶栏 2 个、导航项 5 条
已创建演示超级用户 admin / Admin123456，请首次登录后立即改密
```

> ② 必须在 ③ 之前：`enterprises.0002_backfill_from_users` 要读 `sys_companyinfo`
> （脚本里做了「表不存在就跳过」的保护，但顺序正确才不会漏回填）。

### 表映射

| 模型 | 表名 | 建表方 | 说明 |
|---|---|---|---|
| `enterprises.Enterprise` | `dbo.sys_companyinfo` | **DBA 脚本**（`managed=False`） | 企业档案，17 列，结构见 `docs/sql/sqlserver/README.md` |
| `departments.Department` | `dbo.department` | **DBA 脚本**（`managed=False`） | 部门档案，34 列，结构见 `docs/sql/sqlserver/10_department.sql`；主键 `int` 非自增（取号） |
| `employees.Employee` | `dbo.employee` | **DBA 脚本**（`managed=False`） | 职员档案，47 列，结构见 `docs/sql/sqlserver/11_employee.sql`；主键 `bigint` 非自增（取号） |
| `accounts.User` | `T_ACCOUNT_USER` | Django 迁移 | 账号/昵称/企业ID/电话/邮箱/**权限**/角色外键 |
| `accounts.Role` | `T_ACCOUNT_ROLE` | Django 迁移 | 权限项（kind=permission，内置）与角色（kind=role，可增删）；`MENU_SCOPE` 存可见范围 |
| `menus.RoleMenu` | `T_ROLE_MENU` | Django 迁移 | **角色 × 侧边栏菜单项**绑定（唯一约束 `UQ_ROLE_MENU`，两侧外键级联删除） |
| `menus.Menu` | `T_MENU_ITEM` | Django 迁移 | 菜单，自关联 `PARENT_ID`，最多 3 级 |
| `menus.TopBar` | `T_MENU_TOPBAR` | Django 迁移 | 顶栏 |
| `menus.TopBarItem` | `T_MENU_TOPBAR_ITEM` | Django 迁移 | 顶栏导航项 |

* 业务表主键仍是 `CHAR(32)` 存 32 位 hex（`NVARCHAR(32)`），不依赖 identity；
* 另有两张 `T_ACCOUNT_USER_groups` / `T_ACCOUNT_USER_user_permissions`，是 `AbstractUser`
  的 `groups` / `user_permissions` 自动生成的中间表，业务上不用 Django 权限体系，保留即可；
* 企业表**没有主键约束也没有索引**（原脚本就是这么定义的），Django 也没补；
  编号唯一性由服务层保证（建号前查重）。

### 从 Oracle 迁到 SQL Server 改了什么

| Oracle 特性 | 原先的做法 | 现在 |
|---|---|---|
| `DUAL` 伪表 | 健康检查 `SELECT 1 FROM DUAL` | `SELECT 1` |
| 空串 == NULL | `to_payload()` 里 `or ""` 兜底 | 保留（可空列仍可能是 None），但不再是必需 |
| 企业主键 | `NVARCHAR2(32)` 存 UUID | 表定义是 `int IDENTITY(1,1)`；接口仍输出字符串，前端无感 |
| 主机构 | `BooleanField` | `FHeader nvarchar(50)` 存 `'1'/'0'`，模型给 `is_main` 属性做布尔转换 |
| 创建时间 | `auto_now_add=True` | 原列 `createtime datetime NULL` 无默认值，创建时显式写 `timezone.now()` |
| 更新时间 | `updated_at` 自动维护 | 原表**没有这一列**，接口里 `updatedAt` 取 `createtime` |
| 字段长度 | 宽松（code 64 / remark 500 …） | 严格按列宽（code 20 / remark 200 / email 30 …），服务层提前校验 |
| 驱动 | `oracledb` | `mssql-django` + `pyodbc` + ODBC Driver 17 |

### 运行验证

```bash
# 1) 连通性 + 权限 + 表结构逐列比对（含「无多余约束/索引」）
python scripts/check_sqlserver.py

# 2) 健康检查（vendor 必须是 microsoft）
curl http://127.0.0.1:8000/api/system/health/

# 3) 全量接口回归
python scripts/smoke_test.py
```

实测结果（SQL Server 2022 / `xiaoyu@database`）：

| 检查项 | 结果 |
|---|---|
| `check_sqlserver.py` | **24 / 24 通过**：17 列逐列一致、无多余主键/索引、18 条中文注释、Django 侧 vendor=microsoft |
| `manage.py check` | no issues |
| `manage.py migrate` | 22 个迁移全部 OK |
| `/api/system/health/` | `{"code":200,"database":true,"vendor":"microsoft"}` |
| `scripts/smoke_test.py` | **75 / 75 通过**（含企业 CRUD、建号权限与企业归属、菜单可见性） |

> 本地无 Redis 时缓存退化为进程内，仅影响多进程部署，与数据库无关。

## 2.2 企业信息与绑定

### 数据从哪来

`T_ENTERPRISE` 是机构主数据，三个写入途径：

| 来源 | 说明 |
|---|---|
| 注册/建号自动建档 | 用户填的企业编号若不存在，`ensure_enterprise()` 自动建一条（名称先等于编号） |
| 迁移回填 | `enterprises.0002_backfill_from_users` 把历史用户自填的编号去重后补成记录 |
| 企业信息页新建 | 管理员点「新建企业」手工建档 |

所以「请选择机构」下拉永远覆盖所有已注册企业，不会出现"用户填了企业、下拉里却选不到"。

### 绑定关系怎么存

`T_ACCOUNT_USER.ENTERPRISE_ID` 存**企业编号**（业务主键），不是数据库外键：

* 注册时用户自填编号，此刻企业记录可能还不存在，外键会把流程卡死；
* 编号本来就是企业的业务主键，用它关联不牺牲可读性；
* 一致性由服务层保证：注册、绑定前都校验企业存在。

### 切换逻辑

```
页面加载 → GET /api/enterprises/
          ├─ list        管理员=全部企业；普通用户=只自己绑定的那家
          ├─ currentId   当前用户绑定的企业（下拉默认选中）
          └─ canEdit     是否管理员及以上

下拉切换     → 只改前端展示（表单加载该企业档案），不影响绑定关系
点「绑定」   → PUT /api/enterprises/bind/ → 更新 USER.ENTERPRISE_ID
             └─ 成功后同步前端 userStore.enterpriseId 和「当前绑定」提示
```

切换与绑定刻意分离：只是看看别家资料不会误改自己的归属。

### 权限与保护

| 能力 | 超级用户 | 管理员 | 普通用户 |
|---|---|---|---|
| 查看企业 | 全部（列表） | **仅自己绑定的**（详情） | 仅自己绑定的（详情，只读） |
| 编辑企业资料 | 任意企业 | **仅自己绑定的**，且不能改编号 | ❌ 403 |
| 新建 / 删除企业 | ✅ | ❌ 403 | ❌ 403 |
| 切换绑定 | ✅ | ❌ 403 | ❌ 403 |

**页面形态按角色分叉**（`GET /api/enterprises/` 返回 `canCreate` / `canEdit` 决定）：

* `canCreate=true`（超级用户）→ 企业列表 + 「添加企业」可用 + 行内「编辑 / 绑定到我 / 删除」
* `canCreate=false && canEdit=true`（管理员）→ 当前绑定企业的**只读详情** + 「编辑企业信息」入口；
  「添加企业」按钮可见但禁用（tooltip：仅超级管理员可新建企业）
* 两者皆 false（普通用户）→ 详情只读，无编辑入口，不显示「添加企业」

为什么管理员不能切换绑定？否则他可以先把自己绑到任意企业、再编辑它，
"只能改自己企业"这条限制就形同虚设。同理，管理员提交的 `code` 字段会被后端直接忽略。

删除保护：企业下还有用户绑定时拒绝删除并提示人数；当前登录用户自己绑定的企业，删除按钮直接置灰。

## 3. JWT 双令牌

| 令牌 | 存放 | 有效期 | 说明 |
|---|---|---|---|
| `access_token` | 响应体 → 前端 sessionStorage → `Authorization: Bearer` | 5 分钟（`JWT_ACCESS_TTL`） | 过期后由前端静默续期 |
| `refresh_token` | `HttpOnly` Cookie（`erp_refresh_token`，Path=`/api/auth`） | 默认 1 天；勾选「7 天免登录」7 天 | JS 读不到，XSS 拿不走 |

**刷新轮换 + 绝对过期（Redis 会话）**

```
登录  ──► 建会话 sid，记 {user_id, jti, login_at, expires_at = login_at + 7d}
        └─ 发 access(5min) + refresh(cookie 1d/7d)

刷新  ──► 校验签名/类型/exp ─► 读 Redis 会话
        ├─ 会话不存在 ─────────────► 401 重新登录
        ├─ jti 不匹配且非宽限期重放 ─► 判定令牌被盗，销毁整条会话 → 401
        ├─ 生成新 jti 覆盖旧值（旧 refresh 立即作废）
        ├─ Cookie 有效期 = min(1d 或 7d, 会话剩余时间)
        └─ 会话 expires_at 不变 ─── 绝对过期永远是「登录时间 + 7 天」
```

* **为什么用 Redis**：会话与 jti 必须跨进程共享，否则多 worker 部署时刷新会随机失败；
  同时它的 TTL 天然等于会话剩余时间，到期自动清理。
* **60 秒宽限期**：多标签页并发刷新时，第二个请求携带的旧 jti 属于良性重放，
  否则用户会被莫名踢下线（`tokens.REUSE_GRACE_SECONDS`）。
* **未配 Redis** 时自动退化为进程内缓存，仅够本地开发（`config/settings/base.py`）。

### 验证码渲染格式（`AUTH_CAPTCHA_FORMAT`）

| 值 | 说明 |
|---|---|
| `png`（默认） | Pillow 渲染位图，抗机器识别。**生产环境强制为此值**（`config/settings/prod.py` 硬编码） |
| `svg` | 字符以矢量文本输出，脚本可自动读取。**仅供本地联调/自动化测试** |

本地 `.env` 已设为 `svg`，这样 `scripts/e2e_proxy_check.py` 能自动填验证码完成端到端验证；
切生产时不用改代码，`prod.py` 会强制覆盖为 `png`。

## 4. 菜单与顶栏模型（双通道）

侧边栏与顶栏不是「一张表随便连」，而是**两条平行、互不相通的通道**：

```
system 通道   系统侧边栏 (menu_type=system)  ──只能绑定──▶  系统顶栏 (is_system=True)
custom 通道   自定义侧边栏 (menu_type=custom) ──只能绑定──▶  自定义顶栏 (is_system=False)
```

通道定义只在 `apps/menus/channels.py` 一处：

| 函数 | 作用 |
|---|---|
| `of_menu(menu)` / `of_menu_type()` | 菜单属于哪条通道 |
| `of_topbar(bar)` | 顶栏属于哪条通道（由 `is_system` 推导） |
| `topbars_of(channel)` | 通道内的顶栏 queryset（查询层就隔离） |
| `ensure_binding(menu_type, bar)` | 写入时唯一校验口，跨通道绑定 → 400 |

对应地，读取侧的三件事：

1. `Menu.to_payload()` 输出 `scope`（= `menu_type`），`TopBar.to_payload()` 输出 `scope`（system/custom）；
2. `selectors.build_tree()` 仍是**一棵合并的树**（保持用户看到的排序），但每个节点自带 `scope`；
3. `selectors.collect_channels()`/`bootstrap()` 把顶栏按通道分桶下发：

```json
{
  "menus":   [ { "name": "系统管理", "scope": "system", "topbarId": "…" }, … ],
  "channels": {
    "system": { "label": "系统", "menuLabel": "系统侧边栏", "topbarLabel": "系统顶栏",
                "topbarCount": 1, "topbars": { "…": { "name": "菜单管理导航", "scope": "system" } } },
    "custom": { "label": "自定义", "…": { "name": "示例导航", "scope": "custom" } }
  },
  "topbars": { "…": { … } }   // 兼容字段：两条通道的合并视图
}
```

前端因此只有一条推导链：**当前路由 → 菜单节点 → 节点所在通道 → 该通道桶里的顶栏**
（`stores/menu.ts::topbarOf()`）。系统菜单永远查 `channels.system`，自定义菜单永远查
`channels.custom`，即便 id 在另一条通道里存在也取不到——这就是「两套互不干扰」的实现方式。

```
Menu
├─ menu_type=system  ← seed 命令写入，接口层一律 Forbidden（只能看）
├─ menu_type=custom  ← 用户可增删改
├─ parent/level      ← 最多 3 级；自定义菜单只能挂在自定义菜单下
├─ path/component    ← path 是路由 URL；component 是前端视图注册表 key
├─ external          ← 外链菜单，点击新窗口打开
└─ topbar_enabled + topbar_id → 该菜单激活时顶栏展示哪一组导航（同通道）
```

* **企业隔离（自定义数据必须归属企业）**：

  | 对象 | 字段 | 规则 |
  |---|---|---|
  | 菜单 | `T_MENU_ITEM.enterprise_id` | 自定义菜单必填（= 创建人的企业编号），系统菜单恒为空 |
  | 顶栏组 | `T_MENU_TOPBAR.enterprise_id` | 自定义顶栏组必填，系统顶栏组恒为空 |

  * 读：`selectors._visible_for()` 先判企业——`menu_type=custom` 且
    `enterprise_id != viewer.enterprise_id` 直接不可见；系统菜单（企业为空）不参与；
  * 写：`create_menu / create_topbar` 强制写入 `actor.enterprise_id`（前端传值无效，
    未绑企业直接 400）；`update/delete` 走 `_assert_same_enterprise()` → 403「无权操作其它企业的菜单」；
  * 顶栏组列表只返回「本企业的自定义组 + 系统组」；绑定菜单时两边必须同企业；
  * **切换企业 = 改 `User.enterprise_id`**（`PUT /api/enterprises/bind/`），
    bootstrap 重新计算后侧边栏与顶栏自动跟着变；
  * 管理端菜单树（`/api/menus/tree/`）用 `admin_view=True`：**不按「非管理员是否可见」过滤**
    （管理员要能改隐藏项），但仍按企业过滤。
* **`visible` 的语义是「非管理员是否可见」**：`False` 时普通用户看不到，
  管理员（`can_manage`）在管理端仍可见——否则管理员改完自己也找不到了。
  普通用户看不到「系统管理」由 `ROLE_GATED_PREFIXES` 的 `("/system", {superuser, admin})` 保证。
* **侧边栏排序 = 通道优先 → sort → 创建时间**（`selectors._render_key`）：
  系统菜单整组排在最上方、自定义菜单紧随其后，与 sort 的具体数值无关
  （以前只按 `sort` 排，自定义菜单只要写个更小的 sort 就会插到系统菜单中间）。
* **`orderKey`（排序编号）是层级路径，不是全局流水号**
  （`selectors.assign_order_keys()`）：

  | 层级 | 编号 | 说明 |
  |---|---|---|
  | 一级 | `custom-1`、`custom-2` … | 按通道分别从 1 开始（系统用 `system-`） |
  | 二级 | `custom-1-1`、`custom-1-2`、`custom-2-1` … | 父编号 + **同级序号**（每个父级各自从 1 开始） |
  | 三级 | `custom-1-1-1` … | 同上，逐层拼接 |

  每次查询现算：增删/调序后编号自动连续，不需要回写数据库；被角色过滤或空分组裁剪的节点不占号。
  前端用它做列表渲染的 `key`（`AppSidebar` / `SidebarItem` 的 `:key`），
  避免两条菜单 `sort` 相同时虚拟 DOM 复用错乱。
* **新增菜单不再手填排序**：`create_menu` 未传 `sort` 时用 `_next_sort(parent)` 排到同级末尾
  （同级 `max(sort)+1`，从 1 开始）；界面上的「排序编号」只是把上面的 `orderKey` 只读展示出来。
* **顶栏不做继承**：每个菜单只展示自己绑定的顶栏组，`selectors.build_tree` 不再向下传递
  `topbarId`。未绑定、未启用、跨通道脏数据 → 一律不下发（`_own_topbar()` 判空），
  页面顶部整条不渲染。这样「点不同页面各看各的顶栏」才是可预期的，
  不会因为上级配了顶栏就让一堆子页面跟着出现。
* **节点菜单项不允许顶栏**：`menu.children.exists()` 为真的分组节点既不能启用顶栏
  （`_resolve_topbar` → 400），也不能被顶栏组关联（`_assert_bindable` → 400）；
  给某个菜单加子项时（`create_menu` 带 `parentId`），父菜单原有的顶栏会被 `_demote_group_node` 自动收掉。
* **`defaultPath`**：分组菜单本身没有 path 时，后端算出第一个子菜单的路径，
  前端点「示例中心」直接落到「表单示例」。
* **角色可见性**：`selectors.ROLE_GATED_PREFIXES` 按**路径前缀**指定可见角色，
  `"/system"` 一档就把「系统管理」整块（菜单/顶栏/用户/企业）收在管理员及以上。
  只按前缀拦子项还不够——分组节点自身没有 path，所以对「按角色过滤后的侧边栏」额外做了一次
  **空分组裁剪**：一个纯分组如果所有子项都不可见，整枝不再下发，普通用户不会看到一个点不开的空目录。
  管理端菜单树（`/api/menus/tree/`）不做过滤也不裁剪，管理员仍能看到全部配置
  （包括刚建好还没加子项的分组）。
* **路径唯一（企业内）**：同一企业内同一个路由不能被两个菜单占用（不同企业可同路径），
  且不能占用系统菜单路径；否则该企业下标签页标题会互相覆盖。库上为过滤唯一索引
  `UQ_MENU_ENT_PATH(path, enterprise_id) WHERE path <> ''`。
* **顶栏最多三级**：`TopBarItem.parent/level` 自关联，一级横排、二三级悬浮下拉；
  `services.replace_topbar_items` 收嵌套结构并校验深度，叶子节点必须填路径、分组节点可留空。
* **「加子菜单」的准入只看项类型，与它挂在哪个组无关**（前端 `TopbarDialog.canAddChild` /
  后端 `services._assert_child_rules`）：

  | 类型 | 判定依据 | 能否加子级 |
  |---|---|---|
  | 系统节点项 | `TopBarItem.is_system=True` 且 `path` 留空 | ✅ |
  | 自定义菜单项 | `is_system=False`（叶子 / 节点都算） | ✅（叶子加子级时前端自动清空路径，避免「既跳转又展开」） |
  | 系统菜单项 | `is_system=True` 且 `path` 非空 | ❌ 入口置灰，接口 400「系统菜单项…不支持添加子菜单」 |

  层级深度对所有类型统一封顶三级。类型识别异常（请求带 id 但库里查不到）直接 400 要求刷新，
  不静默当新项；前端 `isSystem` 缺失/非布尔时按系统菜单项处理（fail-closed，列表标「未识别」）。
  后端按**库里的** `is_system` 判定（请求 id 反查），不信任客户端传来的类型。
  系统顶栏组的**基本信息改动与删除**仍返回 403（`update_topbar` / `delete_topbar`），
  导航项走「受保护合并」：`is_system=True` 的项必须原样提交（不可改标题/路径/图标/父级、不可删除），
  但可以在组内新增自定义项、给系统节点项加子项。Django admin 同样限制系统顶栏的字段与删除，
  否则 admin 会成为绕过 403 的后门。
* **绑定关系是 1:n，且只有一份事实来源**：

  ```
  menu ──(Menu.topbar, 单值)──▶ topbar_group     一个菜单项最多绑一个顶栏组
  topbar_group ──(反查 Menu.topbar)──▶ menu×N    一个顶栏组可被多个菜单项共用
  topbar_group ──(TopBarItem)──▶ item×N          一个顶栏组内可有多条导航项（最多三级）
  ```

  `T_MENU_TOPBAR.menu_id` **已删除**（迁移 `menus.0004`）。历史上那一列和 `Menu.topbar` 双写，
  两个入口（菜单弹窗 / 顶栏组弹窗）各改一边，必然出现「一边改了另一边没改」的互相覆盖。
  现在只认 `Menu.topbar`：

  * 顶栏组侧：`services._apply_bindings(topbar, menus)` 做**增量 diff** ——
    新增的菜单写 `topbar=本组 + topbar_enabled=True`，被移除的清空，**原本就在集合里的不动**
    （所以菜单侧手动关掉「启用」不会被组侧保存覆盖）；
  * 菜单侧：`_resolve_topbar` 直接写自己的 `topbar`/`topbar_enabled`，顶栏组侧靠反查立刻可见；
  * 关闭「启用顶栏」只关展示开关、**保留关联**（组侧仍能看到它），再次打开不用重选；
  * 一个菜单项被别的组占用时（`menu.topbar_id` 指向其它组），顶栏组侧保存会 400
    「菜单项「X」已绑定顶栏组「Y」」，避免「从这边保存把那边悄悄顶掉」；
    从菜单侧改绑是用户的显式选择，允许直接迁移（旧组自动失去它）。
* **导航项不再挂「关联菜单」**：原 `T_MENU_TOPBAR_ITEM.menu_id` 已通过迁移删除，
  关联关系统一在 `Menu.topbar`（菜单 → 顶栏组）上；`POST/PUT /api/menus/topbars/` 支持同时提交 `menuIds`（数组）与 `items`（嵌套数组），
  新建即可带一组导航项。旧的单值 `menuId` 仍然兼容（内部当成长度 1 的数组）。
* **`T_MENU_TOPBAR_ITEM` 字段语义**（顶栏导航项，最多三级）：

  | 列 | 含义 | 约束 |
  |---|---|---|
  | `topbar_id` | 属于哪个顶栏 | 必填 |
  | `parent_id` | 上级导航项；一级为空 | 自关联，级联删除 |
  | `level` | 层级 1~3 | 由 `_create_items` 按嵌套深度写入 |
  | `title` | 显示文字 | 必填，≤32 |
  | `path` | 路由地址，**可带查询串**（`/system/menu?view=topbar`） | 叶子必填；纯分组可空 |
  | `icon` | Element Plus 图标名 | 可空 |
  | `sort` | 同级排序，从 0 递增 | 由数组顺序写入，`build_item_tree` 按它排序 |

  **表里没有 visible/enabled 列**——「显示状态」只有一个判定依据：
  有 `path` → 可点击；无 `path` 但有子项 → 纯分组（悬停展开）；两者都没有 → 死节点，
  前端 `AppTopbar.renderable()` 直接不渲染。要真正的显隐开关得加列 + 迁移，目前不做。
* **系统顶栏的导航项以 seed 为准，不要直改库**：`sync()` 每次都会删掉系统顶栏的旧导航项再按
  `SYSTEM_TOPBARS` 重建（系统顶栏是代码资产）。直接改 `T_MENU_TOPBAR_ITEM` 只在下次 `seed_menus`
  之前有效，而且容易改出「无 path 无子项」的死链。要调整结构，改 `seed_data.py` 再跑 seed。
* **一级项可以只有 path（叶子），也可以同时有 path 和 children**：
  只有 path → 可点击的叶子（当前「菜单管理导航」就是这种：仅「侧边栏管理 / 顶栏管理」两项，
  「自定义 / 系统」交给页面内的页签）；
  同时有 children → 点击进默认页 + 悬停展开二级，此时一级的 path 应与它第一个子项一致。
  结构调整只改 `SYSTEM_TOPBARS` 的嵌套关系，seed 会自动推平写成 `level/parent/sort`。
* **顶栏至少要有一个导航项，否则整条不渲染**：前端 `AppTopbar` 的根节点是
  `v-if="topbar && topbar.items.length"`。顶栏存在但导航项为空时，DOM 里**根本没有**
  `.app-topbar` 节点——排查时别去查 display/position/z-index/overflow，先看 `items` 是否为空。
  为此 `seed_data._assert_config()` 会在 `sync()` 开头校验「系统顶栏的 items 不能为空」
  （抛 `ImproperlyConfigured`，事务回滚，一个字都不改）。
* **系统菜单的顶栏绑定只能写在种子里**：系统菜单在界面上只读，`PUT /api/menus/items/{id}/`
  一律 403，所以「菜单管理 → 菜单管理导航」这种绑定由 `seed_data.SYSTEM_MENUS` 的
  `"topbar": "<顶栏 code>"` 声明，`sync()` 每次都会用 `_apply_config_bindings` 收敛到库里
  （每个菜单只显示自己绑的那一组，不做继承；节点不允许写 topbar）。
* **顶栏与侧边栏是两件独立的事**：分组节点可以完全不配顶栏，于是同一分组下有的页面有顶栏、
  有的没有（「菜单管理」有、「用户管理 / 企业信息管理」没有）。
  没配就是**不显示顶栏**，前端 `AppTopbar` 整条不渲染——表现完全由配置决定。
* **顶栏项可以指向同一路由的多个视图状态**：菜单管理只有一个路由 `/system/menu`，
  用两个查询参数定位页面状态——`view`（侧边栏管理 / 顶栏管理）与 `type`（自定义 / 系统）：

  | 顶栏二级项 | URL |
  |---|---|
  | 侧边栏管理 · 自定义 | `/system/menu` |
  | 侧边栏管理 · 系统 | `/system/menu?type=system` |
  | 顶栏管理 · 自定义 | `/system/menu?view=topbar` |
  | 顶栏管理 · 系统 | `/system/menu?view=topbar&type=system` |

  因此顶栏项的选中态与跳转都按「路径 + 查询串」比较（前端 `AppTopbar.targetKey()` 与
  `useMenuNav.navigateToPath()` 用 `fullPath`），否则多个项会同时高亮、点击也切不过去。
  种子里的「菜单管理导航」就是这种结构：一级是分组（点击只展开下拉），二级才是页面状态。

内置系统菜单（`seed_data.py`，`--force` 可重置展示属性）：

```
工作台 /dashboard                    ← 未配顶栏（不显示）
系统管理（分组，本身不绑顶栏）
 ├─ 菜单管理 /system/menu            ← 绑定系统顶栏「菜单管理导航」（sys-menu-nav）
 ├─ 用户管理 /system/user            ← 未配顶栏（不显示）
 └─ 企业信息管理 /system/enterprise  ← 未配顶栏（不显示）
个人中心 /profile                    ← 未配顶栏（不显示）
```

> 「顶栏管理」不再是独立菜单/路由：它已经是「菜单管理」页里的第二个页签。
> 种子里删掉的内置菜单 / 内置顶栏会在下次 `seed_menus` 时被 `_prune_system_menus` /
> `_prune_system_topbars` 一并清理，老环境不会留下点进去 404 的死链或孤儿顶栏。

演示自定义菜单：示例中心（绑定「示例导航」，含三级「多级示例 → 三级页面」）、报表中心（绑定「报表导航」）、外部文档（iframe）。

## 5. 权限与角色

> **权限（permission）与角色（role）是两件事**：
> * **权限**存在 `User.role` 枚举里（超级管理员 / 管理员 / 普通用户），决定「能不能进系统管理」，
>   所有鉴权（`can_manage`、菜单角色门控、路由 `meta.roles`）只看它；
> * **角色**存在 `T_ACCOUNT_ROLE`（`kind='role'`），由「角色管理」页自由新增，通过 `User.custom_role`
>   绑定，可空，**不参与鉴权**；但角色可以携带一份「可见菜单项」清单（`T_ROLE_MENU`），
>   只影响普通用户看到的侧边栏（见下面「侧边栏可见范围」）；
> * 两者**共用同一张表**（`kind='permission'` 的三条内置权限项 + `kind='role'` 的自定义角色），
>   所以权限下拉与角色下拉是同一个数据源，不会出现两套口径。

| 能力 | 超级管理员 | 管理员 | 普通用户 |
|---|---|---|---|
| 登录 / 个人中心 | ✅ | ✅ | ✅ |
| 查看菜单树、顶栏（含系统菜单） | ✅ | ✅ | ✅ |
| 新建/编辑/删除自定义菜单、顶栏 | ✅ | ✅ | ❌ 403 |
| 修改/删除系统菜单 | ❌ 403 | ❌ 403 | ❌ 403 |
| 用户列表 | ✅ | ✅ | ❌ 403 |
| 新建用户（原注册） | ✅ | ✅ | ❌ 403 |
| 查看企业信息 | ✅ 全部 | 仅自己绑定的 | ❌ 403（「系统管理」整块不下发、路由 403） |
| 编辑企业资料 | ✅ 任意 | 仅自己绑定的 | ❌ 403 |
| 新建 / 删除企业、切换绑定 | ✅ | ❌ 403 | ❌ 403 |
| 调整**权限**（admin/user）/ 启停本企业账号 / 重置密码 | ✅ 全部用户 | ✅ 本企业非超管 | ❌ 403 |
| 调整**角色**（自定义岗位） | ✅ | ✅ | ❌ 403 |
| 角色管理（增删改自定义角色） | ✅ | ✅ | ❌ 403 |

### 建号的权限与企业归属

`POST /api/auth/users/` 的入参有 `role` 与 `enterpriseId`，两者都由服务端的操作人身份兜底，
不信任前端：

| 字段 | 超级管理员建号 | 管理员建号 |
|---|---|---|
| `role` | 可选 `admin` / `user` | 可选 `admin` / `user` |
| `enterpriseId` | **必填**，且必须是库里已存在的企业编号（否则 400） | **忽略前端传值**，强制取操作人自己的 `enterprise_id` |

* `role` 只接受 `admin` / `user`，传 `superuser` 一律 400——超级用户只能由 `seed_menus --with-admin`
  或 django-admin 产生，避免管理员通过建号接口提权；
* 管理员自己还没绑企业时建号直接 400（`当前管理员未绑定企业，无法新增用户`），
  而不是悄悄建出一个企业为空的账号；
* 管理员即便手工构造请求把 `enterpriseId` 改成别家，落库仍是自己的企业——
  前端那个字段是只读的，后端再兜一层。

新建账号默认权限为「普通用户」、默认不带角色，**没有公开注册接口**，
匿名用户连建号接口都调不到（401），普通用户调用会拿到 403；
另外保护：不能改自己的权限、不能禁用自己、不能把最后一个启用的超级管理员降级或禁用。
建号时可传 `roleId` 绑定自定义角色（只接受 `kind='role'`，传权限项 id 会 400）。

### 侧边栏可见范围（角色 × 菜单项）

| 角色 `MENU_SCOPE` | 用户绑定该角色时 | 说明 |
|---|---|---|
| `all`（默认） | 不限制 | 普通用户看到全部菜单；老数据/未配置角色都是这一档 |
| `custom` | 只显示 `T_ROLE_MENU` 里绑定的菜单项（+其祖先分组） | 允许 0 条：表示「一个都不给看」，前端落 `/no-menu` 提示页 |

规则：

* **只对普通用户生效**。超级管理员与管理员（`can_manage`）永远不受约束，始终拿到完整侧边栏；
* **优先级：角色显式授权 > 默认策略**。`selectors.ROLE_GATED_PREFIXES`（`/system` 只给管理员）
  与菜单上的 `visible=False` 都是「没特别配置时谁能看」的默认策略；而「角色管理 → 可见菜单项」
  是管理员的有意配置，比默认策略更具体，所以**被角色勾选的菜单（含它的祖先分组）会跳过这两条默认策略**。
  例如「财务主管」勾了 `企业基本信息`（`/system/enterprise`），该角色的普通用户就能看到并进入；
  没被勾的 `/system` 页面仍然进不来，「系统管理默认仅管理员可见」不被破坏。
  （前端路由守卫同规则：`meta.roles` 不匹配，但路径出现在已下发菜单树里 → 放行。）
* 普通用户没有绑定角色（`custom_role_id` 为空）→ 不限制；
* **工作台 / 个人中心对所有登录用户固定可见**（`role_menu.ALWAYS_VISIBLE_PATHS`）：
  不受 `menuScope`、`visible`、`/system` 门控影响，保存角色时后端会强制把它们写进绑定表
  （界面把它们置灰、不能取消）。这样角色把可见范围收到极窄时，用户仍有落点，不会掉到空白页；
* 绑定表只存**可跳转的叶子菜单**（有 path、无子项），分组节点靠「祖先补全」算出，不单独入库；
* 绑定表两侧外键 `ON DELETE CASCADE`：删角色 / 删菜单时绑定自动清理，不会留孤儿；
* **为什么另设 `MENU_SCOPE` 而不是「0 条绑定就当不限制」**：绑定是级联删除的，
  若按条数推断，管理员删几个菜单就会把权限悄悄放开（fail-open）。所以「是否限制」由角色开关决定，
  绑定表只回答「限制成哪几条」。
* 过滤时机：`apps/menus/selectors.py::build_tree` 在组装侧边栏时算一次允许集合
  （`role_menu.scope_for` + `role_menu.expand_with_ancestors`），`walk` 里只做集合判断，不逐节点查库；
  管理端菜单树（`admin_view=True`）不参与过滤。

## 6. 接口清单

统一响应：`{"code":200,"msg":"success","data":{...}}`，HTTP 状态码恒为 200。

| 方法 | 路径 | 鉴权 | 说明 |
|---|---|---|---|
| GET | `/api/auth/enterprises/` | 否 | 登录页企业检索（`?keyword=`，只回 `code/name`，每 IP 每分钟 60 次） |
| GET | `/api/auth/captcha/` | 否 | 图形验证码（base64 data URL + captchaId） |
| ~~POST~~ | ~~`/api/auth/register/`~~ | — | **已下线（404）**：不再提供公开注册 |
| POST | `/api/auth/login/` | 否 | 登录（`enterprise` + `username` + `password`，账号企业内唯一），Set-Cookie 下发 refresh_token |
| POST | `/api/auth/refresh/` | Cookie | 轮换 refresh，返回新 access |
| POST | `/api/auth/logout/` | Cookie | 销毁 Redis 会话 + 清 Cookie |
| GET/PUT | `/api/auth/profile/` | Bearer | 当前用户资料 |
| PUT | `/api/auth/password/` | Bearer | 修改密码（成功后会话失效） |
| GET | `/api/auth/users/` | Bearer | 用户列表（分页/关键字/权限），返回 `permission/roleId/roleName` |
| POST | `/api/auth/users/` | Bearer(管理) | **新建用户**（原注册入口）；`role` 限 admin/user，可带 `roleId` |
| PUT | `/api/auth/users/{id}/role/` | Bearer(超管) | 调整**权限**（历史路径，语义一直是权限） |
| PUT | `/api/auth/users/{id}/custom-role/` | Bearer(管理) | 调整**角色**（`roleId` 传空表示清空） |
| GET/POST | `/api/roles/` | Bearer(管理) | 角色列表（`?kind=role|permission`，含 `menuScope/menuIds/menuCount` 与 `menuOptions` 候选，候选带 `alwaysVisible` 标记）/ 新增自定义角色（可带 `menuScope` + `menuIds`） |
| PUT/DELETE | `/api/roles/{id}/` | Bearer(管理) | 改/删自定义角色；可带 `menuScope` + `menuIds`（整体替换绑定）；内置权限项 403/400 拒绝 |
| PUT | `/api/auth/users/{id}/status/` | Bearer(超管) | 启用/禁用 |
| PUT | `/api/auth/users/{id}/password/` | Bearer(超管) | 重置密码 |
| GET | `/api/enterprises/` | Bearer | 企业列表 + 当前绑定 + canEdit |
| POST | `/api/enterprises/` | Bearer(超管) | 新建企业 |
| GET | `/api/enterprises/{id}/` | Bearer | 企业详情 |
| PUT | `/api/enterprises/{id}/` | Bearer(管理) | 编辑企业；管理员仅限自己绑定的且忽略 `code` |
| DELETE | `/api/enterprises/{id}/` | Bearer(超管) | 删除企业（有用户绑定时拒绝） |
| PUT | `/api/enterprises/bind/` | Bearer(超管) | 把当前登录用户绑定到指定企业 |
| GET | `/api/menus/bootstrap/` | Bearer | 用户 + 侧边栏树 + 顶栏 + 默认路径 + `roleScope`（是否受限 / 被挡路径） |
| GET | `/api/menus/tree/` | Bearer | 管理端完整树（含停用/隐藏） |
| POST | `/api/menus/items/` | Bearer(管理) | 新增自定义菜单 |
| PUT/DELETE | `/api/menus/items/{id}/` | Bearer(管理) | 修改/级联删除 |
| GET/POST | `/api/menus/topbars/` | Bearer | 顶栏列表/新增 |
| PUT/DELETE | `/api/menus/topbars/{id}/` | Bearer(管理) | 修改/删除 |
| PUT | `/api/menus/topbars/{id}/items/` | Bearer(管理) | 整组替换导航项 |
| GET/POST | `/api/departments/` | Bearer(管理) | 部门列表（`?keyword=&state=`）/ 新增（主键取号，编号与名称唯一） |
| GET/PUT/DELETE | `/api/departments/{id}/` | Bearer(管理) | 部门详情 / 修改 / 删除 |
| GET/POST | `/api/employees/` | Bearer(管理) | 员工列表（`?keyword=&state=&depaId=&page=&pageSize=`，分页）/ 新增（主键取号，编号唯一） |
| GET | `/api/employees/options/` | Bearer(管理) | 员工表单下拉：部门 / 状态 / 人员类型 |
| GET/PUT/DELETE | `/api/employees/{id}/` | Bearer(管理) | 员工详情 / 修改 / 删除 |
| GET | `/api/system/menu-usage/` | Bearer | 首页「常用菜单」：当前用户近 N 天的菜单使用频率（按操作日志聚合） |
| GET | `/api/system/health/` | 否 | 探活（DB + 缓存） |
| GET | `/api/ai/meta/` | Bearer | AI 助手就绪状态 + 数据库口径 + 示例问题 |
| GET/POST | `/api/ai/conversations/` | Bearer | 历史会话列表 / 新建会话 |
| GET/DELETE | `/api/ai/conversations/{id}/` | Bearer | 会话详情（全部消息）/ 删除会话 |
| POST | `/api/ai/chat/` | Bearer | 提交问题 `{question, conversationId?}`，返回 `taskId` + `conversationId` + `context`（企业/角色/权限快照；未绑企业直接 400） |
| GET | `/api/ai/chat/{taskId}/` | Bearer | 查询任务：`running` / `done` + 回答文本（done 时落库） |
| POST | `/api/ai/chat/{taskId}/cancel/` | Bearer | 取消任务 |

> AI 助手只做**只读查询**（SELECT / 元数据），结果不截断、回答里不回显 SQL 语句；
> 每次提问都携带企业 / 角色 / 权限上下文，并强制按当前企业隔离（见 `docs/ai-assistant.md` §1.1）；
> 每次提问都携带企业 / 角色 / 权限上下文，并强制按当前企业隔离（见 `docs/ai-assistant.md` §1.1）；
> 会话按「一个会话 = 一个网关工作区」隔离上下文。详见 `docs/ai-assistant.md`。
> 网关准备（启用业务端点 + 建用户 + 建工作区）在 DSH 网关里手工完成，把 apiKey / workspaceId 写进 `.env`。

**错误码约定**：`401` 只表示「令牌缺失/无效/过期」与「刷新失败」，
账号密码错误用 `400`——否则前端拦截器会把「密码输错」当成令牌过期去刷新。

## 7. 验证

```bash
# 配置检查
python manage.py check

# 接口冒烟（37 项）：注册 / 验证码 / 登录失败路径 / 双令牌轮换 / 系统菜单只读 / 三级约束 / 登出
python scripts/smoke_test.py
```

本次交付实测：`通过 75 项，失败 0 项`（SQL Server 2022 / 进程内缓存）。
前端 `scripts/e2e_proxy_check.py`：`通过 12 项，失败 0 项`（经 Vite 代理的真实 HTTP 链路）。
