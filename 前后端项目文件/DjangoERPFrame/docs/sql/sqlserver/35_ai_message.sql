-- T_AI_MESSAGE（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_AI_MESSAGE', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_AI_MESSAGE] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [role] nvarchar(16) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [content] nvarchar(max) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [task_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [CONVERSATION_ID] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [context_json] nvarchar(max) COLLATE Chinese_PRC_CI_AS NOT NULL
    );
    ALTER TABLE dbo.[T_AI_MESSAGE] ADD CONSTRAINT [PK__T_AI_MES__3213E83FDA835F09] PRIMARY KEY ([id]);
    CREATE INDEX [IDX_AIMSG_CONV_TIME] ON dbo.[T_AI_MESSAGE] ([CONVERSATION_ID], [created_at]);
    CREATE INDEX [IDX_AIMSG_TASK] ON dbo.[T_AI_MESSAGE] ([task_id]);
    CREATE INDEX [T_AI_MESSAGE_CONVERSATION_ID_c1ff316a] ON dbo.[T_AI_MESSAGE] ([CONVERSATION_ID]);
    CREATE INDEX [T_AI_MESSAGE_task_id_3e61fde7] ON dbo.[T_AI_MESSAGE] ([task_id]);
END
GO
