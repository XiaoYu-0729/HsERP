# AI 助手（侧边栏一级菜单「AI助手」→ /ai/chat）

> 一句话：把用户在「AI助手」页提的问题，经 **dsh-api-gateway** 插件转给**已装好的
> DeepSeek Harness**，由它用已配置的数据库 MCP 工具做**只读查询**后回答。
> 本项目**不实现、也不修改** Harness 本身，只做调用封装、会话管理与提示约束。

## 1. 调用链

```
浏览器（/ai/chat：中间对话流 + 右侧可折叠历史会话）
   │  POST /api/ai/chat/            { question, conversationId }
   ▼
Django  apps/ai
   │  ① build_prompt_identity()     企业 / 用户 / 角色 / 权限快照（JSON，供拼提示词 + 存档）
   │  ② isolation.bind()            一个会话 = 一个网关工作区 + 独占目录（会话隔离）
   │  ③ prompts.build_prompt()      只读红线 + 数据范围 + 库信息 + 回答要求
   │  ④ POST /api/dsh/task          x-api-key: <用户 apiKey>，workspaceId=<该会话的工作区>
   ▼
dsh-api-gateway 插件（挂在 DSH 的 webServer 上，固定 http://127.0.0.1:9000）
   │  按 (用户 × 工作区) 复用同一个持久 Agent 会话
   ▼
DeepSeek Harness（DeepSeek Harness.exe + profile 里的插件）
   │  mcp__sqlserver__* / mcp__oracle__*（数据库 MCP，只读查询）
   ▼
回答文本 → 网关 task.output → Django GET /api/ai/chat/<id>/ → 落库 + 页面渲染
```

轮询而不是长连接：一次问答实测 5~40 秒，同步等待会被前端 axios 的 20 秒超时打断。
所以 `POST` 只负责拿 `taskId`，页面每 1.5 秒 `GET` 一次直到 `status=done`。
轮询请求带 `X-Quiet: 1`（后端不写操作日志），人工那一次提交照常留痕。

### 页面与交互

- **布局**：中间是对话流，右侧是可折叠的「历史会话」栏（折叠状态存 localStorage）；
  折叠后只剩 44px 的竖排标签（13.5px、容器内水平居中），把宽度让给对话区；
  折叠按钮 32×32px，比正文小图标更易点。**箭头方向 = 点击后栏体的移动方向**：
  展开态朝右（点它往右收起）、收起态朝左（点它往左拉出）—— 栏在页面右侧，方向别写反。
- **头像**：AI 头像固定在消息区最左、用户头像贴最右，两者**同为 38px**（视觉一致）。
- **气泡**：按内容自适应宽高，AI 气泡最宽 88%、用户气泡 82%，超出时表格/代码块在气泡内部横向滚动，不撑破聊天区。
- **滚动**：只有消息区滚动（`.chat-scroll`），输入框与历史栏固定。
- **新建会话**：放在**当前会话区最右下方**（`.chat-foot`，消息列表下方、输入框上方，右对齐），
  独立于历史会话列表、不与会话项混排。
- **输入框**：随内容自动伸缩（3 行起步），最高 **300px**，超过后固定高度并由 textarea
  自己出纵向滚动条（`resizeInput()` 逐次量 `scrollHeight` 写回 `height`）；
  输入区与聊天区之间**不画分隔线**，只留 14px 间距。
- **中止**：提问或生成期间「发送」变成「停止生成」。提问阶段只标记取消、拿到回执后补发
  `POST /api/ai/chat/<taskId>/cancel/`（不硬断请求，否则 taskId 拿不到、任务变孤儿）；
  生成阶段直接调该接口并停掉本地轮询。

## 1.1 身份快照与企业隔离

`apps/ai/identity.py` 生成一份**结构化、可扩展**的身份快照，供拼接只读提示词取用并原样存档（不随提示词发送）：

```json
{
  "schemaVersion": 1,
  "enterprise": { "id": "ERP-DEMO", "name": "示例科技有限公司" },
  "user": { "id": "…", "username": "admin", "nickname": "超级管理员",
            "role": "superuser", "roleLabel": "超级管理员", "roleId": "", "roleName": "" },
  "permissions": { "page": "/ai/chat", "actions": ["add","audit","delete","edit","unaudit"], "canManage": true },
  "dataScope": { "enterpriseId": "ERP-DEMO", "enforced": true, "crossEnterpriseAllowed": false,
                 "isSuperUser": false, "defaultScope": "current-enterprise" },
  "builtAt": "2026-11-16 21:51:33"
}
```

