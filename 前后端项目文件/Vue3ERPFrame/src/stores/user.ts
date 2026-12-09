/** 当前登录用户与权限。 */
import { defineStore } from 'pinia'

import type { Bootstrap, UserInfo } from '@/types'

interface Permissions {
  canManageMenu: boolean
  canManageTopbar: boolean
  canManageUser: boolean
}

const EMPTY_PERMISSIONS: Permissions = {
  canManageMenu: false,
  canManageTopbar: false,
  canManageUser: false,
}

export const useUserStore = defineStore('user', {
  state: () => ({
    user: null as UserInfo | null,
    permissions: { ...EMPTY_PERMISSIONS } as Permissions,
  }),

  getters: {
    isLoggedIn: (state) => !!state.user,
    /** 当前用户 id（未登录为空）。页面缓存按它隔离，**换企业不变**。 */
    userId: (state) => state.user?.id || '',
    /**
     * 身份指纹：账号 + 当前企业。
     *
     * 用于「必须连企业一起丢弃」的场景（如退出登录时的整页缓存失效）。
     * 注意：**不要**拿它当 keep-alive 的 key —— 超管切企业会把「个人文件」这类
     * 与用户绑定、与企业无关的页面一起重建，既丢状态又多一次请求。
     */
    identityKey: (state) =>
      state.user ? `${state.user.id}@${state.user.enterpriseId || ''}` : '',
    displayName: (state) => state.user?.displayName || state.user?.username || '',
    role: (state) => state.user?.role || 'user',
    roleLabel: (state) => state.user?.roleLabel || '普通用户',
    isSuperUser: (state) => state.user?.role === 'superuser',
    /** 角色徽标颜色 */
    roleTagType: (state) =>
      state.user?.role === 'superuser' ? 'danger' : state.user?.role === 'admin' ? 'warning' : 'info',
  },

  actions: {
    applyBootstrap(user: UserInfo, permissions: Permissions) {
      this.user = user
      this.permissions = permissions || { ...EMPTY_PERMISSIONS }
    },
    setUser(user: UserInfo) {
      this.user = user
    },
    clear() {
      this.user = null
      this.permissions = { ...EMPTY_PERMISSIONS }
    },
  },
})

export type { Bootstrap }
