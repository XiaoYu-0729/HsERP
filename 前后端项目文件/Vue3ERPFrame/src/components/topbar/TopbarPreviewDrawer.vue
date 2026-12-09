<template>
  <el-drawer v-model="visible" :title="`顶栏组：${topbar?.name || ''}`" size="460px" destroy-on-close>
    <template v-if="topbar">
      <el-descriptions :column="1" border size="small" class="meta">
        <el-descriptions-item label="名称">{{ topbar.name }}</el-descriptions-item>
        <el-descriptions-item label="编码">
          <span class="mono">{{ topbar.code }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="类型">
          <el-tag v-if="topbar.isSystem" size="small" type="warning" effect="plain">系统顶栏组（只读）</el-tag>
          <el-tag v-else size="small" effect="plain">自定义顶栏组</el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="导航项">
          {{ topbar.items.length }} 项 · 最高 {{ maxLevel }} 级
        </el-descriptions-item>
        <el-descriptions-item label="说明">{{ topbar.description || '—' }}</el-descriptions-item>
      </el-descriptions>

      <p class="section-title">包含的导航项</p>
      <p class="hint">
        顶栏项只做「页内切换」：点击不跳路由、不新增标签页。第一条可跳转项的路径即该模块的落地页（侧边栏点进来就是它）。
      </p>
      <div v-if="!topbar.items.length" class="empty">该顶栏组下还没有导航项</div>
      <ul v-else class="item-list">
        <li
          v-for="row in rows"
          :key="row.id || row.path || row.title"
          class="item"
          :class="{ landing: row.path && row.path === firstPath }"
          :style="{ marginLeft: (row.level - 1) * 16 + 'px' }"
        >
          <span class="level">L{{ row.level }}</span>
          <el-icon v-if="row.icon" class="icon"><component :is="normalizeIcon(row.icon)" /></el-icon>
          <div class="item-main">
            <strong>{{ row.title }}</strong>
            <span class="mono">{{ row.path || '分组节点（点击展开下级）' }}</span>
          </div>
          <el-tag v-if="row.path && row.path === firstPath" size="small" type="success" effect="plain">
            落地页
          </el-tag>
        </li>
      </ul>
    </template>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed } from 'vue'

import { firstJumpablePath } from '@/stores/menu'
import type { Topbar, TopbarItem } from '@/types'
import { normalizeIcon } from '@/utils/icons'

const props = defineProps<{ modelValue: boolean; topbar?: Topbar | null }>()
const emit = defineEmits<{ (e: 'update:modelValue', value: boolean): void }>()

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value),
})

/** 该顶栏组的落地页（第一项可跳转路径），与侧边栏跳转、后端 defaultPath 同一口径 */
const firstPath = computed(() => firstJumpablePath(props.topbar?.items || []))

/** 把导航项按层级拉平，逐行展示，层级用缩进 + L 徽标表达 */
const rows = computed(() => {
  const out: (TopbarItem & { level: number })[] = []
  const walk = (nodes: TopbarItem[], level: number) => {
    nodes.forEach((node) => {
      out.push({ ...node, level })
      if (node.children?.length) walk(node.children, level + 1)
    })
  }
  walk(props.topbar?.items || [], 1)
  return out
})

const maxLevel = computed(() => (rows.value.length ? Math.max(...rows.value.map((r) => r.level)) : 0))
</script>

<style scoped>
.meta {
  margin-bottom: 18px;
}

.section-title {
  font-size: 13px;
  font-weight: 600;
  margin: 0 0 10px;
  color: #334155;
}

.empty {
  padding: 22px;
  text-align: center;
  color: #94a3b8;
  font-size: 12px;
  border: 1px dashed var(--erp-border);
  border-radius: 8px;
}

.hint {
  margin: 0 0 10px;
  font-size: 11px;
  line-height: 1.6;
  color: #94a3b8;
}

/* 落地页那一行描个主色边，一眼看出「侧边栏点进来会停在谁身上」 */
.item.landing {
  border-color: rgba(37, 99, 235, 0.45);
  background: #f5f8ff;
}

.item-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--erp-border);
  border-radius: 8px;
  background: #fbfcfe;
}

.level {
  min-width: 24px;
  height: 20px;
  padding: 0 4px;
  border-radius: 4px;
  background: var(--erp-primary-light);
  color: var(--erp-primary-dark);
  font-size: 11px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.icon {
  color: var(--erp-primary);
}

.item-main {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
}

.item-main strong {
  font-size: 13px;
}

.item-main span {
  color: #94a3b8;
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
