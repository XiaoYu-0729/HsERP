package com.springerp.business.security;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.springerp.business.config.ReportProperties;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletRequestWrapper;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.Base64;
import java.util.Collections;
import java.util.Enumeration;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * 服务令牌过滤器：本服务只接受「Django 反向代理」转发进来的请求。
 *
 * <p>职责边界：
 * <ul>
 *   <li><b>认证</b>：{@code X-ERP-Service-Token} 必须等于配置里的令牌；</li>
 *   <li><b>身份透传</b>：把 ERP 的用户 / 企业 / 是否管理员落到 request attribute，
 *       供积木报表的 {@code JmReportTokenServiceI} 取用（不再单独登录报表系统）；</li>
 *   <li><b>不鉴权</b>：菜单/角色权限在 Django 侧判定，这里只保证「来的一定是自家代理」。</li>
 * </ul>
 *
 * <p>端口 8080 不对浏览器开放，所以「有令牌 = 自家代理」这个前提成立；
 * 若将来要直接对外暴露，需要再加一层网络 ACL。
 *
 * <p><b>为什么要注入 {@code X-Access-Token}</b>：积木报表的「AI 生成报表」不是纯 Java 逻辑 ——
 * 模型返回配置后，它会用 Python 脚本 {@code jimureport_creator.py} 落库，脚本通过 HTTP
 * 回连本服务取数据源/表结构，回连时带的就是 {@code X-Access-Token}。而 ERP 这边
 * {@code ErpJmReportTokenService.getToken()} 恒返回空串（避免把服务令牌渲染进浏览器页面），
 * 于是脚本拿到的 token 为空，固定报「缺少 token 或服务地址，无法执行脚本」。
 *
 * <p>解法：代理请求进来时，在<b>服务端</b>补一个内部令牌
 * {@code svc:<过期时间戳>:<base64url(canManage|enterpriseId|username)>:<hmac>}
 * （HMAC 的密钥就是服务令牌，令牌本身不含服务令牌明文）。这样
 * <ul>
 *   <li>浏览器页面里的 {@code token} 仍然是空串（不泄漏任何凭证）；</li>
 *   <li>AI 脚本回连时带着它，本过滤器能识别、能还原出操作者身份与管理员标记，
 *       脚本调用的 {@code @RequiresPermissions} 接口才不会被降权成只读。</li>
 * </ul>
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 10)
public class ErpServiceTokenFilter extends OncePerRequestFilter {

    private static final Logger log = LoggerFactory.getLogger(ErpServiceTokenFilter.class);

    public static final String HEADER_TOKEN = "X-ERP-Service-Token";
    public static final String HEADER_USER = "X-ERP-Username";
    public static final String HEADER_NICKNAME = "X-ERP-Nickname";
    public static final String HEADER_ENTERPRISE = "X-ERP-Enterprise-Id";
    public static final String HEADER_ENTERPRISE_CODE = "X-ERP-Enterprise-Code";
    public static final String HEADER_CAN_MANAGE = "X-ERP-Can-Manage";

    /** 积木报表（含它的 AI 脚本）回连本服务时携带的令牌头。 */
    public static final String HEADER_ACCESS_TOKEN = "X-Access-Token";

    public static final String ATTR_USER = "erp.username";
    public static final String ATTR_NICKNAME = "erp.nickname";
    public static final String ATTR_ENTERPRISE = "erp.enterpriseId";
    public static final String ATTR_CAN_MANAGE = "erp.canManage";
    public static final String ATTR_ENTERPRISE_CODE = "erp.enterpriseCode";
    public static final String ATTR_VERIFIED = "erp.serviceTokenVerified";

    /**
     * 内部回连令牌前缀。完整形态：
     * {@code svc:<过期时间戳>:<base64url(canManage|enterpriseId|username)>:<hmac>}。
     *
     * <p>为什么不直接塞「服务令牌明文 + base64」：积木生成完报表会把 token 拼进
     * {@code previewUrl / designUrl} 回给前端，明文服务令牌就等于进了浏览器地址栏。
     * 所以这里只放<b>过期时间戳 + 身份 + HMAC 签名</b>，签名密钥才是服务令牌；
     * 即使泄漏，泄漏的也只是一张限时票据，拿不到服务令牌本身。
     */
    private static final String INTERNAL_TOKEN_PREFIX = "svc:";

