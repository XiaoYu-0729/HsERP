/** 接口与业务模型类型定义（字段与后端驼峰输出一一对应）。 */

/** 操作权限位：add=增、delete=删、edit=改（与后端 ACTION_* 常量一致） */
/** 批量审核弹窗里的一行候选（部门 / 员工共用） */
export interface BatchCandidate {
  id: number
  number: string
  name: string
  /** 附加展示列（员工页放部门名） */
  extra?: string
}

/** 操作权限位：增 / 删 / 改 / 审核 / 反审核（审核类只影响部门、员工的审核流转） */
export type RoleAction = 'add' | 'delete' | 'edit' | 'audit' | 'unaudit'

export interface ApiResult<T = any> {
  code: number
  msg: string
  data?: T
}

/** 用户绑定的员工（只带账号 / 昵称来源需要的字段） */
export interface EmployeeBinding {
  id: number
  /** 员工号：绑定时直接作为账号 */
  number: string
  /** 员工姓名：绑定时直接作为昵称 */
  name: string
  depaId: number
  depaName: string
  /** 在职状态：'1' 在职 / '0' 离职（员工表 state 列原值） */
  state?: string
  /** 是否已审核通过（FCheck / FCheckDate 有值） */
  audited?: boolean
  /** 是否允许绑定账号：**审核通过 + 在职**，两者缺一不可 */
  bindable?: boolean
  /** 不可绑定的原因（bindable=false 时由后端给出） */
  bindBlockReason?: string
}

/** 员工检索结果（用户管理 →「员工绑定」实时搜索用） */
export interface EmployeeLookupItem extends EmployeeBinding {
  /** 该员工是否已被某个账号绑定 */
  bound: boolean
  boundUserId: string
  boundUserName: string
}

export interface UserInfo {
  id: string
  username: string
  nickname: string
  displayName: string
  enterpriseId: string
  /** 企业名称（后端按编号回查后下发）：侧边栏顶部展示，超管切企业后随之变化 */
  enterpriseName?: string
  phone: string
  email: string
  /** 权限（历史字段名 role）：决定能不能进系统管理 */
  role: 'superuser' | 'admin' | 'user'
  roleLabel: string
  /** 权限的显式别名，新代码优先读这两个 */
  permission?: 'superuser' | 'admin' | 'user'
  permissionLabel?: string
  /** 角色（自定义岗位，可空）：不参与鉴权 */
  roleId?: string
  roleName?: string
  canManage: boolean
  isActive: boolean
  /** 状态：active=正常，disabled=禁用（不能登录、已有令牌失效） */
  workStatus?: 'active' | 'disabled'
  workStatusLabel?: string
  /** 当前登录人能否编辑这一行（后端按企业隔离算好） */
  editable?: boolean
  /** 当前账号所绑角色的权限位（增/删/改）：普通用户的管理页按钮据此启用/禁用 */
  rolePermissions?: RoleAction[]
  /**
   * 「页面路径 → 动作集合」的覆盖表（角色里按菜单项细分过才有）。
   * 没有命中的页面回落到 `rolePermissions`（= 角色全局默认）。
   */
  permissionMap?: Record<string, RoleAction[]>
  lastLogin: string
  /** 登录次数：只在账号密码登录成功时 +1（建号为 0） */
  loginCount?: number
  /** 首次登录必须先改密（建号 / 重置后为 true，改密成功后清零） */
  mustChangePassword?: boolean
  dateJoined: string
  /** 绑定的员工内码，0 = 未绑定 */
  employeeId?: number
  employeeBound?: boolean
  /** 绑定的员工信息（列表 / 编辑接口批量补齐，null = 未绑定） */
  employee?: EmployeeBinding | null
}

/**
 * 部门（`dbo.department`，34 列）。
 *
 * 字段与表列一一对应（后端 `apps/departments/models.py` 用 db_column 映射），
 * 前端按驼峰读写；`var1..var20` / `num1..num5` 是原表的备用列（Fvar* / Fnum*）。
 */
