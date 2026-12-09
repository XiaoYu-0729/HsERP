-- T_USER_REF（由 scripts/gen_table_ddl.py 生成，改表时先改这里再执行）

IF OBJECT_ID(N'dbo.T_USER_REF', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.[T_USER_REF] (
        [REF_ID] bigint NOT NULL,
        [USER_ID] nvarchar(32) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [USERNAME] nvarchar(150) COLLATE Chinese_PRC_CI_AS NOT NULL,
        [CREATED_AT] datetimeoffset(7) NOT NULL
    );
    ALTER TABLE dbo.[T_USER_REF] ADD CONSTRAINT [PK__T_USER_R__C30DEE1CCF59EA05] PRIMARY KEY ([REF_ID]);
    CREATE UNIQUE INDEX [UQ__T_USER_R__F3BEEBFEBE65C066] ON dbo.[T_USER_REF] ([USER_ID]);
END
GO
