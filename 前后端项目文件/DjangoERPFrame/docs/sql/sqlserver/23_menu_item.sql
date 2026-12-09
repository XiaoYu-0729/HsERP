-- T_MENU_ITEM（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_MENU_ITEM', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_MENU_ITEM] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [name] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [icon] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [path] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [component] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [menu_type] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [level] smallint NOT NULL,
        [sort] int NOT NULL,
        [topbar_enabled] bit NOT NULL,
        [external] bit NOT NULL,
        [visible] bit NOT NULL,
        [enabled] bit NOT NULL,
        [description] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [parent_id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NULL,
        [topbar_id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NULL,
        [enterprise_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL
    );
    ALTER TABLE dbo.[T_MENU_ITEM] ADD CONSTRAINT [PK__T_MENU_I__3213E83FAD97D1DE] PRIMARY KEY ([id]);
    CREATE INDEX [IDX_MENU_PARENT_SORT] ON dbo.[T_MENU_ITEM] ([parent_id], [sort]);
    CREATE INDEX [IDX_MENU_TYPE_ENABLED] ON dbo.[T_MENU_ITEM] ([menu_type], [enabled]);
    CREATE INDEX [T_MENU_ITEM_enterprise_id_625a5795] ON dbo.[T_MENU_ITEM] ([enterprise_id]);
    CREATE INDEX [T_MENU_ITEM_menu_type_799ee59b] ON dbo.[T_MENU_ITEM] ([menu_type]);
    CREATE INDEX [T_MENU_ITEM_parent_id_b0ab98b3] ON dbo.[T_MENU_ITEM] ([parent_id]);
    CREATE INDEX [T_MENU_ITEM_path_0b4cddf5] ON dbo.[T_MENU_ITEM] ([path]);
    CREATE INDEX [T_MENU_ITEM_topbar_id_b0094af0] ON dbo.[T_MENU_ITEM] ([topbar_id]);
    CREATE UNIQUE INDEX [UQ_MENU_ENT_PATH] ON dbo.[T_MENU_ITEM] ([path], [enterprise_id]) WHERE ([path]<>'');
END
GO
