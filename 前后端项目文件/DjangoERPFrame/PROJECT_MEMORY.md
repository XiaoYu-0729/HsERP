# DjangoERPFrame · 项目记忆（Django 后端）

> 最后更新：2026-12-08。记录项目长期有效的事实，供后续会话直接复用。

## 后端视角：同一路由多参数是合法的（2026-12-08）
- 菜单之间只要 `param_pairs` 不同就能共存（`/ces?x=8` 与 `/ces?x=66&y=1` 都合法），
  所以**前端必须能区分它们**，不能按基路径合并。
- 后端接口一律按**完整 path** 存取（`Menu.path` 存原串），没有"基路径身份"的概念，
  前端不要自行截断后再查。
- 前端需要按完整路径取菜单节点的所有位置（高亮 / 页签 / 占位页标题 / 组件 key），
  统一走 `menuStore.nodeOfFullPath(fullPath)`。
  相关修复见 `Vue3ERPFrame/PROJECT_MEMORY.md`「同路由多参数」两条。

## 服务启动前置：SQL Server（2026-12-08）
- `MSSQLSERVER` 的 StartType 是 **Manual**，机器重启后不会自动起。
- 症状：Django 进程在跑、`manage.py check` 也过，但所有业务接口超时；
  日志 `pyodbc.OperationalError ('08001', ... (10061) 目标计算机积极拒绝)`。
- 处理：`Start-Service MSSQLSERVER`（+ `SQLBrowser`），再重启 Django。
- 健康检查认 `GET /api/system/health/` 返回 200，不要只看进程在不在。

## 两套比对口径别混用（2026-12-08）
- `param_pairs`（完整路由）：只用于**同一体系内部**判重 —— 菜单之间、顶栏项之间。
- `paths_conflict`（只比路径部分）：只用于**跨体系**隔离 —— 侧边栏 ↔ 顶栏。
- 同一个 `/a?x=1` 与 `/a?x=4`：菜单之间 ✅ 共存，跨栏 ❌ 冲突。
- `selectors.route_key` / `param_signature` / `path_in_list` 都**不再用于判重**
  （`path_in_list` 已删除，无调用方）。

## 侧边栏视图约束（2026-12-08 最终口径）
- **只对未启用顶栏的侧边栏菜单生效**；启用顶栏的菜单、顶栏项都不受这条影响。
- **新增**：全新路由 → 视图可自选（用请求的 component）；
  **同路由已存在** → 强制用已有菜单的 component（`_same_route_open_menu`）。
- **同路由 = `path_only` 相同**（忽略 `?`）：`/cse`、`/cse?x=1`、`/cse?y=1` 算同一条。
- **编辑**：一律解锁；改完 `sync_views_by_path(..., scope='menu', menu_type=当前通道)`。
- 三条隔离：`scope='menu'` 不碰顶栏；`menu_type` 不跨侧边栏通道；`enterprise_id` 不跨企业。
- ⚠ **测试时注意**：用系统侧边栏的路径（如 `/dashboard`）验证"新增锁视图"**不会锁** ——
  新建的是自定义侧边栏，`menu_type` 不同。这是规则正确，别误判成 bug。

## 侧边栏↔顶栏 路径部分互斥（2026-12-08 调整，双向）
- **判据**：`selectors.paths_conflict(a,b)` = `path_only(a) == path_only(b)`。
  只比 `?` 之前、**完全相同**才冲突；**父子路径是不同页面，放行**（`_is_child_path` 已删）。
- **两条对称规则**：
  ① `_ensure_path_not_taken_by_topbar`（菜单侧，`create_menu`/`update_menu`）：
     未启用顶栏的菜单不能与顶栏项同路径部分；
  ② `_ensure_topbar_path_not_taken_by_menu`（顶栏侧，`_create_items`）：
     顶栏项不能与未启用顶栏的菜单同路径部分。
- ⚠ **② 必须 `.exclude(topbar_enabled=True)`**：启用顶栏的菜单是"启动顶栏"的入口，
  路径本就取自组内导航项（`_assert_path_from_topbar`），拦了顶栏模块就没法配置。
- **回归脚本注意**：早期用例用 `/qa/p-*` 同时建菜单+顶栏项，新规则下会被拒并**裸抛异常中断脚本**。
  顶栏用例请改用独立前缀（`/qa/tb-*`）。

