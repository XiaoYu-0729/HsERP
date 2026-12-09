# Vue3ERPFrame · 前端（HsERP）

Vue 3 + Vite + TypeScript + Element Plus + Pinia 的后台管理系统模板，
与 `D:\PyCharm\PythonProject\Django\DjangoERPFrame`（Django + SQL Server）以前后端分离方式协作。

菜单、顶栏、标签页全部由后端配置驱动：**加一个页面不用改路由文件**，在菜单管理里配好路径与视图标识即可。

---

## 1. 功能对照表

| 需求 | 实现位置 |
|---|---|
| ① 菜单可自定义、自定义路由、最多三级 | `views/system/MenuManageView.vue`（侧边栏管理）+ `components/menu/MenuDialog.vue`；层级校验在后端 `menus/services.py` |
| ② 每个菜单可配置是否启用顶栏，切换菜单同步变化 | `Menu.topbar_enabled/topbar_id` → `layouts/AppTopbar.vue` 按当前路由推导顶栏 |
| ②-2 系统/自定义两套「侧边栏↔顶栏」各自独立 | 后端 `menus/channels.py`（唯一配对规则）+ `bootstrap.channels` 分桶；前端 `stores/menu.ts::topbarOf()` 按节点 `scope` 取同桶顶栏 |
| ③ 一页一标签，点菜单跳到默认路径 | `stores/tabs.ts` + `layouts/TabsBar.vue`；`defaultPath` 由后端算（分组节点落到第一个子菜单） |
| ④ 系统菜单只读、可查看 | `MenuTable.vue` 的 `readonly` 模式 + 后端 `Forbidden` 双保险 |
| ⑤ 自定义菜单绑定顶栏、可查看顶栏内容 | `MenuDialog.vue` 绑定；`components/topbar/TopbarPreviewDrawer.vue` 查看导航项 |
| ⑤' 菜单管理页内切换「侧边栏管理 / 顶栏管理」 | 由顶栏「菜单管理导航」的一级项完成（`?view=` 区分两台页面）；页面内不再有第二排顶栏 |
| ⑤-2 顶栏导航最多三级（一/二/三级，悬浮下拉） | 后端 `TopBarItem.parent/level` + `layouts/AppTopbar.vue` 递归渲染；编辑器 `TopbarDialog.vue` |
| ⑤-3 侧边栏页签改名「自定义侧边栏 / 系统侧边栏」 | `MenuManageView.vue` 两个 el-tab-pane；`menu_type` 的中文标签同步 |
| ⑥ JWT 双令牌（5 分钟 / Cookie / 7 天免登录 / 轮换） | `api/http.ts` 单飞刷新 + 后端 `accounts/tokens.py`；登录页「7 天免登录」开关 |
| ⑧ 企业基本信息（下拉选机构、档案维护、切换企业） | `views/system/EnterpriseView.vue`、`api/enterprise.ts` |
| ⑨ 部门管理（数据源 `dbo.department`，列表 + 新增/编辑/删除） | `views/system/DepartmentManageView.vue`、`api/department.ts` |
| ⑩ 无可见菜单提示页（角色把菜单过滤空时） | `views/system/EmptyMenuView.vue` |
| ⑦ 登录（验证码）+ 建号（仅管理员，抽屉表单）+ 三级角色 + 菜单管理 | `views/auth/LoginView.vue`、`components/user/UserCreateDrawer.vue`、`views/system/UserManageView.vue`、`views/system/MenuManageView.vue` |

## 2. 目录结构

```
Vue3ERPFrame/
├─ index.html
├─ vite.config.ts                # /api 代理到 Django，开发期同源（Cookie 无需 SameSite=None）
├─ .env.development / .env.production
├─ scripts/
│  └─ e2e_proxy_check.py         # 经 Vite 代理的端到端接口验证（12 项）
└─ src/
   ├─ main.ts                    # 注册 Element Plus（含全部图标）、全局 401 兜底
   ├─ App.vue
   ├─ api/
   │  ├─ http.ts                 # ★ axios 封装：响应信封、401 单飞刷新、失败兜底
   │  ├─ auth.ts                 # 验证码/登录/登出/改密（注册已迁移到 user.ts）
   │  ├─ menu.ts                 # 菜单树、菜单增删改、顶栏与导航项
   │  ├─ enterprise.ts           # 企业信息：列表/CRUD/切换企业
   │  ├─ system.ts               # 工作台统计
   │  └─ user.ts                 # 用户列表/角色/状态/重置密码
   ├─ stores/
   │  ├─ user.ts                 # 用户与权限
   │  ├─ menu.ts                 # 侧边栏树 + 顶栏按通道分桶、面包屑、界面折叠状态
   │  └─ tabs.ts                 # 标签页（sessionStorage 持久化）
   ├─ router/
   │  ├─ routes.ts               # 静态路由只放内置页面，其余交给 MenuResolverView
   │  ├─ guard.ts                # 登录态恢复、bootstrap、角色校验、标签页联动
   │  └─ index.ts
   ├─ layouts/
   │  ├─ AppLayout.vue           # 头 + 侧边栏 + 标签 + 顶栏 + 内容
   │  ├─ AppHeader.vue           # logo、折叠、面包屑、角色、用户菜单
   │  ├─ AppSidebar.vue          # el-menu 外壳，自动展开当前页各级父节点
   │  ├─ SidebarItem.vue         # ★ 递归渲染三级菜单，分组标题也可点击跳转
   │  ├─ TabsBar.vue             # 标签页 + 关闭其他/全部
   │  └─ AppTopbar.vue           # ★ 动态顶栏
   ├─ components/
   │  ├─ menu/MenuTable.vue      # 菜单树表格（自定义/系统共用，readonly 切换）
   │  ├─ menu/MenuDialog.vue     # 新增/编辑/查看菜单，含图标选择、顶栏绑定
   │  ├─ topbar/TopbarPanel.vue # ★ 顶栏管理面板：自定义顶栏（可编辑）/ 系统顶栏（只读可见），两页签共用同一张表
   │  ├─ topbar/TopbarDialog.vue # 顶栏基本信息 + 导航项编辑器
   │  └─ topbar/TopbarPreviewDrawer.vue
   ├─ composables/useMenuNav.ts  # 菜单/顶栏跳转（含外链新窗口）
   ├─ views/
   │  ├─ auth/LoginView.vue      # 验证码、7 天免登录、失败自动换码
   │  ├─ components/user/UserCreateDrawer.vue        # 新增用户抽屉（原注册页表单）
   │  ├─ components/enterprise/EnterpriseFormDrawer.vue  # 添加/编辑企业抽屉
   │  ├─ dashboard/DashboardView.vue
   │  ├─ system/MenuManageView.vue   # 两个顶栏：侧边栏管理（原菜单管理）/ 顶栏管理（唯一入口，无独立路由）
   │  ├─ system/EnterpriseView.vue   # 企业基本信息：超管=列表+搜索 / 管理员=所属企业详情+编辑
   │  ├─ system/DepartmentManageView.vue  # 部门管理：数据源 dbo.department（34 列）
   │  ├─ system/UserManageView.vue
   │  ├─ user/ProfileView.vue    # 资料 + 改密 + 令牌策略说明
   │  ├─ demo/FormDemoView.vue   # 演示：表单
   │  ├─ demo/TableDemoView.vue  # 演示：表格（keep-alive 保留筛选）
   │  ├─ demo/PlaceholderView.vue
   │  ├─ MenuResolverView.vue    # ★ 自定义路由兜底：组件 / iframe / 占位 / 404
   │  ├─ NotFoundView.vue / ForbiddenView.vue
   │  └─ registry.ts             # ★ 视图标识注册表
   ├─ utils/                     # token、图标校验
   ├─ types/index.ts             # 与后端驼峰字段对齐的类型
   └─ styles/index.css           # 设计变量 + 基础样式
```

