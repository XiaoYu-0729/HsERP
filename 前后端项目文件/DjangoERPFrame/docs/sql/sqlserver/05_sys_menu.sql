/* ===========================================================================
 * 侧边栏菜单：自关联，最多三级
 * 依赖：sys_topbar（topbarid 外键）
 * =========================================================================== */

CREATE TABLE sys_menu (
    id            int           IDENTITY(1,1) NOT NULL,  -- 内码（自增主键）
    parentid      int           NULL,                    -- 上级菜单（NULL=一级）
    menuname      nvarchar(50)  NOT NULL,                -- 菜单名称
    icon          nvarchar(50)  NULL,                    -- 图标名（Element Plus）
    path          nvarchar(200) NULL,                    -- 路由地址；分组节点可空
    component     nvarchar(50)  NULL,                    -- 前端视图标识（registry key）
    menutype      char(1)       NOT NULL DEFAULT('C'),   -- S=系统内置（只读）/ C=自定义
    menulevel     tinyint       NOT NULL DEFAULT(1),     -- 层级 1..3（应用层校验）
    sortno        int           NOT NULL DEFAULT(0),     -- 同级排序，从 1 连续
    topbarenabled bit           NOT NULL DEFAULT(0),     -- 是否在本菜单启用顶栏
    topbarid      int           NULL,                    -- 绑定顶栏（启用时才生效）
    isexternal    bit           NOT NULL DEFAULT(0),     -- 是否外部链接
    enabled       bit           NOT NULL DEFAULT(1),     -- 是否启用（停用不下发）
    remark        nvarchar(200) NULL,                    -- 备注
    createdate    datetime      NOT NULL DEFAULT(GETDATE()),
    updatedate    datetime      NULL
);
GO

ALTER TABLE sys_menu ADD CONSTRAINT PK_sys_menu PRIMARY KEY CLUSTERED (id);
ALTER TABLE sys_menu ADD CONSTRAINT FK_sys_menu_parent FOREIGN KEY (parentid) REFERENCES sys_menu (id);
ALTER TABLE sys_menu ADD CONSTRAINT FK_sys_menu_topbar FOREIGN KEY (topbarid) REFERENCES sys_topbar (id);
ALTER TABLE sys_menu ADD CONSTRAINT CK_sys_menu_type  CHECK (menutype IN ('S', 'C'));
ALTER TABLE sys_menu ADD CONSTRAINT CK_sys_menu_level CHECK (menulevel BETWEEN 1 AND 3);
GO

CREATE INDEX IX_sys_menu_parent ON sys_menu (parentid, sortno);
CREATE INDEX IX_sys_menu_topbar ON sys_menu (topbarid);
CREATE UNIQUE INDEX UX_sys_menu_path ON sys_menu (path) WHERE path IS NOT NULL AND path <> '';
GO

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'侧边栏菜单（最多三级，自关联）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_menu';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'内码（自增主键）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'id';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'上级菜单（NULL=一级）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'parentid';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'菜单名称',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'menuname';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'图标名（Element Plus 图标）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'icon';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'路由地址（分组节点可为空）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'path';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'前端视图标识（views/registry 的 key）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'component';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'菜单类型（S=系统侧边栏只读，C=自定义侧边栏）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'menutype';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'层级（1-3）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'menulevel';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'同级排序号（从1连续）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'sortno';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'是否在本菜单启用顶栏',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'topbarenabled';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'绑定顶栏ID（topbarenabled=1 时生效）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'topbarid';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'是否外部链接（新窗口打开）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'isexternal';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'是否启用（停用则不下发）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'enabled';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'备注',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'remark';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'创建时间',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'createdate';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'更新时间',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu',
    @level2type=N'COLUMN', @level2name=N'updatedate';
GO
