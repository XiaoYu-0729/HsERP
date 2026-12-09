import http from './http'
import type { ApiResult } from '@/types'

/**
 * 报表设计（报表中心）接口。
 *
 * 只有入口一个：拿 iframe 要打开的**站内地址**（带一次性短票）。
 * 报表本身的接口由积木报表自己提供，走 `/jimureport/**` 反向代理，
 * 浏览器直接请求即可（Django 会补上身份头），所以这里不需要包一层。
 */
export interface ReportEntry {
  /** iframe 要打开的地址，形如 /jimureport/erp-entry?ticket=... */
  url: string
  /** 业务后端（Spring Boot :8080）是否存活 */
  available: boolean
  /** 短票有效期（秒） */
  ticketTtl: number
  /** 报表通行证有效期（秒） */
  sessionTtl: number
  /** 对应的菜单路径（排查用） */
  menuPath: string
}

export function fetchReportEntry() {
  return http.get<ApiResult<ReportEntry>>('/report/entry/')
}