## 3. 启动

```bash
cd D:\MyNode\Vue3ERPFrame
npm install
npm run dev          # http://127.0.0.1:5173
```

前置：后端已在 `127.0.0.1:8000` 启动（见 DjangoERPFrame/README.md）。

演示账号：`admin / Admin123456`（超级用户）、`demo / Demo123456`（普通用户）。

其他命令：

```bash
npm run build        # 产物在 dist/
npm run type-check   # vue-tsc 类型检查
python scripts/e2e_proxy_check.py   # 经代理验证登录/刷新/登出（需两个服务都已启动）
```

## 3.1 系统名称与抽屉表单规范

**系统名称**统一由 `src/config.ts` 的 `APP_NAME` 提供（值取 `.env` 的 `VITE_APP_TITLE=HsERP`），
顶部品牌区、登录页、浏览器标题、工作台欢迎语都引用它，改名字只改一处 + `.env`。

**抽屉表单**（`添加企业` / `新增用户`）共用 `src/styles/index.css` 里的这套类：

| 类名 | 作用 |
|---|---|
| `.drawer-head` / `.drawer-title` / `.drawer-sub` | 自定义抽屉头（标题 + 说明） |
| `.drawer-form-grid` | 两列栅格，**每行最多两个字段** |
| `.span-2` | 加在 `el-form-item` 上让该字段占满整行 |
| `.drawer-footer` | 右对齐的底部操作区 |

统一样式：`size="660px"`、`label-position="top"`、`close-on-click-modal="false"`、`destroy-on-close`。

## 4. 三个关键机制

### 4.1 自定义路由：一条兜底路由 + 视图注册表

静态路由只声明内置页面，其余路径命中 `:pathMatch(.*)*` → `MenuResolverView`：

```
URL ──► 菜单表里按 path 找到节点
        ├─ external=true      → <iframe src=...>（外链在应用内打开）
        ├─ component='demo-form' → 从 registry.ts 取组件异步渲染
        ├─ 有菜单无组件        → PlaceholderView（提示怎么补页面）
        └─ 无菜单              → 404
```

新增一个页面的步骤：写组件 → `registry.ts` 注册 key → 菜单管理里填同一个 key。
**不需要动 `router/routes.ts`**，三级、十级路径都无所谓。

### 4.2 顶栏跟随菜单（双通道）

顶栏不是全局状态，而是**从当前路由推导**：

```
route.path
  → menuStore.nodeByPath[path]            # 拿到菜单节点（后端已判好「自己是否启用/绑了顶栏组」）
  → node.scope                            # system / custom：节点属于哪条通道
  → menuStore.channels[scope].topbars[topbarId]
  → topbar.items
```

侧边栏与顶栏是**成对**的两套（系统侧边栏↔系统顶栏、自定义侧边栏↔自定义顶栏）：

| 通道 | 侧边栏 | 顶栏 | 数据来源 |
|---|---|---|---|
| `system` | 系统侧边栏 | 系统顶栏（`is_system`） | 后端 seed，只读 |
| `custom` | 自定义侧边栏 | 自定义顶栏 | 用户在「菜单管理」里增删改 |

后端按通道分桶下发 `bootstrap.channels[scope].topbars`，前端只在**节点所在通道**的桶里找顶栏
（`menuStore.topbarOf(path)`），所以两套逻辑天然互不干扰，切换菜单时各取各的。
菜单改绑顶栏时也只能选同通道的顶栏（后端 `channels.ensure_binding` 拦 400，前端下拉已过滤）。

所以点菜单、点标签、直接输 URL、F5 刷新，四种入口的顶栏都一致，不存在"切了标签顶栏没变"的时序问题。
当前菜单没启用顶栏时（例如工作台、用户管理），顶栏整条不渲染——顶栏与侧边栏是两件独立的事，
有没有顶栏、内容是什么，完全由该菜单的配置决定。

> 排查「顶栏突然消失」：`AppTopbar` 的根节点是 `v-if="topbar && topbar.items.length"`，
> 只要顶栏的 `items` 为空，DOM 里连 `.app-topbar` 都没有（这与 `display:none` 是两回事，
> 别去查 z-index/overflow）。先看 `menuStore.channels[scope].topbars[id].items.length`。

**顶栏项可以直接控制页面状态**：顶栏项按「路径 + 查询串」判定选中与跳转
（`AppTopbar.targetKey()` / `useMenuNav.navigateToPath()` 用 `fullPath` 比较）。

系统顶栏「菜单管理导航」现在**只有两个一级项**（没有二级菜单），页面状态由一级项 + 页内页签组合：

| 顶栏一级项 | 点击进入 | 页内页签可再切到 |
|---|---|---|
| 侧边栏管理 | `/system/menu`（自定义侧边栏列表） | 系统侧边栏 → `/system/menu?type=system`（只读） |
| 顶栏管理 | `/system/menu?view=topbar`（自定义顶栏列表） | 系统顶栏 → `/system/menu?view=topbar&type=system`（只读） |

