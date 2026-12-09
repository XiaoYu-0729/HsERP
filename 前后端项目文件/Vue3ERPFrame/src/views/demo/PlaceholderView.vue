<template>
  <div class="page">
    <div class="card placeholder-card">
      <div class="badge">
        <el-icon><Files /></el-icon>
      </div>
      <h2>{{ node?.name || '页面占位' }}</h2>
      <p class="desc">
        这个路由已经在菜单里注册成功，但还没有绑定前端视图组件。配置一个「视图标识」即可渲染真实页面。
      </p>

      <el-descriptions :column="2" border size="small" class="meta">
        <el-descriptions-item label="路由路径">
          <span class="mono">{{ node?.path || route.path }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="菜单层级">L{{ node?.level || 1 }}</el-descriptions-item>
        <el-descriptions-item label="视图标识">
          <span v-if="node?.component" class="mono">{{ node.component }}</span>
          <span v-else class="text-muted">未配置</span>
        </el-descriptions-item>
        <el-descriptions-item label="顶栏">
          <span v-if="node?.topbarId">{{ topbarName || node.topbarId }}</span>
          <span v-else class="text-muted">未启用</span>
        </el-descriptions-item>
        <el-descriptions-item label="菜单类型">{{ node?.typeLabel || '—' }}</el-descriptions-item>
        <el-descriptions-item label="排序">{{ node?.sort ?? '—' }}</el-descriptions-item>
      </el-descriptions>

      <div class="steps">
        <p class="steps-title">如何让它变成真实页面：</p>
        <ol>
          <li>在 <code>src/views/</code> 下新增一个 Vue 页面组件；</li>
          <li>在 <code>src/views/registry.ts</code> 注册一个 key，例如 <code>'report-sales'</code>；</li>
          <li>在「菜单管理」里把这个菜单的「视图标识」填成同一个 key。</li>
        </ol>
      </div>

      <div class="actions">
        <el-button v-if="userStore.permissions.canManageMenu" type="primary" @click="router.push('/menu/sidebar')">
          去菜单管理
        </el-button>
        <el-button @click="router.push('/dashboard')">返回首页</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Files } from '@element-plus/icons-vue'

import { useMenuStore } from '@/stores/menu'
import { useUserStore } from '@/stores/user'
import type { MenuNode } from '@/types'

const props = defineProps<{ node?: MenuNode }>()

const route = useRoute()
const router = useRouter()
const menuStore = useMenuStore()
const userStore = useUserStore()

// 兜底自己查时按**完整路径**（`nodeOfFullPath`）：同一路由多个参数入口时，
// `nodeByPath[route.path]` 只会拿到基路径"先到先得"的第一条（2026-12-08 修）
const current = computed(() => props.node || menuStore.nodeOfFullPath(route.fullPath))
const node = current
const topbarName = computed(() => {
  const id = current.value?.topbarId
  return id ? menuStore.topbarById(id)?.name || '' : ''
})
</script>

<style scoped>
.placeholder-card {
  max-width: 760px;
  margin: 24px auto;
  padding: 32px 32px 26px;
  text-align: center;
}

.badge {
  width: 56px;
  height: 56px;
  margin: 0 auto 14px;
  border-radius: 16px;
  background: #eef4ff;
  color: var(--erp-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 26px;
}

h2 {
  margin: 0 0 8px;
  font-size: 18px;
}

.desc {
  max-width: 520px;
  margin: 0 auto 20px;
  font-size: 12.5px;
  color: var(--erp-text-secondary);
  line-height: 1.7;
}

.meta {
  text-align: left;
  margin-bottom: 20px;
}

.steps {
  text-align: left;
  background: #f8fafd;
  border: 1px dashed var(--erp-border);
  border-radius: 10px;
  padding: 14px 16px;
}

.steps-title {
  margin: 0 0 8px;
  font-size: 12.5px;
  font-weight: 600;
  color: #334155;
}

.steps ol {
  margin: 0;
  padding-left: 18px;
  font-size: 12.5px;
  line-height: 1.9;
  color: #475569;
}

code {
  background: #eef2f7;
  padding: 1px 5px;
  border-radius: 4px;
  font-family: Consolas, monospace;
  font-size: 11.5px;
  color: #0f766e;
}

.actions {
  margin-top: 20px;
  display: flex;
  justify-content: center;
  gap: 10px;
}
</style>
