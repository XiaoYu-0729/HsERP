/**
 * 菜单与顶栏状态（按「通道」组织）。
 *
 * 侧边栏与顶栏是**成对**存在的两套东西：
 *
 * | 通道 | 侧边栏 | 顶栏 |
 * |---|---|---|
 * | `system` | 系统侧边栏（后端 seed 维护，只读） | 系统顶栏（`is_system=True`） |
 * | `custom` | 自定义侧边栏（用户可增删改）         | 自定义顶栏                 |
 *
 * 后端把顶栏按通道分桶下发（`bootstrap.channels[scope].topbars`），每个菜单节点自带
 * `scope`，所以这里只需要一件事：
 *
 *     当前路由 → 菜单节点 → 节点所在通道 → 该通道桶里的顶栏
 *
 * 两套逻辑因此天然互不干扰：系统菜单永远查 `channels.system`，自定义菜单永远查
 * `channels.custom`，即便某个 id 在另一条通道里存在也取不到。
 * 新增第三套（业务通道）时，只要后端多一个桶，这里加一个 key 即可。
 */
import { defineStore } from 'pinia'

import { fetchBootstrap } from '@/api/menu'
import type { MenuChannel, MenuNode, MenuScope, Topbar, TopbarItem } from '@/types'
import { useTabsStore } from './tabs'
import { useUserStore } from './user'

const SCOPES: MenuScope[] = ['system', 'custom']

/**
 * 「当前模块」在 sessionStorage 里的 key。
 *
 * 一个顶栏组可以被多个模块共用（1:n），此时「组里某个页面属于哪个模块」单看路径
 * 是判断不出来的——只有「从哪个模块进来的」是确定的。记在会话里，刷新也能还原。
 */
const MODULE_CTX_KEY = 'erp_module_ctx'

function readModuleContext(): string {
  try {
    return sessionStorage.getItem(MODULE_CTX_KEY) || ''
  } catch {
    return ''
  }
}

/**
 * 顶栏组里的「落地页」：第一个可跳转的导航项。
 *
 * 深度优先、跳过纯分组节点（`path` 留空的分组自己不能跳），和后端
 * `selectors.jumpable_item_paths` 同一套口径：
 * 侧边栏模块的落地路径、弹窗里路由路径的默认值、顶栏「第一项」高亮都取它。
 */
export function firstJumpablePath(items: TopbarItem[]): string {
  for (const item of items || []) {
    if (item.path) return item.path
    if (item.children?.length) {
      const hit = firstJumpablePath(item.children)
      if (hit) return hit
    }
  }
  return ''
}

/** 顶栏组里所有可跳转路径（按界面顺序，去重）——弹窗里「路由路径」下拉用 */
export function jumpablePaths(items: TopbarItem[]): string[] {
  const result: string[] = []
  const walk = (nodes: TopbarItem[]) => {
    ;(nodes || []).forEach((item) => {
      if (item.path && !result.includes(item.path)) result.push(item.path)
      if (item.children?.length) walk(item.children)
    })
  }
  walk(items)
  return result
}

/**
 * 只取**路径部分**：截掉 `?` 及其后参数，并去掉末尾多余斜杠。
 *
 * 菜单 / 顶栏项路径**允许保存完整路径（含查询参数）**——参数是页面接口扩展的来源；
 * 但**跳转、路由匹配、菜单定位一律只看 `?` 前的路径**，所以判定前统一过这个函数，
 * 避免「带不带参数 / 带不带尾斜杠」造成匹配异常。
 */
export function pathOnly(raw?: string): string {
  let page = (raw || '').trim()
  if (!page) return ''
  page = page.split('?')[0].trim()
  if (page.length > 1) page = page.replace(/\/+$/, '') || '/'
  return page
}

/**
 * **完整路由身份** = 路径部分 + 归一化后的查询串（参数名按字典序排列）。
 *
 * 用途：同一路径下可以并存「仅参数不同」的多个顶栏项 / 菜单项
 * （`/a`、`/a?x=1`、`/a?x=1&y=2`），高亮与定位必须能区分它们；
 * 但参数**顺序 / 重复写法**不改变身份（`/a?y=2&x=1` 与 `/a?x=1&y=2` 相同，
 * 与后端 `menus.selectors.route_key` 同口径）。
 *
 * 与 `pathOnly` 的分工：
 * - `pathOnly`：判断「是不是同一个页面」（页面注册、权限、作用域）；
 * - `routeKey`：判断「是不是同一个入口」（顶栏高亮、标签定位）。
 */
export function routeKey(raw?: string): string {
  const text = (raw || '').trim()
  if (!text) return ''
  const base = pathOnly(text)
  const search = text.split('?')[1] || ''
  if (!search.trim()) return base
  const params = [...new URLSearchParams(search).entries()].sort((a, b) =>
    a[0] === b[0] ? a[1].localeCompare(b[1]) : a[0].localeCompare(b[0]),
  )
  if (!params.length) return base
  return `${base}?${params.map(([k, v]) => `${k}=${v}`).join('&')}`
}

const SCOPE_META: Record<MenuScope, { label: string; menuLabel: string; topbarLabel: string }> = {
  system: { label: '系统', menuLabel: '系统侧边栏', topbarLabel: '系统顶栏' },
  custom: { label: '自定义', menuLabel: '自定义侧边栏', topbarLabel: '自定义顶栏' },
}

/** 空通道：先按 scope 建好桶，后端字段缺失时也不会让界面炸掉 */
function emptyChannels(): Record<MenuScope, MenuChannel> {
  return SCOPES.reduce(
    (acc, key) => {
      acc[key] = {
        key,
        menuType: key,
        ...SCOPE_META[key],
        topbarCount: 0,
        topbars: {},
      }
      return acc
    },
    {} as Record<MenuScope, MenuChannel>,
  )
}