## 侧边栏↔顶栏 基础路径硬隔离 + 双通道联动（2026-12-08 最终）
- **隔离**：`_ensure_path_not_taken_by_topbar` —— 侧边栏未启用顶栏时，
  不得与顶栏项**同基础路径或互为前缀**，参数不同不能绕过。
  判据 `selectors.paths_conflict`，**按路径段边界**（`/test2` 不被 `/test` 误伤）。
- ⚠ **粗筛要双向**：把侧边栏 base 的每一级祖先都 startswith 查一遍，
  否则「顶栏 `/test/a/b` + 侧边栏 `/test`」的反向前缀会漏检。
- **联动拆两条通道**：`sync_views_by_path(..., scope=)`：
  - 保存顶栏项 → `scope='topbar'`，只改顶栏项（跨组），不碰侧边栏；
  - 编辑菜单 → `scope='menu'`，只改侧边栏菜单，不碰顶栏；
  - `'both'` 仅 seed 使用，业务代码不要传。
- **各自内部的参数能力没变**：`_ensure_path_unique`（菜单间）与
  `_ensure_topbar_item_path_unique`（顶栏间）仍用 `param_pairs`，参数不同可共存。
  本条**只**隔离侧边栏 ↔ 顶栏这一对。
- 回归：`check_menu_path_params.py` §2.2（15 条）+ §7.2c（9 条）。

## 视图联动 sync_views_by_path（2026-12-08）
- **一个函数管三件事**：企业内、按 `path_only` 基础路径、把视图写进 **TopBarItem（跨顶栏组）+ Menu**。
- 签名：`sync_views_by_path(base_paths, component, enterprise_id, *, lock_menu_ids=None)`。
  `component` 必须是**调用方显式的目标值** —— 旧版靠"最近更新"猜，会取错。
- **企业隔离硬约束**：查询和写入都带 `enterprise_id`（含 `topbar__enterprise_id` 条件），
  系统内置项（`enterprise_id=''`）参与但顶栏组本身也必须在同企业/系统组。
- 调用点：
  - `_replace_items` → `_sync_submitted_views`：**从库里读回**本组刚落库的视图（含参数继承结果）再联动；
  - `update_menu`：只在"提交了 component 且与 `old_component` 不同"时反向联动（避免无谓写库）。
- **新增 vs 编辑**：`create_menu` **丢弃**请求里的 `component`（新增不能自选视图）；
  编辑是唯一改视图入口。前端 `MenuDialog` 同步这个规则。
- `_inherit_component_from_base` 已扩展：同基础路径菜单 → 顶栏项。
  原来「无参数路径直接返回空」，导致 `/test` 继承不到顶栏的视图，已修。

## 判重统一为「完整路由」（2026-12-08 最终口径）
- **唯一口径** `(path_only, param_pairs)`，即 `selectors.param_pairs`。三处共用：
  `_ensure_path_unique`（菜单间）、`_ensure_path_not_taken_by_topbar`（菜单 vs 顶栏）、
  `_ensure_topbar_item_path_unique`（顶栏间）。
- **参数值不同 = 不同路由 = 允许**：`/test?x=2` 与 `/test?x=4`、`/test?x=4&y=3` 可共存。
  顺序颠倒 / 空参数 / 尾斜杠仍算重复。
- ⚠ **`route_key`（参数名集合）已不再用于判重**，仅保留兼容。别再拿它判断"是不是同一路由"。
- 口径演进史：原菜单侧用 `route_key`（只看参数名，`?x=2` 与 `?x=4` 判重复）；
  窗口侧一度只比 `path_only`（更严，把 `?y=2&x=1` 也拦了）——两者都已统一到 `param_pairs`。

## 菜单不得占用顶栏路由（2026-12-08）
- **规则**：未绑定顶栏的菜单不能占用顶栏项已用的路由；**绑定了**顶栏组才允许复用组内导航项路径。
- **实现**：`_ensure_path_not_taken_by_topbar(path, topbar, topbar_enabled, enterprise_id)`。
  `topbar_enabled=True` 直接跳过（那条走 `_assert_path_from_topbar`，更严：必须在组内）；
  否则按 `selectors.path_only` 扫所有顶栏组，命中即 400。
- **口径**：只看路径部分 —— `/test?x=3` 与顶栏 `/test?y=2&x=2` 同一页面，参数不同也算占用。
- 企业隔离：系统顶栏组全平台约束，企业自定义组只约束同企业。
- `create_menu` 每次判；`update_menu` 仅在"显式提交 path 或关闭顶栏"时判，
  **不要**改成无条件判 —— 历史脏数据会把无关编辑全部拦死。
- ⚠ `_ensure_path_unique` 只查 `Menu` 表，历来不看 `TopBarItem`，别指望它拦住这类冲突。

