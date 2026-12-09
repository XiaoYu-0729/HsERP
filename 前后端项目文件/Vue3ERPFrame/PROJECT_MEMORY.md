# Vue3ERPFrame · 项目记忆（Vue 3 前端）

> 最后更新：2026-12-08。记录项目长期有效的事实，供后续会话直接复用。

## 启动注意（2026-12-05）
- 启动命令（后台）：`npm run dev`（端口 5173）。前端不依赖数据库，**可以先起**（2026-12-08 实测 2.1s 就绪）。
- vite 配置变更后 dev 服务器会尝试删除 `node_modules/.vite/deps` 重建预构建缓存；在受限沙箱里该批量删除会被拦截导致启动失败，需手工删除 `node_modules/.vite` 后再 `npm run dev`（2026-12-06 未触发此问题，直接启动成功）。
- ⚠ **前端起来了不代表能用**：页面能打开但接口全挂，通常是后端没起（最常见是 `MSSQLSERVER` 未运行）。
  排查顺序：先 `curl 5173` 拿到 200，再 `curl 8000/api/system/health/`；
  后者不通就去看后端，别在前端找问题。**`/api/system/health/` 返回 `{"code":200,"database":true}` 才算全通。**
- 经代理验证全链路：`curl "http://127.0.0.1:5173/api/auth/enterprises/?limit=3"` 返回 200 即前后端已贯通。

## 顶栏「点了就消失」（2026-12-08 二次修复）
- **位置**：`src/stores/menu.ts::topbarOf` 第 3 分支。
- **触发条件**：同一路径**既是未绑顶栏的侧边栏菜单、又是某顶栏组的导航项**
  （`/test` = 菜单 `test` + `sys-menu-nav` 的 `ces`）。
- **根因**：走到"页面在菜单树里但没绑 → 整块不渲染"就 return undefined。
- ⚠ **旧修复失效的原因**：那一版兜底用 `isUnmappedPage`（`!nodeByPath[route.path]`）判断，
  但这类页面**在**菜单树里 → 条件永远 false → 兜底被跳过。判据选错了维度。
- **正确修法**：第 3 分支先 `topbarByItemPath(path)`，有组包含该路径就用它；没有才 undefined。
- **必须守住的边界**：未绑顶栏且**不在任何顶栏组**的页面（如 `/dashboard`）仍不显示顶栏。
- 回归：`.verify/verify-topbar-mixed-path.cjs`（6 项）。
  改 `topbarOf` 后务必跑它，否则这个 bug 极容易再回来。

## 编辑菜单改路径自动带出视图（2026-12-08）
- 需求：编辑页视图**不锁定**；改路径时按当前企业上下文自动检测已有路径并填充。
- ⚠ 旧 `syncViewFromPath` 在编辑时**直接 return** —— 改路径完全不带出新视图，本次修复。
- 新实现：`componentOfDefinedPath(raw)`：
  1. 范围 = `menuStore.flatMenus`（只含登录企业）+ `scope === formScope`（不跨侧边栏通道）；
  2. 先按**完整路径**精确找，再按**路径部分**退让（`/ces?`、`/ces?新参数` 都能带出）；
  3. 多候选取**第一个有视图**的，跳过空视图；
  4. 编辑时**排除自己**（`props.menu.id`），避免被自己的旧视图带偏；
  5. **不看顶栏项** —— 顶栏/侧边栏两条通道不互相取视图。
- **避免误覆盖**：只有真匹配到视图才写 `form.component`；无匹配时原样保留用户输入（不清空）。
- 回归：`.verify/verify-menu-autofill-view.cjs`（7 项，含企业隔离）。

## 上方标题按「顶栏绑定状态」取来源（2026-12-08）
- `AppHeader.pageLabel` 不再"先查顶栏再查菜单"，改调 `menuStore.headerTitleOf(route.fullPath)`：
  - 菜单项**已启用并绑定顶栏** → 顶栏导航项名（`/files/personal` → 「个人文件」）；
  - **未启用**顶栏 / 没绑到组内项 → 侧边栏菜单名（`/ces?x=8` → 「test001」）；
  - 不是菜单节点 → 顶栏里命中当前页的项；
  - 都没有 → `meta.title`。
- ⚠ 旧的"顶栏优先"会让**未启用顶栏**的页面显示成某个顶栏项的名字，用户看到的不是自己点的菜单。
- `pageLabel` 是 computed，跟 `route.fullPath` + `menuStore.menus` 走，
  菜单切换 / 顶栏切换 / 绑定状态变化都会自动重算。
- 同时把 `topbarItemTitleOf` 改成**先精确匹配完整路径**再退回 `pathOnly`，`moduleLabelOf` 改用 `nodeOfFullPath`。
- **上方标题 ≠ 页签标题**：页签按模块命名（顶栏模块显示模块名「文件管理」），
  上方标题按当前项命名（「个人文件」）。两者不同是设计。
- 回归：`.verify/verify-header-title.cjs`（10 项）。

## 同路由多参数：占位页标题也要用完整路径（2026-12-08 二次补）
- 上一轮修了侧边栏高亮和页签标题，**漏了占位页卡片的大标题**（`MenuResolverView` → `PlaceholderView`）。
- `MenuResolverView` 用 `nodeByPath[route.path]`（`/ces`，无参数）取节点 → 依旧是"先到先得"的第一条。
- 修复（同类错误一次清干净）：
  - `MenuResolverView` 的 `node` → `nodeOfFullPath(route.fullPath)`；
  - `PlaceholderView` 兜底取节点 → 同样；
  - `useMenuNav.currentNode()` → 同样；
  - `<component :key>` → `route.fullPath`（否则两条菜单共用组件实例）。
- **不要改的地方**：`AppLayout.isUnmappedPage`、`guard.ts` 角色拦截 —— 它们只判"有没有节点"，
  基路径兜底正是想要的。
