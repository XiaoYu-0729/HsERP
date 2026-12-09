package com.springerp.business.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * 业务后端自身配置（{@code erp.report.*}）。
 *
 * <p>服务令牌是 Django 与 Spring 之间唯一的凭证：浏览器拿不到、也不该拿到。
 * 它和 ERP 的用户令牌（JWT）是两回事——用户令牌只在 Django 侧校验，
 * 通过后再由 Django 用服务令牌调用本服务。
 */
@ConfigurationProperties(prefix = "erp.report")
public class ReportProperties {

    /** 服务令牌（Django → Spring）。 */
    private String serviceToken = "";

    /** 启动时执行 db/jimureport.sqlserver.create.sql（幂等）。 */
    private boolean initSchema = true;

    /**
     * 隐藏积木报表自带的蓝色品牌条（只改外观）。
     *
     * <p>置为 false 时 {@code ReportSkinFilter} 不再往页面里注入皮肤样式，
     * 报表页恢复成原样（无需改代码，重启即可）。
     */
    private boolean hideBrandBar = true;

    /** 401 响应里的 realm 文案。 */
    private String realm = "ERP 业务后端";

    public String getServiceToken() {
        return serviceToken;
    }

    public void setServiceToken(String serviceToken) {
        this.serviceToken = serviceToken;
    }

    public boolean isInitSchema() {
        return initSchema;
    }

    public void setInitSchema(boolean initSchema) {
        this.initSchema = initSchema;
    }

    public boolean isHideBrandBar() {
        return hideBrandBar;
    }

    public void setHideBrandBar(boolean hideBrandBar) {
        this.hideBrandBar = hideBrandBar;
    }

    public String getRealm() {
        return realm;
    }

    public void setRealm(String realm) {
        this.realm = realm;
    }
}
