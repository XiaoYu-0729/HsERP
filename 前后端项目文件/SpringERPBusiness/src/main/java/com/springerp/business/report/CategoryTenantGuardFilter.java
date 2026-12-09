package com.springerp.business.report;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.springerp.business.security.ErpServiceTokenFilter;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletRequestWrapper;
import jakarta.servlet.http.HttpServletResponse;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * 目录（积木里叫「分类」）**租户归属闸门**。
 *
 * <p>背景：开启 {@code jeecg.jmreport.saas: true} + {@code saasMode: tenant} 之后，
 * 积木只在**列表查询**的 SQL 上拼 {@code and tenant_id = ?}；按 id 的读取与写入
 * （{@code category/getById}、{@code category/edit}、{@code category/deleteById} 等）
 * 全都没有归属校验。实测用另一个企业的身份可以读到别家目录，甚至把
 * {@code jimu_report_category.tenant_id} 直接改成自己的——等于把别家的目录「抢走」。
 *
 * <p>这里在 Spring 内部再做一道校验，覆盖所有调用方（浏览器经 Django 代理、
 * AI 脚本回连、以及直接打 8080 的运维调用）。判定规则：
 *
 * <ol>
 *   <li>只处理 {@code /jmreport/category/**}（以及带目录 id 的报表列表查询）；
 *   <li>从查询参数与 JSON 请求体里收集所有形如雪花 ID 的值
 *       （{@code id / parentId / categoryId / categoryIds / targetId / reportType}）；
 *   <li>逐个查 {@code jimu_report_category.tenant_id}：不存在=放行（新增场景），
 *       存在且与当前企业不一致=403；归属为空同样按「不可访问」处理（fail-closed）。
 * </ol>
 *
 * <p>不校验 {@code category/list}：树查询本身由积木的租户拦截器过滤，
 * 且该接口没有 id 参数，走的就是「收集不到 id → 放行」这条路径。
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 20)
public class CategoryTenantGuardFilter extends OncePerRequestFilter {

    private static final Logger log = LoggerFactory.getLogger(CategoryTenantGuardFilter.class);

    /** 积木主键是 19 位数字；放宽到 16~24 位以兼容早期数据。 */
    private static final Pattern SNOWFLAKE = Pattern.compile("\\d{16,24}");

    /** 可能承载目录 id 的键（查询串与请求体共用）。 */
    private static final List<String> ID_KEYS = List.of(
            "id", "parentId", "parent_id", "categoryId", "categoryIds",
            "targetId", "targetCategoryId", "folderId", "reportType",
            // 移动报表时目标 / 来源目录
            "type", "toParentId", "formParentId");

    private static final String CATEGORY_PREFIX = "/jmreport/category/";

    /** 移动报表（单个 / 批量）：目标目录必须是末级目录（没有子目录）。 */
    private static final String MOVE_ONE = "/jmreport/category/updateJmTypeByCategoryId";

    private static final String MOVE_BATCH = "/jmreport/category/batchMoveFilesAndFolder";

    private final JdbcTemplate jdbcTemplate;
    private final ObjectMapper objectMapper;

    public CategoryTenantGuardFilter(JdbcTemplate jdbcTemplate, ObjectMapper objectMapper) {
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getRequestURI();
        if (path == null) {
            return true;
        }
        if (path.startsWith(CATEGORY_PREFIX)) {
            return false;
        }
        // 报表列表按目录过滤：reportType 是目录 id，同样要判归属
        return !path.startsWith("/jmreport/query/report/folder");
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {

        // 企业编号：代理请求带 X-ERP-Enterprise-Code；内部回连退回到 enterpriseId
        String tenant = string(request.getAttribute(ErpServiceTokenFilter.ATTR_ENTERPRISE_CODE));
        if (tenant.isBlank()) {
            tenant = string(request.getAttribute(ErpServiceTokenFilter.ATTR_ENTERPRISE));
        }

        HttpServletRequest effective = request;
        Set<String> ids = new LinkedHashSet<>(idCandidates(request.getParameterMap()));
        Map<String, String> targetIds = new LinkedHashMap<>(targetIdCandidates(request.getParameterMap()));

        // JSON 请求体：读一次、缓存后回放，避免下游拿不到 body
        if (isJson(request)) {
            byte[] body = request.getInputStream().readAllBytes();
            effective = new CachedBodyRequest(request, body);
            ids.addAll(bodyIds(body));
            targetIds.putAll(bodyTargetIds(body));
        }

        if (!ids.isEmpty() && !tenant.isBlank()) {
            for (String id : ids) {
                String owner = folderOwner(id);
                if (owner == null) {
                    continue; // 目录还不存在：新增/移动目标尚未创建，放行
                }
                if (owner.isBlank()) {
                    log.warn("目录 {} 没有所属企业，已按「不可访问」处理", id);
                    deny(response, tenant);
                    return;
                }
                if (!owner.equals(tenant)) {
                    log.warn("拦截跨企业目录操作：id={} owner={} mine={}", id, owner, tenant);
                    deny(response, tenant);
                    return;
                }
            }
        }

        // 报表只能存到末级目录：目标目录还有子目录时直接拒绝（与 Django 侧同一口径）
        String path = string(request.getRequestURI());
        String targetId = "";
        if (path.startsWith(MOVE_ONE)) {
            targetId = targetIds.getOrDefault(MOVE_ONE, "");
        } else if (path.startsWith(MOVE_BATCH)) {
            targetId = targetIds.getOrDefault(MOVE_BATCH, "");
        }
        if (!targetId.isBlank() && !"0".equals(targetId) && !tenant.isBlank()
                && hasChildFolder(targetId, tenant)) {
            log.warn("拒绝把报表移到非末级目录：id={} mine={}", targetId, tenant);
            reject(response, "该目录下还有子目录，报表只能保存到没有子目录的末级目录");
            return;
        }

        chain.doFilter(effective, response);
    }

    // ------------------------------------------------------------------ 工具

    private static boolean isJson(HttpServletRequest request) {
        String contentType = string(request.getContentType()).toLowerCase();
        if (!contentType.contains("application/json")) {
            return false;
        }
        // 太大的请求体不解析（目录表单只有几百字节，超过上限一定是异常请求）
        return request.getContentLengthLong() <= 512 * 1024;
    }

    private static String string(Object value) {
        return value == null ? "" : String.valueOf(value).trim();
    }

    /** 从查询参数里收集疑似 id。 */
    private static List<String> idCandidates(Map<String, String[]> params) {
        List<String> out = new ArrayList<>();
        for (String key : ID_KEYS) {
            String[] values = params.get(key);
            if (values == null) {
                continue;
            }
            for (String value : values) {
                collect(value, out);
            }
        }
        return out;
    }

    /** 从 JSON 体里递归收集疑似 id（数组、嵌套对象都覆盖）。 */
    private List<String> bodyIds(byte[] body) {
        List<String> out = new ArrayList<>();
        if (body.length == 0) {
            return out;
        }
        try {
            JsonNode root = objectMapper.readTree(new String(body, StandardCharsets.UTF_8));
            collectNode(root, out);
        } catch (Exception ignored) {
            // 解析失败交给上游报错，不因为「看不懂 body」阻断请求
        }
        return out;
    }

    private static void collectNode(JsonNode node, List<String> out) {
        if (node == null) {
            return;
        }
        if (node.isArray()) {
            node.forEach(item -> collectNode(item, out));
            return;
        }
        if (!node.isObject()) {
            return;
        }
        node.fields().forEachRemaining(entry -> {
            String key = entry.getKey();
            JsonNode value = entry.getValue();
            if (ID_KEYS.contains(key)) {
                if (value.isValueNode()) {
                    collect(value.asText(""), out);
                } else {
                    collectNode(value, out);
                }
            } else if (value.isContainerNode()) {
                collectNode(value, out);
            }
        });
    }

    private static void collect(String raw, List<String> out) {
        if (raw == null) {
            return;
        }
        String value = raw.trim();
        if (SNOWFLAKE.matcher(value).matches()) {
            out.add(value);
        }
    }

    /**
     * 移动接口的**目标目录**（`updateJmTypeByCategoryId` 用 {@code type}，
     * 批量移动用 {@code toParentId}）。与上面「收集所有疑似 id」分开：
     * 这里只关心最终落到哪个目录，用来做「必须是末级目录」的判定。
     */
    private static Map<String, String> targetIdCandidates(Map<String, String[]> params) {
        Map<String, String> out = new LinkedHashMap<>();
        putTarget(out, MOVE_ONE, params.get("type"));
        putTarget(out, MOVE_BATCH, params.get("toParentId"));
        return out;
    }

    /** 从 JSON 体里取移动接口的目标目录。 */
    private Map<String, String> bodyTargetIds(byte[] body) {
        Map<String, String> out = new LinkedHashMap<>();
        if (body.length == 0) {
            return out;
        }
        try {
            JsonNode root = objectMapper.readTree(new String(body, StandardCharsets.UTF_8));
            if (root != null && root.isObject()) {
                putTarget(out, MOVE_ONE, text(root.get("type")));
                putTarget(out, MOVE_BATCH, text(root.get("toParentId")));
            }
        } catch (Exception ignored) {
            // 解析失败交给上游报错
        }
        return out;
    }

    private static void putTarget(Map<String, String> out, String path, String[] values) {
        if (values == null) {
            return;
        }
        for (String value : values) {
            putTarget(out, path, value);
        }
    }

    private static void putTarget(Map<String, String> out, String path, String value) {
        String id = string(value);
        if (SNOWFLAKE.matcher(id).matches()) {
            out.putIfAbsent(path, id);
        }
    }

    private static String text(JsonNode node) {
        return node == null || node.isNull() ? "" : node.asText("");
    }

    /** 该目录下是否还有子目录（只看本企业，与 Django 的 `_child_dir_count` 同口径）。 */
    private boolean hasChildFolder(String id, String tenant) {
        try {
            Integer count = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM jimu_report_category"
                            + " WHERE parent_id = ? AND tenant_id = ?"
                            + " AND (del_flag = 0 OR del_flag IS NULL)",
                    Integer.class,
                    id,
                    tenant);
            return count != null && count > 0;
        } catch (Exception ex) {
            log.warn("查询子目录数量失败：id={}", id, ex);
            return false;
        }
    }

    /** 业务规则拒绝：回 200 + success:false，积木前端才会把它当普通错误提示弹出来。 */
    private void reject(HttpServletResponse response, String message) throws IOException {
        response.setStatus(HttpServletResponse.SC_OK);
        response.setContentType("application/json;charset=UTF-8");
        objectMapper.writeValue(
                response.getWriter(),
                Map.of("success", false, "code", 400, "message", message));
    }

    /** 目录所属企业；不存在返回 {@code null}。 */
    private String folderOwner(String id) {
        try {
            List<String> rows = jdbcTemplate.query(
                    "SELECT tenant_id FROM jimu_report_category WHERE id = ?",
                    (rs, rowNum) -> rs.getString(1),
                    id);
            return rows.isEmpty() ? null : string(rows.get(0));
        } catch (Exception ex) {
            // 查询失败不阻断业务（与 Django 侧同策略），但要留痕
            log.warn("查询目录归属失败：id={}", id, ex);
            return null;
        }
    }

    private void deny(HttpServletResponse response, String tenant) throws IOException {
        response.setStatus(HttpServletResponse.SC_FORBIDDEN);
        response.setContentType("application/json;charset=UTF-8");
        objectMapper.writeValue(
                response.getWriter(),
                Map.of(
                        "success", false,
                        "code", 403,
                        "message", "该目录不属于当前企业（" + tenant + "），无权查看或修改"));
    }

    /** 把读过的请求体回放给下游。 */
    private static final class CachedBodyRequest extends HttpServletRequestWrapper {

        private final byte[] body;

        CachedBodyRequest(HttpServletRequest request, byte[] body) {
            super(request);
            this.body = body;
        }

        @Override
        public ServletInputStreamWrapper getInputStream() {
            return new ServletInputStreamWrapper(new ByteArrayInputStream(body));
        }

        @Override
        public java.io.BufferedReader getReader() {
            return new java.io.BufferedReader(
                    new java.io.InputStreamReader(new ByteArrayInputStream(body), StandardCharsets.UTF_8));
        }

        @Override
        public int getContentLength() {
            return body.length;
        }

        @Override
        public long getContentLengthLong() {
            return body.length;
        }
    }

    /** {@link jakarta.servlet.ServletInputStream} 的最小实现。 */
    private static final class ServletInputStreamWrapper extends jakarta.servlet.ServletInputStream {

        private final InputStream delegate;

        ServletInputStreamWrapper(InputStream delegate) {
            this.delegate = delegate;
        }

        @Override
        public int read() throws IOException {
            return delegate.read();
        }

        @Override
        public int read(byte[] b, int off, int len) throws IOException {
            return delegate.read(b, off, len);
        }

        @Override
        public boolean isFinished() {
            try {
                return delegate.available() == 0;
            } catch (IOException ex) {
                return true;
            }
        }

        @Override
        public boolean isReady() {
            return true;
        }

        @Override
        public void setReadListener(jakarta.servlet.ReadListener listener) {
            // 同步读取，无需实现
        }
    }
}
