-- T_ROLE_ACTION_SCOPE（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_ROLE_ACTION_SCOPE', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_ROLE_ACTION_SCOPE] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [SCOPE_TYPE] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [SCOPE_KEY] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [ACTIONS] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [ROLE_ID] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL
    );
    ALTER TABLE dbo.[T_ROLE_ACTION_SCOPE] ADD CONSTRAINT [PK__T_ROLE_A__3213E83F99A25714] PRIMARY KEY ([id]);
    CREATE INDEX [T_ROLE_ACTION_SCOPE_ROLE_ID_560410a0] ON dbo.[T_ROLE_ACTION_SCOPE] ([ROLE_ID]);
    CREATE UNIQUE INDEX [UQ_ROLE_ACTION_SCOPE] ON dbo.[T_ROLE_ACTION_SCOPE] ([ROLE_ID], [SCOPE_TYPE], [SCOPE_KEY]);
END
GO
