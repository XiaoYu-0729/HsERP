<template>
  <!-- 顶栏组管理面板：嵌在「菜单管理」那一块面板里（自带外壳已被父级的 :deep 抹平） -->
  <div class="topbar-panel">
    <div class="card header-card">
      <div class="toolbar">
        <div class="toolbar-left">
          <div>
            <div class="title-row">
              <h2 class="page-title">顶栏组管理</h2>
              <el-tag effect="plain">系统 + 自定义</el-tag>
            </div>
            <p class="page-subtitle">
              顶栏组 = 一组横向导航，最多三级；一个顶栏组可被多个侧边栏菜单项共用，切到这些菜单时展示
            </p>
          </div>
        </div>
        <div class="toolbar-right">
          <el-tag effect="plain" type="info">共 {{ topbars.length }} 个</el-tag>
          <el-tag effect="plain">自定义 {{ customTopbars.length }}</el-tag>
          <el-tag effect="plain" type="warning">系统 {{ systemTopbars.length }}</el-tag>
          <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
          <!-- 新建的顶栏组永远是「自定义」类型；系统组的导航项在行内「编辑导航」里维护 -->
          <el-tooltip
            :content="canManage ? '' : '当前角色没有顶栏组配置权限，仅可查看'"
            :disabled="canManage"
            placement="top"
          >
            <span class="btn-wrap">
              <el-button type="primary" :icon="Plus" :disabled="!canManage" @click="openCreate">
                新增顶栏组
              </el-button>
            </span>
          </el-tooltip>
        </div>
      </div>
    </div>

    <div class="card body-card">
      <!-- 系统与自定义合并成一张表，用「类型」列区分；系统组的组属性仍由 seed 维护，但导航项可扩展 -->
      <el-alert
        class="tip"
        type="info"
        :closable="false"
        show-icon
        title="系统顶栏组的名称 / 编码 / 关联菜单由后端 seed 维护，不可修改；点「编辑导航」可维护导航项：系统节点项与自定义项都能加子菜单，只有「系统菜单项」（有路径的叶子）不可加。"
      />

      <el-table
        :data="topbars"
        row-key="id"
        v-loading="loading"
        empty-text="还没有顶栏组，先创建一个"
      >
        <el-table-column label="顶栏组名称" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">
            <div class="name-cell">
              <el-icon class="icon"><Expand /></el-icon>
              <span class="name">{{ row.name }}</span>
            </div>
          </template>
        </el-table-column>

        <!-- 类型：系统顶栏组（seed 维护，组属性只读）/ 自定义顶栏组（完全可编辑） -->
        <el-table-column label="类型" width="88" align="center">
          <template #default="{ row }">
            <el-tag size="small" effect="plain" :type="row.isSystem ? 'warning' : 'primary'">
              {{ row.isSystem ? '系统' : '自定义' }}
            </el-tag>
          </template>
        </el-table-column>

        <!-- 编号独立成列（等宽字体，方便对照 seed / 接口） -->
        <el-table-column label="编号" width="130" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="code">{{ row.code }}</span>
          </template>
        </el-table-column>

        <el-table-column label="层级" width="120">
          <template #default="{ row }">
            <div class="level-cell">
              <span class="level-badge">L{{ maxLevelOf(row.items) }}</span>
              <span class="level-text">{{ row.items.length }} 项</span>
            </div>
          </template>
        </el-table-column>

        <!-- 1:n：一组顶栏可被多个菜单项关联，超出折叠成 +N，悬停看全部 -->
        <el-table-column label="关联菜单项" min-width="250">
          <template #default="{ row }">
            <el-tooltip
              v-if="row.menuNames && row.menuNames.length"
              :content="row.menuNames.join('、')"
              placement="top"
            >
              <div class="chips">
                <span v-for="name in row.menuNames.slice(0, 2)" :key="name" class="chip">{{ name }}</span>
                <span v-if="row.menuNames.length > 2" class="chip muted">
                  +{{ row.menuNames.length - 2 }}
                </span>
              </div>
            </el-tooltip>
            <span v-else class="text-muted">未关联菜单项</span>
          </template>
        </el-table-column>

        <!-- 说明独立成列，不再压在名称下面 -->
        <el-table-column label="说明" min-width="228" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.description" class="note">{{ row.description }}</span>
            <span v-else class="text-muted">—</span>
          </template>
        </el-table-column>

        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="preview(row)">查看导航</el-button>
            <!-- 系统组：组属性只读，但导航项可编辑（系统内置项自身仍只读） -->
            <el-button v-if="row.isSystem" link type="primary" @click="openEditNav(row)">
              编辑导航
            </el-button>
            <template v-else>
              <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
              <el-button link type="danger" @click="remove(row)">删除</el-button>
            </template>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <TopbarPreviewDrawer v-model="drawerVisible" :topbar="previewData" />
    <TopbarDialog
      v-model="dialogVisible"
      :topbar="currentTopbar"
      :system-bar="systemBarMode"
      :menu-options="menuOptions"
      :taken-menu-ids="takenMenuIds"
      :all-topbars="topbars"
      @saved="onSaved"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, ref, watch } from 'vue'
