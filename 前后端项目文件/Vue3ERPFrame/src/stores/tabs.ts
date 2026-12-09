/**
 * 标签页状态：一个路由路径对应一个标签页。
 *
 * 持久化到 sessionStorage：F5 刷新后标签还在，但关掉浏览器就清空（和「一次会话」语义一致）。
 */
import { defineStore } from 'pinia'

import type { TabItem } from '@/types'

const STORAGE_KEY = 'erp_tabs'

interface Persisted {
  tabs: TabItem[]
  activePath: string
}

function readPersisted(): Persisted {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    if (!raw) return { tabs: [], activePath: '' }
    const parsed = JSON.parse(raw) as Persisted
    return {
      tabs: Array.isArray(parsed.tabs) ? parsed.tabs : [],
      activePath: parsed.activePath || '',
    }
  } catch {
    return { tabs: [], activePath: '' }
  }
}

export const useTabsStore = defineStore('tabs', {
  state: () => {
    const persisted = readPersisted()
    return {
      tabs: persisted.tabs,
      activePath: persisted.activePath,
      /**
       * 「顶栏点击跳转不动标签」标记（路由守卫消费）。
       *
       * 顶栏项点击会路由到对应页面（本轮口径），但标签页保持原样（不新增、不切换）——
       * 跳转前把这里置 true，`router.afterEach` 消费它并跳过 `tabs.open`。
       * 导航被拦截 / 失败时由调用方负责清掉，避免泄漏到下一次导航。
       */
      suppressNextOpen: false,
    }
  },

  actions: {
    persist() {
      sessionStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ tabs: this.tabs, activePath: this.activePath }),
      )
    },

    /**
     * 打开（或激活）一个标签页。
     *
     * 只有**侧边栏点击模块**、以及浏览器直接访问 / 刷新到「仍属于某个模块的路径」
     * 时会走到这里（守卫会挡掉失效路径）：目标没有标签就新增一个，已经有就激活它。
     *
     * 顶栏点击不走这里 —— 顶栏项会路由跳转，但 `suppressNextOpen` 让守卫跳过 `open`，
     * 标签保持原样（不新增、不切换，激活高亮跟着 activePath 而不是 route.path）。
     */
    open(tab: TabItem) {
      this.push(tab)
    },

    /** 内部：真正写入标签（新增或更新标题），不做「替换还是新增」的判断 */
    push(tab: TabItem) {
      const existing = this.tabs.find((item) => item.path === tab.path)
      if (existing) {
        if (!existing.title && tab.title) existing.title = tab.title
      } else {
        this.tabs.push(tab)
      }
      this.activePath = tab.path
      this.persist()
    },

    /**
     * 用目标页**替换当前标签**（不新增）。
     *
     * 目前没有调用方：侧边栏是「一个模块一个标签」，顶栏不产生标签。
     * 保留它是因为「同路由换查询串」这类页内切换以后可能还要用（保持 API 稳定）。
     */
    replaceActive(tab: TabItem) {
      const currentIndex = this.tabs.findIndex((item) => item.path === this.activePath)
      if (currentIndex === -1) {
        this.push(tab)
        return
      }
      const current = this.tabs[currentIndex]
      if (!current.closable) {
        // 首页是固定首页：它不能被替换，只能在它旁边开一个页面
        this.push(tab)
        return
      }
      const targetIndex = this.tabs.findIndex((item) => item.path === tab.path)
      if (targetIndex >= 0 && targetIndex !== currentIndex) {
        this.activePath = this.tabs[targetIndex].path
        this.persist()
        return
      }
      this.tabs.splice(currentIndex, 1, { ...tab, closable: current.closable })
      this.activePath = tab.path
      this.persist()
    },

    /**
     * 菜单/顶栏配置变更后，让已打开的标签页与新菜单树对齐。
     *
     * * 路径已不在任何模块上的**可关闭**标签 → 移除（配置改了，页面已经不是模块页面了）；
     * * 不可关闭的标签（首页）永远保留，保证标签栏不会变空；
     * * 被移除的正好是当前激活标签时返回 `true`，由调用方决定回落到哪里。
     */
    reconcile(validPaths: string[] | null | undefined): boolean {
      if (!validPaths || !validPaths.length) return false
      const valid = new Set(validPaths)
      const activeRemoved = !!this.activePath && !valid.has(this.activePath)
      const kept = this.tabs.filter((tab) => !tab.closable || valid.has(tab.path))
      if (kept.length === this.tabs.length) {
        // 数量没变也要校正激活项（理论上不会出现，防御一下持久化里的脏数据）
        if (this.activePath && !this.tabs.some((tab) => tab.path === this.activePath)) {
          this.activePath = this.tabs[0]?.path || ''
          this.persist()
        }
        return false
      }
      const activeGone = !kept.some((tab) => tab.path === this.activePath)
      this.tabs = kept
      if (activeGone) this.activePath = kept[0]?.path || ''
      this.persist()
      return activeRemoved || activeGone
    },

    setActive(path: string) {
      if (!path) return
      this.activePath = path
      this.persist()
    },

    /** 关闭标签，返回关闭后应该激活的路径（供路由跳转使用） */
    close(path: string): string {
      const index = this.tabs.findIndex((item) => item.path === path)
      if (index === -1) return this.activePath

      const target = this.tabs[index]
      if (!target.closable) return this.activePath

      this.tabs.splice(index, 1)
      let next = this.activePath
      if (this.activePath === path) {
        const fallback = this.tabs[index] || this.tabs[index - 1] || this.tabs[0]
        next = fallback ? fallback.path : ''
      }
      this.activePath = next
      this.persist()
      return next
    },

    closeOthers(path: string) {
      this.tabs = this.tabs.filter((item) => item.path === path || !item.closable)
      this.activePath = path
      this.persist()
    },

    /**
     * 关掉所有可关闭的标签（切企业用）。
     *
     * `keep`：额外保留的标签判定。切企业时企业维度的页面都要关掉（数据已变），
     * 但「个人文件」这类绑定用户、与企业无关的页面应当留在原处，不打断用户。
     */
    closeAll(keep?: (tab: TabItem) => boolean): string {
      this.tabs = this.tabs.filter((item) => !item.closable || (keep ? keep(item) : false))
      const next = this.tabs[0]?.path || ''
      this.activePath = next
      this.persist()
      return next
    },

    reset() {
      this.tabs = []
      this.activePath = ''
      sessionStorage.removeItem(STORAGE_KEY)
    },
  },
})
