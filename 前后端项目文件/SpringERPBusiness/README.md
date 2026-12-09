# SpringERPBusiness · ERP 业务后端

「一前端多后端」里的**业务后端**：Spring Boot 3.5.5 + Java 21 + 积木报表（JimuReport 2.5.6.1）。
当前落地的是「报表设计」（ERP 里挂在「系统管理」下，内嵌积木报表），同时为后续业务服务（订单、库存……）预留了统一的接入位。

```
浏览器（Vue3 :5173）
   │  /api/**            JWT（ERP 自己的登录态）
   │  /jmreport/**       报表页面与接口（Cookie 认人）
   │  /api/biz/**        预留：后续业务服务
   ▼
DjangoERPFrame :8000     ← 登录 / 菜单 / 角色权限 / 反向代理（唯一对外入口）
   │  X-ERP-Service-Token + X-ERP-Username/Enterprise…
   ▼
SpringERPBusiness :8080  ← 本服务：积木报表 + 业务能力（不直接暴露给前端）
   ▼
SQL Server（与 Django 同一个库：ERP 表 + jimu_* 报表元数据表）
```

## 1. 启动

```bash
# 1) 确认 SQL Server 已启动、DjangoERPFrame 的库可连（本机默认 127.0.0.1:1433 / database）
# 2) 首次运行：application-local.yml 里填本机口令（该文件已被 .gitignore 忽略）
# 3) 启动（默认 8080）
mvn spring-boot:run
```

启动时会自动执行 `db/jimureport.sqlserver.create.sql`（幂等，已存在的表跳过），
建出 16 张 `jimu_*` 元数据表；不想让它建表就设 `erp.report.init-schema=false`，由 DBA 手工执行。

验收：

```bash
curl http://127.0.0.1:8080/actuator/health          # {"status":"UP"}
curl -H "X-ERP-Service-Token: <令牌>" http://127.0.0.1:8080/jmreport/list   # 200
curl http://127.0.0.1:8080/jmreport/list            # 401（没有服务令牌）
```

## 2. 鉴权模型（与 Django 一致，不引入第二套账号）

| 层 | 凭证 | 谁校验 | 说明 |
|---|---|---|---|
| 浏览器 → Django | ERP JWT（`Authorization: Bearer`） | Django | 与其它 `/api/**` 完全一致 |
| 浏览器 → Django（报表页） | `erp_reports_ctx` Cookie（HttpOnly，只在 `/jmreport` 路径） | Django | iframe 导航带不了 Authorization，用短票换 Cookie |
| Django → 本服务 | `X-ERP-Service-Token`（共享密钥） | `ErpServiceTokenFilter` | 浏览器拿不到；本服务端口不对外 |
| 报表引擎内部 | `JmReportTokenServiceI` | `ErpJmReportTokenService` | 报表身份 = ERP 用户，管理员映射 `admin` 角色 + 全量权限位 |

要点：
* 报表页里**不会**出现服务令牌（`getToken()` 恒返回空串，避免把凭证渲染进 HTML）；
* 代理层每个请求都重新查库确认账号有效，禁用账号立刻失效；
* 新增业务接口时不要自己解析令牌，直接读 `ErpServiceTokenFilter.ATTR_*` 里的身份；
* **报表写操作（建文件夹 / 保存报表 / 数据源）依赖 `X-ERP-Can-Manage: 1`**：缺这个头，
  `getRoles` 只能给 `user`，权限位只有 `jmreport:view`，前端统一提示「没有权限」；
* 权限位是**精确匹配**（`OkConvertUtils.isIn` 用 `equals`，不支持 `*:*`），
  管理员的全量清单在 `ErpJmReportTokenService.ADMIN_PERMISSIONS`，升级积木报表后如新增
  `@RequiresPermissions` 需要补进去。

## 3. 目录

```
com.springerp.business
├── BusinessApplication        启动类（扫 org.jeecg.modules.jmreport，否则报表接口 404）
├── common/api/ApiResult       {code,msg,data} 信封，与 Django 对齐
├── config/ReportProperties    erp.report.* 配置（服务令牌 / 建表开关）
├── security/                  ErpServiceTokenFilter（令牌校验 + 身份透传）
├── report/                    ErpJmReportTokenService（报表免登）、JimuSchemaInitializer（建表）、
│                              ReportSkinFilter（给报表页注入皮肤，见 §6）
└── demo/DemoController        /api/biz/health：后续业务服务的样板
```

