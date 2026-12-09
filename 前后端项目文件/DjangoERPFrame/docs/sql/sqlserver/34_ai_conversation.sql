-- T_AI_CONVERSATION（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_AI_CONVERSATION', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_AI_CONVERSATION] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [user_id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [enterprise_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [title] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [last_message_at] datetimeoffset(7) NULL,
        [message_count] int NOT NULL,
        [workspace_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL
    );
    ALTER TABLE dbo.[T_AI_CONVERSATION] ADD CONSTRAINT [PK__T_AI_CON__3213E83F4DB73EEF] PRIMARY KEY ([id]);
    CREATE INDEX [IDX_AICONV_ENT_TIME] ON dbo.[T_AI_CONVERSATION] ([enterprise_id], [last_message_at]);
    CREATE INDEX [IDX_AICONV_USER_TIME] ON dbo.[T_AI_CONVERSATION] ([user_id], [last_message_at]);
    CREATE INDEX [T_AI_CONVERSATION_enterprise_id_b2ffdce1] ON dbo.[T_AI_CONVERSATION] ([enterprise_id]);
    CREATE INDEX [T_AI_CONVERSATION_last_message_at_c1970b25] ON dbo.[T_AI_CONVERSATION] ([last_message_at]);
    CREATE INDEX [T_AI_CONVERSATION_user_id_889ed254] ON dbo.[T_AI_CONVERSATION] ([user_id]);
END
GO
