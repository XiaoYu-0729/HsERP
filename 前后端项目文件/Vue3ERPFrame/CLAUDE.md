# CLAUDE.md — Vue3ERPFrame 前端项目记忆

> AI 辅助开发快速上手文档。与配套后端 `D:\PyCharm\PythonProject\Django\DjangoERPFrame`（Django + 自研 JWT）前后端分离协作。
> 机制级深度讲解见 `README.md`（自定义路由/顶栏跟随/双令牌续期三大机制、角色差异矩阵）。本文档偏「速查 + 约定 + 债务清单」。
> 最后更新：2026-10-28（源码约 2070 行，规模小而完整）

## 1. 一句话定位

Vue 3 + Vite 后台管理模板，核心创新是**后端配置驱动路由**（静态路由 + `MenuResolverView` 兜底 + `views/registry.ts` 视图注册表）——加页面不动路由文件。

## 2. 技术栈与版本

### dependencies（声明 → package-lock 实装）

| 包 | 声明 | 实装 | 用途 |
|---|---|---|---|
| vue | ^3.5.13 | 3.5.44 | 核心 |
| vue-router | ^4.4.5 | 4.6.4 | `createWebHistory` |
| pinia | ^2.2.6 | 2.3.1 | 状态管理 |
| element-plus | ^2.8.8 | 2.14.7 | 唯一 UI 库 |
| @element-plus/icons-vue | ^2.3.1 | 2.3.2 | 全量全局注册 |
| axios | ^1.7.7 | 1.21.0 | HTTP |
| puppeteer-core | ^25.16.0 | 25.16.0 | **应为 devDep**，仅 `.verify/` 走查脚本用 |

### devDependencies

typescript 5.9.3 · vite 5.4.21 · @vitejs/plugin-vue 5.2.4 · vue-tsc 2.2.12 · @types/node 22.20.5

### 刻意没有的（别去找）

- 无 ESLint / Prettier / Stylelint / husky（风格靠人工）
- 无 SCSS/Less（**纯 CSS**）、无 vue-i18n（仅中文）、无 lodash/dayjs、无图表库
- 无测试框架（vitest/jest 均无）
- 无 pinia-plugin-persistedstate（持久化手写）
- 无 `src/hooks`、`src/directives`、`src/plugins`、`src/locales`
- 无 engines 字段（无 Node 版本约束）

## 3. 目录结构与模块职责

```
├─ index.html               # lang="zh-CN"，标题「ERP 管理平台」
├─ vite.config.ts           # /api + /media 代理到 Django；@ 别名；manualChunks
├─ tsconfig.json            # strict: false（注意！）
├─ .env.development/.env.production
├─ scripts/e2e_proxy_check.py   # 12 项接口 e2e（需后端 :8000 + Vite :5173）
├─ .verify/                 # puppeteer UI 走查（gitignore）
├─ docs/screenshots/        # README 引用的演示截图
└─ src/
   ├─ main.ts               # Pinia/Router/ElementPlus(zhCn)/全量图标/401 兜底注入
   ├─ App.vue               # 仅 <router-view/>
   ├─ api/
   │  ├─ http.ts            # ★ axios 双实例 + 信封解包 + 401 单飞刷新（见 §6）
   │  ├─ auth.ts            # 验证码/登录/注册/登出/改密（走 rawHttp）
   │  ├─ menu.ts            # bootstrap/菜单树/菜单 CRUD/顶栏 CRUD/导航项
   │  ├─ system.ts          # fetchStats() 工作台统计
   │  └─ user.ts            # 用户列表/改角色/改状态/重置密码
   ├─ stores/               # Pinia Options 风格，3 个（见 §5）
   ├─ router/
   │  ├─ routes.ts          # 静态路由只放内置页 + :pathMatch(.*)* 兜底
   │  ├─ guard.ts           # beforeEach 守卫 + afterEach 标题/标签联动
   │  └─ index.ts           # createWebHistory + scrollBehavior
   ├─ layouts/              # AppLayout(AppHeader/AppSidebar/SidebarItem/TabsBar/AppTopbar)
   ├─ components/menu/      # MenuTable.vue、MenuDialog.vue（菜单管理）
   ├─ components/topbar/    # TopbarDialog.vue、TopbarPreviewDrawer.vue
   ├─ composables/useMenuNav.ts  # 菜单/顶栏统一跳转（外链 noopener,noreferrer）
   ├─ views/
   │  ├─ registry.ts        # ★ 视图标识注册表（component key → 异步组件 loader）
   │  ├─ MenuResolverView.vue    # ★ 自定义路由兜底：iframe/组件/占位/404
   │  ├─ auth/  LoginView.vue（验证码+7天免登录）RegisterView.vue
   │  ├─ dashboard/DashboardView.vue
   │  ├─ system/  MenuManageView（含顶栏管理页签） / UserManageView / EnterpriseView
   │  ├─ user/ProfileView.vue    # 资料 + 改密
   │  ├─ demo/  FormDemoView / TableDemoView / PlaceholderView
   │  └─ NotFoundView.vue / ForbiddenView.vue
   ├─ utils/token.ts        # access_token 存 sessionStorage['erp_access_token'] + 内存 memo
   ├─ utils/icons.ts        # 图标名校验，非法回落 'Menu'
   ├─ types/index.ts        # 与后端驼峰输出一一对应的全部业务类型
   └─ styles/index.css      # 纯 CSS：--erp-* 变量 + --el-color-primary 覆盖(#2563eb)
```

