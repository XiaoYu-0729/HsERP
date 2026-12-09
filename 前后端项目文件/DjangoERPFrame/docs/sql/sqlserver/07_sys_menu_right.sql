/* ===========================================================================
 * 菜单 × 权限组：哪些权限组能看到哪些菜单
 *
 * 表为空 = 不做限制（所有权限组可见）；
 * 有记录 = 只对这些权限组下发（管理员菜单、系统菜单用它收口）。
 * 注意：group_name 只能做逻辑外键 —— right_group 没有物理主键/唯一约束。
 * =========================================================================== */

CREATE TABLE sys_menu_right (
    menuid     int          NOT NULL,  -- 菜单
    group_name nvarchar(50) NOT NULL   -- 权限组编号（逻辑外键 → right_group.group_name）
);
GO

ALTER TABLE sys_menu_right ADD CONSTRAINT PK_sys_menu_right PRIMARY KEY CLUSTERED (menuid, group_name);
ALTER TABLE sys_menu_right ADD CONSTRAINT FK_smr_menu FOREIGN KEY (menuid)
    REFERENCES sys_menu (id) ON DELETE CASCADE;
GO

CREATE INDEX IX_smr_group ON sys_menu_right (group_name);
GO

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'菜单权限（菜单 × 权限组可见性）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_menu_right';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'菜单ID',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu_right',
    @level2type=N'COLUMN', @level2name=N'menuid';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'权限组编号（逻辑外键→right_group.group_name）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_menu_right',
    @level2type=N'COLUMN', @level2name=N'group_name';
GO