- **不再内嵌进提示词**：这份 JSON 只**原样存档**到 `T_AI_MESSAGE.CONTEXT_JSON`，用于事后核对
  「那次带的是哪家企业 / 什么角色 / 哪些权限」。企业 id/名称、是否超管都已用自然语言写进
  提示词的【数据范围】段，模型不需要再看一遍结构化数据（省 ~50 token，也避免模型复述字段）。
- **可扩展**：带 `schemaVersion`，新增字段**只追加键**（如以后要加「部门范围」「数据行数上限」），
  后端加键即可，提示词已声明未知字段忽略，不需要同步改模型侧。

### 身份判定与数据范围规则

判定 **只看 `User.role`**（`superuser` / `admin` / `user`），不看 `can_manage`、
也不看自定义角色 `custom_role` —— 后两者是业务权限，不是数据范围。实现集中在
`apps/ai/services.py::is_super_user()`，视图、服务、身份快照、前端都引用同一个判据。

| 维度 | 超级管理员 `role=superuser` | 普通用户 `role=admin/user` |
|---|---|---|
| `dataScope.enforced` | `false`（企业不是限制条件） | `true`（强制当前企业） |
| `dataScope.crossEnterpriseAllowed` | `true` | `false` |
| 提示词段落 | `【企业数据范围 · 超级管理员（可跨企业）】` | `【企业数据隔离 · 强制】` |
| 业务数据查询 | 可查任意企业，可跨企业汇总/对比 | 只能查当前企业，跨企业必须拒绝 |
| 会话列表 | 本人**全部**会话（不分企业） | 本人 + 当前企业 |
| 会话详情/删除 | 本人即可 | 本人 + 当前企业 |
| 任务查询/取消 | 本人即可 | 本人 + 当前企业 |
| 未绑定企业时提问 | 允许（提示词注明「未指定当前企业」） | 400 拒绝 |
| 角色权限位 `permissions.actions` | 不影响数据查看 | 不影响数据查看（只决定按钮可用性） |
| 切企业时的前端行为 | **不重新拉取**会话列表 | 重新拉取（集合会变） |

**允许 / 禁止行为**

| | 超级管理员 | 普通用户 |
|---|---|---|
| 查任意企业业务数据 | ✅ | ❌ |
| 跨企业汇总、对比 | ✅ | ❌ |
| 查无企业维度的全局表（字典/框架表） | ✅（需说明是全局表） | ✅（需说明是全局表） |
| INSERT / UPDATE / DELETE / MERGE | ❌ | ❌ |
| DROP / TRUNCATE / ALTER / CREATE 等结构变更 | ❌ | ❌ |
| `SELECT ... INTO`、临时表、存储过程、动态 SQL 变相写入 | ❌ | ❌ |
| 调用 `execute_update` / `execute_batch` / `execute_procedure` | ❌ | ❌ |

也就是说：**超管放宽的只有「数据范围」这一项，只读红线不因身份放宽**。

### 切换企业时的处理逻辑

前端 `src/views/ai/AiChatView.vue` 的刷新判据是 `currentScopeKey`：

```
普通用户： `${user.id}::${user.enterpriseId}`   → 切企业必然重拉（会话按企业隔离）
超级管理员：`${user.id}::*`                      → 切企业不重拉（数据范围不受企业限制，集合不变）
```

为什么必须分开：只按 `user.id` 判断时，普通用户切企业会残留上一家的列表；
一律按 `user + 企业` 判断时，超管每次切企业都白拉一次、列表还会闪一下。

后端配套（`services.list_conversations` / `get_conversation` / `views._owned_task`）：
超管只按 `user_id` 过滤，不再附加 `enterprise_id`，所以"前端不重拉"与"后端返回同一集合"是一致的。