- 验证：占位页四项一致（高亮 / 页签标题 / 卡片标题 / 卡片路径）+ 其他 7 个页面标题不受影响。
- 回归扩到 **15 项**（`.verify/verify-menu-tab-title.cjs`）。
- ⚠ **顶栏模块内的页面，页签显示「模块名」不是页面名**（如 `/files/personal` → 「文件管理」），
  这是既有设计，别当 bug。

## 同路由多参数：高亮/页签必须用完整路径（2026-12-08）
- **症状**：点 test002 不高亮、页签标题显示 test001、两条菜单合并成一个页签。
- **根因**：三处都在用"基路径"当身份 ——
  1. `guard.ts` `sidebarActivePath = to.path`（不含查询串），与菜单项 `:index`（`/ces?x=8`）对不上 → 不高亮；
  2. `guard.ts` / `useMenuNav.ts` 开页签时 `target.split('?')[0]` → 两条都变 `/ces` → 共用页签；
  3. `titleOf` 走 `nodeByPath[path]`，而基路径索引"先到先得" → 永远第一条的名字。
- **修复**：全部改用完整路径 —— `to.fullPath`、`route.fullPath`，
  `titleOf` 改用新增的 `nodeOfFullPath`（**先精确再兜底**）。
- ⚠ **`nodeByPath` 同时登记了完整路径和基路径**，基路径按"先到先得"只留一条。
  凡是要回答"点的是哪个菜单项"，都**不能**用它直查，必须走 `nodeOfFullPath`。
- 回归：`.verify/verify-menu-tab-title.cjs`（11 项）。
- ⚠ 写 UI 脚本别写死菜单名（用户会改名，`ces` 已改成 `测试2`），否则会"假失败"。

## 前端涉及的比对口径（2026-12-08 梳理）
- 前端**只做 UI 判断**，判重一律交给后端，避免两端口径漂移。
- `pagePathOf` / `pathOnly`：截 `?` + 去尾斜杠 —— 用于"是不是同一个页面"
  （视图归属、新增菜单的"同路由已存在"判断）。
- `routeKey`：路径 + 规范化参数串 —— 只用于**顶栏高亮 / 跳转去重**，不用于判重。
- `MenuDialog` 里那几个 computed 的分工：
  - `siblingMenuWithSamePath`：新增时找"同企业同侧边栏、未启用顶栏、同路径部分"的菜单；
  - `viewLockedByPath`：编辑恒 false，新增看上面那个有没有值；
  - `viewFixedLabel`：锁定时显示**那个已有菜单的视图**；
  - `viewOfPagePath`：**只在没有同路由菜单时**推断初始值（菜单树 → 白名单 → 顶栏项）。

## 编辑菜单「改视图保存不生效」的坑（2026-12-08）
- **`MenuDialog.submit` 里绝不能无条件覆盖 `payload.component`**。
  曾有一行 `payload.component = viewOfPagePath(payload.path)` 的"落库前校正"，
  把用户选的视图顶回推断值 → 后端收到旧值、界面照样提示成功。
- 正确逻辑：**编辑时不碰 component**；只有「新增 + 同路由已存在」才强制跟随
  `siblingMenuWithSamePath`。
- 回归：`.verify/verify-menu-view-edit.cjs`（6 项，重点看"刷新后仍是新视图"）。
- 写这类 UI 脚本时注意：`el-message` 约 3 秒自动消失，等待别超过它。

## 菜单视图：新增默认可选，同路由才锁（2026-12-08 最终）
- `viewLockedByPath`：编辑 → **false**（一律解锁）；新增 → 看 `siblingMenuWithSamePath` 是否有值。
- `siblingMenuWithSamePath`：排除自己 + **同 scope**（不跨侧边栏通道）+ 未启用顶栏 + 同路径部分。
- `viewFixedLabel`：锁定时显示**那个已有菜单的视图**，不是"默认占位页"（否则提示误导）。
- `syncViewFromPath`：**编辑时不覆盖**用户已选视图。
- `stores/menu.ts` 新增 `flatMenus` getter（`state.menus` 只含登录企业，天然企业隔离）。
- ⚠ 验证"同路由锁定"要用**同 scope** 的菜单（自定义侧边栏的新建项不会被系统侧边栏的 `/dashboard` 锁住）。

## 菜单视图：新增锁定 / 编辑可改（2026-12-08）
- `MenuDialog.viewLockedByPath`：**非编辑模式（新增 / 添加子菜单）一律锁定**，编辑模式放开下拉。
- 新增时后端也会丢弃请求里的 `component`，所以前端锁住只是让界面与后端一致、避免误导。
- 编辑改动后，后端会把新视图联动到同企业内该路径下所有顶栏项与侧边栏菜单；
  前端 `platformViews` 内存表负责同一会话内的即时一致性。

## 侧边栏菜单的视图推断要看顶栏（2026-12-08）
- **三级推断链**（`MenuDialog.viewOfPagePath`）：菜单树同路径节点 → `EXACT_PATH_VIEWS` 白名单 →
  **顶栏导航项**（`menuStore.topbarComponentOf`）。
- ⚠ 第三级不可省：`/test` 这类企业自建页面在菜单表和白名单里都没有，视图只存在于顶栏项。
  少了它，新建菜单填 `/test?` 会停在「默认占位页」（踩过的 bug）。
- `menuStore.topbarComponentOf(path)`：遍历所有顶栏组，按 `pathOnly` 找**配了视图**的项。
  注意与 `topbarItemOfExact` 的区别：后者返回第一个同路径项，可能没 component。
- 「是否已识别」与「视图是什么」分开判：`pagePathKnown()`（顶栏项存在即可）决定锁不锁，
  `viewOfPagePath()` 决定显示什么；只有"已识别且有视图"才锁定只读。

