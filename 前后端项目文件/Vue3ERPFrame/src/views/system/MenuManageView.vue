<template>
  <div class="page">
    <!--
      整页只有「一块」面板：页头 / 页签 / 提示 / 列表之间不再有卡片边框与外间距，
      视觉上连成一体（块与块之间只靠留白区分，没有分割线）。
    -->
    <div class="panel">
      <!-- ===================== 侧边栏管理 ===================== -->
      <template v-if="view === 'sidebar'">
        <div class="panel-head">
          <div class="head-main">
            <div class="title-row">
              <h2 class="page-title">侧边栏管理</h2>
              <el-tag size="small" effect="plain">系统 + 自定义</el-tag>
            </div>
            <p class="page-subtitle">
              统一列表 · 最多三级 · 系统菜单只读，可在系统分组下添加自定义子菜单
            </p>
          </div>
          <div class="head-actions">
            <el-tag effect="plain" type="info">共 {{ stats.total }} 项</el-tag>
            <el-tag effect="plain">自定义 {{ stats.customCount }}</el-tag>
            <el-tag effect="plain" type="warning">系统 {{ stats.systemCount }}</el-tag>
            <el-button :icon="Refresh" :loading="loading" @click="reload">刷新</el-button>
            <!-- 新建的一级菜单永远是「自定义」类型；系统菜单只读，不在此创建 -->
            <el-tooltip
              :content="denyTip('add', actions)"
              :disabled="actions.add"
              placement="top"
            >
              <span class="btn-wrap">
                <el-button type="primary" :icon="Plus" :disabled="!actions.add" @click="openCreateRoot">
                  新建菜单
                </el-button>
              </span>
            </el-tooltip>
          </div>
        </div>

        <div class="panel-body">
          <el-alert
            v-if="!canManage"
            class="tip"
            type="info"
            :closable="false"
            show-icon
            title="你当前是普通用户，可以查看侧边栏配置，但不能修改；系统菜单对所有人都是只读。"
          />
          <el-alert
            v-else
            class="tip"
            type="info"
            :closable="false"
            show-icon
            title="系统菜单由后端 seed 命令维护，整行只读（不可编辑/删除）；需要扩展时，在系统分组节点（如「基础资料」）下点「加子菜单」，新建出来的就是自定义菜单。"
          />

          <MenuTable
            :rows="tree"
            :topbar-name="topbarName"
            :can-manage="canManage"
            :can-add="actions.add"
            :can-edit="actions.edit"
            :can-delete="actions.delete"
            empty-text="还没有菜单，点击右上角「新建菜单」创建第一个"
            @view="openView"
            @edit="openEdit"
            @delete="remove"
            @add-child="openCreateChild"
            @preview-topbar="previewTopbar"
          />
        </div>
      </template>

      <!-- ===================== 顶栏管理（同一块面板里的另一页） ===================== -->
      <TopbarPanel v-else v-model:type="activeTab" />
    </div>

    <MenuDialog
      v-model="dialogVisible"
      :mode="dialogMode"
      :menu="currentMenu"
      :parent-menu="parentMenu"
      :mini-tree="miniTree"
      @saved="reload"
    />

    <TopbarPreviewDrawer v-model="drawerVisible" :topbar="previewTopbarData" />
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { Plus, Refresh } from '@element-plus/icons-vue'

import { deleteMenu, fetchMenuTree, fetchTopbars } from '@/api/menu'
import MenuDialog from '@/components/menu/MenuDialog.vue'
import MenuTable from '@/components/menu/MenuTable.vue'
import TopbarPanel from '@/components/topbar/TopbarPanel.vue'
import TopbarPreviewDrawer from '@/components/topbar/TopbarPreviewDrawer.vue'
import { useMenuStore } from '@/stores/menu'
import { usePageActive } from '@/utils/pageActive'
import { useUserStore } from '@/stores/user'
import { denyTip, resolveActions } from '@/utils/permissions'
import type { MenuNode, Topbar } from '@/types'

const userStore = useUserStore()
const menuStore = useMenuStore()
/** 本页是否在前台：pageActive 为 false 时不做后台补拉（见 utils/pageActive.ts） */
const pageActive = usePageActive()
const route = useRoute()
const router = useRouter()

/**
 * 页面视图（侧边栏管理 / 顶栏组管理）由**路由路径**驱动 —— 不再用 `?view=` 查询串。
 *
 *   侧边栏管理 → /menu/sidebar
 *   顶栏组管理 → /menu/topbar
 *
 * 菜单 / 顶栏项路径**不允许携带 `?`**，所以「哪个视图」这件事必须体现在路径里；
 * 直接输 URL / 书签 / 顶栏点击 / 刷新 都走同一条判定，页面渲染永远跟地址一致。
 * 页内的「自定义 / 系统」页签是纯页面内状态，走 `?type=` 查询串（只影响本页展示，
 * 不参与路由跳转识别）。
 */
