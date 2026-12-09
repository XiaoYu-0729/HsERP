import type { NavModule } from './types'

/**
 * AI 助手（侧边栏**一级菜单**，与「首页」同级）。
 *
 * 菜单结构由后端 `seed_data.SYSTEM_MENUS` 维护；这里负责把 `/ai/chat` 注册成静态路由
 * —— 页面组件写死了，走 `MenuResolverView` 的动态解析也行，但显式声明后
 * `moduleOfPath('/ai/chat')` 能认出它属于哪个模块，标签标题、兜底落地路径都有据可依。
 */
export const aiModule: NavModule = {
  key: 'ai',
  label: 'AI助手',
  sort: 15,
  defaultPath: '/ai/chat',
  routes: [
    {
      path: 'ai/chat',
      name: 'ai-chat',
      component: () => import('@/views/ai/AiChatView.vue'),
      // 菜单名与页内标题统一叫「AI助手」（原来页内叫「AI问答」，已统一）
      meta: { title: 'AI助手', icon: 'MagicStick' },
    },
    {
      // 充值页：顶栏「AI助手导航」的第二项（侧边栏不单独出现，属于同一模块）
      path: 'ai/recharge',
      name: 'ai-recharge',
      component: () => import('@/views/ai/AiRechargeView.vue'),
      meta: { title: '充值', icon: 'Wallet' },
    },
  ],
}
