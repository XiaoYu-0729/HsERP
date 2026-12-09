<template>
  <div class="page files-page">
    <div ref="panelRef" class="panel">
      <header class="panel-head">
        <div class="head-main">
          <h2 class="page-title">{{ pageTitle }}</h2>
          <p class="page-subtitle">
            当前企业的独立文件空间：左侧浏览，右侧只读预览。<b>所有文件按企业隔离</b>，看不到也访问不到其他企业。
          </p>
        </div>
        <div class="head-actions">
          <el-button :icon="Refresh" :loading="loading" @click="reload">刷新</el-button>
          <el-button
            :icon="FolderAdd"
            :disabled="!actions.add"
            :title="actions.add ? '' : denyTip('add', actions)"
            @click="promptCreateFolder"
          >
            新建文件夹
          </el-button>
          <el-button
            type="primary"
            :icon="Upload"
            :loading="uploading"
            :disabled="!actions.add"
            :title="actions.add ? '' : denyTip('add', actions)"
            @click="pickFiles"
          >
            上传文件
          </el-button>
        </div>
      </header>

      <!-- 面包屑：只显示相对目录，不含任何服务器路径 -->
      <nav class="crumbs">
        <button type="button" class="crumb" :class="{ active: !currentPath }" @click="openPath('')">
          <el-icon><HomeFilled /></el-icon>
          根目录
        </button>
        <template v-for="(item, index) in breadcrumb" :key="item.path">
          <span class="crumb-sep">/</span>
          <button
            type="button"
            class="crumb"
            :class="{ active: index === breadcrumb.length - 1 }"
            @click="openPath(item.path)"
          >
            {{ item.name }}
          </button>
        </template>
        <span class="crumb-count">{{ entries.length }} 项</span>
      </nav>

      <!-- 左右分栏：空间不足时只留左栏（右栏改为弹框） -->
      <div class="body">
        <section class="list-pane" :class="{ narrow }">
          <div v-if="!loading && !entries.length" class="empty">
            <el-icon class="empty-icon"><FolderOpened /></el-icon>
            <p class="empty-title">这个文件夹是空的</p>
            <p class="empty-sub">可以上传文件，或先建一个子文件夹</p>
          </div>

          <ul v-else v-loading="loading" class="file-list">
            <li
              v-for="item in entries"
              :key="item.path"
              class="row"
              :class="{ active: active?.path === item.path }"
              :title="item.kind === 'dir' ? `${item.name}（双击进入）` : item.name"
              @click="onRowClick(item)"
              @dblclick="onRowDblClick(item)"
            >
              <el-icon class="row-icon" :class="{ dir: item.kind === 'dir', [iconOf(item.name).cls]: item.kind === 'file' }">
                <Folder v-if="item.kind === 'dir'" />
                <component :is="iconOf(item.name).icon" v-else />
              </el-icon>
              <span class="row-name">{{ item.name }}</span>
              <span class="row-kind">{{ item.kind === 'dir' ? '文件夹' : formatSize(item.size) }}</span>
              <span class="row-time">{{ item.modifiedAt }}</span>
              <!-- 操作列：下载（仅文件）/ 删除（文件与文件夹）；点击不能触发选中预览 -->
              <span class="row-actions" @click.stop @dblclick.stop>
                <el-button
                  v-if="item.kind === 'file'"
                  class="row-action"
                  link
                  type="primary"
                  size="small"
                  :loading="downloadingPath === item.path"
                  :title="`下载「${item.name}」`"
                  @click.stop="onDownload(item)"
                >
                  下载
                </el-button>
                <!-- 无「改」权限时仍显示按钮，但禁用且点击无效 -->
                <el-button
                  class="row-action"
                  link
                  type="primary"
                  size="small"
                  :disabled="!actions.edit"
                  :title="actions.edit ? `重命名「${item.name}」` : denyTip('edit', actions)"
                  @click.stop="promptRename(item)"
                >
                  重命名
                </el-button>
                <el-button
                  class="row-action"
                  link
                  type="primary"
                  size="small"
                  :disabled="!actions.edit"
                  :title="actions.edit ? `移动「${item.name}」到其它文件夹` : denyTip('edit', actions)"
                  @click.stop="openMove(item)"
                >
                  移动
                </el-button>
                <el-button
                  class="row-action"
                  link
                  type="danger"
                  size="small"
                  :disabled="!actions.delete"
                  :loading="deletingPath === item.path"
                  :title="
                    actions.delete
                      ? item.kind === 'dir'
                        ? `删除「${item.name}」及其中的全部内容`
                        : `删除「${item.name}」`
                      : denyTip('delete', actions)
                  "
                  @click.stop="onDelete(item)"
                >
                  删除
                </el-button>
              </span>
            </li>
          </ul>
        </section>

        <!-- 宽屏：右侧常驻预览 -->
        <section v-if="!narrow" class="preview-pane">
          <FilePreview :entry="active" :scope="scope" />
        </section>
      </div>

      <footer class="foot">
        <span class="hint">单击预览，双击文件夹进入。</span>
        <span class="hint">{{ narrow ? '当前窗口较窄：点击后在弹框中查看' : '预览为只读，不影响文件本身' }}</span>
      </footer>

      <!-- 窄屏：只读弹框（可滚动、可关闭） -->
      <el-dialog
        v-model="dialogVisible"
        :title="active?.name || '预览'"
        width="92%"
        top="6vh"
        class="preview-dialog"
        destroy-on-close
      >
        <div class="dialog-body">
          <FilePreview :entry="active" :scope="scope" />
        </div>
      </el-dialog>

      <!-- 移动：选择本作用域内的目标文件夹（根目录也允许） -->
      <el-dialog v-model="moveVisible" title="移动到" width="420px" destroy-on-close>
        <div class="move-hint">目标：{{ moveTargetLabel }}</div>
        <el-tree
          ref="moveTreeRef"
          :data="moveTree"
          node-key="path"
          :props="{ label: 'name', children: 'children' }"
          highlight-current
          default-expand-all
          :expand-on-click-node="false"
          class="move-tree"
          @node-click="onMoveNodeClick"
        />
        <template #footer>
          <el-button @click="moveVisible = false">取消</el-button>
          <el-button type="primary" :loading="moving" :disabled="!moveTargetReady" @click="confirmMove">
            移动到这里
          </el-button>
        </template>
      </el-dialog>

      <!-- 隐藏的上传入口：任意类型 -->
      <input ref="fileInput" type="file" multiple class="file-input" @change="onFilesPicked" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { isErrorNotified } from '@/api/http'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Document,
  Files,
  Folder,
  FolderAdd,
  FolderOpened,
  Grid,
  HomeFilled,
  Picture,
  Refresh,
  Tickets,
  Upload,
} from '@element-plus/icons-vue'

