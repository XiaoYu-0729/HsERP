# 操作日志（操作审计）设计与实现

> 目标：记录「谁、在哪个企业、进入哪个模块、点了什么按钮、做了什么类型的操作、对什么对象、结果如何」，
> 并按**企业唯一维度**隔离查询。本文说明写入时机、字段口径、隔离实现位置、超管切换企业的边界处理与验证方式。

## 1. 一句话结论

**中间件在响应之后统一采集 → 落 `T_SYS_OPERATION_LOG`（企业快照）→ 查询侧只按
`request.user.enterprise_id` 过滤，超管无豁免。**

不存在「超管跨企业看全部」的分支，也不接收任何前端传来的企业参数 —— 这是与登录日志合并
列表时踩过的坑（`Q(enterprise_id=…) | Q(is_super=True)` 会让切企业后仍看到原企业记录）。

## 2. 写入时机

| 时机 | 位置 | 说明 |
|---|---|---|
| 请求进入 | `OperationLogMiddleware.__call__` 开头 | **只做快照与计时**：操作人、企业编号、`X-Page-Path`、`X-Action-Name`，不碰数据库 |
| 响应返回后 | `OperationLogMiddleware.__call__` 的 `self.get_response()` 之后 | 解析响应信封拿到 `code/msg/data`，据此判定「成功 / 失败」，再落库 |
| 视图抛异常 | `process_exception` 兜底 | 异常路径同样留痕（多数情况下 `ApiView.dispatch` 已把异常转成 500 响应，前一条即可覆盖） |

为什么放中间件而不是逐个视图埋点：

1. 业务接口几十个，手工埋点必漏；
2. 「结果 / 耗时 / 状态码」只有拿到响应才知道；
3. 新接口零改动自动获得审计。

**不记录**：

- 心跳与启动链路：`/api/system/health/`、`/api/auth/captcha/`、`/api/auth/refresh/`、
  `/api/auth/login/`、`/api/auth/logout/`、`/api/auth/profile/`、`/api/menus/bootstrap/`
  （登录/退出已由登录日志覆盖，首屏 bootstrap 每页都会打一次，记了全是噪声）；
- **「操作日志」模块自身的查询** `/api/system/logs/operation/`：看审计列表、翻页、点刷新
  都属于「看日志」，不是业务操作；记下来会让审计表被自己的翻页刷满，也会让列表里
  凭空多出几条「操作日志 · 查询」，看起来像重复记录；
- **首页**：`/api/system/menu-usage/`（首页「常用菜单」的频率查询）在接口黑名单里，且**按模块名再兜一层**
  （`IGNORED_MODULES = {"首页"}` + `IGNORED_PAGE_PATHS = {"/dashboard"}`）——
  首页是所有账号共有的门户，和个人中心同口径，进去看一眼不构成业务操作。
  兜两层的原因：首页加载时可能还有菜单树之类的接口带着 `X-Page-Path: /dashboard` 过来，
  只排接口会漏；而**频率接口本身更不能记**——它是读操作日志算出来的，
  记下来等于给「上一次停留的页面」白加一次使用次数，频率会被自己的读取动作污染；
- **带 `X-Quiet: 1` 的 GET**（见 §2.1）。

> 一处需要区分的地方：**登录日志的查看仍然记录**（只有操作日志模块自身不记），
> 看登录日志是一次业务查看，会留下一条「登录日志 · 查询」。

### 2.1 静默请求（`X-Quiet`）——区分「人看的」和「程序刷的」

早前为了防自我膨胀，把 `/api/system/logs/` 整段排除，代价是「谁看了日志」没有记录。
现在的做法是把两种请求分开：

| 请求类型 | 是否留痕 | 谁触发 |
|---|---|---|
| 打开页面（首屏加载）、点「查询」「刷新」 | **记** | 人 |
| 15 秒自动轮询、从别的页面回来的自动补拉、切回前台的补拉 | **不记**（前端带 `X-Quiet: 1`） | 程序 |
| 切换企业成功后的列表补拉 | **不记**（同上） | 程序 |
| 打开抽屉/表单时加载下拉候选（如 `/api/roles/?kind=role`） | **不记**（前端带 `X-Quiet: 1`） | 程序 |
| 操作日志页自身的任何查询 | **不记**（接口在采集黑名单里） | 人 + 程序 |

安全边界：`X-Quiet` **只对 GET 生效**。POST/PUT/PATCH/DELETE 即使带上它照常记录，
客户端无法借此隐藏增删改动作（见 `OperationLogMiddleware._is_quiet`）。

