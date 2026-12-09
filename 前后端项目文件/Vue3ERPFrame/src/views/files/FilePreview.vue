<template>
  <div class="preview">
    <!-- 未选中 -->
    <div v-if="!entry" class="hint">
      <el-icon class="hint-icon"><View /></el-icon>
      <p class="hint-title">选择左侧的文件夹或文件</p>
      <p class="hint-sub">文件夹显示内部层级，文件显示只读内容</p>
    </div>

    <template v-else>
      <header class="preview-head">
        <el-icon class="head-icon" :class="{ dir: entry.kind === 'dir' }">
          <Folder v-if="entry.kind === 'dir'" />
          <Document v-else />
        </el-icon>
        <span class="head-name" :title="entry.name">{{ entry.name }}</span>
        <span class="head-meta">
          <template v-if="entry.kind === 'dir'">文件夹 · {{ tree?.nodes?.length ?? 0 }} 项</template>
          <template v-else-if="preview?.kind === 'office'">
            {{ formatSize(entry.size) }} ·
            {{ preview.converted ? `${preview.sourceKind || 'doc'} 转 docx` : 'Word 文档' }}
          </template>
          <template v-else-if="preview?.kind === 'excel'">{{ formatSize(entry.size) }} · Excel 工作簿</template>
          <template v-else-if="preview?.kind === 'rich'">
            {{ formatSize(entry.size) }} · {{ (preview.language || '').toUpperCase() }} 文本
          </template>
          <template v-else-if="preview?.kind === 'code'">
            {{ formatSize(entry.size) }} · {{ preview.language || 'code' }} 代码
          </template>
          <template v-else-if="preview?.kind === 'pdf'">{{ formatSize(entry.size) }} · PDF</template>
          <template v-else-if="preview?.kind === 'image'">{{ formatSize(entry.size) }} · 图片</template>
          <template v-else>{{ formatSize(entry.size) }} · {{ entry.modifiedAt }}</template>
        </span>
        <el-tag
          v-if="zoomBadge"
          size="small"
          effect="plain"
          class="zoom-tag"
          title="当前缩放（Ctrl + 滚轮调整），点击恢复默认"
          @click="resetZoom"
        >
          {{ zoomBadge }}
        </el-tag>
        <el-tag size="small" type="info" effect="plain">只读</el-tag>
      </header>

      <div
        ref="previewBody"
        v-loading="busy"
        :element-loading-text="loadingText"
        class="preview-body"
        @wheel="onPreviewWheel"
      >
        <!-- 失败态优先：加载失败 / 解析失败 / 转换失败 / 浏览器不支持，都在这一个块里说清楚 -->
        <div v-if="failMessage" class="preview-fail">
          <el-icon class="preview-fail-icon"><WarningFilled /></el-icon>
          <p class="preview-fail-title">{{ failMessage }}</p>
          <p v-if="failHint" class="preview-fail-sub">{{ failHint }}</p>
          <div class="preview-fail-actions">
            <el-button size="small" @click="retry">重新尝试</el-button>
            <el-button size="small" type="primary" plain @click="downloadOriginal">下载原文件</el-button>
          </div>
        </div>

        <!-- 文件夹：内部层级（扁平 + 缩进） -->
        <template v-else-if="entry.kind === 'dir'">
          <div v-if="!loading && !nodes.length" class="notice">这个文件夹是空的</div>
          <ul v-else class="tree">
            <li
              v-for="node in nodes"
              :key="node.path"
              class="tree-row"
              :style="{ paddingLeft: `${8 + node.depth * 18}px` }"
            >
              <el-icon class="tree-icon" :class="{ dir: node.kind === 'dir' }">
                <Folder v-if="node.kind === 'dir'" />
                <Document v-else />
              </el-icon>
              <span class="tree-name" :title="node.name">{{ node.name }}</span>
              <span v-if="node.kind === 'file'" class="tree-size">{{ formatSize(node.size) }}</span>
            </li>
          </ul>
          <p v-if="tree?.truncated" class="truncated">
            内容较多，仅显示前 {{ tree.limit }} 项（不影响左侧浏览与文件本身）
          </p>
        </template>

        <!-- Word：vue3-office-preview（.doc 用服务端转出的临时 docx） -->
        <div v-else-if="preview?.kind === 'office'" ref="officeWrap" class="office-wrap">
          <VueOfficeDocx
            v-if="officeBlob"
            :src="officeBlob"
            class="office-docx"
            :options="{ ignoreLastRenderedPageBreak: true, inWrapper: true }"
            @rendered="onOfficeRendered"
            @error="onOfficeError"
          />
        </div>

        <!-- Excel：同一组件库 -->
        <div
          v-else-if="preview?.kind === 'excel'"
          class="office-wrap office-wrap--excel"
          :style="excelStyleVars"
        >
          <VueOfficeExcel
            v-if="officeBlob"
            :src="officeBlob"
            class="office-excel"
            :options="{ xls: preview.sourceKind === 'xls', showContextmenu: false }"
            @rendered="onOfficeRendered"
            @error="onOfficeError"
            @switch-sheet="onSheetChange"
          />
        </div>

        <!-- JSON / XML / SQL / CSV / TXT：file-preview-lib（容器由库自己渲染） -->
        <div v-else-if="preview?.kind === 'rich'" class="rich-wrap" :style="richStyleVars">
          <div ref="richHost" class="rich-host" />
        </div>

        <!-- 其余代码文件：@highlightjs/vue-plugin -->
        <div v-else-if="preview?.kind === 'code'" class="code-wrap" :style="codeStyleVars">
          <component
            :is="HighlightCode"
            v-if="preview.content !== undefined"
            :code="preview.content"
            :language="preview.language || ''"
            :autodetect="false"
          />
        </div>

        <!-- 图片：取 blob 后交给浏览器原生 <img>，不把带鉴权的 URL 暴露给标签 -->
        <div v-else-if="preview?.kind === 'image'" v-loading="imageLoading" class="image-wrap">
          <img v-if="imageUrl" :src="imageUrl" :alt="preview.name" />
        </div>

        <!-- PDF：pdf.js 自己画到 canvas 上（背景/纸张样式与 Word 完全一致，不受浏览器阅读器主题影响） -->
        <div v-else-if="preview?.kind === 'pdf'" ref="pdfPagesEl" class="pdf-pages">
          <div
            v-for="page in pdfPages"
            :key="page.index"
            :ref="(el) => setPdfPageEl(page.index, el as HTMLElement)"
            class="pdf-page"
            :data-page="page.index"
            :style="{ width: `${pdfPageWidth}px`, height: `${Math.round(pdfPageWidth * page.ratio)}px` }"
          >
            <canvas :ref="(el) => setPdfCanvas(page.index, el as HTMLCanvasElement)" />
          </div>
        </div>

        <!-- 二进制 / 超大：明确说明 -->
        <div v-else-if="preview" class="notice">
          <el-icon class="notice-icon"><WarningFilled /></el-icon>
          <p class="notice-text">{{ preview.message }}</p>
          <p v-if="preview.hint" class="notice-sub">{{ preview.hint }}</p>
          <p class="notice-sub">文件名：{{ preview.name }} · {{ formatSize(preview.size) }}</p>
        </div>
      </div>

      <footer v-if="preview" class="preview-foot">
        <template v-if="preview.kind === 'office'">
          <span v-if="preview.converted">
            {{ preview.sourceKind || 'doc' }} → docx · {{ preview.engine || '服务端转换' }} ·
            vue3-office-preview · 只读
          </span>
          <span v-else>Word · vue3-office-preview · 只读</span>
          <span>{{ officeReady ? '已渲染' : '解析中' }} · Ctrl + 滚轮缩放</span>
        </template>
        <template v-else-if="preview.kind === 'excel'">
          <span>Excel · vue3-office-preview · 只读</span>
          <span>第 {{ excelSheet }} 个工作表 · Ctrl + 滚轮缩放</span>
        </template>
        <template v-else-if="preview.kind === 'rich'">
          <span>file-preview-lib · {{ preview.language || 'txt' }} · {{ preview.encoding }} 编码</span>
          <span>{{ preview.content?.length ?? 0 }} 字符 · Ctrl + 滚轮调字号</span>
        </template>
        <template v-else-if="preview.kind === 'code'">
          <span>highlight.js · {{ preview.language }} · {{ preview.encoding }} 编码</span>
          <span>{{ preview.content?.length ?? 0 }} 字符 · Ctrl + 滚轮调字号</span>
        </template>
        <template v-else-if="preview.kind === 'pdf'">
          <span>PDF · 只读 · 共 {{ pdfPages.length }} 页</span>
          <span>{{ formatSize(preview.size) }} · Ctrl + 滚轮缩放</span>
        </template>
      </footer>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Document, Folder, View, WarningFilled } from '@element-plus/icons-vue'
