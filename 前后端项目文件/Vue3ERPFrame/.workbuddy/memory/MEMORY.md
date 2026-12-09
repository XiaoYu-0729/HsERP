# Vue3ERPFrame / DjangoERPFrame 记忆

## 环境
- 前端 `D:\MyNode\Vue3ERPFrame`（Vue3+TS+EP）5173；后端 `D:\PyCharm\PythonProject\Django\DjangoERPFrame`（Django5.2 `.venv`）8000 `--noreload`，改 Python 必须重启；Spring 8080；DSH 9000
- Vite 代理 `/api`→8000；初始化 `init_sqlserver`→`enterprise_scope_upgrade --apply`→`migrate`→`seed_menus --with-admin`；`admin/Admin123456`
- 无 Redis（locmem）→ 验证码 `AUTH_CAPTCHA_FORMAT=svg`；`USE_TZ=True`→`timezone.localtime()`
- **表结构单源**：除 Django 框架表外所有业务表 `managed=False`，DDL 只在 `docs/sql/sqlserver/`（`20~35_` 为项目表，`gen_table_ddl.py` 生成）；`init_sqlserver` 建全部业务表 → `migrate` 只补框架表；改列要手写 SQL + 空迁移（`makemigrations` 不再产 AddField）
- `seed_menus` 只写系统菜单/顶栏 + 初始超管，无演示数据；老库用 `prune_demo_data --apply` 清 `demo-nav`/`report-nav`
- 外部表 `sys_companyinfo/department/employee` = `managed=False`；department/employee 已加 `ENTERPRISE_ID`
- `django_admin_log` 已 DROP → ORM 删 User/Role 报 42S02，清理/删除走原生 SQL

## 企业内唯一（第 116 轮定稿）
- 账号 `(username, enterprise_id)` 唯一（`UQ_USER_ENTERPRISE_USERNAME`，迁移 `accounts.0013`）；`username` 不再单列唯一
- 部门 `iu_number(ENTERPRISE_ID,Number)`、`iu_name(ENTERPRISE_ID,Name)`；员工 `iu_number(ENTERPRISE_ID,number)`；角色 `(ENTERPRISE_ID,code)` 原已如此
- 外部表 DDL 只经 `manage.py enterprise_scope_upgrade [--apply]`（幂等：加列→回填→改索引）；`docs/sql/sqlserver/10_、11_` 已同步
- 部门归属事实源 = `department.ENTERPRISE_ID`（**桥表 `T_DEPT_ENTERPRISE` 已删除**，不再双写/回退）
- 员工列表/检索按企业；`includeUnassigned` 已移除（未归属对任何企业不可见）；员工 `depaId` 必须同企业
- 员工绑定：必须本企业 + **审核通过 + 在职**（`binding_block_reason` 唯一判定，建号/换绑/启用共用）；账号与员工号解耦（默认填充可改）；编辑可换绑/解绑；离职**或反审核**联动禁用账号；被禁用账号启用前再校验；**删员工=连带删号+吊销会话**（日志 `logout_type='deleted'`），删到自己/最后超管整体回滚
- 关联校验：建号绑员工用 `assert_employee_in_enterprise`（先归属后占用，跨企业不泄露占用账号）

## 登录
- 必须带企业：`POST /api/auth/login/` 的 `enterprise`（编号或名称）；候选 `GET /api/auth/enterprises/?keyword=`（免登录、60 次/分/IP、只回 code/name）
- 认证后端 `accounts/backends.py::EnterpriseModelBackend`；未传企业时仅账号全库唯一才放过，同名多条 400
- 失败计数键 = 企业+账号+IP；`SILENCED_SYSTEM_CHECKS=["auth.E003","auth.W004"]`
- 超管切企业遇目标企业同名账号 → 400；登录页第一行企业名 el-autocomplete（200ms 防抖，未选中则后端按名称解析）

## 后端
- 接口恒 200、码在 `body.code`；`to_payload` 驼峰、32hex UUID、只增字段
- 鉴权 `User.role`；`Role` 不参与鉴权；权限入口 `accounts/permissions.py` + `utils/permissions.ts`
- 按账号反查一律带企业（部门/员工创建人、员工号查重）；`T_USER_REF` 反查昵称按 `USER_ID`（同名会串）
- 操作权限三层：页面级→菜单级→`Role.actions`；`''`=显式禁止，`*`=全禁哨兵

## 日志
- 操作日志：AI 轮询（GET /api/ai/chat/<task>/）不记；提问/取消照记；程序补拉带 `X-Quiet:1`；会话类对象记 `会话 <内码前8位>`
- 登录日志：会话有效期 `expires_at` = 登录时选的 1 天/7 天（与 refresh Cookie 同寿命，`JWT_SESSION_MAX_TTL` 仅硬上限）；`last_seen_at` 心跳（业务请求+refresh，1 分钟节流）；`ONLINE_IDLE_SECONDS`(1800) 只判「在线/离线(idle)」，不算退出；`close_expired_sessions` 到期回填 expired + 吊销会话（登录/开列表时尽力执行）

## 菜单 / 顶栏
- `Menu.topbar_id+topbar_enabled` 唯一绑定来源；系统组全平台共用，自定义项靠 `TopBarItem.enterprise_id`
- 双通道不可混绑；系统菜单只读；最多 3 级；路径全库唯一（本轮未按企业放开）

## 文件管理
- `EnterpriseFolder/ent-<HMAC>/<32hex 作用域>/`，个人再 `u-<HMAC>`；内置作用域只有 `personal`，`admin`/`hr` 由企业自建菜单生成
- 个人锚点 `T_FILE_PERSONAL`；超管固定主机构；迁移=删旧建新+UPDATE，不复制
- 目录是业务前置条件：建企业/建号/保存 `/files` 菜单或顶栏 → 目录失败即 500 阻断，不落库（`_ensure_file_scopes`）

## AI 助手
- `apps/ai` → `dsh-api-gateway` 固定 `http://127.0.0.1:9000`（无自动发现）→ Harness
- 一会话一网关工作区；`T_AI_BALANCE` 预扣（入3/出15 元/百万）；超管免费
- 页面就绪：401/403 视为可达但需认证；配置缺失/网络失败给准确原因

## 报表
- `/report/design` → Django 票据 → 反代 Spring :8080（jimureport）；`X-ERP-Service-Token`
- 末级目录才能存报表；`X-Sign`=MD5(sorted-json+secret).upper()

## 前端交互
- 业务错误只弹一次：`api/http.ts` 拦截器统一 `ElMessage.error` 并给错误打 `__erpNotified`；页面 `catch` 先判 `isErrorNotified(error)` 再决定是否提示（新增弹窗/抽屉照此写）
- 异步校验的提交按钮先 `if (loading.value) return` 防重复提交

## 样式
- 路由不用 `<transition>`
