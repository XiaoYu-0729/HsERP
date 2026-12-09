import type { NavModule } from './types'

/**
 * 系统管理：菜单 / 用户 / 角色 / 企业信息 / 系统日志 / 报表设计。
 *
 * 这几页都只在「系统侧边栏」里出现（`visible=False`，仅管理员可见），
 * 所以路由上统一挂 `roles`，菜单可见性另有后端一层兜底。
 *
 * 「报表设计」原是一级菜单「报表中心」，现收进本分组（路径 /report/design 保持不变的前缀语义，
 * 但已属于系统管理这一块）；它内部只嵌入积木报表的报表设计区域，见 views/report。
 */
export const systemModule: NavModule = {
  key: 'system',
  label: '系统管理',
  sort: 20,
  defaultPath: '/menu/sidebar',
  routes: [
    // 菜单管理拆成两个**独立路径**（不再用 `?view=topbar` 区分视图）：
    // 菜单 / 顶栏项路径一律不允许携带 `?`，视图身份必须体现在路径里。
    {
      path: 'menu/sidebar',
      name: 'menu-sidebar',
      component: () => import('@/views/system/MenuManageView.vue'),
      meta: { title: '侧边栏管理', icon: 'Menu', roles: ['superuser', 'admin'] },
    },
    {
      path: 'menu/topbar',
      name: 'menu-topbar',
      component: () => import('@/views/system/MenuManageView.vue'),
      meta: { title: '顶栏组管理', icon: 'Expand', roles: ['superuser', 'admin'] },
    },
    {
      path: 'system/enterprise',
      name: 'system-enterprise',
      component: () => import('@/views/system/EnterpriseView.vue'),
      meta: { title: '企业信息管理', icon: 'OfficeBuilding', roles: ['superuser', 'admin'] },
    },
    {
      path: 'system/user',
      name: 'system-user',
      component: () => import('@/views/system/UserManageView.vue'),
      meta: { title: '用户管理', icon: 'User', roles: ['superuser', 'admin'] },
    },
    {
      path: 'system/role',
      name: 'system-role',
      component: () => import('@/views/system/RoleManageView.vue'),
      meta: { title: '角色管理', icon: 'Avatar', roles: ['superuser', 'admin'] },
    },
    // 系统日志：侧边栏是「系统管理 → 系统日志 → 登录日志 / 操作日志」三级结构，
    // 但路由是平的（三级菜单共用 /system/log 前缀即可）。meta.roles 与菜单 visible=False
    // 保持同一口径：只有管理员及以上能进，普通用户即使手输地址也会被守卫拦到 403。
    {
      path: 'system/log/login',
      name: 'system-login-log',
      component: () => import('@/views/system/LoginLogView.vue'),
      meta: { title: '登录日志', icon: 'Clock', roles: ['superuser', 'admin'] },
    },
    {
      path: 'system/log/operation',
      name: 'system-log-operation',
      component: () => import('@/views/system/OperationLogView.vue'),
      meta: { title: '操作日志', icon: 'Memo', roles: ['superuser', 'admin'] },
    },
    // 报表设计：菜单挂在「系统管理 → 报表设计」，但路由前缀保持 /report（与后端 path 一致）。
    // 页面很薄：取一张短票，把 iframe 指向 /jmreport/erp-entry，报表本体由 Spring Boot 渲染。
    {
      path: 'report/design',
      name: 'report-design',
      component: () => import('@/views/report/ReportDesignView.vue'),
      meta: { title: '报表设计', icon: 'DataAnalysis', roles: ['superuser', 'admin'] },
    },
  ],
}