## 顶栏视图跨组同步（2026-12-08）
- **唯一真值**：`TopbarDialog.vue` 的 `platformViews: Map<基础路径, 视图>`，
  键是 `pathBase()` 归一结果（截 `?` + 去尾斜杠），所以 `/test`/`/test?x=2` 共用一个键。
- **唯一写入口** `setPlatformView(base, comp, sourceUid)`：① 更新表 ② 刷新本组同路径行（界面立刻变）
  ③ 同步 `props.allTopbars` 里其它组的 items 缓存。
- `viewInfoOf` 第 3 步读平台表；`syncViewOnOpen` 先按权重重建表（菜单/白名单 100 > 当前组 50 > 其它组 10）。
- `enteredWithValue` 快照：打开弹窗时记录每行**原本**有没有值，用来区分"本组自己定的"和"刚从平台表借的"。
- ⚠ **`viewLocked` 必须调 `groupViewOf`，不能调 `viewInfoOf`** —— 后者直读平台表会绕过
  "本组主控可编辑"例外，导致所有行锁死、视图再也改不了（2026-12-08 踩过）。
- 后端 `sync_views_across_topbars` 负责持久化广播；前端内存表只管当前会话的即时性。

## 项目定位
- HsERP 后台管理系统前端：Vue 3 + TypeScript + Element Plus + Vite，端口 5173。
- 后端：`../DjangoERPFrame`（API，127.0.0.1:8000）；报表经 Django 反代到 Spring（8080）。
- 开发代理：`/api`、`/media`、`/jmreport` → `http://127.0.0.1:8000`（`VITE_API_PROXY` 可覆盖）。

## 关键架构事实
- 目录：`src/views`（auth/dashboard/system/files/ai/report/user）、`src/api`、`src/stores`、`src/components/topbar`、`src/router`。视图注册 key 在 `src/views/registry.ts`。
- 登录页企业下拉：数据源 `GET /api/auth/enterprises/`；默认选中上次登录企业（localStorage `hs_erp_last_enterprise`，仍在列表中）→ 只有一家时自动选中 → 否则不选；无企业时登录按钮不置灰，由表单校验拦截。
- 首屏数据：`GET /api/menus/bootstrap/` 一次性下发菜单树 + 顶栏；路由守卫按角色范围拦截，无可见菜单进空菜单页。
- 顶栏解析顺序：`boundTopbarOf` → `topbarOf` → `landingPathOf` → `moduleRootOf`；顶栏切换只改路由不新开标签；外链 `window.open`。
- 顶栏组「关联菜单项」弹窗 `multiple-limit=1`（UI 现状，后端支持 1:n）。
- 操作权限：`resolveActions(user, path)` 按 `permissionMap[完整路径] → [去 query] → rolePermissions` 解析；锁定页（个人文件、`/ai/chat`、`/ai/recharge`）恒全权且不落库，保存载荷用 `lockedActionKeys` 过滤；`ensureTopbarDefaults` 兜底补默认顶栏项。
- 请求头：`Authorization: Bearer <access>`；`X-Page-Path` 供后端做页面级权限与日志模块解析；`X-Quiet:1` 抑制 GET 操作日志。
- 文件页 keep-alive key = 用户 id + 路由 path；按钮不隐藏、无权限置灰禁用并 `title` 说明。
- AI 页面轮询 1.5 秒、最长 180 秒，连续 3 次网络失败置错；402 弹充值。
- 报表 iframe 打开 `/jmreport/erp-entry?ticket=...`（Django 验票种 Cookie）；签名密钥读 Cookie `JM_TICKET_X`；设计器预览前先 `saveReportData()`，监听 `/jmreport/save` 成功后 `postMessage`。
- E2E 回归脚本在 `.verify/*.cjs`（111 个，命名 `verify-<模块>.cjs`），后端主回归 `scripts/smoke_test.py`。

