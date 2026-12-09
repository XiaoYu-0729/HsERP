# CLAUDE.md — DjangoERPFrame 后端项目记忆

> AI 辅助开发快速上手文档。配套前端 `D:\MyNode\Vue3ERPFrame`（Vue3/Vite），前后端分离。
> 机制级深度讲解见 `README.md`（JWT 双令牌流程图、菜单设计、验证码双格式等）。本文档偏「速查 + 约定 + 债务清单」。
> 最后更新：2026-10-28（源码约 40 个文件）

## 1. 一句话定位

**ERP 后台管理框架的纯 API 后端**（Django 5 + 自研 JWT 双令牌，**无 DRF**）。当前落地业务域 = 账号认证 + 三级菜单 + 顶栏导航 + 用户角色管理；"ERP" 体现在目标数据库（SQL Server）、表命名 `T_` 前缀和框架定位，**产品/库存/订单等业务实体尚不存在**（留待扩展的骨架）。

## 2. 技术栈与版本

### requirements.txt（范围约束）→ 实装版本（.venv 实测）

| 包 | 声明 | 实装 | 用途 |
|---|---|---|---|
| Python | 注释写 3.11+ | **3.13.5**（Anaconda 创建 venv） | |
| Django | >=5.0,<6.0 | **5.2.18** | 框架 |
| PyJWT | >=2.8 | 2.15.1 | 自研双令牌 |
| python-dotenv | >=1.0 | 1.2.4 | .env 加载 |
| mssql-django | >=1.4 | 2.0.0 | Django 的 SQL Server 后端 |
| pyodbc | >=5.0 | 5.3.0 | ODBC 连接（需系统安装 ODBC Driver 17/18） |
| redis | >=5.0 | 8.1.0 | 令牌会话 + 验证码共享存储 |
| Pillow | >=10.0 | 13.0.0 | 图形验证码（缺失降级 SVG） |

### 关键选型结论

- **无 DRF**：无 serializers/ViewSets，视图全基于 `django.views.View` 自研基类 `ApiView`（`apps/common/api.py`）
- **认证 = 自研 JWT 双令牌**（非 simplejwt/session）：access 在响应体（Bearer 头，5min），refresh 在 HttpOnly Cookie（`erp_refresh_token`，Path=`/api/auth`，1d/remember 7d）；会话状态存 Django cache
- **数据库**：**只支持 SQL Server**（`DB_ENGINE=mssql` 为唯一合法值），已移除其它数据库后端分支
- 无 Celery、无消息队列、无 django-filter（分页手写切片）

## 3. 目录结构与模块职责

```
├─ manage.py                 # 默认 DJANGO_SETTINGS_MODULE=config.settings.dev
├─ requirements.txt / .env / .env.example
├─ config/
│  ├─ settings/base.py       # 全部配置，env 驱动（250 行）
│  ├─ settings/dev.py        # DEBUG=True, ALLOWED_HOSTS=["*"], CORS 宽松
│  ├─ settings/prod.py       # DEBUG=False, 强制 HTTPS Cookie/Redis/png 验证码, HSTS
│  ├─ urls.py                # / /admin/ /api/auth/ /api/menus/ /api/system/
│  └─ wsgi.py / asgi.py      # 默认 settings.prod（部署入口）
├─ apps/
│  ├─ common/                # 横切组件（无数据表）
│  │  ├─ api.py              # ★ ApiView 基类：JSON 解析/鉴权/角色校验/异常兜底 + body() 助手
│  │  ├─ responses.py        # ok()/fail() 统一 {code,msg,data} 信封
│  │  ├─ exceptions.py       # ServerException + BadRequest/Unauthorized/Forbidden/NotFound/TooManyRequests
│  │  ├─ middleware.py       # JwtAuthenticationMiddleware（Bearer→request.user）+ ApiAccessLogMiddleware（慢接口>800ms 告警）
│  │  ├─ cors.py             # 自研最小 CORS（默认走 Vite 代理同源，不启用）
│  │  └─ models.py           # BaseModel：32 位 hex UUID 主键 + created_at/updated_at
│  ├─ accounts/              # 账号与认证
│  │  ├─ models.py           # User(AbstractUser)：三级角色，db_table=T_ACCOUNT_USER
│  │  ├─ tokens.py           # ★ JWT 双令牌：签发/轮换/jti 重放检测/60s 宽限/Cookie 管理（221 行）
│  │  ├─ captcha.py          # Pillow PNG / 降级 SVG，答案存 cache，一次性校验
│  │  ├─ services.py         # 注册/登录/改密/校验/登录失败节流（cache 计数）
│  │  ├─ views_auth.py       # Captcha/Register/Login/Refresh/Logout/Profile/ChangePassword
│  │  ├─ views_user.py       # UserList/UserRole/UserStatus/UserResetPassword
│  │  ├─ urls.py / admin.py / migrations/0001_initial.py
│  ├─ menus/                 # 菜单与顶栏（核心特色域）
│  │  ├─ models.py           # Menu(≤3 级树)/TopBar/TopBarItem，T_MENU_* 表
│  │  ├─ selectors.py        # 读：菜单树组装、顶栏"就近继承"、bootstrap 聚合
│  │  ├─ services.py         # 写：增删改全部校验（系统只读/层级/路径唯一/防成环/级联删）
│  │  ├─ views.py            # Bootstrap/MenuTree/MenuCollection/MenuDetail/TopBar*
│  │  ├─ seed_data.py        # 内置系统菜单 + 演示数据常量，幂等 sync()
│  │  └─ management/commands/seed_menus.py   # 唯一自定义管理命令
│  ├─ report/                # 报表设计：入口短票 + /jmreport 反代 + /api/biz 业务通道
│  │  ├─ tickets.py          # 短票/Cookie 签名（django.core.signing，不落库）
│  │  ├─ proxy.py            # /jmreport/** → Spring Boot :8080（流式、Location 改写、SAMEORIGIN）
│  │  ├─ biz_proxy.py        # /api/biz/** 通用业务通道（JWT + 身份透传）
│  │  └─ views.py            # /api/report/entry/、/jmreport/erp-entry、erp-logout
│  └─ system/                # StatsView（工作台统计）+ HealthView（探活）
└─ scripts/smoke_test.py     # 37 项接口冒烟测试（django.test.Client）
```