import hljsVuePlugin from '@highlightjs/vue-plugin'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import type { FilePreviewCore as FilePreviewCoreType } from 'file-preview-lib'

import {
  fetchFileDocx,
  fetchFilePreview,
  fetchFileRaw,
  fetchFileTree,
  type FileEntry,
  type FilePreview,
  type FileTreeNode,
} from '@/api/files'

/**
 * Word / Excel 组件按需加载：docx-preview / exceljs / xlsx 加起来 1.7 MB，
 * 静态 import 会让「文件管理」页面首屏就背上它。
 */
const VueOfficeDocx = defineAsyncComponent(() =>
  import('vue3-office-preview').then((mod) => mod.VueOfficeDocx),
)
const VueOfficeExcel = defineAsyncComponent(() =>
  import('vue3-office-preview').then((mod) => mod.VueOfficeExcel),
)

/** highlight.js 的 Vue 组件（语言已在 `@/plugins/highlightjs` 注册） */
const HighlightCode = hljsVuePlugin.component

const props = defineProps<{ entry: FileEntry | null; scope?: string }>()
/** 当前作用域（个人 / 行政 / 人事…）：路径都相对于该作用域的管理根目录 */
const scope = computed(() => props.scope || 'personal')

const loading = ref(false)
const preview = ref<FilePreview | null>(null)
const previewBody = ref<HTMLDivElement | null>(null)
const officeWrap = ref<HTMLDivElement | null>(null)
const tree = ref<{ nodes: FileTreeNode[]; truncated: boolean; limit: number } | null>(null)
const nodes = ref<FileTreeNode[]>([])

// ---- PDF（pdf.js 渲染到 canvas）----
/**
 * 不用浏览器内置阅读器（iframe）的原因：
 * 它会在页面四周画自己的深灰底，跟着浏览器主题变，CSS 改不了，
 * 于是 Word（浅灰 #fafafa）与 PDF 的背景深浅永远对不上。自己画就能和 Word 完全一致。
 */
interface PdfPageBox {
  /** 0-based 页序号 */
  index: number
  /** 高 / 宽，用来占位（没渲染前也保持正确高度，滚动条不跳） */
  ratio: number
}
const pdfPagesEl = ref<HTMLDivElement | null>(null)
const pdfPages = ref<PdfPageBox[]>([])
/** 页面可用宽度（不含内边距），随容器变化 */
const pdfBaseWidth = ref(600)
const pdfZoom = ref(1)
const pdfLoading = ref(false)
const pdfPageWidth = computed(() => Math.max(160, Math.round(pdfBaseWidth.value * pdfZoom.value)))

const pdfDoc = shallowRef<PDFDocumentProxy | null>(null)
const pdfCanvases = new Map<number, HTMLCanvasElement>()
const pdfPageEls = new Map<number, HTMLElement>()
const pdfVisible = new Set<number>()
let pdfObserver: IntersectionObserver | null = null
let pdfToken = 0
/** 每次「需要重画」时自增，用来判断某页的 canvas 是不是当前这一版 */
let pdfRenderSeq = 0
let pdfRenderTimer: ReturnType<typeof setTimeout> | null = null
let pdfResizeTimer: ReturnType<typeof setTimeout> | null = null

// ---- Office 组件（Word / Excel）----
/** 组件要吃 Blob / ArrayBuffer；用 shallowRef，别让 Vue 递归代理二进制对象 */
const officeBlob = shallowRef<Blob | null>(null)
const officeLoading = ref(false)
/** 图片预览：blob URL（换文件 / 卸载时必须 revoke） */
const imageUrl = ref('')
const imageLoading = ref(false)
const officeReady = ref(false)
const excelSheet = ref(1)

// ---- file-preview-lib 的容器与实例 ----
const richHost = ref<HTMLDivElement | null>(null)
const richLoading = ref(false)
let richCore: FilePreviewCoreType | null = null

// ---- 失败态（所有渲染器共用一套）----
const failMessage = ref('')
const failHint = ref('')

const busy = computed(
  () =>
    loading.value ||
    pdfLoading.value ||
    officeLoading.value ||
    richLoading.value ||
    // Office 组件是异步加载的：从拿到 blob 到 rendered 之间都算「忙」，否则会闪一下空白
    (!!officeBlob.value && !officeReady.value && !failMessage.value),
)