export type Department = {
  /** 内码：int、非自增（后端取号生成） */
  id: number
  number: string
  name: string
  kindId: number
  /** 创建人的「数字内码」（对应列 FBiller，bigint） */
  biller: number
  billDate: string
  /** 审核人的「数字内码」（对应列 FCheck，bigint） */
  checker: number
  checkDate: string
  /** 创建人账号（后端按数字内码反查；新增时界面录入的就是账号） */
  creator?: string
  /** 创建人姓名（昵称优先，没填昵称退化成账号）——列表与只读框展示用 */
  creatorName?: string
  /** 审核人账号（同上，对应列 FCheck） */
  auditor?: string
  /** 审核人姓名（昵称优先） */
  auditorName?: string
  /** 是否已审核（审核人或审核时间有值）；列表「审核」按钮按它显示/隐藏 */
  audited?: boolean
  /** 状态：1=正常，d=禁用（原表 char(1)） */
  state: string
  stateLabel: string
} & Record<`var${number}` | `num${number}`, string>

/**
 * 员工档案（`dbo.employee`，47 列）。
 *
 * 字段与表列一一对应（后端 `apps/employees/models.py` 用 db_column 映射），
 * 前端按驼峰读写。注意两个「名不副实」的列：
 * * `fun` → `email`：原列注释写明「界面复用为邮件地址」；
 * * `fre` / `pact` 是遗留字段（未启用），只读回显，界面不编辑。
 */
export type Employee = {
  /** 内码：bigint、非自增（后端取号生成） */
  id: number
  number: string
  name: string
  sex: string
  schoolage: string
  idCard: string
  birthDate: string
  idCardDate: string
  province: string
  city: string
  address: string
  jobDate: string
  /** 部门内码（对应列 depaid，int NOT NULL，0 表示未分配） */
  depaId: number
  /** 部门名称：后端按 depaid 反查 dbo.department 得到，只读 */
  depaName?: string
  depaNumber: string
  /** 职位内码（对应列 jobid，int NOT NULL，0 表示未指定） */
  jobId: number
  bedNumber: string
  healthDate: string
  remark: string
  reason: string
  dimissionTime: string
  nation: string
  /** 邮件地址：原列名 fun */
  email: string
  createDate: string
  /** 人员类型：1=生产人员，2=非生产人员 */
  type: string
  typeLabel: string
  kindId: number
  biller: number
  billDate: string
  checker: number
  checkDate: string
  /** 审核人账号 / 姓名：后端按数字内码反查 T_USER_REF 后补进载荷 */
  auditor?: string
  auditorName?: string
  /** 创建人账号 / 姓名：同上（与 auditor 一起由后端批量反查后补进） */
  creator?: string
  creatorName?: string
  /** 是否已审核（审核人或审核时间有值）；列表「审核」按钮按它显示/隐藏 */
  audited?: boolean
  /** 状态：1=在职，0=离职 */
  state: string
  stateLabel: string
  fre?: number
  pact?: number
} & Record<`var${number}` | `num${number}`, string>

/**
 * 角色 / 权限项（同一张表，用 kind 区分）。
 * kind='permission' 是内置权限项（超级管理员/管理员/普通用户，不可增删），
 * kind='role' 是角色管理里自定义的角色。
 */
export interface Role {
  id: string
  name: string
  code: string
  kind: 'permission' | 'role'
  kindLabel: string
  sort: number
  description: string
  builtin: boolean
  createdAt: string
  userCount?: number
  /** 可见范围：all=不限制（默认），custom=只看绑定的菜单项（仅对普通用户生效） */
  menuScope?: 'all' | 'custom'
  /** 该角色「可见菜单项」绑定的菜单 id（menuScope='custom' 时才生效） */
  menuIds?: string[]
  /** 顶栏项可见范围：[{topbarId, path}]（只在模块启用顶栏时存在） */
  topbarItems?: RoleTopbarScopeItem[]
  /** 操作权限位：增 / 删 / 改（只对普通用户生效，管理员恒全权；= 各菜单项权限的并集） */
  actions?: RoleAction[]
  /** 按菜单项细分的操作权限：[{scopeType, scopeKey, actions}] */
  actionScopes?: RoleActionScopeItem[]
  /** 操作权限的中文标签（如「增、删、改」），列表直接展示 */
  actionsLabel?: string
  menuCount?: number
}

