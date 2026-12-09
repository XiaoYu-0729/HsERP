# 超级管理员登录日志：合并列表、角色标识与切换处理

> 适用代码：`apps/system/login_logs.py`、`apps/enterprises/services.py::bind_user`、
> `apps/system/views.py::LoginLogListView`、前端 `src/views/system/LoginLogView.vue`
> 相关表：`dbo.T_SYS_LOGIN_LOG`（`apps/system/models.py::LoginLog`）

## 1. 设计结论（一句话）

**一个列表装下所有角色，但只装当前企业的**：每行用标签标注角色类型（超级管理员 / 管理员 / 普通用户），
列表不按角色拆成两套；数据边界只有「当前账号所在企业」一条，**超级管理员也不例外**。

切换企业后的可见性：

| 时点 | 当前企业 | 能看到 |
|---|---|---|
| 在 A 登录 | A | A 里这条登录记录（进行中） |
| 切到 B | B | B 里新生成的登录记录；**A 的记录不可见** |
| 回到 A 看 | A | A 里那条「切换企业」的退出记录 + 之后的新登录记录；**B 的记录不可见** |

> 历史坑（已修）：早期为「超管日志不混进企业列表」采用了 `Q(企业) | Q(is_super=True)` 的
> 跨企业并集，结果**超管切到 B 之后仍能看到 A 的记录**（越权）。现在一律按 `enterprise_id`
> 严格过滤，`is_super` 只作为展示标签存在。


## 2. 展示字段

| 列 | 内容 | 说明 |
|---|---|---|
| 用户 | 头像 + 昵称 + **角色标签** + `@账号` | 角色标签是本版新增的核心标识 |
| 登录时间 | `YYYY-MM-DD HH:mm:ss` | 列表默认按它倒序（原有排序） |
| 退出时间 | 时间 或「未退出」 | 未退出 + 已过期会话会显示对应状态 |
| 在线时长 | `<1 秒` / `12 分 30 秒` / `1 小时 5 分` / `2 天 3 小时` | 在线中按「当前时间 − 登录时间」算 |
| 登录 IP | 归一化后的 IPv4 | MAC 字段已删除（`login_mac` 迁移下线，历史值已备份） |
| 状态 | 在线 / 离线 / 会话过期 | 后端算出来的，前端不推断 |
| 退出方式 | 主动退出 / 改密强制下线 / 会话过期 / 切换企业 | `logout_type` 的中文名 |

## 3. 角色标识方式

三层标识，互相独立、可分别使用：

1. **数据列 `LoginLog.role`**（`superuser` / `admin` / `user`）：登录时按账号权限**快照**写入。
   之后账号被降权/提升，历史行仍显示登录当时的角色。
2. **展示标签 `roleLabel`**：后端把 `role` 翻成中文，前端用 `el-tag` 上色
   —— 超级管理员=红（danger）、管理员=橙（warning）、普通用户=灰（info），
   与「用户管理」页的权限标签同色系，避免同一角色两处两种颜色。
3. **展示强调 `is_super`**（bit）：只用于标签/头像强调（超管头像描红），
   **不再参与数据边界判断**（早期用它做过跨企业并集，是越权根源）。

历史兼容：`role` 列上线前的老数据该列为空，接口按 `user_id` 现查账号角色补齐；
再查不到就用 `is_super` 兜底成「超级管理员」，最后兜底显示「历史记录」。
所以**任何一行都不会出现空白角色**。

## 4. 权限判断逻辑：是否受影响

**结论：鉴权逻辑没变，「列表数据边界」收紧为企业唯一维度。**

| 维度 | 是否变化 | 说明 |
|---|---|---|
| 菜单/路由可见性（`visible=False`、`meta.roles`） | 不变 | 系统日志仍是管理员及以上可见 |
| 接口准入（`required_roles = MANAGE_ROLES`） | 不变 | 普通用户仍然 403 |
| 列表数据边界 | **收紧为「只按企业」** | 所有角色（含超管）：`enterprise_id = 当前企业`，无并集、无豁免 |
| 超管切换后的可见性 | **修复点** | 切到 B 后只看得到 B 的记录；A 的记录不再出现 |
| 操作权限位（增删改审） | 不变 | 日志页是只读页，不参与动作权限配置 |

也就是说：**合并的是「视图」（所有角色同表展示 + 角色标签），隔离的是「数据」（企业）**。
前端无法通过任何参数跨企业取数：接口不接收企业参数，一律取 `request.user.enterprise_id`。

## 5. 归属企业判定规则

每条日志的 `enterprise_id` 是**该行所代表的那段会话当时所在的企业**：

| 行类型 | `enterprise_id` 取值 | 触发时机 |
|---|---|---|
| 登录行（`logout_at IS NULL`） | 登录时的 `User.enterprise_id` | 登录成功、`issue_session` 之后 |
| 切换·原企业退出行 | **切换前**的 `User.enterprise_id` | 切换事务内、改归属之后紧接收尾 |
| 切换·新企业登录行 | **切换后**的 `enterprise_id` | 与上一行同一事务、同一时刻 |
| 登出/改密/过期收尾 | 不改企业，只回填 `logout_at` | 登出、改密、会话过期 |