const loadingText = computed(() => {
  if (officeLoading.value) return '正在读取文档…'
  if (richLoading.value) return '正在读取文件…'
  if (officeBlob.value && !officeReady.value) return '正在解析文档…'
  return '加载中…'
})

function formatSize(size: number) {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

// ---------------------------------------------------------------------------
// PDF：pdf.js 自己画到 canvas
//
// 为什么不用 `<iframe>` + 浏览器内置阅读器：阅读器会在纸页四周画自己的深灰底，
// 颜色跟着浏览器/系统主题走（深色模式下几乎是黑的），CSS 无法覆盖，
// 于是 Word 的浅灰底（#fafafa）和 PDF 永远对不上。自己渲染就能和 Word 完全一致。
// ---------------------------------------------------------------------------
let pdfjsPromise: Promise<typeof import('pdfjs-dist')> | null = null

/** pdf.js 体积不小，按需加载一次；worker 用 Vite 的 `?url` 资源，构建后也能找到 */
function loadPdfJs() {
  if (!pdfjsPromise) {
    pdfjsPromise = Promise.all([
      import('pdfjs-dist'),
      import('pdfjs-dist/build/pdf.worker.min.js?url'),
    ]).then(([pdfjs, worker]) => {
      pdfjs.GlobalWorkerOptions.workerSrc = worker.default
      return pdfjs
    })
  }
  return pdfjsPromise
}

/** 清空 PDF 状态：销毁 document、断开观察者、取消计时器、释放 canvas */
function clearPdf() {
  pdfToken++
  if (pdfRenderTimer) {
    clearTimeout(pdfRenderTimer)
    pdfRenderTimer = null
  }
  if (pdfResizeTimer) {
    clearTimeout(pdfResizeTimer)
    pdfResizeTimer = null
  }
  pdfObserver?.disconnect()
  pdfObserver = null
  pdfVisible.clear()
  pdfCanvases.clear()
  pdfPageEls.clear()

  const doc = pdfDoc.value
  pdfDoc.value = null
  if (doc) void doc.destroy()

  pdfPages.value = []
  pdfZoom.value = 1
}

function setPdfPageEl(index: number, el: unknown) {
  if (el instanceof HTMLElement) pdfPageEls.set(index, el)
  else pdfPageEls.delete(index)
}

function setPdfCanvas(index: number, el: unknown) {
  if (el instanceof HTMLCanvasElement) pdfCanvases.set(index, el)
  else pdfCanvases.delete(index)
}

/** 只取每页的宽高比：先按比例占位，没渲染的页也不会让滚动条跳 */
async function layoutPdfPages(doc: PDFDocumentProxy) {
  const boxes: PdfPageBox[] = []
  for (let i = 1; i <= doc.numPages; i++) {
    const page = await doc.getPage(i)
    const viewport = page.getViewport({ scale: 1 })
    boxes.push({ index: i - 1, ratio: viewport.height / viewport.width })
  }
  pdfPages.value = boxes
}

/** 渲染单页：canvas 的像素尺寸按 dpr 放大，保证缩放后仍然清晰 */
async function renderPdfPage(index: number) {
  const doc = pdfDoc.value
  const canvas = pdfCanvases.get(index)
  if (!doc || !canvas) return
  const cssWidth = pdfPageWidth.value
  if (cssWidth < 40) return

  const token = pdfToken
  const seq = pdfRenderSeq
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  try {
    const page = await doc.getPage(index + 1)
    if (token !== pdfToken) return
    const base = page.getViewport({ scale: 1 })
    const viewport = page.getViewport({ scale: (cssWidth * dpr) / base.width })
    canvas.width = Math.max(1, Math.round(viewport.width))
    canvas.height = Math.max(1, Math.round(viewport.height))
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    await page.render({ canvasContext: ctx, viewport }).promise
    canvas.dataset.seq = String(seq)
  } catch {
    /* 单页失败不影响其它页；整篇失败在 loadPdf 里给提示 */
  }
}

/** 可见页才渲染（rootMargin 提前 600px），避免几百页的 PDF 一次性吃满内存 */
function observePdfPages() {
  pdfObserver?.disconnect()
  if (!pdfPagesEl.value) return
  pdfObserver = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        const el = entry.target as HTMLElement
        const index = Number(el.dataset.page)
        if (Number.isNaN(index)) return
        if (!entry.isIntersecting) {
          pdfVisible.delete(index)
          return
        }
        pdfVisible.add(index)
        const canvas = pdfCanvases.get(index)
        if (!canvas || canvas.dataset.seq !== String(pdfRenderSeq)) void renderPdfPage(index)
      })
    },
    { root: previewBody.value ?? null, rootMargin: '600px 0px', threshold: 0.01 },
  )
  pdfPageEls.forEach((el) => pdfObserver?.observe(el))
}

/** 缩放/尺寸变化后重画可见页（去抖：连续滚轮只画最后一帧） */
function schedulePdfRerender(delay = 160) {
  if (pdfRenderTimer) clearTimeout(pdfRenderTimer)
  pdfRenderTimer = setTimeout(() => {
    pdfRenderTimer = null
    pdfRenderSeq++
    pdfVisible.forEach((index) => void renderPdfPage(index))
  }, delay)
}

/** 页面可用宽度跟随容器（侧边栏折叠、窗口缩放、弹框都会触发） */
function syncPdfWidth() {
  const el = previewBody.value
  if (!el) return
  // 减去 .pdf-pages 的左右内边距（12 + 12）
  const next = Math.max(240, el.clientWidth - 24)
  if (Math.abs(next - pdfBaseWidth.value) > 2) {
    pdfBaseWidth.value = next
    schedulePdfRerender(240)
  }
}

/** PDF 的 Ctrl+滚轮：页面按比例缩放（和 Word 一样整体缩放，不是改字号） */
function zoomPdf(factor: number, event: WheelEvent) {
  const next = clamp(pdfZoom.value * factor, ZOOM_MIN, ZOOM_MAX)
  if (Math.abs(next - pdfZoom.value) < 0.001) return
  const ratio = next / pdfZoom.value
  const ax = captureAxis(event.target, 'x', event)
  const ay = captureAxis(event.target, 'y', event)

  pdfZoom.value = next
  // 先改 CSS 尺寸（立即跟随），再等布局更新补滚动、重画清晰版本
  void nextTick(() => {
    anchorTo(ax, ratio, 'x')
    anchorTo(ay, ratio, 'y')
    schedulePdfRerender()
  })
}


function fail(message: string, hint = '') {
  failMessage.value = message
  failHint.value = hint
}