「自定义 / 系统」的切换由页面内的 `el-tabs` 负责，和 URL 上的 `?type=` 双向同步。

**顶栏组（管理侧叫法）**：一个顶栏组 = 一组横向导航（可多条导航项）+ **N 个关联菜单项**。
基数关系：

```
侧边栏菜单项  ──最多 1 个──▶  顶栏组        （Menu.topbar，单值）
顶栏组        ──N 个──────▶  侧边栏菜单项   （反查 Menu.topbar）
顶栏组        ──N 条──────▶  导航项         （TopBarItem，最多三级）
```

管理界面的文案统一用「顶栏组」：`顶栏组管理` / `自定义顶栏组` / `系统顶栏组` / `新增顶栏组`，
列表字段是「顶栏组名称 / 层级 / 导航项 / 关联菜单项」。新增/编辑弹窗里：

- 基本信息：顶栏组名称、顶栏组编码、**关联菜单项（多选）**、说明；
  「排序」已移除（顶栏组按创建时间排）；候选里只有同通道的**叶子**自定义菜单
  （分组节点不出现，已被其它组占用的项置灰）；
- 导航项：同一个弹窗里直接配置（层级/标题/路径/图标/操作），**没有「关联菜单」列**——
  关联关系在菜单侧（`Menu.topbar`），一个组可以挂多个菜单项。

**双向一致**：两个入口写的是同一份数据（`Menu.topbar`），没有需要同步的第二份字段：

| 入口 | 动作 | 结果 |
|---|---|---|
| 菜单弹窗「启用顶栏组 + 绑定顶栏组」 | 写 `Menu.topbar/topbar_enabled` | 顶栏组列表立刻能看到这个菜单项 |
| 顶栏组弹窗「关联菜单项」多选 | 增量 diff：新增的绑上、移除的解绑、未变的**不动** | 菜单表格的「顶栏组」列立刻更新 |
| 菜单侧关闭「启用顶栏组」 | 只改 `topbar_enabled`，**保留关联** | 该页面不展示顶栏；组侧仍列出它，再打开不用重选 |

节点（有子菜单的分组）的「启用顶栏组」开关在弹窗里是**禁用**的，并给出说明；
后端同样会拦（400），加子项时父菜单原有的顶栏会自动收掉。

**高亮判定（`AppTopbar.activeKeys`）是两级的**，否则会出现「同一路由换了查询参数，一级项就丢高亮」：

1. **精确命中**：`path + query` 与当前 URL 完全相同 → 该项及祖先链高亮（主路径）；
2. **作用域兜底**：一个都没精确命中时，按「pathname 相同 + 该项声明过的查询参数都成立」找一级项，
   取声明参数最多的一条（保证 `/system/menu` 与 `/system/menu?view=topbar` 不会同时亮）。

举例：`/system/menu?type=system` 时「侧边栏管理」（指向 `/system/menu`）自身不是精确命中，
靠第 2 条仍然高亮——点页内「系统侧边栏」页签、或手工带参数进来都不会掉高亮，
也不依赖是否存在二级菜单项。

顶栏项的三条渲染规则（`AppTopbar`）：

1. 有 `path` → 可点击（一级项即使带二级也可以点，点击进默认页、悬停展开二级）；
2. 无 `path` 但有子项 → 纯分组，只能展开；
3. 两者都没有 → **死节点，不渲染**（库里改坏的数据不会变成一个点不动的空按钮）。

页面里只有**一块**面板：页头（标题 + 统计 + 刷新/新增）、页签、提示、列表之间没有卡片边框与外间距，
靠留白区分块（`MenuManageView` 的 `.panel` + 对 `TopbarPanel` 的 `:deep(.card)` 抹平）。
`view` / `type` 都由 `route.query` 驱动，页签与顶栏一级项改的都是同一个查询串（`router.replace`），
所以顶栏、页签、URL、刷新四种入口永远一致。

### 4.3 双令牌续期

```
请求 → 带 access_token
     ├─ code=200        → 返回
     ├─ code=401        → ensureRefreshed()（并发请求共享同一个 Promise）
     │                    ├─ 成功 → 换新 token 重放原请求（_retried 只重试一次）
     │                    └─ 失败 → 清状态 + 跳 /login?redirect=...
     └─ 其它 code       → ElMessage 提示 + reject
刷新接口只带 Cookie（HttpOnly），前端永远拿不到 refresh_token。
```

刷新失败即会话终结：后端 Redis 会话被销毁后，任何旧 refresh_token 都会被判 401。

### 4.4 侧边栏排序与序号

渲染顺序由后端决定，前端只按返回顺序渲染：

```
通道优先（system → custom） → sort → created_at
```

每个节点带 `orderKey`，**是层级路径编号**：

| 层级 | 编号 | 规则 |
|---|---|---|
| 一级 | `custom-1`、`custom-2` | 按通道分别从 1 开始（系统是 `system-`） |
| 二级 | `custom-1-1`、`custom-1-2`、`custom-2-1` | 父编号 + 同级序号，**每个父级各自从 1 开始** |
| 三级 | `custom-1-1-1` | 逐层拼接 |

`AppSidebar` / `SidebarItem` 的 `v-for :key` 用它，即便两条菜单 `sort` 相同也不会让虚拟 DOM
复用错乱、点到别的菜单上；`el-menu` 的 `index` 仍然是路由 path（高亮靠它匹配）。

侧边栏管理列表的「排序」列直接展示 `orderKey`（`system-*` 橙色、`custom-*` 蓝色）；
新增菜单时弹窗里的「排序」是**只读**的自动值（`custom-N` / `父编号-N`），不用手填，
后端按「同级末尾」落 `sort`。

### 4.5 后台表格：列与行高的统一约定

* **一段信息一列**：备注 / 编号 / 说明这类长文本独立成列，配 `show-overflow-tooltip`，
  不再压在名称下方做小字（名称列单行后行高才能压下来）；
* **统一默认尺寸 + 固定行高**：`styles/index.css` 里 `el-table` 字号 14px、单元格 `8px 0`、
  并给单元格固定 `height: 54px`；行内按钮/标签一律**不用 `size="small"`**，
  这样纯文本行与带按钮的行高度完全一致（54px），比之前的 32px 明显宽松；
* **单元格单行**：菜单表对 `.cell` 设 `white-space: nowrap`，名称列用 `inline-flex`
  （树形缩进占位元素是 inline-block，块级 flex 会被挤到第二行、把行高撑到 56px）；
