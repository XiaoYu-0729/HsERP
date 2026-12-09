# 报表设计（积木报表）接入说明

> 一前端（Vue3）+ 两后端（Django / Spring Boot）+ 单库（SQL Server）。
> 本文只说「报表设计」这条链路；菜单、角色权限等通用规则见 CLAUDE.md。

## 1. 链路

```
Vue3 /report/design（ReportDesignView.vue）
  └─ GET /api/report/entry/            JWT 鉴权 + 菜单可见性 → 返回 { url, available }
       └─ iframe src = /jmreport/erp-entry?ticket=<签名短票>
            └─ Django：验票 → 种 erp_reports_ctx Cookie（HttpOnly，path=/jmreport）→ 302
                 └─ /jmreport/list    ← Django 反向代理 → Spring Boot :8080（积木报表）
                      └─ 代理为每个请求补 X-ERP-Service-Token + X-ERP-Username/Enterprise
```

要点：

* **浏览器只跟 Django 打交道**：Spring 的 8080 端口不对前端开放，也不写进前端代码；
* **报表页不用 Authorization 头**（iframe 导航带不了），改用一次性短票换 HttpOnly Cookie；
* **报表身份 = ERP 身份**：Spring 侧 `ErpJmReportTokenService` 实现 `JmReportTokenServiceI`，
  用户名/企业/是否管理员从代理头里取，报表里的「创建人」就是真实操作者；
* 报表页 HTML 里**不出现服务令牌**（`getToken()` 恒返回空串）。

## 2. Django 侧文件

| 文件 | 作用 |
|---|---|
| `apps/report/tickets.py` | 短票 / Cookie 的签名与校验（`django.core.signing`，不落库） |
| `apps/report/views.py` | `/api/report/entry/`（入口）、`/jmreport/erp-entry`（验票换 Cookie）、`/jmreport/erp-logout` |
| `apps/report/proxy.py` | `/jmreport/**` 反向代理：方法/查询串/请求体原样透传，响应流式回传，Location 改写 |
| `apps/report/biz_proxy.py` | `/api/biz/**` 通用业务通道（给后续 Spring 业务服务用） |
| `apps/report/urls*.py` | 三组路由：`/api/report/`、`/jmreport/`、`/api/biz/` |

### 2.1 四个必须遵守的细节

1. **`X-Frame-Options`**：项目中间件默认 `DENY`，代理视图用 `@xframe_options_sameorigin` 覆盖，
   否则 iframe 直接被浏览器拦掉（表现为 `chrome-error://chromewebdata/`）。
2. **文本改写只做 HTML/CSS**：`requests` 对没有 charset 的 `text/javascript` 会按 ISO-8859-1
   解码，一改写就把中文变成乱码（曾导致「共 N 条」显示为 `å□¤`）。
3. **落地上游 `/jmreport/list`**：根路径 `/jmreport/` 是 404，别拿它当首页。
4. **HTML 里会多一个 `<link>` 和一个 `<script>`**：报表页的品牌条隐藏、列表页分页/「新建报表」按钮的
   布局都在 Spring 侧修（`ReportSkinFilter` + `static/jmreport/desreport_/erp-report-skin.{css,js}`，
   开关 `erp.report.hide-brand-bar`）。代理只是原样透传这段 HTML，Django 不需要也不应该再插样式；
   排障时看到 `erp-report-skin.css` / `erp-report-skin.js` 属于正常现象。

## 3. 配置项（`config/settings/base.py`）

| 键 | 默认 | 说明 |
|---|---|---|
| `JIMU_BASE_URL` | `http://127.0.0.1:8080` | 业务后端地址 |
| `JIMU_CONTEXT_PATH` | `/jmreport` | 报表路径前缀（积木报表自己的控制器就在这个前缀下） |
| `JIMU_SERVICE_TOKEN` | `erp-dev-report-token` | 与 Spring 的 `erp.report.service-token` 必须一致 |
| `JIMU_TICKET_TTL` | 60 | 短票有效期（秒），只够撑一次 302 |
| `JIMU_SESSION_TTL` | 43200 | 报表通行证 Cookie 有效期（12 小时） |
| `JIMU_TIMEOUT` | 30 | 代理读超时（导出大报表可能算得久） |
| `JIMU_COOKIE_SECURE` | 0 | 生产 HTTPS 置 1 |