### 分层约定（写代码前必读）

**View 取参拼响应 → `services.py` 写/业务规则 → `selectors.py` 读/组装（仅 menus）→ `models.to_payload()` 序列化**。common 提供 `ok/fail/ApiView/body/异常类`。无 signals、无 Celery；事务用 `@transaction.atomic`。

## 4. 核心业务逻辑与数据流

### 数据模型

- **BaseModel**（抽象）：`id = CharField(32) uuid4().hex` 主键（不暴露连续 ID、分库无冲突）+ created_at/updated_at；企业表是外部表，不继承它
- **User**（`T_ACCOUNT_USER`）：AbstractUser + `nickname/enterprise_id(索引)/phone/role/last_login_ip`；角色常量 `ROLE_SUPER="superuser" / ROLE_ADMIN="admin" / ROLE_USER="user"`；输出统一 `to_payload()`（**JSON 驼峰**）
  - **企业名称**：`to_payload()` 同时下发 `enterpriseId` 与 `enterpriseName`（按编号回查，
    `apps/enterprises/names.py` 缓存 60s，企业 CRUD 时主动失效）。前端侧边栏顶部副标题直接用
    `user.enterpriseName`：超管切企业后 `bind` 返回新 user 自动刷新，管理员/普通用户恒为所属企业。
  - **账号格式**（`services.validate_username`，前端副本在 `src/utils/username.ts`）：
    长度 4-20；字符集 `字母/数字/下划线(_)/点(.)/连字符(-)`；**不要求包含字母**（纯数字工号、
    纯符号账号都合法）；首尾不能是 `.` 或 `-`；空值由 `normalize_str` 拦成「账号不能为空」；
    唯一性是**企业内唯一**：联合唯一键 `(username, enterprise_id)`（库上 `UQ_USER_ENTERPRISE_USERNAME`），
    同企业内**大小写敏感**（`assert_username_available(username, target, enterprise_id, role)`，建号/员工绑定共用；
    列排序规则 `Chinese_PRC_CS_AS`，`AA` / `aa` 是两个账号）；不同企业可同名；
    超管账号名全局独占（任何企业不能再同名）。登录必须带企业，无「全库唯一就放行」兜底。认证必须带企业维度（`apps/accounts/backends.py::EnterpriseModelBackend`），
    登录接口 `enterprise` 参数支持企业编号或名称，未传且同名多条时返回 400 要求先选企业。
    员工号作为账号绑定时只受列宽（`USERNAME_COLUMN_MAX=150`）约束，不套 4-20 规则。
    回归用例：`scripts/check_username_rules.py`（29 项，含纯数字/纯符号/混合/非法字符/长度/重名/登录/查询）。
- **Menu**（`T_MENU_ITEM`）：自关联树 ≤3 级（`MAX_MENU_LEVEL=3`）；`menu_type=system|custom`（system 写操作一律 403）；`path` **企业内唯一**（`(path, enterprise_id)`，库上过滤唯一索引 `UQ_MENU_ENT_PATH`，空路径不参与）；`topbar_enabled + topbar` FK → 「顶栏就近继承」
- **TopBar**（`T_MENU_TOPBAR`）/ **TopBarItem**（`T_MENU_TOPBAR_ITEM`，≤20 项）
- **顶栏项的级企业归属**：系统组（`is_system=True`，`enterprise_id=''`）是**全平台共用**的，
  各企业在同一个组里追加自己的自定义项，靠 `TopBarItem.enterprise_id` 区分（系统内置项恒为 `''`）。
  展示条件 = `is_system = 1 OR enterprise_id = 当前企业`（`TopBar.visible_items`）。
  **写入必须只覆盖本企业那一份**：`_replace_items` 只删「本企业可见的自定义项」（`_owned_items`），
  早期写成 `filter(is_system=False).delete()` 会把别家企业的项一起删掉（「A 企业加一项，B 企业的项全没了」）。
  请求里混进别家的项 id 按「记录已不存在」fail-closed。
- **角色绑定**：`T_ROLE_MENU`（可见侧边栏叶子）+ `T_ROLE_TOPBAR_ITEM`（可见顶栏项）+ `T_ROLE_ACTION_SCOPE`（增删改细分）。
  `T_ROLE_TOPBAR_ITEM.ITEM_PATH` 存**完整路径含查询串**（`/files?scope=admin`）——同一页面的多个顶栏项才能分别授权；
  老记录（只存 `/files`）读取时按同 base 展开成组内全部项（`role_menu._expand_stored_paths`），升级后看到的顶栏不变。
  `role_menu.TOPBAR_SCOPE_EXEMPT` 里的项（文件管理 → 个人文件）**恒定可见、不参与配置**：候选里 `locked=true`（默认勾选、置灰不可取消）
  且 `exempt=true`（保存静默丢弃、过滤永远保留）；同组其余项各自独立勾选（按完整路径，不按页面路径）；
  「该组已配置但一项都不允许」写哨兵 `TOPBAR_SCOPE_NONE = "*"`（0 条记录会被读成「不限制」）。
  回归用例：`manage.py check_role_topbar_scope`（14 项）。

