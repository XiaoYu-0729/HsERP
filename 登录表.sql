-- 建表
CREATE TABLE sys_operator (
    id              int          IDENTITY(1,1) NOT NULL,  -- 内码（自增，逻辑主键）
    employeeid      int          NOT NULL,                -- 职员ID（关联employee.id，0=system）
    usersn          nvarchar(18) NOT NULL,                -- 操作工号（登录账号）
    password        nvarchar(30) NULL,                    -- 密码（明文存储）
    operategroup    nvarchar(30) NULL,                    -- 权限组（登录使用的操作组）
    group_name      nvarchar(30) NULL,                    -- 权限组（遗留，已被operategroup替代）
    operateproperty char(1)      NULL,                    -- 遗留字段（未启用）
    status          char(1)      NULL,                    -- 遗留字段（未启用）
    memo            nvarchar(100) NULL,                   -- 备注
    online          nvarchar(50) NULL,                    -- 在线标志（登录时置'1'）
    ver             nvarchar(50) NULL,                    -- 遗留字段（未启用）
    lang            nvarchar(50) NULL                     -- 界面语言（jt简体/ft繁体/Eng英文）
);

-- 表中文名
EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'操作员（系统登录账号）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator';

-- 字段中文名
EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'内码（自增，逻辑主键）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'id';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'职员ID（关联employee.id，0=内置system账号）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'employeeid';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'操作工号（登录账号，如system、1310011）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'usersn';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'密码（明文存储）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'password';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'权限组（登录时实际使用的操作组）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'operategroup';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'权限组（遗留字段，已被operategroup替代）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'group_name';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'遗留字段（未启用）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'operateproperty';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'遗留字段（未启用）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'status';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备注',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'memo';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'在线标志（登录时置1）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'online';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'遗留字段（未启用）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'ver';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'界面语言（jt=简体，ft=繁体，Eng=英文）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator',
    @level2type = N'COLUMN', @level2name = N'lang';