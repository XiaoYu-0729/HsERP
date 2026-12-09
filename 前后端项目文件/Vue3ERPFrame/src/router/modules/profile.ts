import type { NavModule } from './types'

/** 个人中心：所有角色可见，固定不可关 */
export const profileModule: NavModule = {
  key: 'profile',
  label: '个人中心',
  sort: 90,
  defaultPath: '/profile',
  routes: [
    {
      path: 'profile',
      name: 'profile',
      component: () => import('@/views/user/ProfileView.vue'),
      meta: { title: '个人中心', icon: 'Avatar' },
    },
  ],
}