import { useUserStore } from '@/stores/user'
import { useMenuStore } from '@/stores/menu'
import { denyTip, resolveActions } from '@/utils/permissions'
import {
  DEFAULT_FILE_SCOPE,
  FILE_MANAGE_COMPONENT,
  isPersonalFilePage,
  normalizePagePath,
  createFolder,
  deleteEntry,
  downloadFile,
  fetchFileList,
  fetchFileScope,
  fetchFileTree,
  moveFileEntry,
  renameFileEntry,
  uploadFiles,
  type FileEntry,
  type FileScopeInfo,
  type FileTreeNode,
} from '@/api/files'
import FilePreview from './FilePreview.vue'

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()
const menuStore = useMenuStore()

const panelRef = ref<HTMLElement | null>(null)
const entries = ref<FileEntry[]>([])
const loading = ref(false)
const uploading = ref(false)
const currentPath = ref('')
const active = ref<FileEntry | null>(null)
/** 当前作用域（= 页面路径，如 `/files/personal`、`/files/hr`、`/test`）与它的展示信息 */
const scopeInfo = ref<FileScopeInfo | null>(null)

/**
 * **作用域 = 当前路由路径**（纯路径，不含 `?`）。
 *
 * 判定一个页面是不是文件管理页看菜单 / 顶栏项的视图标识（`component` /
 * `view_component` = `file-manage`），与路径写法无关 —— 自定义路径 `/test` 与
 * `/files/hr` 平级，各占一个管理根目录。
 *
 * 路由路径**本身就是唯一身份**：`/files/personal` 是个人文件页，`/files/hr` 是人事文件页，
 * 不存在「同一个 path 靠查询串区分不同作用域」的情况。查询串（`?path=` 子目录、
 * 或未来页面内部功能扩展用的参数）**完全不参与**作用域判定。
 */
const scope = computed(() => normalizePagePath(route.path))