* 顶栏组的 chips 用 `flex: none` + 不换行，避免被压缩后文字竖排换行；
* **侧边栏表不显示「类型」列**（当前页签「自定义 / 系统」已经表达了类型），
  分组节点的「顶栏组」列固定显示 `-`（节点不参与顶栏）；
* **多级菜单默认收起**：`MenuTable` 不再用 `default-expand-all`，点行首箭头才展开
  （验收脚本要用 `tr.getBoundingClientRect().height > 0` 过滤，收起时子行仍在 DOM 里但高度为 0）；
* **顶栏组表不显示「导航项」列**：导航项在「查看导航」抽屉里看。

### 4.6 企业隔离与「非管理员是否可见」

* 菜单弹窗里的「**非管理员是否可见**」对应后端 `Menu.visible`：关闭后普通用户看不到该菜单，
  管理员在管理页仍可见（否则改完自己就找不到了），保存后前端 `load()` 立即生效；
* 自定义菜单 / 自定义顶栏组都归属企业，管理员只能看到、改到自己企业的数据；
  系统菜单与系统顶栏组是全局的（`enterpriseId` 为空），由 seed 维护；
* **切换企业**：企业基本信息页「切换」→ 后端改 `User.enterprise_id` →
  前端 `menuStore.load(true)` 重拉 bootstrap、`tabs.closeAll()` 关掉别家企业的标签页、
  跳回工作台。切换后侧边栏内容与可编辑范围都变成新企业的。

### 4.7 侧边栏：收缩态与选中反馈

侧边栏（`layouts/AppSidebar.vue` + `SidebarItem.vue`）有两处容易踩的坑，已固化在样式里：

1. **收缩态图标居中**：`el-menu` 是按「面板宽 64px、图标 24px」预算内边距的（左右各 20px）。
   `.side-menu` 自身带了 8px 左右 padding，收缩后内容区只剩 48px，图标就被挤到右边（实测偏 8px）。
   所以收缩时：去掉菜单左右 padding、菜单项 padding 归零 + `justify-content: center`，
   并且**把 `#title` 外面的 `.el-menu-tooltip__trigger`（嵌套层级是 `width:100%`）也撑满居中**，
   否则它会把图标顶回左边（实测偏 20px）。标题文字与展开箭头在收缩态直接 `display:none`。
2. **二级菜单选中时一级分组要亮**：Element Plus 会自动给含当前子项的 `el-sub-menu` 加 `.is-active`，
   但默认只改文字颜色，看起来像「没选中」。这里给 `.el-sub-menu.is-active > .el-sub-menu__title`
   补了和叶子项同色系的渐变底色（比叶子项浅一档），并把 `:hover` 规则收窄到
   `:not(.is-active)`，避免鼠标划过当前项时高亮"闪没"。
3. **收缩态的浮层菜单**（`el-menu--popup`，teleport 到 body，scoped 样式够不着）：
   `AppSidebar` 给 `el-menu` 设了 `popper-class="side-menu-popup"`，在 `styles/index.css` 里给
   浮层选中项补了浅蓝底 + 主色文字，保证展开/收缩两种状态的选中反馈一致。

验收脚本：`.verify/verify-sidebar.cjs`（收缩态逐项量测图标偏差 ≤1px、分组高亮、浮层选中与跳转）。

## 5. 权限与界面差异

> 术语：**权限**（超级管理员/管理员/普通用户）= 能否进系统管理；**角色**（角色管理里自定义的岗位）
> 不参与鉴权，用户管理里的「角色」列/下拉来自那里，默认为空。
> **可见性只有一个来源：`Menu.visible`（「非管理员是否可见」）**
> * `visible=True`：普通用户可以看、可以进（还要再过一层角色白名单）；
> * `visible=False`：**仅管理员可见**，普通用户永远看不到、进不去，**角色授权也不能穿透**；
> * 父子联动：父节点不可见 ⇒ 所有子孙不可见（读时按祖先链判定，写时级联落库）。
>
> 角色的「可见菜单项」是**普通用户的侧边栏白名单**，只在上面这个可见集合内做减法：
> `指定菜单项` 按 `T_ROLE_MENU` 过滤（父分组自动补全）；`不限制`（默认）= 全部「非管理员可见」的菜单。
> 管理员/超管永远看全部，既不受 `visible` 约束，也不受角色白名单约束。
> 「工作台」「个人中心」对所有人固定可见：角色里置灰勾选、不能取消，后端保存时强制补齐。
>
> 「系统管理」整块是 `visible=False`，级联后其下所有页面（含部门管理、企业基本信息）对普通用户不可见，
> 因此也**不会出现在角色候选里**（候选只列非管理员可见的菜单）。

| 位置 | 超级管理员 | 管理员 | 普通用户 |
|---|---|---|---|
| 「系统管理」菜单分组 | 可见 | 可见 | **整块不下发（`visible=False` + 父子联动 + 空分组裁剪）** |
| 系统管理下各页面（菜单/用户/企业） | 可进入 | 可进入 | 路由 403 |
| 菜单管理「新增/编辑/删除」 | 显示 | 显示 | 页面不可达 |
| 系统菜单操作列 | 只读 | 只读 | 页面不可达 |
| 顶栏管理（菜单管理页内页签）写操作 | 显示 | 显示 | 页面不可达 |
| 用户管理页面 | 可进入（可改权限/角色/状态，可重置密码） | 可进入（可改权限/角色/本企业用户状态，可重置密码；不能授予超管） | 路由 403 |
| 用户管理「编辑」抽屉 | 任意用户 | 仅本企业、且非超级管理员 | 页面不可达 |
| 角色管理页面 | 可进入，可增删改**当前企业**的角色（含「可见菜单项」） | 可进入，可增删改当前企业的角色 | 路由 403 |
| 侧边栏可见范围 | **完整菜单**（不受角色配置影响） | **完整菜单** | 按所属角色的「可见范围」过滤；未配角色/档位=不限制则看全部 |
| 用户管理「新增用户」按钮 | 可见可用 | 可见可用 | 页面不可达 |
| 新增用户抽屉 | 可打开，**企业可选** | 可打开，**企业只读** | 页面不可达 |
| 企业基本信息 · 页面形态 | **企业列表 + 搜索** | **自己所属企业的详情** | 路由 403 |
| 部门管理 | 可进入，可增删改**当前企业**的部门 | 可进入，可增删改当前企业的部门 | 未授权时路由 403；被角色授权后**只读**可进（写接口仍 403） |
| 企业信息管理 · 页头区域（标题/副标题/刷新/添加企业） | 显示 | **整块不渲染** | 页面不可达 |
| 「添加企业」按钮 | 可见可用 | 可见但禁用（tooltip） | 页面不可达 |
| 编辑企业资料 | 任意企业（含改编号） | 仅自己所属的（编号也可改） | 无入口、接口 403 |
| 切换到我 / 删除 | 可用 | 不显示、接口 403 | 不显示、接口 403 |
| 工作台快捷入口 | 4 个 | 3 个 | **1 个（只剩个人中心）** |

