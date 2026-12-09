-- T_FILE_SCOPE（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_FILE_SCOPE', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_FILE_SCOPE] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [enterprise_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [path] nvarchar(255) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [kind] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [dir_name] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [title] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        -- 作用域身份 = 页面路径：非空且必须以 / 开头（与菜单 / 顶栏项 path 规则一致）。
        -- 只有 '/files?scope=personal' 算个人文件页；'/files'、'personal' 等写法不合法。
        CONSTRAINT [CK_FILE_SCOPE_PATH] CHECK (LEN([path]) > 0 AND LEFT([path], 1) = N'/'),
        CONSTRAINT [CK_FILE_SCOPE_KIND] CHECK ([kind] IN (N'personal', N'enterprise'))
    );
    ALTER TABLE dbo.[T_FILE_SCOPE] ADD CONSTRAINT [PK__T_FILE_S__3213E83F21A0B30C] PRIMARY KEY ([id]);
    CREATE INDEX [T_FILE_SCOPE_enterprise_id_55ddd3a5] ON dbo.[T_FILE_SCOPE] ([enterprise_id]);
    CREATE UNIQUE INDEX [UQ_FILE_SCOPE_PATH] ON dbo.[T_FILE_SCOPE] ([enterprise_id], [path]);
END
GO
