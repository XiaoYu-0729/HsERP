<script setup lang="ts">
/**
 * 报表设计（积木报表）嵌入页。
 *
 * 链路：本页 → `GET /api/report/entry/`（JWT 鉴权）→ 拿到带一次性短票的站内地址 →
 * iframe 打开 `/jmreport/erp-entry?ticket=...` → Django 验票种 Cookie + 302 →
 * 报表首页（由 Spring Boot 业务后端渲染，Django 反代并注入身份）。
 *
 * 所以这里**没有**任何报表 SDK、也没有第二套登录：iframe 里就是 ERP 的登录态。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { DataAnalysis, Loading, Refresh, TopRight } from '@element-plus/icons-vue'

import { fetchReportEntry } from '@/api/report'

/** iframe 地址（空 = 还没拿到） */
const url = ref('')
const loading = ref(false)
const error = ref('')
/** 业务后端是否存活（false 时给「怎么启动」的提示，而不是一个空白 iframe） */
const available = ref(true)
/** iframe 加载完成（用于去掉骨架） */
const frameReady = ref(false)
/** 报表 iframe（用于接管它的「预览」动作） */
const frameRef = ref<HTMLIFrameElement | null>(null)

/**
 * 报表导出已移到**积木列表页**（「导入报表」右侧），与本页无关：
 * 复用那边的勾选状态（selectJimureportData），见 Spring 的 erp-report-skin.js。
 */

/** 预览弹窗状态 */
const previewVisible = ref(false)
const previewUrl = ref('')
const previewLoading = ref(false)
let previewTimer: number | undefined

/** 设计抽屉（弹窗）：点「设计报表 / 新建报表」时用弹窗打开，不再整块替换当前页 */
const designVisible = ref(false)
const designUrl = ref('')
const designLoading = ref(false)
const designFrameRef = ref<HTMLIFrameElement | null>(null)
let designTimer: number | undefined
/** 逃逸监听定时器（检测 iframe 是否跳去了设计器页面） */
let escapeWatcher: number | undefined

const showFrame = computed(() => !!url.value && available.value)
const showTip = computed(() => !loading.value && (!available.value || !!error.value))

/**
 * 顶部状态胶囊：只由**已有状态**派生（不发新请求、不改数据），
 * 让用户一眼看出「连上了 / 没连上」，而不是盯着空白 iframe 猜。
 */
const status = computed<{ text: string; tone: 'ok' | 'warn' | 'idle' }>(() => {
  if (loading.value) return { text: '连接中', tone: 'idle' }
  if (!available.value || error.value) return { text: '未连接', tone: 'warn' }
  if (frameReady.value) return { text: '已连接', tone: 'ok' }
  return { text: '加载中', tone: 'idle' }
})

async function load() {
  loading.value = true
  error.value = ''
  frameReady.value = false
  try {
    const res = await fetchReportEntry()
    if (res.code !== 200 || !res.data) {
      error.value = res.msg || '报表入口获取失败'
      url.value = ''
      return
    }
    available.value = res.data.available !== false
    url.value = res.data.url || ''
    if (!available.value) {
      error.value = '业务后端（Spring Boot :8080）未启动'
    }
  } catch (err: any) {
    error.value = err?.message || '报表入口获取失败'
    url.value = ''
  } finally {
    loading.value = false
  }
}

function reload() {
  load()
}

function openInNewTab() {
  if (!url.value) return
  window.open(url.value, '_blank', 'noopener')
}

function onFrameLoad() {
  frameReady.value = true
  hookPreview()
}

/**
 * 接管积木的「预览」动作，改成父页面弹窗。
 *
 * <p>积木里有两种触发方式，都要处理：
 * <ol>
 *   <li>设计器工具栏的「预览」按钮 → {@code window.open('/jmreport/view/...')}；</li>
 *   <li>报表列表行内的「预览报表」→ 一个 {@code <a href="/jmreport/view/..." target="_blank">}，
 *       只包 {@code window.open} 是拦不到的，必须在捕获阶段拦点击。</li>
 * </ol>
 * 命中预览地址就交给父页面弹窗；其余 {@code window.open}（导出、打印）和普通链接原样放行。
 */