type ViewKey = 'sidebar' | 'topbar'
type TypeKey = 'custom' | 'system'

const SIDEBAR_PATH = '/menu/sidebar'
const TOPBAR_PATH = '/menu/topbar'

/** 当前视图：以路由 path 为准（`/menu/topbar` 后缀判定，子路由改造也兼容） */
const view = computed<ViewKey>(() => (route.path.startsWith(TOPBAR_PATH) ? 'topbar' : 'sidebar'))
/** 本视图的基准路径（页签只在这个路径上换查询串，不影响视图） */
const viewPath = computed(() => (view.value === 'topbar' ? TOPBAR_PATH : SIDEBAR_PATH))

const activeTab = computed<TypeKey>({
  get: () => (route.query.type === 'system' ? 'system' : 'custom'),
  set: (value) => {
    if (value === activeTab.value) return
    const query: Record<string, string> = {}
    if (value === 'system') query.type = 'system'
    router.replace({ path: viewPath.value, query }).catch(() => {
      // 重复导航（地址没变）：忽略即可
    })
  },
})

const loading = ref(false)
const tree = ref<MenuNode[]>([])
const miniTree = ref<any[]>([])
const stats = reactive({ total: 0, systemCount: 0, customCount: 0 })
const topbars = ref<Topbar[]>([])

const dialogVisible = ref(false)
const dialogMode = ref<'root' | 'child' | 'edit' | 'view'>('root')
const currentMenu = ref<MenuNode | null>(null)
const parentMenu = ref<MenuNode | null>(null)

const drawerVisible = ref(false)
const previewTopbarData = ref<Topbar | null>(null)

const canManage = computed(() => userStore.permissions.canManageMenu)
/** 增 / 删 / 改：管理员恒真，普通用户看操作权限位（见 utils/permissions.ts） */
const actions = computed(() => resolveActions(userStore.user))

const topbarName = computed(() => {
  const map: Record<string, string> = {}
  topbars.value.forEach((bar) => {
    map[bar.id] = bar.name
  })
  return map
})

/**
 * 侧边栏列表：系统 + 自定义**合并成一棵树**（后端 build_tree 本来就是一整棵，
 * 每行带 menuType 标明类型）；不再按类型拆成两个页签，避免同一层级要来回切换才能看全。
 * 排序仍由后端统一给出（系统在前、自定义在后，同级按 sort），层级用树形缩进表达。
 */

/**
 * 本页被 keep-alive 缓存（见 AppLayout），`onMounted` 一辈子只会跑一次。
 *
 * 切换企业时 store 会 +1 版本号，但页面自己那份 tree / topbars 局部状态不会跟着变，
 * 于是出现「切换企业后进菜单管理还是上一家的列表」。这里记下上次加载时的版本，
 * 页面重新激活（或版本在页面显示期间变化）时比对，不一致就自己补拉一次。
 */
const loadedVersion = ref(-1)
/** 请求序号：网络慢时响应可能乱序返回，只认最后一次，防止旧企业数据盖掉新数据 */
let loadSeq = 0
/** 加载过程中又收到刷新请求（比如快速连切企业）时先挂起，本次结束后再补一次 */
let reloadPending = false