## 视图跨顶栏组同步（2026-12-08）
- **规则**：视图是**路径的属性**，一个基础路径全局只有一张视图。
  `/test`、`/test?x=2`、`/test?y=1&x=2` 视为同一页面，任一组改了视图，其它组同路径项必须一起变。
- **实现**：`menus.services.sync_views_across_topbars(base_paths)` —— 保存某组导航项后调用，
  按 `selectors.path_only` 归组，选权威值（菜单表 `component` → `updated_at` 最大的那条），
  写回**所有顶栏组**同基础路径项。`_replace_items` 末尾调用，只同步本次提交涉及的路径。
- **注意**：只处理"保存"这一个时机，历史脏数据会在下次保存同路径时被自动纠正。
  前端另有内存表（`platformViews`）负责会话内即时性，两者互补，不要混为一谈。

## 启动注意（2026-12-05，2026-12-08 修正）
- 启动命令（后台）：`.venv/Scripts/python.exe manage.py runserver 127.0.0.1:8000`（带 StatReloader 便于热重载；
  需要免重载时加 `--noreload`）。
- **启动前必须确认 Windows 服务 `MSSQLSERVER` 已运行**（PowerShell：`Start-Service MSSQLSERVER`）。
  它的**启动类型是 Manual**，开机不会自启，每天第一次启动都要手动拉起。
- ⚠ **数据库没起时会直接启动失败，不是"能起但接口不可用"**（2026-12-08 实测修正）：
  `check_migrations()` / `ensure_main_enterprise()` 在 app 初始化期连库，
  抛 `08001 目标计算机积极拒绝(10061)` → 主线程异常退出 → **端口根本没监听**。
  现象容易误判：后台进程显示 running，但 `netstat` 看不到 8000、curl 返回 000。
- ⚠ **这类崩溃留下的进程不会自愈**，StatReloader 也救不回来：必须 **kill 旧进程后重新 `runserver`**。
- 手工测连别用 `Trusted_Connection=yes`：项目是 SQL 账号认证，会报 `18452 登录失败`，
  容易误以为数据库没起 —— 判断数据库是否就绪**看服务状态**更快更准。
- 三服务启动顺序建议：SQL Server → Django(8000) → Spring(8080) → Vue(5173)。

## 项目定位
- HsERP 纯 API 后端：Django 5 + SQL Server（`DB_ENGINE=mssql`，其他引擎导入期阻断）。
- 前端：`../Vue3ERPFrame`（Vite 代理 `/api`、`/media`、`/jmreport` → `127.0.0.1:8000`）。
- 业务后端：`../SpringERPBusiness`（积木报表，`127.0.0.1:8080`），Django 通过 `X-ERP-Service-Token` 反向代理 `/jmreport/**` 与 `/api/biz/**`。

## 关键架构事实
- App 划分：`accounts`（账号/角色/登录）、`enterprises`（企业/bootstrap）、`departments`、`employees`（外部表映射）、`menus`（菜单/顶栏/seed）、`filestore`（文件存储）、`ai`（DSH facade 9000）、`report`（票据/反代/归属校验/AI预算）、`system`（日志/初始化）、`common`。
- 全部业务表 `managed=False`（3 张外部表 + 16 张 `T_*` 表），DDL 唯一来源 `docs/sql/sqlserver/*.sql`，由 `manage.py init_sqlserver` 执行；`migrate` 只建框架表。
- 认证：`EnterpriseModelBackend` 按 `(username, enterprise_id)` 匹配；账号企业内唯一且大小写敏感（`Chinese_PRC_CS_AS`）；超管账号名全局独占。登录必须带企业（下拉数据源 `GET /api/auth/enterprises/`，免登录、60 次/分钟、limit 上限 50）。
- JWT：access 300 秒；refresh Cookie（`erp_refresh_token`）1 天 / 7 天免登录；会话有效期 = 登录所选凭证有效期，`JWT_SESSION_MAX_TTL` 只作硬上限。
- 权限双轨：`User.role`（superuser/admin/user）管管理面入口；`Role(kind='role')` 管可见范围与操作位，解析入口 `permissions._effective_actions()`（页面级 → 菜单级 → `Role.actions`，fail-closed）。
- 启动期自动执行仅两处 `ready()`：`enterprises.ensure_main_enterprise()`、`filestore.ensure_storage()`；`AiConfig` 无 `ready()` 不探测 DSH。
- 初始化顺序：`init_sqlserver` → `enterprise_scope_upgrade --apply` → `migrate` → `seed_menus [--with-admin]` → 启动。
- 文件存储根 `FILE_STORAGE_ROOT`（默认 `D:/HsERP_FIle`）；建企业/建号目录先行（失败 500 回滚），删号删除不阻断。
- 中间件顺序：Security → Session → CORS → Common → CSRF → Auth → JWT → Message → XFrame → ApiAccessLog → OperationLog（最后）。
- 报表入口 `GET /api/report/entry/` 只做「可见性校验 → 签 60 秒票据 → HEAD 探活」，**已移除建 `report` 作用域目录的逻辑**（报表数据全在 Spring 侧）。
- 员工 lookup 接口返回 `id/number/name/depaId/depaName` + `state/audited/bindable/bindBlockReason`；部门-企业桥表 `T_DEPT_ENTERPRISE` 已废弃（只存在于历史迁移 0002，归属以 `department.ENTERPRISE_ID` 列为准）。