## 4. 路由设计

### 静态路由表（`src/router/routes.ts`，全懒加载）

| path | name | meta 要点 |
|---|---|---|
| `/login` `/register` | `login` `register` | `public: true` |
| `/`（Layout） | — | redirect `/dashboard` |
| `/dashboard` | `dashboard` | 不可关闭标签 |
| `/system/menu` `/system/user` `/system/role` `/system/enterprise` `/system/department` | `system-*` | 均带 `roles: ['superuser','admin']`；`/system/topbar` 已下线（顶栏管理 = 菜单管理页内第一层）；`/system/employee` 无静态路由 → 走 menu-resolver 的占位页；`/system/enterprise` 在菜单里叫「企业基本信息」（企业信息管理 分组下的子项） |
| `/no-menu` | `no-menu` | 不可访问任何菜单时落这里（角色限定可见范围且一条都没绑 / 绑定的菜单被删光）；守卫会先做这个判定再判 `blockedPaths` |
| `/system/menu?view=topbar&type=system` | 同 `system-menu` | 查询串不是新路由：`view`=侧边栏/顶栏管理，`type`=自定义/系统，四个组合都由顶栏一级项 + 页内页签驱动（`router.replace` 同步） |
| `/profile` | `profile` | |
| `/403` `/404` | `forbidden` `not-found` | |
| `/:pathMatch(.*)*` | `menu-resolver` | **兜底，运行时解析自定义菜单** |

### 守卫流程（`src/router/guard.ts`）

1. `meta.public` 或 name ∈ `{login, register}` 放行；已登录访问 `/login` → `/`
2. 无 access_token → `ensureRefreshed()`（HttpOnly Cookie 静默续期）；失败 → `/login?redirect=<fullPath>`
3. `menuStore.load()` 拉 bootstrap（用户/菜单/顶栏/权限），失败也跳登录
4. `to.meta.roles` ∩ `userStore.role` 不匹配 → `/403`
5. `afterEach`：设 `document.title = `${title} · ERP 管理平台``；向 `tabsStore.open()` 联动开标签

### 动态路由（非 addRoute）

`MenuResolverView` 运行时四分支：`external && http(s)://` → iframe(no-referrer)｜`node.component` 命中 registry → `defineAsyncComponent`｜有菜单无组件 → PlaceholderView｜无菜单 → NotFoundView。

### ★ 新增页面标准流程（必须遵守）

1. 写组件放 `src/views/<域>/XxxView.vue`
2. 在 `src/views/registry.ts` 注册 key（kebab-case）
3. 后端「菜单管理」里新建菜单，`component` 字段填同一 key
4. **不动 `router/routes.ts`**