## 4. 新增一个业务服务（照抄 demo 包）

1. 建 `com.springerp.business.<domain>` 包，Controller 路径以 `/api/biz/<domain>` 开头；
2. 身份从 request attribute 取（`ATTR_USER / ATTR_ENTERPRISE / ATTR_CAN_MANAGE`）；
3. 返回 `ApiResult`；
4. Django 侧**不用改代码**：`/api/biz/**` 已经是通用转发通道（`apps/report/biz_proxy.py`），
   权限按需在 Django 里加（或在该 Controller 里判断 `canManage`）。

## 5. 配置项

| 键 | 默认 | 说明 |
|---|---|---|
| `server.port` | 8080 | 不要改成 8000/5173 |
| `spring.datasource.*` | `${DB_*}` | 与 Django 同一个 SQL Server |
| `erp.report.service-token` | `${JIMU_SERVICE_TOKEN}` | 必须与 Django 的 `JIMU_SERVICE_TOKEN` 相同 |
| `erp.report.init-schema` | true | 启动时建 `jimu_*` 表（幂等） |
| `erp.report.hide-brand-bar` | true | 隐藏报表页蓝色品牌条（只改外观，见 §6） |
| `jeecg.jmreport.ai.base-url` | `${JIMU_AI_BASE_URL:https://api.deepseek.com}` | 报表内置 AI 的接口地址（按环境填） |
| `jeecg.jmreport.ai.api-key` | `${JIMU_AI_API_KEY}` | 报表内置 AI 的密钥（留空 = AI 不可用，应用仍能正常启动） |
| `jeecg.jmreport.ai.model` | `deepseek-v4-pro` | 固定模型，不要随环境变 |
| `jeecg.path.upload` | `D:/HsERP_FIle/jmreport-upload` | 报表图片/附件落盘目录 |
| `spring.cache.type` | simple | 积木报表默认要 Redis，本机没有 |

## 6. 报表页外观：品牌条与列表页布局

积木报表的壳层有几处和 ERP 不搭的地方，都在这一层修，**不改 jar、不改 Django**：

| 问题 | 处理 |
|---|---|
| 顶部 47px 蓝色品牌条（只有 logo，右侧 `.header-right` 是空占位） | 隐藏 |
| 分页被塞在顶部工具栏中间（和「导入报表 / 视图」同一个 flex 行） | 移到列表底部，做成整条 footer（右侧与「视图」对齐） |
| 「新建报表」是网格里 258×184 的大卡片 | 收成按钮，紧挨「导入报表」右侧 |
| 模板市场 / 系统配置 / 回收站 / 标签栏 / 积木官网页脚 | 全部隐藏，只保留「报表设计」区域（左侧搜索 + 文件夹树 + 工具栏 + 列表 + 分页） |

| 文件 | 作用 |
|---|---|
| `src/main/resources/static/jmreport/desreport_/erp-report-skin.css` | 全部样式：隐藏品牌条、分页 footer、按钮外观。品牌条是内联 `display:flex`，必须 `!important` |
| `src/main/resources/static/jmreport/desreport_/erp-report-skin.js` | 只量「导入报表」按钮右边界，写进 CSS 变量 `--erp-new-report-left`（按钮宽度会随语言/缩放变化，不能写死） |
| `src/main/java/com/springerp/business/report/ReportSkinFilter.java` | 只对 `GET /jmreport/**` 且 `Accept` 含 `text/html` 的文档请求，在 `</head>` 前插 `<link>` + `<script defer>` |

几个刻意的取舍：

* **只改样式，不搬 DOM**：`新建报表` 卡片用绝对定位“看”到工具栏里，元素本身还在原位，
  Vue 的 diff、点击事件、下拉锚点全都不受影响（下拉菜单会跟着按钮走）；
* **只碰「文档请求」**：JS/CSS/图片/导出文件既不缓冲也不改写，报表数据与下载不受影响；
* **失败即降级**：异常时原样回吐响应、脚本没跑起来就用 142px 兜底，页面照常能用；
* **可回滚**：`erp.report.hide-brand-bar=false`（或 `JIMU_HIDE_BRAND_BAR=false`）重启即恢复原样；
* 静态资源路径 `/jmreport/desreport_/**` 是积木报表自己注册的（`JimuReportConfiguration.addResourceHandlers`
  → `classpath:/static/jmreport/desreport_/`），所以皮肤文件放这里即可，无需额外配置；