- 日志表不建外键、不 JOIN 用户表：账号改名/换企业/被删除都不改历史行（快照）。
- 同一 sid 的链式结构：一次会话切换 n 次就有 n+1 行，只有最后一行是「进行中」。

## 6. 切换企业：时序与字段对应

`PUT /api/enterprises/bind/`（仅超管）→ `services.bind_user` → `login_logs.switch_enterprise`，
**全部在一个事务里**：

```
① 校验目标企业存在 + 调用人是超管 + 目标 != 当前
② 事务开始
③ UPDATE T_ACCOUNT_USER SET enterprise_id = 目标企业
④ UPDATE T_SYS_LOGIN_LOG SET logout_at=now, logout_type='switch'
   WHERE session_id = 当前 sid AND logout_at IS NULL        -- 原企业那条收尾
   （影响 0 行 → 补一条 login_at=logout_at 的零时长行，归属原企业）
⑤ INSERT 新行：enterprise_id=目标企业, login_at=now, logout_at=NULL, 同一 sid
⑥ 提交
```

| 字段 | 原企业退出行 | 新企业登录行 |
|---|---|---|
| `enterprise_id` | 切换前企业 | 切换后企业 |
| `login_at` | 原行登录时间（沿用） | 切换时刻（与左侧 `logout_at` 同值） |
| `logout_at` | 切换时刻 | `NULL`（进行中） |
| `logout_type` | `switch`（「切换企业」） | 空 |
| `session_id` | 当前 sid | **同一个 sid** |
| `login_ip` / `user_agent` | 原行保留；补记行取本次请求 | 本次请求 |
| `role` / `is_super` | `superuser` / `True` | `superuser` / `True` |

## 7. 异常场景处理

| 场景 | 接口返回 | 日志结果 | 账号归属 |
|---|---|---|---|
| 目标企业不存在 | 404 企业不存在 | 不写 | 不变 |
| 非超管调用 | 403 只有超级管理员可以执行该操作 | 不写 | 不变 |
| 目标 == 当前企业（重复点击/幂等） | 200 已切换到「X」 | **不写** | 不变 |
| 写日志失败（表异常等） | 500 切换企业失败：登录日志写入异常，本次切换已回滚 | **整体回滚**，无残留 | **回滚为原企业** |
| 切回原企业（A→B→A） | 200 | 再产生一对（B 退出 + A 登录），链式追加 | 随之为 A |
| 原企业没有可收尾的行 | 200 | 原企业补一条零时长行，保证退出痕迹存在 | 切到目标企业 |
| 切换后登出 | 200 | 只收尾最后一条进行中行 | 不变 |
| 切企业后改密 | 200 需重新登录 | 记 `forced`（不是 `switch`） | 不变 |

取舍：**切换与日志同生共死**（日志失败即整体回滚并返回 500），而不是「切过去了但没日志」。
若业务上更看重「切换永不阻塞」，把 `bind_user` 里的 `except Exception → ServerException`
改成只记 error 即可（代价是可能出现审计缺口）。

并发：两个切换请求同时到达时事务顺序执行，最坏多出一条链记录；如需强约束可加过滤唯一索引
`CREATE UNIQUE INDEX ... ON T_SYS_LOGIN_LOG(session_id) WHERE logout_at IS NULL AND session_id <> ''`。

## 8. 改动范围

后端：

- `apps/system/models.py`：`LoginLog` 新增 `role`（角色快照）、`is_super`（+ `IDX_LOGIN_SUPER_TIME`），
  退出类型新增 `switch`。
- 迁移：`0001_initial` / `0002_loginlog_login_mac` / `0003_loginlog_is_super_…` / `0004_loginlog_role`。
- `apps/system/login_logs.py`：`build_queryset(enterprise_id=…)`（**只按企业过滤**，一个查询入口）、
  `role` 筛选（老数据用 `is_super` 兜底）、
  `to_payload` 输出 `role` / `roleLabel` / `isSuper`（**不再输出 `loginMac`**）、
  `switch_enterprise`（成对写入）、`_create_row` / `_close_open_rows`（不吞异常，供事务用）；
  写入侧不再反查 MAC（`mac_lookup` 已无引用）；`user_options()` 与 `USER_OPTION_LIMIT` 已随
  「用户」下拉控件一并删除。
- `apps/system/views.py::LoginLogListView`：企业边界一律取 `request.user.enterprise_id`
  （不接收前端传的企业参数），返回 `enterpriseId` 回显；统计与列表同源；
  不再每次请求读取系统邻居表补 MAC；响应不再返回 `users`（用户下拉已移除）。
- `apps/enterprises/services.py::bind_user`：`@transaction.atomic` + 事务内写日志 + 失败回滚。
- `scripts/check_login_log_isolation.py`：企业切换隔离的回归脚本（34 项断言，自带数据清理）。