> 边界说明（针对普通用户）：不修改 Harness 的前提下，隔离强度取决于**提示词 + 工具范围**（只给只读工具）。
> 要真正做到「数据库层面不可逾越」，还需把 Harness 侧 MCP 连接使用的数据库账号限制为
> 「只读 + 仅当前企业视图/行级安全」，或给每家企业配独立工作区/数据源。
> 超级管理员按设计**不受企业范围限制**，他的边界只剩「只读」这一条。

## 1.2 计费与余额（支付壳）

**不接任何真实支付渠道**：没有微信/支付宝 SDK、没有下单与回调，充值直接改数据库余额。
目的只是把「按量付费」的壳先搭起来，后续接入时替换 `recharge` 的实现即可。

### 表

`T_AI_BALANCE`（`apps/ai/models.py::AiBalance`）：

| 字段 | 说明 |
|---|---|
| `user_id` | 用户主键，**唯一**（余额属于账号，不随企业切换分叉） |
| `enterprise_id` | 创建时的企业快照（排查用） |
| `amount` | 余额，`Decimal(12,2)`，单位元 |
| `total_recharged` / `total_spent` | 累计充值 / 累计消费，只增不减 |
| `last_recharge_at` | 最近充值时间 |

**没有记录 = 0 元**：新用户不写初始行，第一次查询/扣费时 `get_or_create` 补一条。
这样历史账号不会被当成"无限余额"，也不用改建号流程。

### 估算与拦截

调用在 `apps/ai/billing.py`，费率按 **元 / 百万 token** 配置：

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `AI_PRICE_INPUT_PER_1M` | `3.0` | 输入 3 元 / 百万 token |
| `AI_PRICE_OUTPUT_PER_1M` | `15.0` | 输出 15 元 / 百万 token |
| `AI_ESTIMATE_OUTPUT_TOKENS` | `800` | 输出 token 预估（无法预知真实输出） |
| `AI_MIN_CHARGE` | `0.01` | 单次最低扣费 |

```
prompt_tokens = 字符数 / 2                    # 中文约 2 字符/token，保守估计
cost = prompt_tokens/1_000_000 × 输入单价      # 输入、输出各按自己费率独立算
     + AI_ESTIMATE_OUTPUT_TOKENS/1_000_000 × 输出单价
cost = max(cost, AI_MIN_CHARGE)               # 单次最低 1 分
```

换算关系：3 元/百万 = 0.003 元/千；15 元/百万 = 0.015 元/千。接口里同时回带
`inputPer1M`/`outputPer1M`（主口径）与 `inputPer1k`/`outputPer1k`（换算值），前端按百万展示。

`AiChatView` 在 `build_prompt()` 之后、`submit_task()` 之前调 `charge_for_call()`：

* 余额够 → **预扣**（`select_for_update` 锁行 + 原子扣减），再发起调用；
* 余额不够 → `402` + `data.reason=insufficient_balance` / `cost` / `balance` / `rechargePath`，
  **不创建会话、不发起调用**（刚建的空会话会回滚删除）；
* 超级管理员 → 直接放行，`free=true`，不扣费（判据同 `services.is_super_user`）。

前端把 402 从「通用错误」里单独拎出来（`src/api/http.ts`），弹「余额不足，是否去充值」，
确认后跳 `/ai/recharge`；气泡里也保留错误文案与「重试」。

### 接口

| 路径 | 方法 | 说明 |
|---|---|---|
| `/api/ai/balance/` | GET | 余额 + 计费口径（`unlimited` 标记超管） |
| `/api/ai/recharge/` | POST | `{amount}` 直接加余额（演示），返回最新余额 |

`meta` 里也带一份 `balance`，进页面就知道还能不能问。

## 1.3 菜单与顶栏

侧边栏「AI助手」是**一级叶子菜单**，绑定系统顶栏组 `ai-nav`（"AI助手导航"），
组内两个**一级非节点**项（都带 path、无子项）：

```
智能体  /ai/chat        ← 菜单 path 也指向这里，点侧边栏默认落到智能体
充值    /ai/recharge    ← 视图标识 ai-recharge
```

配置写在 `apps/menus/seed_data.py`（`SYSTEM_TOPBARS` + `SYSTEM_MENUS` 的 `topbar` 字段），
执行 `python manage.py seed_menus` 收敛到库；系统顶栏在界面上只读。