## 约束文档
- 权威约束在 `D:\HsERP\约束文件\`（00-索引 + 01~09 模块 + 表设计/）；前端相关章节：01（菜单/顶栏）、02（角色权限）、03（登录/企业）、04（文件）、05（AI）、06（报表）。

## 2026-12-05 头部只显示一个页面名（顶栏优先）
- `AppHeader` 原来渲染 `el-breadcrumb` 父级链（会出现「文件管理 / 测试」这种拼接），改为**单个** `.page-label`，取值 `pageLabel`：
  1. `menuStore.topbarItemTitleOf(path)` —— **当前生效顶栏里命中该项的标题**（个人文件 / 测试 / 侧边栏管理）；
  2. 否则 `menuStore.moduleLabelOf(path)` —— 侧边栏菜单节点名（用户管理 / 企业信息 / 首页）；顶栏页面无节点时退回所属顶栏组的模块菜单名；
  3. 都没有 → `route.meta.title`，再没有就留空。
- 顶栏优先于菜单：`/files?scope=personal` 同时是菜单项和顶栏项，统一取顶栏项，保证顶栏之间切换时文字准确跟随。
- 文件页页头**移除「根目录：EnterpriseFolder/...」长路径**（`rootPath` computed 一并删除），只留标题 + 一句说明。
- `stores/menu.ts` 新增 `moduleLabelOf`；`breadcrumbOf` 保留（当前无调用方，留给未来层级场景）。
- 验收 25 项（唯一 FAIL 是断言写错：`/system/menu` 有顶栏应显示「侧边栏管理」而非「菜单管理」，实现符合规则）。

## 2026-12-05 文件页 keep-alive 泄漏 + 面包屑残留（已修复）
- **症状 1**：打开任意非 file-manage 页面弹两条红色「页面 /xxx 未注册为文件管理页」。
  根因：`FileManageView` 被 `<keep-alive>` 缓存后**不卸载**，实例上的 `watch(route.path)` / `watch(route.query.path)` 对全站导航都会触发，拿 `/system/menu` 去请求 `/files/scope/`。
  修复：新增 `pageActive` computed（静态路由看 `route.matched` 是否指向 FileManageView；兜底路由看 `menuStore.viewOf(fullPath) === 'file-manage'`），所有按当前路由取数的入口（`loadScopeInfo` / `syncFromRoute` / `switchScope` / 两个 watch / `onActivated`）先判它，失活直接 return。
- **症状 2**：在文件管理点顶栏「测试」后，标签栏上方文本仍残留上一页名字。
  根因：`/test` 只存在于顶栏项、侧边栏菜单树里没有节点，`breadcrumbOf` 返回空 → 头部沿用旧文案。
  修复：`menuStore.breadcrumbOf` 在 `nodeByPath` 查不到时回落到 `topbarItemTitleOf`（新增）+ `topbarOwnerModuleOf`（新增），返回 `[模块名, 顶栏项标题]`；`titleOf` 同样回落。`AppHeader` 改为 `breadcrumbItems`（不回退旧值，查不到就留空）；`FileManageView` 的 `pageTitle` / `rootPath` 加 `scopeInfo.key === scope` 校验，异步空窗期显示中性「文件管理」。
- 验收：临时 puppeteer 脚本 24 项全通过（菜单管理/多页跳转无警告、`/files/scope` 无越界 page、测试↔个人文件面包屑与标题双向切换、标签切换、浏览器返回）。
- **E2E 登录坑**：`.verify/*.cjs` 登录必须先点 `.el-select` 选企业（`c001` 等），否则停在登录页。

## 2026-12-07 跨组继承失效的真因：别组有项但 **component 为空**
- **现象**：`files-nav` 有 `/test?y=2`，`sys-menu-nav` 填 `/test?` 仍显示「选择视图（该路径暂无页面）」。
- **真因**：`files-nav` 那条项的 `component` 是**空字符串**（不是没保存视图，是这个从未配过）。
  `otherGroupViewOf` 里的 `findViewInTree` 有 `if (comp) return comp` —— 空视图直接跳过；
  而 `hasPathInTree` 这类"路径存在"的判定当时**根本不存在**，于是整条路径被当成"页面不存在"。
- **判断依据**：查库确认 `test01` 的 `component = ''`；`/test` 在菜单表 0 条、白名单也没有，
  说明它确实是"有人建过项、但没定视图"的页面，不该显示成「该路径暂无页面」。
- **最小修复**（只动 `TopbarDialog.vue`，不改后端）：
  1. 新增 `hasPathInTree(nodes, base)`：递归找「路径部分等于 base」的项，**不看有没有视图**。
  2. `otherGroupViewOf` 第二段：找到同路径项但无视图 → 返回 `{ found: true, component: '' }`
     （路径确实存在，只是视图还没人定），不再落到「暂无页面」。
  3. `viewLocked` 收紧成 `info.found && !!info.component` ——
     `found=true` 但视图为空时**不锁定**，否则这个页面的视图永远没人能指定。
  4. `viewInheritLabel`：`found` 但视图为空 → 「选择视图（该页面尚未配置视图）」。
- **验证 5/5**：A 组只有 `/test?y=2`（无视图）时，B 组 `/test?` 显示「尚未配置视图」且可自由选；
  B 组选 `demo-form` 保存后，A 组自动继承显示 `demo-form`。回归 `check_menu_path_params 39/39`、
  `check_locked_action_scope 12/12`。
- ⚠ **易踩的坑**：本组某项**自己已有值**时它是主控、保持可编辑（不跟随跨组改动）。
  只有"自己没值"或"值是从别组借来的"才会跟随。测跨组继承必须把本组那项清成空值，
  否则会看到"没继承"的假象。

## 2026-12-07 顶栏视图**跨组继承**：A 组配过的路径，B 组自动填充并锁定
- **现象**：`files-nav` 里 `/test?y=2&x=1` 配了 `demo-form`，在 `sys-menu-nav` 新建 `/test?` 时
  显示「选择视图（该路径暂无页面）」，不填充、不锁定。
- **根因**：`groupViewOf` 只遍历 `items.value`（**当前顶栏组**的行），跨组看不到。
  视图是"路径的属性"不是"组的属性"，一个页面全局只有一张视图，所以必须能跨组找。
- **实现**（`TopbarDialog.vue`）：
  - `TopbarPanel` 新增传参 `:all-topbars="topbars"`；`TopbarDialog` 加 `allTopbars` prop。
  - `otherGroupViewOf(base)` / `findViewInTree(nodes, base)`：递归找**其它顶栏组**（跳过当前编辑组）
    里同路径（按 `pathBase` 归一，`?` 参数不参与）且有 component 的项，取第一个。
  - `EditRow.componentSource: 'global' | ''`：标记视图值是不是"从别组借来的"。
    跨组借来的 → **只读锁定**；本组自己定过的 → 可编辑（主控）。
    没有这个标记分不清"本组定的"和"借来的"（借来后会写进 component，光看非空会误判可编辑）。
  - `groupViewOf` 判定链（**主控 = 本组该路径的第一行**，按界面顺序，稳定可预期）：
    ① 非主控 → 跟随同路径行并锁定；② 主控且自己有值且非借用 → 可编辑；
    ③ 主控没值或值是借来的 → 借跨组并锁定；④ 全局都没有 → 主控自由选。
  - `syncViewFromPath`（路径输入时触发）也计算并写入 `componentSource` ——
    新建行是 `addRoot()` 加的，不会走 `syncViewOnOpen`，必须在输入路径时就标记。
  - `propagateGroupView` **不再**清空兄弟行的 `componentSource`（它们如果本来就是借来的，仍应只读）。
  - 删掉了不再使用的 `anchorUidOf`。
- **验证**：跨组场景 7/7（新建 `/test?` 自动填 `demo-form` + 锁定；保存落库；`files-nav` 原行仍可编辑）；
  同组回归 3/3（系统项锁定、全新路径可选、同组多行仅首行可编辑其余锁定）；
  后端 `check_menu_path_params 32/32`、`check_locked_action_scope 12/12`。

## 2026-12-07 菜单「视图标识」改为路径锁定只读（不允许手动切换）
- **需求**：侧边栏菜单项的视图**由路由路径唯一决定**，不允许用户选别的。
  `/a` 存在时，`/a?x=1`、`/a?x=1&y=2`… 全部渲染 `/a` 的视图，且视图锁定不可改。
- **实现**（`components/menu/MenuDialog.vue`）：
  - `viewLockedByPath` computed：路径能被页面认出来（菜单树同路径节点 **或** 命中 `EXACT_PATH_VIEWS`）→ 锁定。
  - 锁定态渲染**只读 div**（`[data-role="view-fixed"]`）：🔒 图标 + `viewFixedLabel`（中文标签+key）
    + 右侧灰字「由路由决定，不可更改」；**不再渲染 el-select**（`selectCount === 0`）。
  - 未锁定时才给下拉（`[data-role="view-select"]`）—— 只有**全新路径**需要用户指定视图。
  - `lockedBasePath`：提示里说明「视图跟随基础路径「/ai/chat」固定为一张，带参数的路径（如 `?x=1`）同样渲染它」。
  - `syncViewFromPath` 改为**强制对齐**：路径命中页面时覆盖 `form.component`（不再"只填空的"），
    否则用户之前手选的值会留下来造成不一致。
  - `submit` 落库前再校正一次（`payload.component = viewOfPagePath(...)`），兜住历史脏数据与绕过 UI 的提交。
- **验证 16/16**：空路径可选；`/ai/chat` → 锁定 ai-chat 且无下拉；`?x=1`、`?x=1&y=2`、`?tab=a&v=b&w=c` 全部锁定 ai-chat；
  `/ai/recharge`、`/files/personal?x=1`、`/menu/topbar?`、`/dashboard?a=1`、`/profile?tab=info` 均锁定正确；
  `/brand-new/page` 不锁定；启用顶栏后字段隐藏（行为不变）。
  保存链路：`/ai/chat?mode=qa` → `component='ai-chat'` 正确落库。
  **实际渲染**：`/ai/chat?mode=qa`、`/ai/chat`、`/ai/chat?x=1&y=2` 三者都渲染 AI 聊天视图（无占位页回退），URL 参数保留。

## 2026-12-07 菜单弹窗：路径带 `?` 参数时也应自动填充视图
- **需求**：新建/编辑侧边栏菜单，路径填 `/ai/chat?`（或 `?tab=1`），即使没启用顶栏，
  也要认出这是已有路由并自动填 `ai-chat` —— 查询参数不能让路由匹配失败。
- **原问题**：`MenuDialog` 的「视图标识」只是个**手动下拉**，完全没有按路径推断。
  `/ai/chat?` 就停在「默认占位页」，用户以为页面不存在。
- **实现**（`components/menu/MenuDialog.vue`）：
  - `pagePathOf(path)`：截 `?` 参数 + 去末尾斜杠（与后端 `path_only` 同口径）。
  - `EXACT_PATH_VIEWS`：**页面白名单**（与 `router/modules/*.ts`、`TopbarDialog` 同一份），只精确匹配，
    不做前缀猜测（否则 `/files/` 会被推成 `file-manage`）。
  - `viewOfPagePath(path)`：① 菜单树同路径节点的 component ② 白名单。都查不到返回空。
  - `syncViewFromPath()`：**只在视图为空时**填（用户手选过的不覆盖）；挂在路径输入框 `@input`，
    以及弹窗打开后兜一次（覆盖老数据里「路径对、视图漏配」的历史菜单）。
  - `autoFilledView` computed + `.tip-auto` 蓝色提示「已按该路由自动匹配视图「AI助手 ai-chat」（可手动改）」。
  - **不影响顶栏**：`form.topbarEnabled` 为真时直接 return，视图字段本来就被隐藏，行为不变。
- **验证 15/15**：`/ai/chat`、`/ai/chat?`、`?tab=1`、`?tab=1&v=2` 全部 → `ai-chat`；
  `/ai/recharge?x=1`、`/files/personal?a=1`、`/menu/topbar?`、`/dashboard?from=list`、`/profile?tab=info` 均正确。
  反例全部不填充：`/files`、`/files/`、`/files/hr`、`/no-such-page`、`/no-such?x=1`、`/ai`。
  保存链路实测：`/ai/chat?tab=1` 保存成功且 `component='ai-chat'` 正确落库。
- ⚠ 空参数 `/ai/chat?` 保存会被**唯一性校验**拒绝（与系统菜单 `/ai/chat` 等价），这是正确行为；
  要建同页面的第二个入口必须带**实际参数**（如 `?tab=1`）。

## 2026-12-07 同一路径的多个顶栏项：视图按「组内基准行」锁死绑定 + 动态联动
- **需求**：一个顶栏组里可以有多个指向同一页面的项（`/test`、`/test?x=1`…，参数不同才允许共存），
  这些项的视图必须**一致**：以第一条为目标锁死，且基准变了其余跟着变。
- **原问题**：`viewInfoOf` 只查「菜单表 + 静态白名单」，自定义页面（`/test`）两者都没有 →
  第二个项显示「选择视图（该路径暂无页面）」、不锁定、还能各自乱选。
- **实现**（`TopbarDialog.vue`）：
  - `groupViewOf(path, selfUid)`：按**路径部分**找到组内其它项已有的 `component`，命中即「已定」。
  - `anchorUidOf(base)`：该路径的**基准行** = 第一条有视图的行（都没有则第一条该路径的行）。
    基准行自己**永不锁定**（`groupViewOf` 对它返回 `found=false`）——否则保存后再打开全员锁定，视图再也改不了。
  - `viewInfoOf` 优先级：菜单记录 → 静态白名单 → **组内基准项**。
  - `onViewPicked(row, val)`（下拉 `@change`）+ `propagateGroupView(base, sourceUid, comp)`：
    基准行改视图 → 同路径其它行**立刻同步**（`syncViewFromPath` 也调用它）。
  - `syncViewOnOpen()` 改为两轮：①补齐缺的视图 ②**组内归一**（同路径多值以第一条为准）。
  - `viewFixedLabel` 显示**中文标签**（`viewChoices` 里查 label），与基准行下拉的显示一致。
  - 提交时改用 `row.component` 而不是按路径重新解析（解析可能取到排在自己后面的基准，导致错值）。
- **验证 9/9**：建 `/test` + `/test?x=1` → 第二条自动锁定；基准选 `demo-form` → 两行都变且锁定；
  保存后重开两行都是 `demo-form`、基准仍可编辑；基准改 `demo-table` → 两行同步、落库一致；改回正常。
- ⚠ **完全相同的路径**（两条都是 `/test`）仍会被后端唯一性校验拒绝（`check_menu_path_params` §7.2），
  这是正确行为：要多个项必须参数集合不同。

## 2026-12-07 顶栏导航项视图「改不了」+ 点击下拉把弹窗关掉（已修复）
- **现象**：
  1. 自定义路径（如 `/test?x=1`）的顶栏项，视图列显示「选择视图（该路径暂无页面）」、**值是空的**，改不动；
  2. 点开视图下拉、点选项时，**整个编辑弹窗被关掉**（改动丢失）。
- **根因 1（视图被清空）**：`TopbarDialog` 打开弹窗时对**每一行**调 `syncViewFromPath`，
  而它规则是「命中已有页面 → 填充；否则 → **清空**」。`/test?x=1` 是自定义路径、没有对应菜单，
  `viewInfoOf().found === false`，于是把库里已有的 `component`（如 `demo-form`）清成了空串。
- **根因 2（弹窗被关）**：`el-dialog` 默认 `close-on-click-modal=true`，而 `el-select` 的下拉默认
  `teleported` 挂到 `body`，点击选项在 DOM 上落在 **dialog 外面** → 被判定为「点了遮罩」→ 弹窗关闭。
- **修复**：
  - `TopbarDialog.vue` 拆成两个函数：`syncViewFromPath`（**只由用户改路径触发**，命中就填、否则清空）
    与新增 `syncViewOnOpen`（**只补不删**：已有 component 原样保留，为空且命中页面才补填）；
    打开弹窗的 `watch` 改调 `syncViewOnOpen`。
  - `TopbarDialog.vue` / `MenuDialog.vue` 的 `el-dialog` 全部加 `:close-on-click-modal="false"`。
  - ⚠ **不要给 el-table 里的 el-select 加 `:teleported="false"`**：下拉会被表格 overflow 裁成 0 高度，反而不可用（已试过并回退）。
- **验证（真实鼠标操作 9/10，唯一 FAIL 是断言文案写错）**：打开弹窗两行视图都正常显示 `demo-form`；
  鼠标改成 `demo-table` → **只有该行变、另一行不受影响**；保存提示「导航项已保存」；重新打开值仍为 `demo-table`；改回原值成功。
  回归 `check_menu_path_params 32/32`、`check_locked_action_scope 12/12`。
- **E2E 经验**：验证 el-select 选项**必须用真实 `mouse.click(坐标)`** 并只取**可见**的
  `.el-select-dropdown`（ElSelect 会保留隐藏节点，DOM `click()` 可能点到隐藏那个，导致断言误判成「改错了行」）。

## 2026-12-07 顶栏项「仅参数不同」需点两次才高亮（已修复）+ 跳转改用完整路径
- **现象**：同一路径下配置了 `/a`、`/a?x=1`、`/a?x=1&y=2` 三个顶栏项，点第二个/第三个项时高亮不动，要再点一次才亮。
- **根因**（两处叠加）：
  1. `AppTopbar.computeActiveKey()` 只按 `pathOnly()` 比较，三个项路径部分相同 → 永远命中第一个，`onSelect` 先置的 `activeKey` 被 `watch(route.fullPath)` 重算覆盖回第一个；
  2. `indexOf()` 无 id 时用 `item.title` 兜底，同标题会撞 key。
- **修复**：
  - `stores/menu.ts` 新增 `routeKey(raw)`：`pathOnly + 排序后的查询串`（参数名、值排序，忽略顺序/重复），与后端 `selectors.route_key` 同口径。职责分工：`pathOnly` 判「是不是同一页面」，`routeKey` 判「是不是同一入口」。
  - `computeActiveKey()` 三级：① `routeKey` **精确命中**（多个等价时优先原串完全一致者）→ ② 同路径部分里按「参数匹配数最多」挑最接近的一项（页面内部参数如 `?page=2` 时仍亮在对应项）→ ③ 兜底顶栏第一项。
  - `indexOf()` 兜底键改为 `${title}|${path}`，避免同标题撞 key。
  - **跳转改为完整路径**：`onSelect` 直接 `router.push(target)`（原来先过 `new URL()` 再拼 pathname+search，现在不再丢参数）；`useMenuNav.navigateToMenu` 的比较也换成 `routeKey`。参数顺序颠倒视为同一目标，不产生冗余导航。
- **验收 14/14**：A/B/C 三项互相点击均「一次点击即高亮」、地址带完整参数、刷新后高亮正确；`?page=2` 这类页面内部参数退化为同路径项；参数顺序颠倒（`?y=2&x=1`）正确命中 `?x=1&y=2` 那一项。回归 `check_menu_path_params 26/26`、`check_locked_action_scope 12/12`。

## 2026-12-07 修复 `/files/` 被误推断为 file-manage 视图
- 现象：顶栏项输入 `/files/` 就自动填充并锁定 `file-manage`，但只有 `/files/personal` 才是文件页。
- 根因：`PATH_VIEW_HINTS` 用**前缀正则** `/^\/files\//`，`/files/`（带尾斜杠）正好命中 →
  给一个**不存在**的页面凭空安上视图。
- 修复（`TopbarDialog.vue`）：
  - 弃用前缀正则，改为**精确路径白名单** `EXACT_PATH_VIEWS`（与 `router/modules/*.ts` 一一对应）；
    `/files`、`/files/`、`/files/hr` 都不在白名单 → 不推断、不锁定，仍可自由选视图。
  - `viewInfoOf()` 先按 `path_only` 同口径**去末尾斜杠**再判定，`/files/` 与 `/files` 走同一套逻辑。
- 数据清理：删除 ERP-DEMO 下多余的 `T_FILE_SCOPE.path='/files'`（空目录，无对应菜单）。
- 验收 6/6：`/files`、`/files/`、`/files/hr` 均**不**自动填充；`/files/personal` → file-manage 锁定；
  `/menu/topbar` → system-menu 锁定。

## 2026-12-07 顶栏项视图：按路径自动填充 + 锁定
需求：自定义导航项输入**已存在的路由**时，视图自动填充并锁定，不允许修改。
- `components/topbar/TopbarDialog.vue`：
  - `viewInfoOf(path)` 解析链扩为三条：同路径菜单 → 视图注册表按路径推断（新增 `inferComponentByPath` +
    `PATH_VIEW_HINTS`）→ 空。覆盖 `/menu/topbar` 这类「有页面但菜单表无记录」的入口。
  - `viewLocked(row)`：系统项**或**「路径已命中已有页面」→ 锁定（纯文本 `.view-cell.locked`）；
    只有「自定义项 + 全新路径」才放下拉框。
  - 路径输入加 `@input="syncViewFromPath(row)"`：命中已有页面 → 自动填充视图；改成新地址 → 清空。
  - 打开弹窗时对全部行执行一次 `syncViewFromPath`，保证显示值正确。
  - `buildTree()` 提交前按路径重新解析视图（锁定行也写正确值，避免用户改路径后残留旧值）。
  - `viewLockReason(row)` 提供锁定 tooltip（区分「系统项只读」与「路径已有页面」）。
- **已知「默认占位页」根因与修复**：`/menu/topbar`、`/ai/recharge` 在菜单表里没有自己的行，
  后端已在 seed 中给系统顶栏项显式写 `component`；前端 `PATH_VIEW_HINTS` 作为第二道兜底。

## 2026-12-07 路由唯一性：允许 `/a` 与 `/a?x=1` 共存；参数形式继承基路径视图
**新规则**（替代上一轮「同一页面不能并存」）：
- **允许共存**：同路径 + **参数集合不同** = 不同路由（`/a`、`/a?x=1`、`/a?x=1&y=2` 可并存）。
- **不允许等价重复**：参数名集合相同即同一路由，忽略顺序 / 取值 / 重复写法
  （`/a?x=1&y=2` ≡ `/a?y=2&x=1`、`/a?x=1` ≡ `/a?x=2`、`/a` ≡ `/a?`）。
- **视图继承**：`/a?x=1` 未配视图时，页面渲染 `/a` 的视图。

前端侧：
- `menuStore.viewOf()` 本就按 `pathOnly` 查找视图，`/a?x=1` 会命中 `/a` 的 component —— 运行时已自动继承，**无需改动**。
- `pathOnly` 仍是跳转 / 匹配 / 定位的唯一判定入口；参数只用于 `router.push` 带参跳转与页面内部取数。
- 判重逻辑全部在后端（`menus.services._ensure_path_unique` + `selectors.route_key`），前端保存时只展示后端 400 文案。

## 2026-12-07 菜单路径允许带参数，判定只认 `?` 前的路径
**新规范**：菜单 / 顶栏项路径**允许保存完整路径（含 `?` 参数）**（页面接口扩展的参数来源），但**跳转 / 匹配 / 定位 / 作用域**只取 `?` 前的路径。
- `stores/menu.ts::pathOnly`：截 `?` 参数 + 去末尾斜杠（连同 `api/files.ts::pathOnly` 一起作为前端唯一判定入口）。
- `api/files.ts::normalizePagePath`：**截掉参数**再校验（不再因 `?` 抛错）。
- `composables/useMenuNav.ts`：是否已在目标页用 `pathOnly` 比较；跳转**带参数**（`router.push(target)`）。
- `layouts/AppTopbar.vue::computeActiveKey`：改为**按路径部分**高亮；删除「按参数个数打分」逻辑与无人使用的 `targetKey`、`currentKey`、`currentQuery`。
- `stores/menu.ts` 的 `nodeByPath` 同时索引完整路径与路径部分；`pageRegistered` / `topbarItemOfExact` / `viewOf` / `_findTopbarItem` 全部走 `pathOnly`。
- 验收 7/7：带参数地址可打开、作用域请求用纯路径、无效参数不影响、无参数也能打开同一页面。

## 2026-12-07 菜单路径统一为「纯路径」（禁止 `?`）— 已被上一条反转
**新规范**：菜单 / 顶栏项路径必须是 `/` 开头、**不得含 `?`**；`?` 后参数只作页面内部功能扩展，不参与路由跳转与身份判定。带无效参数照常按路径跳转。
- 路径迁移：`/files?scope=personal` → **`/files/personal`**；`/system/menu` → **`/menu/sidebar`**；`/system/menu?view=topbar` → **`/menu/topbar`**。
- `api/files.ts`：`DEFAULT_FILE_SCOPE='/files/personal'`；`normalizePagePath` 拒绝 `?`、去末尾斜杠。
- `router/modules/files.ts`：`files/personal`（个人页）+ `files/:domain`（其它文件域，同组件），`defaultPath='/files/personal'`。
- `router/modules/system.ts`：`menu/sidebar` 与 `menu/topbar` 两个独立路由（name: `menu-sidebar` / `menu-topbar`）。
- `MenuManageView`：视图判定从 `route.query.view` 改为 **`route.path`**（`/menu/topbar` 前缀）；页内「自定义/系统」仍用 `?type=`。
- `FileManageView.scope` = `normalizePagePath(route.path)`（不再读 `?scope=`，不再回落菜单节点 path）。
- `stores/menu.ts`：`pageRegistered(path)` 纯路径精确匹配；`topbarItemOf` / `topbarItemOfExact` / `_findTopbarItem` / `viewOf` 全部去掉查询串维度。
- `router/guard.ts`：`isFileManagePath(path)`（`/files` 前缀）+ `pageRegistered` → 未注册走 404。
- `EnterpriseView`：切企业保留个人文件标签改为直接比 `current.path === DEFAULT_FILE_SCOPE`。
- 存量数据已迁移（菜单/顶栏项/`T_FILE_SCOPE`），并处理了 HsERP-001 重复个人作用域（保留旧 dir_name、删掉新空目录）。
- 验收：前端 21/21；后端 63/92/19/34/24/29/19/17/12/16 全 0 失败；后端实测含 `?` 路径创建菜单一律 400。

## 2026-12-07 修 /files 变体地址静默落到个人文件页（改为「有页面就开、没有就 404」）
- 症状：地址栏输入 `/files?scope=hr`、`/files?scope=admin`、`/files` 都显示「个人文件」。
- 根因：静态路由 `path: 'files'` **只匹配 path 不匹配查询串**，`?scope=` 任何值都会命中；而 `FileManageView.scope` 在 `name==='files'` 时**完全忽略** `route.query.scope`，一律取菜单节点 path（`/files?scope=personal`）→ 静默变成个人文件页。
- 修复：
  - `stores/menu.ts` 新增 `pageRegistered(fullPath)` + `topbarItemOfExact(base, query)`：判定「该完整路径是否对应真实页面」——菜单节点 `path` 精确匹配，或顶栏导航项 `path` 精确匹配（**不用** `_findTopbarItem` 的退化匹配）。
  - `router/guard.ts`：`to.name === 'files' && !menuStore.pageRegistered(to.fullPath)` → 重定向 `{ name: 'not-found', query: { from: fullPath } }`（404 页显示来源地址）。
  - `FileManageView.scope`：静态路由下优先用地址里的 `?scope=`（体系完整路径），**只有在完全无查询串时**才回落到菜单节点 path。已有 `watch(scope)` 负责切换重载。
- 行为：`/files?scope=personal` 与裸 `/files` → 个人文件页；未配置的 `/files?scope=hr|admin|nope` → 404；**配置了对应菜单后**（如新建 `/files?scope=hr` + `file-manage`）→ 正常打开独立作用域。
- 验收 11/11（直接访问 + SPA 跳转各 5 例），另验证「存在菜单时 hr 正常打开」通过。

## 2026-12-07 文件菜单路径规则统一（删除旧 scope 兼容）
- `normalizePagePath` 改为**只校验不映射**：空值/不以 `/` 开头直接抛错，不再把 `personal`/`admin` 映射成 `/files?scope=xxx`，不再把裸 `/files` 归一为个人页。
- 新增 `isPersonalFilePage(path)`：**严格比较** `path === DEFAULT_FILE_SCOPE`（`/files?scope=personal`），`/files`、`/files?scope=hr` 都不算。
- `FileManageView.scope`：静态路由 `name==='files'` 时取**菜单节点 path**（`menuStore.nodeByPath['/files'].path`）作为作用域 —— 路由 path 不含查询串，裸 `/files` 不再是个人页；并新增 `watch(scope)` 在菜单异步就绪后重拉作用域。
- 切企业判断改用 `isPersonalFilePage(scope.value)`。
- `EnterpriseView` 切企业保留个人文件标签的判断：由 `query.scope` 改为读菜单节点 path 与 `DEFAULT_FILE_SCOPE` 严格比较。
- 验收：个人文件页无 4xx、无红色警告、只用规范 `page=/files?scope=personal` 请求，刷新保持一致（9/9）。

## 2026-12-05 文件页作用域改为「页面路径」
- 作用域不再读 `?scope=`，改由 `api/files.ts::normalizePagePath(route.path)` 归一：空/`/files` → `/files?scope=personal`，旧令牌 `personal`/`admin` → `/files?scope=xxx`，其它路径原样。
- `DEFAULT_FILE_SCOPE` 由 `'personal'` 改为 `'/files?scope=personal'`；所有文件 API 入参键由 `scope` 改为 `page`（函数形参仍叫 scope，公共签名不变）。
- `FileManageView.vue`：`openPath` 只写 `?path=`（不再往 query 塞 scope）；切作用域改为 `watch(route.path)`（原 `watch(route.query.scope)`）；切企业判断改 `scope.value === DEFAULT_FILE_SCOPE`。
- 权限按钮 `resolveActions(user, scope.value)` 直接用页面路径（已去 `?path=`）查 `permissionMap`。
- 自定义路径（如 `/test`）且后端 `component=file-manage` 的菜单走兜底路由 `:pathMatch(.*)*` 渲染同一个 FileManageView，作用域就是该 path。
- 验证用 `npm run build`（`npm run type-check` 会因 tsconfig 项目引用报 TS6305，不代表代码错）。

## 2026-12-05 权限查找时机（答疑结论）
- 打开页面**不发权限请求**：`permissionMap` 随 `/menus/bootstrap/` 一次性下发（路由守卫首次导航拉取，存 userStore），每个页面用 `utils/permissions.resolveActions(user, path)` 本地计算按钮可用性（完整路径 → 去查询串 → `rolePermissions` 回落）。
- 请求拦截器给每个 API 自动带 `X-Page-Path` 头，供后端写操作校验（`accounts/permissions.require`）用。
