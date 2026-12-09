import type { RouteRecordRaw } from 'vue-router'

/**
 * 侧边栏/路由的业务模块描述。
 *
 * 为什么这么组织：
 *
 * 1. **统一维护**：一个业务域的页面（路由、标题、图标、权限）集中在一个文件里，
 *    新增页面只改所属模块，不用在几百行的 routes.ts 里翻；
 * 2. **统一扩展**：菜单的「默认落地路径」跟着模块走（`defaultPath`），
 *    侧边栏点分组菜单时优先取后端下发的 `defaultPath`，后端没给就用这里的兜底；
 * 3. **可枚举**：`navModules` 是一个数组，权限校验、面包屑、菜单兜底都可以按模块遍历，
 *    不必再靠字符串前缀猜归属。
 */
export interface NavModule {
  /** 模块标识（调试 / 日志用，不参与路由） */
  key: string
  /** 模块名：侧边栏分组标题的兜底文案 */
  label: string
  /** 菜单排序权重（仅用于兜底排序，真实顺序仍以后端 sort 为准） */
  sort: number
  /** 模块内的页面（挂在 Layout 的 children 下） */
  routes: RouteRecordRaw[]
  /** 模块首页：点分组菜单但后端没给 defaultPath 时落到这里 */
  defaultPath?: string
}