## 4. 菜单与权限

* 菜单：`seed_data.SYSTEM_MENUS` 里「系统管理」下的系统菜单「报表设计」（`/report/design`，
  `component=report-design`，系统管理下的叶子菜单，不绑顶栏）。
* 权限：`views.can_read_reports()` 与其它页面同一口径 —— 管理员放行，
  普通用户看 `Menu.visible` + 角色可见范围（`role_menu.scope_for`）。
* 角色配置里「报表设计」会像其它系统菜单一样出现在可见范围里（父级「系统管理」是仅管理员，
  所以它默认也只有管理员看得到），无需特判。
* **报表引擎自身的权限**（建文件夹、保存报表、查数据源等）由 Spring 侧的
  `ErpJmReportTokenService` 决定：管理员拿全量权限位，普通用户只有 `jmreport:view`。
  它依赖代理转发 `X-ERP-Can-Manage`（`proxy._identity_headers` ← `tickets.active_identity`
  每次按库里角色实时算）。**漏了这个头，所有写操作都会提示「没有权限」**。

## 5. 报表设计根文件夹

每个企业第一次打开报表设计时（`/api/report/entry/` 内 `ensure_design_root()`）自动创建并绑定：

```
D:/HsERP_FIle/EnterpriseFolder/ent-<HMAC(企业ID|企业名)>/<uuid>/
```

* 绑定记录：`T_FILE_SCOPE(enterprise_id, path='/files?scope=report', dir_name=<uuid>, title='报表设计')`
  （旧版 `scope_key='report'`），UUID 只生成一次，切企业自然换目录；
* 与文件管理完全同一套算法（`apps/filestore/scopes.scope_root`），不会出现第二套企业目录；
* 建目录失败只记 warning，不影响报表打开；入口响应里回 `designRoot`（相对存储根，不含盘符）
  与 `designRootReady` 便于排查。

## 6. 报表 AI 的预算校验与余额拦截

报表页里的 AI（生成 / 润色 / 处理报表）走 `POST /jmreport/ai/**`，由 **Django 代理在转发前**校验：

1. 从请求体估算输入 token（字符数/2），输出按 `JIMU_AI_ESTIMATE_OUTPUT_TOKENS` 估上限；
2. 费用 = 输入tokens/1e6 × 40.5 + 输出tokens/1e6 × 13.5（`JIMU_AI_PRICE_*`，元/百万）；
3. 与 `T_AI_BALANCE` 比较：够就**预扣**并放行；不够则直接返回 **402**，不转发给 Spring；
4. 402 体里带 `reason/cost/balance/shortage/rechargePath=/ai/recharge`，而积木报表的 AI 弹窗
   会把 `message` 原样显示成红色提示：**「余额不足：… 请前往「AI助手 → 充值」页面充值后再使用」**。

与 AI 助手的关系：**同一套规则**（`apps.ai.billing.ensure_budget`：同一张余额表、同样的估算/预扣/402），
只是单价不同（助手 3 / 15，报表 40.5 / 13.5）。超级管理员（`role=superuser`）在两边都不限额、不扣费。

* 实现：`apps/report/ai_budget.py`（单价 + 估算）+ `apps/report/proxy.py::_ai_budget_gate`；
* 校准：`python scripts/check_ai_budget.py`（15 项：单价、拦截文案、预扣、超管豁免、接线）。

## 7. 回归用例

