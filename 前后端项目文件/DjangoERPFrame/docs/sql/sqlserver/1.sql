-- =============================================================================
-- 1.sql —— 新增企业信息：HsERP-001（超级管理员默认企业 / 主机构）
--
-- 目标表：dbo.sys_companyinfo（结构见同目录 01_sys_companyinfo.sql，DBA 定义，勿改动）
-- 取值：编号 HsERP-001、名称与英文名 HsERP、是否主机构 '1'、法人 筱雨
--
-- 为什么带 IF NOT EXISTS：companyid 在表上没有唯一约束，直接 INSERT 重复执行会产生
-- 同一编号的多行（企业下拉重复、按编号归属的数据分叉）。加上判重后本脚本可反复执行。
--
-- 执行方式（任选其一）：
--   sqlcmd -S 127.0.0.1,1433 -U xiaoyu -P <密码> -d database -C -f 65001 -i docs\sql\sqlserver\1.sql
--   在 SSMS 中打开本文件直接执行（文件为 UTF-8 带 BOM，中文不会乱码）
--
-- 注意 -f 65001：sqlcmd 默认按系统 ANSI 代码页读取 -i 文件，中文 Windows 下会把
-- 「筱雨」等中文按 GBK 解码，导致 N'…' 里出现乱码甚至语法错误。显式指定 UTF-8 即可。
-- =============================================================================
IF NOT EXISTS (SELECT 1 FROM dbo.sys_companyinfo WHERE companyid = N'HsERP-001')
BEGIN
    INSERT INTO dbo.sys_companyinfo
        (companyid, company, tele, fax, person, zipcode, address, language, memo,
         diffluence, mail, internet, englishname, createtime, FLogPath, FHeader)
    VALUES
        (N'HsERP-001',  -- 编号
         N'HsERP',      -- 名称
         NULL,          -- 电话
         NULL,          -- 传真
         N'筱雨',       -- 法人
         NULL,          -- 邮编
         NULL,          -- 地址
         NULL,          -- 语言
         N'超级管理员默认企业',  -- 备注
         NULL,          -- 遗留字段（未启用）
         NULL,          -- 电子邮箱
         NULL,          -- 网址
         N'HsERP',      -- 英文名
         GETDATE(),     -- 创建时间
         NULL,          -- LOG 图片地址
         N'1');         -- 是否主机构：1=是
END;
GO