/** 把接口返回的通道桶对齐成固定两个 key（多余/缺失都不影响使用） */
function normalizeChannels(raw?: Partial<Record<MenuScope, MenuChannel>>) {
  const base = emptyChannels()
  if (!raw) return base
  SCOPES.forEach((key) => {
    const incoming = raw[key]
    if (!incoming) return
    base[key] = { ...base[key], ...incoming, key, topbars: incoming.topbars || {} }
  })
  return base
}

/**
 * 顶栏导航项的**兜底**企业裁剪（权威裁剪在后端 `selectors.collect_channels`）。
 *
 * 口径：系统内置项恒可见；自定义项（`isSystem === false`）只有归属本企业才可见。
 * `enterpriseId` 缺失或为空串时**放过**——那是系统项，或是还没有该字段的旧响应，
 * 前端不做 fail-closed，否则升级瞬间会把整组顶栏清空。
 *
 * 这一层只防「前端缓存了上一家企业的响应」，不能替代后端过滤：
 * 真正的数据边界必须在服务端，否则抓包就能看到别家的项。
 */
function filterItemsByEnterprise(items: TopbarItem[], enterpriseId: string): TopbarItem[] {
  if (!enterpriseId) return items
  return items
    .filter(
      (item) =>
        item.isSystem !== false || !item.enterpriseId || item.enterpriseId === enterpriseId,
    )
    .map((item) => ({
      ...item,
      children: item.children?.length
        ? filterItemsByEnterprise(item.children, enterpriseId)
        : item.children,
    }))
}

/** 对两个通道桶里的所有顶栏组做一次项级裁剪（就地替换，保持其它字段不变） */
function pruneChannelsByEnterprise(
  channels: Record<MenuScope, MenuChannel>,
  enterpriseId: string,
): Record<MenuScope, MenuChannel> {
  if (!enterpriseId) return channels
  SCOPES.forEach((key) => {
    const bars = channels[key].topbars || {}
    Object.keys(bars).forEach((id) => {
      const bar = bars[id]
      if (!bar?.items?.length) return
      bars[id] = { ...bar, items: filterItemsByEnterprise(bar.items, enterpriseId) }
    })
  })
  return channels
}

/**
 * 请求序号：保证「后发起的请求胜出」。
 *
 * 企业切换 / 连续点刷新时会有多个 bootstrap 在飞，网络慢的场景下响应可能乱序返回，
 * 若不做处理，先发起（旧企业）的响应会盖掉后发起（新企业）的响应 —— 正是「串数据」的成因。
 */
let bootstrapSeq = 0

