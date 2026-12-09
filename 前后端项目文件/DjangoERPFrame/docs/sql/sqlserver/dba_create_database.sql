/* ===========================================================================
 * SQL Server 库与登录账号初始化（需 sysadmin 执行一次）
 *
 * 本机现状（2026-10）：实例上已有 database 库，登录 xiaoyu 是该库的 db_owner，
 * 所以这一步其实不用跑；换机器 / 重新部署时照这个脚本建即可。
 *
 * 用法（用 sa 或其它 sysadmin 账号）：
 *   sqlcmd -S 127.0.0.1,1433 -U sa -P <密码> -i docs\sql\sqlserver\dba_create_database.sql
 * =========================================================================== */

-- 1) 建库（已存在则跳过）
IF DB_ID(N'database') IS NULL
BEGIN
    CREATE DATABASE [database];
END
GO

-- 2) 建登录（SQL Server 身份验证）
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = N'xiaoyu')
BEGIN
    CREATE LOGIN [xiaoyu] WITH PASSWORD = N'XiaoYu0729', CHECK_POLICY = OFF;
END
GO

-- 3) 建库内用户并给到 db_owner
--    db_owner 足够跑 Django 迁移（建表/索引/约束）与 init_sqlserver
USE [database];
GO

IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = N'xiaoyu')
BEGIN
    CREATE USER [xiaoyu] FOR LOGIN [xiaoyu];
END
GO

ALTER ROLE [db_owner] ADD MEMBER [xiaoyu];
GO
