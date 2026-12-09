package com.springerp.business.demo;

import com.springerp.business.common.api.ApiResult;
import com.springerp.business.security.ErpServiceTokenFilter;
import jakarta.servlet.http.HttpServletRequest;
import java.time.OffsetDateTime;
import java.util.LinkedHashMap;
import java.util.Map;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 「后续业务服务接入」的样板：一个最小的受保护接口。
 *
 * <p>新业务照这个套路长：
 * <ol>
 *   <li>在 {@code com.springerp.business.<domain>} 下建 Controller，路径统一以 {@code /api/biz} 开头；</li>
 *   <li>身份从 request attribute 取（{@link ErpServiceTokenFilter#ATTR_USER} 等），不要自己解析令牌；</li>
 *   <li>返回 {@link ApiResult}，与 Django 的信封一致；</li>
 *   <li>在 Django 侧加一条反代（{@code /api/biz/**}）与权限校验，浏览器不直连本服务。</li>
 * </ol>
 */
@RestController
@RequestMapping("/api/biz")
public class DemoController {

    @GetMapping("/health")
    public ApiResult<Map<String, Object>> health(HttpServletRequest request) {
        Map<String, Object> data = new LinkedHashMap<>();
        data.put("service", "spring-erp-business");
        data.put("status", "UP");
        data.put("time", OffsetDateTime.now().toString());
        // 证明「服务令牌 → 身份透传」这条链路是通的（不含任何敏感信息）
        data.put("user", request.getAttribute(ErpServiceTokenFilter.ATTR_USER));
        data.put("nickname", request.getAttribute(ErpServiceTokenFilter.ATTR_NICKNAME));
        data.put("enterpriseId", request.getAttribute(ErpServiceTokenFilter.ATTR_ENTERPRISE));
        data.put("canManage", request.getAttribute(ErpServiceTokenFilter.ATTR_CAN_MANAGE));
        return ApiResult.ok(data);
    }
}
