<template>
  <el-table
    :data="rows"
    row-key="id"
    :tree-props="{ children: 'children' }"
    :empty-text="emptyText"
    class="menu-table"
  >
    <el-table-column label="菜单名称" min-width="160" show-overflow-tooltip>
      <template #default="{ row }">
        <div class="name-cell">
          <el-icon class="menu-icon"><component :is="normalizeIcon(row.icon)" /></el-icon>
          <span class="name">{{ row.name }}</span>
          <el-tag v-if="row.external" type="info" effect="plain">外链</el-tag>
        </div>
      </template>
    </el-table-column>

    <!-- 类型：系统 = 内置只读（seed 维护），自定义 = 本企业自建可编辑 -->
    <el-table-column label="类型" width="86" align="center">
      <template #default="{ row }">
        <el-tag
          size="small"
          effect="plain"
          :type="row.menuType === 'system' ? 'warning' : 'primary'"
        >
          {{ row.menuType === 'system' ? '系统' : '自定义' }}
        </el-tag>
      </template>
    </el-table-column>

    <el-table-column label="层级" width="52" align="center">
      <template #default="{ row }">
        <span class="level-badge">L{{ row.level }}</span>
      </template>
    </el-table-column>

    <el-table-column label="路由路径" min-width="150" show-overflow-tooltip>
      <template #default="{ row }">
        <span v-if="row.path" class="mono path">{{ row.path }}</span>
        <span v-else class="text-muted">分组节点</span>
      </template>
    </el-table-column>

    <el-table-column label="视图标识" width="124" show-overflow-tooltip>
      <template #default="{ row }">
        <span v-if="row.component" class="mono">{{ row.component }}</span>
        <span v-else class="text-muted">占位页</span>
      </template>
    </el-table-column>

    <el-table-column label="顶栏组" width="162" show-overflow-tooltip>
      <template #default="{ row }">
        <!-- 分组节点只是折叠容器，不参与顶栏：启动状态统一显示「-」 -->
        <span v-if="row.children && row.children.length" class="text-muted">-</span>
        <template v-else-if="row.topbarEnabled && row.topbarId">
          <!-- 一行 flex：标签可收缩、按钮不收缩。以前是裸 inline 元素，
               长的顶栏组名会把「查看」挤出单元格，末尾就出现多余的「…」 -->
          <div class="bar-cell">
            <el-tag type="success" effect="plain" class="bar-tag">
              {{ topbarName[row.topbarId] || '已绑定' }}
            </el-tag>
            <el-button link type="primary" class="bar-btn" @click="$emit('preview-topbar', row)">
              查看
            </el-button>
          </div>
        </template>
        <!-- 关闭「启用顶栏组」时保留关联，只是不展示；顶栏不做继承 -->
        <span v-else-if="row.boundTopbarId" class="text-muted">
          已关闭（{{ topbarName[row.boundTopbarId] || '已关联顶栏组' }}）
        </span>
        <span v-else class="text-muted">未绑定</span>
      </template>
    </el-table-column>

    <el-table-column label="排序" width="118" align="center">
      <template #default="{ row }">
        <span class="order-key" :class="row.menuType">{{ row.orderKey || row.sort }}</span>
      </template>
    </el-table-column>

    <!-- 状态只有一个维度：启用 / 未启用。
         可见性（非管理员是否可见）是另一条轴，只在菜单弹窗里编辑，不再混进这一列 -->
    <el-table-column label="状态" width="68">
      <template #default="{ row }">
        <el-tag v-if="row.enabled" type="success" effect="plain">启用</el-tag>
        <el-tag v-else type="info" effect="plain">未启用</el-tag>
      </template>
    </el-table-column>

    <el-table-column label="操作" width="204" fixed="right">
      <template #default="{ row }">
        <el-button link type="primary" @click="$emit('view', row)">查看</el-button>
        <!-- 自定义菜单：编辑 / 加子菜单 / 删除（按「改 / 增 / 删」权限位禁用）。
             系统菜单：只读，不出现编辑与删除；但**分组节点**下允许加自定义子菜单。 -->
        <template v-if="row.menuType === 'custom'">
          <el-tooltip :content="denyTip('edit')" :disabled="canEdit" placement="top">
            <span class="btn-wrap">
              <el-button link type="primary" :disabled="!canEdit" @click="$emit('edit', row)">
                编辑
              </el-button>
            </span>
          </el-tooltip>
          <el-tooltip
            v-if="row.level < 3"
            :content="denyTip('add')"
            :disabled="canAdd"
            placement="top"
          >
            <span class="btn-wrap">
              <el-button link type="primary" :disabled="!canAdd" @click="$emit('add-child', row)">
                加子菜单
              </el-button>
            </span>
          </el-tooltip>
          <el-tooltip :content="denyTip('delete')" :disabled="canDelete" placement="top">
            <span class="btn-wrap">
              <el-button link type="danger" :disabled="!canDelete" @click="$emit('delete', row)">
                删除
              </el-button>
            </span>
          </el-tooltip>
        </template>
        <template v-else>
          <!-- 系统分组：可扩展自定义子项；系统叶子：纯只读 -->
          <el-tooltip
            v-if="isGroupNode(row) && row.level < 3"
            :content="denyTip('add')"
            :disabled="canAdd"
            placement="top"
          >
            <span class="btn-wrap">
              <el-button link type="primary" :disabled="!canAdd" @click="$emit('add-child', row)">
                加子菜单
              </el-button>
            </span>
          </el-tooltip>
          <el-tooltip v-else content="系统内置菜单，不可编辑或删除" placement="top">
            <span class="btn-wrap">
              <el-tag size="small" type="info" effect="plain">只读</el-tag>
            </span>
          </el-tooltip>
        </template>
      </template>
    </el-table-column>
  </el-table>