## 回归入口
- `scripts/smoke_test.py`（主回归）+ 各专项 `scripts/check_*.py`；一致性命令：`check_topbar_bindings`、`check_topbar_ownership`、`check_role_topbar_scope`、`check_role_action_scope`、`ensure_file_scopes`、`prune_demo_data`、`prune_orphan_personal`。
- 约束文档（唯一权威）：`D:\HsERP\约束文件\`（00-索引 + 01~09 模块 + 表设计/）。

## 2026-12-07 顶栏项判重改为「参数值也不能相同」+ **跨顶栏组**生效
- **现象**：`files-nav` 有 `/test?y=2&x=1`，在 `sys-menu-nav` 再建一模一样的 `/test?y=2&x=1`，
  居然能保存成功（截图证据：两组各有一条）。
- **根因**：上一版 `_ensure_topbar_item_path_unique` 有两个设计缺陷：
  1. 判重口径是 `selectors.route_key = (路径部分, **参数名集合**)` —— **完全不看参数值**，
     所以 `/test?y=2&x=1` 与 `/test?y=2&x=1` 身份相同，但同一组内才查；
  2. 查询条件是 `TopBarItem.objects.filter(**topbar=topbar**, ...)` —— **只看本组**，
     我当初还刻意写了「不同顶栏组之间不受限」。跨组自然拦不住。
- **业务规则（用户确认）**：**参数名可以相同，参数值不能相同**；参数值重复 → 报「路径重复」。
- **修复**：
  - `selectors.py` 新增 `param_pairs(raw)`：取查询串的**完整键值对**（排序后）。
    顺序无关、空段忽略、同名重复保留；与只管参数名的 `param_signature` 并存，
    分别服务「菜单侧同一路由」与「顶栏项路径重复」两种口径。
  - `services._ensure_topbar_item_path_unique` 全部改写：
    - 判重身份 `(path_only, param_pairs)`；
    - 范围去掉 `topbar=` 过滤 → **全平台跨组**比对，报错带上冲突的顶栏组编码
      （`已被顶栏组「files-nav」的导航项「test01」使用`）；
    - 错误文案改为「路径重复：…；参数名可以相同，但参数值不能重复，请换一个参数值」；
    - `seen_paths` 继续拦住「同一次提交内写两条重复路由」（先删后建，库里查不到）。
  - 菜单侧 `_ensure_path_unique` **不动**（口径仍是参数名集合，`/a?x=1` 与 `/a?x=2` 仍算同一路由）。
- **编辑已入库项**：`_replace_items` 是「先删本组自定义项 → 再 `_create_items` 判重」，
  那时自己的旧记录已不在库里；靠 `exclude_id` + `seen_paths` 保证不误报。
  实测：原样重存 / 只改标题 / 改参数值 三种都不报重复。
- **回归**：`check_menu_path_params` 由 32 → **39 项**，新增：
  跨组完全相同被拒绝、跨组不同参数值允许、参数值相同（顺序颠倒/双 &）被拒绝、
  同值单参重复被拒绝、原样重存/只改标题/改参数值不误报。
  `check_locked_action_scope 12/12`、`check_action_scope_cleanup 17/17` 全 0 失败。
- **前端实测**：界面提示 `路径重复：「/test?y=2&x=1」已被顶栏组「files-nav」的导航项「test01」使用…`；
  改成 `/test?y=9&x=1` 后保存成功。
- **文档**：`约束文件/10-路由规范.md` §3 重写顶栏项判重小节（口径、跨组范围、编辑不误报）。

## 2026-12-07 顶栏导航项缺唯一性校验（`/test?x=1&&y=2` 与 `/test?y=2&&x=1` 并存）
- **现象**：同一顶栏组里两条等价路由（参数顺序不同 + 双 `&`）可以同时保存，界面出现两个指向同一入口的项。
- **根因**：路由唯一性只做在**菜单**侧（`_ensure_path_unique` 在 `create_menu` / `update_menu` 里调用）；
  **顶栏项完全没有查重** —— `_create_items` 只做路径格式校验（非空、以 `/` 开头），
  而 `T_MENU_TOPBAR_ITEM` 又没有库级唯一索引（设计上允许不同顶栏组用同一路径），于是等价重复直接落库。
- **修复**：新增 `menus.services._ensure_topbar_item_path_unique(path, topbar, exclude_id, sibling_paths)`，
  在 `_create_items` 里每个节点写入前校验，口径与菜单侧一致（`selectors.route_key`）：
  - 允许 `/a`、`/a?x=1`、`/a?x=1&y=2` 共存（参数集合不同）；
  - `/a?x=1&y=2` ≡ `/a?y=2&x=1`、`/a?x=1` ≡ `/a?x=2`、`/a` ≡ `/a?`、`/a?x=1&y=2` ≡ `/a?x=1&&y=2` 全部判为重复 → 400；
  - 判重范围 = **同一顶栏组**：既查库里已有项，也查**本次提交里已处理的节点**
    （`_create_items` 新增 `seen_paths: dict[route_key, path]` 参数，递归下传，跨层级共享）；
  - 不同顶栏组互不影响（系统组与企业组各一份同路径项是正常的）。
  - 理由：整组替换是「先删后建」，只查库会漏掉「同一次提交里写了两条等价路由」这个场景。
- **回归**：`check_menu_path_params.py` 由 26 项扩到 **32 项**，新增 §7.2 顶栏项 6 项断言（共存、3 种等价拒绝、
  提交内等价拒绝、跨组允许）；`check_locked_action_scope 12/12`、`check_action_scope_cleanup 17/17` 全 0 失败。
- **数据清理**：已删除 ERP-DEMO 下 `ces`（`/test?x=1&&y=2`）与 `test`（`/test?y=2&&x=1`）两条脏数据。
- **文档**：`约束文件/10-路由规范.md` §2.1 补「双 `&`」对照行与顶栏项判重范围/`seen_paths` 说明；
  `01-菜单管理.md` 顶栏导航项约束新增「路径在同一顶栏组内唯一」条目。

## 2026-12-07 修复系统顶栏项视图为空（显示「默认占位页」）
- 现象：顶栏导航项「顶栏组管理」的视图标识显示「默认占位页」。
- 根因：`/menu/topbar` 与 `/menu/sidebar` 是**同一页面的两个入口**，侧边栏只需要一条菜单记录
  （`/menu/sidebar`，component=`system-menu`），`/menu/topbar` 在 `T_MENU_ITEM` 里没有自己的行 →
  前端 `viewInfoOf()` 按 `nodeByPath[path]` 查不到 → 回落「默认占位页」。
  另外 `/ai/recharge` 同样没有菜单记录，导致「充值」顶栏项视图也是空。
- 修复：**系统顶栏项在 seed 里显式声明 `component`**（系统项只读，界面不开放编辑，由 seed 维护）：
  - `seed_data.SYSTEM_TOPBARS` 补 `component`：`ai-nav` → `ai-chat` / `ai-recharge`；
    `files-nav` → `file-manage`；`sys-menu-nav` → `system-menu`（两项）。
  - `_sync_topbar_items` 新增 **component 同步**（原来只同步 path/icon/level/sort，改了 component 也不会落库）。
- 数据清理：删除遗留顶栏项「测试」(`/files?scope=test`，旧 scope 格式、无对应菜单 / 作用域)。

## 2026-12-07 路由唯一性改为「路径部分 + 参数名集合」，并支持参数形式继承视图
**新规则**（替代上一轮「/a 与 /a?x=1 不能并存」）：
- **允许共存**：`/a`、`/a?x=1`、`/a?x=1&y=2` 是三条不同路由，可同时存在（可分别作为菜单项 / 顶栏项）。
- **不允许等价重复**：参数名集合相同即为同一路由 —— 顺序 / 取值 / 重复写法都不计：
  `/a?x=1&y=2` ≡ `/a?y=2&x=1`、`/a?x=1` ≡ `/a?x=2`、`/a` ≡ `/a?`、`/a` ≡ `/a/`。
- **视图自动继承**：`/a?x=1` 未填 `component` 时，自动填充为基路径 `/a` 的视图；显式填写则以填写值为准。

实现：
- `menus.selectors` 新增 `param_signature(raw)`（参数名集合，忽略顺序/重复/取值，空参数=无参数）
  与 `route_key(raw) = (path_only, param_signature)`。
- `menus.services._ensure_path_unique` 改为按 `route_key` 判重（原按 `path_only` 判重会把 `/a?x=1` 误判为重复）。
- `menus.services._inherit_component_from_base(component, path, enterprise_id, exclude_menu_id)`：
  参数形式未填视图时继承基路径视图（本企业自定义菜单优先，其次系统菜单）；
  接入 `create_menu`、`update_menu`、顶栏项写入 `_create_items`。
- 前端 `menuStore.viewOf()` 本就按 `pathOnly` 查找视图，运行时已自动继承，无需改动。
- 回归 `check_menu_path_params.py` 扩到 **26 项**（新增共存、5 种等价重复、视图继承、显式覆盖）。
  全量：63/92/34/24/29/19/17/12/16/26 全 0 失败。
- 约束文档同步：`10-路由规范.md` 新增 §2.1（唯一性对照表）/§2.2（视图继承）、`01-菜单管理.md` §4、
  `04-文件管理.md` §4.3、`00-索引.md`。

## 2026-12-07 菜单路径允许带参数，判定只认 `?` 前的路径（反转上一轮的「禁止 ?」）
**新规范**：菜单 / 顶栏项路径**允许保存完整路径（含 `?` 参数）**，参数是页面接口扩展的参数来源；
但**跳转、路径匹配、菜单定位、作用域身份一律只取 `?` 前的路径**。
- 新增后端唯一判定入口 `menus.selectors.path_only(raw)`：截 `?` 参数 + `#` 锚点 + 去末尾斜杠。
  前端同口径 `stores/menu.ts::pathOnly`、`api/files.ts::pathOnly`。
