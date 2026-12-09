/** AI 助手接口（侧边栏一级菜单「AI助手」→ /ai/chat）。 */
import http from './http'
import type { ApiResult } from '@/types'

/** 数据库口径（后端 `AI_DB_*` 配置的只读摘要，不含连接串与口令） */
export interface AiDbInfo {
  type: 'sqlserver' | 'oracle' | 'postgresql' | 'mysql' | string
  label: string
  connectionMode: 'mcp' | 'direct' | string
  connectionLabel: string
  description: string
  mcpPrefix: string
}

/** 网关（dsh-api-gateway）探活结果 */
export interface AiGatewayState {
  reachable: boolean
  /** true=已启用；false=明确未启用；null=DSH 全局鉴权拦截，业务开关状态未知 */
  enabled: boolean | null
  version: string
  /** 服务端是否已配好 apiKey + workspaceId（不回显具体值） */
  configured: boolean
  baseUrl: string
  error: string
  /** 网关 HTTP 状态码；0 表示未收到 HTTP 响应 */
  httpStatus: number
  /** 端口可达但 DSH Web 全局认证未通过（401/403） */
  authRequired: boolean
}

/** 页面初始化信息 */
export interface AiMeta {
  /** 四项都就绪（开关打开 + 网关可达且已启用 + 凭证齐全）才为 true */
  ready: boolean
  /** 未就绪的原因（就绪时为空串） */
  reason: string
  gateway: AiGatewayState
  db: AiDbInfo
  provider: string
  model: string
  maxQuestion: number
  timeoutSeconds: number
  examples: string[]
  /** 余额（随 meta 一起下发，省一次请求） */
  balance?: AiBalance
}

/** AI 余额（支付壳：只记金额，不含任何支付渠道信息） */
export interface AiBalance {
  /** 余额（元），两位小数 */
  amount: string
  /** 超管：不受余额限制 */
  isSuperUser: boolean
  /** 超管免扣费 */
  unlimited: boolean
  totalRecharged: string
  totalSpent: string
  lastRechargeAt: string
  /** 计费口径：主口径按「元 / 百万 token」，另给换算后的每千 token 价 */
  price: {
    /** 输入：元 / 百万 token（当前 3 元） */
    inputPer1M: string
    /** 输出：元 / 百万 token（当前 15 元） */
    outputPer1M: string
    /** 输入：元 / 千 token（= inputPer1M / 1000） */
    inputPer1k: string
    /** 输出：元 / 千 token（= outputPer1M / 1000） */
    outputPer1k: string
    estimateOutputTokens: number
    minCharge: string
    rechargeMax: string
  }
}

/** 会话摘要（历史会话列表的一行） */
export interface AiConversation {
  id: string
  title: string
  messageCount: number
  /** `YYYY-MM-DD HH:mm:ss`，空串表示还没消息 */
  lastMessageAt: string
  createdAt: string
}

/** 会话里的一条消息 */
export interface AiMessage {
  id: string
  role: 'user' | 'assistant' | string
  content: string
  taskId: string
  createdAt: string
}

/** 提交问题后的回执（回答要靠轮询拿） */
export interface AiChatSubmit {
  taskId: string
  /** 本次问答所属会话：首次提问会自动新建，前端据此刷新左侧列表 */
  conversationId: string
  title: string
  model: { provider?: string; model?: string }
  question: string
  db: AiDbInfo
  /** 本次隔离绑定（isolated = 独占工作区，shared = 回落兜底） */
  isolation?: { mode: string; workspaceId: string; detail: string }
  /** 本次计费：cost = 估算花费，balance = 扣后余额，free = 超管免扣 */
  billing?: { cost: string; balance?: string | null; free?: boolean }
}

/** 任务查询结果 */
export interface AiTaskResult {
  taskId: string
  status: 'running' | 'done' | string
  answer: string
  conversationId: string
  workspaceId: string
  submittedAt: number
}

/** 页面首屏：能不能用、用的哪个库、示例问题 */
export async function fetchAiMeta(): Promise<ApiResult<AiMeta>> {
  return (await http.get('/ai/meta/')) as unknown as ApiResult<AiMeta>
}

/**
 * 历史会话列表（当前用户 + 当前企业，按最近消息时间倒序）。
 *
 * `quiet=true` 带 `X-Quiet: 1`，后端不写操作日志 —— 用于「提问 / 回答落地后的列表补拉」，
 * 那不是人主动查询，只是程序把条数对齐（否则每问一次就多一条「查询」）。
 * 人打开页面或点刷新时不传，照常留痕。
 */
