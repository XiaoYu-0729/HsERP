/**
 * 路由守卫 + 标签页联动。
 *
 * 顺序很重要：
 * 1. 公开页直接放行；
 * 2. 没有 access_token 时先尝试用 refresh_token（Cookie）静默恢复会话——
 *    这就是「1 天/7 天免登录」在前端生效的地方；
 * 3. 恢复失败才跳登录页，并带上 redirect；
 * 4. 会话恢复后拉一次 bootstrap（菜单/顶栏/用户信息），保证刷新页面后侧边栏还在。
 */
import type { Router } from 'vue-router'

import { ensureRefreshed } from '@/api/http'
import { formatDocTitle } from '@/config'
import { useMenuStore } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'
import { useUserStore } from '@/stores/user'
import { getAccessToken } from '@/utils/token'

/** 只有登录页是公开的；注册已收敛到「用户管理」，不再是公开路由 */
const PUBLIC_NAMES = new Set(['login'])

/**
 * 该路径是否是「文件管理页」的路由范围。
 *
 * 文件管理组件挂在 `/files/*` 下（`/files/personal` 与 `/files/:domain`），
 * 另外允许管理员把其它路径（如 `/test`）也配成 `file-manage` 视图（走兜底路由）。
 * 前者看路径前缀，后者交给 `pageRegistered` 的菜单 / 顶栏项判定。
 */
function isFileManagePath(path: string): boolean {
  return path === '/files' || path.startsWith('/files/')
}

