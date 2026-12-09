-- T_ROLE_MENU（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_ROLE_MENU', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_ROLE_MENU] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [MENU_ID] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [ROLE_ID] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL
    );
    ALTER TABLE dbo.[T_ROLE_MENU] ADD CONSTRAINT [PK__T_ROLE_M__3213E83FBA1A20E2] PRIMARY KEY ([id]);
    CREATE INDEX [T_ROLE_MENU_MENU_ID_5b39038f] ON dbo.[T_ROLE_MENU] ([MENU_ID]);
    CREATE INDEX [T_ROLE_MENU_ROLE_ID_3452ab3b] ON dbo.[T_ROLE_MENU] ([ROLE_ID]);
    CREATE UNIQUE INDEX [UQ_ROLE_MENU] ON dbo.[T_ROLE_MENU] ([ROLE_ID], [MENU_ID]);
END
GO
