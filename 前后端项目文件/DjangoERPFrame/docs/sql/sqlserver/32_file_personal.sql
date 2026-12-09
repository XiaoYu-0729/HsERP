-- T_FILE_PERSONAL（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_FILE_PERSONAL', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_FILE_PERSONAL] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [user_id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [enterprise_code] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [container] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [dir_name] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL
    );
    ALTER TABLE dbo.[T_FILE_PERSONAL] ADD CONSTRAINT [PK__T_FILE_P__3213E83F7FD376A6] PRIMARY KEY ([id]);
    CREATE UNIQUE INDEX [UQ__T_FILE_P__B9BE370E76556630] ON dbo.[T_FILE_PERSONAL] ([user_id]);
END
GO
