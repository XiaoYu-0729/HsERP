<template>
  <div class="page ai-page">
    <div class="panel">
      <header class="panel-head">
        <div>
          <h2 class="page-title">AI 助手</h2>
          <p class="page-subtitle">
            问题经 dsh-api-gateway 转发给 DeepSeek Harness，由它查询数据库后作答；<b>只读</b>，不会修改任何数据
          </p>
          <div class="meta-line">
            <el-tag size="small" effect="plain">{{ dbLabel }}</el-tag>
            <el-tag size="small" effect="plain" type="info">{{ connectionLabel }}</el-tag>
            <span v-if="modelLabel" class="meta-text">{{ modelLabel }}</span>
          </div>
        </div>
        <div class="head-actions">
          <el-tag
            v-if="balanceInfo"
            type="primary"
            effect="light"
            size="small"
            class="balance-tag"
            @click="goRecharge"
          >
            {{ balanceInfo.unlimited ? '余额不限' : `余额 ¥${balanceInfo.amount}` }}
          </el-tag>
          <el-tag :type="statusTag.type" effect="light" size="small">{{ statusTag.text }}</el-tag>
        </div>
      </header>

      <!-- 未就绪（网关没起 / 业务端点未启用 / 凭证没配）时说清楚该做什么 -->
      <el-alert
        v-if="meta && !meta.ready"
        class="ready-alert"
        type="warning"
        show-icon
        :closable="false"
        title="AI 服务暂不可用"
        :description="meta.reason"
      />

      <!-- 新建会话：独立成行，放在历史会话区上方、靠右（不与会话项混排） -->
      <div class="ai-body">
        <!-- 对话区 -->
        <section class="chat">
          <div ref="scrollRef" v-loading="loadingDetail" class="chat-scroll">
            <div v-if="!turns.length" class="empty">
              <div class="empty-icon">
                <el-icon><ChatDotSquare /></el-icon>
              </div>
              <p class="empty-title">{{ activeId ? '这个会话还没有消息' : '问点什么吧，我会先查库再回答' }}</p>
              <p class="empty-sub">只支持查询：表结构、数据统计、明细筛选；增删改与建表改表一律拒绝</p>
              <div v-if="!activeId" class="examples">
                <button v-for="item in examples" :key="item" type="button" class="example" @click="ask(item)">
                  {{ item }}
                </button>
              </div>
            </div>

            <div v-for="turn in turns" :key="turn.id" class="turn">
              <!-- 用户：气泡靠右，头像在最右侧 -->
              <div class="row user">
                <div class="bubble ask">
                  <div class="text">{{ turn.question }}</div>
                </div>
                <div class="avatar user-avatar" :title="userStore.displayName">{{ userInitial }}</div>
              </div>

              <!-- AI：头像固定在最左侧，气泡自适应内容 -->
              <div class="row ai">
                <div class="avatar ai-avatar">
                  <el-icon><MagicStick /></el-icon>
                </div>
                <div class="bubble answer" :class="{ failed: turn.status === 'error' }">
                  <!-- 运行中 -->
                  <div v-if="turn.status === 'running'" class="running">
                    <span class="dots"><i /><i /><i /></span>
                    <span class="running-text">正在查询数据库并整理答案…</span>
                    <el-button link type="danger" size="small" @click="stopCurrent">停止生成</el-button>
                  </div>

                  <!-- 失败 -->
                  <div v-else-if="turn.status === 'error'" class="error">
                    <el-icon><WarningFilled /></el-icon>
                    <div>
                      <p class="error-text">{{ turn.error }}</p>
                      <el-button link type="primary" size="small" @click="retry(turn)">重试</el-button>
                    </div>
                  </div>

                  <!-- 已取消 / 未完成 -->
                  <p v-else-if="turn.status === 'cancelled'" class="muted">已中止本次问答</p>

                  <!-- 回答：文本 / 代码块 / 表格分块渲染 -->
                  <template v-else>
                    <template v-for="(block, index) in turn.blocks" :key="index">
                      <pre v-if="block.kind === 'code'" class="code"><code>{{ block.code }}</code></pre>
                      <div v-else-if="block.kind === 'table'" class="table-wrap">
                        <table class="answer-table">
                          <thead>
                            <tr>
                              <th v-for="(cell, i) in block.head" :key="i" v-html="inline(cell)" />
                            </tr>
                          </thead>
                          <tbody>
                            <tr v-for="(row, r) in block.rows" :key="r">
                              <td v-for="(cell, c) in row" :key="c" v-html="inline(cell)" />
                            </tr>
                          </tbody>
                        </table>
                      </div>
                      <div v-else class="md" v-html="block.html" />
                    </template>
                    <div class="answer-foot">
                      <span v-if="turn.elapsed">耗时 {{ turn.elapsed }}s</span>
                      <span v-if="turn.model">· {{ turn.model }}</span>
                    </div>
                  </template>
                </div>
              </div>
            </div>
          </div>

          <!-- 新建会话：当前会话区最右下方（消息列表与输入框之间，右对齐） -->
          <div class="chat-foot">
            <el-button
              class="new-conv-btn"
              type="primary"
              plain
              :icon="Plus"
              :loading="creatingConversation"
              @click="newConversation"
            >
              新建会话
            </el-button>
          </div>

          <footer class="composer">
            <el-input
              ref="questionRef"
              v-model="question"
              class="question-input"
              type="textarea"
              :rows="1"
              resize="none"
              :maxlength="maxQuestion"
              show-word-limit
              placeholder="例如：部门表里现在有多少个部门？（Enter 发送，Shift + Enter 换行）"
              @keydown="onKeydown"
            />
            <div class="composer-bar">
              <span class="tip">
                <el-icon><Lock /></el-icon>
                仅只读查询；数据以数据库实际内容为准
              </span>
              <div class="composer-actions">
                <!-- 提问中 / 生成中都能中止：提交走 AbortController，生成走网关 cancel 接口 -->
                <el-button v-if="busy" type="danger" plain :icon="CircleClose" @click="stopCurrent">
                  停止生成
                </el-button>
                <el-button
                  v-else
                  type="primary"
                  :icon="Promotion"
                  :disabled="!canSend"
                  @click="ask()"
                >
                  发送
                </el-button>
              </div>
            </div>
          </footer>
        </section>

        <!-- 历史会话：右侧，可折叠 -->
        <aside class="history" :class="{ collapsed: historyCollapsed }">
          <div class="history-head">
            <span v-if="!historyCollapsed" class="history-title">历史会话</span>
            <button
              type="button"
              class="collapse-btn"
              :title="historyCollapsed ? '展开历史会话' : '收起历史会话'"
              @click="toggleHistory"
            >
              <!-- 箭头方向 = 点击后栏体的移动方向：收起态朝左（拉出来）、展开态朝右（推回去） -->
              <el-icon><ArrowLeft v-if="historyCollapsed" /><ArrowRight v-else /></el-icon>
            </button>
          </div>

          <template v-if="!historyCollapsed">
            <div v-loading="loadingList" class="history-list">
              <p v-if="!conversations.length" class="history-empty">暂无历史会话</p>
              <button
                v-for="item in conversations"
                :key="item.id"
                type="button"
                class="conv"
                :class="{ active: item.id === activeId }"
                @click="selectConversation(item.id)"
              >
                <span class="conv-main">
                  <span class="conv-title">{{ item.title }}</span>
                  <span class="conv-time">{{ shortTime(item.lastMessageAt) }} · {{ item.messageCount }} 条</span>
                </span>
                <el-icon class="conv-del" title="删除会话" @click.stop="removeConversation(item)">
                  <Delete />
                </el-icon>
              </button>
            </div>
          </template>
          <span v-else class="collapsed-label">历史会话</span>
        </aside>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * AI 助手页。
 *
 * 布局：中间对话流（AI 头像固定在左、用户头像在右）+ 右侧可折叠的历史会话栏。
 *
 * 交互是「提交 → 轮询」：`POST /api/ai/chat/` 立刻返回 taskId（并带回 conversationId），
 * 页面每 1.5s 查一次 `GET /api/ai/chat/<id>/`，直到 `status=done` 再渲染回答。
 * 原因见 api/ai.ts 的注释（智能体查库 + 生成经常十几秒，同步等会被 axios 的 20 秒超时打断）。
 *
 * 中止：提问阶段不硬断请求（断开就拿不到 taskId，网关任务会变成孤儿），只标记取消、
 * 拿到回执后补一次 cancel；生成阶段调网关 `POST /api/ai/chat/<taskId>/cancel/` 并停本地轮询。
 *
 * 会话存在后端（`T_AI_CONVERSATION` / `T_AI_MESSAGE`），不是网关的会话列表
 * （网关只有「一 (用户×工作区) 一条会话」的 memory 接口，且一个用户只分配一个工作区），
 * 详见 apps/ai/services.py 与 apps/ai/workspaces.py。
 */
