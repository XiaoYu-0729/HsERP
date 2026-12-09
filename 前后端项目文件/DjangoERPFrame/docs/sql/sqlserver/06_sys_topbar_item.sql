/* ===========================================================================
 * 顶栏导航项：最多三级（一级横向排列，二/三级为悬浮下拉）
 * 依赖：sys_topbar、sys_menu、自身（parentid）
 * =========================================================================== */

CREATE TABLE sys_topbar_item (
    id        int           IDENTITY(1,1) NOT NULL,  -- 内码（自增主键）
    topbarid  int           NOT NULL,                -- 所属顶栏
    parentid  int           NULL,                    -- 上级导航项（NULL=一级）
    itemlevel tinyint       NOT NULL DEFAULT(1),     -- 层级 1..3
    itemtitle nvarchar(50)  NOT NULL,                -- 按钮文字
    path      nvarchar(200) NULL,                    -- 跳转地址（纯分组可为空）
    icon      nvarchar(50)  NULL,                    -- 图标名
    sortno    int           NOT NULL DEFAULT(0),     -- 同级排序，从 1 连续
    menuid    int           NULL                     -- 关联菜单（可选，便于反查）
);
GO

ALTER TABLE sys_topbar_item ADD CONSTRAINT PK_sys_topbar_item PRIMARY KEY CLUSTERED (id);
ALTER TABLE sys_topbar_item ADD CONSTRAINT FK_sti_topbar FOREIGN KEY (topbarid)
    REFERENCES sys_topbar (id) ON DELETE CASCADE;
ALTER TABLE sys_topbar_item ADD CONSTRAINT FK_sti_menu FOREIGN KEY (menuid)
    REFERENCES sys_menu (id);
ALTER TABLE sys_topbar_item ADD CONSTRAINT FK_sti_parent FOREIGN KEY (parentid)
    REFERENCES sys_topbar_item (id);
ALTER TABLE sys_topbar_item ADD CONSTRAINT CK_sti_level CHECK (itemlevel BETWEEN 1 AND 3);
GO

CREATE INDEX IX_sti_topbar ON sys_topbar_item (topbarid, parentid, sortno);
GO

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'顶栏导航项（最多三级）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_topbar_item';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'内码（自增主键）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar_item',
    @level2type=N'COLUMN', @level2name=N'id';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'所属顶栏',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar_item',
    @level2type=N'COLUMN', @level2name=N'topbarid';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'上级导航项（NULL=一级）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar_item',
    @level2type=N'COLUMN', @level2name=N'parentid';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'层级（1-3）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar_item',
    @level2type=N'COLUMN', @level2name=N'itemlevel';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'按钮文字',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar_item',
    @level2type=N'COLUMN', @level2name=N'itemtitle';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'跳转地址（纯分组可为空）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar_item',
    @level2type=N'COLUMN', @level2name=N'path';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'图标名',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar_item',
    @level2type=N'COLUMN', @level2name=N'icon';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'排序号（同级从1连续）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar_item',
    @level2type=N'COLUMN', @level2name=N'sortno';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'关联菜单ID（可选）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_topbar_item',
    @level2type=N'COLUMN', @level2name=N'menuid';
GO
