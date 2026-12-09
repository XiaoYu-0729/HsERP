package com.springerp.business.report;

import com.springerp.business.config.ReportProperties;
import com.springerp.business.security.ErpServiceTokenFilter;
import jakarta.servlet.http.HttpServletRequest;
import java.util.Arrays;
import org.jeecg.modules.jmreport.api.JmReportTokenServiceI;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.context.request.RequestAttributes;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

/**
 * 积木报表的「免登对接」：把 ERP 的身份当成报表身份用，不再单独登一次报表系统。
 *
 * <p>积木报表默认要求前端带上 {@code X-Access-Token}，并在服务端提供
 * {@link JmReportTokenServiceI} 让宿主系统接管校验。这里的三点约定：
 *
 * <ul>
 *   <li>{@code verifyToken}：只要请求已经通过 {@link ErpServiceTokenFilter}（即来自 Django 代理），
 *       就认为令牌合法 —— 因此浏览器/报表前端带不带 token 都能进；</li>
 *   <li>{@code getUsername}：用 ERP 用户名，报表里的「创建人 / 修改人」就是真实操作者；</li>
 *   <li>{@code getRoles}：管理员给 {@code admin}，普通用户给 {@code user} ——
 *       积木报表里带角色注解的敏感接口（删除、清空等）只有管理员能过。</li>
 * </ul>
 */
@Component
public class ErpJmReportTokenService implements JmReportTokenServiceI {

    private static final Logger log = LoggerFactory.getLogger(ErpJmReportTokenService.class);

    private static final String ROLE_ADMIN = "admin";
    private static final String ROLE_USER = "user";

    private final ReportProperties properties;

    public ErpJmReportTokenService(ReportProperties properties) {
        this.properties = properties;
    }

    /**
     * 报表页面会把这个值原样渲染进 HTML 的 `let token = "..."`。
     *
     * <p>因此**绝不能**返回服务令牌（那等于把 Django↔Spring 的凭证泄漏到浏览器）。
     * 这里恒返回空串：前端不带 token，服务端靠 {@link #verifyToken} 里的
     * 「请求已被代理过滤器放行」分支放行，链路一样通，但没有可泄漏的东西。
     *
     * <p><b>注意「AI 生成报表」是个例外</b>：它要用 Python 脚本回连本服务落库，
     * 回连得带 {@code X-Access-Token}，而这个 token 只能来自请求头。所以
     * {@link ErpServiceTokenFilter} 会在服务端补一个内部令牌（{@code svc:...}）——
     * 那是过滤器直接改请求头，与本方法无关，页面里的 token 依旧是空串。
     */
    @Override
    public String getToken(HttpServletRequest request) {
        return "";
    }

    @Override
    public String getUsername(String token) {
        Object username = attribute(ErpServiceTokenFilter.ATTR_USER);
        if (username instanceof String text && !text.isBlank()) {
            return text;
        }
        return "erp";
    }

    @Override
    public String[] getRoles(String token) {
        Object canManage = attribute(ErpServiceTokenFilter.ATTR_CAN_MANAGE);
        boolean admin = Boolean.TRUE.equals(canManage);
        return new String[] {admin ? ROLE_ADMIN : ROLE_USER};
    }

    @Override
    public Boolean verifyToken(String token) {
        String expected = properties.getServiceToken();
        if (expected != null && !expected.isBlank() && expected.equals(token)) {
            return Boolean.TRUE;
        }
        // 主链路：请求已被 ErpServiceTokenFilter 放行（Django 代理补的头），这里直接信任
        Object verified = attribute(ErpServiceTokenFilter.ATTR_VERIFIED);
        if (Boolean.TRUE.equals(verified)) {
            return Boolean.TRUE;
        }
        log.debug("积木报表令牌校验失败：既不是服务令牌，也未经代理过滤器放行");
        return Boolean.FALSE;
    }

