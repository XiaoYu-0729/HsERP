-- T_MENU_TOPBAR_ITEM（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_MENU_TOPBAR_ITEM', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_MENU_TOPBAR_ITEM] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [title] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [path] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [icon] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [sort] int NOT NULL,
        [topbar_id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [level] smallint NOT NULL,
        [parent_id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NULL,
        [IS_SYSTEM] bit NOT NULL,
        [VIEW_COMPONENT] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [ENTERPRISE_ID] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL
    );
    ALTER TABLE dbo.[T_MENU_TOPBAR_ITEM] ADD CONSTRAINT [PK__T_MENU_T__3213E83FE245E4ED] PRIMARY KEY ([id]);
    CREATE INDEX [IDX_TBI_TOPBAR_PARENT] ON dbo.[T_MENU_TOPBAR_ITEM] ([topbar_id], [parent_id], [sort]);
    CREATE INDEX [T_MENU_TOPBAR_ITEM_ENTERPRISE_ID_b69bbf69] ON dbo.[T_MENU_TOPBAR_ITEM] ([ENTERPRISE_ID]);
    CREATE INDEX [T_MENU_TOPBAR_ITEM_parent_id_93e557a5] ON dbo.[T_MENU_TOPBAR_ITEM] ([parent_id]);
    CREATE INDEX [T_MENU_TOPBAR_ITEM_topbar_id_ae3f5388] ON dbo.[T_MENU_TOPBAR_ITEM] ([topbar_id]);
END
GO