不这样做的话，操作日志页每 15 秒轮询一次就会写一条，一小时 240 条，日志表会被自己刷满。

## 3. 字段口径（`T_SYS_OPERATION_LOG`）

| 列 | 含义 | 取值来源 |
|---|---|---|
| `created_at` | 操作时间 | `BaseModel.auto_now_add`，页面显示为 `YYYY-MM-DD HH:mm:ss`（本地时区） |
| `user_id` / `username` / `nickname` / `role` / `is_super` | 操作用户 | 请求进入时的账号**快照**（删号/改名后仍可追溯） |
| `enterprise_id` | 所在企业 | 请求进入时的 `User.enterprise_id` 快照（见 §4） |
| `module` / `module_path` | 进入的模块 | `X-Page-Path` → 菜单表路径匹配菜单名（缓存 60s），未命中时按接口前缀兜底 |
| `topbar` / `topbar_item` | 顶栏组 / 顶栏菜单项 | **仅当进入的侧边栏模块启用了顶栏**才有值（见 §3.1），未启用时为两个空串 |
| `button` | 点击的按钮 | `X-Action-Name` 优先；否则「动作 + 对象类型」推导（如「新增用户」） |
| `action` | 操作类型 | 路径语义（approve/unapprove/export/bind）→ HTTP 方法（POST=新增、PUT/PATCH=修改、DELETE=删除、GET=查询） |
| `target` / `target_type` / `target_id` | 操作对象 | 请求体/响应体的人类可读字段（**按类型取**：用户 nickname、员工/部门 name…）→ 路径中的内码（UUID 或数字主键）；展示时再按内码回查中文名（见 §3.4） |
| `result` / `http_status` / `biz_code` / `error_msg` | 操作结果 | `HTTP 2xx 且 body.code == 200` 才算成功；失败原因取 `msg` |
| `duration_ms` | 耗时 | `perf_counter` 差值 |
| `method` / `path` / `ip` / `user_agent` | 请求线索 | 复用登录日志的 IP 解析口径（仅可信代理才信 `X-Forwarded-For`） |

操作类型固定为：新增、删除、修改、查询、审核、反审核、导出、切换企业
（前五项复用 `apps.accounts.models.ACTION_*`，与权限位同一套 code）。

### 3.1 模块与顶栏菜单项的判定规则（`resolve_nav`）

「进入的模块」之外，还要看**这个侧边栏模块有没有启用顶栏**：启用 → 补上本次进入的顶栏菜单项；
未启用 → 只保留模块，不添加任何顶栏信息。判定顺序与前端 `menuStore.topbarOf` 完全一致：

| 场景 | module | topbar / topbar_item |
|---|---|---|
| 页面是菜单节点，且 `topbar_enabled=True` + 已绑组 | 该菜单名 | 顶栏组名 / 组内**路径匹配当前页面**的导航项（先比完整路径含查询串，再比去查询串） |
| 页面是菜单节点，但未启用顶栏 / 未绑组 | 该菜单名 | 空 / 空（**不补**，需求口径） |
| 页面不是菜单节点（顶栏承载页，如 `/demo/table`） | 由「哪个顶栏项覆盖该路径」反推顶栏组 → 再取该组绑定的、已启用顶栏的菜单 | 顶栏组名 / 该顶栏项标题 |
| 都不是（脚本调用 / 未登记页面） | 接口前缀兜底（如 `/api/auth/users` → 用户管理） | 空 / 空 |

实测（本机真实菜单/顶栏数据）：

```
/system/menu              → 菜单管理 / 菜单管理导航 / 侧边栏管理
/system/menu?view=topbar  → 菜单管理 / 菜单管理导航 / 顶栏组管理   ← 同模块不同顶栏项
/demo/table               → 示例中心 / 示例导航 / 表格示例         ← 页面无菜单节点，反推模块
/demo/nested/level3       → 示例中心 / 示例导航 / 三级页面
/report/stock             → 报表示例 / 报表导航 / 库存报表
/system/user              → 用户管理 / — / —                      ← 未启用顶栏，只有模块
```

实现位置：`apps/system/operation_logs.py::nav_map()`（菜单 + 顶栏组 + 导航项一次读、缓存 60s）
与 `resolve_nav()`；调用方 `apps/system/middleware.py::_write()`。前端在「进入的模块」列第二行
显示 `顶栏 · <topbarItem>`，未启用顶栏的行只显示模块名、不多占一行。

### 3.2 同一页面动作的「查询」合并（避免一次查询出现多条）