## 5. 状态管理（Pinia，Options 风格 `defineStore('id', {state, getters, actions})`）

| store | id | 持久化 | 职责要点 |
|---|---|---|---|
| `useUserStore` | `user` | 无（刷新靠 bootstrap 重建） | `user`/`permissions{canManageMenu,Topbar,User}`；getters: `role`/`isSuperUser`/`roleTagType` |
| `useMenuStore` | `menu` | 无 | `menus` + `channels{system,custom}.topbars`（顶栏按通道分桶）/`defaultPath`/`loaded`/`sidebarCollapsed`；`load()` 内调 `useUserStore().applyBootstrap()`（**store 间耦合点**）；`topbarOf(path)` = 节点 `scope` → 同通道桶（**唯一取顶栏入口**），另有 `topbarIdOf/breadcrumbOf/titleOf` |
| `useTabsStore` | `tabs` | **sessionStorage key=`erp_tabs`**（手写 JSON） | `open/setActive/close/closeOthers/closeAll`；工作台 `closable: false` |

## 6. 与后端 API 对应

### 请求封装（`src/api/http.ts`）——改动前必读

- **双 axios 实例**，`baseURL = VITE_API_BASE || '/api'`，`timeout: 20000`，`withCredentials: true`：
  - `rawHttp`：登录/注册/验证码/登出/改密/refresh 专用（自行处理 401，不走续期）
  - `http`：业务实例
- **响应信封**：后端恒 HTTP 200 + `{code, msg, data}`。`code===200` 解包返回；`code===401` → **单飞刷新**（并发共享同一 Promise，防 refresh 并发轮换）→ 换新 token **重放原请求一次**（`_retried` 防死循环）→ 失败调 `onUnauthorized`（main.ts 注入：清 token + 清三 store + 跳 `/login?redirect=`）
- 其他 code → `ElMessage.error(msg)` + reject
- Token 头：`Authorization: Bearer <access_token>`；**refresh_token 只在 HttpOnly Cookie**（`POST /api/auth/refresh/`），前端永不接触
- 无统一 download/upload helper

### API 清单（全部 `/api` 前缀 + Django REST 尾斜杠）

**auth.ts（rawHttp）**：`GET /auth/captcha/` · `POST /auth/login/` · `POST /auth/register/` · `POST /auth/logout/` · `PUT /auth/password/`
（`LoginPayload{username,password,captchaId,captchaCode,remember}`；`RegisterPayload{username,nickname,enterpriseId,phone?,email?,password,confirmPassword}`）

**menu.ts（http）**：`GET /menus/bootstrap/` · `GET /menus/tree/` · `POST|PUT|DELETE /menus/items/[{id}/]` · `GET|POST /menus/topbars/` · `PUT|DELETE /menus/topbars/{id}/` · `PUT /menus/topbars/{id}/items/`

**system.ts**：`GET /system/menu-usage/`（首页「常用菜单」：当前用户近 N 天的菜单使用频率）

**ai.ts**：`GET /ai/meta/` · `GET|POST /ai/conversations/` · `GET|DELETE /ai/conversations/{id}/` · `POST /ai/chat/`（带 `conversationId?`）· `GET /ai/chat/{taskId}/`（轮询，带 `X-Quiet`）· `POST /ai/chat/{taskId}/cancel/`
（侧边栏一级菜单「AI助手」→ `/ai/chat`，页面 `src/views/ai/AiChatView.vue`：中间对话流 + **右侧可折叠**历史会话栏；- **报表设计** `/report/design`（`src/views/report/ReportDesignView.vue`，**系统管理 → 报表设计**，路由在 `src/router/modules/system.ts`，view key `report-design`）：页面只做两件事——`GET /api/report/entry/` 取带短票的地址、`<iframe>` 打开 `/jmreport/erp-entry?ticket=…`；iframe **只呈现积木报表的报表设计区域**（模板市场/系统配置/回收站/标签栏/页脚由 Spring 皮肤隐藏）；报表本体是 Spring Boot（积木报表）渲染的，Django 反代并注入身份；**vite 需代理 `/jmreport`**（见 `vite.config.ts`）；- **文件管理** `/files`（`FileManageView.vue`，**一级菜单**，与「基础资料」同级；路由 `src/router/modules/files.ts`，view key `file-manage`）：资源管理器式单行列表 + 面包屑，**不显示任何本地路径**；
  当前目录写进 `?path=`，刷新/复制链接都能还原；上传走隐藏 `input[type=file]`（可多选），新建文件夹用 `ElMessageBox.prompt`。