### 认证数据流（`apps/accounts/tokens.py`，改动前必读）

```
登录: 验证码(cache 一次性) → 失败节流(同账号+IP, 5 次/10min) → issue_session
      cache: auth:sess:{sid} = {user_id, role, jti, prev_jti, prev_at, remember, expires_at=login+7d}
      → 响应体 accessToken(5min) + Set-Cookie refresh(1d|remember 7d)
刷新(轮换): 读 Cookie → 查会话
      ├─ 会话无/绝对过期 → 401 + 清 Cookie
      ├─ jti 不匹配且非「prev_jti 且 60s 内」→ 判盗，销毁整会话
      └─ 轮换旧 refresh 立即作废，重签一对；会话 expires_at 不变（绝对过期恒=登录+7d）
      REUSE_GRACE_SECONDS = 60（多标签页并发刷新宽限）
登出: 容忍令牌过期，解析 sid 即删会话
改密: 成功后 revoke_session 强制全端重登
```

### 菜单数据流

- **读**（`selectors.build_tree`）：全量取 Menu → 内存按 parent_id 递归建树（sort, created_at 排序）→ **顶栏就近继承**（子未配继承父 topbarId）→ 计算 `defaultPath`（纯分组节点落到第一个子菜单路径）→ `collect_topbars` 只推被引用顶栏。`bootstrap(user)` 一次聚合：user + menus + topbars + defaultPath + permissions
- **写**（`services.py`，全 `@transaction.atomic`）规则：① system 菜单禁写 ② ≤3 级、自定义只能挂自定义下、防成环 ③ topbarEnabled 必绑存在的 TopBar ④ path 企业内唯一（不同企业可同路径；不得占用系统菜单路径）、外链须 `http(s)://`、路由须 `/` 开头 ⑤ 叶子须有 path、改父级递归重算 level ⑥ 删除级联收集 `_descendant_ids`；顶栏删除前查被引用；`replace_topbar_items` 按企业范围整组替换（系统组只重建本企业那一份）
- **种子**：`python manage.py seed_menus [--force] [--with-admin]`，按 path/code `get_or_create` 幂等

## 5. API 接口清单（与数据模型对应）

**全局约定**：HTTP 状态恒 200，业务码在 body `{"code":200,"msg":"success","data":{...}}`；JSON 输出**驼峰**；前缀仅 `/api/`（**无版本号**）；分页手写 `page`/`pageSize`（size≤100）；所有 API `csrf_exempt`（Bearer 免疫 CSRF，refresh 走 SameSite=Lax）。

**鉴权机制**：`JwtAuthenticationMiddleware` 只解析 Bearer→`request.user`，拦断在 `ApiView.dispatch`（`login_required` + `required_roles`）；细粒度角色校验在视图内手写。

### accounts（`/api/auth/`，11 条）

| 方法 | 路径 | 视图 | 模型 | 鉴权 | 用途 |
|---|---|---|---|---|---|
| GET | `captcha/` | CaptchaView | cache | 公开 | 验证码（`AUTH_CAPTCHA_ENABLED=0` 可关） |
| POST | `register/` | RegisterView | User | 公开 | 注册（一律 role=user） |
| POST | `login/` | LoginView | User+cache | 公开+验证码 | 登录发双令牌；失败节流 5 次/10min→429 |
| POST | `refresh/` | RefreshView | cache+User | Cookie | 轮换双令牌 |
| POST | `logout/` | LogoutView | cache | Cookie | 销毁会话 |
| GET/PUT | `profile/` | ProfileView | User | Bearer | 资料查看/更新 |
| PUT | `password/` | ChangePasswordView | User | Bearer | 自助改密（后销毁会话） |
| GET | `users/` | UserListView | User | Bearer+can_manage | 列表（keyword/role/page/pageSize） |
| PUT | `users/{id}/role/` | UserRoleView | User | Bearer+superuser | 调角色（禁改自己；保留≥1 启用超管） |
| PUT | `users/{id}/status/` | UserStatusView | User | Bearer+superuser | 启/禁用（同上） |
| PUT | `users/{id}/password/` | UserResetPasswordView | User | Bearer+superuser | 重置他人密码 |

### menus（`/api/menus/`，7 条）

| 方法 | 路径 | 视图 | 模型 | 鉴权 | 用途 |
|---|---|---|---|---|---|
| GET | `bootstrap/` | BootstrapView | User,Menu,TopBar* | Bearer | 登录首屏聚合 |
| GET | `tree/` | MenuTreeView | Menu,TopBar | Bearer | 管理端完整树+mini 树+计数 |
| POST | `items/` | MenuCollectionView | Menu | Bearer+can_manage | 新建自定义菜单 |
| GET/PUT/DELETE | `items/{id}/` | MenuDetailView | Menu | GET:Bearer；写:+can_manage | 详情/修改/级联删（返回 `{deleted:n}`） |
| GET/POST | `topbars/` | TopBarCollectionView | TopBar(+items) | GET:Bearer；POST:+can_manage | 列表/新建 |
| GET/PUT/DELETE | `topbars/{id}/` | TopBarDetailView | TopBar | 同上 | 详情/修改/删除（被引用时 400） |
| PUT | `topbars/{id}/items/` | TopBarItemsView | TopBarItem | Bearer+can_manage | 整组替换导航项（≤20 条） |

