import type { RouteRecordRaw } from 'vue-router'

import { navRoutes } from './modules'

const Layout = () => import('@/layouts/AppLayout.vue')

/**
 * 路由表 = 业务模块（./modules）+ 框架页。
 *
 * 业务页面按模块拆分维护（system / basic / dashboard / profile），
 * 这里只放「布局壳」和「异常页 / 兜底页」；新增页面去对应的模块文件里加。
 *
 * 自定义菜单不需要注册路由：统一由 MenuResolverView 按后端的 component 标识渲染。
 */
export const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/auth/LoginView.vue'),
    meta: { public: true, title: '登录' },
  },
  {
    // 首次登录强制改密：独立页，不走后台布局（没有侧边栏/顶栏）
    path: '/change-password',
    name: 'change-password',
    component: () => import('@/views/auth/ForcePasswordView.vue'),
    meta: { title: '修改初始密码' },
  },
  {
    path: '/',
    component: Layout,
    redirect: '/dashboard',
    children: [
      ...navRoutes,
      {
        // 普通用户的角色把菜单全过滤掉了才会进来（bootstrap 返回空树 + 空 defaultPath）
        path: 'no-menu',
        name: 'no-menu',
        component: () => import('@/views/system/EmptyMenuView.vue'),
        meta: { title: '无可见菜单' },
      },
      {
        path: '403',
        name: 'forbidden',
        component: () => import('@/views/ForbiddenView.vue'),
        meta: { title: '无访问权限' },
      },
      {
        path: '404',
        name: 'not-found',
        component: () => import('@/views/NotFoundView.vue'),
        meta: { title: '页面不存在' },
      },
      {
        // 兜底：任意自定义路由（含三级、外部链接）都从这里进，必须放最后
        path: ':pathMatch(.*)*',
        name: 'menu-resolver',
        component: () => import('@/views/MenuResolverView.vue'),
      },
    ],
  },
]