import { computed, nextTick, onActivated, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { isErrorNotified } from '@/api/http'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  ArrowLeft,
  ArrowRight,
  ChatDotSquare,
  CircleClose,
  Delete,
  Lock,
  MagicStick,
  Plus,
  Promotion,
  WarningFilled,
} from '@element-plus/icons-vue'

import {
  cancelAiTask,
  fetchAiBalance,
  createAiConversation,
  deleteAiConversation,
  fetchAiConversation,
  fetchAiConversations,
  fetchAiMeta,
  fetchAiTask,
  submitAiQuestion,
  type AiBalance,
  type AiConversation,
  type AiMeta,
} from '@/api/ai'
import { useUserStore } from '@/stores/user'

/** 轮询间隔与单次网络失败的重试上限（连续失败才判为错误） */
const POLL_INTERVAL = 1500
const MAX_NETWORK_RETRIES = 3
/** 历史会话栏的折叠状态（记住用户的选择） */
const HISTORY_COLLAPSED_KEY = 'erp_ai_history_collapsed'
/** 输入框高度：3 行起步，最长 300px（超过就固定高度 + 纵向滚动条） */
const INPUT_MIN_HEIGHT = 76
const INPUT_MAX_HEIGHT = 300

type Block =
  | { kind: 'text'; html: string }
  | { kind: 'code'; lang: string; code: string }
  | { kind: 'table'; head: string[]; rows: string[][] }