</template>

<script setup lang="ts">
import { computed } from 'vue'

import type { MenuNode } from '@/types'
import { normalizeIcon } from '@/utils/icons'

const props = defineProps<{
  rows: MenuNode[]
  topbarName: Record<string, string>
  /** 历史入参：为 true 时三项动作都可用（没传细分权限位时的兜底） */
  canManage: boolean
  emptyText?: string
  /** 细分权限位（增 / 改 / 删）：不传则回退到 canManage */
  canAdd?: boolean
  canEdit?: boolean
  canDelete?: boolean
}>()

/** 无路由、非外链 = 分组节点（分组只是折叠容器，可以继续挂子项） */
function isGroupNode(row: MenuNode) {
  return !row.path && !row.external
}

const canAdd = computed(() => props.canAdd ?? props.canManage)
const canEdit = computed(() => props.canEdit ?? props.canManage)
const canDelete = computed(() => props.canDelete ?? props.canManage)

/** 禁用提示：说清缺哪项权限，而不是只灰着 */
function denyTip(action: 'add' | 'edit' | 'delete') {
  const label = action === 'add' ? '新增' : action === 'edit' ? '编辑' : '删除'
  return `当前角色没有「${label}」权限，请联系管理员在「角色管理」中开启`
}

defineEmits<{
  (e: 'view', row: MenuNode): void
  (e: 'edit', row: MenuNode): void
  (e: 'delete', row: MenuNode): void
  (e: 'add-child', row: MenuNode): void
  (e: 'preview-topbar', row: MenuNode): void
}>()
</script>

<style scoped>
.btn-wrap {
  display: inline-flex;
}

.menu-table {
  width: 100%;
}

/*
 * 列宽合计（1500 宽视口、容器 1182）：
 *   180+66+138+92+156+130+114+84+206 = 1166（容器 1182，留 16px 余量）。
 * 关键四列按内容**实测**给足，再压就会出现「…」：
 *   顶栏组 156（标签「菜单管理导航」92 + 「查看」链接按钮 32 + 间距 2 + 内边距 24 = 150）、
 *   排序 130（custom-3-1-1 这种三级编号需要 ~130）、
 *   状态 84（只放「启用 / 未启用」一枚标签，3 字 54 + 内边距 24 = 78）、
 *   操作 206（查看/编辑/加子菜单/删除 四个链接按钮需要 202，压到 200 就会把「删除」挤成「...」）。
 */

/* 单元格统一单行：长文本靠 show-overflow-tooltip 省略，避免换行把行高撑起来 */
.menu-table :deep(.el-table__cell .cell) {
  white-space: nowrap;
}

/* 名称列（树形列）：把缩进占位元素和名称块都当 flex item，避免基线留白把行高撑到 26px */
.menu-table :deep(.el-table__cell:first-child .cell) {
  display: flex;
  align-items: center;
}

/* 操作列 4 个链接按钮：收窄间距，保证一行放得下 */
.menu-table :deep(.el-button + .el-button) {
  margin-left: 8px;
}

/* 必须是 inline-flex：树形表格会在 cell 里插一个 inline-block 的缩进占位元素，
   用块级 flex 会被挤到第二行，把行高从 30 撑到 56 */
.name-cell {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  max-width: 100%;
  vertical-align: middle;
}

.menu-icon {
  color: var(--erp-primary);
  font-size: 14px;
  flex: none;
}

.name {
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.note {
  color: #64748b;
}

/* 排序编号：system-N / custom-N 各自成组，用不同底色区分两个通道 */
.order-key {
  display: inline-block;
  padding: 0 7px;
  border-radius: 4px;
  font-family: 'JetBrains Mono', Consolas, monospace;
  font-size: 11px;
  line-height: 18px;
  background: #eef2ff;
  color: #4f46e5;
  white-space: nowrap;
}

.order-key.system {
  background: #fff7ed;
  color: #c2410c;
}

.level-badge {
  display: inline-block;
  min-width: 24px;
  padding: 0 5px;
  border-radius: 4px;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 11px;
  line-height: 18px;
}

.path {
  color: #0f766e;
}

.bar-tag {
  margin-right: 2px;
}

/* 顶栏组：标签可收缩（长名字在标签内部省略），「查看」按钮固定不收缩 */
.bar-cell {
  display: flex;
  align-items: center;
  gap: 2px;
  min-width: 0;
}

.bar-cell .el-tag {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
}

.bar-cell :deep(.el-tag__content) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.bar-cell .bar-btn {
  flex: none;
}

.tiny {
  font-size: 11px;
}
</style>
