-- =============================================================================
-- 部门表（DBA 提供的建表脚本，结构唯一来源）
--
-- 业务代码只做映射，不改表结构：
--   * Django 模型见 apps/departments/models.py（managed = False）
--   * 一致性核对见 scripts/check_department.py（逐列比对类型/长度/可空/默认值/约束）
--
-- 要点：
--   * 主键 id 是 int，**非自增**（取号生成），所以不能映射成 AutoField；
--   * Number / Name 的**企业内唯一**由联合唯一索引 iu_number / iu_name 保证，
--     索引列为 (ENTERPRISE_ID, Number) / (ENTERPRISE_ID, Name)；
--   * ENTERPRISE_ID 为空串表示「未归属任何企业」，对任何企业都不可见（fail-closed）；
--   * 表里没有外键约束：FKindid 只存分类 ID（分类表暂未纳入），不要凭空加 FK。
-- =============================================================================

CREATE TABLE department (
    id         int           NOT NULL,                -- 内码（主键，非自增，取号生成）
    Number     nvarchar(50)  NOT NULL,                -- 编号（唯一）
    Name       nvarchar(50)  NOT NULL,                -- 名称（部门名称，企业内唯一）
    ENTERPRISE_ID nvarchar(64) NOT NULL DEFAULT (''), -- 企业编号（空串=未归属；企业维度唯一键）
    FKindid    int           NULL DEFAULT (0),        -- 分类ID
    FBiller    bigint        NULL DEFAULT (0),        -- 制表人
    FBillDate  datetime      NULL DEFAULT (getdate()),-- 制表日期
    FCheck     bigint        NULL DEFAULT (0),        -- 审核人
    FCheckDate datetime      NULL,                    -- 审核日期
    Fvar1      nvarchar(255) NULL,                    -- 备用字符1
    Fvar2      nvarchar(255) NULL,                    -- 备用字符2
    Fvar3      nvarchar(255) NULL,                    -- 备用字符3
    Fvar4      nvarchar(255) NULL,                    -- 备用字符4
    Fvar5      nvarchar(255) NULL,                    -- 备用字符5
    Fvar6      nvarchar(255) NULL,                    -- 备用字符6
    Fvar7      nvarchar(255) NULL,                    -- 备用字符7
    Fvar8      nvarchar(255) NULL,                    -- 备用字符8
    Fvar9      nvarchar(255) NULL,                    -- 备用字符9
    Fvar10     nvarchar(255) NULL,                    -- 备用字符10
    Fvar11     nvarchar(255) NULL,                    -- 备用字符11
    Fvar12     nvarchar(255) NULL,                    -- 备用字符12
    Fvar13     nvarchar(255) NULL,                    -- 备用字符13
    Fvar14     nvarchar(255) NULL,                    -- 备用字符14
    Fvar15     nvarchar(255) NULL,                    -- 备用字符15
    Fvar16     nvarchar(255) NULL,                    -- 备用字符16
    Fvar17     nvarchar(255) NULL,                    -- 备用字符17
    Fvar18     nvarchar(255) NULL,                    -- 备用字符18
    Fvar19     nvarchar(255) NULL,                    -- 备用字符19
    Fvar20     nvarchar(255) NULL,                    -- 备用字符20
    Fnum1      numeric(19,6) NULL,                    -- 备用数值1
    Fnum2      numeric(19,6) NULL,                    -- 备用数值2
    Fnum3      numeric(19,6) NULL,                    -- 备用数值3
    Fnum4      numeric(19,6) NULL,                    -- 备用数值4
    Fnum5      numeric(19,6) NULL,                    -- 备用数值5
    FState     char(1)       NULL DEFAULT ('1'),      -- 状态（1=正常，d=禁用）
    CONSTRAINT PK_DEPARTMENT PRIMARY KEY (id)
);

CREATE UNIQUE INDEX iu_number ON department (ENTERPRISE_ID, Number);
CREATE UNIQUE INDEX iu_name ON department (ENTERPRISE_ID, Name);
GO

-- 表中文名
EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'部门',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department';
GO

-- 字段中文名（与建表脚本逐列对应）
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'内码（主键，非自增，取号生成）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'id';

EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'编号（唯一）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Number';

EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'名称（部门名称，唯一）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Name';

EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'分类ID（默认0）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'FKindid';

EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'制表人（默认0）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'FBiller';

EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'制表日期（默认getdate()）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'FBillDate';

EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'审核人（默认0）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'FCheck';

EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'审核日期',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'FCheckDate';

EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段1',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar1';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段2',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar2';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段3',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar3';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段4',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar4';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段5',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar5';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段6',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar6';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段7',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar7';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段8',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar8';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段9',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar9';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段10',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar10';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段11',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar11';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段12',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar12';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段13',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar13';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段14',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar14';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段15',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar15';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段16',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar16';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段17',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar17';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段18',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar18';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段19',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar19';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用字符字段20',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fvar20';

EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用数值字段1',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fnum1';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用数值字段2',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fnum2';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用数值字段3',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fnum3';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用数值字段4',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fnum4';
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'备用数值字段5',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'Fnum5';

EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'企业编号（空串=未归属，与编号/名称组成企业内唯一）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'ENTERPRISE_ID';

EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'状态（1=正常，d=禁用）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'department',
    @level2type = N'COLUMN', @level2name = N'FState';
GO