### system（`/api/system/`，4 条）

| 方法 | 路径 | 视图 | 鉴权 | 用途 |
|---|---|---|---|---|
| GET | `menu-usage/` | MenuUsageView | Bearer | 首页「常用菜单」：当前用户近 N 天（`days`，默认 90）的菜单使用频率，按操作日志聚合（`limit` 默认 20，60s 缓存） |
| GET | `health/` | HealthView | 公开 | DB+cache 探活（失败 503）；返回 `vendor` |
| GET | `logs/login/` | LoginLogListView | Bearer+管理员 | 登录日志（keyword/userId/startTime/endTime/status/**role**/page/pageSize） |
| GET | `logs/operation/` | OperationLogListView | Bearer+管理员 | 操作日志（keyword/module/action/result/startTime/endTime/**order**/page/pageSize） |

### report（`/api/report/` + `/jmreport/` + `/api/biz/`，详见 `docs/report-design.md`）

| 方法 | 路径 | 视图 | 鉴权 | 用途 |
|---|---|---|---|---|
| GET | `/api/report/entry/` | ReportEntryView | Bearer + 菜单可见性（`/report/design`） | 返回 iframe 地址（带 60s 签名短票）+ 业务后端存活状态 |
| GET | `/jmreport/erp-entry?ticket=` | erp_entry | 短票 | 验票 → 种 `erp_reports_ctx`（HttpOnly，path=/jmreport）→ 302 到 `/jmreport/list` |
| GET | `/jmreport/erp-logout` | erp_logout | — | 清报表通行证 |
| ANY | `/jmreport/**` | proxy_view | 报表 Cookie | 反代到 Spring Boot :8080（积木报表）；补 `X-ERP-Service-Token` + 身份头（含 `X-ERP-Can-Manage`）；`@xframe_options_sameorigin` |
| POST | `/jmreport/ai/**` | proxy_view（前置闸门） | 报表 Cookie | **AI 预算校验**：估算 → 查 `T_AI_BALANCE` → 不足直接 402（带 `/ai/recharge`），不转发（`apps/report/ai_budget.py`） |
| ANY | `/api/biz/**` | BizProxyView | Bearer | 通用业务通道：转给 Spring 的 `/api/biz/**`（后续业务服务直接加在 Spring 侧） |

### ai（`/api/ai/`，6 条，详见 `docs/ai-assistant.md`）

| 方法 | 路径 | 视图 | 鉴权 | 用途 |
|---|---|---|---|---|
| GET | `meta/` | AiMetaView | Bearer（`AI_CHAT_ROLES` 可收紧） | 页面就绪状态（网关可达/业务端点已启用/凭证齐全）+ 数据库口径 + 示例问题 |
| GET/POST | `conversations/` | AiConversationListView | 同上 | 历史会话列表（`message_count>0`，按最近消息倒序）/ 新建会话 |
| GET/DELETE | `conversations/{id}/` | AiConversationDetailView | 同上 | 会话详情（标题 + 全部消息）/ 删除（连带消息 + 释放网关工作区） |
| POST | `chat/` | AiChatView | 同上 | 提交问题 `{question, conversationId?}`：**校验企业非空** → 建身份快照 → 绑工作区 → 拼只读/隔离红线 → 转发网关，**立即返回 `taskId` + `conversationId` + `identity`** |
| GET | `chat/{taskId}/` | AiTaskView | 同上 | 轮询任务（`running`/`done` + `answer`），done 时把回答落库（`task_id` 幂等）；前端带 `X-Quiet` 不记账 |
| POST | `chat/{taskId}/cancel/` | AiCancelView | 同上 | 取消任务 |

- **调用链**：浏览器 → `apps/ai` → dsh-api-gateway（`/api/dsh/*`，固定
  `http://127.0.0.1:9000`）→ DeepSeek Harness（已装 sqlserver/oracle MCP 只读工具）。**不实现、不修改 Harness**。
- **身份快照**：`apps/ai/identity.py::build_prompt_identity(user)` 生成 `{schemaVersion, enterprise, user, permissions, dataScope}`，
  **不随提示词发送**（提示词只取企业 / `dataScope` 拼【数据范围】段），完整快照原文存档到 `T_AI_MESSAGE.CONTEXT_JSON`（迁移 `0003`）；
  新增字段只追加键，提示词声明「未知字段可忽略」。**企业是强制条件**：`enterprise_id` 为空直接 400，
  `dataScope.enterpriseId` 与提示词 `【企业数据隔离 · 强制】` 段写死同一个值。
- **会话模型**：`T_AI_CONVERSATION` / `T_AI_MESSAGE`（迁移 `ai/0001`、`0002`）。网关只有
  「一个 (用户 × 工作区) = 一条会话」且 `DELETE /memory` 只丢引用（历史仍在 DSH）→
  **一个会话 = 一个网关工作区**（`apps/ai/isolation.py::bind()`，目录 `<AI_GATEWAY_WORKSPACE_ROOT>/<会话ID前12位>`，
  `safe_join` 越界校验）；建不出工作区回落 `AI_GATEWAY_WORKSPACE_ID`（会话间会串上下文，日志 warning），
  或开 `AI_STRICT_WORKSPACE_ISOLATION=1` 直接 503 拒绝（不共用）。
  「一用户一工作区」试过并**已回退**：该用户的多个会话会共用一条 session，实测串味。