* **皮肤 URL 必须带版本号**：Spring 给静态资源默认 `Cache-Control: max-age=2592000`（30 天），
  不带 `?v=` 的话改完样式浏览器仍在用旧文件（表现为「改了没生效」）。`ReportSkinFilter` 取 CSS 与 JS 两个文件
  Last-Modified 的**最大值**拼成 `?v=…`（只改 JS 也必须换 URL），**改完样式要重启一次服务**才会换成新 URL；
* 列表页的 `:has()` 规则只命中「带 `.jm-toolbar` 的那个标签页」，设计器页面不受影响；
  浏览器不支持 `:has()` 时退化为「分页贴在列表内下沿」，也不会坏；
* **目录面板的提示统一在顶部**（`.erp-toast-stack`）：操作入口都在上方，底部提示离操作点太远；
  积木自己的 `.ivu-message` 同时在场时脚本会把提示条整体下移，两条不会叠在一起；
* **删除目录只提示一次**：成功文案由积木自己弹（顶部「删除成功！」），脚本不再补一条，
  否则同一次删除会出现两条“删除成功”；
* **目录增/改/删后自动对齐**（`afterMutation`）：先拉 `/api/report/dirs/` 统计 → `loadTreeRoot()` 重载树
  → 轮询到新目录真的出现 → 再补一次统计。这样建完目录马上点「删除」或「+」不会撞上
  「目录信息还没加载完」；删除时统计缺失也改成**按需补拉**而不是直接放弃。

## 6.1 末级目录规则：只有「没有子目录」的目录能存报表

有子目录的目录只当容器用。三层落实，**企业隔离一点没放松**：

| 位置 | 处理 |
|---|---|
| 左侧目录树 | 非末级行置灰（`.erp-dir-locked`），点击**只展开/收起、不选中**（捕获阶段拦，`onTreeSelectGuard`）；「新建报表 / 导入报表」的前置校验再加一档「请选择末级目录」 |
| 目录选择控件 | 「移动」弹窗（`.move-category-tree`）与设计器「报表信息」里的**所属目录**（`.category-tree`）把非末级节点置灰并禁止点击 —— 节点 id 从组件实例的 `formTreeData` 按 DOM 顺序对齐（`selectorPairs`）；移动**目录本身**时目标可以是父级，那种情况不限制 |
| 后端 | Django 代理 `ownership._check_leaf_target`：`/save`、`/category/updateJmTypeByCategoryId`、`/category/batchMoveFilesAndFolder`、`/importReportConfig` 的目标目录必须是本企业的末级目录；Spring `CategoryTenantGuardFilter` 对两个移动接口再判一次。业务规则不通过回 **200 + `success:false`**（积木才会弹提示），跨企业仍然是 **403** |

* 判定口径统一为「库里 `parent_id = 该目录` 的子目录数 = 0」，与 `/api/report/dirs/` 的 `childCount` 一致；
* 统计接口带**请求序号**，先发后到的旧响应不会覆盖新结果（否则会出现「刚建的目录统计不到」）；
* 设计器页面原本没有 `</head>`，皮肤注入改成退到 `<body>` 前，且**非列表页只注入脚本**
  （整套列表页样式塞进设计器只会互相打架），脚本自己补少量样式（`ensureSkinStyles`）。

### 选择控件的两套规则（同一个 `j-tree-select-radio`）

`selectorMode(root)` 按场景分开处理，不能一刀切：

| 场景 | 规则 | 根节点 |
|---|---|---|
| 报表信息「所属目录」、移动报表 | 只能选**末级**目录（`childCount = 0`） | 不显示 |
| 新增/编辑目录「上级目录」 | 有子目录的节点**可以**选（它本来就是容器），但**直接放着报表**的目录（`directReports > 0`）不能选 | 不显示 |

* 根节点只是虚拟容器：只隐藏它的**行**（`.erp-select-root > .ivu-tree-title`），子级 `ul` 仍然显示，
  并顺手把根设为展开（否则藏了箭头就没法展开）；显示值停在「文件夹 / 目录」时清成占位符；