一个页面加载常常**并发**打好几个查询接口（菜单管理 = 菜单树 + 顶栏组），若逐接口落库，
用户看到的就是「一次查询出现两条一模一样的记录」。处理方式：

| 项 | 规则 |
|---|---|
| 合并对象 | 仅 `action=query`；增/删/改/审核/导出逐条记账，不合并 |
| 合并键 | 操作人 + 企业 + **页面路径**（`module_path`）+ 操作类型（**不含接口路径**） |
| 合并窗口 | 3 秒（`QUERY_MERGE_WINDOW_SECONDS`） |
| 合并方式 | **先写、再向前归并**：新行若发现窗口内有更早的同类行，把耗时/请求数累加给它后删除自己 |
| 保留内容 | 首条的接口路径与时间；累计 `duration_ms`、`request_count`；任一失败则整条记失败 |

为什么不是「先查后写」：并发的两个请求会同时查不到已有行、各自插入（实测就是两条）。
「写入后按 `(created_at, id)` 向前归并」保证只有较晚的那条被删、两条不可能互删，
并发几条最终都收敛为 1 条。

另有一个同源问题已在前端修掉：菜单管理页的 `watch(view)`（`?view=topbar` → 其它页签）会在
**已经离开本页**时再补拉一次，于是那两条请求被记到了目标页面的模块名下（看起来像「登录日志
里出现两条莫名其妙的查询」）。现在加了 `route.path !== '/system/menu'` 的守卫，离开后不再补拉。

### 3.3 「操作对象」怎么取（为什么有时是「用户列表」）

`target_of()` 的优先级（`apps/system/operation_logs.py`）：

| 序 | 来源 | 例子 | 场景 |
|---|---|---|---|
| 1 | 请求体里的人类可读字段（`username / nickname / name / title / label / code…`） | `张三` | 新增 / 修改 |
| 2 | 响应 `data` 里的同名字段 | `张三` | 详情、写操作回显 |
| 3 | **列表信封**（`data.list / items / rows / records`） | `用户列表` | 查询（列表页） |
| 4 | 路径末段的 32 位 UUID | `用户 ee33b5b0` | 详情 / 删除 |

**为什么列表查询要造一个摘要**：查询本来就没有「单个对象」，早前一律留空，页面上就是一条
「操作对象：—」的记录 —— 看着像 bug（本次反馈）。现在把「查的是哪一类」写进对象列，
每一行都能自证；**不带条数**（条数会随筛选/翻页变化，容易被误读成对象数量）；`target_type` 缺失也补上了（`/api/roles/` 原先只登记了 `auth/roles`，
导致「加载角色下拉」这条记录的 `target_type` 是空串）。

**同时去掉了两个噪声来源**（否则空对象记录还会继续出现）：

1. 「打开新增/编辑抽屉时加载角色下拉」`GET /api/roles/?kind=role`：这不是人在查询角色，
   前端改为带 `X-Quiet: 1`（见 §2.1），不再留痕；
2. 并发合并时若保留行没有对象、被合并行有对象，保留行会**继承**对象（原先只累加耗时，
   合并后反而留下一条空对象的记录）。

历史记录不做回填：审计表保存的是**当时**的快照，改了就不再是审计。需要干净数据时整表清空后复测。

### 3.4 操作对象一律显示中文名（新增 / 删除 / 修改 / 查询 / 审核）

需求：界面上的「操作对象」列必须是人能看懂的中文名（昵称 / 姓名 / 部门名 / 角色名），
不能是账号、工号或内码。做法分两段：

| 阶段 | 取值来源 | 说明 |
|---|---|---|
| 写入 | 请求体 → 响应 `data`（按类型选字段：用户 `nickname`→`username`，员工/部门 `name`→`number`，角色 `name`→`code`，菜单 `name`） | 新增/修改/审核都能直接拿到名字 |
| 写入（删除） | **删前**按内码回查（`_target_name_hint`，`method == DELETE` 时在请求进入阶段查一次） | 删完那一行就没了，事后回查必然落空 |
| 展示 | 按 `(target_type, target_id)` **批量**回查主数据中文名（`resolve_target_names`，每类型一条 SQL） | 老记录里存的是账号/内码也能换掉；对象已删除则回落到写库快照 |

内码从哪里取：`object_id_of(path)` 取「跳过 `api/<app>` 后第一个像内码的段落」，
同时支持 32 位 UUID（用户/角色/菜单）与数字主键（员工/部门）——
末段不一定是内码，`/api/employees/12/audit/` 的末段是动作名 `audit`。