/** 空回答 / 结果缺失时统一展示的提示（红色错误样式，不再用灰色占位） */
const EMPTY_ANSWER_MESSAGE = 'AI 未返回任何内容（可能模型未响应或任务被中断），请点击重试或换个问法'

interface Turn {
  id: number
  question: string
  status: 'running' | 'done' | 'error' | 'cancelled'
  taskId: string
  answer: string
  blocks: Block[]
  error: string
  elapsed: number
  model: string
  startedAt: number
  cancelled: boolean
  createdAt?: string
}

const userStore = useUserStore()
const meta = ref<AiMeta | null>(null)
const question = ref('')
const turns = ref<Turn[]>([])
/** 余额（meta 里带一份，充值 / 扣费后再局部刷新） */
const balanceInfo = ref<AiBalance | null>(null)
const router = useRouter()

async function loadBalance() {
  try {
    const res = await fetchAiBalance()
    if (res.code === 200 && res.data) balanceInfo.value = res.data
  } catch {
    // 余额拉不到不影响问答：后端在提交时会兜底校验
  }
}

function goRecharge() {
  router.push('/ai/recharge')
}

const conversations = ref<AiConversation[]>([])
/** 当前会话 id；空串 = 新对话（第一次提问时才在后端建行） */
const activeId = ref('')
const sending = ref(false)
const loadingList = ref(false)
const loadingDetail = ref(false)
const historyCollapsed = ref(readCollapsed())
const scrollRef = ref<HTMLElement | null>(null)
/** 输入框实例：Element Plus 的 el-input 把原生 textarea 暴露在 `.textarea` */
const questionRef = ref<{ textarea?: HTMLTextAreaElement } | null>(null)
let turnSeq = 0
let disposed = false
/** 提问阶段的取消柄：只覆盖「POST /api/ai/chat/」这一段，生成阶段靠网关 cancel */
let submitAbort: AbortController | null = null

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(HISTORY_COLLAPSED_KEY) === '1'
  } catch {
    return false
  }
}

function toggleHistory() {
  historyCollapsed.value = !historyCollapsed.value
}

watch(historyCollapsed, (value) => {
  try {
    localStorage.setItem(HISTORY_COLLAPSED_KEY, value ? '1' : '0')
  } catch {
    // 隐私模式下写不进去也不影响使用
  }
})

const examples = computed(() => meta.value?.examples?.length ? meta.value.examples : [
  '数据库里有哪些用户表？',
  '部门表里现在有多少个部门？',
])
const maxQuestion = computed(() => meta.value?.maxQuestion || 2000)
const userInitial = computed(() => (userStore.displayName || '我').slice(0, 1).toUpperCase())
const dbLabel = computed(() => {
  const db = meta.value?.db
  return db ? `数据库：${db.label}` : '数据库：—'
})
const connectionLabel = computed(() => meta.value?.db?.connectionLabel || '只读查询')
const modelLabel = computed(() => {
  const provider = meta.value?.provider || ''
  const model = meta.value?.model || ''
  if (provider && model) return `${provider} / ${model}`
  return model || provider || ''
})
const statusTag = computed(() => {
  if (!meta.value) return { text: '检测中…', type: 'info' as const }
  if (meta.value.ready) return { text: '服务正常', type: 'success' as const }
  return { text: '未就绪', type: 'warning' as const }
})
/** 有提问/轮询在跑时不让重复提交、切会话，并把「发送」换成「停止生成」 */
const busy = computed(() => sending.value || turns.value.some((t) => t.status === 'running'))
const canSend = computed(() => !!question.value.trim() && !busy.value && !!meta.value?.ready)