function hookPreview(frame?: HTMLIFrameElement | null) {
  const host = frame ?? frameRef.value
  const win = host?.contentWindow as any
  if (!win || win.__erpPreviewHooked) return
  try {
    win.__erpPreviewHooked = true
    const rawOpen = win.open
    win.open = function (href?: string, ...rest: unknown[]) {
      const target = String(href || '')
      if (target.includes('/jmreport/view/')) {
        window.postMessage({ __erpPreview: target }, location.origin)
        return null
      }
      // 「设计 / 新建报表」也可能用 window.open 打开 /jmreport/index/，
      // 同样收下来走弹窗，否则会新开标签页。
      if (target.includes('/jmreport/index/')) {
        window.postMessage({ __erpDesign: target }, location.origin)
        return null
      }
      return rawOpen.apply(win, [href, ...rest])
    }

    // 列表页的「预览报表」是 <a target="_blank">，在捕获阶段拦下来
    const doc = win.document as Document
    doc.addEventListener(
      'click',
      (event: Event) => {
        const target = event.target as Element | null
        const anchor = target?.closest?.(
          'a[href*="/jmreport/view/"], a[href*="/jmreport/index/"]'
        ) as HTMLAnchorElement | null
        if (!anchor) return
        event.preventDefault()
        event.stopPropagation()
        const href = anchor.getAttribute('href') || anchor.href
        const message = href.includes('/jmreport/index/')
          ? { __erpDesign: href }
          : { __erpPreview: href }
        window.postMessage(message, location.origin)
      },
      true
    )
  } catch {
    // 跨域或浏览器限制：保持积木原本行为
  }
}

function onMessage(event: MessageEvent) {
  if (event.origin !== location.origin) return
  const preview = event.data?.__erpPreview
  if (typeof preview === 'string' && preview) {
    openPreview(preview)
    return
  }
  const design = event.data?.__erpDesign
  if (typeof design === 'string' && design) {
    openDesign(design)
  }
}

/** 打开预览弹窗；15 秒还没加载完就给一次「可新窗口打开」的提示 */
function openPreview(href: string) {
  previewUrl.value = href
  previewLoading.value = true
  previewVisible.value = true
  window.clearTimeout(previewTimer)
  previewTimer = window.setTimeout(() => {
    if (previewLoading.value) {
      previewLoading.value = false
      ElMessage.warning('预览加载较慢或失败，可点击「新窗口打开」直接查看')
    }
  }, 15000)
}

function onPreviewLoad() {
  window.clearTimeout(previewTimer)
  previewLoading.value = false
}

function openPreviewNewTab() {
  if (!previewUrl.value) return
  window.open(previewUrl.value, '_blank', 'noopener')
}

function openDesign(href: string) {
  designUrl.value = href
  designLoading.value = true
  designVisible.value = true
  window.clearTimeout(designTimer)
  designTimer = window.setTimeout(() => {
    if (designLoading.value) {
      designLoading.value = false
      ElMessage.warning('设计器加载较慢，可点击「新窗口打开」直接进入')
    }
  }, 15000)
}

function onDesignLoad() {
  window.clearTimeout(designTimer)
  designLoading.value = false
  // 设计器本身也是 iframe：它工具栏上的「眼睛」预览必须同样接管，
  // 否则会绕过统一预览弹窗直接开新标签页。
  hookPreview(designFrameRef.value)
}

function openDesignNewTab() {
  if (!designUrl.value) return
  window.open(designUrl.value, '_blank', 'noopener')
}

/**
 * 逃逸检测：积木的「设计报表 / 新建报表」是 JS 导航（不是可拦截的链接），
 * 会直接把整个 iframe 换成设计器页面。一旦发现 iframe 落到 {@code /jmreport/index/}，
 * 就把 iframe 拉回报表列表，并在弹窗里打开那个设计器地址 —— 效果等同于「点击设计报表 → 弹窗」。
 */
function watchEscape() {
  if (escapeWatcher) return
  escapeWatcher = window.setInterval(() => {
    const frame = frameRef.value
    if (!frame || !frame.contentWindow) return
    let href = ''
    try {
      const loc = frame.contentWindow.location
      if (!loc.pathname.includes('/jmreport/index/')) return
      href = loc.pathname + loc.search
    } catch {
      return
    }
    // 先把主 iframe 拉回列表（避免用户看到设计器后又被弹走）
    if (frame.getAttribute('src') !== '/jmreport/list') {
      frame.setAttribute('src', '/jmreport/list')
    }
    openDesign(href)
  }, 800)
}