- **提示词不注入会话标识**：早先的「本次对话的会话标识」段与 `session_info()` 已删；响应也不再回传网关 `sessionId`。
  会话列表仍取自本地库（插件没有任何列会话的接口，`GET /memory` 只能按单个工作区取消息）。
- **隔离层** `apps/ai/isolation.py`：`bind()` 建/取工作区+独占目录、`describe()`/`capability()` 报
  `isolated|shared|unknown`（`meta.isolation` 与 `POST chat` 响应都回带）、`release()` 释放、
  `orphan_directories()` 列无主目录；回收命令 `manage.py ai_workspace_gc [--apply] [--force] [--gateway] [--empty-conversations]`。
- **新建会话是同步的**：`POST /api/ai/conversations/` 建行后立即 `isolation.bind()`，返回 `isolation.mode/workspaceId/detail`；
  前端据此提示「共用上下文」，不再懒创建（懒创建时拿不到 id、也不知道工作区是否建成）。
- **数据范围按身份分档**：`services.is_super_user()` 是唯一判据（只看 `User.role == superuser`，
  不看 `can_manage` / 自定义角色）。超管：上下文 `enforced=false` + `crossEnterpriseAllowed=true`、
  提示词换成「超级管理员（可跨企业）」段、会话列表/详情/任务只按 `user_id` 过滤、未绑企业也可提问；
  普通用户：强制当前企业、跨企业一律拒绝。**只读红线不因身份放宽**。
- **权限**：`/api/ai/chat/<taskId>/` 与 `cancel/` 必须先用 `_owned_task()` 按
  `user_id + enterprise_id` 校验归属再调网关（网关只认 apiKey，不认业务用户），否则会越权读别人的回答。

- **计费（支付壳）**：`T_AI_BALANCE`（一行/用户，无记录=0 元）；`apps/ai/billing.py` 按 prompt 长度估算
  （**元/百万 token**：输入 `AI_PRICE_INPUT_PER_1M=3.0`、输出 `AI_PRICE_OUTPUT_PER_1M=15.0`，各算各的再相加；
  `AI_MIN_CHARGE=0.01` 兜底），`AiChatView` 在 submit 前 `charge_for_call()` 预扣；
  余额不足 → 402 + `data.reason/cost/balance/rechargePath`，且**不建会话、不调用**；超管免费（`free=true`）。
  充值 `POST /api/ai/recharge/` 直接改库，**不接任何真实支付**。
- **主机构启动自检**（`apps/enterprises/bootstrap.py`，`EnterprisesConfig.ready` 调用），顺序固定：
  ① 企业 `HsERP-001` 不存在→创建并置 `FHeader='1'`；存在→只**补齐空字段**（中文名/英文名/法人/主机构标记），不覆盖已有资料；
  ② 企业文件夹：企业根（带 `.enterprise`）+ **只建个人文件容器**（刻意不调 `sync_route_scopes`，
     否则启动就会按菜单批量造作用域目录 —— 之前那些"删了又回来"的脏数据就是这么来的）；
  ③ 超级管理员个人目录：在主机构下确保 `<容器>/u-<超管密文>` 存在，并同步 `T_FILE_PERSONAL`
     —— **有旧行就 UPDATE（主键不变），没有才 INSERT**；
  ④ 幂等：重复启动不会新增企业/目录/锚点/作用域行；异常只记日志不阻断启动；`BOOTSTRAP_MAIN_ENTERPRISE=0` 可关。
  自检 `scripts/check_startup_bootstrap.py`（25 项，事务回滚 + 目录自愈）。
- **文件管理**（一级菜单「文件管理」`/files`，component `file-manage`，与「基础资料」同级）：`apps/filestore`；根目录 `FILE_STORAGE_ROOT`
  （默认 `D:/HsERP_FIle`）+ `EnterpriseFolder` 启动自检（`apps.py::ready`）；企业目录名 = `ent-<HMAC(code|name)[:32]>`，
  目录内 `.enterprise` 记 `code`，**改名后仍定位原目录**；只传相对子路径，`clean_name`+`safe_join` 防越界；
  上传同名自动 `(1)`、建夹同名 409；前端 `/files?path=...` 保存当前目录，刷新可还原。
  目录自动创建：`D:/HsERP_FIle` + `EnterpriseFolder` 启动自建；建企业时只建「企业根 + 个人文件容器 + 当时已有的文件页菜单」
  （行政/人事/报表设计改为按需创建）；建号时建 `u-<HMAC(id|username)>`；菜单/顶栏项保存时立刻补 `/files?scope=xxx` 的根目录；
  任一目录被删都会在下次访问时自愈（`scopes.scope_root` / `ensure_design_root` / `enterprise_home(create=True)`）。
  历史数据补齐：`python manage.py ensure_file_scopes`；自检：`scripts/check_storage_layout.py`（临时企业跑完整生命周期后自清）。
  **个人文件绑定**：`T_FILE_PERSONAL(USER_ID 唯一)` 一人一条；普通用户锚在自己企业，
  **平台超管（`role='superuser'`）固定锚在主机构**（`FHeader='1'`，缺省 `HsERP-001`）——切企业不换目录、
  也不在新企业下建个人目录；只有企业管理里 `isMain` 由 0→1（主机构切换）时，
  `scopes.migrate_superadmin_personal_roots` 才在新主机构建目录、搬文件、更新锚点、清空空旧目录。
  自检 `scripts/check_personal_binding.py`（22 项，全程事务回滚 + 临时目录自清）。