    /** 内部令牌有效期：报表预览链接可能过一会儿才点开，给足半天。 */
    private static final long INTERNAL_TOKEN_TTL_SECONDS = 12 * 3600;

    private final ReportProperties properties;
    private final ObjectMapper objectMapper;

    public ErpServiceTokenFilter(ReportProperties properties, ObjectMapper objectMapper) {
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getRequestURI();
        // 健康检查给运维/本地探活用，不需要令牌；其余一律要求
        return path.startsWith("/actuator") || path.equals("/error");
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String provided = request.getHeader(HEADER_TOKEN);
        String expected = properties.getServiceToken();
        boolean fromProxy = expected != null && !expected.isBlank() && expected.equals(provided);

        // 非代理请求只可能是「本服务自己发起的回连」（积木 AI 脚本）—— 认内部令牌
        InternalCall internal = fromProxy ? null : parseInternalToken(request.getHeader(HEADER_ACCESS_TOKEN), expected);

        if (!fromProxy && internal == null) {
            log.warn("拒绝未授权的业务后端调用：{} {}（令牌{}）", request.getMethod(), request.getRequestURI(),
                    provided == null ? "缺失" : "不匹配");
            response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
            response.setContentType("application/json;charset=UTF-8");
            // HTTP 头只能是 latin-1，realm 用 ASCII；中文提示放在 JSON 体的 msg 里
            response.setHeader("WWW-Authenticate", "ERPServiceToken realm=\"erp-business\"");
            objectMapper.writeValue(
                    response.getWriter(),
                    Map.of(
                            "code", 401,
                            "msg", "未授权的调用：缺少或错误的服务令牌",
                            "path", request.getRequestURI()));
            return;
        }

        if (fromProxy) {
            String username = header(request, HEADER_USER);
            String nickname = decode(header(request, HEADER_NICKNAME));
            String enterpriseId = header(request, HEADER_ENTERPRISE);
            String canManage = header(request, HEADER_CAN_MANAGE);

            request.setAttribute(ATTR_VERIFIED, Boolean.TRUE);
            request.setAttribute(ATTR_USER, username);
            request.setAttribute(ATTR_NICKNAME, nickname.isBlank() ? username : nickname);
            request.setAttribute(ATTR_ENTERPRISE, enterpriseId);
            request.setAttribute(ATTR_CAN_MANAGE, "1".equals(canManage));
            // 企业的 code 暂时不用，但保留在上下文里，后续业务服务接入时直接取
            request.setAttribute(ATTR_ENTERPRISE_CODE, header(request, HEADER_ENTERPRISE_CODE));

            // 服务端补 X-Access-Token：AI 脚本回连要靠它，浏览器页面拿不到（页面 token 由 getToken() 决定，仍是空串）
            String internalToken = buildInternalToken(expected, canManage, enterpriseId, username);
            chain.doFilter(new AccessTokenRequest(request, internalToken), response);
            return;
        }

        // 内部回连：身份与管理员标记从令牌里还原，否则脚本调 @RequiresPermissions 接口会被降成只读
        request.setAttribute(ATTR_VERIFIED, Boolean.TRUE);
        request.setAttribute(ATTR_USER, internal.username());
        request.setAttribute(ATTR_NICKNAME, internal.username());
        request.setAttribute(ATTR_ENTERPRISE, internal.enterpriseId());
        request.setAttribute(ATTR_CAN_MANAGE, internal.canManage());
        request.setAttribute(ATTR_ENTERPRISE_CODE, "");

        chain.doFilter(request, response);
    }