const fileInput = ref<HTMLInputElement | null>(null)
const dialogVisible = ref(false)
/** 正在下载 / 正在删除的条目路径（同一时刻只允许一个，按钮各自转圈） */
const downloadingPath = ref('')
const deletingPath = ref('')
/** 增 / 删 / 改：管理员恒真，普通用户按当前页面（含 scope）的角色配置 */
// 文件页按「页面路径」授权：用去掉 ?path= 的页面路径查 permissionMap，
// 不能直接用浏览器地址（后面还挂着 ?path=子目录，会匹配不到页面级配置）
const actions = computed(() => resolveActions(userStore.user, scope.value))

interface MoveNode {
  name: string
  path: string
  children: MoveNode[]
}

const moveVisible = ref(false)
const moving = ref(false)
const moveSource = ref<FileEntry | null>(null)
const moveTarget = ref('')
const moveTree = ref<MoveNode[]>([{ name: '根目录', path: '', children: [] }])
const moveTreeRef = ref<{ setCurrentKey: (key: string) => void } | null>(null)
const moveTargetLabel = computed(() => moveTarget.value || '根目录')
const moveTargetReady = computed(() => !!moveSource.value)

/**
 * 窄屏判定：监听容器实际宽度（侧边栏折叠会改变可用宽度，
 * 用 window.innerWidth 会误判）。阈值 880px：低于它右栏只剩 ~300px，预览没意义。
 */
const narrow = ref(false)
let observer: ResizeObserver | null = null

const breadcrumb = computed(() => {
  if (!currentPath.value) return []
  const parts = currentPath.value.split('/').filter(Boolean)
  return parts.map((name, index) => ({ name, path: parts.slice(0, index + 1).join('/') }))
})

function iconOf(name: string) {
  const ext = (name.split('.').pop() || '').toLowerCase()
  if (['doc', 'docx', 'wps', 'rtf'].includes(ext)) return { icon: Document, cls: 'c-doc' }
  if (['xls', 'xlsx', 'csv', 'tsv'].includes(ext)) return { icon: Grid, cls: 'c-sheet' }
  if (['pdf'].includes(ext)) return { icon: Tickets, cls: 'c-pdf' }
  if (['png', 'jpg', 'jpeg', 'gif', 'bmp', 'webp', 'svg'].includes(ext)) return { icon: Picture, cls: 'c-img' }
  return { icon: Files, cls: 'c-file' }
}

function formatSize(size: number) {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

async function load(path: string) {
  loading.value = true
  try {
    const res = await fetchFileList(path, scope.value)
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '读取目录失败')
      return
    }
    entries.value = res.data.entries || []
    currentPath.value = res.data.path
    // 目录变了，之前选中的项已不在当前层
    active.value = null
  } catch (error: any) {
    if (!isErrorNotified(error)) ElMessage.error(error?.message || '读取目录失败')
  } finally {
    loading.value = false
  }
}

/**
 * 清空当前页面的全部内存状态。
 *
 * **个人文件是按用户绑定的数据**：换账号 / 超管切企业之后，上一身份留下的列表、
 * 根目录、选中的预览对象必须全部丢掉，绝不能"先显示旧的再刷新"。
 */
function clearPageState() {
  entries.value = []
  active.value = null
  scopeInfo.value = null
  currentPath.value = ''
  dialogVisible.value = false
}

/** 换身份后重新加载（当前路由的作用域 + 根目录） */
async function reloadForIdentity() {
  clearPageState()
  await loadScopeInfo()
  load('')
}

/**
 * **本组件当前是否「占着」当前路由**。
 *
 * 本组件被 `AppLayout` 的 `<keep-alive>` 缓存（key = 用户 id + 路由 path），切到别的
 * 标签时不会被卸载 —— 实例上绑定的 `watch(route.path)` / `watch(route.query.path)`
 * 依然是全局的，用户每访问一个无关页面都会触发一次。如果不管，就会拿
 * `/menu/sidebar` 这类**非文件页**路径去请求 `/files/scope/`，后端判定
 * 「未注册为文件管理页」，于是每次跳转都弹两条红色警告。
 *
 * 所以凡是「按当前路由决定要不要干活」的逻辑都先看这个值；失活时整体跳过，
 * 由 `onActivated` 在切回来时兜底重拉。
 *
 * 判定不看 path 而看**路由归属**：`/files/personal` 与 `/files/:domain` 都直接指向本组件，
 * 自定义文件页（`/test` 等）走兜底路由复用同一个组件，三者都算激活；
 * 而 `/menu/sidebar`、`/ai/chat`、`/dashboard` 的组件不是本组件，一律不算。
 */
