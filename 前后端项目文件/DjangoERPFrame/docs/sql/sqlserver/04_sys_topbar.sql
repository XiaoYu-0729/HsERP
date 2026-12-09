/* ===========================================================================
 * 顶栏：一组横向导航（自定义顶栏 / 系统顶栏）
 * 本文件由本项目设计，命名沿用 DBA 表的 sys_ 前缀与小写风格。
 * =========================================================================== */

CREATE TABLE sys_topbar (
    id          int           IDENTITY(1,1) NOT NULL,  -- 内码（自增主键）
    topbarcode  nvarchar(50)  NOT NULL,                -- 顶栏编码（业务唯一键）
    topbarname  nvarchar(50)  NOT NULL,                -- 顶栏名称
    issystem    bit           NOT NULL DEFAULT(0),     -- 是否系统内置（内置只读）
    sortno      int           NOT NULL DEFAULT(0),     -- 排序号（同级从 1 连续）
    remark      nvarchar(200) NULL,                    -- 说明
    createdate  datetime      NOT NULL DEFAULT(GETDATE()),
    updatedate  datetime      NULL
);
GO

ALTER TABLE sys_topbar ADD CONSTRAINT PK_sys_topbar PRIMARY KEY CLUSTERED (id);
ALTER TABLE sys_topbar ADD CONSTRAINT UQ_sys_topbar_code UNIQUE (topbarcode);
GO

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'顶栏（一组横向导航）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_topbar';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'内码（自增主键）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar',
    @level2type=N'COLUMN', @level2name=N'id';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'顶栏编码（业务唯一键）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar',
    @level2type=N'COLUMN', @level2name=N'topbarcode';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'顶栏名称',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar',
    @level2type=N'COLUMN', @level2name=N'topbarname';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'是否系统内置（内置只读，禁止编辑）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar',
    @level2type=N'COLUMN', @level2name=N'issystem';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'排序号（同级从1连续）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar',
    @level2type=N'COLUMN', @level2name=N'sortno';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'说明',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar',
    @level2type=N'COLUMN', @level2name=N'remark';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'创建时间',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar',
    @level2type=N'COLUMN', @level2name=N'createdate';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'更新时间',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar',
    @level2type=N'COLUMN', @level2name=N'updatedate';
GO
