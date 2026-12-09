-- 建表
CREATE TABLE right_group (
    group_name nvarchar(50) NOT NULL,   -- 权限组编号（逻辑主键）
    group_info nvarchar(50) NULL        -- 权限组名称
);

-- 表中文名
EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'权限组',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'right_group';

-- 字段中文名
EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'权限组编号（逻辑主键）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'right_group',
    @level2type = N'COLUMN', @level2name = N'group_name';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'权限组名称',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'right_group',
    @level2type = N'COLUMN', @level2name = N'group_info';