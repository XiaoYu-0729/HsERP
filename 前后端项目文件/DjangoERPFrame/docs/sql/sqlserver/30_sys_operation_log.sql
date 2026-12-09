-- T_SYS_OPERATION_LOG（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_SYS_OPERATION_LOG', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_SYS_OPERATION_LOG] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [user_id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [username] nvarchar(150) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [nickname] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [role] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [enterprise_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [module] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [module_path] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [button] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [target_type] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [target] nvarchar(128) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [target_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [action] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [result] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [http_status] smallint NOT NULL,
        [error_msg] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [duration_ms] int NOT NULL,
        [method] nvarchar(8) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [path] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [ip] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [user_agent] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [biz_code] smallint NOT NULL,
        [topbar] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [topbar_item] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [request_count] smallint NOT NULL
    );
    ALTER TABLE dbo.[T_SYS_OPERATION_LOG] ADD CONSTRAINT [PK__T_SYS_OP__3213E83F2C560789] PRIMARY KEY ([id]);
    CREATE INDEX [IDX_OPLOG_ACTION_TIME] ON dbo.[T_SYS_OPERATION_LOG] ([action], [created_at]);
    CREATE INDEX [IDX_OPLOG_ENT_TIME] ON dbo.[T_SYS_OPERATION_LOG] ([enterprise_id], [created_at]);
    CREATE INDEX [IDX_OPLOG_MODULE_TIME] ON dbo.[T_SYS_OPERATION_LOG] ([module], [created_at]);
    CREATE INDEX [IDX_OPLOG_TIME] ON dbo.[T_SYS_OPERATION_LOG] ([created_at]);
    CREATE INDEX [IDX_OPLOG_USER_TIME] ON dbo.[T_SYS_OPERATION_LOG] ([user_id], [created_at]);
    CREATE INDEX [T_SYS_OPERATION_LOG_action_15527c13] ON dbo.[T_SYS_OPERATION_LOG] ([action]);
    CREATE INDEX [T_SYS_OPERATION_LOG_enterprise_id_0c47394e] ON dbo.[T_SYS_OPERATION_LOG] ([enterprise_id]);
    CREATE INDEX [T_SYS_OPERATION_LOG_module_83447377] ON dbo.[T_SYS_OPERATION_LOG] ([module]);
    CREATE INDEX [T_SYS_OPERATION_LOG_user_id_d7d344a6] ON dbo.[T_SYS_OPERATION_LOG] ([user_id]);
END
GO