export function setupRouterGuards(router: Router): void {
  router.beforeEach(async (to) => {
    const isPublic = to.meta.public === true || PUBLIC_NAMES.has(String(to.name))

    if (isPublic) {
      // 已登录还去登录页 → 回首页
      if (getAccessToken() && to.name === 'login') {
        return { path: '/' }
      }
      return true
    }

    if (!getAccessToken()) {
      const token = await ensureRefreshed()
      if (!token) {
        return { path: '/login', query: to.fullPath === '/' ? {} : { redirect: to.fullPath } }
      }
    }

    const menuStore = useMenuStore()
    const userStore = useUserStore()
    if (!menuStore.loaded) {
      try {
        await menuStore.load()
      } catch {
        return { path: '/login', query: { redirect: to.fullPath } }
      }
    }

    // 首次登录未改密：所有后台页面都拦掉，只放行改密页；
    // 已改完密再访问改密页则回到默认首页。
    const mustChangePassword = !!userStore.user?.mustChangePassword
    if (to.name === 'change-password') {
      return mustChangePassword ? true : { path: menuStore.defaultPath || '/dashboard' }
    }
    if (mustChangePassword) {
      return { name: 'change-password' }
    }

    // 页面级角色限制（meta.roles）是最后一道兜底：
    // 后端下发的菜单树已经剔除了「仅管理员可见」的菜单（含父级隐藏的整枝），
    // 普通用户根本拿不到 /system 下的节点，因此这里只对「树里有这条路径」的情况放行。
    const roles = (to.meta.roles as string[] | undefined) || []
    if (roles.length && !roles.includes(userStore.role) && !menuStore.nodeByPath[to.path]) {
      return { path: '/403' }
    }

    // 一个可跳转菜单都没有（角色被配空 / 绑定的菜单全被删）→ 统一落到提示页。
    // 不这么做的话，任何路径都会先撞下面的 blockedPaths 判定，用户只看到 403。
    if (menuStore.noVisibleMenu && !['no-menu', 'forbidden', 'not-found'].includes(String(to.name))) {
      return { path: '/no-menu' }
    }

    // 角色-菜单绑定：挡住「侧边栏里没有、但地址栏能直接进」的页面。
    // 只有「根路径被重定向到 /dashboard」这一种情况做静默回落（回可见菜单的第一页），
    // 其余一律 403 —— 不能把越权访问伪装成正常跳转。
    if (menuStore.isBlocked(to.path)) {
      if (to.path === '/dashboard' && menuStore.defaultPath) {
        return { path: menuStore.defaultPath }
      }
      return { path: '/403' }
    }

    // **路由跳转只看路径**：`/files/*`、`/test` 等文件页也都是纯路径，
    // 查询串（`?path=` 子目录、页面内功能参数）一律不参与匹配 —— 带无效参数照常跳转。
    //
    // 但「有没有这个页面」必须真实存在（菜单节点或顶栏导航项），否则走 404：
    // 例如 `/files/hr` 只有在管理员建了对应菜单后才可访问，不能靠改地址栏凭空进入。
    if (isFileManagePath(to.path) && !menuStore.pageRegistered(to.path)) {
      return { name: 'not-found', query: { from: to.fullPath } }
    }

    return true
  })

  router.afterEach((to, _from, failure) => {
    // 「顶栏点击跳转不动标签」的标记在这里消费：无论本次导航成功与否都清掉，
    // 绝不能泄漏到下一次（否则下一次正常导航的标签会被误吞）。
    const menuStore = useMenuStore()
    const tabsStore = useTabsStore()
    const suppressOpen = tabsStore.suppressNextOpen
    if (suppressOpen) tabsStore.suppressNextOpen = false

    if (failure) return
    const title = (to.meta.title as string) || ''
    document.title = formatDocTitle(title)

    // 侧边栏高亮归属「进入来源」（侧边栏 / 标签 / 直接访问），顶栏点击不回写：
    // 这样在模块内切换顶栏项时，侧边栏的高亮始终停在所属模块上。
    // 未知路径（404 等没有菜单节点）也不回写，保留进入前的高亮。
    //
    // ⚠ 必须记录**完整路径**（`to.fullPath`，含查询串）：
    // 侧边栏菜单项的 `:index` 用的是菜单原始 path（可能带参数），
    // 若这里只记 `to.path`（不含查询串），同一路由多参数时
    // 高亮会与菜单项 index 对不上 → **点了菜单不高亮**（2026-12-08 修）。
    if (!suppressOpen && (menuStore.nodeOfFullPath(to.fullPath) || menuStore.topbarItemOf(to.path))) {
      menuStore.sidebarActivePath = to.fullPath
    }

    // 记录「当前模块」：一个顶栏组可以被多个侧边栏模块共用（1:n），
    // 组内那些没有菜单节点的页面只能靠「从哪个模块进来」判断归属。
    // 只在归属**唯一确定**时写入（stableModuleRootOf），
    // 顶栏跳到别的模块的页面时这里会跟着切过去，同模块内不变。
    const moduleRoot = menuStore.stableModuleRootOf(to.path)
    if (moduleRoot?.path) menuStore.setModuleContext(moduleRoot.path)

    if (to.meta.public) return

    if (['not-found', 'forbidden'].includes(String(to.name))) {
      return
    }
    // 顶栏点击进来的页面：只换页面，标签栏保持原样（需求口径）
    if (suppressOpen) return

    // 「标签页只对应侧边栏里的模块」：菜单被禁用 / 删除、或顶栏配置改动让旧落地路径
    // 失效后，直接输 URL 或刷新到这个旧路径时不能再把标签补回来，否则
    // `menuStore.load()` 里刚做的标签收敛（tabs.reconcile）会被立刻推翻。
    // 侧边栏点击是唯一会跳到「有效模块路径」的入口，那里照常新增 / 复用标签。
    // 首页是固定首页，即使被角色过滤掉也保留标签，避免标签栏清空。
    if (to.path !== '/dashboard' && !menuStore.modulePaths.has(to.path)) return

    // 标签用**完整路径**标识（含查询串）：同一路由的多个参数入口
    // （`/ces?x=8`、`/ces?x=66&y=1`）若截成基路径会共用同一个标签、
    // 标题也永远取到第一条 —— 「点 test002 标题显示 test001」（2026-12-08 修）。
    const tabPath = to.fullPath
    const menuTitle = menuStore.titleOf(tabPath)
    const tabTitle = menuTitle || title || '未命名页面'
    tabsStore.open({
      path: tabPath,
      title: tabTitle,
      closable: to.path !== '/dashboard',
    })
  })
}
