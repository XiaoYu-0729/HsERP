CREATE TABLE sys_companyinfo (
    id          int            IDENTITY(1,1) NOT NULL,  -- 内码（自增主键）
    companyid   nvarchar(20)   NOT NULL,                -- 编号
    company     nvarchar(100)  NULL,                    -- 名称
    tele        nvarchar(20)   NULL,                    -- 电话
    fax         nvarchar(30)   NULL,                    -- 传真
    person      nvarchar(40)   NULL,                    -- 法人
    zipcode     nvarchar(10)   NULL,                    -- 邮编
    address     nvarchar(100)  NULL,                    -- 地址
    language    nvarchar(10)   NULL,                    -- 语言
    memo        nvarchar(200)  NULL,                    -- 备注
    diffluence  nvarchar(20)   NULL,                    -- 遗留字段（未启用）
    mail        nvarchar(30)   NULL,                    -- 电子邮箱
    internet    nvarchar(30)   NULL,                    -- 网址
    englishname nvarchar(100)  NULL,                    -- 英文名
    createtime  datetime       NULL,                    -- 创建时间
    FLogPath    nvarchar(255)  NULL,                    -- LOG图片地址
    FHeader     nvarchar(50)   NULL                     -- 是否主机构('1'/'0')
);

-- 表中文名
EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'使用企业信息',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo';

-- 字段中文名
EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'内码（自增主键）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'id';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'编号',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'companyid';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'名称',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'company';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'电话',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'tele';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'传真',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'fax';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'法人',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'person';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'邮编',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'zipcode';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'地址',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'address';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'语言',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'language';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'备注',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'memo';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'遗留字段（未启用）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'diffluence';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'电子邮箱',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'mail';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'网址',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'internet';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'英文名',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'englishname';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'创建时间',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'createtime';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'LOG图片地址（打印页眉Logo路径）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'FLogPath';

EXEC sp_addextendedproperty
    @name      = N'MS_Description',
    @value     = N'是否主机构（1=是 / 0=否，默认0）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_companyinfo',
    @level2type = N'COLUMN', @level2name = N'FHeader';