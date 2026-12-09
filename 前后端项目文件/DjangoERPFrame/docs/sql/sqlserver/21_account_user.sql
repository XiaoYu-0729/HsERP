-- T_ACCOUNT_USER（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_ACCOUNT_USER', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_ACCOUNT_USER] (
        [password] nvarchar(128) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [last_login] datetimeoffset(7) NULL,
        [is_superuser] bit NOT NULL,
        [username] nvarchar(150) COLLATE Chinese_PRC_CS_AS NOT NULL,
        [first_name] nvarchar(150) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [last_name] nvarchar(150) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [email] nvarchar(254) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [is_staff] bit NOT NULL,
        [is_active] bit NOT NULL,
        [date_joined] datetimeoffset(7) NOT NULL,
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [nickname] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [enterprise_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [phone] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [role] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [last_login_ip] nvarchar(39) COLLATE Chinese_PRC_CI_AS NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [CUSTOM_ROLE_ID] nvarchar(32) COLLATE Chinese_PRC_CI_AS NULL,
        [work_status] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [employee_id] bigint NULL,
        [login_count] bigint NOT NULL,
        [must_change_password] bit NOT NULL
    );
    ALTER TABLE dbo.[T_ACCOUNT_USER] ADD CONSTRAINT [PK__T_ACCOUN__3213E83F7313263E] PRIMARY KEY ([id]);
    CREATE INDEX [IDX_USER_ENT_ROLE] ON dbo.[T_ACCOUNT_USER] ([enterprise_id], [role]);
    CREATE INDEX [T_ACCOUNT_USER_CUSTOM_ROLE_ID_38309d3b] ON dbo.[T_ACCOUNT_USER] ([CUSTOM_ROLE_ID]);
    CREATE INDEX [T_ACCOUNT_USER_employee_id_f79797f9] ON dbo.[T_ACCOUNT_USER] ([employee_id]);
    CREATE INDEX [T_ACCOUNT_USER_enterprise_id_944e1efb] ON dbo.[T_ACCOUNT_USER] ([enterprise_id]);
    CREATE INDEX [T_ACCOUNT_USER_role_e314dda6] ON dbo.[T_ACCOUNT_USER] ([role]);
    CREATE INDEX [T_ACCOUNT_USER_work_status_9b508f7b] ON dbo.[T_ACCOUNT_USER] ([work_status]);
    CREATE UNIQUE INDEX [UQ_USER_ENTERPRISE_USERNAME] ON dbo.[T_ACCOUNT_USER] ([username], [enterprise_id]);
END
GO
