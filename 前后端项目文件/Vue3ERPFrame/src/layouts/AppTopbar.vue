<template>
  <!--
    顶栏 = 当前侧边栏模块自己的横向导航。

    两条硬规则（与「侧边栏 / 顶栏联动」需求一致）：

    1. **顶栏跟随当前页面所属的侧边栏模块**：由父组件用 `menuStore.topbarOf(path)` 控制 v-if。
       页面自己绑了组就用它；没绑则由模块内「覆盖当前路径」的组接管 ——
       所以模块内点顶栏项跳转时顶栏保持显示、高亮跟着换，不会整条消失；
       模块没启用顶栏才整块不渲染（组件本身再兜一层空组）；
    2. **点击顶栏项 → 路由到该选项的对应页面**（`router.push` 到导航项路径），
       但**不动标签页**（不新增、不切换）—— 跳转由「抑制标记」告知路由守卫跳过
       `tabs.open`（见 stores/tabs.ts 的 suppressNextOpen）。
       站外链接项单独渲染成 <a target="_blank">，既不走 el-menu 也不影响当前标签页。
  -->
  <div v-if="topbar" class="app-topbar" data-topbar-id="app-topbar">
    <div class="topbar-label">
      <el-icon><Expand /></el-icon>
      <span>{{ topbar.name }}</span>
    </div>

    <el-menu
      v-if="internalItems.length"
      class="topbar-menu"
      mode="horizontal"
      :ellipsis="false"
      :default-active="activeKey"
      @select="onSelect"
      popper-class="app-topbar-popup"
    >
      <template v-for="item in internalItems" :key="itemKey(item)">
        <el-sub-menu v-if="hasChildren(item)" :index="indexOf(item)" class="topbar-node">
          <template #title>
            <el-icon v-if="item.icon" class="item-icon">
              <component :is="normalizeIcon(item.icon)" />
            </el-icon>
            <span>{{ item.title }}</span>
          </template>

          <template v-for="child in visibleChildren(item)" :key="itemKey(child)">
            <!-- 三级：二级项右侧再弹一层 -->
            <el-sub-menu v-if="hasChildren(child)" :index="indexOf(child)" class="topbar-node sub-level">
              <template #title>
                <el-icon v-if="child.icon" class="item-icon">
                  <component :is="normalizeIcon(child.icon)" />
                </el-icon>
                <span>{{ child.title }}</span>
              </template>
              <el-menu-item
                v-for="leaf in visibleChildren(child)"
                :key="itemKey(leaf)"
                :index="indexOf(leaf)"
                class="subitem"
                :data-topbar-item="leaf.title"
              >
                <el-icon v-if="leaf.icon" class="item-icon">
                  <component :is="normalizeIcon(leaf.icon)" />
                </el-icon>
                <span>{{ leaf.title }}</span>
              </el-menu-item>
            </el-sub-menu>

            <el-menu-item v-else :index="indexOf(child)" class="subitem" :data-topbar-item="child.title">
              <el-icon v-if="child.icon" class="item-icon">
                <component :is="normalizeIcon(child.icon)" />
              </el-icon>
              <span>{{ child.title }}</span>
            </el-menu-item>
          </template>
        </el-sub-menu>

        <el-menu-item v-else :index="indexOf(item)" class="topbar-item" :data-topbar-item="item.title">
          <el-icon v-if="item.icon" class="item-icon">
            <component :is="normalizeIcon(item.icon)" />
          </el-icon>
          <span>{{ item.title }}</span>
        </el-menu-item>
      </template>
    </el-menu>

    <!--
      站外链接项：唯一「真的会离开应用」的顶栏项。
      用普通 <a target="_blank">，既不走 el-menu 的 index，也不影响当前标签页。
    -->
    <a
      v-for="item in externalItems"
      :key="itemKey(item)"
      class="topbar-item external"
      :href="item.path"
      target="_blank"
      rel="noopener noreferrer"
      :data-topbar-item="item.title"
    >
      <el-icon v-if="item.icon" class="item-icon">
        <component :is="normalizeIcon(item.icon)" />
      </el-icon>
      <span>{{ item.title }}</span>
    </a>

    <div class="topbar-tip">点击跳转 · 不动标签</div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Expand } from '@element-plus/icons-vue'

import { firstJumpablePath, pathOnly, routeKey } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'
import type { Topbar, TopbarItem } from '@/types'
import { normalizeIcon } from '@/utils/icons'

const route = useRoute()
const router = useRouter()
const tabsStore = useTabsStore()

const props = defineProps<{ topbar?: Topbar }>()

