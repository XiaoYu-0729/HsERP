/**
 * 菜单跳转的统一入口（侧边栏、顶栏预览抽屉）。
 *
 * 两条入口的标签行为不一样，这是「侧边栏 / 顶栏联动」需求的硬约束：
 *
 * | 入口 | 是否跳路由 | 是否新增/切换标签 |
 * |---|---|---|
 * | 侧边栏点模块 | 是，跳该模块的落地路径 | 是（路由守卫按模块路径 `tabs.open`） |
 * | 顶栏点选项 | 是，路由到该选项自己的路径（见 AppTopbar） | 否（顶栏点击不动标签） |
 *
 * 落地路径怎么取（第 52 轮口径）：
 *  1. 模块**启用了顶栏** → 取所属顶栏组**第一个可跳转导航项**的路径
 *     （后端 `defaultPath` 已按这个口径算好，前端 `landingPathOf` 再兜一层）；
 *  2. 没启用顶栏 → 模块自己的路径；分组节点用后端算好的第一个子项路径；
 *  3. 都没命中 → 前端模块配置的兜底首页（`router/modules`）。
 */
import { useRouter } from 'vue-router'

import { defaultPathOf } from '@/router/modules'
import type { MenuNode } from '@/types'
import { routeKey, useMenuStore } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'

export function useMenuNav() {
  const router = useRouter()
  const menuStore = useMenuStore()

  function isExternalUrl(url: string): boolean {
    return /^https?:\/\//i.test(url || '')
  }

  /** 侧边栏点某个菜单项：算出它该落到哪个页面（优先顶栏组第一项） */
  function landingTargetOf(node: Partial<MenuNode> & { path?: string; defaultPath?: string }): string {
    const path = node.path || ''
    return (
      menuStore.landingPathOf(path) ||
      node.defaultPath ||
      defaultPathOf(path) ||
      path
    )
  }

  /**
   * 点击侧边栏菜单：跳到该模块的落地路径，并由路由守卫/afterEach 打开标签页。
   *
   * 顶栏不走这里：它自己 `router.push` 导航项路径，且不动标签（见 AppTopbar）。
   */
  function navigateToMenu(node: Partial<MenuNode> & { path?: string; defaultPath?: string; external?: boolean }) {
    if (node.external && isExternalUrl(node.path || '')) {
      window.open(node.path as string, '_blank', 'noopener,noreferrer')
      return
    }
    const target = landingTargetOf(node)
    if (!target) return
    if (isExternalUrl(target)) {
      window.open(target, '_blank', 'noopener,noreferrer')
      return
    }
    // 比较用 `routeKey`（路径 + 归一化参数）：菜单路径可以带参数（`?a=1`，供页面调接口），
    // 参数顺序 / 重复写法不同但集合相同视为同一目标，避免无意义重复导航；
    // 真正不同就**整条路径跳转**，参数随地址栏过去。
    if (routeKey(target) !== routeKey(router.currentRoute.value.fullPath)) {
      router.push(target)
      return
    }
    // 已经站在目标页（典型：先点顶栏项路由过来、标签被刻意不动）：
    // 这时点侧边栏也要把标签补上并激活，否则「点侧边栏没反应、标签栏也没有这一页」。
    //
    // ⚠ 页签必须用**完整路径**（含查询串）做标识：同一路由的多个参数入口
    // （`/ces?x=8`、`/ces?x=66&y=1`）截成基路径后都是 `/ces`，
    // 会共用同一个页签、标题也永远取到第一条 —— 表现为「点 test002 标题却显示 test001」（2026-12-08 修）。
    const tabPath = target
    useTabsStore().open({
      path: tabPath,
      title: menuStore.titleOf(tabPath) || node.name || '未命名页面',
      closable: tabPath !== '/dashboard',
    })
  }

  /**
   * 按路径直接跳（顶栏预览抽屉、页内「去某处」按钮用）。
   *
   * 注意：**真实顶栏不调用它** —— 顶栏项点击不产生任何路由跳转。
   */
  function navigateToPath(path: string) {
    if (!path) return
    if (isExternalUrl(path)) {
      window.open(path, '_blank', 'noopener,noreferrer')
      return
    }
    if (path === router.currentRoute.value.fullPath) return
    router.push(path).catch(() => {
      // 重复导航 / 被守卫拦截：路由没变，标签自然也不会变，忽略即可
    })
  }

  /**
   * 当前路径对应的菜单节点（标签标题、顶栏归属都靠它）。
   *
   * ⚠ 用完整路径查（`nodeOfFullPath`）：同一路由多个参数入口时，
   * `nodeByPath[route.path]` 只是基路径"先到先得"的第一条，会拿错菜单（2026-12-08 修）。
   */
  function currentNode() {
    return menuStore.nodeOfFullPath(router.currentRoute.value.fullPath)
  }

  return { navigateToMenu, navigateToPath, landingTargetOf, isExternalUrl, currentNode }
}