/**
 * 按菜单项细分的操作权限记录。
 *
 * - `scopeType='menu'`：`scopeKey` 是侧边栏菜单 id；
 * - `scopeType='page'`：`scopeKey` 是顶栏菜单项的页面路径（去查询串）。
 * - `actions` 为空数组 = 该菜单项**显式禁止**任何写操作（与「没有记录」区分）。
 */
export interface RoleActionScopeItem {
  scopeType: 'menu' | 'page'
  scopeKey: string
  actions: RoleAction[]
}

/**
 * 「可见菜单项」候选：可跳转的叶子菜单（有 path、无子项），
 * 分组节点不参与——分组是靠祖先补全算出来的。
 */
export interface RoleMenuOption {
  id: string
  name: string
  path: string
  menuType: 'system' | 'custom'
  scopeLabel: string
  /** 所属分组名（最近的分组祖先，没有分组时是一级菜单自己的名字），弹窗按它分块 */
  groupName?: string
  external: boolean
  /** `true` 表示对所有用户固定可见（首页 / 个人中心）：界面置灰勾选、不可取消 */
  alwaysVisible: boolean
  /** `true` 表示不参与「配置操作权限」（首页 / 个人中心）：不生成权限项、不校验 */
  actionExempt?: boolean
  /** 直接父级菜单 id（一级菜单为空） */
  parentId?: string
  /** 菜单层级，1 起 */
  level?: number
  /** 从根到父级的 id 链（一级 → 直接父级），用于把叶子挂回真实分组 */
  ancestorIds?: string[]
  /** 与 ancestorIds 对齐的名称链 */
  ancestorNames?: string[]
  /** 该模块启用的顶栏组（未启用时为空） */
  topbarId?: string
  /** 顶栏组名称（界面分组标题用） */
  topbarName?: string
  /** 顶栏组内**可配置**的导航项（做「顶栏项可见范围」多选；路径含查询串） */
  topbarItems?: RoleTopbarOptionItem[]
  /** 顶栏组内恒定可见、**不参与配置**的项（如「个人文件」）：只做说明，不出勾选框 */
  topbarExemptItems?: RoleTopbarOptionItem[]
  /**
   * 模块的默认顶栏项（完整路径）。
   * 不在 `topbarItems` 里 = 它是恒定项（个人文件），界面不需要锁定任何一项。
   */
  topbarDefaultPath?: string
}

/** 角色可见范围里的一条顶栏项记录（存 path，导航项重建后仍稳定） */
export interface RoleTopbarScopeItem {
  topbarId: string
  path: string
}

/** 顶栏项候选（某个模块绑定的组内可跳转项） */
export interface RoleTopbarOptionItem {
  /** 完整路径（含查询串）：同一页面的多个入口靠它区分 */
  path: string
  title: string
  /** 模块默认项（落地页）：默认勾选、置灰不可取消 */
  locked?: boolean
  /** 恒定可见项（文件管理 → 个人文件）：锁定可见，但不作为权限记录保存 */
  exempt?: boolean
}

/**
 * 通道标识：侧边栏与顶栏成对出现的「一套」。
 * system = 系统侧边栏 + 系统顶栏，custom = 自定义侧边栏 + 自定义顶栏，
 * 两套互相独立，菜单只能绑定同一通道的顶栏。
 */
export type MenuScope = 'system' | 'custom'

export interface MenuNode {
  id: string
  name: string
  icon: string
  path: string
  component: string
  menuType: MenuScope
  /** 通道标识（与 menuType 同值），决定去哪一组顶栏里取 */
  scope: MenuScope
  typeLabel: string
  parentId: string
  level: number
  sort: number
  /** 渲染序号：系统菜单 `system-1..N`、自定义 `custom-1..N`，两组互不重复 */
  orderKey: string
  /** 自身是否配置了顶栏 */
  topbarEnabled: boolean
  /** 实际生效的顶栏组（未启用/未绑定为空，前端据此决定是否渲染顶栏） */
  topbarId: string
  /** 所属顶栏组的落地页（第一个可跳转项）；未启用顶栏为空 */
  topbarHomePath?: string
  /** 绑定关系本身：关闭「启用顶栏组」后仍有值，用于管理端回显 */
  boundTopbarId?: string
  /** 所属企业编号：自定义菜单必填，系统菜单为空（全局） */
  enterpriseId?: string
  external: boolean
  visible: boolean
  enabled: boolean
  description: string
  readonly: boolean
  createdAt: string
  updatedAt: string
  defaultPath: string
  children: MenuNode[]
}