/**
 * 顶栏数据由父组件（AppLayout）解析后传入：**唯一来源**，避免这里再算一次口径不一致。
 * 父组件已按「页面自身绑定 → 模块覆盖 → 顶栏项覆盖 → 异常页沿用」解析过，
 * 这里只负责渲染与高亮。
 */
const topbar = computed(() => props.topbar)

const isExternal = (path?: string) => /^https?:/i.test(path || '')

function hasChildren(item: TopbarItem): boolean {
  return !!item.children && item.children.length > 0
}

/** 能渲染的项：有 path（可执行动作）或 有子项（分组），死节点直接丢掉 */
function renderable(item: TopbarItem): boolean {
  return !!item.path || hasChildren(item)
}

const visibleItems = computed(() => (topbar.value?.items || []).filter(renderable))
/** 站内项走 el-menu（只负责高亮与事件）；站外项单独渲染成 <a> */
const internalItems = computed(() => visibleItems.value.filter((item) => !isExternal(item.path)))
const externalItems = computed(() => visibleItems.value.filter((item) => isExternal(item.path)))

function visibleChildren(item: TopbarItem): TopbarItem[] {
  return (item.children || []).filter(renderable)
}

/** 菜单项的稳定 key（同一份数据内唯一即可） */
function itemKey(item: TopbarItem): string {
  return item.id || `${item.title}|${item.path}`
}

/**
 * el-menu 的 index：只用来标识「点了哪一项」，**不是跳转地址**。
 * 跳转在 onSelect 里自己做（要顺带控制标签页），
 * index 用稳定 id，避开「两个项 path 相同 → 高亮串台」的老问题。
 */
function indexOf(item: TopbarItem): string {
  // 兜底键带上路径：同一路径下「仅参数不同」的多个项标题常常相同，
  // 只用标题会让 index 相撞 → 高亮/点击串到错误的项。
  return `topbar-item:${item.id || `${item.title}|${item.path || ''}`}`
}

/** index → 导航项（点击回调里按 index 反查） */
const itemByIndex = computed(() => {
  const map: Record<string, TopbarItem> = {}
  const walk = (nodes: TopbarItem[]) => {
    nodes.forEach((node) => {
      map[indexOf(node)] = node
      if (node.children?.length) walk(node.children)
    })
  }
  walk(visibleItems.value)
  return map
})

/**
 * 默认高亮项：进入模块时「顶栏第一项」就是该模块的落地页（后端 defaultPath 同口径），
 * 所以第一项默认亮起；若当前路径正好命中某一项（例如直接访问 /menu/topbar），
 * 就精确命中那一项，保持「地址即状态」的直觉。
 *
 * 点击后路由会变（onSelect 里 push），watch 随之重算高亮；点击时先就地改一次，
 * 保证同路径换查询串这种「watch 可能不触发」的场景也有即时反馈。
 */
/**
 * 计算当前高亮项。
 *
 * **只按路径部分匹配**：顶栏项路径可能带查询参数（供页面调接口），但参数
 * 不参与定位 —— 所以 `/files/personal?a=1` 与当前 `/files/personal` 视为同一项。
 * 不再按「参数个数打分」区分「同一页面的多个入口」（新规则下参数不再用于区分视图）。
 */
function computeActiveKey(): string {
  const items = internalItems.value
  if (!items.length) return ''

  // 1) **完整路径精确命中**（路径 + 归一化后的查询串）：
  //    同一路径可以有「仅参数不同」的多个顶栏项（`/a`、`/a?x=1`、`/a?x=1&y=2`），
  //    只比路径部分就分不出是哪一项 —— 以前会取第一个命中项，
  //    于是点第二个项时高亮不动、必须再点一次才亮（本 bug 的根因）。
  const current = routeKey(route.fullPath)
  const exactItems = Object.values(itemByIndex.value).filter(
    (node) => node.path && !isExternal(node.path) && routeKey(node.path) === current,
  )
  // 命中多个（配置里存在等价重复）时，优先取**原串也完全一致**的那个，保证稳定
  const exact =
    exactItems.find((node) => (node.path || '').trim() === route.fullPath.trim()) || exactItems[0]
  if (exact) return indexOf(exact)

  // 2) 退一步：同一**路径部分**的项（地址带了页面内部参数，如翻页 `?page=2`）。
  //    此时仍按完整路径优先：取查询串与当前地址「最接近」的那一项，
  //    而不是无条件取第一个 —— 这样在 `/a?x=1&y=2` 页面上换个页也还亮在对应项。
  const samePage = Object.values(itemByIndex.value).filter(
    (node) => node.path && !isExternal(node.path) && pathOnly(node.path) === pathOnly(route.path),
  )
  if (samePage.length) {
    const currentParams = new URLSearchParams(route.fullPath.split('?')[1] || '')
    let best = samePage.find((node) => pathOnly(node.path) === route.path)
    if (!best) {
      let bestScore = -1
      for (const node of samePage) {
        const params = new URLSearchParams((node.path || '').split('?')[1] || '')
        let score = 0
        let matched = true
        params.forEach((value, key) => {
          if (currentParams.get(key) !== value) matched = false
          else score += 1
        })
        if (matched && score > bestScore) {
          bestScore = score
          best = node
        }
      }
    }
    if (best) return indexOf(best)
  }

  // 3) 兜底：顶栏第一项（就是该模块的落地页）
  const first = firstJumpablePath(items)
  const hit = Object.values(itemByIndex.value).find(
    (node) => node.path && !isExternal(node.path) && pathOnly(node.path) === pathOnly(first),
  )
  return hit ? indexOf(hit) : ''
}