async function load() {
  const seq = ++loadSeq
  // 先记版本再发请求：请求期间若又切换了企业，本次结果会被判为过期并在 finally 里补拉
  loadedVersion.value = menuStore.dataVersion
  loading.value = true
  try {
    const [treeRes, topbarRes] = await Promise.all([fetchMenuTree(), fetchTopbars()])
    if (seq !== loadSeq) return // 已有更新的请求，丢弃这份过期响应
    if (treeRes.code === 200 && treeRes.data) {
      tree.value = treeRes.data.tree || []
      miniTree.value = treeRes.data.mini || []
      stats.total = treeRes.data.total || 0
      stats.systemCount = treeRes.data.systemCount || 0
      stats.customCount = treeRes.data.customCount || 0
    }
    if (topbarRes.code === 200 && topbarRes.data) {
      topbars.value = topbarRes.data.list || []
    }
  } catch {
    // 错误提示已由拦截器统一处理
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

/** 数据版本与页面已加载版本不一致时补拉（企业切换 / 登出重登） */
function ensureFresh() {
  if (loadedVersion.value === menuStore.dataVersion) return
  if (loading.value) {
    reloadPending = true
    return
  }
  load()
}

/** 改完菜单要同时刷新侧边栏，否则用户会觉得「保存了但没生效」 */
async function reload() {
  await load()
  await menuStore.load(true)
}

/** 新建一级菜单：弹窗里不出现「上级菜单」 */
function openCreateRoot() {
  currentMenu.value = null
  parentMenu.value = null
  dialogMode.value = 'root'
  dialogVisible.value = true
}

/** 给某个菜单加子菜单：上级固定为该菜单，只读 */
function openCreateChild(parent: MenuNode) {
  currentMenu.value = null
  parentMenu.value = parent
  dialogMode.value = 'child'
  dialogVisible.value = true
}

function openEdit(menu: MenuNode) {
  currentMenu.value = menu
  parentMenu.value = null
  dialogMode.value = 'edit'
  dialogVisible.value = true
}

function openView(menu: MenuNode) {
  currentMenu.value = menu
  parentMenu.value = null
  dialogMode.value = 'view'
  dialogVisible.value = true
}

function previewTopbar(menu: MenuNode) {
  const bar = topbars.value.find((item) => item.id === menu.topbarId)
  if (!bar) {
    ElMessage.info('该菜单未绑定顶栏')
    return
  }
  previewTopbarData.value = bar
  drawerVisible.value = true
}

async function remove(menu: MenuNode) {
  const hasChildren = !!menu.children?.length
  try {
    await ElMessageBox.confirm(
      hasChildren
        ? `「${menu.name}」下还有子菜单，删除会一并移除整棵子树，确定继续吗？`
        : `确定删除菜单「${menu.name}」吗？`,
      '删除菜单',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }

  try {
    const res = await deleteMenu(menu.id)
    if (res.code !== 200) {
      ElMessage.error(res.msg || '删除失败')
      return
    }
    ElMessage.success(res.msg || '已删除')
    await reload()
  } catch (error: any) {
    if (error?.message) ElMessage.error(error.message)
  }
}

onMounted(load)

/**
 * keep-alive 唤回（从别的页面切回来 / 点标签页）不会重新 mount，这里补一次版本校验：
 * 没切过企业就完全不发请求，切过则自动重拉当前企业的列表。
 */
onActivated(ensureFresh)

// 页面停留期间数据版本也能变（例如顶栏里直接切了企业），同样要跟上。
// pageActive 守卫：本页挂起时（人在企业信息页切了企业）不后台补拉，
// 否则请求会带着当前页面的 X-Page-Path 被记成别的模块的查询。回到本页由 onActivated 补。
watch(() => menuStore.dataVersion, () => {
  if (!pageActive.value) return
  ensureFresh()
})

// 顶栏切回「侧边栏管理」时补一次数据，避免看到刚改完顶栏的旧状态
// （视图现在由**路由路径**驱动：`/menu/sidebar` ↔ `/menu/topbar`，切换时 watch 触发）
watch(view, (next, prev) => {
  // 已经离开本页（例如从「顶栏组管理」直接点了别的菜单 / 标签）时不能再补拉：
  // 此时请求头里的 X-Page-Path 已经是目标页，拉回来的数据会记成别人的模块，
  // 也会在操作日志里多出一次「莫名其妙的查询」。只有仍停留在本页才刷新。
  if (route.path !== SIDEBAR_PATH && route.path !== TOPBAR_PATH) return
  if (prev === 'topbar' && next === 'sidebar') load()
})
</script>

<style scoped>
.btn-wrap {
  display: inline-flex;
}

/* ---------------- 一整块面板：内部不再有卡片边框 / 外间距 / 分割线 ---------------- */
.panel {
  background: var(--erp-card-bg);
  border: 1px solid var(--erp-border);
  border-radius: var(--erp-radius);
  box-shadow: var(--erp-shadow);
  overflow: hidden;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 16px 16px 10px;
}

.title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

/* 页签：去掉下面那条灰色分隔线，只留选中态的主色指示条，视觉上和标题区连成一体 */
.panel-tabs {
  padding: 0 16px;
}

.panel-tabs :deep(.el-tabs__header) {
  margin-bottom: 0;
}

.panel-tabs :deep(.el-tabs__nav-wrap::after) {
  display: none;
}

.panel-body {
  padding: 12px 16px 16px;
}

.tip {
  margin-bottom: 12px;
}

.tab-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

/* 顶栏管理面板嵌在同一块面板里：抹掉它自带的卡片外壳与间距 */
.panel :deep(.card) {
  border: none;
  border-radius: 0;
  box-shadow: none;
  background: transparent;
  margin-bottom: 0;
}

.panel :deep(.header-card) {
  padding: 16px 16px 10px;
}

.panel :deep(.body-card) {
  padding: 12px 16px 16px;
}
</style>