- `menus.services._normalize_path`：**允许 `?`**，只校验 / 规范化路径部分（`/a/?x=1` → `/a?x=1`，参数原样保留）。
- `menus.services._ensure_path_unique`：**按路径部分判重** —— `/a` 与 `/a?x=1` 视为同一页面。
- `menus.services._assert_path_from_topbar`：用 `path_only` 比较（菜单带参、顶栏项不带参也算在组内）。
- `menus.selectors.jumpable_item_paths`：对外返回**纯路径**（跳转用）；`defaultPath` 判定用 `path_only` 比较。
- `menus.role_menu`：新增本地 `path_only`（避免与 `selectors` 循环导入）；`action_list_for` 按路径部分匹配
  （`path__startswith` 粗筛 + Python 精确比对，兼容库里带参数的菜单）；`_replace_action_scope`、
  `_replace_topbar_scope`、`_expand_stored_paths` 全部改用 `path_only` 比较。
- `filestore.scopes.normalize_page`：**截掉 `?` 参数**再校验（作用域永远存纯路径）。
- `filestore.scopes._page_registered`：改为「按路径部分匹配」（原 `path=page` 精确查询会让带参数的菜单注册不上，
  这是本轮发现的真实 bug）；`_live_scope_pages` 的 component 继承字典也改用纯路径做键。