// ---- 解析超时保护：组件万一既不 rendered 也不 error，别让遮罩永远转 ----
const OFFICE_TIMEOUT = 30_000
let officeTimer: ReturnType<typeof setTimeout> | null = null

function clearOfficeTimer() {
  if (officeTimer) {
    clearTimeout(officeTimer)
    officeTimer = null
  }
}

function armOfficeTimer() {
  clearOfficeTimer()
  officeTimer = setTimeout(() => {
    if (officeReady.value || failMessage.value) return
    officeLoading.value = false
    officeBlob.value = null
    fail('文档解析超时', '文件可能过大或结构过于复杂，可以下载后用本地 Word / Excel 打开')
  }, OFFICE_TIMEOUT)
}

// ---------------------------------------------------------------------------
// docx 自适应：docx-preview 把纸张写死成 210mm（约 794px），容器通常只有 500~700px，
// 不处理就会出现「左边一大块留白 + 右边被裁掉」。
//
// 为什么不用 CSS zoom：在这个 flex 结构里 Chrome 会把 zoom 作用两次
// （offsetWidth 已缩放、绘制又缩一次），实测 0.74 会变成 0.55，字小到看不清。
// 改用 transform: scale + 负边距抵消多出来的布局占位：视觉等比缩放、布局尺寸同步收窄，
// 滚动条和分页都不受影响。
// ---------------------------------------------------------------------------
const DOCX_PAGE_WIDTH = 794 // 210mm @96dpi，docx-preview 的固定纸宽
const DOCX_MIN_SCALE = 0.15
const DOCX_MAX_SCALE = 4
const DOCX_PAGE_GAP = 10

let bodyObserver: ResizeObserver | null = null
let fitFrame = 0

// ---------------------------------------------------------------------------
// Ctrl + 滚轮缩放
//
// 两类处理，因为「缩放」在不同渲染器下不是一回事：
// * Word / Excel：内容整体缩放（docx 走 transform、Excel 走 CSS zoom），版式不变；
// * 文本类（file-preview-lib / highlight.js）：只调字号，行号、换行、滚动位置都跟着自然重排。
// 两种都以「鼠标所在位置」为锚点：缩放后把滚动位置补偿回去，指针下的那行/那页不动。
// ---------------------------------------------------------------------------
const ZOOM_MIN = 0.4
const ZOOM_MAX = 3
/** 每个 wheel 事件最多放大/缩小多少：手感和「连续」的平衡，触控板的小 delta 会走得更细 */
const ZOOM_STEP_LIMIT = 0.16
/** 指数曲线：deltaY 越大变化越快，且与设备/系统缩放无关 */
const ZOOM_SENSITIVITY = 0.0015

const CODE_BASE_FONT = 12.5
const RICH_BASE_FONT = 14
const FONT_MIN = 9
const FONT_MAX = 32

const docxZoom = ref(1)
const excelZoom = ref(1)
const codeFont = ref(CODE_BASE_FONT)
const richFont = ref(RICH_BASE_FONT)

const excelStyleVars = computed<Record<string, string>>(() => ({
  '--excel-zoom': excelZoom.value.toFixed(4),
}))
const richStyleVars = computed<Record<string, string>>(() => ({
  '--rich-font': `${richFont.value.toFixed(2)}px`,
}))
const codeStyleVars = computed<Record<string, string>>(() => ({
  '--code-font': `${codeFont.value.toFixed(2)}px`,
}))

/** 头部的小标签：只在用户动过缩放后出现，点一下回到默认 */
const zoomBadge = computed(() => {
  switch (preview.value?.kind) {
    case 'office':
      return docxZoom.value === 1 ? '' : `${Math.round(docxZoom.value * 100)}%`
    case 'excel':
      return excelZoom.value === 1 ? '' : `${Math.round(excelZoom.value * 100)}%`
    case 'rich':
      return richFont.value === RICH_BASE_FONT ? '' : `${richFont.value.toFixed(1)}px`
    case 'code':
      return codeFont.value === CODE_BASE_FONT ? '' : `${codeFont.value.toFixed(1)}px`
    case 'pdf':
      return pdfZoom.value === 1 ? '' : `${Math.round(pdfZoom.value * 100)}%`
    default:
      return ''
  }
})

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value))
}

/** 当前文件支持哪种 Ctrl + 滚轮缩放（PDF 也是自己渲染的，按内容整体缩放） */
function zoomKind(): 'doc' | 'sheet' | 'text' | 'pdf' | null {
  if (failMessage.value) return null
  switch (preview.value?.kind) {
    case 'office':
      return 'doc'
    case 'excel':
      return 'sheet'
    case 'rich':
    case 'code':
      return 'text'
    case 'pdf':
      return 'pdf'
    default:
      return null
  }
}

/**
 * 找指针所在位置真正负责滚动的容器（可能不是 `.preview-body`：
 * Excel 是组件自己的 `.sheet-container`，代码块是 `.code-wrap`）。
 */
function findScroller(target: EventTarget | null, axis: 'x' | 'y'): HTMLElement | null {
  let el = target as HTMLElement | null
  while (el && el !== previewBody.value) {
    const style = getComputedStyle(el)
    const overflow = axis === 'y' ? style.overflowY : style.overflowX
    const range =
      axis === 'y' ? el.scrollHeight - el.clientHeight : el.scrollWidth - el.clientWidth
    if (/(auto|scroll)/.test(overflow) && range > 1) return el
    el = el.parentElement
  }
  return previewBody.value
}

function onPreviewWheel(event: WheelEvent) {
  if (!event.ctrlKey) return // 普通滚轮完全交回浏览器，滚动行为不变
  if (!preview.value) return // 还没读到预览（或选中的是文件夹）时不接管

  // 预览区内 Ctrl+滚轮 一律不交给浏览器，否则会触发整页缩放（浏览器默认行为）
  event.preventDefault()

  const kind = zoomKind()
  if (!kind) return // 失败态 / 二进制说明：没有可缩放的内容

  if (!event.deltaY) return

  const factor = clamp(
    Math.exp(-event.deltaY * ZOOM_SENSITIVITY),
    1 - ZOOM_STEP_LIMIT,
    1 + ZOOM_STEP_LIMIT,
  )
  if (kind === 'doc') zoomDocument(factor, event)
  else if (kind === 'sheet') zoomSheet(factor, event)
  else if (kind === 'pdf') zoomPdf(factor, event)
  else zoomText(factor, event)
}