/** HTML 转义：回答文本来自模型，一律按纯文本处理，只放开少量安全标记 */
function esc(raw: string): string {
  return raw.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

/** 行内标记：`code` 与 **bold**（先转义，再只替换这两种） */
function inline(raw: string): string {
  return esc(raw || '')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
}

/** 段落块：保留换行（pre-wrap），列表行加圆点，标题行加粗 */
function textToHtml(raw: string): string {
  const lines = raw.split('\n').map((line) => {
    const trimmed = line.trim()
    if (!trimmed) return ''
    const heading = trimmed.match(/^#{1,6}\s+(.*)$/)
    if (heading) return `<strong>${inline(heading[1])}</strong>`
    const bullet = trimmed.match(/^[-*]\s+(.*)$/)
    if (bullet) return `• ${inline(bullet[1])}`
    return inline(line)
  })
  return lines.join('\n')
}

function isTableRow(line: string): boolean {
  return /^\s*\|.*\|\s*$/.test(line)
}

function isDividerRow(line: string): boolean {
  return /^\s*\|(\s*:?-{2,}:?\s*\|)+\s*$/.test(line)
}

function splitRow(line: string): string[] {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((cell) => cell.trim())
}

/** 把回答切成「文本 / 代码块 / 表格」三类块（模型常返回 markdown 表格） */
function toBlocks(raw: string): Block[] {
  const blocks: Block[] = []
  const lines = (raw || '').replace(/\r\n/g, '\n').split('\n')
  let buffer: string[] = []

  const flush = () => {
    if (!buffer.length) return
    const text = buffer.join('\n')
    if (text.trim()) blocks.push({ kind: 'text', html: textToHtml(text) })
    buffer = []
  }

  for (let i = 0; i < lines.length; i += 1) {
    const fence = lines[i].match(/^\s*```(\w*)\s*$/)
    if (fence) {
      flush()
      const lang = fence[1] || ''
      const code: string[] = []
      i += 1
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) {
        code.push(lines[i])
        i += 1
      }
      blocks.push({ kind: 'code', lang, code: code.join('\n') })
      continue
    }
    if (isTableRow(lines[i]) && i + 1 < lines.length && isDividerRow(lines[i + 1])) {
      flush()
      const head = splitRow(lines[i])
      const rows: string[][] = []
      i += 2
      while (i < lines.length && isTableRow(lines[i])) {
        rows.push(splitRow(lines[i]))
        i += 1
      }
      i -= 1
      blocks.push({ kind: 'table', head, rows })
      continue
    }
    buffer.push(lines[i])
  }
  flush()
  return blocks
}

function shortTime(raw: string): string {
  if (!raw) return ''
  // 后端给的是 `YYYY-MM-DD HH:mm:ss`：列表里只留「月-日 时:分」
  return raw.length >= 16 ? `${raw.slice(5, 10)} ${raw.slice(11, 16)}` : raw
}

function scrollToBottom() {
  nextTick(() => {
    const el = scrollRef.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

/**
 * 输入框高度自适应：内容变多就长高，删掉内容再缩回；到 300px 就固定高度、
 * 由 textarea 自己出纵向滚动条，避免把整页撑破。
 *
 * 用 `height:auto → scrollHeight → 赋值` 这套标准做法（Element Plus 的 `autosize`
 * 只能按行数算，满足不了「最多 500px」这种像素级上限）。
 */
function resizeInput() {
  const el = questionRef.value?.textarea
  if (!el) return
  el.style.height = 'auto'
  const contentHeight = el.scrollHeight
  const next = Math.min(Math.max(contentHeight, INPUT_MIN_HEIGHT), INPUT_MAX_HEIGHT)
  el.style.height = `${next}px`
  el.style.overflowY = contentHeight > INPUT_MAX_HEIGHT ? 'auto' : 'hidden'
}

/** 输入变化（含发送后清空、切会话）都重新量一次高度 */
watch(question, () => nextTick(resizeInput))

async function loadMeta() {
  try {
    const res = await fetchAiMeta()
    if (res.code === 200 && res.data) {
      meta.value = res.data
      if (res.data.balance) balanceInfo.value = res.data.balance
    }
  } catch {
    // 元信息拿不到不影响页面打开：状态标签停在「未就绪」，发送按钮保持禁用
  }
}

/**
 * 加载历史会话列表。
 *
 * `quiet=true`：程序自身补拉（新会话回执后 / 回答落地后 / 删除后）不写操作日志，
 * 否则每问一次就会多一条「AI助手 · 查询」。人打开页面时用默认值，照常留痕。
 */
async function loadConversations(options: { quiet?: boolean } = {}) {
  loadingList.value = true
  try {
    const res = await fetchAiConversations({ quiet: options.quiet })
    if (res.code === 200 && res.data) conversations.value = res.data.list || []
  } catch {
    // 列表加载失败不阻断提问
  } finally {
    loadingList.value = false
  }
}

/**
 * 新建会话：**同步**让后端建会话行 + 绑定工作区，拿到 id 后再清空对话区。
 *
 * 之前是纯前端清空（懒创建），结果是"点了新建但后端还没有这条会话"，
 * 用户也看不到工作区到底建成了没有。现在建不成功会明确提示，而不是静默复用旧上下文。
 */
const creatingConversation = ref(false)

async function newConversation() {
  if (busy.value) {
    ElMessage.warning('请先停止当前问答，再新建会话')
    return
  }
  if (creatingConversation.value) return
  creatingConversation.value = true
  try {
    const res = await createAiConversation()
    if (res.code !== 200 || !res.data?.conversation) {
      ElMessage.error(res.msg || '新建会话失败')
      return
    }
    activeId.value = res.data.conversation.id
    turns.value = []
    question.value = ''
    if (res.data.isolation?.mode === 'shared') {
      ElMessage.warning('AI 服务当前无法创建独立工作区，本会话将与其他会话共用上下文')
    }
  } catch (error: any) {
    if (!isErrorNotified(error)) ElMessage.error(error?.message || '新建会话失败')
  } finally {
    creatingConversation.value = false
  }
}

/** 选历史会话：拉回全部消息，按「用户问 → 助手答」还原成对话流 */
async function selectConversation(id: string) {
  if (id === activeId.value) return
  if (busy.value) {
    ElMessage.warning('请先停止当前问答，再切换会话')
    return
  }
  loadingDetail.value = true
  try {
    const res = await fetchAiConversation(id)
    if (res.code !== 200 || !res.data) {
      ElMessage.warning(res.msg || '加载会话失败')
      return
    }
    activeId.value = id
    turns.value = toTurns(res.data.messages || [])
    scrollToBottom()
  } catch {
    ElMessage.warning('加载会话失败')
  } finally {
    loadingDetail.value = false
  }
}

function toTurns(messages: { role: string; content: string; taskId: string; createdAt: string }[]): Turn[] {
  const list: Turn[] = []
  let current: Turn | null = null
  for (const item of messages) {
    if (item.role === 'user') {
      current = {
        id: (turnSeq += 1),
        question: item.content || '',
        // 只有「问」没有「答」：按"结果缺失"处理，统一走错误态（红字 + 重试）。
        // 若下面找到了回答，会被改回 done（见下方 current.status = 'done'）
        status: 'error',
        error: EMPTY_ANSWER_MESSAGE,
        taskId: item.taskId || '',
        answer: '',
        blocks: [],
        elapsed: 0,
        model: '',
        startedAt: 0,
        cancelled: false,
        createdAt: item.createdAt,
      }
      list.push(current)
    } else if (current) {
      const content = (item.content || '').trim()
      if (content) {
        current.status = 'done'
        current.answer = content
        current.blocks = toBlocks(content)
      }
      // content 为空 → 保持 error（结果缺失），不显示空白气泡
      current = null
    }
  }
  return list
}

async function removeConversation(item: AiConversation) {
  if (busy.value) {
    ElMessage.warning('请先停止当前问答，再删除会话')
    return
  }
  try {
    await ElMessageBox.confirm(`删除会话「${item.title}」及其全部消息？`, '删除会话', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    const res = await deleteAiConversation(item.id)
    if (res.code !== 200) {
      ElMessage.warning(res.msg || '删除失败')
      return
    }
    if (activeId.value === item.id) newConversation()
    await loadConversations({ quiet: true })
    ElMessage.success('已删除')
  } catch {
    ElMessage.warning('删除失败')
  }
}

function onKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.shiftKey) return
  event.preventDefault()
  ask()
}

async function ask(preset?: string) {
  const text = (preset ?? question.value).trim()
  if (!text || busy.value) return
  if (!meta.value?.ready) {
    ElMessage.warning(meta.value?.reason || 'AI 服务尚未就绪')
    return
  }

  // 必须是 reactive：轮询里改的是同一个对象的 status/blocks，若用普通对象，
  // 只有下一次 push 才会触发重渲染，气泡会一直停在「正在查询…」
  const turn = reactive<Turn>({
    id: (turnSeq += 1),
    question: text,
    status: 'running',
    taskId: '',
    answer: '',
    blocks: [],
    error: '',
    elapsed: 0,
    model: '',
    startedAt: Date.now(),
    cancelled: false,
  })
  turns.value.push(turn)
  question.value = ''
  scrollToBottom()

  const isNew = !activeId.value
  sending.value = true
  submitAbort = new AbortController()
  try {
    const res = await submitAiQuestion(text, activeId.value, submitAbort.signal)
    if (turn.cancelled) {
      // 提交期间用户点了「停止生成」：任务可能已经在网关侧建好了，这里补一次取消，
      // 免得它在后台跑完又把回答写进会话
      if (res.code === 200 && res.data?.taskId) cancelAiTask(res.data.taskId).catch(() => {})
      return
    }
    if (res.code !== 200 || !res.data?.taskId) {
      turn.status = 'error'
      turn.error = res.msg || '提交失败'
      return
    }
    turn.taskId = res.data.taskId
    // 后端已预扣本次费用：直接把新余额贴回标签，不必再请求一次
    const billed = res.data.billing
    if (billed && billed.balance && balanceInfo.value) {
      balanceInfo.value = { ...balanceInfo.value, amount: billed.balance }
    }
    const model = res.data.model || {}
    turn.model = [model.provider, model.model].filter(Boolean).join(' / ')
    // 新对话：后端刚建的会话 id 回来后再挂上，并刷新右侧列表（标题已由首问生成）
    if (isNew && res.data.conversationId) {
      activeId.value = res.data.conversationId
      loadConversations({ quiet: true })
    }
    poll(turn)
  } catch (error) {
    if (turn.cancelled || (error as { code?: string })?.code === 'ERR_CANCELED') {
      turn.status = 'cancelled'
      return
    }
    const httpError = error as { code?: number; message?: string; data?: any }
    if (httpError?.code === 402) {
      // 余额不足：后端已给明确文案与差额，这里弹「去充值」引导
      turn.status = 'error'
      turn.error = httpError.message || '余额不足，请先充值'
      const data = httpError.data || {}
      ElMessageBox.confirm(
        `${httpError.message || '余额不足'}\n本次预计 ¥${data.cost ?? '-'}，可用余额 ¥${data.balance ?? '-'}。`,
        '余额不足',
        { confirmButtonText: '去充值', cancelButtonText: '稍后再说', type: 'warning' },
      )
        .then(() => goRecharge())
        .catch(() => {})
      return
    }
    turn.status = 'error'
    // 显示后端/网络层的真实原因：401/503 等业务错误不能被统一伪装成“连不上后端”
    turn.error = httpError?.message || '提交失败，请稍后重试'
  } finally {
    submitAbort = null
    sending.value = false
    scrollToBottom()
  }
}

/** 轮询直到 done / 中止 / 超时；网络抖动重试几次再判失败 */
async function poll(turn: Turn) {
  const timeout = (meta.value?.timeoutSeconds || 180) * 1000
  let failures = 0

  while (!turn.cancelled && !disposed) {
    await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL))
    if (turn.cancelled || disposed) return

    if (Date.now() - turn.startedAt > timeout) {
      turn.status = 'error'
      turn.error = `等待超时（${Math.round(timeout / 1000)}s）：智能体仍在处理，可稍后重试`
      return
    }

    try {
      const res = await fetchAiTask(turn.taskId)
      if (turn.cancelled) return
      if (res.code !== 200 || !res.data) {
        // 任务不存在 / 网关报错属于终态，直接展示
        turn.status = 'error'
        turn.error = res.msg || '查询任务失败'
        return
      }
      failures = 0
      if (res.data.status === 'done') {
        const answer = (res.data.answer || '').trim()
        if (!answer) {
          // 任务完成但没内容：模型没响应 / 回答被吞 / 结果缺失，统一按错误展示
          turn.status = 'error'
          turn.error = EMPTY_ANSWER_MESSAGE
          turn.blocks = []
          turn.elapsed = Math.max(1, Math.round((Date.now() - turn.startedAt) / 1000))
          return
        }
        turn.status = 'done'
        turn.answer = answer
        turn.blocks = toBlocks(answer)
        turn.elapsed = Math.max(1, Math.round((Date.now() - turn.startedAt) / 1000))
        // 回答已落库：刷新右侧列表把条数/时间对齐（程序补拉，不写审计）
        loadConversations({ quiet: true })
        scrollToBottom()
        return
      }
    } catch {
      failures += 1
      if (failures >= MAX_NETWORK_RETRIES) {
        turn.status = 'error'
        turn.error = '查询结果失败：网络或后端服务异常'
        return
      }
    }
  }
}

/**
 * 中止当前请求：提问阶段与生成阶段都走这里。
 *
 * 提问阶段的请求**不硬断**（断开就拿不到 taskId，网关那边的任务会变成没人管的孤儿）：
 * 标记 cancelled 后由 `ask()` 拿到回执时补一次 cancel；生成阶段直接调网关 cancel，
 * 本地轮询看到 `turn.cancelled` 就退出。
 */
function stopCurrent() {
  const turn = turns.value.find((item) => item.status === 'running')
  if (!turn) return
  turn.cancelled = true
  turn.status = 'cancelled'
  if (turn.taskId) {
    cancelAiTask(turn.taskId).catch(() => {
      // 网关侧可能已经结束，取消失败不影响界面
    })
  }
}

function retry(turn: Turn) {
  const index = turns.value.findIndex((item) => item.id === turn.id)
  if (index >= 0) turns.value.splice(index, 1)
  ask(turn.question)
}

/**
 * 会话刷新判据（与后端的企业范围规则严格对齐）：
 *
 * - **普通用户**：`用户 + 企业` —— 会话按企业隔离，切企业后能看到的集合会变，必须重拉；
 * - **超级管理员**：只按 `用户` —— 数据范围不受企业限制，切企业后集合不变，
 *   重拉纯属浪费（还会让列表闪一下），所以刻意不触发。
 *
 * 如果只按 user.id 判断，普通用户切企业会残留上一家企业的列表；
 * 如果一律按 user+企业 判断，超管切企业又会白拉一次。两种身份要分开。
 */
const currentScopeKey = computed(() => {
  const uid = userStore.user?.id || ''
  if (!uid) return ''
  // 超管的数据范围不受企业限制（见后端 context.dataScope.crossEnterpriseAllowed），
  // 切换企业后他能看到的会话集合不变，所以**不重拉**，避免列表无谓闪烁与重复请求。
  return userStore.isSuperUser ? `${uid}::*` : `${uid}::${userStore.user?.enterpriseId || ''}`
})
let loadedScopeKey: string | null = null

async function syncForUser() {
  const key = currentScopeKey.value
  if (loadedScopeKey === key) return
  loadedScopeKey = key
  // 先清残留：别人的会话、别的企业的会话，都不能留在界面上
  turns.value = []
  activeId.value = ''
  conversations.value = []
  question.value = ''
  await loadMeta()
  if (userStore.user?.id) await loadConversations()
}

watch(currentScopeKey, () => {
  syncForUser()
})

onMounted(async () => {
  await syncForUser()
  resizeInput()
})
/** 从别的页面切回来：用户可能已经换了（登出→登录），比对 id 决定是否重拉 */
onActivated(() => {
  syncForUser()
  // 从充值页切回来：余额可能已经被改过，重新取一次（失败静默）
  if (userStore.user?.id) loadBalance()
})
onBeforeUnmount(() => {
  disposed = true
  submitAbort?.abort()
})
</script>

<style scoped>
/* 整页只有一块「对话卡片」：铺满内容区高度，内部滚动的是消息列表而不是整页。
   `.app-content` 自带 16px 内边距，这里去掉 `.page` 的默认内边距避免双层留白。 */
.page.ai-page {
  display: flex;
  height: 100%;
  padding: 0;
}

.panel {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
  padding: 16px 18px 14px;
  background: var(--erp-card-bg);
  border: 1px solid var(--erp-border);
  border-radius: var(--erp-radius);
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--erp-border);
}

.page-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
}

.page-subtitle {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--erp-text-secondary);
}

.meta-line {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
}

.meta-text {
  font-size: 11px;
  color: #94a3b8;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

/* 会话区右下角的操作位（新建会话） */
.chat-foot {
  display: flex;
  justify-content: flex-end;
  padding: 0 4px 8px;
}

.ready-alert {
  margin-top: 12px;
}

/* 左「对话」+ 右「历史会话」两栏（历史栏可折叠） */
.ai-body {
  display: flex;
  flex: 1;
  min-height: 0;
  padding-top: 12px;
  gap: 14px;
}

.chat {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

.chat-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 4px 4px 6px;
}

.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 42px 0 24px;
  text-align: center;
}

.empty-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  border-radius: 14px;
  background: #eef4ff;
  color: var(--erp-primary);
  font-size: 22px;
}

.empty-title {
  margin: 14px 0 4px;
  font-size: 14px;
  font-weight: 600;
}

.empty-sub {
  margin: 0;
  font-size: 12px;
  color: var(--erp-text-secondary);
}

.examples {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 16px;
  max-width: 720px;
}

.example {
  padding: 7px 12px;
  border: 1px solid var(--erp-border);
  border-radius: 16px;
  background: #fff;
  font-family: inherit;
  font-size: 12px;
  color: #475569;
  cursor: pointer;
  transition: all 0.15s;
}

.example:hover {
  border-color: #bfd3fb;
  background: #f8fbff;
  color: var(--erp-primary);
}

/* 一轮问答 = 用户行（气泡靠右 + 头像在右）+ 助手行（头像在左 + 气泡自适应） */
.turn {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 18px;
}

.row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  min-width: 0;
}

.row.user {
  justify-content: flex-end;
}

.row.ai {
  justify-content: flex-start;
}

.avatar {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  font-size: 16px;
}

/* 用户头像适当放大，放在消息最右侧 */
.user-avatar {
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: linear-gradient(135deg, #93c5fd, #2563eb);
  color: #fff;
  font-size: 14px;
  font-weight: 600;
  user-select: none;
}

.ai-avatar {
  /* 与用户头像同尺寸（38px），两边视觉一致 */
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 18px;
}

/* 气泡：随内容自适应宽高，最大不超过聊天区 */
.bubble {
  max-width: 82%;
  min-width: 0;
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--erp-text);
  white-space: pre-wrap;
  word-break: break-word;
}

.row.user .bubble {
  background: #e8f0ff;
  border: 1px solid #d7e4fb;
  border-top-right-radius: 4px;
}

.row.ai .bubble {
  background: #fff;
  border: 1px solid var(--erp-border);
  border-top-left-radius: 4px;
  max-width: 88%;
}

.row.ai .bubble.failed {
  background: #fff8f8;
  border-color: #fecaca;
}

.md :deep(strong) {
  font-weight: 600;
}

.md :deep(code),
.answer-table :deep(code) {
  padding: 1px 5px;
  border-radius: 4px;
  background: #eef2f7;
  font-family: 'JetBrains Mono', Consolas, monospace;
  font-size: 12px;
}

.code {
  margin: 8px 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: #0f172a;
  color: #e2e8f0;
  font-family: 'JetBrains Mono', Consolas, monospace;
  font-size: 12px;
  line-height: 1.6;
  overflow-x: auto;
  white-space: pre;
}

.table-wrap {
  margin: 8px 0;
  overflow-x: auto;
}

.answer-table {
  border-collapse: collapse;
  font-size: 12px;
  min-width: 260px;
}

.answer-table th,
.answer-table td {
  padding: 5px 10px;
  border: 1px solid var(--erp-border);
  text-align: left;
  white-space: nowrap;
}

.answer-table th {
  background: #f5f8ff;
  font-weight: 600;
  color: #334155;
}

.answer-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 6px;
  font-size: 11px;
  color: #b6c2d4;
}

.running {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #64748b;
}

.dots {
  display: inline-flex;
  gap: 3px;
}

.dots i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--erp-primary);
  animation: blink 1.2s infinite ease-in-out;
}

.dots i:nth-child(2) {
  animation-delay: 0.2s;
}

.dots i:nth-child(3) {
  animation-delay: 0.4s;
}

@keyframes blink {
  0%,
  80%,
  100% {
    opacity: 0.25;
  }
  40% {
    opacity: 1;
  }
}

.error {
  display: flex;
  gap: 8px;
  color: #b91c1c;
}

.error-text {
  margin: 0 0 4px;
  font-size: 13px;
  /* 红色沿用 .error 容器的 #b91c1c（深红，比 --el-color-danger 的浅红更醒目），
     这里只加粗，保证错误文案和正文一眼能分开 */
  color: inherit;
  font-weight: 500;
}

.muted {
  margin: 0;
  color: #94a3b8;
}

.composer {
  /* 与聊天区之间只留间距，不画分隔线 */
  padding-top: 14px;
  border-top: none;
}

/* 输入框高度由 JS 逐次测量写入（见 resizeInput）：
   这里只给下限/上限与滚动行为兜底，避免内容把整页撑破 */
.question-input :deep(.el-textarea__inner) {
  min-height: 76px;
  max-height: 300px;
  overflow-y: hidden;
  line-height: 1.6;
}

.composer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 8px;
}

.composer-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  color: #94a3b8;
}

/* 历史会话（右侧，可折叠） */
.history {
  display: flex;
  flex-direction: column;
  width: 224px;
  flex: none;
  min-height: 0;
  padding-left: 12px;
  border-left: 1px solid var(--erp-border);
  transition: width 0.18s ease, padding 0.18s ease;
}

.history.collapsed {
  width: 44px;
  /* 左右内边距对称，按钮与竖排文字才会在容器里真正水平居中 */
  padding-left: 4px;
  padding-right: 4px;
}

.history-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding-bottom: 8px;
  /* 收起时只剩一个按钮，居中放 */
  min-height: 34px;
}

.history.collapsed .history-head {
  justify-content: center;
  padding-bottom: 6px;
}

.history-title {
  /* 与「新建会话」按钮、会话条目同一字阶，看起来不「小一号」 */
  font-size: 13.5px;
  font-weight: 600;
  color: #475569;
  user-select: none;
}

.collapse-btn {
  /* 放大到 32px，并靠内边距把可点区域撑开（原来 22px 太难点） */
  width: 32px;
  height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 1px solid var(--erp-border);
  border-radius: 8px;
  background: #fff;
  color: #64748b;
  font-size: 16px;
  cursor: pointer;
  transition: all 0.15s;
}

.collapse-btn:hover {
  color: var(--erp-primary);
  border-color: #bfd3fb;
  background: #f8fbff;
}

.collapsed-label {
  writing-mode: vertical-rl;
  /* 收起后只剩这行字，放大到 13.5px 才和 32px 的折叠按钮成比例 */
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.2;
  color: #64748b;
  letter-spacing: 3px;
  margin-top: 10px;
  /* 竖排文本的块方向是横向：align-self 让它按内容宽度收缩并在容器内水平居中 */
  align-self: center;
  text-align: center;
  user-select: none;
}

/* 新建会话：挂在「服务正常」状态下方（header 右侧竖排），不与会话项混排 */
.new-conv-btn {
  height: 30px;
  padding: 0 14px;
  font-size: 12.5px;
}

.history-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.history-empty {
  margin: 12px 0 0;
  font-size: 12px;
  color: #94a3b8;
  text-align: center;
}

.conv {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 8px 9px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}

.conv:hover {
  background: #f5f8ff;
}

.conv.active {
  background: #eef4ff;
  border-color: #d3e2fb;
}

.conv-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}

.conv-title {
  font-size: 12.5px;
  color: var(--erp-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.conv-time {
  font-size: 11px;
  color: #94a3b8;
}

.conv-del {
  flex: none;
  opacity: 0;
  color: #94a3b8;
  font-size: 14px;
  transition: opacity 0.15s, color 0.15s;
}

.conv:hover .conv-del {
  opacity: 1;
}

.conv-del:hover {
  color: #dc2626;
}

/* 窄屏：历史会话折到上方，避免两栏挤在一起 */
@media (max-width: 900px) {
  .ai-body {
    flex-direction: column;
  }

  .history {
    width: 100%;
    max-height: 180px;
    padding-left: 0;
    padding-top: 10px;
    border-left: none;
    border-top: 1px solid var(--erp-border);
    order: -1;
  }

  .history.collapsed {
    width: 100%;
    padding-left: 0;
  }

  .history.collapsed .collapsed-label {
    display: none;
  }
}
</style>