* 前端：`node .verify/verify-report-design.cjs`（28 项：菜单 / 路由 / iframe 只呈现报表设计区 /
  顶部三个控件与文件夹对齐 / 根文件夹就绪 / 不泄漏令牌 / Cookie 作用域 / 未登录 401 / `/api/biz` 身份透传）。
* 后端：`python manage.py check`、`scripts/check_file_store.py`、`scripts/check_ai_budget.py`（预算校验 15 项）。

## 8. 末级目录：只有「没有子目录」的目录能存报表

目录既是容器也是报表的存储位置，这两件事必须分开：**有子目录的目录不允许再挂报表**。
前端置灰只是体验，真正的闸门在代理层（`apps/report/ownership.py`）：

| 入口 | 目标目录字段 | 处理 |
|---|---|---|
| 保存报表 | `designerObj.type`（兜底 `type`） | 必须是本企业的末级目录 |
| 移动报表 | `/category/updateJmTypeByCategoryId` 的 `type` | 同上 |
| 批量移动 | `/category/batchMoveFilesAndFolder` 的 `toParentId` | 同上 |
| 导入报表 | multipart 的 `type` 字段 | 同上 |

判定顺序：取目标 → 空 / `'0'`（未归类）跳过 → 必须是雪花 ID → 目录存在 → **实时**查
`tenant_id`（不走 30s 缓存，避免目录刚划走仍按旧归属放行）→ 与本企业一致（否则 403 越权）
→ 该目录 `parent_id = id` 的子目录数为 0。

失败用 **HTTP 200 + `{success:false, code:400, message}`** 返回（积木的 `$http` 只对
`success:false` 弹提示）；跨企业那种**越权**仍然走 403，两者语义不混。

前端对应实现（皮肤脚本）：左侧树非末级行置灰且点击只展开不选中；「移动」弹窗与设计器
「报表信息」里的目录选择控件把非末级节点置灰并禁止点击，判定口径与后端一致
（`/api/report/dirs/` 的 `childCount`）。验收：`node .verify/verify-leaf-dir.cjs`（23 项，
含企业隔离 403 与设计器页面）。

### 8.1 选择控件的两套规则（前端，`erp-report-skin.js`）

| 场景 | 可选 | 根节点 |
|---|---|---|
| 设计器「报表信息 → 所属目录」 | 只能选**没有子目录**的末级目录 | 不显示 |
| 列表页「新增/编辑目录 → 上级目录」 | 有子目录的节点可以选；**已经直接放了报表**的目录不可选 | 不显示 |

* 根节点只隐藏「行」，子级仍然可见，并自动展开（藏了箭头就展开不了）；
* 判定用 `/api/report/dirs/` 的 `childCount` / `directReports`，与后端保存校验同一口径；
* 「所属文件夹」等系统文案统一改成「所属目录」，用户起的目录名不动。

### 8.2 设计器「预览」复用本页的预览弹窗

`ReportDesignView.vue` 里已有一套预览弹窗（`el-dialog` + iframe），列表里点报表卡片的「预览」
就是走它。设计器的预览也走同一套，不再自建：

* 皮肤脚本接管设计器工具条的预览按钮，`preventDefault` 掉 `target="_blank"`；
* 已保存：`parent.postMessage({ __erpPreview: url })` → 本页 `onMessage` → `openPreview(url)`；
* 未保存：先触发积木保存（名称为空时先弹「报表信息」），监听 `/jmreport/save` 成功后再发消息。
  不能等页面重载 —— iframe 里 `window.opener` 为空会抛异常，积木的 reload 走不到，
  `reportPersisted` 会一直是 false；
* 未保存直接预览会让预览页后端抛 `jimuReport is null`（库里没这条记录），这就是之前那个报错的根因。

### 8.3 目录选择控件的高亮

积木的 `formTreeData[].selected` 和 `showValue` 会脱节（行内 `+` 新增子目录、点「×」清空都会），
皮肤脚本按显示值重算 selected，保证「树里只有当前选中的那条有蓝底」。
