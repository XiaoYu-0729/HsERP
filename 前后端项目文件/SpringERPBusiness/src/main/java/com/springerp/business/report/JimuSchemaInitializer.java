package com.springerp.business.report;

import com.springerp.business.config.ReportProperties;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.io.ClassPathResource;
import org.springframework.dao.DataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * 启动时补齐积木报表的元数据表。
 *
 * <p>积木报表不像 Django 那样有迁移体系：它要求先执行一份初始化 SQL。
 * 为了做到「拉下来就能启动」，这里在启动时按需执行
 * {@code classpath:db/jimureport.sqlserver.create.sql}：
 *
 * <ul>
 *   <li>**幂等**：表/索引已存在（SQL Server 2714 / 1913 / 2705）直接跳过并计数；</li>
 *   <li>**可控**：{@code erp.report.init-schema=false} 可关掉，交给 DBA 手工执行；</li>
 *   <li>**只新增**：脚本只建 {@code jimu_*} 元数据表，不碰 ERP 既有表与数据。</li>
 * </ul>
 */
@Component
public class JimuSchemaInitializer implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(JimuSchemaInitializer.class);

    /** SQL Server：对象已存在 / 索引已存在 / 列已存在 */
    private static final int[] ALREADY_EXISTS = {2714, 1913, 2705};

    private static final String SCRIPT = "db/jimureport.sqlserver.create.sql";

    private final JdbcTemplate jdbcTemplate;
    private final ReportProperties properties;

    public JimuSchemaInitializer(JdbcTemplate jdbcTemplate, ReportProperties properties) {
        this.jdbcTemplate = jdbcTemplate;
        this.properties = properties;
    }

    @Override
    public void run(ApplicationArguments args) {
        if (!properties.isInitSchema()) {
            log.info("已关闭报表建表（erp.report.init-schema=false），跳过 {}", SCRIPT);
            return;
        }
        List<String> statements;
        try {
            statements = splitStatements(readScript());
        } catch (IOException ex) {
            log.error("读取报表初始化脚本失败：{}", SCRIPT, ex);
            return;
        }

        int created = 0;
        int skipped = 0;
        for (String sql : statements) {
            try {
                jdbcTemplate.execute(sql);
                created++;
            } catch (DataAccessException ex) {
                if (isAlreadyExists(ex)) {
                    skipped++;
                    continue;
                }
                log.error("执行报表初始化语句失败：{}", firstLine(sql), ex);
            }
        }
        log.info("报表元数据表检查完成：新建 {} 条，跳过已存在 {} 条（脚本 {}）", created, skipped, SCRIPT);
    }

    private String readScript() throws IOException {
        ClassPathResource resource = new ClassPathResource(SCRIPT);
        try (var in = resource.getInputStream()) {
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        }
    }

    static List<String> splitStatements(String script) {
        List<String> result = new ArrayList<>();
        StringBuilder current = new StringBuilder();
        int depth = 0;
        boolean inQuote = false;
        for (char ch : script.toCharArray()) {
            if (ch == '\'') {
                inQuote = !inQuote;
            }
            if (!inQuote) {
                if (ch == '(') {
                    depth++;
                } else if (ch == ')') {
                    depth = Math.max(0, depth - 1);
                } else if (ch == ';' && depth == 0) {
                    addIfMeaningful(result, current.toString());
                    current.setLength(0);
                    continue;
                }
            }
            current.append(ch);
        }
        addIfMeaningful(result, current.toString());
        return result;
    }

    private static void addIfMeaningful(List<String> target, String raw) {
        String sql = raw.lines()
                .filter(line -> !line.trim().startsWith("--"))
                .reduce("", (a, b) -> a + (a.isEmpty() ? "" : "\n") + b)
                .trim();
        if (!sql.isEmpty()) {
            target.add(sql);
        }
    }

    private static boolean isAlreadyExists(DataAccessException ex) {
        Throwable cause = ex.getRootCause();
        if (cause instanceof SQLException sqlException) {
            for (int code : ALREADY_EXISTS) {
                if (sqlException.getErrorCode() == code) {
                    return true;
                }
            }
        }
        return false;
    }

    private static String firstLine(String sql) {
        int index = sql.indexOf('\n');
        return (index < 0 ? sql : sql.substring(0, index)).trim();
    }
}