export interface TopbarItem {
  id?: string
  topbarId?: string
  /** 系统内置导航项：标题/路径只读、不可删除，但可以在其下加自定义子项 */
  isSystem?: boolean
  /**
   * 该项的归属企业（空串 = 系统内置 / 全局项）。
   *
   * 系统顶栏组是全局的，但组内可以寄居各企业自定义的项；后端组装时已按
   * `isSystem || enterpriseId === 当前企业` 裁剪过，前端只在「未登录头信息」等
   * 异常场景下用它做兜底过滤，不要用它替代后端裁剪。
   */
  enterpriseId?: string
  /** 上级导航项；一级为空 */
  parentId?: string
  /** 层级 1~3 */
  level?: number
  title: string
  /** 纯分组节点（有子项）可以为空 */
  path: string
  /** 视图标识：该项指向页面的渲染视图；空 = 继承目标菜单的 component */
  component?: string
  icon?: string
  sort?: number
  children?: TopbarItem[]
}

export interface Topbar {
  id: string
  name: string
  code: string
  description?: string
  isSystem?: boolean
  /** 通道标识：system / custom（后端由 is_system 推导） */
  scope?: MenuScope
  sort?: number
  /** 所属企业编号：自定义顶栏组必填，系统顶栏组为空（全局） */
  enterpriseId?: string
  /** 关联的侧边栏菜单项（1:n：一组可被多个菜单项关联） */
  menuIds?: string[]
  menuNames?: string[]
  menuCount?: number
  itemCount?: number
  items: TopbarItem[]
}

/** 一条「侧边栏 ↔ 顶栏」通道：后端按 scope 分桶下发，前端按桶取顶栏 */
export interface MenuChannel {
  key: MenuScope
  label: string
  menuType: MenuScope
  menuLabel: string
  topbarLabel: string
  topbarCount: number
  topbars: Record<string, Topbar>
}

export interface Bootstrap {
  user: UserInfo
  /** 两套菜单合并后的侧边栏（保持用户看到的排序），每个节点带 scope */
  menus: MenuNode[]
  /** 顶栏按通道分桶：channels[节点.scope].topbars[节点.topbarId] */
  channels: Record<MenuScope, MenuChannel>
  /** 兼容字段：两条通道合并后的扁平视图（新代码请用 channels） */
  topbars?: Record<string, Topbar>
  /** 首页默认落地路径；空串表示「一个可跳转菜单都没有」（普通用户角色被配空时） */
  defaultPath: string
  /**
   * 角色-菜单绑定的生效情况：
   * restricted=false 表示不受约束（管理员 / 超管 / 未配置角色 / 角色未选菜单）。
   */
  roleScope?: {
    restricted: boolean
    roleId: string
    roleName: string
    menuCount: number
    /** 被角色过滤掉但确实存在的页面路径，路由守卫用它拦「直接输 URL」 */
    blockedPaths: string[]
  }
  permissions: {
    canManageMenu: boolean
    canManageTopbar: boolean
    canManageUser: boolean
  }
}

export interface LoginResult {
  accessToken: string
  accessExpiresIn: number
  sessionExpiresAt: number
  remember: boolean
  user: UserInfo
}

export interface Enterprise {
  id: string
  code: string
  name: string
  englishName: string
  phone: string
  fax: string
  postcode: string
  email: string
  website: string
  legalPerson: string
  address: string
  remark: string
  isMain: boolean
  logoUrl: string
  createdAt: string
  updatedAt: string
}

export interface TabItem {
  path: string
  title: string
  icon?: string
  closable: boolean
}

/**
 * 菜单使用频率的一条记录（接口 `GET /api/system/menu-usage/`）。
 *
 * 后端按「当前用户 + 当前企业 + 近 N 天」聚合操作日志得到，只给路径与次数；
 * 菜单标题 / 图标由前端按自己的菜单树解析，这样角色可见范围一变，
 * 首页不会出现用户其实进不去的入口。
 */