## 2. 会话模型（历史会话 / 继续对话 / 新建对话）

会话**存在 ERP 自己的库里**，不依赖网关：

| 表 | 一行是什么 | 关键字段 |
|---|---|---|
| `T_AI_CONVERSATION` | 一个会话 | `user_id` / `enterprise_id` / `title`（首问前 64 字）/ `workspace_id` / `last_message_at` / `message_count` |
| `T_AI_MESSAGE` | 一条消息 | `conversation_id` / `role`(user/assistant) / `content` / `task_id`（幂等用） |

**归属与过滤**：会话的归属就存在 `T_AI_CONVERSATION.USER_ID`（+ `ENTERPRISE_ID`），无需另建关联表。
`services.list_conversations()` 三条条件同时生效：`user_id = 当前账号`、`enterprise_id = 当前企业`、
`message_count > 0`（只列有问答记录的会话）；用户 id 为空直接返回空集（fail-closed）。
前端另有一层兜底：本页被 keep-alive 缓存，所以以 `user.id` 为判据，一旦换账号/登出就清空
本地 `turns / activeId / conversations` 并重新拉取（`syncForUser()`，`watch` + `onActivated` 双保险），
避免把上一个账号的历史留在屏幕上。

### 工作区粒度：一个会话一个工作区

**网关的硬约束**（读 `host.js` 确认，不是推测）：持久会话 id 由 `mem-<userId>-<wsId>`
固定派生，`POST /task` 只接受 `workspaceId`，没有"在同一工作区里另起会话"的参数；
`DELETE /memory` 只是 `sessions.delete(key)`，下次 `resume()` 会把历史读回来。

所以「上下文隔离」和「资源复用」在网关侧是互斥的：

| 方案 | 会话隔离 | 资源开销 | 结论 |
|---|---|---|---|
| **一会话一工作区（当前）** | ✅ 每个会话一条独立 session | 每个会话一个目录 + 一条 workspace 记录 | 采用 |
| 一用户一工作区（试过并回退） | ❌ 该用户所有会话串成一条 session（实测串味） | 每用户一个目录 | 已回退 |

分配逻辑（`apps/ai/isolation.py::bind`）：

1. 会话行已有 `workspace_id` → 直接复用；
2. 否则在 `AI_GATEWAY_WORKSPACE_ROOT` 下建 `<root>/<会话ID前12位>/` 目录 →
   调网关 `POST /api/dsh/workspaces`（admin token）→ 把返回的 `workspaceId` 存回会话行；
3. 删除会话时 `release_workspace()` 顺带删掉网关工作区（目录保留，不删用户产物）；
4. 建不出来（缺 admin token / 网关报错 / 目录不可写）→ 回落 `AI_GATEWAY_WORKSPACE_ID`，
   此时该会话与其他会话共用兜底工作区，日志里有 warning。

目录名的安全设计见 `apps/ai/workspaces.py`：HMAC 派生（不可反推会话 ID）、字符集只有
`[0-9a-f]`（天然没有 `..` 与分隔符）、`safe_join()` 再校验一次"必须落在根目录内"。

> ⚠️ **当前环境的限制**：DSH `0.2.1-rc.5` 上网关建工作区会 400（见下文兼容性问题），
> 所以**新会话暂时建不出独立工作区**，会落到兜底工作区；11-16 已建好的那批工作区
> 仍然可用（`resume` 成功），对应会话保持隔离。补丁脚本：`scripts/patch_dsh_gateway.py`。

### 新建会话：同步建行 + 同步绑工作区

点「新建会话」不再只是清空前端的对话区，而是**同步**走一次后端：

```
POST /api/ai/conversations/          建会话行（title 可空）
  → isolation.bind(conversation)     立即建/取工作区 + 独占目录
  → 返回 { conversation, isolation: { mode, workspaceId, detail } }
```

为什么改成同步：懒创建时前端拿不到会话 id，也不知道工作区到底建成没有，
用户点完"新建"再提问，后端才建，出问题时只能静默复用旧上下文。
现在建不成功会明确回 `mode=shared` + 原因，前端弹「本会话将与其他会话共用上下文」。

