-- ===========================================================================
-- 积木报表（JimuReport 2.5.6.1）元数据表：SQL Server 版初始化脚本
--
-- 来源：官方 db/jimureport.mysql5.7.create.sql 中的 jimu_* 建表语句，
--       按 SQL Server 语法逐列转换（varchar→nvarchar、text→nvarchar(max)、
--       datetime→datetime2、tinyint(1)→bit、去 COMMENT/ENGINE/CHARSET、
--       INDEX 拆成独立语句）。只保留报表引擎自身需要的 16 张表，
--       不含官方示例库表（demo / rep_demo_* / test_* 等）。
--
-- 执行方式：由 Spring Boot 启动时的 JimuSchemaInitializer 自动执行（幂等，
--           已存在的表会被跳过）；也可手工在 SSMS 里跑一遍。
-- 说明：这些是**报表引擎自己的元数据表**，ERP 既有表与数据不受任何影响。
-- ===========================================================================

/* 积木报表元数据表：jimu_report */
CREATE TABLE [jimu_report] (
    [id] nvarchar(32) NOT NULL,
    [code] nvarchar(50) NULL,
    [name] nvarchar(50) NULL,
    [note] nvarchar(255) NULL,
    [status] nvarchar(10) NULL,
    [type] nvarchar(50) NULL,
    [json_str] nvarchar(max) NULL,
    [api_url] nvarchar(255) NULL,
    [thumb] nvarchar(max) NULL,
    [create_by] nvarchar(50) NULL,
    [create_time] datetime2 NULL,
    [update_by] nvarchar(50) NULL,
    [update_time] datetime2 NULL,
    [del_flag] bit NULL,
    [api_method] nvarchar(255) NULL,
    [api_code] nvarchar(255) NULL,
    [template] bit NULL,
    [view_count] bigint DEFAULT 0 NULL,
    [css_str] nvarchar(max) NULL,
    [js_str] nvarchar(max) NULL,
    [py_str] nvarchar(max) NULL,
    [tenant_id] nvarchar(10) NULL,
    [update_count] int DEFAULT 0 NULL,
    [submit_form] bit NULL,
    [is_multi_sheet] tinyint NULL,
    CONSTRAINT [PK_jimu_report] PRIMARY KEY ([id])
);

CREATE UNIQUE INDEX [uniq_jmreport_code] ON [jimu_report] ([code]);

CREATE INDEX [uniq_jmreport_createby] ON [jimu_report] ([create_by]);

CREATE INDEX [uniq_jmreport_delflag] ON [jimu_report] ([del_flag]);

/* 积木报表元数据表：jimu_report_category */
CREATE TABLE [jimu_report_category] (
    [id] nvarchar(32) NOT NULL,
    [name] nvarchar(100) NOT NULL,
    [parent_id] nvarchar(32) NULL,
    [iz_leaf] int NULL,
    [source_type] nvarchar(10) NULL,
    [create_by] nvarchar(32) NULL,
    [create_time] datetime2 NULL,
    [update_by] nvarchar(32) NULL,
    [update_time] datetime2 NULL,
    [tenant_id] nvarchar(11) NULL,
    [del_flag] int NULL,
    [sort_no] int NULL,
    CONSTRAINT [PK_jimu_report_category] PRIMARY KEY ([id])
);

/* 积木报表元数据表：jimu_report_data_source */
CREATE TABLE [jimu_report_data_source] (
    [id] nvarchar(36) NOT NULL,
    [name] nvarchar(100) NULL,
    [report_id] nvarchar(100) NULL,
    [code] nvarchar(100) NULL,
    [remark] nvarchar(200) NULL,
    [db_type] nvarchar(10) NULL,
    [db_driver] nvarchar(100) NULL,
    [db_url] nvarchar(500) NULL,
    [db_username] nvarchar(100) NULL,
    [db_password] nvarchar(100) NULL,
    [create_by] nvarchar(50) NULL,
    [create_time] datetime2 NULL,
    [update_by] nvarchar(50) NULL,
    [update_time] datetime2 NULL,
    [connect_times] int DEFAULT 0 NULL,
    [tenant_id] nvarchar(10) NULL,
    [type] nvarchar(10) NULL,
    CONSTRAINT [PK_jimu_report_data_source] PRIMARY KEY ([id])
);

CREATE INDEX [idx_jmdatasource_report_id] ON [jimu_report_data_source] ([report_id]);

CREATE INDEX [idx_jmdatasource_code] ON [jimu_report_data_source] ([code]);

