/**
 * 侧边栏内部上下文。
 *
 * `SidebarItem` 是**递归**组件（父 → 子 → 孙），层级不定，
 * 逐层透传 props 会很啰嗦，所以用 provide / inject 把「展开某个分组」的能力传下去。
 *
 * 单独放一个文件是为了避免 AppSidebar ↔ SidebarItem 循环引用。
 */
import type { InjectionKey } from 'vue'

/** 展开指定分组（key 与 SidebarItem 的 :index 一致：有 path 用 path，纯分组用 group:id） */
export const SIDEBAR_OPEN_GROUP: InjectionKey<(key: string) => void> = Symbol('sidebar-open-group')
