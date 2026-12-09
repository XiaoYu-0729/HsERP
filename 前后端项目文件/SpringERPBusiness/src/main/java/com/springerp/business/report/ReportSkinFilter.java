package com.springerp.business.report;

import com.springerp.business.config.ReportProperties;
import com.springerp.business.security.ErpServiceTokenFilter;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.Ordered;
import org.springframework.core.io.ClassPathResource;
import org.springframework.core.io.Resource;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;
import org.springframework.web.util.ContentCachingResponseWrapper;

/**
 * 报表皮肤注入器：给积木报表的 HTML 页面补上皮肤样式与一段轻量脚本。
 *
 * <p><b>为什么需要它</b>：积木报表的页面模板是打包在 starter jar 里的二进制资源
 * （{@code META-INF/.templates/*}），外部无法改；它的样式来自
 * {@code /jmreport/desreport_/**}（{@code JimuReportConfiguration.addResourceHandlers} 映射到
 * {@code classpath:/static/jmreport/desreport_/}），同样在 jar 里。所以「不碰 jar、
 * 不改 Django 代理」的可行做法只有两条：自己放一份 CSS + 在页面 HTML 里引用它。
 *
 * <p><b>做了什么</b>：仅对 {@code GET /jmreport/**} 且 {@code Accept} 含 {@code text/html}
 * 的「文档请求」缓冲响应，在 {@code </head>} 前插入一行
 * {@code <link rel="stylesheet" href="/jmreport/desreport_/erp-report-skin.css">} 与
 * {@code <script defer src="/jmreport/desreport_/erp-report-skin.js">}（脚本只量按钮宽度，不改 DOM）。
 * JS / CSS / 图片 / 导出文件不缓冲、不改写；不属于「自家代理」的请求直接放行。
 *
 * <p><b>失败即降级</b>：任何异常都原样回吐未修改的响应，页面照常打开，只是没有皮肤；
 * 不会因为「美化」影响报表数据展示与交互。
 */
@Component
@Order(Ordered.LOWEST_PRECEDENCE)
public class ReportSkinFilter extends OncePerRequestFilter {

    private static final Logger log = LoggerFactory.getLogger(ReportSkinFilter.class);

    /** 皮肤样式地址（由本服务的静态资源处理器提供，见 JimuReportConfiguration 的 /jmreport/desreport_/**）。 */
    public static final String SKIN_HREF = "/jmreport/desreport_/erp-report-skin.css";

    /** 皮肤脚本地址：只量按钮宽度写 CSS 变量（列表页把「新建报表」摆到「导入报表」右边）。 */
    public static final String SCRIPT_HREF = "/jmreport/desreport_/erp-report-skin.js";

    /**
     * 插在 {@code </head>} 前的两行：样式 + 延迟脚本（defer，不阻塞首屏）。
     *
     * <p><b>为什么带 {@code ?v=}</b>：Spring 的静态资源默认带
     * {@code Cache-Control: max-age=2592000}（30 天），URL 不变的话浏览器会一直用旧文件 ——
     * 改了皮肤用户却「看起来没更新」，就是这里。版本号取皮肤文件的 Last-Modified（启动时算一次），
     * 每次改文件 + 重启就是一个新 URL，绕开旧缓存。
     */
    private final String skinSnippet;

    /** 非列表页（设计器 / 预览）只注入脚本：脚本自己按页面能力决定做什么。 */
    private final String scriptSnippet;

    /** {@code </head>} 可能带空白，大小写不敏感地找一次即可。 */
    private static final Pattern HEAD_END = Pattern.compile("</head\\s*>", Pattern.CASE_INSENSITIVE);

    /** 设计器的 HTML 没有 {@code </head>}，退而插在 {@code <body>} 之前。 */
    private static final Pattern BODY_START = Pattern.compile("<body\\b", Pattern.CASE_INSENSITIVE);

    private static final Pattern CHARSET = Pattern.compile("charset=([\\w-]+)", Pattern.CASE_INSENSITIVE);

    private final ReportProperties properties;

    public ReportSkinFilter(ReportProperties properties) {
        this.properties = properties;
        this.skinSnippet = buildSnippet(true);
        this.scriptSnippet = buildSnippet(false);
    }

    /**
     * 皮肤版本号 = CSS 与 JS 两个文件的**最新修改时间**。
     *
     * 之前只取 CSS 的 lastModified，结果「只改 JS」时 `?v=` 不变，浏览器继续用缓存的旧脚本，
     * 表现就是“代码改了但页面没变”（排查时极容易被误判成逻辑没修好）。
     * 现在任一文件变动都会换 URL；同时 `SkinAssetCacheFilter` 给这两个资源加了 no-cache，
     * 双保险。
     */
    private static String skinVersion() {
        long latest = 0L;
        for (String name : new String[] {"erp-report-skin.css", "erp-report-skin.js"}) {
            try {
                Resource resource = new ClassPathResource("static/jmreport/desreport_/" + name);
                latest = Math.max(latest, resource.lastModified());
            } catch (Exception ignored) {
                // 单个文件拿不到不影响另一个
            }
        }
        return latest > 0 ? String.valueOf(latest) : String.valueOf(System.currentTimeMillis());
    }