- **AI 计费壳**：页面头部有余额标签（超管显示「余额不限」），点击进 `/ai/recharge`；
  402 由 `src/api/http.ts` 单独透传（不弹通用错误），`AiChatView` 弹「余额不足 → 去充值」并跳转。
- **充值页** `/ai/recharge`（`AiRechargeView.vue`）：固定金额 10/50/100/500 + 自定义输入；
  支付方式只做占位展示，`enabled:false` 不会发起任何请求。
「新建会话」在会话区最右下方（`.chat-foot`：消息列表下、输入框上，右对齐），点击即调 `POST /ai/conversations/` 同步建行+绑工作区，返回 `isolation.mode=shared` 时提示「共用上下文」；历史栏折叠按钮 32×32px（箭头方向 = 点击后栏体移动方向：展开态朝右收、收起态朝左展）；AI 头像与用户头像**同为 38px**（左/右两端），气泡自适应（AI ≤88%、用户 ≤82%）并在气泡内横向滚动；输入框 `resizeInput()` 逐次量 `scrollHeight`，3 行起步、最高 300px、超出出纵向滚动条，输入区与聊天区之间无分隔线；历史会话按 `user.id` 隔离（`syncForUser()` + `watch`/`onActivated`，换账号即清空重拉）；提问/生成期间「发送」→「停止生成」（提问阶段标记取消后补发 cancel，生成阶段直接 cancel）；路由 `src/router/modules/ai.ts`，view key `ai-chat`）

**user.ts**：`GET /auth/users/`（keyword/role/page/pageSize）· `PUT /auth/users/{id}/role/` · `PUT /auth/users/{id}/status/` · `PUT /auth/users/{id}/password/`

⚠️ **散落调用**：`ProfileView.vue` 直接 `http.put('/auth/profile/')`，未收进 api 模块（tech debt）。

### 字段约定

`types/index.ts` 与后端**驼峰输出**一一对应：`ApiResult{code,msg,data}`、`UserInfo`、`MenuNode`、`Topbar/TopBarItem`、`Bootstrap{user,menus,topbars,defaultPath,permissions}`、`LoginResult{accessToken,accessExpiresIn,sessionExpiresAt,remember,user}`。**权限**枚举 `'superuser'|'admin'|'user'`（决定鉴权）；**角色**是自定义数据（`Role{kind:'role'}`，用户上可空，不参与鉴权），用户 payload 同时给 `permission/permissionLabel` 与 `roleId/roleName`。
角色的 `menuScope`（`all`/`custom`）+ `T_ROLE_MENU` 绑定决定**普通用户**的侧边栏可见范围；管理员与超管不受影响（后端 `menus/role_menu.py::scope_for`）。
**工作台 / 个人中心固定可见**：后端 `role_menu.ALWAYS_VISIBLE_PATHS` 里的两项绕过所有过滤，
保存角色时会被强制写进绑定表；角色抽屉里置灰不可取消。
**角色显式授权优先于默认策略**：被角色勾选的菜单会跳过 `/system` 前缀门控与 `visible=False`，
所以 `/system/enterprise` 这类页面可以授权给普通用户；路由守卫对 `meta.roles` 不匹配的路径，
只要它出现在已下发菜单树里（`menuStore.nodeByPath[to.path]`）就放行，否则 403。

## 7. 关键配置