onMounted(() => {
  load()
  window.addEventListener('message', onMessage)
  watchEscape()
})
onBeforeUnmount(() => {
  window.removeEventListener('message', onMessage)
  window.clearTimeout(previewTimer)
  window.clearTimeout(designTimer)
  if (escapeWatcher) window.clearInterval(escapeWatcher)
})

// 暴露给「刷新」按钮：即使 keep-alive 缓存了页面，点刷新也会重新取票
defineExpose({ reload })
</script>

<template>
  <div class="page report-page">
    <div class="report-card">
      <!-- 顶部工具栏：图标 + 标题/说明 两行，右侧操作区；结构与原来一致，只重排层级 -->
      <div class="report-bar">
        <div class="bar-left">
          <span class="bar-icon" aria-hidden="true">
            <el-icon :size="16"><DataAnalysis /></el-icon>
          </span>
          <div class="bar-text">
            <div class="bar-heading">
              <span class="bar-title">报表设计</span>
              <span class="bar-status" :class="`is-${status.tone}`">
                <i class="dot" />
                {{ status.text }}
              </span>
            </div>
            <span class="bar-sub">积木报表 · 仅嵌入报表设计，登录态与菜单权限沿用当前账号</span>
          </div>
        </div>
        <div class="bar-actions">
          <el-button :icon="Refresh" :loading="loading" @click="reload">刷新</el-button>
          <el-button type="primary" plain :icon="TopRight" :disabled="!showFrame" @click="openInNewTab">
            新窗口打开
          </el-button>
        </div>
      </div>

      <div class="report-body">
        <!-- 首次加载：骨架，避免 iframe 白屏 -->
        <div v-if="loading && !frameReady" class="report-mask">
          <span class="mask-icon">
            <el-icon class="spin" :size="18"><Loading /></el-icon>
          </span>
          <span class="mask-title">正在连接报表服务…</span>
          <span class="mask-hint">首次打开需要几秒，请稍候</span>
        </div>

        <!-- 后端没起来 / 取票失败：给出明确原因与下一步 -->
        <div v-if="showTip" class="report-tip">
          <el-empty :description="error || '报表服务不可用'" :image-size="96">
            <div class="tip-actions">
              <el-button type="primary" plain :icon="Refresh" @click="reload">重试</el-button>
            </div>
            <div class="tip-help">
              业务后端启动命令：
              <code>cd D:/IdeaProject/SpringERPBusiness &amp;&amp; mvn spring-boot:run</code>
            </div>
          </el-empty>
        </div>

        <iframe
          v-if="showFrame"
          ref="frameRef"
          :src="url"
          class="report-frame"
          title="报表设计"
          allow="fullscreen"
          referrerpolicy="same-origin"
          @load="onFrameLoad"
        />
      </div>
    </div>

    <!-- 报表预览：从积木的 window.open 截下来，用弹窗展示，不再直接跳页 -->
    <el-dialog
      v-model="previewVisible"
      title="报表预览"
      width="59%"
      top="5vh"
      class="preview-dialog"
      destroy-on-close
      @closed="previewUrl = ''"
    >
      <div class="preview-body">
        <div v-if="previewLoading" class="preview-loading">
          <el-icon class="spin" :size="18"><Loading /></el-icon>
          <span>正在加载预览…</span>
        </div>
        <iframe
          v-if="previewUrl"
          :src="previewUrl"
          class="preview-frame"
          title="报表预览"
          allow="fullscreen"
          referrerpolicy="same-origin"
          @load="onPreviewLoad"
        />
      </div>
      <template #footer>
        <el-button @click="previewVisible = false">关闭</el-button>
        <el-button type="primary" plain :icon="TopRight" @click="openPreviewNewTab">
          新窗口打开
        </el-button>
      </template>
    </el-dialog>

    <!-- 设计报表：点列表里的「设计报表 / 新建报表」时用弹窗打开，列表页保持不动 -->
    <el-dialog
      v-model="designVisible"
      title="设计报表"
      width="96%"
      top="2vh"
      class="preview-dialog design-dialog"
      destroy-on-close
      @closed="designUrl = ''"
    >
      <div class="preview-body design-body">
        <div v-if="designLoading" class="preview-loading">
          <el-icon class="spin" :size="18"><Loading /></el-icon>
          <span>正在加载设计器…</span>
        </div>
        <iframe
          v-if="designUrl"
          ref="designFrameRef"
          :src="designUrl"
          class="preview-frame"
          title="设计报表"
          allow="fullscreen"
          referrerpolicy="same-origin"
          @load="onDesignLoad"
        />
      </div>
      <template #footer>
        <el-button @click="designVisible = false">关闭</el-button>
        <el-button type="primary" plain :icon="TopRight" @click="openDesignNewTab">
          新窗口打开
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* 整页只放一块卡片：铺满内容区，滚动交给 iframe 自己 */
.page.report-page {
  display: flex;
  height: 100%;
  padding: 0;
}