/**
 * 当前高亮项。
 *
 * 路由变化（侧边栏切换模块、顶栏项跳转）→ 按新地址重算；
 * 点击顶栏项时先就地改 activeKey，路由落地后 watch 再校准一次，两者口径一致。
 */
const activeKey = ref(computeActiveKey())

watch(
  () => [route.fullPath, topbar.value?.id] as const,
  () => {
    activeKey.value = computeActiveKey()
  },
)

/**
 * 点击顶栏项：**路由到该选项的对应页面，但不动标签页**（本轮口径）。
 *
 * * 站内项 → `router.push(导航项路径)`；跳转前把 `suppressNextOpen` 置真，
 *   路由守卫据此跳过 `tabs.open`（不新增、不切换标签）；
 * * 目标地址与当前一致（同路径换查询串、或重复点击）→ 只改高亮，不产生冗余导航；
 * * 站外项由模板里的 <a target="_blank"> 处理，不进这里。
 *
 * 跳转落地后顶栏按**新页面所属模块**重算（`topbarOf`）：同模块内保持同一条顶栏、
 * 高亮跟随当前项；跨模块就换成目标模块自己的组；目标模块没启用顶栏才整块消失。
 */
function onSelect(index: string) {
  const item = itemByIndex.value[index]
  if (!item) return
  activeKey.value = index

  const target = (item.path || '').trim()
  if (!target || isExternal(target)) return

  // **整条路径跳转**：`?` 后的参数原样带过去（它是页面接口扩展的参数来源），
  // 不再只跳 `?` 前的路径 —— 否则「仅参数不同」的多个顶栏项会跳到同一个地址，
  // 高亮也就分不出来（表现为要点两次才亮）。
  // 比较用 `routeKey`：参数顺序 / 重复写法不同但集合相同的地址视为同一目标，
  // 避免无意义的重复导航。
  if (routeKey(target) === routeKey(route.fullPath)) return

  tabsStore.suppressNextOpen = true
  router.push(target).catch(() => {
    // 导航被拦（守卫重定向到 403 / 冗余导航等）：标记清掉，别误吞下一次导航的标签
    tabsStore.suppressNextOpen = false
  })
}
</script>

<style scoped>
.app-topbar {
  display: flex;
  align-items: center;
  gap: 12px;
  height: var(--erp-topbar-h);
  padding: 0 14px;
  background: #fff;
  border-bottom: 1px solid var(--erp-border);
  overflow: visible;
}

.topbar-label {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: #64748b;
  padding-right: 12px;
  border-right: 1px solid var(--erp-border);
  flex-shrink: 0;
}

/*
 * el-menu 铺满剩余宽度，并抹掉它的默认底边框 / 背景。
 * 关键点：菜单行本身是 flex + align-items:center —— 一级项与「有子项的节点」都按行居中，
 * 不再依赖各项自己的 line-height / margin:auto 去凑垂直位置（那是两类项对不齐的根因）。
 */
.topbar-menu {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  height: 100%;
  border-bottom: none;
  background: transparent;
}

/*
 * 一级项：还原成原来的胶囊样式。
 * Element 默认是方角 + 底部下划线，且选中态文字色 = primary（蓝底蓝字会糊成一块），
 * 所以这里把选中态的文字强制设为白色，并去掉默认的下划线与背景色。
 *
 * 两类项（el-menu-item / el-sub-menu__title）用**完全相同的盒模型**：
 * 固定 30px 高、左右 12px 内边距、flex + align-items:center、line-height:1。
 * 高度写死 + flex 居中，文字多长、字号怎么变，内容都停在胶囊正中。
 */
.topbar-menu :deep(.el-menu-item),
.topbar-menu :deep(.el-sub-menu__title) {
  display: flex;
  align-items: center;
  height: 30px;
  line-height: 1;
  margin: 0 2px;
  padding: 0 12px;
  border-radius: 15px;
  border-bottom: none !important;
  font-size: 12.5px;
  color: #475569;
  transition: all 0.15s;
}