- **vite.config.ts**：代理 `/api`、`/media` → `VITE_API_PROXY || http://127.0.0.1:8000`（`changeOrigin: true`，**开发同源故 Cookie 无需 SameSite=None**）；alias `@` → `./src`；host `127.0.0.1:5173`；build `manualChunks: vue(vue/vue-router/pinia) + element(element-plus/icons)`
- **tsconfig.json**：`target ES2020`、`moduleResolution: bundler`、**`strict: false`**、`paths @/*`、`types: [vite/client, node]`
- **环境变量**：`VITE_API_BASE=/api`（axios baseURL）、`VITE_API_PROXY`（仅 dev 代理目标）、`VITE_APP_TITLE`（声明了但代码几乎不用，标题多处硬编码）
- **生产部署**：Nginx 把 `/api` 反代到 Django 保持同源（.env 注释有说明）

## 8. 命令

```bash
npm run dev            # http://127.0.0.1:5173（需后端 :8000 已启动）
npm run build          # 产物 dist/
npm run preview
npm run type-check     # vue-tsc --noEmit
python scripts/e2e_proxy_check.py   # 12 项接口验证（后端需 AUTH_CAPTCHA_FORMAT=svg）
node .verify/ui-check.cjs           # puppeteer 走查（Chrome 路径硬编码 Windows 安装路径）
```

演示账号：`admin / Admin123456`（superuser）、`demo / Demo123456`（user）。

## 9. 命名与代码风格约定

| 维度 | 约定 |
|---|---|
| 组件文件 | PascalCase（`AppLayout.vue`、`MenuDialog.vue`） |
| TS 模块文件 | camelCase（`useMenuNav.ts`）；stores 用领域名（`user.ts`/`menu.ts`/`tabs.ts`） |
| 路由 name / registry key | **kebab-case**（`system-menu`、`demo-form`） |
| SFC | **100% `<script setup lang="ts">`**，无 Options API |
| Pinia store | Options 风格 `defineStore`，id 与文件名一致 |
| 组合式函数 | `use*` 前缀 |
| API 函数 | 动词+名词：`fetchX`（查）/`createX`/`updateX`/`deleteX`/`saveX` |
| 类型 | PascalCase 接口；请求体 `XxxPayload/Form/Query` |
| CSS | 纯 CSS；组件内 `<style scoped>`；跨页复用放 `styles/index.css`；设计变量 `--erp-*`；主题覆盖 `--el-*`；类名小写连字符（类 BEM 不严格） |
| 注释/文案 | **全中文**（术语如「单飞」「顶栏组」） |
| 错误处理 | `try/catch (error: any)` + `ElMessage.error`；`as unknown as ApiResult<T>` 断言解包 |
| keep-alive | `<keep-alive :max="12">`，key=`route.path` |

## 10. 开发注意事项与待改进项

### 注意事项

- **勿动 `router/routes.ts`** 加页面——走 registry 流程（§4）
- 改 `http.ts` 拦截器要保住「单飞刷新 + `_retried` 重放一次」语义，否则并发刷新会轮换打架
- refresh_token 在 HttpOnly Cookie，**任何 JS 都不该读它**
- 前端隐藏按钮只是体验优化，**真正拦截在后端 403**
- 菜单/顶栏/面包屑全由 `menuStore` 一份数据推导，顶栏从当前路由推导（非全局状态）——切标签/输 URL/F5 一致
- **绑定只有一份数据**：`Menu.topbar`（单值，一个菜单最多绑一个顶栏组）+ `Menu.topbar_enabled`；
  `T_MENU_TOPBAR.menu_id` **已删除**（迁移 0004），顶栏组侧靠反查 `TopBar.bound_menus` 得到 N 个菜单。
  两个入口（菜单弹窗 / 顶栏组弹窗多选）写的是同一份数据，所以不会互相覆盖；
  顶栏组侧保存是**增量 diff**：新增绑上、移除解绑、未变的**不动**（不覆盖菜单侧的「关闭启用」）