**为什么管理员没有页头**：该角色只能维护自己所属的那一家企业，没有列表可搜、也没有新建入口，
页头那行标题+说明+按钮纯属占位，整块隐藏后卡片直接从企业名称开始
（`EnterpriseView.vue` 的 `showToolbar = userStore.role !== 'admin'`，其余角色与页面不受影响）。

**注册入口**：登录页没有任何注册链接；`/register` 路由已删除（访问落到 404）。建号只有一条路径
——用户管理 →「新增用户」**抽屉**（不跳页、不新开标签），对应后端 `POST /api/auth/users/`（要求 `can_manage`）。
提交成功自动关闭抽屉并刷新列表；点取消只是关闭，不会产生数据。

**新增用户抽屉的字段规则**（`components/user/UserCreateDrawer.vue`）：

| 字段 | 必填 | 超级用户 | 管理员 | 校验 |
|---|---|---|---|---|
| 账号 | ✅ | 可填 | 可填 | 字母开头，4-20 位字母/数字/下划线，全局唯一 |
| 昵称 | ✅ | 可填 | 可填 | ≤32 字符 |
| 权限 | ✅ | 下拉：管理员 / 普通用户 | 同左 | 只能二选一（后端拒绝 `superuser`） |
| 所属企业 | 分角色 | **下拉必选**，`filterable`，数据来自 `GET /api/enterprises/` | **只读输入框**，自动填当前账号所属企业 | 超管：必须选中已存在的企业；管理员：后端强制取操作人企业 |
| 手机号 | ✖ | 可填 | 可填 | 6-20 位数字，可带 `+` |
| 邮箱 | ✖ | 可填 | 可填 | 邮箱格式 |
| 密码 | ✅ | 可填 | 可填 | 6-32 位且必须同时含字母与数字（附强度条） |
| 确认密码 | ✅ | 可填 | 可填 | 与密码一致 |

管理员点提交时前端**不发**自己改过的企业（字段本身禁用），后端再丢弃一次，双保险。

前端隐藏只是体验优化，**真正的拦截在后端**（403）。

**编辑用户抽屉**（`components/user/UserEditDrawer.vue`，`PUT /api/auth/users/<id>/`）：

* 入口：用户管理列表每行的「编辑」（`row.editable` 由后端按企业隔离算好，不可编辑的行显示灰字）。
* **布局**：基本信息 →（权限设置 ‖ 角色设置，`auto-fit minmax(240px,1fr)`：够宽就同行、抽屉收窄自动堆成一列）
  → 状态设置 → 重置密码（固定最下方）。
* **只读区**：账号 / 昵称 / 手机号 / 邮箱 / 所属企业一律 `disabled` 输入框，仅作展示；
  接口即使收到这些字段也不会改（个人资料走 `/api/auth/profile/`）。
* **权限设置**：选项只有 `管理员 / 普通用户`，**管理员也能改**（只能给这两档，不能造超管），不能改自己；
  目标是超级管理员时渲染成只读输入框（这两档之外，不通过界面调整）。
  下拉里**只有「管理员」带一句备注**「企业管理员，对企业信息进行维护」；
  下方说明写的是「权限配置与企业信息管理相关：管理员可维护本企业的企业信息」。
* **角色设置**：角色管理里 `kind=role` 的角色，可清空；说明写「角色配置划分用户在系统中的可见范围」。
* **状态设置**：在职 / 离职 / 休假（`User.work_status`）；单选项用 EP 默认样式（不标红），
  「离职即停用」这类后果写在下方的说明文字里。
* **头部摘要的状态标签**：与列表状态列同一套 `.status-tag` 样式（`styles/index.css`）——
  描边 + 白底，**离职为红色边框红字**，列表页与编辑页展示统一。
  它展示的是**已保存**的状态：改单选时只有单选和下方说明实时变，标签保持原值；
  只有保存成功后才同步（`savedStatusValue` 快照，失败/取消都不动）。
  单选下方的说明文案仍跟随当前选择，用来解释「你选的这个状态意味着什么」。
* **重置密码**：按钮 → 弹窗（**只输一次**新密码，不再二次确认；规则同建号：6-32 位且含字母+数字）；
  **管理员与超管都可用**，
  范围同样受 `can_edit_user` 约束（本企业、非超管）。

**用户列表的数据范围**（`UserListView`）：一律按**当前账号所属企业**过滤，任何角色都看不到跨企业数据。
管理员 / 普通用户看到的就是自己企业的人；超级管理员跟随「当前使用的企业」——在企业基本信息页切换后，
列表随之变成那家企业的人。没绑定企业时返回空列表（宁缺勿越权）。
搜索只匹配**账号 / 昵称 / 手机**，「企业 ID」已从占位符与后端查询条件中移除。

**版面**：用户管理整页只有一块 `.panel`（页头查询区 + 列表在同一张卡里），
不再是「页头卡片 + 列表卡片」两段，因此中间那条灰色间隔与双重内边距都不存在了。

**「状态」取代了原来的「启用/禁用」开关**：`work_status` 是唯一展示口径，`is_active` 由它派生
（离职 → `is_active=False`，不能登录；在职/休假 → 可登录），既有鉴权链路零改动。
老数据在迁移 `accounts.0005` 里按 `is_active` 回填（False → 离职）。
兼容：`PUT /users/<id>/status/` 仍然可用（脚本在用），内部会同步写 `work_status`。

**企业基本信息页的「切换」口径**：每行「切换」的确认框为「切换到企业 / 确定切换到「X」吗？切换后你将以该
企业身份使用系统。」，页面里不再出现「绑定」字样（标签叫「当前企业」，副标题/提示统一用「所属企业」）。

