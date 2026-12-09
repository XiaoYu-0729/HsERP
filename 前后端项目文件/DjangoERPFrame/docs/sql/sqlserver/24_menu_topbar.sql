-- T_MENU_TOPBAR（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_MENU_TOPBAR', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_MENU_TOPBAR] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [name] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [code] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [description] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [is_system] bit NOT NULL,
        [sort] int NOT NULL,
        [enterprise_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL
    );
    ALTER TABLE dbo.[T_MENU_TOPBAR] ADD CONSTRAINT [PK__T_MENU_T__3213E83F57DA896A] PRIMARY KEY ([id]);
    CREATE INDEX [T_MENU_TOPBAR_enterprise_id_55bc8325] ON dbo.[T_MENU_TOPBAR] ([enterprise_id]);
    CREATE UNIQUE INDEX [UQ__T_MENU_T__357D4CF99D8FFAAC] ON dbo.[T_MENU_TOPBAR] ([code]);
END
GO
