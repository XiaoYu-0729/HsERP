/**
 * 视图注册表：后端菜单里的「视图标识（component）」对应到这里的 key。
 *
 * 这是「自定义路由 URL + 自定义页面」的关键：
 * 新增页面时，前端在这里注册一个 key，后端菜单里填同一个 key 即可，
 * 不需要改动 router 文件，也不需要为每个自定义菜单写路由。
 */
export const viewRegistry: Record<string, () => Promise<any>> = {
  dashboard: () => import('@/views/dashboard/DashboardView.vue'),
  'system-menu': () => import('@/views/system/MenuManageView.vue'),
  'system-user': () => import('@/views/system/UserManageView.vue'),
  'system-role': () => import('@/views/system/RoleManageView.vue'),
  'system-enterprise': () => import('@/views/system/EnterpriseView.vue'),
  'system-department': () => import('@/views/system/DepartmentManageView.vue'),
  'system-employee': () => import('@/views/system/EmployeeManageView.vue'),
  // 文件管理（一级菜单）：资源管理器式浏览，个人 / 行政 / 人事三个作用域共用这一页
  'file-manage': () => import('@/views/files/FileManageView.vue'),
  // 报表设计（系统管理 → 报表设计）：iframe 只嵌入积木报表的「报表设计」区域
  'report-design': () => import('@/views/report/ReportDesignView.vue'),
  // 系统日志（系统管理 → 系统日志 → 登录日志 / 操作日志）
  'system-login-log': () => import('@/views/system/LoginLogView.vue'),
  'system-log-operation': () => import('@/views/system/OperationLogView.vue'),
  profile: () => import('@/views/user/ProfileView.vue'),
  // AI助手（一级菜单）：问题转发给 dsh-api-gateway / DeepSeek Harness，只读查库后作答
  'ai-chat': () => import('@/views/ai/AiChatView.vue'),
  'ai-recharge': () => import('@/views/ai/AiRechargeView.vue'),
  'demo-form': () => import('@/views/demo/FormDemoView.vue'),
  'demo-table': () => import('@/views/demo/TableDemoView.vue'),
  'demo-placeholder': () => import('@/views/demo/PlaceholderView.vue'),
}

/** 给菜单管理页的「视图标识」下拉用 */
export const componentOptions = [
  { value: '', label: '默认占位页（无需实现组件）' },
  { value: 'dashboard', label: '首页 dashboard' },
  { value: 'demo-form', label: '示例：表单 demo-form' },
  { value: 'demo-table', label: '示例：表格 demo-table' },
  { value: 'demo-placeholder', label: '示例：占位页 demo-placeholder' },
  { value: 'profile', label: '个人中心 profile' },
  { value: 'ai-chat', label: 'AI助手 ai-chat' },
  { value: 'ai-recharge', label: '充值 ai-recharge' },
  { value: 'system-role', label: '角色管理 system-role' },
  { value: 'system-user', label: '用户管理 system-user' },
  { value: 'system-menu', label: '菜单管理 system-menu' },
  { value: 'system-enterprise', label: '企业基本信息 system-enterprise' },
  { value: 'system-department', label: '部门管理 system-department' },
  { value: 'system-employee', label: '员工管理 system-employee' },
  { value: 'file-manage', label: '文件管理 file-manage' },
  { value: 'report-design', label: '报表设计 report-design' },
  { value: 'system-login-log', label: '登录日志 system-login-log' },
  { value: 'system-log-operation', label: '操作日志（占位）system-log-operation' },
]