- **企业数据清理/重置**（`manage.py reset_enterprise_data`，默认 dry-run，`--apply` 才动）：
  A 段按企业编号清「企业已不存在」的脏数据（角色/用户/文件/菜单/顶栏/AI/部门 + 日志）；
  B 段把 `--keep`（默认 HsERP-001、ERP-DEMO）恢复初始化：只删 `MENU_TYPE='custom'`、`IS_SYSTEM=0` 的顶栏、
  `BUILTIN=0` 的角色、AI 会话、部门归属；C 段需显式开关（`--include-users/-logs/-files/-balance`）。
  执行顺序：角色授权 → 顶栏项/组 → 菜单授权/菜单 → 会话消息 → 用户引用 → 其余表（每 500 个 id 一批，避开 SQL Server 2100 参数上限）；
  整表备份到 `D://HsERP_FIle//_reset_backup_<ts>//`，删除在一个事务里，磁盘清理放在**提交之后**；重复执行第二次应为 0 行。
  **永不删**：`sys_companyinfo`、系统菜单、系统顶栏组/项、内置角色、`superuser` 账号。
- **菜单**：侧边栏「AI助手」绑系统顶栏组 `ai-nav`（`seed_data.SYSTEM_TOPBARS`），组内两个一级非节点项
  「智能体 `/ai/chat`」「充值 `/ai/recharge`」；改配置后跑 `python manage.py seed_menus`。
- **只读红线写在提示词里**（`apps/ai/prompts.py`）：只允许 SELECT / 元数据；点名禁用
  INSERT/UPDATE/DELETE/MERGE/TRUNCATE/DROP/ALTER/CREATE/EXEC 与 `execute_update|execute_batch|execute_procedure`；
  用户要求写操作时明确拒绝。**结果不截断**（不要求 `TOP/LIMIT`），**回答里不输出 SQL 语句**（只要数据与结论）。
- **数据库类型/连接方式可配**：`AI_DB_TYPE`（sqlserver 默认 / oracle / postgresql / mysql，决定工具前缀与方言）、
  `AI_DB_CONNECTION_MODE`（mcp 默认 / direct 预留）、`AI_DB_DESCRIPTION`（库说明）。换库不动代码。
- **网关地址固定 9000**：`apps/ai/endpoint.py` 只返回 `http://127.0.0.1:9000`，
  所有 `DshGatewayClient` 调用点统一使用该地址，不再读取进程列表或扫描监听端口。
  可用性检查只请求固定地址的 `GET /api/dsh/_gw`；Django 启动期不探测，
  `meta.gateway` 回显 `baseUrl` 与 `source=fixed`。
- **DSH Web 全局认证**：新版 `dsh web` 对 `/`、`/health`、`/api/dsh/_gw` 统一返回 401
  `unauthorized`（启动令牌）。AI 视图把当前请求的 `dsh-auth-*` Cookie（仅此前缀）
  放入 ContextVar 并透传给网关；没有该 Cookie 时 `meta.ready=false`，原因明确为
  「DSH Web 认证未通过」，401 不再被当作端口不可达。
  注：DSH `0.2.1-rc.5` 上 `POST /workspaces` 报 `agents.roots is not a function`（插件与 DSH 版本不兼容）。
  已用 `scripts/patch_dsh_gateway.py` 打兼容补丁（`donorModel` 逐层降级），**改完须重启 Harness**；
  **模型跟随 DSH**（不传 `AI_GATEWAY_PROVIDER/MODEL`，由 `cordis.patch.yml` 的 `agent-default-model` 决定），
  硬编码会让 DSH 的模型切换失效。冷启动边界：DSH 刚重启、还没有任何 agent 时 donor 借不到模型，
  首个新会话可能空产出，跑一次后即恢复。
- **网关准备**：在 DSH 网关里手工启用业务端点、建用户拿 apiKey（旧 `ai_gateway_setup` 命令已下线）→
  建兜底工作区），把 `AI_GATEWAY_API_KEY` / `AI_GATEWAY_WORKSPACE_ID` 写进 `.env`；admin token 只在命令里用。
- **异步原因**：一次问答十几秒起，同步等会被前端 axios 20s 超时打断；提交与轮询拆开，超时由前端控制。

**登录日志的合并列表与企业隔离**（详见 `docs/super-admin-login-log.md`）：

- 表 `T_SYS_LOGIN_LOG`，`role`（角色快照）+ `is_super`（超管标记）写入时按账号权限快照。
- **一个列表展示所有角色**：每行带 `roleLabel` 标签（超级管理员/管理员/普通用户）；没有 `scope` 参数。
- **数据边界只有「当前企业」一条**：`build_queryset` 严格按 `request.user.enterprise_id` 过滤，
  超管也不例外（早期用 `Q(enterprise_id) | Q(is_super=True)` 做跨企业并集，导致切企业后仍能看到
  原企业记录，已修）。接口不接收任何企业参数，前端无法跨企业取数。