/*
 * 有子项的「节点项」：外层 el-sub-menu 也是行内 flex 子项，必须一起固定成 30px 高并居中，
 * 否则标题贴在容器顶部（Element 默认把它当 list-item），就会比一级项高出一截。
 */
.topbar-menu :deep(.el-sub-menu) {
  display: flex;
  align-items: center;
  height: 30px;
  margin: 0 2px;
  flex: none;
}

.topbar-menu :deep(.el-sub-menu__title) {
  margin: 0;
}

.topbar-menu :deep(.el-menu-item:hover),
.topbar-menu :deep(.el-sub-menu__title:hover) {
  background: #eef2ff !important;
  color: var(--erp-primary-dark) !important;
}

.topbar-menu :deep(.el-menu-item.is-active) {
  background: var(--erp-primary) !important;
  color: #fff !important;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.28);
}

/* 有子项命中时，父级标题也跟着高亮（与原实现一致） */
.topbar-menu :deep(.el-sub-menu.is-active > .el-sub-menu__title) {
  background: var(--erp-primary) !important;
  color: #fff !important;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.28);
}

/*
 * 图标：Element 会给菜单内的 .el-icon 固定 24px 宽（+5px 右外边距），
 * 图标本身只有 1em，多出来的空白会把文字整体右推 —— 这就是「水平方向没对齐」的来源。
 * 这里统一成 1em 方框、居中放图标，间距用 4px，和文字垂直中线对齐。
 * （下面这条同时覆盖站外链接 <a> 里的图标；菜单内那条靠 :deep 提高权重压过 Element）
 */
.item-icon,
.topbar-menu :deep(.item-icon) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1em;
  height: 1em;
  font-size: 13px;
  margin-right: 4px;
  flex: none;
}

/* 子项箭头：直接用 Element 自带的那一个（手写 caret 会重复渲染，把标题撑宽） */
.topbar-menu :deep(.el-sub-menu__icon-arrow) {
  position: static;
  margin: 0 0 0 4px;
  width: 1em;
  height: 1em;
  font-size: 11px;
  opacity: 0.75;
  flex: none;
}

/* 站外链接项：外观与一级项一致 */
.topbar-item.external {
  display: inline-flex;
  align-items: center;
  height: 30px;
  padding: 0 12px;
  border-radius: 15px;
  font-size: 12.5px;
  color: #475569;
  text-decoration: none;
  white-space: nowrap;
  transition: all 0.15s;
}

.topbar-item.external:hover {
  background: #eef2ff;
  color: var(--erp-primary-dark);
}

.topbar-tip {
  font-size: 11px;
  color: #b6c0d0;
  flex-shrink: 0;
}
</style>

<style>
/*
 * 下拉弹层（teleport 到 body，scoped 样式够不着）：
 * 还原成原来的白卡片 + 圆角 + 悬浮蓝底的二级/三级菜单。
 */
.app-topbar-popup.el-popper {
  padding: 0;
  border: 1px solid var(--erp-border);
  border-radius: 10px;
  box-shadow: 0 10px 24px rgba(15, 23, 42, 0.12);
}

.app-topbar-popup .el-menu--popup {
  min-width: 168px;
  padding: 6px;
  border-radius: 10px;
  box-shadow: none;
}

.app-topbar-popup .el-menu--popup .el-menu-item,
.app-topbar-popup .el-menu--popup .el-sub-menu__title {
  height: 32px;
  line-height: 32px;
  padding: 0 10px;
  border-radius: 6px;
  font-size: 12.5px;
  color: #475569;
}

.app-topbar-popup .el-menu--popup .el-menu-item:hover,
.app-topbar-popup .el-menu--popup .el-sub-menu__title:hover,
.app-topbar-popup .el-menu--popup .el-menu-item.is-active {
  background: #eef2ff;
  color: var(--erp-primary-dark);
}

/* 弹层内也统一图标盒模型（teleport 到 body，scoped 样式够不着） */
.app-topbar-popup .item-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1em;
  height: 1em;
  font-size: 13px;
  margin-right: 6px;
  flex: none;
}

/* 二级分组（再弹一层）的箭头：给右侧留出位置，避免文字压箭头 */
.app-topbar-popup .el-menu--popup .el-sub-menu__title {
  padding-right: 26px;
}

.app-topbar-popup .el-menu--popup .el-sub-menu__icon-arrow {
  right: 8px;
  margin-top: 0;
  font-size: 11px;
  width: 1em;
  height: 1em;
}
</style>