/** Word：叠加在「贴合容器」之上的用户缩放，锚点按纸张矩形算 */
function zoomDocument(factor: number, event: WheelEvent) {
  const next = clamp(docxZoom.value * factor, ZOOM_MIN, ZOOM_MAX)
  if (Math.abs(next - docxZoom.value) < 0.001) return
  const ratio = next / docxZoom.value

  // 锚点取指针所在的那一页（多页文档里每页各自从左上角缩放）
  const hovered = document
    .elementFromPoint(event.clientX, event.clientY)
    ?.closest<HTMLElement>('section.docx')
  const anchor = hovered ?? officeWrap.value?.querySelector<HTMLElement>('section.docx')
  const before = anchor?.getBoundingClientRect()

  const scrollX = findScroller(event.target, 'x')
  const scrollY = findScroller(event.target, 'y')

  docxZoom.value = next
  fitDocx()

  if (!anchor || !before) return
  // 缩放后同一页的位置会变（分页、负边距补偿），用缩放后的矩形反推需要补多少滚动
  const after = anchor.getBoundingClientRect()
  const dx = after.left + (event.clientX - before.left) * ratio - event.clientX
  const dy = after.top + (event.clientY - before.top) * ratio - event.clientY
  if (scrollX) scrollX.scrollLeft = Math.max(0, scrollX.scrollLeft + dx)
  if (scrollY) scrollY.scrollTop = Math.max(0, scrollY.scrollTop + dy)
}

/** Excel：CSS zoom 作用在表格上，内容坐标随缩放线性变化，按 (scroll + 指针偏移) 补偿 */
function zoomSheet(factor: number, event: WheelEvent) {
  const next = clamp(excelZoom.value * factor, ZOOM_MIN, ZOOM_MAX)
  if (Math.abs(next - excelZoom.value) < 0.001) return
  const ratio = next / excelZoom.value

  // 横竖可能是两个不同的滚动容器（.sheet-container），必须分别量
  const ax = captureAxis(event.target, 'x', event)
  const ay = captureAxis(event.target, 'y', event)

  excelZoom.value = next
  // 等缩放后的布局尺寸更新，再按新范围补滚动
  void nextTick(() => {
    anchorTo(ax, ratio, 'x')
    anchorTo(ay, ratio, 'y')
  })
}

/** 文本类：只改字号，按字号比例补偿滚动，保证指针下那一行不跳 */
function zoomText(factor: number, event: WheelEvent) {
  const isRich = preview.value?.kind === 'rich'
  const current = isRich ? richFont.value : codeFont.value
  const next = clamp(current * factor, FONT_MIN, FONT_MAX)
  if (Math.abs(next - current) < 0.05) return
  const ratio = next / current

  const ax = captureAxis(event.target, 'x', event)
  const ay = captureAxis(event.target, 'y', event)

  if (isRich) richFont.value = next
  else codeFont.value = next

  // 字号是异步生效的（Vue 更新 CSS 变量后才重排），等一帧再补滚动
  void nextTick(() => {
    anchorTo(ax, ratio, 'x')
    anchorTo(ay, ratio, 'y')
  })
}

/** 某个轴上「指针位置 → 滚动位置」的锚点快照（必须在缩放前拍） */
interface AxisAnchor {
  el: HTMLElement
  /** 指针相对容器可视区左上角的偏移 */
  offset: number
  /** 缩放前的滚动位置 */
  start: number
}

function captureAxis(target: EventTarget | null, axis: 'x' | 'y', event: WheelEvent): AxisAnchor | null {
  const el = findScroller(target, axis)
  if (!el) return null
  const rect = el.getBoundingClientRect()
  return {
    el,
    offset: axis === 'y' ? event.clientY - rect.top : event.clientX - rect.left,
    start: axis === 'y' ? el.scrollTop : el.scrollLeft,
  }
}

function anchorTo(anchor: AxisAnchor | null, ratio: number, axis: 'x' | 'y') {
  if (!anchor) return
  const next = (anchor.start + anchor.offset) * ratio - anchor.offset
  if (axis === 'y') anchor.el.scrollTop = Math.max(0, next)
  else anchor.el.scrollLeft = Math.max(0, next)
}

/** 回到默认：Word/Excel/PDF 回到「贴合容器」，文本回到基准字号 */
function resetZoom() {
  docxZoom.value = 1
  excelZoom.value = 1
  richFont.value = RICH_BASE_FONT
  codeFont.value = CODE_BASE_FONT
  if (preview.value?.kind === 'office') scheduleDocxFit()
  if (preview.value?.kind === 'pdf') {
    pdfZoom.value = 1
    schedulePdfRerender(80)
  }
}

function fitDocx() {
  const wrap = officeWrap.value
  if (!wrap) return
  const host = wrap.querySelector('.vue-office-docx') as HTMLElement | null
  const sections = wrap.querySelectorAll<HTMLElement>('section.docx')
  if (!host || !sections.length) return

  const style = getComputedStyle(host)
  // 用外层滚动容器量宽度：host 现在是 fit-content（宽度跟着纸张走），
  // 拿它算会出现「缩放 → 宽度变大 → 比例再变」的自反馈
  const viewport = previewBody.value?.clientWidth || host.clientWidth
  const available = viewport - parseFloat(style.paddingLeft || '0') - parseFloat(style.paddingRight || '0')
  const natural = sections[0].offsetWidth || DOCX_PAGE_WIDTH
  if (available <= 0 || natural <= 0) return

  // 先按容器贴合出基准比例，再叠用户 Ctrl+滚轮 的缩放
  const scale = clamp((available / natural) * docxZoom.value, DOCX_MIN_SCALE, DOCX_MAX_SCALE)
  sections.forEach((section) => {
    // offsetWidth/offsetHeight 不受 transform 影响，始终是纸张原始尺寸
    const width = section.offsetWidth || natural
    const height = section.offsetHeight || 0
    section.style.transformOrigin = 'top left'
    section.style.transform = `scale(${scale.toFixed(4)})`
    // 缩放后右侧/下方会留下 (1-scale) 的空白，用负边距收回，父容器的滚动范围才正确
    section.style.marginRight = `${-(width * (1 - scale)).toFixed(2)}px`
    section.style.marginBottom = `${(-(height * (1 - scale)) + DOCX_PAGE_GAP * scale).toFixed(2)}px`
  })
}

function scheduleDocxFit() {
  if (fitFrame) cancelAnimationFrame(fitFrame)
  fitFrame = requestAnimationFrame(() => {
    fitFrame = 0
    fitDocx()
  })
}

function observePreviewBody() {
  if (!previewBody.value) return
  if (!bodyObserver) {
    bodyObserver = new ResizeObserver(() => {
      scheduleDocxFit()
      // PDF 的纸张宽度跟着容器走，容器变了要重新排版 + 重画
      if (preview.value?.kind === 'pdf') syncPdfWidth()
    })
  }
  bodyObserver.disconnect()
  bodyObserver.observe(previewBody.value)
}

