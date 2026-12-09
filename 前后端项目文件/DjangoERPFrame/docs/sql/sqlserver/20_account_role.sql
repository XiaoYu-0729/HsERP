-- T_ACCOUNT_ROLE（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_ACCOUNT_ROLE', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_ACCOUNT_ROLE] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [name] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [code] nvarchar(40) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [kind] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [sort] int NOT NULL,
        [description] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [builtin] bit NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [MENU_SCOPE] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [ENTERPRISE_ID] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [ACTIONS] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL
    );
    ALTER TABLE dbo.[T_ACCOUNT_ROLE] ADD CONSTRAINT [PK__T_ACCOUN__3213E83F33A650B0] PRIMARY KEY ([id]);
    CREATE INDEX [IDX_ROLE_KIND_SORT] ON dbo.[T_ACCOUNT_ROLE] ([kind], [sort]);
    CREATE INDEX [T_ACCOUNT_ROLE_ENTERPRISE_ID_9b2d2453] ON dbo.[T_ACCOUNT_ROLE] ([ENTERPRISE_ID]);
    CREATE INDEX [T_ACCOUNT_ROLE_kind_28da1b80] ON dbo.[T_ACCOUNT_ROLE] ([kind]);
    CREATE UNIQUE INDEX [UQ_ROLE_ENT_CODE] ON dbo.[T_ACCOUNT_ROLE] ([ENTERPRISE_ID], [code]);
END
GO