/* 积木报表元数据表：jimu_report_db */
CREATE TABLE [jimu_report_db] (
    [id] nvarchar(36) NOT NULL,
    [jimu_report_id] nvarchar(32) NULL,
    [create_by] nvarchar(50) NULL,
    [update_by] nvarchar(50) NULL,
    [create_time] datetime2 NULL,
    [update_time] datetime2 NULL,
    [db_code] nvarchar(32) NULL,
    [db_ch_name] nvarchar(50) NULL,
    [db_type] nvarchar(32) NULL,
    [db_table_name] nvarchar(32) NULL,
    [db_dyn_sql] nvarchar(max) NULL,
    [db_key] nvarchar(32) NULL,
    [tb_db_key] nvarchar(32) NULL,
    [tb_db_table_name] nvarchar(32) NULL,
    [java_type] nvarchar(32) NULL,
    [java_value] nvarchar(255) NULL,
    [api_url] nvarchar(255) NULL,
    [api_method] nvarchar(255) NULL,
    [is_list] nvarchar(10) DEFAULT '0' NULL,
    [is_page] nvarchar(10) NULL,
    [db_source] nvarchar(255) NULL,
    [db_source_type] nvarchar(50) NULL,
    [json_data] nvarchar(max) NULL,
    [api_convert] nvarchar(255) NULL,
    [iz_shared_source] int NULL,
    [jimu_shared_source_id] nvarchar(32) NULL,
    CONSTRAINT [PK_jimu_report_db] PRIMARY KEY ([id])
);

CREATE INDEX [idx_jmreportdb_db_key] ON [jimu_report_db] ([db_key]);

CREATE INDEX [idx_jimu_report_id] ON [jimu_report_db] ([jimu_report_id]);

CREATE INDEX [idx_db_source_id] ON [jimu_report_db] ([db_source]);

/* 积木报表元数据表：jimu_report_db_field */
CREATE TABLE [jimu_report_db_field] (
    [id] nvarchar(36) NOT NULL,
    [create_by] nvarchar(50) NULL,
    [create_time] datetime2 NULL,
    [update_by] nvarchar(50) NULL,
    [update_time] datetime2 NULL,
    [jimu_report_db_id] nvarchar(32) NULL,
    [field_name] nvarchar(80) NULL,
    [field_name_physics] nvarchar(200) NULL,
    [field_text] nvarchar(50) NULL,
    [widget_type] nvarchar(50) NULL,
    [widget_width] int NULL,
    [order_num] int NULL,
    [search_flag] int DEFAULT 0 NULL,
    [search_mode] int NULL,
    [dict_code] nvarchar(255) NULL,
    [search_value] nvarchar(100) NULL,
    [search_format] nvarchar(50) NULL,
    [ext_json] nvarchar(max) NULL,
    CONSTRAINT [PK_jimu_report_db_field] PRIMARY KEY ([id])
);

CREATE INDEX [idx_jrdf_jimu_report_db_id] ON [jimu_report_db_field] ([jimu_report_db_id]);

CREATE INDEX [idx_dbfield_order_num] ON [jimu_report_db_field] ([order_num]);

/* 积木报表元数据表：jimu_report_db_param */
CREATE TABLE [jimu_report_db_param] (
    [id] nvarchar(36) NOT NULL,
    [jimu_report_head_id] nvarchar(36) NOT NULL,
    [param_name] nvarchar(32) NOT NULL,
    [param_txt] nvarchar(32) NULL,
    [param_value] nvarchar(1000) NULL,
    [order_num] int NULL,
    [create_by] nvarchar(50) NULL,
    [create_time] datetime2 NULL,
    [update_by] nvarchar(50) NULL,
    [update_time] datetime2 NULL,
    [search_flag] int NULL,
    [widget_type] nvarchar(50) NULL,
    [search_mode] int NULL,
    [dict_code] nvarchar(255) NULL,
    [search_format] nvarchar(50) NULL,
    [ext_json] nvarchar(max) NULL,
    CONSTRAINT [PK_jimu_report_db_param] PRIMARY KEY ([id])
);

CREATE INDEX [idx_jrdp_jimu_report_head_id] ON [jimu_report_db_param] ([jimu_report_head_id]);

/* 积木报表元数据表：jimu_report_export_job */
CREATE TABLE [jimu_report_export_job] (
    [id] nvarchar(32) NOT NULL,
    [name] nvarchar(100) NULL,
    [begin_time] datetime2 NULL,
    [end_time] datetime2 NULL,
    [exec_interval] nvarchar(100) NULL,
    [report_conf] nvarchar(max) NULL,
    [last_run_time] datetime2 NULL,
    [receiver_email] nvarchar(max) NULL,
    [file_sync_path] nvarchar(255) NULL,
    [status] int NULL,
    [create_by] nvarchar(50) NULL,
    [create_time] datetime2 NULL,
    [update_by] nvarchar(50) NULL,
    [update_time] datetime2 NULL,
    [tenant_id] nvarchar(10) NULL,
    CONSTRAINT [PK_jimu_report_export_job] PRIMARY KEY ([id])
);