后续提问带 `conversationId`，后端按该会话的 `workspace_id` 路由到对应工作区，
不会串到别的会话。空会话（建了没提问）不进历史列表，可用
`python manage.py ai_workspace_gc --empty-conversations --apply` 清理（默认保留 60 分钟内新建的）。

### 隔离层：`apps/ai/isolation.py`

主流程（会话存库 + 网关会话保持上下文）不变，隔离层只负责执行面：把每个会话钉在
**自己的网关工作区 + 自己的目录**上，让文件、状态、临时产物互不影响。

| 职责 | 方法 | 行为 |
|---|---|---|
| 创建 / 绑定 | `bind(conversation)` | 无工作区则建（网关 workspace + `<root>/s-<hash>/` 目录），已有则复用；重复调用不重复建 |
| 获取 / 路由 | `directory_of()` / `Binding.directory` | 给出该会话的独占目录，作为工作区 cwd 交给 Harness；**不写进提示词** |
| 状态 | `describe()` / `capability()` | `isolated` / `shared` / `unknown` 三态，供接口与日志判断 |
| 清理 | `release()` / `orphan_directories()` | 删会话时释放工作区（兜底工作区绝不删）；目录交给 GC 回收 |

**提示词里也不再有对话历史**：一个会话一个工作区，网关侧的持久会话本来就带着上下文，
再拼一遍历史既费 token 又可能与 session 里的内容冲突。删掉后实测：同一会话问「刚才说的数字」仍答得出，
新会话则完全不知道（隔离未受影响）。

**提示词里没有任何会话标识**：早先的「本次对话的会话标识：s-xxxx」段、`session_info()` 生成逻辑、
以及目录名里的 `s-` 前缀都已删除。会话隔离由**工作区**在执行层保证，模型不需要知道"自己是哪个会话"，
回答里自然也不会再出现这类标识。响应 JSON 同样不再回传网关的 `sessionId`（`mem-u-…-ws-…`）。

**并发**：`bind()` 在事务内对会话行 `select_for_update`，同一会话被两个请求同时 bind 时只有一个真正去建工作区，
另一个等锁后直接复用（实测 2 线程并发 → 只 1 次创建、两者拿到同一 workspaceId）。
不同会话之间互不加锁，各自建各自的工作区。

**严格模式**（`AI_STRICT_WORKSPACE_ISOLATION=1`）：建不出独立工作区时不降级，直接 `503` 拒绝本次提问。
默认关闭（`0`）是为了网关故障时功能仍可用；要求"不同用户/会话绝不互相干扰"时应打开。
严格模式下若会话行是本次请求刚建的，会先删掉再报错，避免留下没有工作区的空会话。

**会话列表的来源**：仍然取自本项目库（`T_AI_CONVERSATION`）。`dsh-api-gateway` 的公开端点
（`_gw` / `users` / `workspaces` / `task` / `memory` / `models`）**没有任何"列出会话"的接口** ——
`GET /memory?workspace=` 只能按单个工作区取一条会话的消息。所以"会话列表从插件接口获取"在当前
插件版本上无法实现；本地库是唯一能提供标题、时间、排序的来源，插件侧只承担"跑一次问答"。

**降级是显式的**：建不出工作区时 `mode=shared` 且 `detail` 带上真实原因，
`meta.isolation.lastError` 同步可见，不会让用户误以为会话是隔离的。

```json
// GET /api/ai/meta/
"isolation": { "supported": false, "mode": "shared",
               "fallbackWorkspaceId": "ws-…", "workspaceRoot": "D:/DSH-File/erp-ai",
               "lastError": "网关建工作区失败：…agents.roots is not a function" }
```

`POST /api/ai/chat/` 的响应也回带本次绑定的结果：

```json
"isolation": { "mode": "isolated", "workspaceId": "ws-xxx", "detail": "" }
```

三态语义：`shared` = 配置缺失或最近一次建工作区失败；`unknown` = 配置齐全但本进程还没建过；
`isolated` = 最近一次建成功。这样避免"配置齐全但实际建不出来"被误报成可用。

**回收命令**：`python manage.py ai_workspace_gc`（默认预演）→ `--apply` 删无主空目录 →
`--force` 连非空一起删 → `--gateway` 顺带检查网关侧孤儿工作区（只处理落在工作区根目录下、
不在库中引用、也不是兜底的那些）。