为什么展示时用「当前名字」而不是快照：审计要回答「动了谁」，主数据改名后旧名字反而认不出；
真正没有主数据可查（对象已删除）时才用当时的快照，保证不留空白。

按名称搜索同样生效：`build_queryset` 在原有 `target` 文本匹配之外，还会把「名字命中关键字」
的对象内码一并纳入（`object_ids_matching`），所以搜「测试」能搜到对象列存着 `0001` 的老记录。
数据边界不变——内码只用于拼 `target_id__in`，主体仍是企业过滤后的结果集。

| 对象类型 | 名称字段（按优先级） | 内码类型 |
|---|---|---|
| 用户 | `nickname` → `username` | 32 位字符串 |
| 员工 | `name` → `number` | 数字 |
| 部门 | `name` → `number` | 数字 |
| 角色 | `name` → `code` | 32 位字符串 |
| 菜单 | `name` | 32 位字符串 |

回归用例：`scripts/check_operation_target.py`（29 项，含首页不记账、增删改对象名、老记录展示）。

## 4. 超管切换企业时的数据边界

```
请求进入（超管在 A 企业）→ 快照 enterprise_id = A
   └─ PUT /api/enterprises/bind/ 在事务里把 User.enterprise_id 改成 B
响应返回 → 这条「切换企业」审计写入 enterprise_id = A     ← 动作确实发生在 A
之后超管在 B 的请求 → 快照 enterprise_id = B
```

### 4.1 缓存页面的「后台补拉」不算一次查看（`usePageActive`）

页面被 `keep-alive` 缓存后，离开并不会销毁组件，`watch` 依然会执行。这些页面都监听了
`menuStore.dataVersion`（切企业时 +1）来决定要不要重拉自己的列表。人在「企业信息」页切企业时，
缓存里的部门管理 / 员工管理 / 菜单管理 / 角色管理会**同时**各拉一次数据，而这些请求的
`X-Page-Path` 是当前页面（企业信息），于是日志里会出现：

```
企业信息 · 查询 · 部门   ← 其实是后台的部门管理页在刷新
首页     · 查询 · 菜单   ← 其实是后台的菜单管理页在刷新（此时已跳到 /dashboard）
```

修复：新增 `src/utils/pageActive.ts`（`usePageActive()`，基于 `onActivated/onDeactivated`），
上述页面 + 顶栏面板 + 登录/操作日志页的 watcher 都加了 `if (!pageActive.value) return`。
**前台页面照常刷新，后台缓存页一律不动**；返回该页时由各页已有的 `onActivated(ensureFresh)` 补拉，
不会漏数据。

另外，切换成功后前端会补拉一次企业列表（刷新本页缓存的 `currentId`）。**这次补拉必须带
`X-Quiet`**，否则它发生在归属已改成 B 之后，会被记成「B 的企业信息查看」——也就是那条串企业的记录。
现在 `EnterpriseView.bindTo()` 用的是 `load({ quiet: true })`。

### 4.2 首页不参与审计，但「常用菜单」的频率仍要按企业重拉

首页（`DashboardView`）是公共门户，**不产生任何操作日志**：`/dashboard` 在
`IGNORED_PAGE_PATHS` 里，`/api/system/menu-usage/` 在接口黑名单里（见 §1）。
所以「切完企业落到首页却没有记录」是**预期行为**，不是漏记。

但首页的「常用菜单」排序依赖 `/api/system/menu-usage/`，而这份频率是**「用户 × 企业」**
维度的（超管切到 B 之后，不该再看到 A 的使用习惯）。首页被 `keep-alive` 缓存，
`router.replace('/dashboard')` 只是把缓存实例重新激活、`onMounted` 不会再跑，所以：

* `watch(userStore.user.enterpriseId)`：本页在前台时切企业立即重拉；
* `onActivated`：从别的页面切完企业再回到首页时，比对 `loadedEnterprise` 补拉；
* 另外超过 60 秒新鲜期再回到首页也会重拉一次（后端对同一用户有 60 秒缓存，代价很小），
  这样「刚用过某个菜单、回到首页」时排序能立刻反映出来。

两处都只在**企业确实变了 / 数据已过期**时发请求，普通来回切页面不会重复请求。

因此：

- **切换动作本身记在原企业**（A 的列表里能看到「切换企业」，符合"离开 A"的语义）；
- 切到 B 之后的新操作只落 B；
- 无论在 A 还是 B，列表都**只查当前企业**，原企业的记录既不会残留、也不会串用；
- 如果写库时才读 `User.enterprise_id`，这条切换记录会被错误记到 B —— 这是本设计把快照
  放在「请求进入时」的原因。