前端：

- `src/views/system/LoginLogView.vue`：移除「企业用户 / 超级管理员」范围切换；用户列内联角色标签
  （超管头像描红）；新增「全部角色」筛选；副标题固定提示「限当前企业 X」；企业变化自动重拉（见第 10 节）；
  「登录 IP / MAC」列改回「登录 IP」（140px，MAC 两行结构与提示文案一并删除）；
  默认查询条件 = 状态在线 + 近 30 天（见 10.1 节）。
- `src/utils/datetime.ts`：新增 `dateText()`（`YYYY-MM-DD`，与日期选择器 `value-format` 同格式）。
- `src/api/log.ts`：查询参数无企业字段（保留 `role` 等）；`LoginLogPage` 回显 `enterpriseId`。
  `src/types/index.ts`：`role` / `roleLabel` / `isSuper`、`logoutType` 增加 `switch`、`roles` 下拉类型；
  移除 `loginMac`。

数据：`docs/sql/sqlserver/1.sql`（企业档案）；超管默认企业 `HsERP-001`。

## 9. 验证要点

隔离（重点，可用 `scripts/check_login_log_isolation.py` 一键回归，34 项断言）：

1. 在 A 登录 → A 的列表有这条记录，B 企业账号看不到它。
2. 切到 B → **B 的列表里没有 A 的任何记录**；A 的列表里没有 B 的新登录记录。
3. 切回 A → A 里能看到「切换企业」的退出记录 + 新的登录记录，仍看不到 B 的记录。
4. 任何一次列表查询，返回的每一行 `enterprise_id` 必须等于当前企业
   （脚本按返回的 id 回查库内企业，逐行核对）。
5. 管理员（非超管）同样只能看到本企业；普通用户访问接口 403。

列表与标识：

6. 同企业内三类角色的行都在同一个表里，角色标签分别为红/橙/灰。
7. 老数据（`role` 为空）→ 标签不为空（按 user_id 补齐，或按 `is_super` 兜底）。

筛选/搜索/排序/分页：

8. 角色筛选「超级管理员」→ 只剩本企业的超管行；「普通用户」→ 只剩普通用户行。
9. 关键字搜索（账号 / 昵称 / IP 三选一都能命中）、日期范围、状态、角色筛选正常；
   「用户」下拉已移除，工具栏只剩「关键字 + 日期 + 状态 + 角色 + 查询/重置」6 个控件，
   请求里不应再出现 `userId` 参数。
10. 分页：`pageSize=2` 时两页不重不漏，`total` 与该企业行数一致。
11. 排序：按登录时间倒序。

切换与异常：

12. A→B 切换 → 原企业 `switch` 退出 + 新企业进行中，`session_id` 相同、时间戳相等。
13. 连点同一企业 → 200 且不新增日志；不存在企业 → 404 无日志；非超管 → 403 无日志。
14. 模拟写日志失败 → 500，账号归属回滚、日志无新增。
15. A→B→A 连续切 → 进行中的行恒为 1 条。

回归：

16. 登录/登出/改密日志行为不变（`manual` / `forced` / `expired`）。
17. 用户管理、菜单管理等其它页面不受影响（本次只动日志查询边界）。

## 10. 前端刷新（切换企业后自动重拉）

页面被 `keep-alive` 缓存，切企业不会重新挂载，因此：

- `watch(userStore.user.enterpriseId)` → 清空「用户」筛选 + 回第 1 页 + 重拉；
- `onActivated` 比对 `loadedEnterprise` 兜底（缓存复活时数据不属于当前企业就重拉）；
- `requestSeq` 令牌丢弃过期响应，避免旧企业的慢响应覆盖新企业数据。

### 10.1 默认查询条件（首次打开即生效）

| 条件 | 默认值 | 说明 |
|---|---|---|
| 状态 | `online`（在线） | 进页面先看当前还挂着哪些会话 |
| 结束时间 | 当前系统时间所在日期 | 传 `YYYY-MM-DD`，后端按当天 23:59:59.999999 解释，含今天全部记录 |
| 开始时间 | 当前系统时间往前 30 天 | `setDate(-30)` 计算，跨月/跨年/夏令时不偏一天 |

- 格式与日期选择器一致（`YYYY-MM-DD`），所以回填到选择器后显示自然，不需要额外格式化；
- 首次请求就带这三个参数（`status=online&startTime=…&endTime=…`），不是「先查全部再本地过滤」；
- 「重置」回到上述默认值（而非清空全部条件），并重新按此刻计算 30 天窗口；
- 用户没手动改过时间范围时，`onActivated` 检测到日期已跨天会自动把窗口往前滚一天，避免今天的新日志被挡在外面；手动选过则保持用户选择。

## 11. 命令速查

```bash
cd E:\PyCharm\Projects\DjangoERPFrame
.venv\Scripts\python.exe manage.py check
.venv\Scripts\python.exe scripts\check_login_log_isolation.py   # 34 项企业切换/隔离断言
```