    /**
     * 生成内部回连令牌。{@code canManage} 用 "1"/"0" 落进 payload，
     * 用户名/企业 ID 一并带上（用户名可能是中文，所以整体 base64，避免 HTTP 头非 ASCII 报错）。
     */
    private static String buildInternalToken(
            String serviceToken, String canManageFlag, String enterpriseId, String username) {
        String payload = String.join("|",
                canManageFlag == null ? "" : canManageFlag,
                enterpriseId == null ? "" : enterpriseId,
                username == null ? "" : username);
        String encoded = Base64.getUrlEncoder().withoutPadding()
                .encodeToString(payload.getBytes(StandardCharsets.UTF_8));
        long expireAt = Instant.now().getEpochSecond() + INTERNAL_TOKEN_TTL_SECONDS;
        return INTERNAL_TOKEN_PREFIX + expireAt + ":" + encoded + ":" + sign(serviceToken, expireAt, encoded);
    }

    /** HMAC-SHA256(服务令牌, 过期时间:载荷)，取前 128 位；服务令牌不上线，无法伪造。 */
    private static String sign(String serviceToken, long expireAt, String encodedPayload) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(serviceToken.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            byte[] digest = mac.doFinal((expireAt + ":" + encodedPayload).getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest, 0, 16);
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException("无法生成内部回连令牌签名", ex);
        }
    }

    /** 解析内部回连令牌；不是内部令牌 / 签名不对 / 已过期 / 格式坏了，一律返回 {@code null}。 */
    private static InternalCall parseInternalToken(String raw, String expected) {
        if (raw == null || raw.isBlank() || expected == null || expected.isBlank()) {
            return null;
        }
        if (!raw.startsWith(INTERNAL_TOKEN_PREFIX)) {
            return null;
        }
        String[] parts = raw.substring(INTERNAL_TOKEN_PREFIX.length()).split(":", 3);
        if (parts.length != 3) {
            return null;
        }
        long expireAt;
        try {
            expireAt = Long.parseLong(parts[0]);
        } catch (NumberFormatException ex) {
            return null;
        }
        if (expireAt < Instant.now().getEpochSecond()) {
            log.debug("内部回连令牌已过期（expireAt={}）", expireAt);
            return null;
        }
        String expectedSign = sign(expected, expireAt, parts[1]);
        if (!MessageDigest.isEqual(
                expectedSign.getBytes(StandardCharsets.UTF_8), parts[2].getBytes(StandardCharsets.UTF_8))) {
            log.debug("内部回连令牌签名不匹配，按未授权处理");
            return null;
        }
        try {
            String payload = new String(
                    Base64.getUrlDecoder().decode(parts[1]), StandardCharsets.UTF_8);
            String[] fields = payload.split("\\|", 3);
            if (fields.length < 3) {
                return null;
            }
            return new InternalCall("1".equals(fields[0]), fields[1], fields[2]);
        } catch (IllegalArgumentException ex) {
            log.debug("内部回连令牌无法解码：{}", ex.getMessage());
            return null;
        }
    }

    private static String header(HttpServletRequest request, String name) {
        String value = request.getHeader(name);
        return value == null ? "" : value.trim();
    }

    private static String decode(String raw) {
        if (raw.isBlank()) {
            return "";
        }
        try {
            return URLDecoder.decode(raw, StandardCharsets.UTF_8);
        } catch (IllegalArgumentException ex) {
            return raw;
        }
    }

    /** 内部回连令牌里承载的身份。 */
    private record InternalCall(boolean canManage, String enterpriseId, String username) {}

    /**
     * 只覆盖 {@code X-Access-Token} 的请求包装：Django 代理传来的原始请求不变，
     * 下游（积木 AI 流式接口 → 脚本）读到的 token 变成内部令牌。
     */
    private static final class AccessTokenRequest extends HttpServletRequestWrapper {

        private final String accessToken;

        private AccessTokenRequest(HttpServletRequest request, String accessToken) {
            super(request);
            this.accessToken = accessToken;
        }

        @Override
        public String getHeader(String name) {
            return HEADER_ACCESS_TOKEN.equalsIgnoreCase(name) ? accessToken : super.getHeader(name);
        }

        @Override
        public Enumeration<String> getHeaders(String name) {
            return HEADER_ACCESS_TOKEN.equalsIgnoreCase(name)
                    ? Collections.enumeration(List.of(accessToken))
                    : super.getHeaders(name);
        }
    }
}