## 5.1 角色 / 部门的企业隔离

* **角色**（`accounts.Role`）新增 `enterprise_id`（迁移 `accounts.0006`）：
  * 列表只下发「当前企业的角色 + 全局权限项（`kind=permission`，`enterprise_id` 为空）」；
  * 新增自动落到当前企业，**前端不需要也不允许指定企业**；
  * 改名 / 删除 / 改「可见菜单项」/ 把角色挂到用户身上，都要校验归属，跨企业一律 403，
    提示里带上「该角色不属于当前企业（ERP-DEMO）」；
  * `code` 从全局唯一改为**企业内唯一**（`UQ_ROLE_ENT_CODE`），不同企业可以各有一个 `finance`；
  * 存量角色由迁移统一归到 `ERP-DEMO`。
* **部门读权限**（`apps/departments/views.py`）：读接口不再一律要求 `can_manage` ——
  管理员直接放行；普通用户看「角色里是否被授权了 `/system/department` 这个菜单项」
  （与 `role_menu.scope_for` 同一口径，「菜单可见即视为已授权」）。
  这样被授权的人进入页面不会再弹「没有部门管理权限」。未授权的人读接口仍然 403，
  **写接口（新增/修改/删除）也仍然要求 `can_manage`**，只是按钮对只读账号不渲染。
* **部门**（`dbo.department` 是 DBA 维护的外部表，不能加列）：
  * 归属单独存一张 `T_DEPT_ENTERPRISE`（`DepartmentOwner`，部门内码主键 + 企业编号），
    新增部门时同事务写入，删除时一并清理；
  * 列表只返回当前企业的部门；查详情 / 改 / 删都校验归属，跨企业 403；
  * 没有归属记录的部门对**任何**企业都不可见（fail-closed）；
  * 存量部门由迁移 `departments.0002` 归到 `ERP-DEMO`；
  * 已知限制：原表的 `iu_number` / `iu_name` 是**全库唯一**索引（外部表不能改），
    所以不同企业也不能撞编号/名称，报错文案会写明「全库唯一」。
* **切换企业后自动刷新**：`RoleManageView` / `DepartmentManageView` 都接入了
  `menuStore.dataVersion` 自检（`onActivated` + `watch`），keep-alive 唤回或停留期间切企业都会重拉；
  页头标题旁显示当前企业编号（`ERP-DEMO`），避免「看到的是谁的数据」这种疑问。

## 5.2 添加企业 · 创建时间可编辑

* **新建**：`EnterpriseFormDrawer.vue` 里「创建时间」是 `el-date-picker`（`value-format=YYYY-MM-DD HH:mm:ss`），
  **默认填当前系统时间**，用户可以手动改；提交时作为 `createdAt` 传给 `POST /api/enterprises/`。
* **缺省**：不传或传空串时，后端 `services.parse_created_at` 取 `timezone.now()`，行为与改造前一致。
* **校验**（前后端各一次，规则一致）：
  * 格式必须是 `YYYY-MM-DD HH:mm:ss`（后端额外兼容 `YYYY-MM-DDTHH:mm:ss`、`YYYY-MM-DD`）；
  * 必须是真实存在的日期（`2024-02-30` 会被拒）；
  * 年份 1900–2100；
  * **不能晚于当前时间**（允许 60 秒时钟误差，防止浏览器与本机时间差被误判）。
* **编辑**：该字段只读并提示「创建时间建档后不可修改」；`PUT` 即使带 `createdAt` 也会被忽略，
  避免事后篡改建档时间。
* **时区**：`createtime` 是 datetime 列且 `USE_TZ=True`，`to_payload()` 统一 `timezone.localtime()` 后再格式化——
  之前直接用 UTC 墙钟输出，列表里的创建时间一直比真实时间早 8 小时（存量数据现在会 +8 小时，这是修正后的正确值）。

## 5.3 菜单可见性重构（单一规则 + 父子联动）

**规则（一句话）**：`Menu.visible` 决定「普通用户能不能看」，角色可见范围只能在这之内再做减法；
管理员/超管不受两者约束。

| 主体 | 侧边栏 / 路由 |
|---|---|
| 超级管理员、管理员 | 全部菜单（忽略 `visible` 与角色白名单） |
| 普通用户 | ① 自身与**所有祖先**都 `visible=True`；② 命中角色白名单（`不限制` = 全部①的菜单） |

**父子联动**（`apps/menus/visibility.py`）
* 读：`hidden_menu_ids()` 按「自身 + 祖先链」一次性算好，历史脏数据（父隐藏子可见）也渲染不出来；
* 写：`services._sync_child_visibility()` —— 父级设为「仅管理员可见」时级联子孙落库，
  提示语里会写「其下 N 个子项已同步为「仅管理员可见」」；子项新建在隐藏父级下也会被强制不可见；
* seed：`_apply_config_visibility()` 带着 `parent_hidden` 往下走，收尾再 `sync_hidden_from_ancestors()` 兜底。

**角色候选**（`role_menu.bindable_menu_rows`）
* 只取 `visible=True`（含祖先可见）、`enabled=True`、有 path 的叶子、本企业的自定义菜单；
* 「仅管理员可见」的菜单既不下发也不可保存（`set_role_menus` 返回 400，提示里说明原因）；
* 候选带 `groupName`（一级菜单名），弹窗**先按类型分区（自定义菜单项 / 系统菜单项）、再按一级菜单分块**；
  不再给每项挂「自定义 / 系统」标签——类型由分区标题表达。

**回显一致**：`menu_ids_map()` 会把「已不可见 / 已停用」的历史绑定过滤掉，
避免出现「列表显示 5 项、打开抽屉只有 3 项」；保存时再整体替换，脏绑定自然被清掉。

**抽屉交互**：`可见菜单项` 从「下拉多选」改为**点击整行打开弹窗**，弹窗内用多选框按分组勾选，
支持全选 / 清空 / 分组全选，固定项置灰；「不限制」括号里直接列出普通用户可见的菜单名单。
弹窗分两个区（自定义菜单项 / 系统菜单项），每区标题右侧带「已选 x/y」；只有一个成员、
且分组名就是它自己的一级菜单（工作台、个人中心、外部文档…）不再画分组标题，直接以菜单项呈现。

## 5.4 部门「创建人 / 创建日期」（审核人已下线）

抽屉里保留的建档字段，位置紧跟在「部门编号 / 部门名称」之后（第二行）：

