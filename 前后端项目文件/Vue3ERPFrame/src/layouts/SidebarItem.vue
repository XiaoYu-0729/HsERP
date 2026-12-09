<template>
  <!--
    顶栏模块根：模块内的页面导航已经全部交给顶栏（见 stores/menu.ts::isTopbarModule），
    侧边栏只保留「模块入口」这一项，点它进模块落地页（= 顶栏组第一项）。
    这样同一条路由不会在侧边栏和顶栏里各列一次。
  -->
  <el-menu-item v-if="isModuleEntry" :index="key" class="module-entry" @click="go">
    <el-icon><component :is="icon" /></el-icon>
    <template #title>
      <span class="label">{{ node.name }}</span>
    </template>
  </el-menu-item>

  <!-- 有子菜单：可以展开，同时点击标题也能跳到该菜单的默认路径 -->
  <el-sub-menu v-else-if="hasChildren" ref="subMenuRef" :index="key">
    <template #title>
      <el-icon><component :is="icon" /></el-icon>
      <span class="label" @click="go">{{ node.name }}</span>
    </template>
    <!-- 渲染 key 用后端给的唯一序号（system-1 / custom-1…），
         避免两条菜单 sort 相同时虚拟 DOM 复用错乱、点一个跳到另一个 -->
    <SidebarItem v-for="child in node.children" :key="child.orderKey || child.id" :node="child" />
  </el-sub-menu>

  <!-- 叶子菜单：跳转 + 交给 el-menu 处理高亮 -->
  <el-menu-item v-else :index="key" @click="go">
    <el-icon><component :is="icon" /></el-icon>
    <template #title>
      <span class="label">{{ node.name }}</span>
      <el-icon v-if="node.external" class="ext"><TopRight /></el-icon>
    </template>
  </el-menu-item>
</template>

<script setup lang="ts">
import { computed, inject, ref } from 'vue'
import { useRoute } from 'vue-router'

import { useMenuNav } from '@/composables/useMenuNav'
import { useMenuStore } from '@/stores/menu'
import type { MenuNode } from '@/types'
import { normalizeIcon } from '@/utils/icons'
import { SIDEBAR_OPEN_GROUP } from './sidebarContext'

const props = defineProps<{ node: MenuNode }>()

const { navigateToMenu, landingTargetOf } = useMenuNav()
const route = useRoute()
const menuStore = useMenuStore()

/** 父菜单的展开状态由 el-menu 持有，这里通过 ref 读它（el-sub-menu 暴露了 opened） */
const subMenuRef = ref<any>(null)
/** 展开分组（由 AppSidebar 提供）：递归层级里不用逐层传 props */
const openGroup = inject(SIDEBAR_OPEN_GROUP, () => {})

const hasChildren = computed(() => !!props.node.children?.length)
/** 模块内的页面全部由顶栏承载 → 侧边栏只渲染一个入口，不展开子项 */
const isModuleEntry = computed(() => menuStore.isTopbarModule(props.node))
const icon = computed(() => normalizeIcon(props.node.icon))
/** 分组节点没有 path，用 id 生成稳定的 index */
const key = computed(() => props.node.path || `group:${props.node.id}`)

/**
 * 点击菜单名称。
 *
 * 坑：父菜单那一行有两套点击语义互相打架 ——
 *   ① 名称上的 go() → 跳转；
 *   ② 点击继续冒泡到 el-sub-menu__title → el-menu 把分组 toggle 一次。
 * 于是「点父菜单」= 跳转 + 切换展开状态，两者叠加会出现：
 *   - 跳转目标正是当前页（不产生跳转）时，只剩 toggle → 明明已经展开，一点反而**收起**；
 *   - 跳转真的发生时，分组也跟着被切一次 → 看起来像「展开又立刻收缩、再点一次才好」。
 *
 * 处理：明确「一次点击只做一件事」——
 *   - 叶子：照旧跳转（冒泡给 el-menu-item 更新高亮）；
 *   - 父菜单已展开、且当前就停在它的落地页 → 这次点击的语义是「收起」，交给冒泡的 toggle；
 *   - 其它情况：阻止冒泡 + 幂等展开 + 跳转，点一次就稳定展开。
 */
function go(event: MouseEvent) {
  // 顶栏模块入口：没有子菜单可展开，点一下就是「跳模块落地页」
  if (isModuleEntry.value) {
    navigateToMenu(props.node)
    return
  }
  if (!hasChildren.value) {
    navigateToMenu(props.node)
    return
  }

  const target = landingTargetOf(props.node)
  const isOpen = !!subMenuRef.value?.opened
  if (isOpen && (!target || target === route.path)) return

  event.stopPropagation()
  openGroup(key.value)
  navigateToMenu(props.node)
}
</script>

<style scoped>
.label {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ext {
  font-size: 12px;
  opacity: 0.6;
}
</style>