const pageActive = computed(() => {
  const component = route.matched[route.matched.length - 1]?.components?.default
  const tag = String(component ?? '')
  // 静态 `/files` 路由的渲染函数指向 FileManageView；兜底路由的渲染函数指向 MenuResolverView
  if (tag.includes('FileManageView')) return true
  // 兜底路由：只有当当前路径命中 `file-manage` 视图标识时才是文件页
  return menuStore.viewOf(route.fullPath) === FILE_MANAGE_COMPONENT
})

/**
 * 页面标题：**只认当前作用域对应的那一份**。
 *
 * `scopeInfo` 是异步取回来的，切页面（比如从个人文件点「测试」）时有短暂空窗：
 * 此时若继续用 `scopeInfo?.title`，显示的还是上一个页面的标题（「个人文件」）。
 * 所以先比对 `scopeInfo.key` 与当前 `scope`，不一致就退回中性文案「文件管理」，
 * 等新作用域回来再换成真实标题 —— 绝不把上一页的名字留在页面上。
 */
const pageTitle = computed(() => {
  if (scopeInfo.value && scopeInfo.value.key === scope.value && scopeInfo.value.title) {
    return scopeInfo.value.title
  }
  return '文件管理'
})

/** 页头只显示标题，不再展示磁盘根目录路径（路径信息对业务用户无意义，且很长） */

async function loadScopeInfo() {
  // 页面不处于激活状态时**一个请求都不发**：本组件被 keep-alive 缓存着，
  // 用别的页面（/menu/sidebar 等）的路径去问作用域只会换来一条 400 红色警告。
  if (!pageActive.value) return
  try {
    const res = await fetchFileScope(scope.value)
    scopeInfo.value = res.code === 200 && res.data ? res.data : null
  } catch {
    scopeInfo.value = null
  }
}

/**
 * 进入目录：只写 `?path=`，刷新 / 复制链接都能还原。
 *
 * **不再往 query 里塞 scope**：作用域已经由路由 path 决定，
 * 旧版为了「切顶栏项」而写 `?scope=` 的做法会让同一页面出现两个身份，
 * 反而在刷新后被判成另一条路径。
 */
function openPath(path: string) {
  router.replace({ query: path ? { path } : {} })
  load(path)
}

function onRowClick(item: FileEntry) {
  active.value = item
  // 窄屏没有右栏，点击改为弹框展示
  if (narrow.value) dialogVisible.value = true
}

function onRowDblClick(item: FileEntry) {
  if (item.kind !== 'dir') return
  if (narrow.value) dialogVisible.value = false
  openPath(item.path)
}

function reload() {
  load(currentPath.value)
}

function pickFiles() {
  // 脚本里必须 `.value`：模板会自动解包 computed，脚本不会
  if (!actions.value.add) return
  fileInput.value?.click()
}

async function onFilesPicked(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (!files.length) return

  uploading.value = true
  try {
    const res = await uploadFiles(currentPath.value, files, scope.value)
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '上传失败')
      return
    }
    const renamed = (res.data.saved || []).filter((item) => item.renamed)
    if (renamed.length) {
      ElMessage.warning(`已上传 ${res.data.count} 个文件；同名文件已自动改名：${renamed.map((i) => i.name).join('、')}`)
    } else {
      ElMessage.success(`已上传 ${res.data.count} 个文件`)
    }
    await load(currentPath.value)
  } catch (error: any) {
    if (!isErrorNotified(error)) ElMessage.error(error?.message || '上传失败')
  } finally {
    uploading.value = false
  }
}

/**
 * 下载单个文件。
 *
 * 走后端 `/files/download/`（`Content-Disposition: attachment`），拿 Blob 再本地触发保存：
 * 接口靠 `Authorization` 头鉴权，直接 `window.open` 带不上头会 401。
 * 行内按钮的 loading 绑在 `downloadingPath` 上，避免重复点击把大文件拉两遍。
 */
