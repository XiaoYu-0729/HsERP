import type { NavModule } from './types'

/** 首页：固定首页，标签栏里不可关闭 */
export const dashboardModule: NavModule = {
  key: 'dashboard',
  label: '首页',
  sort: 10,
  defaultPath: '/dashboard',
  routes: [
    {
      path: 'dashboard',
      name: 'dashboard',
      component: () => import('@/views/dashboard/DashboardView.vue'),
      meta: { title: '首页', icon: 'Odometer' },
    },
  ],
}