| 界面标签 | 表列 | 类型 | 录入 / 落库 |
|---|---|---|---|
| 创建人 | `FBiller` | bigint | **新增**可填系统账号（默认当前登录用户）→ 后端反查用户 → 写「数字内码」；**编辑时只读** |
| 创建日期 | `FBillDate` | datetime | 日期时间选择器，留空取当前时间；新增/编辑都可改 |
| （已下线）审核人 | `FCheck` | bigint | 抽屉不再有输入框；请求里带了也不接收、不校验、不落库（新数据恒为 0） |
| （已下线）审核日期 | `FCheckDate` | datetime | 同上（新数据恒为 NULL）；历史行仍按原值展示在列表列里 |

**为什么要一张 `T_USER_REF`**：`accounts.User` 的主键是 32 位 hex 字符串，而 `FBiller` 是 `bigint`
（遗留系统存 `sys_operator.id`），直接写用户主键会截断/报错。所以新增桥接表
`T_USER_REF`（`departments.UserRef`，迁移 `departments.0003`）：

* 每个用户一行：`REF_ID`（数字内码，取号 `MAX+1` + 表锁）/ `USER_ID`（唯一）/ `USERNAME`；
* 第一次用到某用户时分配，用户名变更时刷新 `USERNAME`；
* 部门表只存 `REF_ID`，列表/详情再批量反查回用户名（`services.payloads_with_users()`，一次查询，不做 N+1）。

**接口**（`/api/departments/`）

* 请求：新增 `creator`（用户名文本）；旧的 `biller` 数字仍兼容（脚本在用）；
  `checker` / `checkDate` **收下即丢弃**——不报错、不写库，老前端和老脚本照旧能调；
* 文本解析：空 → 0（原表默认）、纯数字 → 当数字内码、其余按**账号**精确反查（忽略大小写），
  查不到直接 **400**「创建人「XXX」不是系统中的有效账号」，不静默丢成 0；
* 响应：原有 `biller` / `checker`（数字内码）与 `billDate` / `checkDate` 一个没动，
  另加 `creator` / `auditor`（用户名，反查自 `T_USER_REF`）供界面展示；
* **编辑**：`creator` 即使传了也忽略（建档信息不可改），前端该输入框 `disabled` 且不提交该键。

## 5.5 企业编号可编辑（改完自动迁移归属）

`EnterpriseFormDrawer.vue` 里「编号」不再按编辑态禁用，`PUT /api/enterprises/<id>/` 会真正落库新编号。
**编号不是外键**——账号、企业级角色、自定义菜单、部门归属都直接存编号字符串，所以改编号必须级联，
否则那批数据会挂在旧编号上变成孤儿（`services._rebind_references`，同一事务内完成）：

| 表 | 字段 | 说明 |
|---|---|---|
| `T_ACCOUNT_USER` | `enterprise_id` | 账号所属企业（决定能看到哪些数据） |
| `T_ACCOUNT_ROLE` | `enterprise_id` | 企业级角色 |
| `T_MENU` | `enterprise_id` | 自定义菜单 |
| `T_DEPT_ENTERPRISE` | `enterprise_id` | 部门归属 |

规则：

* 编号在**全库唯一**（`code` 唯一约束），改成已存在的编号 → 400「企业编号「X」已存在」；
* 长度与后端 `CODE_MAX = 20` 对齐（前端 `maxlength=20` + 校验 20），不会再出现"前端能填、后端 400"；
* **管理员也能改自己企业的编号**（原先被 `data.pop("code")` 挡掉）；仍只能改自己绑定的那家，别家 403；
* 改编号后当前账号的 `enterprise_id` 跟着变，`GET /api/enterprises/` 的 `currentCode` 立刻是新值，
  列表、角色、部门、菜单都会按新编号继续工作。

**部门创建人的展示口径**（`creatorName`）：列表与编辑抽屉显示**姓名**（`User.nickname` 优先，
没填昵称退化成账号）；编辑只读框里是「姓名（账号）」，历史数据没有创建人时显示「未记录」。
只读框里的展示串**不会被提交**，后端也忽略 `creator`，所以"显示"和"落库"不会互相污染。

## 5.6 角色编码可修改 + 重置密码单次输入

**角色编码**（`views/system/RoleManageView.vue` + `apps/accounts/views_role.py`）

* 编辑抽屉里「角色编码」不再 `disabled`，可改可存；新增仍可留空由后端生成 `role_xxxxxxxx`。
* 校验分三层：
  1. 前端：`^[a-z][a-z0-9_]{2,39}$`；**编辑态必填**（清空会被拦，避免"看着改了其实没提交"）；
  2. 后端 PUT：格式 + **企业内唯一**（`UQ_ROLE_ENT_CODE`），冲突返回 400「角色编码「X」在当前企业已被占用」；
  3. 并发兜底：`role.save()` 捕获 `IntegrityError` → 400「角色编码已被占用，请换一个」。
* 编码只用于标识：用户挂角色（`CUSTOM_ROLE_ID`）、菜单绑定（`ROLE_ID`）都按主键 id 关联，
  改编码不会断关系；保存成功后 `load()` 重拉列表，编码列同步更新。
* 权限项（`kind=permission`）仍不可编辑（没有「编辑」入口，接口 `_assert_editable` 拒绝）。

**重置密码**（`components/user/UserEditDrawer.vue`）

* 弹窗只剩「新密码」一个输入框，`pwdForm` / `pwdRules` / 关闭清理逻辑里的 `confirm` 一并移除；
* 提交仍走 `PUT /api/auth/users/<id>/password/`，只传 `newPassword`，后端接口零改动。

## 5.7 「创建日期 / 创建时间」统一规则（自动填充 + 锁死）

所有抽屉里的建档时间字段统一：**打开抽屉即填当前系统时间，字段置灰不可编辑，提交的就是这个值**。

| 抽屉 | 字段 | 新增 | 编辑 | 落库位置 |
|---|---|---|---|---|
| 添加企业 / 编辑企业 | 创建时间 | 自动填当前时间（disabled） | 只读展示库里的值 | `sys_companyinfo.createtime` |
| 新增部门 / 编辑部门 | 创建日期 | 自动填当前时间（disabled） | 只读展示库里的值，老数据为空显示「未记录」 | `department.FBillDate` |
| 新增角色 / 编辑角色 | 创建日期（本轮新增字段） | 自动填当前时间（disabled） | 只读展示 `createdAt` | `T_ACCOUNT_ROLE.created_at` |
| 新增用户 / 编辑用户 | 创建日期（本轮新增字段） | 自动填当前时间（disabled） | 只读展示 `dateJoined` | `T_ACCOUNT_USER.date_joined` |