- 超管切企业（`PUT /api/enterprises/bind/`）在**一个事务**里：改归属 + 原企业行收尾为
  `logout_type=switch`（原企业只留这条退出记录）+ 新企业另起一条同 sid 登录行；
  日志写失败则整体回滚并返回 500。
- 登录/登出/改密的日志保持「尽力而为」（失败只记 error，不影响主流程）。
- 回归脚本：`scripts/check_login_log_isolation.py`（企业切换 + 隔离，34 项断言）。

**操作日志（详见 `docs/operation-log.md`）**：

- 表 `T_SYS_OPERATION_LOG`（`OperationLog`）：一行 = 一次业务接口调用，字段含
  操作人快照（`username/nickname/role/is_super`）、**企业快照 `enterprise_id`**、
  模块（`module`/`module_path` + **`topbar`/`topbar_item`**）、按钮（`button`）、
  对象（`target`/`target_type`/`target_id`）、
  类型（`action`）、结果（`result`/`http_status`/**`biz_code`**/`error_msg`/`duration_ms`）。
- **模块与顶栏**：`operation_logs.resolve_nav()`（与前端 `menuStore.topbarOf` 同口径）——
  进入的侧边栏模块**启用顶栏**时，额外记顶栏组与本次进入的顶栏菜单项；未启用则两项留空；
  顶栏承载页（无菜单节点）由「顶栏项覆盖路径」反推模块。
- **查询合并**：同一人 + 同一企业 + 同一页面 + `action=query` 在 3 秒窗口内合并为一行
  （先写后向前归并，解决并发两个请求各插一条的问题），`request_count` 记录实际打了几个接口；
  增/删/改/审核不合并。
