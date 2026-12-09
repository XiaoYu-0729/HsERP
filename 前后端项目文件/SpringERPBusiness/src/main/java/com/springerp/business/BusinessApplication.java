package com.springerp.business;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;

/**
 * ERP 业务后端入口。
 *
 * <p>这一层是「一前端多后端」里的业务侧：Django 负责登录态 / 菜单 / 角色权限，
 * 本服务负责具体业务能力（当前落地的是积木报表），并为后续业务服务留出接入位
 * （统一的服务令牌、统一的 {@code /api/biz} 前缀、统一返回体，见 demo 包）。
 *
 * <p>浏览器**不会**直接访问本服务：所有请求都经由 Django 的 {@code /jmreport/**}、
 * {@code /api/biz/**} 反向代理进来，并带上 {@code X-ERP-Service-Token}。
 *
 * <p>{@code scanBasePackages} 里的 {@code org.jeecg.modules.jmreport} 是积木报表要求的：
 * 它的 Controller / Service 不在 auto-configuration 的扫描范围内，不显式扫会 404。
 */
@SpringBootApplication(scanBasePackages = {"com.springerp.business", "org.jeecg.modules.jmreport"})
@ConfigurationPropertiesScan
public class BusinessApplication {

    public static void main(String[] args) {
        SpringApplication.run(BusinessApplication.class, args);
    }
}