    private static String buildSnippet(boolean withStyles) {
        String version = "?v=" + skinVersion();
        String script = "<script defer src=\"" + SCRIPT_HREF + version + "\"></script>";
        if (!withStyles) {
            return script;
        }
        return "<link rel=\"stylesheet\" href=\"" + SKIN_HREF + version + "\">" + script;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        // 只处理自家代理转发进来的报表页面；令牌校验没通过的请求交给 ErpServiceTokenFilter
        if (request.getAttribute(ErpServiceTokenFilter.ATTR_VERIFIED) == null) {
            return true;
        }
        if (!properties.isHideBrandBar()) {
            return true;
        }
        if (!"GET".equalsIgnoreCase(request.getMethod())) {
            return true;
        }
        if (!request.getRequestURI().startsWith("/jmreport/")) {
            return true;
        }
        // 只缓冲「文档」请求：静态资源（js/css/图片）与导出文件的 Accept 不含 text/html
        String accept = request.getHeader("Accept");
        return accept == null || !accept.toLowerCase(Locale.ROOT).contains("text/html");
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        ContentCachingResponseWrapper wrapper = new ContentCachingResponseWrapper(response);
        boolean written = false;
        try {
            chain.doFilter(request, wrapper);
            written = injectSkin(request.getRequestURI(), wrapper, response);
        } finally {
            if (!written) {
                // 没改写（或中途异常）：原样回吐，保证功能不受影响
                wrapper.copyBodyToResponse();
            }
        }
    }

    /**
     * 在 {@code </head>} 前插入皮肤样式；返回 true 表示已把改写后的内容写回真实响应。
     */
    private boolean injectSkin(
            String uri, ContentCachingResponseWrapper wrapper, HttpServletResponse response)
            throws IOException {
        String contentType = wrapper.getContentType();
        if (contentType == null || !contentType.toLowerCase(Locale.ROOT).contains("text/html")) {
            return false;
        }
        if (response.isCommitted()) {
            return false;
        }
        byte[] body = wrapper.getContentAsByteArray();
        if (body.length == 0) {
            return false;
        }
        Charset charset = resolveCharset(contentType, wrapper.getCharacterEncoding());
        String html = new String(body, charset);
        // 已经注入过（或被上游加过）就不重复
        if (html.contains(SCRIPT_HREF)) {
            return false;
        }
        // 列表页给整套样式（布局改造）；设计器等其它页面只给脚本 ——
        // 那些页面的结构完全不同，样式塞进去只会互相打架，脚本自己会带上需要的少量样式。
        String snippet = isListPage(uri) ? skinSnippet : scriptSnippet;
        Matcher head = HEAD_END.matcher(html);
        String patched;
        if (head.find()) {
            patched = head.replaceFirst(Matcher.quoteReplacement(snippet) + "</head>");
        } else {
            // 设计器的 HTML 没有 `</head>`（head 一直开到 <body>），退到 <body> 前插入
            Matcher bodyStart = BODY_START.matcher(html);
            if (!bodyStart.find()) {
                return false;
            }
            patched = bodyStart.replaceFirst(Matcher.quoteReplacement(snippet) + "$0");
        }
        byte[] out = patched.getBytes(charset);
        // 上游可能给过 Content-Length，长度已变，这里必须重设，否则会被截断
        response.setContentLength(out.length);
        response.getOutputStream().write(out);
        response.flushBuffer();
        log.debug("已注入报表皮肤：{}（{} → {} 字节）", uri, body.length, out.length);
        return true;
    }

    /** 列表页（只有它有 ERP 改造过的壳体：工具栏 / 目录面板 / 卡片网格） */
    private static boolean isListPage(String uri) {
        return uri != null && uri.startsWith("/jmreport/list");
    }

    /** 字符集优先取 Content-Type 里的 charset，其次容器编码，最后按 UTF-8。 */
    private Charset resolveCharset(String contentType, String encoding) {
        Matcher matcher = CHARSET.matcher(contentType);
        if (matcher.find()) {
            Charset charset = charsetOrNull(matcher.group(1));
            if (charset != null) {
                return charset;
            }
        }
        Charset charset = charsetOrNull(encoding);
        return charset != null ? charset : StandardCharsets.UTF_8;
    }

    private Charset charsetOrNull(String name) {
        if (name == null || name.isBlank()) {
            return null;
        }
        try {
            return Charset.forName(name.trim());
        } catch (RuntimeException ignored) {
            return null;
        }
    }
}
