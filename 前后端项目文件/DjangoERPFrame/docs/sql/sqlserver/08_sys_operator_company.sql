/* ===========================================================================
 * 操作员 × 企业 绑定表
 *
 * 为什么必须单独建：sys_operator 由 DBA 定义，12 个列里**没有任何企业归属字段**，
 * 而现有业务（企业信息管理、按企业隔离数据）必须有「这个账号属于哪家企业」。
 * 又不能往 sys_operator 加列，只能外挂一张绑定表。
 *
 * 约束：一个操作员当前只绑定一家企业（PK 在 operatorid 上）。
 * 将来要支持多企业，把 PK 改成 (operatorid, companyid) 即可，不影响现有 SQL。
 * =========================================================================== */

CREATE TABLE sys_operator_company (
    operatorid int          NOT NULL,                -- 操作员（逻辑外键→sys_operator.id）
    companyid  nvarchar(20) NOT NULL,                -- 企业编号（逻辑外键→sys_companyinfo.companyid）
    binddate   datetime     NOT NULL DEFAULT(GETDATE())  -- 绑定时间
);
GO

ALTER TABLE sys_operator_company
    ADD CONSTRAINT PK_sys_operator_company PRIMARY KEY CLUSTERED (operatorid);
GO

-- 按企业反查有哪些账号（企业删除前的引用检查）
CREATE INDEX IX_soc_company ON sys_operator_company (companyid);
GO

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'操作员与企业绑定关系',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'sys_operator_company';

EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'操作员ID（逻辑外键→sys_operator.id）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_operator_company',
    @level2type=N'COLUMN', @level2name=N'operatorid';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'企业编号（逻辑外键→sys_companyinfo.companyid）',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_operator_company',
    @level2type=N'COLUMN', @level2name=N'companyid';
EXEC sp_addextendedproperty @name=N'MS_Description', @value=N'绑定时间',
    @level0type=N'SCHEMA', @level0name=N'dbo', @level1type=N'TABLE', @level1name=N'sys_operator_company',
    @level2type=N'COLUMN', @level2name=N'binddate';
GO