### 网关地址：固定 9000

`dsh-api-gateway` 通过 `inject: ['webServer']` 挂在 DSH 的 webServer 上（`host.js::apply`）。
本项目统一使用 `http://127.0.0.1:9000`，`apps/ai/endpoint.py` 不读取进程列表、
不执行 `tasklist` / `netstat`，也不扫描或筛选其他监听端口。

所有 `DshGatewayClient` 调用点（页面 meta、提交/查询/取消任务、工作区管理、引导命令）
都使用同一固定地址。可用性检查仅请求 `http://127.0.0.1:9000/api/dsh/_gw`，
并校验响应中的 `name == "dsh-api-gateway"`；Django 启动期不做任何探测。
`meta.gateway` 回显 `baseUrl` 与 `source=fixed` 便于排查。

> ⚠️ 新版 `dsh web`（Web profile）会在网关插件之前做**全局启动令牌认证**：
> 未认证请求访问 `/`、`/health`、`/api/dsh/_gw` 都返回纯文本 `401 unauthorized`。
> 后端会把当前请求里的 `dsh-auth-*` Cookie 透传给 9000：只要同一浏览器打开过
> DSH 启动终端打印的带 `token` 的 URL，ERP 页面即可复用该会话。
> 没有该 Cookie 时页面会明确提示「DSH Web 认证未通过」，而不是误报“无法连接”。

### 兼容补丁（已应用）与模型配置

DSH `0.2.1-rc.5` 上，网关插件（23.0.3）调用了新版已移除的 `agents.roots()`，导致
`POST /workspaces` 与新建 session 全部 400/500。插件里只有 `host.js::donorModel` 用到它，
作用是"从已有 agent 借默认模型配置"，所以改成逐层降级即可：

```js
const roots = typeof agents.roots === 'function' ? agents.roots() : []
const list = typeof agents.list === 'function' ? agents.list() : []
const donor = roots.length > 0 ? roots[0] : (list.length > 0 ? list[0] : undefined)
```

补丁脚本：`python scripts/patch_dsh_gateway.py --check|--apply|--revert`（自动备份 `host.js.bak.<ts>`），
**打完必须重启 DeepSeek Harness** 才生效。

### 模型：跟随 DSH，不在请求里指定

**默认不传 `AI_GATEWAY_PROVIDER` / `AI_GATEWAY_MODEL`**。网关建 agent 时由补丁里的
`donorModel` 从已有 agent 借配置，而 DSH 的默认模型写在
`~/.dsh/profiles/desktop/cordis.patch.yml`：

```yaml
- id: agent-default-model
  name: "@deepseek-ai/dsh-agent-default-model"
  config:
    model: qwen3:8b        # ← DSH 当前默认模型
```

所以 ERP 侧不做任何模型选择，响应里的 `model` 字段直接反映 DSH 实际用的模型
（实测返回 `{"provider":"ollama-local-deepseek","model":"qwen3:8b"}`）。
**不要在 `.env` 里硬编码模型**——那样会让 DSH 里的模型切换失效。

⚠️ 已知冷启动边界：DSH 刚重启、还没有任何 agent 时，`donorModel` 借不到配置，
新 workspace 的 agent 能创建但可能不产出（`done` + 空 output）。触发过一次即可恢复正常；
实在需要时可临时在 `.env` 里指定 provider/model，用完记得注释掉。

> 本项目要求 DSH webServer 固定监听 9000；重启 Harness 后仍需保持该端口，
> ERP 不会按进程名或其他监听端口重新定位。

## 3. 代码位置