- 前端：`normalizePagePath` 截参数；`useMenuNav` 比较用 `pathOnly`、跳转**带参数**（`router.push(target)`）；
  `AppTopbar.computeActiveKey` 改为按路径部分高亮，删除「按参数个数打分」的旧逻辑与无人使用的 `targetKey`。
- 新增回归 `scripts/check_menu_path_params.py`（18 项）覆盖无参/单参/多参/空参 × 保存/更新/截取/绑定/作用域/判重/权限。
- 全量回归：92/63/19/34/24/29/19/17/12/16/18 全 0 失败；前端 7/7。

## 2026-12-07 菜单路径统一为「纯路径」（禁止 `?`）— 已被上一条反转
**新规范**：菜单 / 顶栏项路径必须 `/` 开头、**不得含 `?`**；`?` 后参数只作页面内部扩展，不参与路由跳转与身份判定。
- `filestore.scopes.PERSONAL_PAGE` → **`/files/personal`**；`normalize_page` 增加「拒绝 `?`」+「去末尾斜杠」。
- `menus.services._normalize_path`：含 `?` 直接 400（提示「参数留给页面内部扩展」）；去末尾斜杠。
- `menus.services._assert_path_from_topbar`：改为**精确**比较，删除「去查询串」宽松匹配。
- `menus.role_menu`：`ACTION_LOCKED_FULL_PATHS=('/files/personal',)`、`TOPBAR_SCOPE_EXEMPT={('files-nav','/files/personal')}`；删除 `allowed_base`、「按 base 展开」兼容、`action_list_for` 的「完整路径 → 去查询串」回落；`_expand_stored_paths` 改为精确匹配。
- `menus.selectors._first_paths_of_bars`：`paths` 直接取纯路径集合。
- `menus.services._visible_topbar_paths`：去掉 base 展开。
- `seed_data`：`/files/personal`、`/menu/sidebar`、`/menu/topbar`。
- `system/views`：菜单使用统计仍剥离历史日志中的查询串（仅聚合口径）。
- SQL/模型：`T_FILE_SCOPE.path` 已有 `CK_FILE_SCOPE_PATH`（非空且以 `/` 开头）。
- 存量数据迁移：3 类路径全部更新；HsERP-001 出现新旧两条个人作用域，保留旧 `dir_name`（含用户目录）、删掉新生成的空目录。
- 顺带清理：22 条指向已删除用户的悬空 `T_FILE_PERSONAL` 锚点（历史删号未清锚点遗留）。
- 回归：63/92/19/34/24/29/19/17/12/16 全 0 失败。`check_startup_bootstrap` 有 6 项 FAIL 属测试假设「全库只有超管一个锚点」，多用户环境下不成立（非代码问题）。
- `check_locked_action_scope` 已改为先造一个 `/files/code` 顶栏项再断言（不再依赖 base 展开）。

