<template>
  <!-- 外部链接菜单：内嵌 iframe（面包屑/标签页仍在） -->
  <iframe v-if="externalUrl" :src="externalUrl" class="ext-frame" referrerpolicy="no-referrer" />

  <!-- 已注册组件：动态渲染。
       key 用 fullPath：同一路由的多个参数入口（`/ces?x=8` / `/ces?x=66&y=1`）
       若用 route.path 当 key 会共用同一个组件实例，切换时可能不重新取数。 -->
  <component :is="resolved" v-else-if="resolved" :key="route.fullPath" />

  <!-- 未注册组件但有菜单/导航项配置：占位页，提示去配置视图标识 -->
  <PlaceholderView v-else-if="node" :node="node" />

  <!-- 既没有菜单也没有组件：真 404（顶栏由 AppLayout 决定，异常页也会保留） -->
  <NotFoundView v-else />
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'

import { useMenuStore } from '@/stores/menu'
import { viewRegistry } from '@/views/registry'
import NotFoundView from '@/views/NotFoundView.vue'
import PlaceholderView from '@/views/demo/PlaceholderView.vue'

const route = useRoute()
const menuStore = useMenuStore()

/**
 * 当前页面命中的菜单节点（占位页标题、external 判断都靠它）。
 *
 * ⚠ 必须按**完整路径**查（`nodeOfFullPath`，精确优先再退基路径）：
 * `nodeByPath[route.path]` 里 `route.path` 不含查询串（`/ces`），
 * 而同一路由的多个参数入口（`/ces?x=8`、`/ces?x=66&y=1`）基路径都是 `/ces`，
 * 基路径索引"先到先得" → **打开 test002 却显示 test001 的标题**（2026-12-08 修）。
 */
const node = computed(() => menuStore.nodeOfFullPath(route.fullPath))

const externalUrl = computed(() => {
  const current = node.value
  return current && current.external && /^https?:\/\//i.test(current.path) ? current.path : ''
})

const resolved = shallowRef<any>(null)

watch(
  [() => route.fullPath, () => menuStore.loaded, () => menuStore.menus],
  () => {
    // 视图解析（与「顶栏组弹窗里的视图标识」同一口径）：
    // 当前顶栏里命中该地址的导航项 → 菜单自身的 component → 空（占位页）
    const view = menuStore.viewOf(route.fullPath)
    const loader = view ? viewRegistry[view] : undefined
    resolved.value = loader ? defineAsyncComponent(loader) : null
  },
  { immediate: true },
)
</script>

<style scoped>
.ext-frame {
  width: 100%;
  height: calc(100vh - var(--erp-header-h) - var(--erp-tabs-h) - var(--erp-topbar-h) - 32px);
  border: 1px solid var(--erp-border);
  border-radius: 8px;
  background: #fff;
}
</style>