async function onDownload(item: FileEntry) {
  if (item.kind !== 'file' || downloadingPath.value) return
  downloadingPath.value = item.path
  try {
    const blob = await downloadFile(item.path, scope.value)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = item.name
    link.rel = 'noopener'
    // 必须挂到文档里再点，否则部分浏览器（Firefox）不会触发下载
    document.body.appendChild(link)
    link.click()
    link.remove()
    // 立刻 revoke 会让下载中断，等浏览器接手后再释放
    window.setTimeout(() => URL.revokeObjectURL(url), 2000)
    ElMessage.success(`已开始下载「${item.name}」`)
  } catch (error: any) {
    if (!isErrorNotified(error)) ElMessage.error(error?.message || '下载失败')
  } finally {
    downloadingPath.value = ''
  }
}

/**
 * 删除文件 / 文件夹（文件夹会连内部内容一起删，所以确认文案要写清楚）。
 *
 * 几个必须守住的点：
 *   1. **以服务端结果为准**：只有接口真的成功才提示「已删除」，绝不做「先消失再背后删」的乐观更新；
 *   2. 失败时**也要重拉列表** —— 典型场景是别人已经删掉了（404），
 *      否则页面会留一行点不动的幽灵记录，用户只会觉得「删了没反应」；
 *   3. 失败原因（文件不存在 / 被占用 / 无权限）由全局拦截器按后端 `msg` 原样提示，
 *      这里不再补一条，避免同一次失败弹两次；
 *   4. 删的不是当前预览项时，重拉后要把它恢复回来（`load` 会把选中清掉）。
 */
async function onDelete(item: FileEntry) {
  if (!actions.value.delete) return
  if (deletingPath.value) return
  const isDir = item.kind === 'dir'
  try {
    await ElMessageBox.confirm(
      isDir
        ? `将删除文件夹「${item.name}」及其中全部内容，删除后不可恢复。`
        : `将删除文件「${item.name}」，删除后不可恢复。`,
      isDir ? '删除文件夹' : '删除文件',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger',
      },
    )
  } catch {
    return
  }

  const activeBefore = active.value
  deletingPath.value = item.path
  try {
    await deleteEntry(item.path, scope.value)
    ElMessage.success(`已删除「${item.name}」`)
    if (activeBefore?.path === item.path) {
      active.value = null
      dialogVisible.value = false
    }
  } catch {
    /* 失败提示已由全局拦截器给出，这里往下走统一刷新，保证页面状态跟服务端一致 */
  } finally {
    deletingPath.value = ''
  }

  await load(currentPath.value)
  // 删的是别的文件时，别把用户正在看的预览也一起弄没了
  if (activeBefore && activeBefore.path !== item.path) {
    const still = entries.value.find((entry) => entry.path === activeBefore.path)
    if (still) active.value = still
  }
}

/** 重命名：同一目录内改名，「改」权限 */
async function promptRename(item: FileEntry) {
  if (!actions.value.edit) return
  let value = ''
  try {
    const result = await ElMessageBox.prompt('请输入新名称', `重命名「${item.name}」`, {
      confirmButtonText: '保存',
      cancelButtonText: '取消',
      inputValue: item.name,
      inputValidator: (val: string) => {
        const name = (val || '').trim()
        if (!name) return '名称不能为空'
        if (/[<>:"/\\|?*]/.test(name)) return '不能包含 < > : " / \\ | ? *'
        if (name.length > 120) return '名称过长（最多 120 个字符）'
        return true
      },
    })
    value = String(result.value).trim()
  } catch {
    return
  }

  try {
    const res = await renameFileEntry(item.path, value, scope.value)
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '重命名失败')
      return
    }
    ElMessage.success(`已重命名为「${res.data.name}」`)
    if (active.value?.path === item.path) active.value = null
    await load(currentPath.value)
  } catch {
    /* 失败提示由全局拦截器给出 */
  }
}

/** 扁平目录树 → el-tree 需要的嵌套结构（根节点固定为「根目录」） */
function buildMoveTree(nodes: FileTreeNode[]): MoveNode[] {
  const root: MoveNode = { name: '根目录', path: '', children: [] }
  const map = new Map<string, MoveNode>([['', root]])
  nodes
    .filter((node) => node.kind === 'dir')
    .forEach((node) => {
      const parentPath = node.path.split('/').slice(0, -1).join('/')
      const parent = map.get(parentPath) || root
      const current: MoveNode = { name: node.name, path: node.path, children: [] }
      parent.children.push(current)
      map.set(node.path, current)
    })
  return [root]
}

