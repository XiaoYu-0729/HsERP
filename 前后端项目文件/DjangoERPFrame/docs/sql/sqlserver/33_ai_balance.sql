-- T_AI_BALANCE（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_AI_BALANCE', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_AI_BALANCE] (
        [id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [created_at] datetimeoffset(7) NOT NULL,
        [updated_at] datetimeoffset(7) NOT NULL,
        [user_id] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [enterprise_id] nvarchar(64) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [amount] numeric(12,2) NOT NULL,
        [last_recharge_at] datetimeoffset(7) NULL,
        [total_recharged] numeric(12,2) NOT NULL,
        [total_spent] numeric(12,2) NOT NULL
    );
    ALTER TABLE dbo.[T_AI_BALANCE] ADD CONSTRAINT [PK__T_AI_BAL__3213E83F72F50C83] PRIMARY KEY ([id]);
    CREATE INDEX [T_AI_BALANCE_enterprise_id_0f3b1741] ON dbo.[T_AI_BALANCE] ([enterprise_id]);
    CREATE UNIQUE INDEX [UQ__T_AI_BAL__B9BE370EBDF08C33] ON dbo.[T_AI_BALANCE] ([user_id]);
END
GO