    /**
     * 积木的「租户」= ERP 的「企业」。
     *
     * <p>配合 {@code jeecg.jmreport.saas=true} + {@code saasMode=tenant}，这个值会被积木用来：
     *
     * <ul>
     *   <li>列表查询：{@code and jr.tenant_id = :jimuReport.tenantId}（看不到别家报表）；</li>
     *   <li>按 id 取报表：{@code SaasModeSecurityUtil} 比对归属，不一致直接抛错（设计 / 预览 / 导出全走这条）；</li>
     *   <li>新增 / 保存：MiniDao 拦截器把 tenantId 写进 {@code jimu_report.tenant_id}。</li>
     * </ul>
     *
     * <p>取值来自 {@link ErpServiceTokenFilter} 从 Django 代理头里解析出的企业编号
     * （{@code X-ERP-Enterprise-Code}，缺省回落 {@code X-ERP-Enterprise-Id}）。
     * 两者都没有时返回 {@code null}：那种请求不来自代理（例如探活），本来也碰不到报表数据。
     */
    @Override
    public String getTenantId() {
        Object code = attribute(ErpServiceTokenFilter.ATTR_ENTERPRISE_CODE);
        if (code instanceof String text && !text.isBlank()) {
            return text;
        }
        Object id = attribute(ErpServiceTokenFilter.ATTR_ENTERPRISE);
        if (id instanceof String text && !text.isBlank()) {
            return text;
        }
        return null;
    }

    /**
     * 报表引擎的权限位（管理员全给）。
     *
     * <p><b>为什么必须逐个列出来、不能用 {@code "*:*"}</b>：2.5.6.1 的
     * {@code JmIPermissionsVerifyHandler} 用 {@code OkConvertUtils.isIn(required, owned)} 判断，
     * 底层是 {@code Object.equals} —— <b>精确匹配、不支持通配符</b>。
     * 之前这里返回 {@code "*:*"}，结果所有带 {@code @RequiresPermissions} 的写操作
     * （新建文件夹 {@code jmreport:category:add}、保存报表 {@code jmreport:design:save}、
     * 数据源查询 {@code jmreport:datasource:query} …）全部被拒，前端提示「没有权限，请联系管理员」。
     *
     * <p>清单来自 starter 2.5.6.1 中所有 {@code @RequiresPermissions} 的取值；
     * 升级积木报表后如新增了权限位，需要同步补到这里（否则管理员对应操作会被拒）。
     */
    private static final String[] ADMIN_PERMISSIONS = {
        "jmreport:view",
        "jmreport:ai:tableMeta",
        "jmreport:cache:dict",
        "jmreport:cache:dictTxt",
        "jmreport:category:add",
        "jmreport:category:batchMove",
        "jmreport:category:completelyDelete",
        "jmreport:category:delete",
        "jmreport:category:edit",
        "jmreport:category:folderSort",
        "jmreport:category:reduction",
        "jmreport:datasource:delete",
        "jmreport:datasource:query",
        "jmreport:datasource:saveOrUpate",
        "jmreport:datasource:testConnection",
        "jmreport:design:editEnhance",
        "jmreport:design:filesDataset",
        "jmreport:design:loadTable",
        "jmreport:design:loadTableData",
        "jmreport:design:parseField",
        "jmreport:design:save",
        "jmreport:design:saveDb",
        "jmreport:exportJob:delete",
        "jmreport:exportJob:detail",
        "jmreport:exportJob:export",
        "jmreport:exportJob:list",
        "jmreport:exportJob:plugin",
        "jmreport:exportJob:run",
        "jmreport:exportJob:save",
        "jmreport:exportJob:status",
        "jmreport:map:add",
        "jmreport:map:delete",
        "jmreport:reportGroup:delete",
        "jmreport:reportGroup:detail",
        "jmreport:reportGroup:list",
        "jmreport:reportGroup:save",
    };

    /** 普通用户：只读（能看报表，不能建/改/删）。 */
    private static final String[] VIEWER_PERMISSIONS = {"jmreport:view"};

    @Override
    public String[] getPermissions(String token) {
        boolean admin = Arrays.asList(getRoles(token)).contains(ROLE_ADMIN);
        return admin ? ADMIN_PERMISSIONS.clone() : VIEWER_PERMISSIONS.clone();
    }

    private static Object attribute(String name) {
        RequestAttributes attributes = RequestContextHolder.getRequestAttributes();
        if (attributes == null) {
            return null;
        }
        return attributes.getAttribute(name, RequestAttributes.SCOPE_REQUEST);
    }
}