/** 打开「移动」对话框：默认选中当前所在目录 */
async function openMove(item: FileEntry) {
  if (!actions.value.edit) return
  moveSource.value = item
  moveTarget.value = currentPath.value
  moving.value = false
  moveVisible.value = true
  try {
    const res = await fetchFileTree('', scope.value)
    moveTree.value =
      res.code === 200 && res.data
        ? buildMoveTree(res.data.nodes || [])
        : [{ name: '根目录', path: '', children: [] }]
  } catch {
    moveTree.value = [{ name: '根目录', path: '', children: [] }]
  }
  // 等树挂载后再高亮当前目录
  window.setTimeout(() => moveTreeRef.value?.setCurrentKey(moveTarget.value), 0)
}

function onMoveNodeClick(node: MoveNode) {
  moveTarget.value = node.path
}

async function confirmMove() {
  const item = moveSource.value
  if (!item || moving.value) return
  moving.value = true
  try {
    const res = await moveFileEntry(item.path, moveTarget.value, scope.value)
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '移动失败')
      return
    }
    ElMessage.success(`已移动到「${moveTargetLabel.value}」`)
    moveVisible.value = false
    if (active.value?.path === item.path) active.value = null
    await load(currentPath.value)
  } catch {
    /* 失败提示由全局拦截器给出 */
  } finally {
    moving.value = false
  }
}

