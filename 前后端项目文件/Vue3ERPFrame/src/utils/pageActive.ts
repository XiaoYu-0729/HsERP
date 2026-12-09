/**
 * 「本页当前是否处于激活状态」。
 *
 * 为什么需要它：页面被 `<keep-alive>` 缓存后，**离开并不会销毁组件**，
 * `watch` 依旧会执行。如果 watcher 里直接发请求，就会出现「人在 A 页面，
 * 缓存在后台的 B 页面偷偷查了一次数据」：
 *
 *  * 服务端照常收到请求并写操作日志；
 *  * 请求头里的 `X-Page-Path` 是**当前所在页面**，于是这条记录被记成 A 页面的模块，
 *    看起来就像「A 页面莫名其妙查了 B 的数据」。
 *
 * 典型症状：在企业信息页切换企业 → 后台的部门/员工/角色/菜单页监听到数据版本变化，
 * 各自拉了一次列表 → 新企业的操作日志里冒出「企业信息 · 查询 · 部门」这类记录。
 *
 * 用法：
 *
 * ```ts
 * const pageActive = usePageActive()
 * watch(() => menuStore.dataVersion, () => {
 *   if (!pageActive.value) return   // 不在本页就别刷，等回到本页由 onActivated 兜底
 *   ensureFresh()
 * })
 * ```
 *
 * 清理不会漏：各页面已有的 `onActivated(ensureFresh)` 会在重新进入时补拉。
 */
import { onActivated, onDeactivated, ref } from 'vue'

/**
 * 返回一个布尔 ref：本页激活中为 `true`，被 keep-alive 挂起后为 `false`。
 *
 * 未包在 `<keep-alive>` 里的组件拿不到这两个钩子，此时值恒为 true ——
 * 这类组件离开即销毁，本来也不会有后台请求。
 */
export function usePageActive() {
  const active = ref(true)
  onActivated(() => {
    active.value = true
  })
  onDeactivated(() => {
    active.value = false
  })
  return active
}