* 时间格式统一 `YYYY-MM-DD HH:mm:ss`，由 `src/utils/datetime.ts::nowText()` 生成（与后端输出格式一致）；
* **创建时间 / 创建日期不参与用户输入**：企业/部门在提交体里带的是自动填充值，角色/用户完全由后端写入；
* 后端仍保留「接收并校验 createdAt」的能力（导入历史数据/脚本用），校验规则不变；
* **时区修正**：`Role.to_payload()` 的 `createdAt`、`User.to_payload()` 的 `dateJoined` / `lastLogin`
  之前直接 `strftime` 输出 UTC，比北京时间早 8 小时；已统一走 `_local_text()`（`timezone.localtime`）。

## 6. 已执行验证

* `npm run build` → 构建成功（产物 `dist/`，Element Plus 单独分包）。
* Chrome 无头走查（登录 → 工作台 → 菜单切换 → 顶栏切换 → 标签页 → 三级菜单 → 菜单管理 → 顶栏管理）：
  控制台 **0 报错**；点「示例中心」正确落到默认路径 `/demo/form`；顶栏随菜单切换；标签页按页面独立。
* `verify-changes8.cjs`：菜单管理页两个顶栏的切换、侧边栏内容保留、顶栏管理内「系统顶栏」页签 —— 24 项通过。
  （该脚本断言的是「页面级顶栏」时代，相关 UI 已下线，现行验收见 `verify-changes13.cjs`）
* `verify-changes9.cjs`（本轮）：侧边栏页签改名、系统顶栏只读、顶栏三级渲染与编辑器 —— 20 项通过。
* `verify-changes11.cjs`：双通道重构 —— 系统菜单只出系统顶栏、自定义菜单只出自己的顶栏、
  往返切换不串味（含「未配顶栏 → 不渲染」）、绑定下拉按通道过滤 —— 19 项通过。
* `verify-changes12.cjs`：系统顶栏「菜单管理导航」绑定「菜单管理」、深链与刷新一致（已并入 13，脚本已删）。
* `verify-topbar-group.cjs`（本轮）：顶栏组文案、新增弹窗（无排序/有关联菜单项/可配导航项）、
  导航项表无「关联菜单」列、候选过滤（节点不出现 / 已占用置灰）、新增→列表→绑定生效→编辑回显→删除解绑 —— 29 项通过。
* `verify-enterprise.cjs`（本轮）：超管切换企业后侧边栏自定义菜单随之刷新、切回恢复、
  普通用户看不到「系统管理」与被关闭的菜单、管理员仍可见 —— 16 项通过。
* `verify-order-table.cjs`（本轮）：侧边栏分组顺序（系统在前）、**层级路径编号**
  （`custom-3-3-1`）、编号唯一、点击跳转不受影响、侧边栏表无「类型」列且备注/序号独立、
  节点行顶栏组显示 `-`、**默认收起**、顶栏组表无「导航项」列、新增弹窗排序编号只读自动、
  两张表行高 ≤40px —— 25 项通过。
* `verify-binding.cjs`：绑定 1:n 与展示规则 —— 各菜单只展示自己绑的顶栏、
  关闭启用不展示但保留关联、顶栏组多选后两个菜单都生效、菜单侧改绑组侧同步、
  节点不能启用/不能出现在候选里 —— 25 项通过。
* `verify-sidebar.cjs`（本轮）：侧边栏收缩态图标居中（偏差 ≤1px）、二级选中时一级分组高亮、
  浮层选中反馈与跳转、展开/收缩来回切换后一致、结构不变 —— 18 项通过。
* `verify-highlight.cjs`（本轮）：顶栏一级/二级高亮在四种 URL 状态、页签切换、侧边栏跳转下均正确，
  且任意时刻只有一个一级项高亮 —— 18 项通过。
* `verify-changes13.cjs`（本轮）：**删除页面级重复顶栏**、顶栏一级 2 项各带「自定义/系统」二级、
  进入系统态不出现「新建菜单 / 新增顶栏 / 加子菜单」、页签与 URL 双向同步、块级区域无分割线、
  导航项层级/路径/排序与库一致、一级项点击直达 —— 42 项通过。
* 改动验收脚本（`.verify/`，Chrome 无头）：
  `verify-changes.cjs` 白线/权限 13 项、`verify-changes2.cjs` 弹窗/菜单语义 15 项、
  `verify-changes3.cjs` 企业页 18 项、`verify-changes4.cjs` 角色分形态 20 项、
  `verify-changes5.cjs` 名称/抽屉 19 项、`verify-changes6.cjs` 搜索按钮与建号权限 21 项。
* `scripts/e2e_proxy_check.py` → 12 项通过：验证码、登录下发 HttpOnly Cookie、Bearer 访问、
  refresh 轮换、登出后 refresh 失效。
  （脚本能自动填验证码的前提：后端 `.env` 里 `AUTH_CAPTCHA_FORMAT=svg`；生产是位图 png，脚本会明确提示。）

## 7. 已知限制与扩展点

* access_token 存 sessionStorage（新标签页会静默刷新一次），若追求更严可改为纯内存 + 每次刷新。
* 菜单按角色过滤目前只覆盖系统内置菜单（`menus/selectors.py::ROLE_GATED_PREFIXES`，
  按路径前缀把 `/system` 整块收给管理员及以上），自定义菜单对所有登录用户可见；
  需要"按人配菜单"时再给 `Menu` 扩 role 字段。
* 语言包只挂中文；多语言需引入 vue-i18n 与 Element Plus 语言切换。
* 大屏适配只做到 1024px 以上，移动端需要另做布局。
* 加第三套「侧边栏 ↔ 顶栏」通道（如业务通道）：
  后端在 `apps/menus/channels.py::CHANNELS` 加一个 `Channel`（顶栏判别改成真正的 `TopBar.scope` 列），
  前者会自动出现在 `bootstrap.channels` 里；前端在 `stores/menu.ts::SCOPES/SCOPE_META` 加一个 key 即可，
  取顶栏、菜单表格、绑定下拉、顶栏管理页签都按 `scope` 泛化过，不需要改业务代码。
