# SpringERPBusiness · 项目记忆（Spring Boot 业务后端）

> 最后更新：2026-12-09。记录项目长期有效的事实，供后续会话直接复用。

## 2026-12-09 关联变更（约束文档盘点，本服务无需改动）
- `D:\HsERP\约束文件\` 本轮只修 `00-索引.md` 与 `01-菜单管理.md` 的菜单/顶栏判重与视图规则过时表述；`06-报表设计.md`、`09-服务启动.md` §5 与本服务相关链路均未变。

## 2026-12-07 关联变更（约束文档同步，本服务无需改动）
- `D:\HsERP\约束文件\` 本轮同步（00/01/02/09/10）只涉及菜单/顶栏/角色/文件作用域口径；`06-报表设计.md` 与本服务相关的 `09-服务启动.md` §5 内容未变，报表反代链路不受影响。

## 2026-12-05 关联变更（文件作用域改造，本服务无需改动）
- Django 侧把 `T_FILE_SCOPE.scope_key` 改成 `path`、文件页判定改为视图标识 `file-manage`；Spring 与 `jimu_*` 元数据表、报表反代链路**不受影响**（报表不再建本地作用域目录）。

## 启动注意（2026-12-05）
- 启动命令（后台）：`mvn -f pom.xml spring-boot:run`；健康检查 `GET /actuator/health` 返回 200 即就绪（2026-12-06 验证可用）。
- 依赖 SQL Server（Windows 服务 `MSSQLSERVER`）先启动；若未启动，`JimuSchemaInitializer` 阶段会刷连接拒绝错误，但 Hikari 会重试，SQL Server 起来后建表能自动补完并正常启动（实测可恢复，不必重启）。

## 项目定位
- 积木报表（jmreport）承载服务：Spring Boot，端口 `8080`，无 context-path（加了会变成 `/jmreport/jmreport/*`）。
- 只被 Django 反代访问，端口不对浏览器暴露；浏览器只信任 `127.0.0.1:8000`（Django）。
- 与 Django 共用同一个 SQL Server 库，Hikari 池 `erp-business-pool`。

## 关键架构事实
- 启动类 `@SpringBootApplication(scanBasePackages = {"com.springerp.business", "org.jeecg.modules.jmreport"})`，少扫 jmreport 会导致控制器 404。
- `spring.cache.type=simple`：积木默认配置写 redis，本机无 Redis，必须显式覆盖否则启动失败。
- 过滤器顺序：`ErpServiceTokenFilter`（HIGHEST+10，校验 `X-ERP-Service-Token` 并注入身份头、生成内部 `svc:` token）→ `CategoryTenantGuardFilter`（+20，目录/报表租户校验与末级目录判定）→ `ReportSkinFilter`（LOWEST，只对通过服务令牌的 HTML 注入皮肤）。
- 租户：`saas=true` + `saasMode=tenant`，`tenant_id` = ERP 企业编号（`ErpJmReportTokenService.getTenantId()`），列表过滤 + 按 id 归属校验 + 写入自动回填。
- 签名密钥固定 `jeecg.jmreport.signatureSecret`（默认 `erp-jmreport-sign-2026`，env `JIMU_SIGN_SECRET` 可覆盖）：不配会随机生成，重启后签名失效。
- 服务令牌 `erp.report.service-token`（默认 `erp-dev-report-token`）必须与 Django `JIMU_SERVICE_TOKEN` 一致。
- `JimuSchemaInitializer`（ApplicationRunner）执行 `db/jimureport.sqlserver.create.sql`；错误码 2714/1913/2705 视为已存在跳过；单条失败记 error 后继续。
- 上传限制 `max-file-size=50MB` / `max-request-size=60MB`；附件落盘 `jeecg.path.upload`（默认 `D:/HsERP_FIle/jmreport-upload`），与 Django 文件根分离。
- 健康检查 `GET /actuator/health`（未授权可访问）；Django 用 `HEAD` 探测，超时 1.5 秒——不要探根路径（会打到报表过滤器产生告警）。
- 内置 AI：`jeecg.jmreport.ai.*`，模型固定 `deepseek-v4-pro`，base-url/api-key 可用 env `JIMU_AI_BASE_URL` / `JIMU_AI_API_KEY` 覆盖；Django 侧只对 `POST /jmreport/ai/**` 做预算拦截（输入 40.5、输出 13.5 元/百万，最低 0.01 元）。

## 约束文档
- 权威约束在 `D:\HsERP\约束文件\06-报表设计.md` 与 `09-服务启动.md`；表结构在 `D:\HsERP\约束文件\表设计\06-报表设计表.md`。
