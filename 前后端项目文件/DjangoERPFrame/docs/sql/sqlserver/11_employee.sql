-- =============================================================================
-- 职员档案表（DBA 提供的建表脚本，结构唯一来源；下方 DDL 与原始文件逐字一致）
--
-- 业务代码只做映射，不改表结构：
--   * Django 模型见 apps/employees/models.py（managed = False）
--   * 主键 id 是 bigint，**非自增**（取号生成）→ services._next_id() 用
--     MAX(id)+1 WITH (TABLOCKX)，不能映射成 AutoField
--   * number 的**企业内唯一**由联合唯一索引 iu_number (ENTERPRISE_ID, number) 保证；
--   * ENTERPRISE_ID 为空串表示「未归属」，仅超管可见、且不能绑定账号；
--   * depaid / jobid 只存内码，表里没有外键约束，不要凭空加 FK
--   * fre / pact 是遗留字段（未启用），模型保留但界面不展示、也不写入
-- =============================================================================

-- 建表
CREATE TABLE employee (
    id            bigint         NOT NULL,               -- 内码（主键，非自增，取号生成）
    number        nvarchar(100)  NOT NULL,               -- 编号（电脑编号，唯一）
    name          nvarchar(255)  NOT NULL,               -- 名称（姓名）
    sex           nvarchar(100)  NULL,                   -- 性别
    schoolage     nvarchar(100)  NULL,                   -- 学历
    IDcard        nvarchar(100)  NULL,                   -- 身份证号码
    birthDate     datetime       NULL,                   -- 出生日期
    IDcarddate    datetime       NULL,                   -- 身份证有效期
    province      nvarchar(100)  NULL,                   -- 省份
    city          nvarchar(100)  NULL,                   -- 城市（市县）
    address       nvarchar(100)  NULL,                   -- 地址
    jobdate       datetime       NULL,                   -- 入职日期
    depaid        int            NOT NULL,               -- 部门ID
    depanumber    nvarchar(100)  NULL,                   -- 人员部门编号
    jobid         int            NOT NULL,               -- 职位ID
    bednumber     nvarchar(100)  NULL,                   -- 床位编号（宿舍床位）
    healthdate    datetime       NULL,                   -- 健康证有效期
    remark        nvarchar(255)  NULL,                   -- 备注
    reason        nvarchar(100)  NULL,                   -- 离职原因
    dimissiontime datetime       NULL,                   -- 离职日期
    fre           int            NULL,                   -- 遗留字段（未启用）
    nation        nvarchar(100)  NULL,                   -- 民族
    fun           nvarchar(100)  NULL,                   -- 职级（界面复用为"邮件地址"）
    pact          int            NULL,                   -- 遗留字段（未启用）
    createdate    datetime       NULL,                   -- 创建日期
    type          char(1)        NULL,                   -- 人员类型(1=生产人员 2=非生产人员)
    fkindid       bigint         NULL DEFAULT (0),       -- 类别
    FBiller       bigint         NULL DEFAULT (0),       -- 制表人
    FBillDate     datetime       NULL DEFAULT (getdate()),-- 制表日期
    FCheck        bigint         NULL DEFAULT (0),       -- 审核人
    FCheckDate    datetime       NULL,                   -- 审核日期
    Fnum1         numeric(19,6)  NULL,                   -- 备用数值1
    Fnum2         numeric(19,6)  NULL,                   -- 备用数值2
    Fnum3         numeric(19,6)  NULL,                   -- 备用数值3
    Fnum4         numeric(19,6)  NULL,                   -- 备用数值4
    Fnum5         numeric(19,6)  NULL,                   -- 备用数值5
    Fvar1         nvarchar(255)  NULL,                   -- 备用字符1
    Fvar2         nvarchar(255)  NULL,                   -- 备用字符2
    Fvar3         nvarchar(255)  NULL,                   -- 备用字符3
    Fvar4         nvarchar(255)  NULL,                   -- 备用字符4
    Fvar5         nvarchar(255)  NULL,                   -- 备用字符5
    Fvar6         nvarchar(255)  NULL,                   -- 备用字符6
    Fvar7         nvarchar(255)  NULL,                   -- 备用字符7
    Fvar8         nvarchar(255)  NULL,                   -- 备用字符8
    Fvar9         nvarchar(255)  NULL,                   -- 备用字符9
    Fvar10        nvarchar(255)  NULL,                   -- 备用字符10
    state         char(1)        NULL DEFAULT ('1'),     -- 状态（默认'1'有效）
    -- 企业编号：后加列（ALTER TABLE 追加在末尾），空串=未归属；与 number 组成企业内唯一
    ENTERPRISE_ID nvarchar(64)   NOT NULL DEFAULT (''),
    CONSTRAINT PK_EMPLOYEE PRIMARY KEY (id)
);

CREATE UNIQUE INDEX iu_number ON employee (ENTERPRISE_ID, number);

-- 表中文名
EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'职员档案表',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee';

-- 字段中文名
EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'内码（主键，非自增，取号生成）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'id';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'编号（电脑编号，唯一索引 iu_number）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'number';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'名称（姓名）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'name';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'性别',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'sex';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'学历',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'schoolage';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'身份证号码',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'IDcard';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'出生日期',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'birthDate';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'身份证有效期',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'IDcarddate';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'省份',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'province';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'城市（市县）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'city';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'地址',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'address';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'入职日期',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'jobdate';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'部门ID',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'depaid';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'人员部门编号',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'depanumber';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'职位ID',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'jobid';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'床位编号（宿舍床位）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'bednumber';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'健康证有效期',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'healthdate';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备注',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'remark';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'离职原因',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'reason';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'离职日期',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'dimissiontime';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'遗留字段（未启用）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'fre';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'民族',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'nation';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'职级（界面复用为"邮件地址"）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'fun';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'遗留字段（字面义"合同"，未启用）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'pact';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'创建日期',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'createdate';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'人员类型（1=生产人员，2=非生产人员）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'type';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'类别（默认0）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'fkindid';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'制表人（默认0）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'FBiller';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'制表日期（默认getdate()）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'FBillDate';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'审核人（默认0）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'FCheck';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'审核日期',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'FCheckDate';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用数值字段1',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fnum1';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用数值字段2',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fnum2';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用数值字段3',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fnum3';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用数值字段4',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fnum4';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用数值字段5',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fnum5';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用字符字段1',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fvar1';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用字符字段2',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fvar2';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用字符字段3',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fvar3';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用字符字段4',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fvar4';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用字符字段5',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fvar5';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用字符字段6',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fvar6';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用字符字段7',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fvar7';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用字符字段8',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fvar8';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用字符字段9',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fvar9';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'备用字符字段10',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'Fvar10';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'企业编号（空串=未归属，与编号组成企业内唯一）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'ENTERPRISE_ID';

EXEC sp_addextendedproperty
    @name = N'MS_Description', @value = N'状态（默认1=有效/在职）',
    @level0type = N'SCHEMA', @level0name = N'dbo',
    @level1type = N'TABLE',  @level1name = N'employee',
    @level2type = N'COLUMN', @level2name = N'state';