/* 积木报表元数据表：jimu_report_export_log */
CREATE TABLE [jimu_report_export_log] (
    [id] nvarchar(32) NOT NULL,
    [batch_no] nvarchar(50) NULL,
    [export_channel] nvarchar(20) NULL,
    [export_from] nvarchar(20) NULL,
    [from_id] nvarchar(32) NULL,
    [export_type] nvarchar(10) NULL,
    [report_id] nvarchar(max) NULL,
    [download_path] nvarchar(255) NULL,
    [status] nvarchar(15) NULL,
    [err_msg] nvarchar(max) NULL,
    [create_by] nvarchar(32) NULL,
    [create_time] datetime2 NULL,
    [update_time] datetime2 NULL,
    [tenant_id] nvarchar(10) NULL,
    CONSTRAINT [PK_jimu_report_export_log] PRIMARY KEY ([id])
);

/* 积木报表元数据表：jimu_report_ext_data */
CREATE TABLE [jimu_report_ext_data] (
    [id] nvarchar(32) NOT NULL,
    [biz_type] nvarchar(100) NOT NULL,
    [name] nvarchar(200) NULL,
    [descr] nvarchar(500) NULL,
    [tags] nvarchar(255) NULL,
    [data_value] nvarchar(max) NULL,
    [metadata] nvarchar(500) NULL,
    [status] tinyint DEFAULT 1 NULL,
    [create_by] nvarchar(50) NULL,
    [create_time] datetime2 DEFAULT SYSDATETIME() NULL,
    [update_by] nvarchar(50) NULL,
    [update_time] datetime2 DEFAULT SYSDATETIME() NULL,
    CONSTRAINT [PK_jimu_report_ext_data] PRIMARY KEY ([id])
);

CREATE INDEX [idx_biz] ON [jimu_report_ext_data] ([biz_type]);

/* 积木报表元数据表：jimu_report_icon_lib */
CREATE TABLE [jimu_report_icon_lib] (
    [id] nvarchar(32) NOT NULL,
    [name] nvarchar(100) NULL,
    [type] nvarchar(32) NULL,
    [image_url] nvarchar(255) NULL,
    [create_by] nvarchar(32) NULL,
    [create_time] datetime2 NULL,
    [update_by] nvarchar(32) NULL,
    [update_time] datetime2 NULL,
    [tenant_id] int NULL,
    CONSTRAINT [PK_jimu_report_icon_lib] PRIMARY KEY ([id])
);

/* 积木报表元数据表：jimu_report_link */
CREATE TABLE [jimu_report_link] (
    [id] nvarchar(32) NOT NULL,
    [report_id] nvarchar(32) NULL,
    [parameter] nvarchar(max) NULL,
    [eject_type] nvarchar(1) NULL,
    [link_name] nvarchar(255) NULL,
    [api_method] nvarchar(1) NULL,
    [link_type] nvarchar(1) NULL,
    [api_url] nvarchar(1000) NULL,
    [link_chart_id] nvarchar(50) NULL,
    [expression] nvarchar(255) NULL,
    [requirement] nvarchar(255) NULL,
    CONSTRAINT [PK_jimu_report_link] PRIMARY KEY ([id])
);

CREATE INDEX [uniq_link_reportid] ON [jimu_report_link] ([report_id]);

/* 积木报表元数据表：jimu_report_map */
CREATE TABLE [jimu_report_map] (
    [id] nvarchar(64) NOT NULL,
    [label] nvarchar(125) NULL,
    [name] nvarchar(125) NULL,
    [data] nvarchar(max) NULL,
    [create_by] nvarchar(32) NULL,
    [create_time] datetime2 NULL,
    [update_by] nvarchar(32) NULL,
    [update_time] datetime2 NULL,
    [del_flag] nvarchar(1) NULL,
    [sys_org_code] nvarchar(64) NULL,
    CONSTRAINT [PK_jimu_report_map] PRIMARY KEY ([id])
);

CREATE UNIQUE INDEX [uniq_jmreport_map_name] ON [jimu_report_map] ([name]);

/* 积木报表元数据表：jimu_report_share */
CREATE TABLE [jimu_report_share] (
    [id] nvarchar(32) NOT NULL,
    [report_id] nvarchar(32) NULL,
    [preview_url] nvarchar(1000) NULL,
    [preview_lock] nvarchar(4) NULL,
    [last_update_time] datetime2 NULL,
    [term_of_validity] nvarchar(1) NULL,
    [status] nvarchar(1) NULL,
    [preview_lock_status] nvarchar(1) NULL,
    [share_token] nvarchar(50) NULL,
    CONSTRAINT [PK_jimu_report_share] PRIMARY KEY ([id])
);