function stopDocxObserve() {
  bodyObserver?.disconnect()
  if (fitFrame) cancelAnimationFrame(fitFrame)
  fitFrame = 0
}

/** 销毁 file-preview-lib 实例（它自己往容器里写 DOM，必须手动清） */
function destroyRich() {
  if (richCore) {
    try {
      richCore.container.innerHTML = ''
    } catch {
      /* 容器可能已随分支卸载 */
    }
    richCore = null
  }
  richLoading.value = false
}

/** 换文件时把所有预览状态清干净 */
function resetPreviewState() {
  stopDocxObserve()
  clearPdf()
  clearOfficeTimer()
  destroyRich()
  // 缩放是「这一个文件」的状态，换文件回到默认
  docxZoom.value = 1
  excelZoom.value = 1
  richFont.value = RICH_BASE_FONT
  codeFont.value = CODE_BASE_FONT
  officeBlob.value = null
  officeLoading.value = false
  clearImage()
  officeReady.value = false
  excelSheet.value = 1
  failMessage.value = ''
  failHint.value = ''
}

/** 图片：取原始 blob → object URL，交给浏览器原生渲染 */
function clearImage() {
  if (imageUrl.value) {
    URL.revokeObjectURL(imageUrl.value)
    imageUrl.value = ''
  }
  imageLoading.value = false
}

async function loadImage(entry: FileEntry) {
  clearImage()
  failMessage.value = ''
  failHint.value = ''
  imageLoading.value = true
  try {
    const blob = await fetchFileRaw(entry.path, scope.value)
    if (!blob || blob.size === 0) {
      fail('文件是空的（0 字节），没有可预览的内容', '可能上传未完成，可以重新上传后再试')
      return
    }
    imageUrl.value = URL.createObjectURL(blob)
  } catch (error: any) {
    fail(error?.message || '图片读取失败', '图片可能过大、已损坏或格式不被浏览器支持，可以下载后查看')
  } finally {
    imageLoading.value = false
  }
}

/**
 * Word / Excel：取原始 blob 交给组件。
 * 用 blob 而不是把 URL 直接给组件，是因为组件内部 `fetch` 不会带我们的鉴权头。
 * `.doc` 先向 `/files/docx/` 要一份服务端转好的临时 docx。
 */
async function loadOffice(entry: FileEntry, converted: boolean) {
  officeBlob.value = null
  officeReady.value = false
  failMessage.value = ''
  failHint.value = ''
  officeLoading.value = true
  try {
    const blob = converted ? await fetchFileDocx(entry.path, scope.value) : await fetchFileRaw(entry.path, scope.value)
    if (!blob || blob.size === 0) {
      fail('文件是空的（0 字节），没有可预览的内容', '可能上传未完成，可以重新上传后再试')
      return
    }
    officeBlob.value = blob
    armOfficeTimer()
  } catch (error: any) {
    fail(
      error?.message || (converted ? '文档转换失败' : '读取文件失败'),
      error?.hint || '文档可能过大、已损坏或被加密，可以下载后用本地 Word / Excel 打开',
    )
  } finally {
    officeLoading.value = false
  }
}

function onOfficeRendered() {
  clearOfficeTimer()
  officeReady.value = true
  officeLoading.value = false
  failMessage.value = ''
  // 组件渲染完成后才知道纸张宽度，这里再量一次；字体/分页可能二次布局，300ms 后补一次
  nextTick(() => {
    observePreviewBody()
    scheduleDocxFit()
    window.setTimeout(scheduleDocxFit, 300)
  })
}

function onOfficeError(error: Error) {
  clearOfficeTimer()
  officeLoading.value = false
  officeBlob.value = null
  const detail = (error?.message || '').slice(0, 160)
  fail(
    '文档解析失败：文件可能已损坏、被加密或格式特殊，可下载后用本地 Word / Excel 打开',
    detail ? `错误详情：${detail}` : '',
  )
}

function onSheetChange(index: number) {
  excelSheet.value = index + 1
}

/**
 * CSV 的包装：上游 1.0.0 的 `formatCsv` 返回**二维数组**，而下游渲染却按字符串
 * `content.split('\n')` 处理，必然抛 "content.split is not a function"。
 * 这里把文件以 .txt 名义再交给同一个 `CodePreview`：内容原样、行号照旧，
 * 只是绕开了那个坏掉的格式化函数（等上游修好后可以删掉这层）。
 */
function csvAsPlainText(ctx: any, render: (ctx: any) => Promise<void>) {
  const file: File = ctx.file
  const plain = new File([file], `${file.name}.txt`, { type: 'text/plain' })
  return render({ ...ctx, file: plain })
}

/**
 * JSON / XML / SQL / CSV / TXT：交给 file-preview-lib 的 `FilePreviewCore`。
 *
 * 不直接用它的 Vue 组件，原因有两个：
 * 1. 组件内部注册的模块里**没有 txt**，`.txt` 会被判成「不支持」；
 * 2. 组件的 watcher 在 setup 阶段就跑了，那时实例还没建好，首次挂载不一定渲染。
 * 自己建实例可以显式注册 `json/xml/sql/csv/txt` 五个扩展名，并保证时序正确。
 *
 * 文本用服务端解码好的内容（`encoding` 见响应），避免 GBK 文件被当 UTF-8 读成乱码。
 */
async function loadRich(entry: FileEntry) {
  failMessage.value = ''
  failHint.value = ''
  richLoading.value = true
  // 容器要等 `preview.kind === 'rich'` 的那一帧渲染出来才存在
  await nextTick()
  try {
    const content = preview.value?.content ?? ''
    if (!richHost.value) throw new Error('预览容器未就绪')

    // 按需加载：这个库把 pdfjs-dist / xlsx / jszip 全打进包里，不该跟着文件页首屏一起下
    const { FilePreviewCore, CodePreview } = await import('file-preview-lib')

    destroyRich()
    richCore = new FilePreviewCore(richHost.value, {
      theme: 'light',
      maxFileSize: 20 * 1024 * 1024,
      code: { lineNumbers: true, highlight: true },
      onError: (error: Error) => {
        destroyRich()
        fail(`文件渲染失败：${error?.message || '内容无法解析'}`, '可以下载后用本地编辑器打开')
      },
      onUnsupported: (type: string) => {
        destroyRich()
        fail(`暂不支持渲染 .${type} 文件`, '可以下载后用本地编辑器打开')
      },
    })
    // 显式注册：库默认没有 txt；csv 走一层包装（见 csvModule 注释）
    richCore.registerModule(['json', 'xml', 'sql', 'txt'], CodePreview)
    richCore.registerModule('csv', (ctx: any) => csvAsPlainText(ctx, CodePreview))
    await richCore.preview(new File([content], entry.name, { type: 'text/plain' }))
  } catch (error: any) {
    destroyRich()
    fail(`文件渲染失败：${error?.message || '内容无法解析'}`, '可以下载后用本地编辑器打开')
  } finally {
    richLoading.value = false
  }
}

