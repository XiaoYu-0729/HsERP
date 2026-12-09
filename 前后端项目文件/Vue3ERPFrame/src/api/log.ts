/** 系统日志接口（登录日志 / 操作日志）。 */
import http from './http'
import type {
  ApiResult,
  LoginLogExtras,
  LoginLogItem,
  OperationLogExtras,
  OperationLogItem,
} from '@/types'

/**
 * 登录日志查询条件：关键字 / 时间范围 / 状态 / 权限 + 分页。
 *
 * 按人查直接用 `keyword`（后端同时模糊匹配账号、昵称、登录 IP）；
 * 原先的下拉式「用户」筛选（`userId`）已随控件一并移除，不再提交该参数。
 *
 * 注意**没有企业参数**：数据边界由后端按「当前账号所在企业」强制过滤（超管也不例外），
 * 前端传什么都无法跨企业取数。
 */
export interface LoginLogQuery {
  /** 账号或昵称关键字（后端同时匹配登录 IP） */
  keyword?: string
  /** 开始日期：`YYYY-MM-DD`（也接受 `YYYY-MM-DD HH:mm:ss`） */
  startTime?: string
  /** 结束日期：传纯日期时后端按当天 23:59:59 处理 */
  endTime?: string
  /** online / logged_out / expired */
  status?: string
  /** 权限类型：superuser（超级管理员）/ admin（管理员）/ user（普通用户） */
  role?: string
  page?: number
  pageSize?: number
}

export interface LoginLogPage extends LoginLogExtras {
  list: LoginLogItem[]
  total: number
  page: number
  pageSize: number
  /** 本次结果所属企业（后端回显，前端副标题据此提示） */
  enterpriseId?: string
}

/** 登录日志列表：仅管理员及以上可调用（普通用户 403）。 */
export async function fetchLoginLogs(query: LoginLogQuery): Promise<ApiResult<LoginLogPage>> {
  return (await http.get('/system/logs/login/', { params: query })) as unknown as ApiResult<LoginLogPage>
}

/**
 * 操作日志查询条件：时间范围 / 用户 / 模块 / 操作类型 / 结果 + 分页 + 时间排序。
 *
 * 同样**没有企业参数**：数据边界由后端按「当前账号所在企业」强制过滤，
 * 超管也无豁免（见 `apps/system/operation_logs.py` 的 `build_queryset`）。
 */
export interface OperationLogQuery {
  /** 用户关键字：同时匹配操作人账号、昵称与操作对象 */
  keyword?: string
  /** 模块（菜单名，来自后端 modules 下拉） */
  module?: string
  /** 操作类型：add / delete / edit / query / audit / unaudit / export / switch */
  action?: string
  /** 操作结果：success / fail */
  result?: string
  /** 开始时间：`YYYY-MM-DD`（也接受 `YYYY-MM-DD HH:mm:ss`） */
  startTime?: string
  endTime?: string
  /** 时间排序方向：`desc`（默认，最新在前）/ `asc` */
  order?: 'asc' | 'desc'
  page?: number
  pageSize?: number
}

export interface OperationLogPage extends OperationLogExtras {
  list: OperationLogItem[]
  total: number
  page: number
  pageSize: number
  /** 本次结果所属企业（后端回显，前端副标题据此提示） */
  enterpriseId?: string
}

/**
 * 操作日志列表：仅管理员及以上可调用（普通用户 403）。
 *
 * `quiet=true` 时带 `X-Quiet: 1`：后端记「查看操作日志」这条审计，但不把
 * 自动轮询/内部补拉也算成一次查看（否则页面自己的 15 秒轮询会刷满日志表）。
 */
export async function fetchOperationLogs(
  query: OperationLogQuery,
  options: { quiet?: boolean } = {},
): Promise<ApiResult<OperationLogPage>> {
  return (await http.get('/system/logs/operation/', {
    params: query,
    headers: options.quiet ? { 'X-Quiet': '1' } : undefined,
  })) as unknown as ApiResult<OperationLogPage>
}