async function promptCreateFolder() {
  try {
    const { value } = await ElMessageBox.prompt('请输入文件夹名称', '新建文件夹', {
      confirmButtonText: '创建',
      cancelButtonText: '取消',
      inputPlaceholder: '例如：合同归档',
      inputValidator: (val: string) => {
        const name = (val || '').trim()
        if (!name) return '名称不能为空'
        if (/[<>:"/\\|?*]/.test(name)) return '不能包含 < > : " / \\ | ? *'
        if (name.length > 120) return '名称过长（最多 120 个字符）'
        return true
      },
    })
    const res = await createFolder(currentPath.value, String(value).trim(), scope.value)
    if (res.code !== 200) {
      ElMessage.error(res.msg || '新建文件夹失败')
      return
    }
    ElMessage.success(`已创建「${res.data.name}」`)
    await load(currentPath.value)
  } catch (error: any) {
    if (error === 'cancel' || error?.action === 'cancel') return
    if (error?.message && error.message !== 'cancel' && !isErrorNotified(error)) ElMessage.error(error.message)
  }
}

async function syncFromRoute() {
  if (!pageActive.value) return
  const path = typeof route.query.path === 'string' ? route.query.path : ''
  await loadScopeInfo()
  load(path)
}

/** 换作用域 = 换一个管理根目录：清掉当前选中与路径，重新读 */
async function switchScope() {
  if (!pageActive.value) return
  active.value = null
  currentPath.value = ''
  await loadScopeInfo()
  load('')
}

watch(
  () => route.query.path,
  (value) => {
    // keep-alive 下这个 watch 对全站导航都会触发：不是本页的查询串就别管
    if (!pageActive.value) return
    const path = typeof value === 'string' ? value : ''
    if (path !== currentPath.value) load(path)
  },
)

/**
 * 换账号：个人文件属于上一个用户，必须整个丢掉重来。
 *
 * 布局里 keep-alive 的 key 也带用户 id（正常路径下会重建），这里再兜一层。
 */
watch(
  () => userStore.userId,
  (next, prev) => {
    if (prev && next !== prev) void reloadForIdentity()
  },
)

/**
 * 切企业：**只重载企业维度的作用域**。
 *
 * 「个人文件」绑定的是用户而不是企业（目录锚点见后端 `scopes.personal_root`），
 * 切企业不该让它重新拉取或换目录；行政 / 人事 / 自定义路由是企业级目录，
 * 必须换成新企业的数据。
 */
watch(
  () => userStore.user?.enterpriseId,
  (next, prev) => {
    if (!prev || !next || next === prev) return
    // 严格比较：只有 `/files/personal` 才是不随企业切换的个人文件页
    if (isPersonalFilePage(scope.value)) return
    entries.value = []
    active.value = null
    void loadScopeInfo()
    load('')
  },
)

// 切到另一个文件管理页（个人文件 ↔ 行政文件 ↔ 自定义路径）：
// 同一组件被多个路由共用时，路由 path 变了就换一套根目录。
// **只看 path**：query 里的 `?path=` 是子目录，由上面那个 watch 负责，不能当成换作用域。
// ⚠ keep-alive 下这个 watch 对**全站导航**都会触发，必须先确认当前路由还是文件页；
// 从别的页面切回来这一趟由 `onActivated` 负责（它会重新读作用域）。
watch(
  () => route.path,
  (next, prev) => {
    if (!prev || next === prev) return
    if (!pageActive.value) return
    void switchScope()
  },
)

/**
 * 作用域就是当前路由路径（如 `/files/personal`）。
 *
 * 路由切换（`/files/personal` ↔ `/files/hr`）会改变 `scope`，必须重拉对应作用域；
 * 菜单数据异步就绪时也可能改变归属判定，这里统一以 `scope` 变化为准。
 */
watch(
  () => scope.value,
  (next, prev) => {
    if (!prev || next === prev) return
    if (!pageActive.value) return
    active.value = null
    currentPath.value = ''
    void loadScopeInfo()
    load('')
  },
)

onMounted(() => {
  syncFromRoute()
  if (panelRef.value) {
    observer = new ResizeObserver((records) => {
      const width = records[0]?.contentRect.width ?? 0
      const next = width < 880
      if (next !== narrow.value) {
        narrow.value = next
        // 切到宽屏时关掉弹框，内容移到右栏
        if (!next) dialogVisible.value = false
      }
    })
    observer.observe(panelRef.value)
  }
})

onBeforeUnmount(() => {
  observer?.disconnect()
  observer = null
})

onActivated(() => {
  // 从别的标签页切回来：列表可能已经变了（别的标签页上传/删除、或换了账号），
  // 一律重新拉一次。文件列表很轻，正确性优先于省这一次请求。
  if (!pageActive.value) return
  const path = typeof route.query.path === 'string' ? route.query.path : ''
  // 注意这里**始终重读作用域**：切回来的路径可能是另一个文件页（如 /test），
  // `scopeInfo` 还是上一个页面的标题 / 根目录，不清就会残留。
  if (path !== currentPath.value || scopeInfo.value?.key !== scope.value) {
    entries.value = []
    active.value = null
    currentPath.value = ''
    void loadScopeInfo()
    load(path)
  } else if (entries.value.length || !scopeInfo.value) {
    void loadScopeInfo()
    load(path)
  }
})
</script>

<style scoped>
/* 撑满 .app-content 的高度（它本身是 flex:1 + overflow:auto）：
   height:100% + overflow:hidden，页面整体不滚动，滚动只发生在左右两个容器内部 */
.files-page {
  display: flex;
  /* 抵消 .app-content 的 padding-bottom（panel 自己已有内边距），
     让左右两栏真正贴到可视区底部；负 margin 避免多出 16px 触发整页滚动 */
  height: calc(100% + 16px);
  margin-bottom: -16px;
  padding: 0;
  overflow: hidden;
  min-height: 0;
}

.panel {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 20px 22px 16px;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.page-title {
  margin: 0 0 6px;
  font-size: 18px;
  font-weight: 600;
}

.page-subtitle {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--el-text-color-secondary);
}

/* 根目录路径：小字号、可选中复制，长了就省略（hover 看全路径） */
.root-path {
  margin: 4px 0 0;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--el-text-color-placeholder);
  font-family: 'Cascadia Code', Consolas, 'Microsoft YaHei', monospace;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  user-select: text;
}

.head-main {
  min-width: 0;
}

.move-hint {
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.move-tree {
  max-height: 320px;
  overflow: auto;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  padding: 4px;
}

.head-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.crumbs {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  flex-shrink: 0;
  gap: 6px;
  padding: 7px 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
  font-size: 13px;
}

.crumb {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--el-text-color-regular);
  font-size: 13px;
  cursor: pointer;
}

.crumb:hover {
  background: var(--el-color-primary-light-9);
  color: var(--el-color-primary);
}

.crumb.active {
  color: var(--el-color-primary);
  font-weight: 600;
}

.crumb-sep {
  color: var(--el-text-color-placeholder);
}

.crumb-count {
  margin-left: auto;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

/* 左右分栏 */
/* 固定高度区域：占满剩余空间，内部再各自滚动（不再用 60vh 那种"半截高度"） */
.body {
  flex: 1;
  display: flex;
  gap: 12px;
  min-height: 0;
  overflow: hidden;
}

.list-pane {
  flex: 0 0 46%;
  max-width: 620px;
  min-width: 280px;
  display: flex;
  flex-direction: column;
  min-height: 0;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  /* 左列表自己滚，外层不滚 */
  overflow: auto;
  overscroll-behavior: contain;
}

/* 窄屏：左栏占满 */
.list-pane.narrow {
  flex: 1 1 auto;
  max-width: none;
}

.preview-pane {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
}

.file-list {
  margin: 0;
  padding: 4px;
  list-style: none;
}

/* 单行列表：图标 + 名称 + 类型/大小 + 时间 */
.row {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 34px;
  padding: 0 8px;
  border-radius: 6px;
  cursor: pointer;
  user-select: none;
}

.row:hover {
  background: var(--el-fill-color-light);
}

.row.active {
  background: var(--el-color-primary-light-9);
}

.row-icon {
  font-size: 15px;
  color: var(--el-text-color-secondary);
  flex-shrink: 0;
}

.row-icon.dir {
  color: var(--el-color-warning);
}

.row-icon.c-doc { color: #2b579a; }
.row-icon.c-sheet { color: #217346; }
.row-icon.c-pdf { color: #c0392b; }
.row-icon.c-img { color: #8e44ad; }

.row-name {
  flex: 1;
  min-width: 0;
  font-size: 13px;
  color: var(--el-text-color-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.row.active .row-name {
  color: var(--el-color-primary);
  font-weight: 500;
}

.row-kind {
  flex-shrink: 0;
  width: 74px;
  text-align: right;
  font-size: 11.5px;
  color: var(--el-text-color-secondary);
}

.row-time {
  flex-shrink: 0;
  width: 132px;
  text-align: right;
  font-size: 11.5px;
  color: var(--el-text-color-placeholder);
}

/*
 * 操作列：靠右对齐，两个按钮紧挨。
 *
 * 两个坑：
 *   1. Element Plus 自带 `.el-button + .el-button { margin-left: 12px }`，会和容器 `gap` 叠加；
 *   2. 按钮**不能给固定 width** —— 它是 `link` 类型（没有可见边框），文字在宽度里居中，
 *      固定 52px 时「下载」「删除」各自两侧多出约 13px 的**隐形内边距**，
 *      于是 flex gap 明明只有 8px，看起来却像隔了 36px。
 *      改成贴合文字后，视觉间距＝内边距 + gap，才是真正看到的那个距离。
 */
.row-actions {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
  width: auto;
}

.row-actions .row-action.el-button + .row-action.el-button {
  margin-left: 0;
}

.row-action.el-button {
  /* 贴合文字：文字 24px 左右 + 两侧 2px，视觉间距 ≈ 2 + 4 + 2 = 8px */
  width: auto;
  min-width: 0;
  height: 26px;
  padding: 0 2px;
  font-size: 12px;
  font-weight: 400;
  /* 触屏点按不延迟、不触发双击缩放 */
  touch-action: manipulation;
}

/* 悬停才强调操作按钮，平时保持列表干净 */
.row-actions .row-action.el-button {
  opacity: 0.72;
}

.row:hover .row-actions .row-action.el-button,
.row.active .row-actions .row-action.el-button {
  opacity: 1;
}

/* 窄屏隐藏时间列，保证名称有足够宽度 */
.list-pane.narrow .row-time {
  display: none;
}

/* 窄屏 / 触屏：行加高、按钮放大到 ≥44px 热区，仍然并排靠右 */
.list-pane.narrow .row {
  height: 44px;
}

.list-pane.narrow .row-actions {
  gap: 6px;
  width: auto;
}

.list-pane.narrow .row-action.el-button {
  width: auto;
  /* 触屏留一点横向余量（约 34px 宽，仍高于 24px 最小热区），视觉间距 ≈ 3 + 6 + 3 = 12px */
  padding: 0 3px;
  height: 34px;
  font-size: 13px;
}

.list-pane.narrow .row-kind {
  width: 62px;
}

.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 70px 0;
  color: var(--el-text-color-secondary);
}

.empty-icon {
  font-size: 42px;
  color: var(--el-text-color-placeholder);
}

.empty-title {
  margin: 6px 0 0;
  font-size: 14px;
  color: var(--el-text-color-regular);
}

.empty-sub {
  margin: 0;
  font-size: 12px;
}

.foot {
  display: flex;
  justify-content: space-between;
  flex-shrink: 0;
  padding-top: 6px;
  border-top: 1px solid var(--el-border-color-lighter);
}

.hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

/* 弹框内部固定高度，内容自己滚动 */
.dialog-body {
  height: 68vh;
  min-height: 320px;
  display: flex;
}

.file-input {
  display: none;
}
</style>