/** PDF：取 blob 交给浏览器原生阅读器 */
async function loadPdf(entry: FileEntry) {
  clearPdf()
  failMessage.value = ''
  failHint.value = ''
  pdfLoading.value = true
  const token = ++pdfToken

  try {
    const blob = await fetchFileRaw(entry.path, scope.value)
    if (!blob || blob.size === 0) {
      fail('文件是空的（0 字节），没有可预览的内容', '可能上传未完成，可以重新上传后再试')
      return
    }
    const pdfjs = await loadPdfJs()
    const data = new Uint8Array(await blob.arrayBuffer())
    const doc = await pdfjs.getDocument({ data, isEvalSupported: false }).promise
    if (token !== pdfToken) {
      void doc.destroy()
      return
    }
    pdfDoc.value = doc
    await layoutPdfPages(doc)
    await nextTick()
    syncPdfWidth()
    observePdfPages()
    // IntersectionObserver 的首轮回调是异步的，先画第一页，避免一进来是空白
    void renderPdfPage(0)
  } catch (error: any) {
    const detail = String(error?.message || '')
    fail(
      /password/i.test(detail) ? 'PDF 已加密，无法在线预览' : 'PDF 解析失败',
      '文件可能已损坏或被加密，可以下载后用本地阅读器打开',
    )
  } finally {
    if (token === pdfToken) pdfLoading.value = false
  }
}

/** 重试：按当前类型重新取一次 */
async function retry() {
  const entry = props.entry
  if (!entry) return
  const kind = preview.value?.kind
  if (kind === 'office' || kind === 'excel') {
    await loadOffice(entry, !!preview.value?.converted)
  } else if (kind === 'rich') {
    await loadRich(entry)
  } else if (kind === 'pdf') {
    await loadPdf(entry)
  } else if (kind === 'image') {
    await loadImage(entry)
  } else {
    await load(entry)
  }
}

/** 下载原文件——任何渲染失败时，这是最靠谱的兜底 */
async function downloadOriginal() {
  const entry = props.entry
  if (!entry) return
  try {
    const blob = await fetchFileRaw(entry.path, scope.value)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = entry.name
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  } catch {
    ElMessage.error('下载失败，请稍后重试')
  }
}

async function load(entry: FileEntry) {
  loading.value = true
  preview.value = null
  tree.value = null
  nodes.value = []
  resetPreviewState()
  try {
    if (entry.kind === 'dir') {
      const res = await fetchFileTree(entry.path, scope.value)
      if (res.code !== 200 || !res.data) {
        ElMessage.error(res.msg || '读取文件夹内容失败')
        return
      }
      tree.value = { nodes: res.data.nodes || [], truncated: res.data.truncated, limit: res.data.limit }
      nodes.value = res.data.nodes || []
      return
    }

    const res = await fetchFilePreview(entry.path, scope.value)
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '读取文件内容失败')
      return
    }
    preview.value = res.data

    // 渲染器由后端按优先级判定，这里只做分发
    switch (res.data.kind) {
      case 'office':
      case 'excel':
        await loadOffice(entry, !!res.data.converted)
        break
      case 'rich':
        await loadRich(entry)
        break
      case 'pdf':
        await loadPdf(entry)
        break
      case 'image':
        await loadImage(entry)
        break
      default:
        // code 的正文已经在 preview.content 里，直接由模板渲染；binary / tooLarge 只显示说明
        break
    }
  } catch (error: any) {
    ElMessage.error(error?.message || '读取内容失败')
  } finally {
    loading.value = false
  }
}

watch(
  () => props.entry?.path,
  () => {
    if (props.entry) load(props.entry)
    else {
      preview.value = null
      tree.value = null
      nodes.value = []
      resetPreviewState()
    }
  },
  { immediate: true },
)

// 换作用域 = 换了一棵目录树：同一个相对路径可能指向另一个文件，预览必须整个丢掉重来
watch(
  () => props.scope,
  () => {
    preview.value = null
    tree.value = null
    nodes.value = []
    resetPreviewState()
    if (props.entry) load(props.entry)
  },
)

onBeforeUnmount(() => {
  stopDocxObserve()
  clearPdf()
  clearOfficeTimer()
  destroyRich()
  clearImage()
})
</script>

<style scoped>
.preview {
  flex: 1;
  width: 100%;
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  background: var(--el-bg-color);
  overflow: hidden;
}

.image-wrap {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: auto;
  padding: 12px;
  background: #f1f5f9;
}

.image-wrap img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  border-radius: 6px;
  background: #fff;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.12);
}

.hint {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  color: var(--el-text-color-secondary);
}

.hint-icon {
  font-size: 34px;
  color: var(--el-text-color-placeholder);
}

.hint-title {
  margin: 6px 0 0;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.hint-sub {
  margin: 0;
  font-size: 12px;
}

.preview-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 12px;
  border-bottom: 1px solid var(--el-border-color-lighter);
  background: var(--el-fill-color-lighter);
  flex-shrink: 0;
}

.head-icon {
  color: var(--el-text-color-secondary);
  font-size: 16px;
}

.head-icon.dir {
  color: var(--el-color-warning);
}

