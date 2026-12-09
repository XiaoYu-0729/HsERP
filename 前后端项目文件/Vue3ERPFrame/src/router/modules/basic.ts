import type { NavModule } from './types'

/**
 * 基础资料：部门 / 员工。
 *
 * 挂在「基础资料」分组下（对所有人可见），所以路由允许 `user`；
 * 写操作由角色的「操作权限位」（增/删/改）控制，与路由无关。
 *
 * 注意：「文件管理」**不在这里** —— 它是独立的一级菜单（见 ./files.ts），
 * 页面 `/files` 由顶栏组切换作用域，与主数据页不属于同一模块。
 */
export const basicModule: NavModule = {
  key: 'basic',
  label: '基础资料',
  sort: 30,
  defaultPath: '/system/department',
  routes: [
    {
      path: 'system/department',
      name: 'system-department',
      component: () => import('@/views/system/DepartmentManageView.vue'),
      meta: { title: '部门管理', icon: 'Grid', roles: ['superuser', 'admin', 'user'] },
    },
  ],
}