.report-card {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-direction: column;
  overflow: hidden;
  background: var(--erp-card-bg, #fff);
  border: 1px solid var(--erp-border, #e5e9f2);
  border-radius: 12px;
  /* 与其它页面的 .card 同一层阴影，避免这块「贴在背景上」显得轻薄 */
  box-shadow: var(--erp-shadow, 0 1px 3px rgba(16, 26, 46, 0.06));
}

/* ------------------------------- 顶部工具栏 ------------------------------- */
.report-bar {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 16px;
  /* 极浅的渐变把工具栏与白色内容的层次拉开，同时不抢报表本身的视觉 */
  background: linear-gradient(180deg, #fbfdff 0%, #ffffff 100%);
  border-bottom: 1px solid var(--erp-border, #eef2f7);
}

.bar-left {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 10px;
}

/* 图标方块：给标题一个视觉锚点，颜色沿用主题主色 */
.bar-icon {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  color: var(--erp-primary, #2563eb);
  background: var(--erp-primary-light, #dbeafe);
  border-radius: 8px;
}

.bar-text {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.bar-heading {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 8px;
  /* 极窄时让状态胶囊换行，而不是把标题挤成两行 */
  flex-wrap: wrap;
  row-gap: 4px;
}

.bar-title {
  font-size: 15px;
  font-weight: 600;
  line-height: 20px;
  color: var(--erp-text, #1f2937);
  letter-spacing: 0.2px;
  white-space: nowrap;
}

/* 状态胶囊：只表达「可用 / 不可用」，高度与按钮一致的视觉重量 */
.bar-status {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 5px;
  height: 20px;
  padding: 0 8px;
  font-size: 11.5px;
  line-height: 1;
  color: #64748b;
  background: #f1f5f9;
  border-radius: 999px;
}

.bar-status .dot {
  width: 5px;
  height: 5px;
  background: currentColor;
  border-radius: 50%;
  opacity: 0.85;
}

.bar-status.is-ok {
  color: #15803d;
  background: #ecfdf5;
}

.bar-status.is-warn {
  color: #b45309;
  background: #fffbeb;
}

.bar-sub {
  overflow: hidden;
  font-size: 12px;
  line-height: 17px;
  color: var(--erp-text-secondary, #6b7280);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.bar-actions {
  display: flex;
  flex: none;
  align-items: center;
  gap: 8px;
}

/* 按钮：用默认尺寸对齐其它页面；hover 微微抬起、禁用态降低对比、键盘 focus 有描边 */
.bar-actions :deep(.el-button) {
  transition:
    background-color 0.16s ease,
    border-color 0.16s ease,
    color 0.16s ease,
    box-shadow 0.16s ease;
}

.bar-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.bar-actions :deep(.el-button:not(.is-disabled):hover) {
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.12);
}

.bar-actions :deep(.el-button.is-disabled) {
  opacity: 0.55;
}

/* --------------------------------- 内容区 --------------------------------- */
.report-body {
  position: relative;
  flex: 1;
  min-height: 320px;
  background: #f8fafc;
}

.report-frame {
  display: block;
  width: 100%;
  height: 100%;
  border: 0;
  background: #fff;
  /* 从骨架切到报表时淡入，避免「突然一整块出现」 */
  animation: report-fade 0.26s ease both;
}

@keyframes report-fade {
  from {
    opacity: 0;
  }

  to {
    opacity: 1;
  }
}

/* 加载态：小圆角卡片包住转圈的图标，下方两行文案 */
.report-mask {
  position: absolute;
  inset: 0;
  z-index: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
  align-items: center;
  justify-content: center;
  color: #64748b;
  background: radial-gradient(120% 120% at 50% 0%, #fff 0%, #f8fafc 100%);
}

.mask-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  margin-bottom: 8px;
  color: var(--erp-primary, #2563eb);
  background: #fff;
  border: 1px solid var(--erp-border, #e5e9f2);
  border-radius: 12px;
  box-shadow: 0 6px 16px rgba(16, 26, 46, 0.06);
}

.mask-title {
  font-size: 13px;
  font-weight: 500;
  color: #334155;
}

.mask-hint {
  font-size: 11.5px;
  color: #94a3b8;
}

.spin {
  animation: report-spin 1s linear infinite;
}

@keyframes report-spin {
  to {
    transform: rotate(360deg);
  }
}

/* 失败态：居中说明 + 重试 + 启动命令；窄高屏幕内部可滚动，不会把内容切掉 */
.report-tip {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
  padding: 24px 16px;
  overflow: auto;
}

.report-tip :deep(.el-empty) {
  padding: 0;
}

.report-tip :deep(.el-empty__description p) {
  font-size: 13.5px;
  color: #475569;
}

.tip-actions {
  margin-bottom: 12px;
}

.tip-help {
  max-width: 520px;
  font-size: 12px;
  line-height: 1.9;
  /* 与上面的说明、按钮保持同一条中轴线 */
  color: #94a3b8;
  text-align: center;
}

.tip-help code {
  display: inline-block;
  padding: 3px 8px;
  font-family: 'Cascadia Code', Consolas, 'Courier New', monospace;
  font-size: 11.5px;
  line-height: 1.6;
  color: #334155;
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  /* 命令要能整段选中复制 */
  user-select: all;
}

/* ------------------------------- 窄屏适配 ------------------------------- */
/* 中屏：先收掉副标题，保证标题与按钮不被挤压 */
@media (max-width: 900px) {
  .report-bar {
    gap: 10px;
    padding: 10px 12px;
  }

  .bar-sub {
    display: none;
  }
}

/* 小屏：工具栏允许换行，按钮整体靠右另起一行，不横向溢出 */
@media (max-width: 720px) {
  .report-card {
    border-radius: 10px;
  }

  .report-bar {
    flex-wrap: wrap;
    row-gap: 8px;
  }

  .bar-icon {
    width: 26px;
    height: 26px;
    border-radius: 7px;
  }

  .bar-title {
    font-size: 14px;
  }

  .bar-actions {
    width: 100%;
    justify-content: flex-end;
  }
}

/* 超小屏：按钮改为上下排列并撑满整行，文字不会被裁掉 */
@media (max-width: 560px) {
  .report-bar {
    padding: 10px;
  }

  .bar-actions {
    flex-direction: column;
    align-items: stretch;
  }

  .bar-actions :deep(.el-button) {
    width: 100%;
    margin: 0;
  }
}

/* 尊重「减少动态效果」的系统设置 */
@media (prefers-reduced-motion: reduce) {
  .spin,
  .report-frame {
    animation: none;
  }
}
</style>

<style>
/* 预览弹窗：el-dialog 渲染到 body 上，上面的 scoped 样式匹配不到，这里单独写一份 */
.preview-dialog .el-dialog__body {
  padding-top: 0;
}

.preview-dialog .preview-body {
  position: relative;
  height: 72vh;
  overflow: hidden;
  background: #f8fafc;
  border: 1px solid #e5e9f2;
  border-radius: 8px;
}

.preview-dialog .design-body {
  /* 父级 .el-dialog__body 是 flex 容器，这里让它自己撑满 */
  flex: 1;
  height: auto;
  min-height: 0;
}

/* 设计弹窗：距顶 2vh、距底 2vh（高度 = 100vh - 4vh，头/尾固定，中间自适应） */
.el-dialog.design-dialog {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 4vh);
  max-height: calc(100vh - 4vh);
  margin-bottom: 0;
  overflow: hidden;
}

.design-dialog .el-dialog__header,
.design-dialog .el-dialog__footer {
  flex: none;
}

.design-dialog .el-dialog__body {
  display: flex;
  flex: 1;
  min-height: 0;
  padding-top: 0;
  overflow: hidden;
}

.preview-dialog .preview-frame {
  display: block;
  width: 100%;
  height: 100%;
  background: #fff;
  border: 0;
}

.preview-dialog .preview-loading {
  position: absolute;
  inset: 0;
  z-index: 1;
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  color: #64748b;
  background: #fff;
}

.preview-dialog .spin {
  animation: preview-dialog-spin 1s linear infinite;
}

@keyframes preview-dialog-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 900px) {
  .preview-dialog {
    width: 94% !important;
  }

  .preview-dialog .preview-body:not(.design-body) {
    height: 64vh;
  }
}
</style>