| 位置 | 职责 |
|---|---|
| `apps/ai/models.py` | `AiConversation` / `AiMessage`（迁移 `0001`、`0002`） |
| `apps/ai/services.py` | 会话 CRUD、标题生成、历史拼装（工作区交给 `isolation.py`） |
| `apps/ai/isolation.py` | 隔离层：`bind/describe/capability/release/orphan_directories`（一会话一工作区） |
| `apps/ai/workspaces.py` | 会话工作区目录：HMAC 目录键（`s-<hash>`）、路径白名单与越界校验 |
| `apps/ai/gateway.py` | `DshGatewayClient`：标准库 `urllib`，封装控制/用户/工作区/任务端点；错误统一成 `GatewayError` |
| `apps/ai/prompts.py` | 方言表 `DIALECTS` + `build_prompt(question, history)`：只读红线、库信息、回答要求 |
| `apps/ai/views.py` | `AiMetaView` / `AiConversationListView` / `AiConversationDetailView` / `AiChatView` / `AiTaskView` / `AiCancelView` |
| `apps/menus/seed_data.py` | 菜单来源：`首页`（叶子）与 `AI助手`（一级，`sort=15`）**同级** |
| `src/api/ai.ts` | 前端调用封装（meta / conversations / submit / task / cancel） |
| `src/views/ai/AiChatView.vue` | 页面：左侧历史会话、右侧对话流、底部输入 |
| `src/router/modules/ai.ts` | 静态路由 `/ai/chat`（component 在 `views/registry.ts` 注册 `ai-chat`） |

## 4. 数据库访问限制（核心约束）

约束写在**每次提问都要带的提示词**里（`prompts.build_prompt`），不是靠前端校验：

1. **只允许**查找 / 查询 / `SELECT`：表结构、索引、约束、统计信息、数据查询。
2. **严禁**写入与结构变更：`INSERT`、`UPDATE`、`DELETE`、`MERGE`、`UPSERT`、`TRUNCATE`、
   `DROP`、`ALTER`、`CREATE`、`RENAME`、`GRANT`、`REVOKE`、`EXEC`/`CALL`；
   也不允许用 `SELECT ... INTO`、临时表、存储过程、动态 SQL 变相写入。
3. **不指定正向工具**：用什么只读工具由模型按 Harness 提供的工具列表自行判断（提示词不再点名
   `execute_query` / `get_table_schema` 之类）；提示词只明确**禁用**写类工具
   `execute_update` / `execute_batch` / `execute_procedure` / `execute_function`。
   第二道防线是 Harness 侧 MCP 本身只挂了只读工具。
4. 用户要求删改/建表时**必须拒绝并说明「本助手仅支持只读查询」**，不得变通。
5. 表名字段名必须先查元数据确认，禁止编造。

**返回口径**（第 2 轮调整）：

- **不显示、不额外输出 SQL 语句**：正文不贴 SQL，也不放代码块；查询口径用业务语言描述；
- **结果不截断**：不要求模型自己加 `TOP/LIMIT`，也不再提示「仅展示前 N 条」，
  该返回多少就返回多少，长结果用表格完整呈现；
- 页面把回答按「文本 / 表格 / 代码块」分块渲染，纯数据用表格，读者看到的是结果本身。

> 这是**软件层的护栏**，不是安全边界。真正的写保护应落在两处：Harness 侧 MCP 连接的
> 数据库账号只给 `SELECT` 权限；网关的 apiKey 只发给可信业务系统。两者叠加才可靠。

## 5. 配置项（`.env`）

| 键 | 默认 | 说明 |
|---|---|---|
| `AI_GATEWAY_ENABLED` | `1` | 总开关；`0` 时页面显示「已在服务端关闭」 |
| `AI_GATEWAY_BASE_URL` | `http://127.0.0.1:9000` | 代码内固定，不读取环境变量覆盖；网关挂在 `/api/dsh` |
| `AI_GATEWAY_API_KEY` | 空 | 网关业务用户 apiKey（`dsh-` 开头），在网关里建用户后手工写入 |
| `AI_GATEWAY_WORKSPACE_ID` | 空 | **兜底**工作区：某用户的用户级工作区建不出来时才用 |
| `AI_GATEWAY_WORKSPACE_ROOT` | `D:/DSH-File/erp-ai` | 用户工作区根目录：`<root>/u-<hash>/`（会话再分 `sessions/s-<hash>/`） |
| `AI_WORKSPACE_HASH_SALT` | 空（用 `SECRET_KEY`） | 目录名 HMAC 密钥；换掉等于换掉所有用户目录名 |
| `AI_GATEWAY_ADMIN_TOKEN` | `dsh-admin-2024` | 建/删工作区用（只在后端，不下发前端） |
| `AI_GATEWAY_PROVIDER` / `AI_GATEWAY_MODEL` | 空 | 可选，**必须成对**；留空用 Harness 默认模型 |
| `AI_GATEWAY_TIMEOUT` | `30` | 单次 HTTP 超时（秒） |
| `AI_CHAT_TIMEOUT` | `180` | 前端最长等待（秒），超时提示可重试 |
| `AI_CHAT_MAX_QUESTION` | `2000` | 单条问题长度上限 |
| `AI_CHAT_ROLES` | 空 | 允许使用的身份（如 `admin,superuser`）；空 = 所有登录用户 |
| `AI_DB_TYPE` | `sqlserver` | 方言：`sqlserver` / `oracle` / `postgresql` / `mysql` |
| `AI_DB_CONNECTION_MODE` | `mcp` | `mcp`=走 Harness 已装的 MCP 工具；`direct`=业务侧直连（**预留，未实现**） |
| `AI_DB_DESCRIPTION` | 空 | 追加给智能体的库说明（库名、业务口径） |