export const useMenuStore = defineStore('menu', {
  state: () => ({
    menus: [] as MenuNode[],
    /** 顶栏按通道分桶：channels[scope].topbars[topbarId] */
    channels: emptyChannels(),
    /**
     * 首页默认落地路径。
     *
     * 空串不是「没取到」，而是**一个可跳转菜单都没有**（普通用户的角色把菜单都过滤掉了），
     * 此时前端渲染「无可见菜单」提示页，而不是硬跳到 /dashboard 撞 403。
     */
    defaultPath: '',
    /**
     * 角色-菜单绑定的生效情况（后端 bootstrap.roleScope）。
     *
     * `restricted=false` 表示不受约束：管理员 / 超级管理员 / 普通用户未配角色 / 角色未选菜单。
     */
    roleScope: {
      restricted: false,
      roleId: '',
      roleName: '',
      menuCount: 0,
      blockedPaths: [] as string[],
    },
    loaded: false,
    sidebarCollapsed: false,
    /**
     * 菜单数据版本号（企业纪元）。
     *
     * 页面被 keep-alive 缓存后 `onMounted` 不会再执行，光把 store 刷新是不够的：
     * 页面自己那一份 tree / topbars 局部状态不会跟着变。所以凡是「菜单数据整体失效」
     * （切换企业、登出）就 +1，被缓存的页面在 `onActivated` / watch 里比对版本号，
     * 不一致就自己重拉，无需用户按 F5。
     */
    dataVersion: 0,
    /**
     * 菜单配置版本：**每次重新拉 bootstrap 都 +1**（含保存菜单 / 顶栏后的强制刷新）。
     *
     * 与 `dataVersion` 的区别：后者只在「换企业 / 登出」这种整体失效时变，
     * 而菜单项改了路径、加删了顶栏项时也得让依赖菜单候选的页面（如角色管理）重拉，
     * 否则 keep-alive 的页面会一直用旧快照，表现为「改了默认跳转路径，角色页不跟着变」。
     */
    menuVersion: 0,
    /** 当前菜单数据属于哪家企业（企业编号；系统渠道为空表示未绑定） */
    enterpriseId: '',
    /**
     * 顶栏/菜单配置变更后，已打开的标签页可能需要回落。
     *
     * 场景：某模块原来启用顶栏（落地页 = 顶栏第一项 A），改成关闭顶栏后落地页变成 B。
     * 旧标签 A 已经不在任何菜单的落地路径上，留着就是个点不开的空壳。
     * `load()` 收敛完标签后，如果**当前激活的标签被移除**，把应回落的路径放这里，
     * 由 AppLayout 执行一次 `router.replace`（store 里不直接操作 router）。
     */
    tabsFallbackPath: '',
    /**
     * 侧边栏当前高亮的路径（**导航来源**，不是当前路由）。
     *
     * 规则：高亮归属「侧边栏这一层」——只在**侧边栏点击 / 直接访问或刷新 / 点标签**时更新；
     * 顶栏点导航项只换页面，不回写这里，所以模块内切换顶栏项时侧边栏高亮纹丝不动。
     * 取空时由 AppSidebar 回落到 route.path（首屏、异常路径）。
     */
    sidebarActivePath: '',
    /**
     * 当前所在的侧边栏模块（模块入口的 path）。
     *
     * 共享顶栏组（1:n）时用它消歧：同一组里的页面（尤其菜单树里没有节点的那些）
     * 归属于「进入它的模块」。侧边栏点击 / 标签 / 直接访问由路由守卫写入，
     * 顶栏跨模块跳转时跟到目标模块，并持久化到 sessionStorage 供刷新恢复。
     */
    moduleContextPath: readModuleContext(),
  }),

  getters: {
    /**
     * 路径 → 菜单节点，用于标签标题、顶栏继承、面包屑。
     *
     * 同时登记「完整路径」与「去掉查询串的路径」两份索引：
     * 菜单路径是**纯路径**（如 `/files/personal`），路径本身就是作用域身份，
     * 而路由的 `route.path` 只有 `/files` —— 只按完整路径索引的话，
     * 直接打开 /files 或刷新页面会解析不到节点，落到 404。
     * 完整路径优先（精确），查询串不同的菜单共用同一个 path 索引（先到先得）。
     */
    nodeByPath(state): Record<string, MenuNode> {
      const map: Record<string, MenuNode> = {}
      const walk = (nodes: MenuNode[]) => {
        nodes.forEach((node) => {
          if (node.path) {
            map[node.path] = node
            const base = pathOnly(node.path)
            if (base && !map[base]) map[base] = node
          }
          if (node.children?.length) walk(node.children)
        })
      }
      walk(state.menus)
      return map
    },

    /**
     * 按**完整路径**（含查询串）找菜单节点，找不到再退回基路径。
     *
     * ⚠ 为什么需要它：`nodeByPath` 会把基路径也登记成 key，而同一路由的多个参数入口
     * （`/ces?x=8`、`/ces?x=66&y=1`）基路径都是 `/ces` —— **先到先得**，
     * 后写入的那条永远查不到。直接用它判断"点的是哪个菜单项"，
     * 就会表现为「点 test002 却高亮/标题成 test001」（2026-12-08 修）。
     *
     * 顺序不能反：**先精确匹配完整路径**，命中就用它；只有精确不到（手输 `/ces`、
     * 路由不带参数）时才退回基路径。这样同路由多参数各归各位，同时保留兜底能力。
     */
    nodeOfFullPath(state): (raw: string) => MenuNode | undefined {
      return (raw: string) => {
        if (!raw) return undefined
        const exact = state.nodeByPath[raw]
        if (exact) return exact
        return state.nodeByPath[pathOnly(raw)]
      }
    },

    /**
     * 「属于某个侧边栏模块」的路径集合。
     *
     * 除了菜单自身的 ``path``，还要算上**启用顶栏模块的落地路径**
     * （``topbarHomePath`` = 所属顶栏组第一个可跳转项，以及分组节点的 ``defaultPath``）：
     * 这些路径可能只存在于顶栏组里、侧边栏菜单树上没有，但侧边栏点进去的正是它们。
     * 标签是否该开、标签收敛白名单都以这个集合为准，避免「刚开的标签刷新后又被删」。
     */
    modulePaths(state): Set<string> {
      const paths = new Set<string>()
      const add = (raw?: string) => {
        const base = (raw || '').split('?')[0]
        if (base) paths.add(base)
      }
      const walk = (nodes: MenuNode[]) => {
        nodes.forEach((node) => {
          add(node.path)
          add(node.topbarHomePath)
          add(node.defaultPath)
          if (node.children?.length) walk(node.children)
        })
      }
      walk(state.menus)
      return paths
    },

    nodeById(state): Record<string, MenuNode> {
      const map: Record<string, MenuNode> = {}
      const walk = (nodes: MenuNode[]) => {
        nodes.forEach((node) => {
          map[node.id] = node
          if (node.children?.length) walk(node.children)
        })
      }
      walk(state.menus)
      return map
    },

    /**
     * 当前企业菜单树里的**全部叶子/节点**（扁平数组，含子级）。
     *
     * `state.menus` 是后端按**登录态企业**下发的，所以这里天然只含本企业数据 ——
     * 跨企业隔离在数据源层面就保证了，调用方不用再过滤。
     *
     * 用途：新增菜单时判断"同一路由是否已有未启用顶栏的菜单项"。
     */
    flatMenus(state): MenuNode[] {
      const out: MenuNode[] = []
      const walk = (nodes: MenuNode[]) => {
        nodes.forEach((node) => {
          out.push(node)
          if (node.children?.length) walk(node.children)
        })
      }
      walk(state.menus)
      return out
    },

    /** 该路径是否被「角色可见菜单」挡住（用于路由守卫拦直接输 URL） */
    isBlocked(state) {
      return (path: string) => state.roleScope.blockedPaths.includes(path)
    },

    /** 一个可跳转菜单都没有（角色配空 / 绑定的菜单全被删） */
    noVisibleMenu(state): boolean {
      return state.loaded && state.menus.length === 0
    },

    /** 两条通道合并后的顶栏列表（顶栏管理页 / 统计用） */
    topbarList(state): Topbar[] {
      return SCOPES.flatMap((key) => Object.values(state.channels[key].topbars))
    },
  },

  actions: {
    /**
     * 拉取菜单 / 顶栏 / 权限。
     *
     * `force=true` 会无视「已加载」标记重新请求（改完菜单、切换企业都要用它）。
     * 并发安全：每次调用领一个序号，只有序号仍是「最新」的响应才允许写回 store，
     * 因此快速连续切换企业时，先发出、后返回的旧响应会被直接丢弃，不会把列表打回旧企业。
     */
    async load(force = false) {
      if (this.loaded && !force) return
      const seq = ++bootstrapSeq
      const res = await fetchBootstrap()
      if (seq !== bootstrapSeq) return
      if (res.code !== 200 || !res.data) {
        throw new Error(res.msg || '初始化失败')
      }
      this.menus = res.data.menus || []
      // 先按「本次响应对应的企业」裁一遍顶栏项，再落到 store：
      // 系统组里可能寄居各企业的自定义项，兜住旧缓存/旧响应的串数据
      const seenEnterprise = (res.data.user?.enterpriseId || '').trim()
      this.channels = pruneChannelsByEnterprise(
        normalizeChannels(res.data.channels),
        seenEnterprise,
      )
      // 不兜底 /dashboard：角色把首页过滤掉时，跳过去只会撞 403
      this.defaultPath = res.data.defaultPath || ''
      const scope = res.data.roleScope
      this.roleScope = {
        restricted: !!scope?.restricted,
        roleId: scope?.roleId || '',
        roleName: scope?.roleName || '',
        menuCount: scope?.menuCount || 0,
        blockedPaths: scope?.blockedPaths || [],
      }
      this.loaded = true
      // 每次重新 bootstrap 都算一次「菜单配置版本」变化（保存菜单/顶栏会 force 重拉）
      this.menuVersion += 1

      // 顶栏/菜单配置变了以后，已打开的标签页要和新的菜单树对齐：
      // 路径已经不存在于任何菜单的标签直接移除；当前激活的那个被移除时，
      // 记下回落路径交给 AppLayout 跳转（store 里不碰 router）。
      const fallback = useTabsStore().reconcile(this.validTabPaths())
      this.tabsFallbackPath = fallback ? this.defaultPath || '/dashboard' : ''

      const nextEnterprise = res.data.user?.enterpriseId || ''
      if (nextEnterprise !== this.enterpriseId) {
        // 企业变了 => 所有缓存页面里的旧数据都作废
        this.enterpriseId = nextEnterprise
        this.dataVersion += 1
      }

      useUserStore().applyBootstrap(res.data.user, res.data.permissions)
    },

    /** 节点属于哪条通道（系统/自定义） */
    scopeOf(path: string): MenuScope | '' {
      return this.nodeByPath[path]?.scope || ''
    },

    /**
     * 「当前仍有效的标签路径」白名单。
     *
     * 只认**当前菜单树里存在的页面路径**：菜单被删、模块落地路径被顶栏组改掉之后，
     * 旧路径就不再属于任何模块，对应的标签应当自动消失（见 tabs.reconcile）。
     * 顶栏项自身的路径不在这里 —— 顶栏点击不产生标签（见 AppTopbar）。
     */
    validTabPaths(): string[] {
      return [...this.modulePaths]
    },

    /** 某路径命中的顶栏 id（页面**自身**的绑定；模块级解析见 `topbarOf`） */
    topbarIdOf(path: string): string {
      return this.nodeByPath[path]?.topbarId || ''
    },

    /**
     * 当前路径应该显示的顶栏（「侧边栏模块驱动顶栏」的唯一入口）。
     *
     * 解析顺序：
     *
     *  1. **页面自己绑了顶栏组** → 直接用它（模块落地页、系统菜单，常态）；
     *  2. 否则沿祖先链找「子树里有绑定顶栏组」的模块，并且该组的导航项**覆盖当前路径**
     *     （组里存在可跳转项，其路径就是当前页面）；
     *  3. 仍然没有 → **顶栏组的导航项里有人指向当前路径就用它**：这一条专门兜住
     *     「通过顶栏访问、但页面上没有菜单节点」的情况（路径写错 / 页面已下线 → 404），
     *     保证凡是从顶栏点得进去的页面，顶栏不会因为拿不到菜单节点而整条消失。
     *
     * 为什么要第 2 步：顶栏是**模块级**的。绑定挂在模块落地页（如「表单示例」）上，
     * 而模块内其它页面（表格示例 / 三级页面 / 库存报表）自身没有绑定——只认精确节点的话，
     * 从顶栏点进去这些页面，`v-if` 会直接判定 false，整条顶栏被卸载，用户看到的就是
     * 「点了顶栏，顶栏反而消失了」。
     *
     * 同时保留三条边界：
     *  · 「覆盖当前路径」这个条件保证不会给组外页面（如系统管理下的用户管理）
     *    凭空加一条与它无关的导航；
     *  · 没启用 / 没绑定 / 顶栏组里一个导航项都没有 → undefined，顶栏区域整块不渲染；
     *  · 不做「同通道第一个」兜底 —— 不同模块的顶栏内容互不复用；
     *  · 系统菜单与自定义菜单各查自己的通道桶。
     */
    topbarOf(path: string): Topbar | undefined {
      const node = this.nodeByPath[path]
      if (!node) {
        // 没有菜单节点（顶栏承载的页面 / 404 / 手输路径）：只有「顶栏项自己指向这里」
        // 时才认。多个组都包含同一路径时，由 topbarByItemPath 结合「当前模块」消歧。
        return this.topbarByItemPath(path)
      }

      const own = this.boundTopbarOf(node)
      if (own) return own

      const coversPath = (bar: Topbar) => jumpablePaths(bar.items || []).some((item) => pathOnly(item) === path)

      let cursor: MenuNode | undefined = node.parentId ? this.nodeById[node.parentId] : undefined
      while (cursor) {
        const hit = this.firstBoundTopbarInSubtree(cursor)
        if (hit && coversPath(hit)) return hit
        cursor = cursor.parentId ? this.nodeById[cursor.parentId] : undefined
      }

      // 页面在菜单树里、但自己没绑定 → 先看**顶栏组的导航项有没有指向它**。
      //
      // 为什么必须有这一步（2026-12-08 二次复现的 bug）：
      //   同一路径可以既是「未启用顶栏的侧边栏菜单」，又是某个顶栏组的导航项
      //   （`/test` 既是侧边栏菜单 `test`，又是顶栏项 `ces` / `test01` / `test02`）。
      //   从顶栏点进这类页面时，如果直接按「没绑就整块不渲染」处理，
      //   用户看到的就是「点一下顶栏，顶栏整条消失」——顶栏项自己指向的页面居然撑不起顶栏。
      //
      //   `topbarByItemPath` 会命中真正包含该路径的组；多个组共享同一路径时
      //   优先取当前模块绑定的那个（消歧逻辑在它内部）。
      //
      // 仍然保留原设计边界：**没有任何顶栏组包含该路径**时返回 undefined ——
      // 不能让一个没启用顶栏的模块凭空冒出别人的顶栏。
      const byItem = this.topbarByItemPath(path)
      if (byItem) return byItem
      return undefined
    },

    /** 所有「导航项里有该路径」的顶栏组（1:n 共享后可能不止一个） */
    topbarsByItemPath(path: string): Topbar[] {
      if (!path) return []
      const hits: Topbar[] = []
      for (const key of SCOPES) {
        const bars = this.channels[key].topbars || {}
        for (const bar of Object.values(bars)) {
          if (!bar?.items?.length) continue
          if (jumpablePaths(bar.items).some((item) => pathOnly(item) === path)) hits.push(bar)
        }
      }
      return hits
    },

    /**
     * 某个顶栏组里的导航项是否指向该路径（按路径比较，忽略查询串）。
     *
     * 多个组都包含同一路径时（共享组 / 跨模块入口），优先取**当前模块**绑定的那个组：
     * 否则「示例导航」和「报表导航」都含 `/report/sales` 时会随机显示其中一条，
     * 表现为顶栏「错位」到别的模块。
     */
    topbarByItemPath(path: string): Topbar | undefined {
      const hits = this.topbarsByItemPath(path)
      if (hits.length <= 1) return hits[0]
      const ctxNode = this.nodeByPath[this.moduleContextPath]
      const ctxBar = ctxNode ? this.boundTopbarOf(ctxNode) : undefined
      if (ctxBar && hits.some((bar) => bar.id === ctxBar.id)) return ctxBar
      return hits[0]
    },

    /**
     * 该节点是否为「顶栏模块根」：子树里绑了顶栏组，**且组内导航项覆盖了子树里的全部页面**。
     *
     * 满足时说明「这个模块的页面导航已经全部交给顶栏」，侧边栏就不再重复列出页面，
     * 只保留一个模块入口（见 layouts/SidebarItem.vue）。只要有页面没被顶栏覆盖，
     * 就返回 false —— 否则那个页面会从侧边栏消失、顶栏里又没有，变成「无处可达」。
     */
    isTopbarModule(node: MenuNode): boolean {
      // 自身绑定了顶栏组 = 模块入口：模块内的页面全在顶栏组里，侧边栏只出这一个入口
      if (this.boundTopbarOf(node)) return true
      // 兼容「分组没绑、页面挂在子菜单上」的旧结构：子树里有绑定且覆盖了全部页面才算模块
      if (!node.children?.length) return false
      const bar = this.firstBoundTopbarInSubtree(node)
      if (!bar) return false
      const covered = new Set(jumpablePaths(bar.items || []).map(pathOnly))
      const pages: string[] = []
      const walk = (current: MenuNode) => {
        if (current.children?.length) {
          current.children.forEach(walk)
          return
        }
        if (current.path && !current.external) pages.push(pathOnly(current.path))
      }
      walk(node)
      return pages.length > 0 && pages.every((page) => covered.has(page))
    },

    /**
     * 当前页所属的「顶栏模块根」（侧边栏据此高亮模块）。
     *
     * 两种来源：
     *  1. 页面在菜单树里 → 沿父链找绑定了顶栏组的模块入口；
     *  2. 页面只由顶栏项承载（菜单树里没有这个节点）→ 找「覆盖该路径的顶栏组」，
     *     再回查侧边栏里绑定这个组的模块入口。
     */
    moduleRootOf(path: string): MenuNode | undefined {
      const node = this.nodeByPath[path]
      if (node) {
        // 页面在菜单树里：只认它自己的祖先链。找不到 = 这个模块没启用顶栏，
        // 不能再用「哪个组恰好包含这个路径」去反推模块，否则一个被解绑的模块
        // 会因为路径仍出现在别人的顶栏里，被算成别人的模块（高亮串台）。
        let cursor: MenuNode | undefined = node
        while (cursor) {
          if (this.isTopbarModule(cursor)) return cursor
          cursor = cursor.parentId ? this.nodeById[cursor.parentId] : undefined
        }
        return undefined
      }
      // 页面只由顶栏项承载（菜单树里没有这个节点）：
      // 1:n 时同一组可能被多个模块共用，先看「当前模块」的顶栏是否覆盖这个路径 ——
      // 「从哪个模块进来的」是唯一确定的归属依据。
      const ctxNode = this.nodeByPath[this.moduleContextPath]
      if (ctxNode) {
        const ctxBar = this.boundTopbarOf(ctxNode)
          || (this.isTopbarModule(ctxNode) ? this.firstBoundTopbarInSubtree(ctxNode) : undefined)
        if (ctxBar && jumpablePaths(ctxBar.items || []).some((item) => pathOnly(item) === path)) {
          return ctxNode
        }
      }
      // 没有上下文（首屏直链）：覆盖该路径的组只被一个模块引用时才能确定
      const bar = this.topbarByItemPath(path)
      return bar ? this.moduleMenuOf(bar.id) : undefined
    },

    /**
     * 不依赖「当前模块上下文」的模块归属（顶栏点击后判断是否跨模块用）。
     *
     * 只有「唯一确定」时才返回：页面在菜单树里按祖先链；否则要求
     * 「只有一个组包含该路径」且「该组只被一个模块引用」，有歧义就返回 undefined。
     */
    stableModuleRootOf(path: string): MenuNode | undefined {
      const node = this.nodeByPath[path]
      if (node) {
        let cursor: MenuNode | undefined = node
        while (cursor) {
          if (this.isTopbarModule(cursor)) return cursor
          cursor = cursor.parentId ? this.nodeById[cursor.parentId] : undefined
        }
        return undefined
      }
      const hits = this.topbarsByItemPath(path)
      if (hits.length !== 1) return undefined
      const owners = this.moduleMenusOf(hits[0].id)
      return owners.length === 1 ? owners[0] : undefined
    },

    /** 侧边栏里绑定了该顶栏组的**全部**模块入口（1:n：同一组可被多个模块共用） */
    moduleMenusOf(topbarId: string): MenuNode[] {
      if (!topbarId) return []
      const matches: MenuNode[] = []
      const walk = (nodes: MenuNode[]) => {
        nodes.forEach((node) => {
          if (node.topbarEnabled && node.topbarId === topbarId) matches.push(node)
          if (node.children?.length) walk(node.children)
        })
      }
      walk(this.menus)
      return matches.sort((a, b) => a.level - b.level || a.sort - b.sort)
    },

    /** 该顶栏组「当前模块」的入口（没有上下文时取层级最高、排序最前的） */
    moduleMenuOf(topbarId: string): MenuNode | undefined {
      const owners = this.moduleMenusOf(topbarId)
      if (!owners.length) return undefined
      const ctxNode = this.nodeByPath[this.moduleContextPath]
      const preferred = ctxNode ? owners.find((node) => node.id === ctxNode.id) : undefined
      return preferred || owners[0]
    },

    /** 当前顶栏里指向该路径的导航项（路径是纯路径，直接精确匹配） */
    topbarItemOf(path: string): TopbarItem | undefined {
      const target = pathOnly(path)
      const bar = this.topbarOf(target)
      if (!bar) return undefined
      return this._findTopbarItem(bar.items || [], target)
    },

    /**
     * **该路径是否对应一个「已配置的页面」**（菜单节点或顶栏导航项）。
     *
     * 用途：`/files/*` 下的路由由组件直接渲染，但「这个文件域」是否真实存在，
     * 必须看有没有人配置过它：
     *
     * * 存在菜单节点 `path === 路径`（如 `/files/personal`），或
     * * 存在顶栏导航项 `path === 路径`（如顶栏「个人文件」）。
     *
     * 满足才认为「有对应页面」，否则按 404 处理 —— 不允许改地址栏凭空进入某个文件域。
     * **路径是唯一身份**（菜单路径不允许 `?`），所以这里只做纯路径精确比较，
     * 查询串完全不参与（`/files/personal?x=1` 与 `/files/personal` 视为同一页面）。
     */
    pageRegistered(path: string): boolean {
      const target = pathOnly((path || '').trim())
      if (!target) return false
      // 菜单节点：`nodeByPath` 的键就是纯路径
      if (this.nodeByPath[target]) return true
      // 顶栏导航项：所有顶栏组里按路径精确查找
      return !!this.topbarItemOfExact(target)
    },

    /** 在所有顶栏组里按**纯路径**精确查导航项（路径是唯一身份，不再有查询串维度） */
    topbarItemOfExact(path: string): TopbarItem | undefined {
      const exact = pathOnly((path || '').trim())
      if (!exact) return undefined
      const walk = (items: TopbarItem[] | undefined): TopbarItem | undefined => {
        for (const item of items || []) {
          if (pathOnly(item.path || '') === exact) return item
          const hit = walk(item.children)
          if (hit) return hit
        }
        return undefined
      }
      for (const channel of Object.values(this.channels || {})) {
        for (const bar of Object.values(channel?.topbars || {})) {
          const hit = walk(bar?.items)
          if (hit) return hit
        }
      }
      return undefined
    },

    /**
     * 在**所有顶栏组**里找该路径的**视图标识**（`component`）。
     *
     * 与 `topbarItemOfExact` 的区别：那个返回**第一个**同路径项（可能没配视图），
     * 这个只认**配了视图**的项 —— 因为调用方要的是"这张页面该渲染什么"。
     *
     * 典型场景（2026-12-08 修的 bug）：顶栏里已经有 `/test` 且配了 `demo-form`，
     * 侧边栏新建菜单时填 `/test?`，应该自动带出 `demo-form`。
     * 但 `/test` 不在菜单表、不在页面白名单里，视图只存在于顶栏项 ——
     * 只查前两者就会显示「默认占位页」。
     *
     * 路径按**路径部分**归一（`pathOnly`），所以 `/test?` 能命中 `/test`、`/test?x=2`；
     * 不同基础路径互不影响。
     */
    topbarComponentOf(path: string): string {
      const exact = pathOnly((path || '').trim())
      if (!exact) return ''
      const walk = (items: TopbarItem[] | undefined): string => {
        for (const item of items || []) {
          if (pathOnly(item.path || '') === exact) {
            const comp = (item.component || '').trim()
            if (comp) return comp
          }
          const hit = walk(item.children)
          if (hit) return hit
        }
        return ''
      }
      for (const channel of Object.values(this.channels || {})) {
        for (const bar of Object.values(channel?.topbars || {})) {
          const hit = walk(bar?.items)
          if (hit) return hit
        }
      }
      return ''
    },

    /** 节点**自身**启用并绑定的顶栏组（空顶栏组等同于没配顶栏） */
    boundTopbarOf(node: MenuNode): Topbar | undefined {
      if (!node.topbarEnabled || !node.topbarId) return undefined
      const bar = this.channels[node.scope]?.topbars?.[node.topbarId]
      // 空顶栏组等同于「没配顶栏」：渲染一条只有标题的空条没有意义
      return bar && bar.items?.length ? bar : undefined
    },

    /** 子树里第一个「启用并绑定顶栏组」的菜单（模块级顶栏解析用，深度优先） */
    firstBoundTopbarInSubtree(node: MenuNode): Topbar | undefined {
      const own = this.boundTopbarOf(node)
      if (own) return own
      for (const child of node.children || []) {
        const hit = this.firstBoundTopbarInSubtree(child)
        if (hit) return hit
      }
      return undefined
    },

    /**
     * 该模块的落地页（侧边栏点击后跳哪里）。
     *
     * 规则（第 58 轮统一口径）：
     *  1. 模块**自己配置的路由路径**（`node.path`）优先 —— 它就是「默认路由」，
     *     后端保存时已保证它必须落在所绑顶栏组的导航项里，跳过去顶栏一定有对应项可高亮；
     *  2. 只有 `node.path` 为空 / 不在组内（历史脏数据）才退回**组首项**；
     *  3. 未启用顶栏 → 后端算好的 `defaultPath` → 菜单自身路径。
     *
     * 注意不要把顺序反过来：无条件用组首项会把「模块配了非首项」的配置吃掉，
     * 表现为「点 A 模块却进了 B 页面」——这正是侧边栏与顶栏映射串台的直接原因。
     */
    landingPathOf(path: string): string {
      const node = this.nodeByPath[path]
      if (!node) return path
      // 模块根（分组）自己不绑顶栏，落地页取「模块顶栏组的第一项」
      const bar = this.boundTopbarOf(node)
        || (this.isTopbarModule(node) ? this.firstBoundTopbarInSubtree(node) : undefined)
      if (bar) {
        const paths = jumpablePaths(bar.items || []).map(pathOnly)
        if (node.path && paths.includes(pathOnly(node.path))) return node.path
        const first = firstJumpablePath(bar.items || [])
        return first || node.defaultPath || node.path || ''
      }
      return node.defaultPath || node.path || ''
    },

    /** 按 id 跨通道查找顶栏（预览抽屉、占位页展示名称用） */
    topbarById(id: string): Topbar | undefined {
      if (!id) return undefined
      for (const key of SCOPES) {
        const hit = this.channels[key].topbars[id]
        if (hit) return hit
      }
      return undefined
    },

    /**
     * 该页面最终用哪张**视图**渲染（视图标识的唯一解析入口）。
     *
     * 优先级：**当前顶栏里命中该路径的导航项** → 菜单自己的 `component` → 空（占位页）。
     *
     * 为什么导航项优先：视图标识存在 `TopBarItem.component` 上，是「顶栏配置」的一部分，
     * 管理员在顶栏组弹窗里改的就是它；菜单（尤其系统菜单）是只读的，不该为了改视图去动菜单。
     * **路径即身份**：菜单 / 顶栏项路径不允许携带 `?`，所以这里按纯路径精确匹配，
     * 查询串（页面内功能参数）不参与判定。
     */
    viewOf(fullPath: string): string {
      const path = pathOnly((fullPath || '').trim())
      const bar = this.topbarOf(path)
      const item = bar ? this._findTopbarItem(bar.items || [], path) : undefined
      return item?.component || this.nodeByPath[path]?.component || ''
    },

    /** 在导航项树里找命中该路径的那一项（纯路径精确匹配） */
    _findTopbarItem(nodes: TopbarItem[], path: string): TopbarItem | undefined {
      const target = pathOnly(path)
      const walk = (list: TopbarItem[]) => {
        for (const item of list || []) {
          if (item.path && pathOnly(item.path) === target) return item
          const hit = walk(item.children || [])
          if (hit) return hit
        }
        return undefined
      }
      return walk(nodes)
    },

    /**
     * 面包屑（父级链）：侧边栏菜单链 → 顶栏项所属模块 + 顶栏项标题 → 空。
     *
     * 头部那行文本已经改成**只显示一个名字**（见 `AppHeader.pageLabel`），
     * 这个方法保留给「以后需要完整层级」的场景，不再参与头部渲染。
     */
    breadcrumbOf(path: string): string[] {
      const node = this.nodeByPath[path]
      if (!node) {
        const title = this.topbarItemTitleOf(path)
        if (!title) return []
        const owner = this.topbarOwnerModuleOf(path)
        return owner && owner !== title ? [owner, title] : [title]
      }
      const chain: string[] = [node.name]
      let cursor = node
      while (cursor.parentId && this.nodeById[cursor.parentId]) {
        cursor = this.nodeById[cursor.parentId]
        chain.unshift(cursor.name)
      }
      return chain
    },

    /**
     * 某个路径在**顶栏导航项**里的标题（没有命中返回空串）。
     *
     * 顶栏优先于菜单：同一路径既可能是侧边栏菜单项、也可能是顶栏里的某一项
     * （例如 `/files/personal` 两者都有），而头部只显示一个名字，
     * 口径统一走「当前生效的顶栏里那一项」，这样在顶栏之间切换时文字才能准确跟随。
     *
     * 找不到当前顶栏时再扫全部顶栏组（兜住「页面没有绑定顶栏、但被顶栏项指向」的情况）。
     */
    topbarItemTitleOf(path: string): string {
      const target = pathOnly(path)
      const full = (path || '').trim()
      const walk = (items: TopbarItem[] | undefined): string => {
        // ① 先按**完整路径**精确找（能区分同路由的不同参数入口）
        if (full) {
          for (const item of items || []) {
            if (item.path && item.path === full) return item.title || ''
            const hit = walk(item.children)
            if (hit) return hit
          }
        }
        // ② 再按路径部分退让（参数不同也认，保持原有宽松口径）
        for (const item of items || []) {
          if (item.path && pathOnly(item.path) === target) return item.title || ''
          const hit = walk(item.children)
          if (hit) return hit
        }
        return ''
      }
      const active = this.topbarOf(target)
      if (active) {
        const title = walk(active.items)
        if (title) return title
      }
      const seen = new Set<string>()
      for (const channel of Object.values(this.channels || {})) {
        for (const [id, bar] of Object.entries(channel?.topbars || {})) {
          if (seen.has(id)) continue
          seen.add(id)
          const title = walk(bar?.items)
          if (title) return title
        }
      }
      return ''
    },

    /**
     * 头部那行文本的**模块级兜底名**：当前页面没有顶栏项命中时用。
     *
     * 口径 = 当前侧边栏菜单项的名字（`/system/user` → 「用户管理」）；
     * 顶栏页面（如 `/test`，侧边栏无节点）退回它所属顶栏组的模块菜单名，
     * 都查不到再由调用方用 `meta.title` 兜底。
     */
    moduleLabelOf(path: string): string {
      // 先按**完整路径**精确找（同路由多参数才分得清），找不到再退回基路径
      const nodeName = this.nodeOfFullPath(path)?.name
      if (nodeName) return nodeName
      return this.topbarOwnerModuleOf(path)
    },

    /**
     * 标签栏上方那行标题（`AppHeader` 用）—— **按顶栏绑定状态决定取谁**（2026-12-08 需求）：
     *
     *  - 当前侧边栏菜单项**未启用顶栏 / 没绑到顶栏项** → 显示**侧边栏菜单名**；
     *  - 该菜单项**已启用并绑定顶栏** → 显示**对应顶栏导航项的名字**；
     *  - 两者都查不到（404 / 手输）→ 返回空串，由调用方用 `meta.title` 兜底。
     *
     * 为什么不能"先查顶栏再查菜单"：未启用顶栏的页面若恰好与某个顶栏项同路径，
     * 旧逻辑会优先显示顶栏项的名字，用户看到的就不是自己所点的菜单了。
     *
     * 全程按**完整路径**：同一路由的多个参数入口（`/ces?x=8`、`/ces?x=66&y=1`）
     * 必须各自显示自己的名字，不能因为基路径相同就串。
     */
    headerTitleOf(path: string): string {
      const full = (path || '').trim()
      if (!full) return ''
      const node = this.nodeOfFullPath(full)

      // ① 菜单项启用了顶栏并确实绑了组 → 用顶栏里命中当前页的那一项
      if (node?.topbarEnabled && node.topbarId) {
        const itemTitle = this.topbarItemTitleOf(full)
        if (itemTitle) return itemTitle
        // 绑了组但组里没有指向当前页的项（顶栏组的落地页等）→ 退回菜单名，别显示空白
        return node.name || ''
      }

      // ② 未启用顶栏（或压根不是菜单节点）→ 侧边栏菜单名
      if (node?.name) return node.name

      // ③ 不是菜单节点：可能是顶栏承载的页面（侧边栏里没有对应项）
      return this.topbarItemTitleOf(full)
    },

    /** 顶栏页面所属的「模块」名（侧边栏里绑定该顶栏组的菜单名），查不到返回空串 */
    topbarOwnerModuleOf(path: string): string {
      const bar = this.topbarOf(pathOnly(path))
      if (!bar?.id) return ''
      const owner = this.menus.find((node) => node.topbarId === bar.id && pathOnly(node.path) !== pathOnly(path))
      return owner?.name || ''
    },

    /**
     * 页面标题（页签 / 文档标题用）。
     *
     * ⚠ 必须用 `nodeOfFullPath`（**先精确匹配完整路径**再退基路径）：
     * 同一路由的多个参数入口（`/ces?x=8`、`/ces?x=66&y=1`）基路径都是 `/ces`，
     * 直接用 `nodeByPath[path]` 会因"基路径先到先得"而永远拿到第一条 ——
     * 点 test002 页签显示 test001 就是这个原因（2026-12-08 修）。
     */
    titleOf(path: string): string {
      return this.nodeOfFullPath(path)?.name || this.topbarItemTitleOf(path)
    },

    /**
     * 标记「菜单数据整体作废」，让所有 keep-alive 页面下次显示时自行重拉。
     *
     * 切换企业时先调它再调 `load(true)`：即使后续请求失败（网络抖动），
     * 页面的版本号也已经对不上，重新进入时会再拉一次，而不是一直显示旧企业的列表。
     */
    invalidate() {
      this.loaded = false
      this.dataVersion += 1
    },

    clear() {
      this.menus = []
      this.channels = emptyChannels()
      this.defaultPath = ''
      this.roleScope = { restricted: false, roleId: '', roleName: '', menuCount: 0, blockedPaths: [] }
      this.loaded = false
      this.enterpriseId = ''
      this.sidebarActivePath = ''
      this.setModuleContext('')
      // 登出后缓存页面同样要失效（换账号登录可能落到另一家企业）
      this.dataVersion += 1
      this.menuVersion += 1
    },

    /** 记录「当前模块」（共享顶栏消歧 + 刷新恢复） */
    setModuleContext(path: string) {
      const next = path || ''
      if (this.moduleContextPath === next) return
      this.moduleContextPath = next
      try {
        if (next) sessionStorage.setItem(MODULE_CTX_KEY, next)
        else sessionStorage.removeItem(MODULE_CTX_KEY)
      } catch {
        // 隐私模式 / 无 storage：只保留内存态
      }
    },

    toggleSidebar() {
      this.sidebarCollapsed = !this.sidebarCollapsed
    },
  },
})
