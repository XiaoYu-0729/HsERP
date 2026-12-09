package com.springerp.business.common.api;

import java.util.List;
import java.util.Map;

/**
 * 业务服务统一返回体。
 *
 * <p>形状与 Django 的 {@code {code, msg, data}} 对齐：前端只认一种信封，
 * 以后哪个业务能力搬到 Spring 都不需要改页面代码。
 */
public record ApiResult<T>(int code, String msg, T data) {

    public static <T> ApiResult<T> ok(T data) {
        return new ApiResult<>(200, "success", data);
    }

    public static ApiResult<Map<String, Object>> fail(int code, String msg) {
        return new ApiResult<>(code, msg, Map.of());
    }

    public static ApiResult<List<Object>> failList(int code, String msg) {
        return new ApiResult<>(code, msg, List.of());
    }
}