* 「所属文件夹」文案统一为「所属目录」（`replaceInScope` 只改系统文案，不动目录名）；
* 提示语按模式区分：末级 →「该目录下还有子目录，请选择末级目录」；上级 →「该目录里已有报表，不能再建子目录」。

## 6.2 设计器「预览」复用 ERP 的预览弹窗

积木的预览按钮是 `<a id="toolbarViewBtn" target="_blank">`，地址由 `xs.data.settings.viewUrl` 填。
**报表没落库时**（新建后没保存过）`$jm.excelGet` 返回空、直接 return，`viewUrl` 一直是空串 →
点下去就是新开一个空白标签落到站点根；就算地址有了，把 `/jmreport/view/<id>` 塞进 iframe 也没用：
库里没有这条记录，预览页后端会抛 `JimuReport.getSubmitForm() ... jimuReport is null`。

所以皮肤脚本**不自建预览弹窗**，而是复用 ERP 页面（`ReportDesignView.vue`）里那套
（和列表里点报表卡片的「预览」完全同一套弹窗与开关）：

* 捕获阶段接管 `#toolbarViewBtn` / `.jm-sheet-toolbar-btn.view`，`preventDefault` 掉新开窗口；
* **已保存** → `parent.postMessage({ __erpPreview: '/jmreport/view/<id>' })`，
  地址优先取积木算好的 `settings.viewUrl`，没有就用页面 URL 里的报表 id 拼；
* **未保存** → 先触发积木自己的保存（`xs.sheet.saveReportData()`；名称为空时它会先弹「报表信息」），
  并**监听 XHR** 的 `/jmreport/save` 成功回调（不能等页面重载：iframe 里
  `window.opener` 为空会抛异常，积木的 `window.location.reload()` 根本走不到），
  保存成功后立刻把预览交给 ERP 弹窗；
* 本次会话里保存过就在内存里记一笔（`savedOnce`），避免每次点预览都再保存一遍；
* 只有在没被 ERP 页面嵌着（单独打开设计器）时才退回 `window.open` 兜底。

## 6.3 目录选择控件的高亮只跟输入框一致

积木这个控件的「选中态」有两份：`formTreeData[].selected`（蓝底）和 `showValue`（输入框文字），
实测会脱节 —— 行内 `+` 新增子目录时先 `initTreeSelected('')` 清显示值、再按 `initValue`
把父节点标成 selected；点「×」清空也只清 `showValue`。于是出现「输入框空的、树里却有蓝底」。

`selectorPairs` 之后的 `syncSelectorSelection(root)` 按显示值重算一遍：
只有名字与 `showValue` 一致的节点保留高亮，其余一律 `$set(node,'selected',false)`。

## 7. 报表 AI 的预算校验（在 Django 侧拦）

积木报表的 AI（生成 / 润色 / 处理报表）由本服务调用模型，但**余额与拦截放在 Django 代理**：
`/jmreport/ai/**` 在转发前先查 `T_AI_BALANCE`，余额不足直接返回 402（不发给本服务），
页面里会显示「余额不足…请前往 AI助手 → 充值页面充值后再使用」。

* 本服务只负责「按配置调模型」，不做计费；
* 单价与 AI 助手分开：报表 AI 输入 40.5 / 输出 13.5 元每百万 token（`JIMU_AI_PRICE_*`），
  AI 助手仍用 `AI_PRICE_*`（3 / 15）；
* 超级管理员不限额；普通用户余额为 0 时，第一次点「生成报表」就会被拦下；
* `api-key` 没配时 AI 调用会失败（但**预算校验仍然生效**，不会因为模型没配就放行）。

## 8. 已知限制

* 积木报表 2.5.6.1 的元数据表只随官方 MySQL 脚本发布；本项目的 SQL Server 版是逐列转换来的
  （`db/jimureport.sqlserver.create.sql`），已覆盖报表/数据集/字典/分享等 16 张表，但**不含**官方示例表。
* 报表引擎内置的角色注解（删除、清空等）按 `admin` / `user` 两档放行；普通用户能看报表、不能删。
* 服务端口未做网络 ACL，仅靠「不对外暴露 + 服务令牌」；生产建议只监听 127.0.0.1。