import { isErrorNotified } from '@/api/http'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Expand, Plus, Refresh } from '@element-plus/icons-vue'

import { deleteTopbar, fetchMenuTree, fetchTopbars } from '@/api/menu'
import TopbarDialog from '@/components/topbar/TopbarDialog.vue'
import TopbarPreviewDrawer from '@/components/topbar/TopbarPreviewDrawer.vue'
import { useMenuStore } from '@/stores/menu'
import { usePageActive } from '@/utils/pageActive'
import { useUserStore } from '@/stores/user'
import type { MenuNode, MenuScope, Topbar, TopbarItem } from '@/types'

const userStore = useUserStore()
const menuStore = useMenuStore()
/** 本页是否在前台：pageActive 为 false 时不做后台补拉（见 utils/pageActive.ts） */
const pageActive = usePageActive()

/**
 * 「自定义 / 系统」不由面板内部持有：它和顶栏的二级导航、URL 查询串是同一个状态，
 * 由父级（菜单管理页）通过 v-model:type 传下来，切页签时再抛回去。
 */
const props = withDefaults(defineProps<{ type?: 'custom' | 'system' }>(), { type: 'custom' })
const emit = defineEmits<{ (e: 'update:type', value: 'custom' | 'system'): void }>()

const loading = ref(false)
const topbars = ref<Topbar[]>([])
interface MenuOption {
  id: string
  name: string
  level: number
  path: string
  menuType: MenuScope
  /** 分组节点（有下级）：不能关联顶栏组，也不出现在候选里 */
  isNode: boolean
}

const menuOptions = ref<MenuOption[]>([])
const tree = ref<MenuNode[]>([])

const drawerVisible = ref(false)
const previewData = ref<Topbar | null>(null)

const dialogVisible = ref(false)
const currentTopbar = ref<Topbar | null>(null)
/** 弹窗是否处于「只编辑导航项」模式（系统顶栏组） */
const systemBarMode = ref(false)

const canManage = computed(() => userStore.permissions.canManageTopbar)

/** 顶栏组的通道（后端已给 scope；老数据按 isSystem 兜底） */
function scopeOf(bar: Topbar): MenuScope {
  return bar.scope || (bar.isSystem ? 'system' : 'custom')
}

const customTopbars = computed(() => topbars.value.filter((bar) => scopeOf(bar) === 'custom'))
const systemTopbars = computed(() => topbars.value.filter((bar) => scopeOf(bar) === 'system'))
/**
 * 系统与自定义合并成一张表（与侧边栏一致）：不再按类型拆页签。
 * 系统组的**组属性**仍只读，但导航项可以在「编辑导航」里扩展（系统内置项自身只读）。
 */

/** 已被其他顶栏组占用的菜单项：多选下拉里逐项置灰（一个菜单项只能绑一个顶栏组） */
const takenMenuIds = computed(() => {
  const skip = currentTopbar.value?.id || ''
  const ids = new Set<string>()
  topbars.value.forEach((bar) => {
    if (bar.id === skip) return
    ;(bar.menuIds || []).forEach((id) => ids.add(id))
  })
  return [...ids]
})

/** 顶栏组导航项的最大层级（1~3） */
function maxLevelOf(items: TopbarItem[]): number {
  if (!items.length) return 0
  const walk = (nodes: TopbarItem[], level: number): number =>
    nodes.reduce((best, node) => {
      const myBest = Math.max(best, level)
      return node.children?.length ? Math.max(myBest, walk(node.children, level + 1)) : myBest
    }, level)
  return walk(items, 1)
}

/**
 * 本面板跟着「菜单管理」页一起被 keep-alive 缓存：从别的页面切回来时 `onMounted` 不会再跑，
 * 顶栏组列表就会停留在上一家企业的数据上。和侧边栏列表一样按菜单数据版本号自检：
 * 版本变了（切换企业 / 登出重登）就自己重拉。
 */
const loadedVersion = ref(-1)
/** 请求序号：慢网络下乱序返回时只认最后一次，避免旧数据覆盖新数据 */
let loadSeq = 0
let reloadPending = false