export async function fetchAiConversations(
  options: { quiet?: boolean } = {},
): Promise<ApiResult<{ list: AiConversation[] }>> {
  return (await http.get('/ai/conversations/', {
    headers: options.quiet ? { 'X-Quiet': '1' } : undefined,
  })) as unknown as ApiResult<{ list: AiConversation[] }>
}

/** 新建会话的结果：会话本体 + 本次工作区绑定状态 */
export interface AiCreateConversationResult {
  conversation: AiConversation
  isolation?: { mode: string; workspaceId: string; detail: string }
}

/**
 * 显式新建会话：后端会**同步**建会话行并绑定工作区（不再等第一条提问才建）。
 * `isolation.mode=shared` 表示工作区没建成、本次会话会与其他会话共用上下文。
 */
export async function createAiConversation(
  title = '',
): Promise<ApiResult<AiCreateConversationResult>> {
  return (await http.post('/ai/conversations/', { title })) as unknown as ApiResult<AiCreateConversationResult>
}

/** 会话详情：标题 + 全部消息（选历史会话继续对话时用） */
export async function fetchAiConversation(
  conversationId: string,
): Promise<ApiResult<{ conversation: AiConversation; messages: AiMessage[] }>> {
  return (await http.get(`/ai/conversations/${conversationId}/`)) as unknown as ApiResult<{
    conversation: AiConversation
    messages: AiMessage[]
  }>
}

/** 删除会话（连带消息一起删） */
export async function deleteAiConversation(conversationId: string): Promise<ApiResult<{ id: string; deleted: boolean }>> {
  return (await http.delete(`/ai/conversations/${conversationId}/`)) as unknown as ApiResult<{
    id: string
    deleted: boolean
  }>
}

/**
 * 提交问题。
 *
 * 后端只负责把问题转发给 DeepSeek Harness 并立刻返回 `taskId`（智能体查库 + 生成
 * 往往要十几秒），结果由 `fetchAiTask` 轮询获取 —— 这样不受 axios 默认 20 秒超时限制。
 *
 * `conversationId` 为空表示「新对话」：后端会建一个新会话并在回执里带回 id。
 */
export async function submitAiQuestion(
  question: string,
  conversationId?: string,
  signal?: AbortSignal,
): Promise<ApiResult<AiChatSubmit>> {
  // 审计里的按钮文案（「提问」）由后端按路径定（apps/system/operation_logs.py::_BUTTON_BY_PATH）：
  // HTTP 头只支持 ASCII，中文塞进 X-Action-Name 会被浏览器发成空串。
  // signal：页面上「停止生成」在提问阶段直接断开这个请求（AbortController）。
  return (await http.post('/ai/chat/', {
    question,
    conversationId: conversationId || '',
  }, { signal })) as unknown as ApiResult<AiChatSubmit>
}

/**
 * 查询任务：running / done，done 时 `answer` 即回答。
 *
 * 带 `X-Quiet: 1`：这是**程序自己的轮询**（1.5s 一次），不是人工查看。
 * 不静默的话，等一次 30 秒的回答就会在操作日志里多出十来条「AI助手 · 查询」。
 * 真正的人工动作是 `submitAiQuestion` 那一次 POST，它照常留痕。
 */
export async function fetchAiTask(taskId: string): Promise<ApiResult<AiTaskResult>> {
  return (await http.get(`/ai/chat/${taskId}/`, {
    headers: { 'X-Quiet': '1' },
  })) as unknown as ApiResult<AiTaskResult>
}

/** 取消还在跑的任务 */
export async function cancelAiTask(taskId: string): Promise<ApiResult<{ taskId: string; cancelled: boolean }>> {
  return (await http.post(`/ai/chat/${taskId}/cancel/`)) as unknown as ApiResult<{ taskId: string; cancelled: boolean }>
}

/** 当前用户余额 + 计费口径 */
export async function fetchAiBalance(): Promise<ApiResult<AiBalance>> {
  return (await http.get('/ai/balance/')) as unknown as ApiResult<AiBalance>
}

/**
 * 充值（**演示用**：后端直接改数据库余额，不接微信 / 支付宝等真实支付）。
 * 真实接入时这里应改为「创建支付订单 → 轮询/回调确认 → 再刷新余额」。
 */
export async function rechargeAi(amount: string | number): Promise<ApiResult<AiBalance & { recharged: string }>> {
  return (await http.post('/ai/recharge/', { amount })) as unknown as ApiResult<AiBalance & { recharged: string }>
}