## 2026-12-07 统一文件菜单路径规则（删除全部旧 scope 兼容）
- `scopes.normalize_page` 改为**只校验不映射**：必须非空且以 `/` 开头（否则 `ValueError`），长度 ≤ 255，查询串原样保留。**删除**：空值/`personal`/`/files` → `/files?scope=personal` 归一、`admin`/`hr` 令牌映射、`_PERSONAL_ALIASES` / `_SCOPE_RE` / `DEFAULT_SCOPE` / `DEFAULT_PAGE`。
- `PERSONAL_PAGE = "/files?scope=personal"` 是个人文件页的**唯一**判定值；`/files`、`/files?scope=hr` 等都不算。
- `is_file_page` 删除「视图标识为空且路径以 `/files` 开头」兜底 —— 现在**只看** `component == 'file-manage'`。
- `views._page` 只认 `page` 参数，不再接受 `scope`；非法/缺参统一抛 `BadRequest`（基类转 400）。
- `menus._normalize_path` 增加 `allow_blank` / `label`：路径**不得为空**、必须以 `/` 开头（`create_menu` 叶子必填；`update_menu` 仅原分组节点可留空；顶栏项仅纯分组节点可留空）。
- 删除 `scripts/migrate_file_scope_path.py`（开发状态无需老库升级）；`docs/sql/sqlserver/31_file_scope.sql` 增加 `CK_FILE_SCOPE_PATH`（非空且以 `/` 开头）与 `CK_FILE_SCOPE_KIND`，**已在当前库执行**。
- 脚本同步：`check_file_scopes`（63 项，含旧令牌/裸 `/files` 全部 400 的新用例）、`check_file_store`（补 `page=PAGE`）、`check_file_ops`（`?scope=` → `?page=`）。
- 回归：63/92/19/34/16/29/19/24 全通过；接口实测 personal/admin/hr/裸 files/缺参 全部 400，`/files?scope=personal` 200。

## 2026-12-05 删除文件管理页菜单/顶栏项：改为「按被删对象路径」定向清理
- 前一轮的 `purge_orphan_scopes` 全表巡检有两个缺陷：①`_live_scope_pages` 把**系统菜单**也算入口（seed 维护、
  企业删不掉），导致企业自建 `file-manage` 页面删菜单后仍被判「有人用」，`T_FILE_SCOPE` 行与磁盘目录都留下；
  ②关联关系靠"扫全表猜孤儿"，容易被残留顶栏项误导。
- 现在：`filestore.scopes.purge_scopes_for_pages(enterprise_id, pages, reason=, ignore_live=False)`
  —— **按路径定向清理**，`pages` 来自被删对象自身：
  - `delete_menu`：删前先收集该菜单 + 全部子菜单的 path（`Menu.objects.filter(id__in=ids)`）；
  - `delete_topbar`：删前收集组内导航项（含子项）路径（`_item_paths`，支持 RelatedManager）；
  - `_replace_items`：删前收集被移除的自定义项路径；
  - `update_menu`：清理**旧**路径（仅当路径确实变了）。