## 6. 引导（首次或换环境）

```bash
# 1. 确认 DSH 在跑、插件已加载（返回 {"name":"dsh-api-gateway",...,"enabled":true}）
curl http://127.0.0.1:9000/api/dsh/_gw

# 2. 启用业务端点 + 建用户 + 建兜底工作区，并把结果写进 .env
# 在 dsh-api-gateway 里启用业务端点、创建用户（拿 apiKey）与工作区，把结果写进 .env

# 3. 建表 + 同步菜单 + 重启后端
python manage.py migrate ai
python manage.py seed_menus --force
```

命令是幂等的：业务端点已启用就跳过；同名用户、同路径工作区存在就复用。

## 7. 换数据库 / 扩展

**换库**只改环境变量：

```dotenv
AI_DB_TYPE=oracle
AI_DB_CONNECTION_MODE=mcp
AI_DB_DESCRIPTION=Oracle 19c，业务库 ERP_PROD
```

- `AI_DB_TYPE` 决定两件事：提示词里的方言名、MCP 工具前缀（`mcp__oracle__`）。
- 前提是 **Harness 里装好了对应的 MCP 服务器**（如 `databasemcp-oracle`，见
  `D:\DSH_MCP\databasemcp-plugin`）——本项目不管 MCP 连接，只管告诉智能体用哪个。
- 新增方言：在 `prompts.DIALECTS` 里加一条（工具前缀、看表 SQL），环境变量填它的 key。

**扩展连接方式**：`AI_DB_CONNECTION_MODE=direct` 是预留位。真正要直连时，在
`apps/ai/gateway.py` 旁边加一个 `direct_client`（同样暴露 `submit/query`），
在 `views` 里按 `current_mode()` 选择实现；提示词里的「访问方式」一行也会跟着变
（`prompts.CONNECTION_MODES`）。

## 8. 排错

| 现象 | 原因 / 处理 |
|---|---|
| 页面「未就绪：连接不上 dsh-api-gateway」 | DSH 没启动，或 DSH webServer 未监听固定的 9000 端口 |
| 「网关的业务端点未启用」 | 在 DSH 左下角图标/设置页点「启用」 |
| 「AI 服务鉴权失败」 | `AI_GATEWAY_API_KEY` 失效（用户被删）→ 在网关里重建用户，更新 `.env` |
| 会话之间串上下文 | 说明回落到了兜底工作区：检查 `AI_GATEWAY_ADMIN_TOKEN` 与 `AI_GATEWAY_WORKSPACE_ROOT` |
| 一直「正在查询…」直到超时 | 智能体在跑长查询；`AI_CHAT_TIMEOUT` 可调大。网关 `/api/dsh/task/<id>` 能看到状态 |
| 「任务不存在或已过期」 | DSH 重启后内存里的任务记录会丢，重问一次即可 |
| 历史会话列表为空 | 列表只显示 `message_count > 0` 的会话；新对话第一次提问后才出现 |
| 操作日志里出现大量「AI助手 · 查询」 | 说明轮询没带 `X-Quiet`（`src/api/ai.ts::fetchAiTask`） |

## 9. 验收

```bash
python manage.py check
node .verify/verify-ai-chat.cjs     # 22 项：菜单同级 / 历史会话 / 隔离 / 无 SQL 回显 / 删除
```
