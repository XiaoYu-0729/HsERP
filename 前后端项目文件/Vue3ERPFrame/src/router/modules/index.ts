/**
 * 导航模块注册表（侧边栏 / 路由的唯一维护入口）。
 *
 * 新增一个业务域：在本目录加一个 `<模块>.ts` 导出一个 `NavModule`，然后加进 `navModules`。
 * 路由由这里统一聚合，菜单的默认落地路径也从这里兜底 —— 不用再去 routes.ts 里插一段。
 */
import { aiModule } from './ai'
import { basicModule } from './basic'
import { dashboardModule } from './dashboard'
import { filesModule } from './files'
import { profileModule } from './profile'
import { systemModule } from './system'
import type { NavModule } from './types'

export type { NavModule } from './types'

/** 全部业务模块：按 sort 从小到大排（仅作兜底顺序，真实菜单顺序以后端 sort 为准） */
export const navModules: NavModule[] = [
  dashboardModule,
  aiModule,
  systemModule,
  basicModule,
  filesModule,
  profileModule,
].sort((a, b) => a.sort - b.sort)

/** 挂在 Layout 下的全部静态路由（按模块声明顺序拼接） */
export const navRoutes = navModules.flatMap((module) => module.routes)

/**
 * 按路径找它所属的业务模块。
 *
 * 匹配规则用「路径前缀 + 边界」，避免 `/system/user` 误命中 `/system/users-extra`。
 */
export function moduleOfPath(path: string): NavModule | undefined {
  const clean = (path || '').split('?')[0].replace(/\/+$/, '') || '/'
  return navModules.find((module) =>
    module.routes.some((route) => {
      const full = `/${String(route.path || '').replace(/^\/+/, '')}`
      return clean === full || clean.startsWith(`${full}/`)
    }),
  )
}

/**
 * 菜单的默认落地路径（侧边栏点「分组菜单」时用）：
 *
 * 后端会给分组菜单算好 `defaultPath`（第一个可跳转子项），那是第一优先级；
 * 这里只是**前端兜底**：后端没给（老数据 / 接口裁剪）时按模块首页落，
 * 再不行就回到路径本身，保证「点了一定有反应」。
 */
export function defaultPathOf(path: string): string {
  return moduleOfPath(path)?.defaultPath || ''
}