- `_live_scope_pages` 修正：**系统菜单 / 系统顶栏项不算入口**；顶栏项 component 为空时只继承同路径**自定义**菜单的 component。
- 失败降级：`_delete_scope_dir` 返回 `(ok, err)`；`_purge_scope` **先目录后记录** —— 目录删失败则**记录也保留**并记
  `ERROR`（企业/路径/目录名/原因），绝不强删；记录删失败同样只记 `ERROR`。`menus._purge_file_scopes` 再包一层 try，
  `delete_menu` 永不因清理失败而失败。
- 回归：`scripts/check_scope_cleanup_on_delete.py` 扩到 **34 项**（A 正常清理 6 组 + B 失败降级 3 组），全通过；
  `check_file_scopes 57/57`、`check_file_store 92/92` 无回归。
- 全表巡检 `purge_orphan_scopes` 保留，仅作存量兜底。

## 2026-12-05 删除菜单/顶栏项同步清理文件作用域（首版）
- 首版：`purge_orphan_scopes` + `_purge_file_scopes` 接入 4 处入口（已被上面的定向清理取代）。
- 已知语义变化：菜单删掉后重建同路径页面会生成**新的** UUID 目录（旧的已清理），不再复用。
- 已清理存量：c001 的 `/test` 孤儿作用域（顶栏项早已删除）已用 `purge_orphan_scopes` 清掉行与目录。

## 2026-12-05 文件作用域改为「页面路径」身份（scope_key → path）
- `T_FILE_SCOPE` 删除 `scope_key`，改为 `path`（绑定页面的完整路径，含查询串），唯一键 `UQ_FILE_SCOPE_PATH(enterprise_id, path)`；当前为开发状态，**不需要老库升级脚本**（`migrate_file_scope_path.py` 已删除）。
- **是不是文件页看视图标识**：`scopes.is_file_page(component, path)` —— 菜单 `component` 或顶栏项 `view_component` == `file-manage` 即文件页，**与路径写法无关**；兼容旧配置（视图标识为空且路径以 `/files` 开头）。顶栏项 `component` 为空时继承同路径菜单的 component。
- 由此 `/test`（+`file-manage`）会建独立企业目录，不再"点进去只能看到个人文件"；`/test` 但没填视图标识则不是文件页。
- `ensure_scope` 企业级路径要求**本企业已存在指向它的 `file-manage` 菜单/顶栏项**，否则 `ValueError`（页面未注册），不允许手搓参数开目录；个人文件页唯一免注册。
- 个人文件页规范路径常量 `scopes.PERSONAL_PAGE = /files?scope=personal`；`normalize_page` 归一：空/`personal`/`/files` → 个人页，旧令牌 `admin`/`hr` → `/files?scope=xxx`，其它路径原样保留。
- 文件接口入参 `scope` → `page`（旧 `scope` 令牌仍兼容）；`views._page()` 取代 `_scope()`；`services.*` 形参 `scope` → `page`。
- `PRESET_SCOPES` 已删除（重置/清理脚本的 `PRESET_SCOPES` 常量改为 `("/files?scope=personal",)`）。
- 回归：`check_file_scopes 57/57`、`check_file_store 92/92`、`check_file_ops 19/19`、`check_fs_recovery 16/16`、`check_init_and_storage 19/19`、`check_personal_binding 24/24`、`check_storage_layout 29/29`（后五个需 `manage.py shell -c "exec(open(...))"` 方式跑）。
- 约束文档已更新：`D:\HsERP\约束文件\04-文件管理.md`（§4 判定与生命周期、§7.1 权限、§9 页面约束、§10.1 升级）与 `表设计/04-文件管理表.md`。

## 2026-12-05 权限查找时机（答疑结论）
- 打开页面**不会**每次调用 `action_list_for`：权限覆盖表由 `menus/selectors.bootstrap()` 一次性随 bootstrap 下发（`action_scope_payload` → `permissionMap`），前端本地解析。
- `role_menu.action_list_for(role, page_path)` 只在后端**写接口**上被调用：`accounts/permissions._effective_actions` → `require/can`，页面路径来自请求头 `X-Page-Path`（`apps/common/middleware.py` 挂在 user 上）；无该头时退化为 `Role.actions`。
- 解析顺序：固定/锁定页恒全权 → 页面级 RoleActionScope（完整路径→去查询串）→ 菜单级（路径反查菜单 id 沿祖先链）→ `Role.actions`。
