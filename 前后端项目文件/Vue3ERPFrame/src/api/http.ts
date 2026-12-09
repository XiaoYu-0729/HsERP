/**
 * Axios 封装：统一响应信封 + 双令牌自动续期。
 *
 * 关键点（也是这类模板最容易写错的地方）：
 *
 * 1. 后端「HTTP 200 + body.code」的约定下，401 要单独拦，不能只看 HTTP 状态；
 * 2. 刷新必须「单飞」：一屏 6 个请求同时 401 时只发一次 refresh，其余请求排队等结果，
 *    否则会触发 refresh_token 并发轮换，把用户踢下线；
 * 3. 刷新失败的兜底只做一次（_retried 标记），避免死循环。
 */
import axios, { type AxiosInstance, type InternalAxiosRequestConfig } from 'axios'
import { ElMessage } from 'element-plus'

import { getAccessToken, setAccessToken } from '@/utils/token'
import type { ApiResult, LoginResult } from '@/types'

const BASE_URL = import.meta.env.VITE_API_BASE || '/api'

/** 不做拦截的裸实例：刷新令牌、登出这类请求必须自己处理 401 */
export const rawHttp: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  timeout: 20000,
  withCredentials: true,
})

/** 业务实例：自动带 access_token、自动解包、自动续期 */
const http: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  timeout: 20000,
  withCredentials: true,
})

let refreshPromise: Promise<string | null> | null = null
/**
 * 正在主动退出登录。
 *
 * 退出时会有「已经发出去、还没回来」的请求，它们拿不到新令牌会返回 401；
 * 这时**既不能续期、也不能提示「登录已过期」**，否则用户会同时看到
 * 「已退出登录」和「登录已过期」。登录成功后由登录页复位。
 */
let sessionEnding = false
let onUnauthorized: (() => void) | null = null
let onForcePassword: (() => void) | null = null

/** 标记「正在主动退出」：期间到达的 401 一律静默，不再提示过期 */
export function setSessionEnding(ending: boolean): void {
  sessionEnding = ending
}

/** 由 main.ts 注入「彻底失效后该怎么办」（清状态 + 跳登录） */
export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler
}

/** 由 main.ts 注入「首次登录未改密」时的跳转（后端统一 403 must_change_password） */
export function setForcePasswordHandler(handler: () => void): void {
  onForcePassword = handler
}

/** 用 Cookie 里的 refresh_token 换新的 access_token；失败返回 null */
export async function refreshAccessToken(): Promise<string | null> {
  try {
    const { data } = await rawHttp.post<ApiResult<LoginResult>>('/auth/refresh/')
    if (data.code === 200 && data.data?.accessToken) {
      setAccessToken(data.data.accessToken)
      return data.data.accessToken
    }
    return null
  } catch {
    return null
  }
}

/** 单飞包装：并发调用共享同一个 Promise */
export function ensureRefreshed(): Promise<string | null> {
  if (!refreshPromise) {
    refreshPromise = refreshAccessToken().finally(() => {
      refreshPromise = null
    })
  }
  return refreshPromise
}

http.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const token = getAccessToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  // 「当前页面路径」：后端据此把「增 / 删 / 改」细到具体菜单项。
  // 直接读 location（history 模式下由 router 同步更新），避免 import router 形成循环依赖。
  const pagePath = `${window.location.pathname}${window.location.search}`
  if (pagePath) {
    config.headers['X-Page-Path'] = pagePath
  }
  return config
})

http.interceptors.response.use(
  // 返回类型放宽：拦截器可能返回「信封」而不是原始 AxiosResponse
  // （401 重试、402 透传都会走不同分支），axios 的类型定义在这里过窄。
  async (response): Promise<any> => {
    const body = response.data as ApiResult
    const config = response.config as InternalAxiosRequestConfig & { _retried?: boolean }

    if (!body || typeof body.code !== 'number') {
      return body
    }

    if (body.code === 200) {
      return body
    }

    // 401：令牌过期/缺失 → 尝试续期一次
    if (body.code === 401) {
      if (sessionEnding) {
        // 主动退出：请求悬挂，不再走续期 / 过期提示 / 页面 catch 的 toast
        return new Promise(() => {})
      }
      if (config._retried) {
        onUnauthorized?.()
        return Promise.reject(new Error(body.msg || '登录已过期'))
      }
      const token = await ensureRefreshed()
      if (!token) {
        onUnauthorized?.()
        return Promise.reject(new Error('登录已过期，请重新登录'))
      }
      config._retried = true
      config.headers.Authorization = `Bearer ${token}`
      return http.request(config)
    }

    // 402：余额不足。不弹通用错误——业务层（AI 助手）要弹「去充值」引导，
    // 这里只把 code + data 透传出去，让调用方自己决定怎么提示。
    if (body.code === 402) {
      const error = new Error(body.msg || '余额不足') as Error & { code?: number; data?: unknown }
      error.code = body.code
      error.data = body.data
      return Promise.reject(error)
    }

    // 首次登录未改密：后端所有业务接口统一 403 + data.reason
    if (body.code === 403 && (body.data as { reason?: string } | undefined)?.reason === 'must_change_password') {
      onForcePassword?.()
      return Promise.reject(new Error(body.msg || '请先修改初始密码'))
    }

    // 这里统一弹一次；页面 catch 里不要重复弹（见 isErrorNotified）
    ElMessage.error(body.msg || '请求失败')
    const businessError = new Error(body.msg || '请求失败') as Error & { __erpNotified?: boolean }
    businessError.__erpNotified = true
    return Promise.reject(businessError)
  },
  (error) => {
    const status = error?.response?.status
    const message =
      status === 404
        ? '接口不存在，请确认后端已启动'
        : error?.code === 'ECONNABORTED'
          ? '请求超时，请稍后重试'
          : status >= 500
            ? '服务器开小差了，请稍后重试'
            : '网络异常，请检查后端服务是否已启动'
    ElMessage.error(message)
    ;(error as { __erpNotified?: boolean }).__erpNotified = true
    return Promise.reject(error)
  },
)

/**
 * 该错误是否已经由响应拦截器弹过提示（业务错误 / 网络错误都会标记）。
 * 页面的 catch 里先判断它，避免同一条错误弹两次 toast。
 */
export function isErrorNotified(error: unknown): boolean {
  return Boolean((error as { __erpNotified?: boolean } | null | undefined)?.__erpNotified)
}

export default http
