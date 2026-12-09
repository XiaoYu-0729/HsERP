"""报表设计（积木报表）接入层。

这里不做任何业务计算，只负责三件事：

1. **入口票据**：`/api/report/entry/` 校验 ERP 登录态 + 菜单可见性，签一张短票；
2. **反向代理**：`/jmreport/**` 转发到 Spring Boot 业务后端（`apps.report.proxy`）；
3. **身份透传**：把 ERP 的用户 / 企业 / 展示名放进请求头，Spring 端据此生成报表上下文。

浏览器始终只跟 Django 打交道（同源、Cookie 不跨站），Spring 端口不对外暴露给前端。
"""
