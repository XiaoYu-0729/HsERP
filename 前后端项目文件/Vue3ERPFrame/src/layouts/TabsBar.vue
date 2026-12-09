<template>
  <div class="tabs-bar">
    <div class="tabs-scroll">
      <div
        v-for="tab in tabsStore.tabs"
        :key="tab.path"
        class="tab"
        :class="{ active: tab.path === tabsStore.activePath }"
        @click="go(tab.path)"
      >
        <el-icon v-if="tab.icon" class="tab-icon"><component :is="normalizeIcon(tab.icon)" /></el-icon>
        <span class="tab-title">{{ tab.title }}</span>
        <el-icon v-if="tab.closable" class="tab-close" @click.stop="close(tab.path)"><Close /></el-icon>
      </div>
      <span v-if="!tabsStore.tabs.length" class="tabs-empty">点击左侧菜单打开页面</span>
    </div>

    <div class="tabs-actions">
      <el-dropdown trigger="click" @command="onCommand">
        <el-button text size="small" :icon="ArrowDown">标签操作</el-button>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item command="others">关闭其他标签</el-dropdown-item>
            <el-dropdown-item command="all">关闭全部标签</el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </div>
  </div>
</template>

<script setup lang="ts">
import { watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowDown, Close } from '@element-plus/icons-vue'

import { useMenuStore } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'
import { normalizeIcon } from '@/utils/icons'

const route = useRoute()
const router = useRouter()
const tabsStore = useTabsStore()
const menuStore = useMenuStore()

/** 菜单改名后，已打开标签的标题跟着更新（不用等用户重新点一次） */
watch(
  () => menuStore.menus,
  () => {
    tabsStore.tabs.forEach((tab) => {
      const title = menuStore.titleOf(tab.path)
      if (title) tab.title = title
    })
    tabsStore.persist()
  },
  { deep: false },
)

function go(path: string) {
  // 标签 path 是**完整路径**（含查询串），比较也必须用 fullPath，
  // 否则 `/ces?x=8` 与当前 `/ces?x=66&y=1` 都被 `route.path`（`/ces`）判成"已在当前页"，点了不跳。
  if (path !== route.fullPath) router.push(path)
}

function close(path: string) {
  const next = tabsStore.close(path)
  if (next && next !== route.fullPath) {
    router.push(next)
  } else if (!next) {
    router.push(menuStore.defaultPath || '/no-menu')
  }
}

function onCommand(command: string) {
  if (command === 'others') {
    // 保留「当前激活标签」：顶栏跳转后 route 可能停在一个不在标签里的页面，
    // 这时以 store 的 activePath 为准（与标签高亮同一口径），别把激活标签误删
    tabsStore.closeOthers(tabsStore.activePath || route.path)
    return
  }
  if (command === 'all') {
    const next = tabsStore.closeAll()
    router.push(next || menuStore.defaultPath || '/no-menu')
  }
}
</script>

<style scoped>
.tabs-bar {
  display: flex;
  align-items: center;
  height: var(--erp-tabs-h);
  background: #fff;
  border-bottom: 1px solid var(--erp-border);
  padding: 0 8px 0 10px;
  gap: 8px;
}

.tabs-scroll {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 1;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: thin;
}

.tabs-scroll::-webkit-scrollbar {
  height: 4px;
}

.tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 8px 0 10px;
  border: 1px solid var(--erp-border);
  border-radius: 6px;
  background: #f8fafd;
  color: #4b5563;
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.15s;
  flex-shrink: 0;
}

.tab:hover {
  border-color: #c7d2fe;
  color: var(--erp-primary);
}

.tab.active {
  background: var(--erp-primary-light);
  border-color: #bfd3fb;
  color: var(--erp-primary-dark);
  font-weight: 500;
}

.tab-icon {
  font-size: 12px;
}

.tab-close {
  font-size: 11px;
  border-radius: 50%;
  padding: 1px;
  color: #94a3b8;
}

.tab-close:hover {
  background: rgba(37, 99, 235, 0.15);
  color: var(--erp-primary-dark);
}

.tabs-empty {
  font-size: 12px;
  color: #9aa5b8;
}

.tabs-actions {
  flex-shrink: 0;
}
</style>
