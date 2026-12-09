-- T_SYS_LOGIN_LOG（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_SYS_LOGIN_LOG', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_SYS_LOGIN_LOG] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [user_id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [username] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [nickname] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [enterprise_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [session_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [login_at] datetimeoffset(7) NOT NULL,
        [logout_at] datetimeoffset(7) NULL,
        [logout_type] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [login_ip] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [user_agent] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [role] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [last_seen_at] datetimeoffset(7) NULL,
        [expires_at] datetimeoffset(7) NULL
    );
    ALTER TABLE dbo.[T_SYS_LOGIN_LOG] ADD CONSTRAINT [PK__T_SYS_LO__3213E83FDAE6160B] PRIMARY KEY ([id]);
    CREATE INDEX [IDX_LOGIN_ENT_TIME] ON dbo.[T_SYS_LOGIN_LOG] ([enterprise_id], [login_at]);
    CREATE INDEX [IDX_LOGIN_TIME] ON dbo.[T_SYS_LOGIN_LOG] ([login_at]);
    CREATE INDEX [IDX_LOGIN_USER_TIME] ON dbo.[T_SYS_LOGIN_LOG] ([user_id], [login_at]);
    CREATE INDEX [T_SYS_LOGIN_LOG_enterprise_id_b7a5f159] ON dbo.[T_SYS_LOGIN_LOG] ([enterprise_id]);
    CREATE INDEX [T_SYS_LOGIN_LOG_login_at_14b7b884] ON dbo.[T_SYS_LOGIN_LOG] ([login_at]);
    CREATE INDEX [T_SYS_LOGIN_LOG_session_id_b4d33174] ON dbo.[T_SYS_LOGIN_LOG] ([session_id]);
    CREATE INDEX [T_SYS_LOGIN_LOG_user_id_74083fd2] ON dbo.[T_SYS_LOGIN_LOG] ([user_id]);
    CREATE INDEX [T_SYS_LOGIN_LOG_username_8494a228] ON dbo.[T_SYS_LOGIN_LOG] ([username]);
END
GO