.head-name {
  font-size: 13px;
  font-weight: 600;
  max-width: 50%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.head-meta {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 缩放状态：只有用户调过才出现，点击复位 */
.zoom-tag {
  cursor: pointer;
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
}

.preview-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

/* ---------- PDF（pdf.js 画布）---------- */
/* 纸张与留白跟 Word 完全一致：同样的浅灰底、白色纸页、10px 间距、同样的投影 */
.pdf-pages {
  display: flex;
  flex-direction: column;
  /* 不用 align-items:center：flex 居中在内容超宽时会把左右两侧都裁掉、且无法横向滚动；
     改用子项 margin:auto 居中，超宽时 auto 归零，页面从左侧开始排，滚动条才完整 */
  align-items: flex-start;
  gap: 10px;
  min-height: 100%;
  padding: 10px 12px 16px;
  box-sizing: border-box;
  background: var(--el-fill-color-lighter);
}

.pdf-page {
  margin: 0 auto;
  background: #fff;
  box-shadow: 0 1px 6px rgb(0 0 0 / 14%);
  overflow: hidden;
  flex-shrink: 0;
}

.pdf-page canvas {
  display: block;
  width: 100%;
  height: 100%;
}

/* ---------- Office（Word / Excel）---------- */
.office-wrap {
  /* docx 是「纵向长图」式排版：让 .preview-body 统一滚动，避免嵌套滚动条 */
  min-height: 100%;
  background: var(--el-fill-color-lighter);
}

.office-wrap--excel {
  /* exceljs 渲染的表格带自己的滚动条，容器必须是固定高度 */
  height: 100%;
  min-height: 0;
  overflow: hidden;
  background: var(--el-bg-color);
}

.office-docx {
  display: block;
  min-height: 100%;
}

.office-excel {
  width: 100%;
  height: 100%;
}

/* Ctrl + 滚轮缩放：只缩放表格本身（工作表标签保持原尺寸）。
   - zoom 参与布局，`.sheet-container` 的 scrollWidth/scrollHeight 会跟着变大，能滚到最后一行/列；
   - 必须同时 width: max-content：库默认 `width: auto` + `table-layout: fixed`，
     表格宽度会被容器宽度卡住，放大后右侧列只会被裁掉、滚不过去。 */
.office-wrap--excel :deep(.excel-table) {
  width: max-content;
  min-width: 0;
  zoom: var(--excel-zoom, 1);
}

/* 组件自带的 30px/20px 内边距会吃掉可用宽度，收紧到 6px */
.office-wrap :deep(.vue-office-docx) {
  padding: 6px 8px;
  /* 不自建滚动条（长文档的横向滚动条会落到文档最底部，够不到），
     宽度跟随内容，交给 .preview-body 统一滚：缩放后滚动条始终在视口边缘 */
  width: fit-content;
  min-width: 100%;
  box-sizing: border-box;
  overflow: visible;
  background: var(--el-fill-color-lighter);
}

/* 纸张缩放交给 fitDocx（transform + 负边距），这里只保证 wrapper 不被库的 max-width 限制 */
.office-wrap :deep(.docx-wrapper) {
  padding: 0;
  gap: 0;
  width: fit-content;
  max-width: none;
  background: transparent;
}

/* 纸张尺寸必须锁死成 A4：库里有 width:100% 的规则，和 zoom 叠在一起会把页面越缩越小。
   固定宽度后，缩放比例才是唯一的变量，分页/版式也不会变。 */
.office-wrap :deep(.docx-wrapper > section.docx) {
  width: 210mm !important;
  min-height: 297mm;
  margin: 0 0 10px;
  box-shadow: 0 1px 6px rgb(0 0 0 / 14%);
}

/* ---------- file-preview-lib（JSON / XML / SQL / CSV / TXT）---------- */
.rich-wrap {
  min-height: 100%;
}

/* 库会把容器的 style 整个覆盖掉（宽高 100% + min-height 500px + 内联圆角/阴影），
   其中 `box-shadow: 0 2px 12px rgba(0,0,0,.05)` 会在内容下方画出一条横贯整宽的阴影边，
   看起来像分割线；`min-height:500px` 还会在内容很短时留出大片空白。这里逐条压掉。 */
.rich-host {
  height: auto !important;
  min-height: 100% !important;
  padding: 12px !important;
  border-radius: 0 !important;
  box-shadow: none !important;
  /* 滚动交给 .preview-body，避免出现第二条滚动条 */
  overflow: visible !important;
  background: var(--el-bg-color) !important;
  box-sizing: border-box;
}

/* 库把字号写在容器的内联样式上（14px），只能用 !important 覆盖 */
.rich-host > :deep(div) {
  font-size: var(--rich-font, 14px) !important;
}

/* 行号列是固定 30px，字号放大后会挤，改成随内容撑开 */
.rich-host :deep(pre > div) {
  width: auto !important;
  min-width: 30px;
}

/* ---------- highlight.js（其余代码文件）---------- */
.code-wrap {
  height: 100%;
  overflow: auto;
  background: var(--el-fill-color-lighter);
}

.code-wrap :deep(pre) {
  margin: 0;
  padding: 14px 16px;
  font-family: 'Cascadia Code', Consolas, 'Courier New', monospace;
  /* Ctrl + 滚轮只改这个值（`--code-font`），不缩放整页 */
  font-size: var(--code-font, 12.5px);
  line-height: 1.7;
  background: transparent;
}

.code-wrap :deep(code) {
  font-family: inherit;
  background: transparent;
  padding: 0;
}

/* ---------- 文件夹树 ---------- */
.tree {
  margin: 0;
  padding: 6px 0;
  list-style: none;
}

.tree-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding-top: 4px;
  padding-bottom: 4px;
  padding-right: 10px;
  font-size: 12.5px;
}

.tree-row:hover {
  background: var(--el-fill-color-light);
}

.tree-icon {
  color: var(--el-text-color-secondary);
  font-size: 14px;
  flex-shrink: 0;
}

.tree-icon.dir {
  color: var(--el-color-warning);
}

.tree-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tree-size {
  font-size: 11.5px;
  color: var(--el-text-color-secondary);
}

/* ---------- 失败态 ---------- */
.preview-fail {
  height: 100%;
  min-height: 320px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 40px 24px;
  text-align: center;
}

.preview-fail-icon {
  font-size: 30px;
  color: var(--el-color-danger);
}

.preview-fail-title {
  margin: 2px 0 0;
  font-size: 13.5px;
  font-weight: 500;
  color: #b91c1c;
  max-width: 560px;
  line-height: 1.6;
}

.preview-fail-sub {
  margin: 0;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  max-width: 560px;
  line-height: 1.6;
}

.preview-fail-actions {
  display: flex;
  gap: 8px;
  margin-top: 6px;
}

/* ---------- 说明态 ---------- */
.notice {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 60px 20px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}

.notice-icon {
  font-size: 26px;
  color: var(--el-color-warning);
}

.notice-text {
  margin: 4px 0 0;
  color: var(--el-text-color-regular);
}

.notice-sub {
  margin: 0;
  font-size: 12px;
}

.truncated {
  margin: 0;
  padding: 8px 12px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  border-top: 1px dashed var(--el-border-color-lighter);
}

.preview-foot {
  display: flex;
  justify-content: space-between;
  padding: 6px 12px;
  border-top: 1px solid var(--el-border-color-lighter);
  font-size: 11.5px;
  color: var(--el-text-color-secondary);
  flex-shrink: 0;
}
</style>