- **写入时机**：`apps/system/middleware.OperationLogMiddleware` 在**响应生成之后**写，
  因此能拿到结果与耗时；登录/刷新/验证码/健康检查/**首页（`/api/system/menu-usage/` + 模块名兜底）**不记。
- **`X-Quiet: 1`**：前端自动轮询、内部补拉（含切换企业后的列表补拉、
  打开抽屉时加载下拉候选）带此头 → 不写日志；
  **只对 GET 生效**，写操作无权隐藏。查看登录/操作日志本身照常留痕。
- **操作对象口径**：按类型取可读字段（用户 `nickname`、员工/部门 `name`…）→ **列表信封 →「用户列表」** →
  按内码回查中文名（`resolve_target_names`）→ 路径内码（`object_id_of`，UUID 或数字，末段可为动作名）。
  **界面一律显示中文名**：写入取名字段、删除走「删前快照」、展示时批量回查（老记录同样生效）；
  对象已删除才回落到快照。按名称搜索也能命中老记录（`object_ids_matching`）。
  回归用例：`scripts/check_operation_target.py`（29 项断言）。
- **企业归属**：`enterprise_id` 取**请求进入时**的快照 → 超管「切换企业」记在原企业，
  切换后的后续操作落新企业。
- **隔离实现位置**：`apps/system/operation_logs.py::build_queryset` 第一道条件即
  `filter(enterprise_id=…)`，**没有任何超管豁免**；视图只认 `request.user.enterprise_id`。

**错误码约定**（重要）：401 仅表示"令牌缺失/无效/过期/刷新失败"；**账号密码错误用 400**（防前端拦截器误当令牌过期去刷新）；429=登录节流；403=角色/系统只读；500=兜底（`ApiView.dispatch` 捕获一切未预期异常，不泄漏堆栈）。

## 6. 关键配置文件

### `config/settings/base.py`（env 驱动，代码内无密钥）

- `SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-...")`、`DEBUG = env_bool("DJANGO_DEBUG", True)`（**默认 True，dev 倾向**）
- `AUTH_USER_MODEL = "accounts.User"`；密码校验器 min_length=6 + 常见密码 + 纯数字
- `DATABASES`：固定 `mssql`（mssql-django），连接项 `DB_NAME`/`DB_HOST`/`DB_PORT`/`DB_USER`/`DB_PASSWORD`/`DB_ODBC_DRIVER`/`DB_EXTRA_PARAMS`；非 mssql 直接抛 ValueError
- `CACHES`：`REDIS_URL` → RedisCache（KEY_PREFIX=erp，TIMEOUT 300），否则 **LocMemCache 退化（仅单进程）**；`SESSION_ENGINE = cache`
- JWT 块：`JWT_SECRET`（回落 SECRET_KEY）、`JWT_ACCESS_TTL=300`、`JWT_REFRESH_TTL=86400`、`JWT_REFRESH_TTL_REMEMBER=604800`、`JWT_SESSION_MAX_TTL=604800`、Cookie 名 `erp_refresh_token`
- 验证码：`AUTH_CAPTCHA_ENABLED/TTL=180/LENGTH=4/FORMAT=png|svg`；节流 `LOGIN_MAX_FAILURES=5`、`LOGIN_FAILURE_WINDOW=600`
- `LANGUAGE_CODE="zh-hans"`、`TIME_ZONE="Asia/Shanghai"`、`USE_TZ=True`
- MIDDLEWARE 顺序要点：Security → Session → **cors.CorsMiddleware**（须在 Common 前）→ Common → Csrf → Auth → **JwtAuthenticationMiddleware** → Messages → XFrameOptions → **ApiAccessLogMiddleware**

### dev.py / prod.py

- **dev**：DEBUG=True、ALLOWED_HOSTS=["*"]、CORS 默认放行 `127.0.0.1:5173`
- **prod**：DEBUG=False；ALLOWED_HOSTS 必填；Cookie Secure（`COOKIE_SECURE` 默认 True）；HSTS 1 年；**必须配 REDIS_URL 否则 ValueError**；**强制 `AUTH_CAPTCHA_FORMAT="png"`**

### .env 实况

本地 `.env`：`DB_ENGINE=mssql`（`DB_NAME=database`、账号 xiaoyu、ODBC Driver 17）、无 REDIS_URL（→LocMemCache）、`AUTH_CAPTCHA_FORMAT=svg`（供 e2e 自动填码）、SECRET 为明文 dev 占位（已 gitignore）。`.env.example` 默认 SQL Server + Redis + png。

## 7. 命令

```bash
# 首次
python -m venv .venv && .venv\Scripts\activate   # Windows；本机基于 D:\Anaconda Python 3.13.5
pip install -r requirements.txt
copy .env.example .env                            # 或用现有 .env
python manage.py migrate
python manage.py seed_menus --with-admin          # 内置菜单 + admin/Admin123456

# 日常
python manage.py runserver 127.0.0.1:8000
python manage.py check
python scripts/smoke_test.py                      # 37 项冒烟（不起 HTTP，直连 test.Client）
curl http://127.0.0.1:8000/api/system/health/     # 探活
```

- 唯一自定义管理命令：`seed_menus [--force] [--with-admin]`
- 迁移状态：`accounts`/`menus` 各有 `0001_initial`；`common`（抽象模型）与 `system`（无模型）无 migrations——正常
- 无 Makefile/Dockerfile/CI

## 8. 命名与代码风格约定

| 维度 | 约定 |
|---|---|
| 语言 | 文档/注释/verbose_name/错误消息**全中文**；API 输出**驼峰**（`displayName`/`accessToken`…）；Python 内部 snake_case |
| 模型 | 类名单数（User/Menu/TopBar/TopBarItem）；**db_table 全大写 `T_` 前缀**（`T_ACCOUNT_USER`/`T_MENU_ITEM`…）；索引名 `IDX_` 前缀；主键一律 `CharField(32) uuid4().hex` |
| 视图 | 继承 `ApiView`（非 DRF），方法小写 get/post/put/delete；URL 复数名词+尾斜杠，动作用子路径（`users/{id}/role/`）；`name` 短横线（`auth-login`）；**无 app_name 命名空间** |
| 分层 | views_* → services.py（写）→ selectors.py（读）→ to_payload() |
| 异常 | `raise BadRequest("中文消息")`，`ApiView.dispatch` 统一转信封 |
| 常量 | 模块级 UPPER_SNAKE（`ROLE_SUPER`/`MAX_MENU_LEVEL`/`REUSE_GRACE_SECONDS`） |
| 注释 | 密度高、解释「为什么」（tokens.py/models.py/responses.py 尤甚），是本项目显著风格 |

## 9. 角色权限矩阵

| 能力 | superuser | admin | user |
|---|---|---|---|
| 登录/注册/资料/bootstrap/查看树与顶栏 | ✓ | ✓ | ✓ |
| 增删改自定义菜单、顶栏 | ✓ | ✓ | 403 |
| 修改/删除系统菜单 | 403 | 403 | 403 |
| 用户列表 | ✓ | ✓ | 403 |
| 调角色/启停/重置密码 | ✓ | 403 | 403 |

## 10. 开发约束与待改进事项

### 硬约束（新代码必须遵守）

- API 输出字段**驼峰**（`to_payload()` 统一收口）
- 新建业务表用 BaseModel（UUID 主键）+ `T_` 大写表名 + `IDX_` 索引名
- 写逻辑进 `services.py`、读逻辑进 `selectors.py`，View 不堆业务
- 401 只给令牌问题；密码错误等业务拒绝用 400/403（防前端误触发刷新）
- 新 API 走 `ApiView` + `ok()/fail()` 信封，不裸 JsonResponse
- 生产必须 Redis（多进程下 LocMemCache 会话/验证码/节流全部失效）
- 生产验证码强制 png；本地 svg 仅用于自动化 e2e

### 待改进项（tech debt）

1. **无单元测试**：仅 `scripts/smoke_test.py` 37 项端到端；无 tests.py
2. **企业表由 DBA 脚本维护**：模型 `managed=False`，`init_sqlserver` 负责建表，Django 不参与 DDL
3. `ApiView.required_roles` 机制已定义但**无任何视图实际使用**（角色校验全手写）——机制闲置
4. 根 `index` 视图引用 `docs/API.md`，**该文件不存在**（悬空引用）
5. `TEMPLATES DIRS` 指向不存在的 `BASE_DIR/templates`（无害，纯 API 项目）
6. dev 倾向默认值：`DEBUG` 默认 True、SECRET_KEY 有 dev 占位（prod.py 有强制收紧，风险受控）
7. **项目尚未 `git init`**（无 .git）
8. 无 DRF 带来的自维护成本：无 serializer 校验层、无 OpenAPI schema（如需接口文档需自建）
9. `GET /api/menus/items/{id}/` 在 README 接口表中遗漏（实际存在，见 `MenuDetailView`）

### 安全细节亮点（保持，勿回退）

refresh 轮换 + jti 重放检测 + 60s 宽限 · HttpOnly/SameSite=Lax Cookie · 改密即销毁会话 · 系统菜单接口层只读 · 保留最后一个启用超管 · 禁改自己角色/禁用自己 · 密码错误用 400 防前端误刷新