export interface MenuUsageItem {
  /** 页面路径（纯路径；查询串不参与页面身份） */
  path: string
  /** 近 N 天在该页面发生的操作次数 */
  count: number
  /** 最近一次使用时间 `YYYY-MM-DD HH:mm:ss`（本地时区），空串表示无 */
  lastAt: string
}

/**
 * 登录日志（宿：`T_SYS_LOGIN_LOG`，接口 `GET /api/system/logs/login/`）。
 *
 * 一次登录会话一行：`loginAt` 必有，`logoutAt` 在用户主动退出 / 改密强制下线时回填；
 * `status` 是后端算出来的（在线 / 离线 / 会话过期），前端只做展示，不自行推断。
 */
export interface LoginLogItem {
  id: string
  userId: string
  username: string
  nickname: string
  /**
   * 角色类型快照（superuser / admin / user）：合并列表里每行靠它区分角色，
   * 该列上线前的历史行可能为空串，此时用 `roleLabel` 兜底展示「历史记录」。
   */
  role: string
  roleLabel: string
  sessionId: string
  /** `YYYY-MM-DD HH:mm:ss`（本地时区，后端已格式化） */
  loginAt: string
  /** 会话有效期截止（登录时选的 1 天 / 7 天），到点必须重新登录 */
  expiresAt: string
  /** 空串表示还没退出 */
  logoutAt: string
  logoutType: '' | 'manual' | 'forced' | 'expired' | 'deleted' | 'switch'
  logoutTypeLabel: string
  /** 在线时长（秒）：在线中按「当前时间 - 登录时间」算 */
  durationSeconds: number
  loginIp: string
  userAgent: string
  // idle = 空闲离线（未退出，凭证未到期，仍可免登录回来）
  status: 'online' | 'idle' | 'logged_out' | 'expired'
  statusLabel: string
}

/** 登录日志页的筛选下拉数据源与概览（「用户」下拉已移除，故无 users） */
export interface LoginLogExtras {
  statuses: { value: string; label: string }[]
  /** 角色筛选选项（超级管理员 / 管理员 / 普通用户） */
  roles?: { value: string; label: string }[]
  summary: { todayCount: number; onlineCount: number }
}

/** 操作日志（一次业务接口调用 = 一条审计记录） */
export interface OperationLogItem {
  id: string
  /** 操作时间 `YYYY-MM-DD HH:mm:ss`（本地时区，后端格式化） */
  createdAt: string
  userId: string
  username: string
  nickname: string
  /** 操作人角色快照：superuser / admin / user */
  role: string
  /** 操作发生时所在企业（快照，隔离唯一依据） */
  enterpriseId: string
  /** 企业名称（后端按编号补全，企业不存在时回落到编号） */
  enterpriseName: string
  /** 进入的模块（菜单名） */
  module: string
  /** 模块对应的页面路径（前端上报的 X-Page-Path） */
  modulePath: string
  /** 顶栏组名称：**仅当该模块启用了顶栏**时才有值，否则为空串 */
  topbar: string
  /** 本次进入的顶栏菜单项（如「顶栏组管理」）：未启用顶栏时为空串 */
  topbarItem: string
  /** 点击的按钮（如「新增用户」「保存修改」） */
  button: string
  targetType: string
  /** 操作对象摘要（如用户名、菜单名） */
  target: string
  targetId: string
  action: string
  actionLabel: string
  result: 'success' | 'fail'
  resultLabel: string
  errorMsg: string
  httpStatus: number
  /** 业务码（响应信封里的 code）：本项目「HTTP 200 + code=400」很常见，失败判定看它 */
  bizCode: number
  durationMs: number
  method: string
  path: string
  ip: string
  userAgent: string
}

/** 操作日志页的筛选下拉与排序回显 */
export interface OperationLogExtras {
  /** 模块下拉：只列当前企业日志里出现过的模块 */
  modules: { value: string; label: string }[]
  /** 操作类型：新增 / 删除 / 修改 / 查询 / 审核 / 反审核 / 导出 / 切换企业 */
  actions: { value: string; label: string }[]
  results: { value: string; label: string }[]
  /** 本次生效的排序方向 */
  order?: 'asc' | 'desc'
}