## 5. 隔离校验的实现位置

| 层 | 位置 | 作用 |
|---|---|---|
| 写入 | `middleware._write()` → `operation_logs.record_operation(enterprise_id=快照)` | 每行带企业快照 |
| 查询 | `apps/system/operation_logs.py::build_queryset()` **第一道条件** | `if not enterprise_id: return none()`；`filter(enterprise_id=enterprise_id)`；后续 `keyword/module/action/result/时间` 都是它的子条件 |
| 视图 | `apps/system/views.py::OperationLogListView.get()` | 企业只取 `request.user.enterprise_id`，**不读取任何请求参数** |
| 权限 | `required_roles = MANAGE_ROLES` | 普通用户 403，管理员/超管可进 |

三处口径一致：**没有 `is_super` 旁路，没有跨企业并集，前端传 `enterpriseId` 无效**。

## 6. 接口

```
GET /api/system/logs/operation/
  keyword   用户/对象关键字（匹配 username、nickname、target）
  module    模块名（精确，来自响应里的 modules 下拉）
  action    add|delete|edit|query|audit|unaudit|export|switch
  result    success|fail
  startTime / endTime   YYYY-MM-DD（结束日期按当天 23:59:59.999999 解释）
  order     desc（默认）| asc，按操作时间排序，id 兜底保证翻页不重不漏
  page / pageSize         pageSize 上限 100
```

响应：`list`（见 §3 字段）、`total`、`page`、`pageSize`、`enterpriseId`（回显边界）、
`order`、`modules`（**只列本企业出现过的模块**）、`actions`、`results`。

## 7. 前端页面（`src/views/system/OperationLogView.vue`）

- 筛选：用户关键字 / 模块 / 操作类型 / 结果 / 日期范围 + 查询、重置；
- 表格列：操作时间（可点表头切换正/倒序，两态）· 操作用户（头像 + 昵称 + 角色标签 + 账号）
  · 所在企业（名称 + 编号）· 进入的模块 · 点击的按钮 · 操作类型（彩色标签）
  · 操作对象（摘要 + 类型）· 操作结果（成功/失败 + 耗时，失败可悬浮看 code 与原因）；
- 分页：`10/20/50/100`；默认时间窗口 = 近 30 天；
- 企业切换后自动重拉（`watch(enterpriseId)` + `onActivated` 兜底 + `requestSeq` 丢弃过期响应），
  保证「切过去立刻只看到新企业的日志」；
- **数据实时性**（`AUTO_REFRESH_MS`）：
  * 停留在本页时每 **15 秒**静默重拉一次（不遮表格、只在「刷新」按钮转圈），新操作自动出现；
  * 从别的页面回到本页（keep-alive 复活）**立即**静默重拉一次，不需要手动刷新；
  * 浏览器标签切回前台（`visibilitychange`）也立即补一次；
  * 标签在后台、手动查询进行中、上一条刷新未返回时**不发请求**；
  * 概览区有「自动刷新」开关（默认开）与「最近 xx:xx:xx」，核对数据时可就地关掉；
  * 工具栏另有显式「刷新」按钮，点它等同一次静默重拉（保留当前筛选与页码）。

  注：日志列表接口本身在采集黑名单里（`/api/system/logs/`），所以轮询**不会**产生新的操作日志。

## 8. 验证要点

```bash
cd E:\PyCharm\Projects\DjangoERPFrame
.venv\Scripts\python.exe manage.py check
```

1. **写入**：做一次新增/修改/删除/查询，`T_SYS_OPERATION_LOG` 应各增一行，
   `module/button/target/action/result/duration_ms` 均有值；
2. **失败也要留痕**：删除不存在的记录 → `result=fail`、`biz_code=400`、`error_msg=用户不存在`
   （HTTP 仍是 200，所以只看 HTTP 状态会误判成功）；
3. **企业隔离**：超管在 A 做操作 → 切到 B → B 的列表里查不到 A 的记录（含切换前那条）；
   切回 A 能看到 A 的全部记录 + 「切换企业」那条；
4. **归属正确**：「切换企业」这条审计的 `enterprise_id` 是**切换前**的企业；
5. **权限**：普通用户访问接口 403；管理员只看本企业；
6. **筛选/排序/分页**：`order=asc` 与 `order=desc` 的结果互为逆序；`pageSize=3` 两页合并 = 整体；
7. **前端**：切换企业后无需刷新页面，列表自动变成新企业数据（截图中副标题同步为当前企业）。