async function load() {
  const seq = ++loadSeq
  loadedVersion.value = menuStore.dataVersion
  loading.value = true
  try {
    const [barRes, treeRes] = await Promise.all([fetchTopbars(), fetchMenuTree()])
    if (seq !== loadSeq) return // 过期响应直接丢弃
    if (barRes.code === 200 && barRes.data) topbars.value = barRes.data.list || []
    if (treeRes.code === 200 && treeRes.data) {
      tree.value = treeRes.data.tree || []
      const flat: MenuOption[] = []
      const walk = (nodes: any[]) => {
        nodes.forEach((node) => {
          flat.push({
            id: node.id,
            name: node.name,
            level: node.level,
            path: node.path,
            menuType: node.menuType,
            isNode: !!node.children?.length,
          })
          if (node.children?.length) walk(node.children)
        })
      }
      walk(treeRes.data.tree || [])
      // 只列自定义侧边栏的**叶子**菜单项：系统菜单只读，分组节点不允许绑顶栏
      menuOptions.value = flat.filter((item) => item.menuType === 'custom' && !item.isNode)
    }
  } finally {
    if (seq === loadSeq) {
      loading.value = false
      if (reloadPending) {
        reloadPending = false
        ensureFresh()
      }
    }
  }
}

/** 数据版本变了才补拉，没切过企业就一次请求都不多打 */
function ensureFresh() {
  if (loadedVersion.value === menuStore.dataVersion) return
  if (loading.value) {
    reloadPending = true
    return
  }
  load()
}

function preview(bar: Topbar) {
  previewData.value = bar
  drawerVisible.value = true
}

/** 系统顶栏组：只编辑导航项（组属性接口会拒绝） */
function openEditNav(bar: Topbar) {
  currentTopbar.value = bar
  systemBarMode.value = true
  dialogVisible.value = true
}

function openCreate() {
  currentTopbar.value = null
  systemBarMode.value = false
  dialogVisible.value = true
}

function openEdit(bar: Topbar) {
  currentTopbar.value = bar
  systemBarMode.value = false
  dialogVisible.value = true
}

async function onSaved() {
  await load()
  await menuStore.load(true) // 绑定/导航项变了，侧边栏与顶栏缓存要重算
}

async function remove(bar: Topbar) {
  try {
    await ElMessageBox.confirm(`确定删除顶栏组「${bar.name}」吗？`, '删除顶栏组', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    const res = await deleteTopbar(bar.id)
    if (res.code !== 200) {
      ElMessage.error(res.msg || '删除失败')
      return
    }
    ElMessage.success('顶栏组已删除')
    await onSaved()
  } catch (error: any) {
    if (error?.message && !isErrorNotified(error)) ElMessage.error(error.message)
  }
}

onMounted(load)
// keep-alive 唤回时不会重新 mount，按版本号自检是否需要补拉
onActivated(ensureFresh)
// 面板显示期间数据版本也可能变（例如顶栏里换了企业）
// 同 MenuManageView：面板随页面一起被 keep-alive 挂起，挂起期间不补拉
watch(() => menuStore.dataVersion, () => {
  if (!pageActive.value) return
  ensureFresh()
})
</script>

<style scoped>
.btn-wrap {
  display: inline-flex;
}

/* 面板嵌在菜单管理那一块里：自身不再有外间距，块与块直接相邻 */
.header-card {
  padding: 16px 16px 10px;
  margin-bottom: 0;
}

.header-card .toolbar {
  margin-bottom: 0;
}

.body-card {
  padding: 0 16px 16px;
}

/* 页签下方那条灰色分隔线去掉，只保留选中态主色指示条，和标题区连成一体 */
.topbar-panel :deep(.el-tabs__header) {
  margin-bottom: 8px;
}

.topbar-panel :deep(.el-tabs__nav-wrap::after) {
  display: none;
}

.title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tab-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.tip {
  margin-bottom: 12px;
}

.name-cell {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}

.icon {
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

.code {
  font-family: 'JetBrains Mono', Consolas, monospace;
  font-size: 12px;
  color: #0f766e;
}

.note {
  color: #64748b;
}

.level-cell {
  display: flex;
  align-items: center;
  gap: 6px;
}

.level-badge {
  display: inline-block;
  min-width: 28px;
  padding: 0 6px;
  border-radius: 4px;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 11px;
  line-height: 18px;
  text-align: center;
}

.level-text {
  font-size: 11px;
  color: #94a3b8;
}

.chips {
  display: flex;
  flex-wrap: nowrap;
  gap: 4px;
  overflow: hidden;
}

.chips .chip {
  flex: none;
  white-space: nowrap;
}

.chip {
  padding: 0 8px;
  line-height: 20px;
  border-radius: 10px;
  background: #eef2ff;
  color: #4338ca;
  font-size: 11px;
}

.chip.muted {
  background: #f1f5f9;
  color: #64748b;
}

.chip-group {
  color: #6366f1;
  margin-right: 2px;
}

.bound {
  font-size: 12px;
  color: #0f766e;
}
</style>