- **企业隔离**：`Menu.enterprise_id` / `TopBar.enterprise_id`（企业编号，自定义必填、系统恒空）；
  `selectors._visible_for()` 先判企业，`services._assert_same_enterprise()` 拦跨企业写（403）；
  创建时强制写 `actor.enterprise_id`，未绑企业 400；切换企业 = 改 `User.enterprise_id` +
  前端 `menuStore.load(true)` + `tabs.closeAll()`
- **`visible` = 「非管理员是否可见」**：`False` 时普通用户看不到，管理员（`can_manage`）仍可见；
  管理端 tree 用 `admin_view=True` 跳过这条过滤（但仍按企业过滤）
- **表格尺寸**：行内不用 `size="small"`，`el-table` 单元格固定 `height: 54px` + 8px padding，
  保证纯文本行与按钮行等高
- **侧边栏顺序 = 通道优先 → sort → created_at**（`selectors._render_key`）：系统整组在上、自定义在后；
  `orderKey` 是**层级路径编号**（一级 `custom-1`、二级 `custom-1-1`、三级 `custom-1-1-1`，
  每个 `-` 后从 1 开始、按父级分别计数），前端 `v-for :key` 用它
  （`el-menu` 的 `index` 仍是 path，高亮依赖它）；新增菜单不填排序，
  后端 `_next_sort(parent)` 排到同级末尾，弹窗里「排序编号」只读展示
- **表格约定**：侧边栏表不显示「类型」列、顶栏组表不显示「导航项」列；
  分组节点顶栏组列固定 `-`；树形表默认收起（只点箭头展开，脚本要用高度>0 过滤可见行）；
  一段信息一列（备注/编号/说明独立 + show-overflow-tooltip），
  行高靠 index.css 的 `el-table` 内边距 5px + 13px 字号压到 ~32px；
  树形表名称列必须 `inline-flex`（块级 flex 会被缩进占位元素挤到第二行，行高翻倍）
- **顶栏不做继承**：`selectors._own_topbar` 只认菜单自己的绑定，`build_tree` 不再向下传 topbarId；
  未绑定 / 未启用 / 跨通道 → 不下发，页面整条不渲染
- **节点不允许顶栏**：有 children 的菜单既不能启用（`_resolve_topbar` 400）、
  也不能被关联（`_assert_bindable` 400）；给菜单加子项时父菜单的顶栏会被自动收掉
- **`Menu.topbarId` ≠ `boundTopbarId`**：前者是「实际生效」（未启用就为空，前端据此决定渲染），
  后者是「绑定关系」（关闭启用后仍有值，供管理端回显「已关闭（X）」）
- 管理界面文案统一「顶栏组」，新增/编辑弹窗合并为「基本信息 + 导航项」
- **全局顶栏是唯一的横向导航**：菜单管理页内不再有第二排「侧边栏管理/顶栏管理」胶囊，
  切换靠顶栏「侧边栏管理 / 顶栏管理」两个一级项 + 页内页签（自定义/系统），状态落在 `?view=` / `?type=` 上（不要再加页面级导航）

### 待改进项（tech debt）

1. `tsconfig strict: false`——建议逐步开启
2. `any` 约 20 处热点：`catch (error: any)`×5、`api/menu.ts`/`api/user.ts` 的 `as unknown as ApiResult<any>` 断言（拦截器返回类型不精确的系统性 workaround）、`AppSidebar.vue` `ref<any>`、`registry.ts` `Promise<any>`
3. `ProfileView.vue` 散落 `http.put('/auth/profile/')`，应收进 `api/auth.ts`
4. `puppeteer-core` 在 dependencies 应移到 devDependencies
5. 无 lint/format 工具链（无 ESLint/Prettier）
6. `VITE_APP_TITLE` 几乎未用，标题字符串多处硬编码
7. README 自述已知限制：access_token 存 sessionStorage（新标签页会静默刷新一次）；菜单按人配置（按角色过滤菜单）未实现（扩展点在后端 `menus/selectors.py::build_tree`）；仅中文；响应式只到 1024px+
8. `.verify/*.cjs` 的 Chrome 路径硬编码 `C:\Program Files\Google\Chrome\Application\chrome.exe`