CREATE UNIQUE INDEX [uniq_report_id] ON [jimu_report_share] ([report_id]);

CREATE INDEX [idx_jrs_share_token] ON [jimu_report_share] ([share_token]);

/* 积木报表元数据表：jimu_report_sheet */
CREATE TABLE [jimu_report_sheet] (
    [id] nvarchar(64) NOT NULL,
    [report_id] nvarchar(64) NOT NULL,
    [sheet_name] nvarchar(255) NOT NULL,
    [sheet_order] int NOT NULL,
    [json_str] nvarchar(max) NULL,
    [create_time] datetime2 NULL,
    [update_time] datetime2 NULL,
    [create_by] nvarchar(64) NULL,
    [update_by] nvarchar(64) NULL,
    CONSTRAINT [PK_jimu_report_sheet] PRIMARY KEY ([id])
);

CREATE INDEX [idx_report_id] ON [jimu_report_sheet] ([report_id]);

CREATE INDEX [idx_sheet_order] ON [jimu_report_sheet] ([report_id], [sheet_order]);

/* 积木报表元数据表：jimu_dict */
CREATE TABLE [jimu_dict] (
    [id] nvarchar(32) NOT NULL,
    [dict_name] nvarchar(100) NULL,
    [dict_code] nvarchar(100) NULL,
    [description] nvarchar(255) NULL,
    [del_flag] int NULL,
    [create_by] nvarchar(32) NULL,
    [create_time] datetime2 NULL,
    [update_by] nvarchar(32) NULL,
    [update_time] datetime2 NULL,
    [type] int DEFAULT 0 NULL,
    [tenant_id] nvarchar(10) NULL,
    CONSTRAINT [PK_jimu_dict] PRIMARY KEY ([id])
);

CREATE UNIQUE INDEX [uk_sd_dict_code] ON [jimu_dict] ([dict_code]);

/* 积木报表元数据表：jimu_dict_item */
CREATE TABLE [jimu_dict_item] (
    [id] nvarchar(32) NOT NULL,
    [dict_id] nvarchar(32) NULL,
    [item_text] nvarchar(100) NULL,
    [item_value] nvarchar(100) NULL,
    [description] nvarchar(255) NULL,
    [sort_order] int NULL,
    [status] int NULL,
    [create_by] nvarchar(32) NULL,
    [create_time] datetime2 NULL,
    [update_by] nvarchar(32) NULL,
    [update_time] datetime2 NULL,
    CONSTRAINT [PK_jimu_dict_item] PRIMARY KEY ([id])
);

CREATE INDEX [idx_sdi_role_dict_id] ON [jimu_dict_item] ([dict_id]);

CREATE INDEX [idx_sdi_role_sort_order] ON [jimu_dict_item] ([sort_order]);

CREATE INDEX [idx_sdi_status] ON [jimu_dict_item] ([status]);

CREATE INDEX [idx_sdi_dict_val] ON [jimu_dict_item] ([dict_id], [item_value]);

-- ============================================================================
-- 租户列加宽：官方脚本给的是 NVARCHAR(10)，而 ERP 的企业编号最长 20 位。
-- 不加固就会被截断：两个不同企业可能落到同一个 tenant_id，直接造成「串报表」。
-- 幂等：已经是 64 位（或更宽）时这条 IF 不成立，语句空转。
-- ============================================================================

IF EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'jimu_report'
           AND COLUMN_NAME = 'tenant_id' AND CHARACTER_MAXIMUM_LENGTH < 64)
ALTER TABLE [jimu_report] ALTER COLUMN [tenant_id] NVARCHAR(64) NULL;

IF EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'jimu_report_data_source'
           AND COLUMN_NAME = 'tenant_id' AND CHARACTER_MAXIMUM_LENGTH < 64)
ALTER TABLE [jimu_report_data_source] ALTER COLUMN [tenant_id] NVARCHAR(64) NULL;

IF EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'jimu_report_category'
           AND COLUMN_NAME = 'tenant_id' AND CHARACTER_MAXIMUM_LENGTH < 64)
ALTER TABLE [jimu_report_category] ALTER COLUMN [tenant_id] NVARCHAR(64) NULL;

IF EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'jimu_report_export_job'
           AND COLUMN_NAME = 'tenant_id' AND CHARACTER_MAXIMUM_LENGTH < 64)
ALTER TABLE [jimu_report_export_job] ALTER COLUMN [tenant_id] NVARCHAR(64) NULL;

IF EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'jimu_report_export_log'
           AND COLUMN_NAME = 'tenant_id' AND CHARACTER_MAXIMUM_LENGTH < 64)
ALTER TABLE [jimu_report_export_log] ALTER COLUMN [tenant_id] NVARCHAR(64) NULL;
