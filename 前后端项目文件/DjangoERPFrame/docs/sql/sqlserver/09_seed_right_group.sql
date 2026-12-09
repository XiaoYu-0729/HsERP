/* ===========================================================================
 * 权限组初始化（幂等：可重复执行）
 *
 * 三个组与现有前端的三档角色一一对应：
 *   SYSADMIN → 超级管理员（superuser）
 *   ADMIN    → 管理员（admin）
 *   USER     → 普通用户（user）
 *
 * group_name 是编号（sys_operator.operategroup 存它），group_info 是显示名。
 * =========================================================================== */

MERGE right_group AS target
USING (VALUES
    (N'SYSADMIN', N'超级管理员'),
    (N'ADMIN',    N'管理员'),
    (N'USER',     N'普通用户')
) AS source (group_name, group_info)
ON target.group_name = source.group_name
WHEN MATCHED AND (target.group_info IS NULL OR target.group_info <> source.group_info)
    THEN UPDATE SET group_info = source.group_info
WHEN NOT MATCHED BY TARGET
    THEN INSERT (group_name, group_info) VALUES (source.group_name, source.group_info);
GO

SELECT group_name, group_info FROM right_group ORDER BY group_name;
GO
