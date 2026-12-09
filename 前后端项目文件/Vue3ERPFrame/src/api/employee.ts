/** 员工管理接口：数据源是 DBA 定义的 dbo.employee 表。 */
import http from './http'
import type { ApiResult, Employee, EmployeeLookupItem } from '@/types'

export interface EmployeeListResult {
  list: Employee[]
  total: number
  page: number
  pageSize: number
  /** 审核状态下拉：pending=待审核，passed=审核通过（后端唯一来源） */
  auditStatuses?: { value: string; label: string }[]
}

export interface EmployeeOption {
  value: string
  label: string
}

export interface DepartmentOption {
  id: number
  number: string
  name: string
}

export interface EmployeeOptionsResult {
  departments: DepartmentOption[]
  states: EmployeeOption[]
  types: EmployeeOption[]
}

/** 可写字段：id 由后端取号生成，biller/billDate/checker/checkDate 属于建档信息 */
export type EmployeeForm = Omit<
  Employee,
  'id' | 'stateLabel' | 'typeLabel' | 'depaName' | 'biller' | 'billDate' | 'checker' | 'checkDate'
>

export async function fetchEmployees(
  params: {
    keyword?: string
    state?: string
    depaId?: number | ''
    auditStatus?: string
    page?: number
    pageSize?: number
  } = {},
): Promise<ApiResult<EmployeeListResult>> {
  const query: Record<string, string> = {}
  if (params.keyword) query.keyword = params.keyword
  if (params.state) query.state = params.state
  if (params.depaId) query.depaId = String(params.depaId)
  if (params.auditStatus) query.auditStatus = params.auditStatus
  if (params.page) query.page = String(params.page)
  if (params.pageSize) query.pageSize = String(params.pageSize)
  return (await http.get('/employees/', { params: query })) as unknown as ApiResult<EmployeeListResult>
}

export async function fetchEmployeeOptions(): Promise<ApiResult<EmployeeOptionsResult>> {
  return (await http.get('/employees/options/')) as unknown as ApiResult<EmployeeOptionsResult>
}

export async function createEmployee(payload: Partial<EmployeeForm>): Promise<ApiResult<Employee>> {
  return (await http.post('/employees/', payload)) as unknown as ApiResult<Employee>
}

export async function updateEmployee(
  id: number,
  payload: Partial<EmployeeForm>,
): Promise<ApiResult<Employee>> {
  return (await http.put(`/employees/${id}/`, payload)) as unknown as ApiResult<Employee>
}

/**
 * 员工检索（用户管理 →「员工绑定」实时搜索）。
 * 只返回内码 / 员工号 / 姓名 / 部门，并标注该员工是否已被其他账号占用。
 */
export async function lookupEmployees(
  keyword = '',
  limit = 20,
): Promise<ApiResult<{ list: EmployeeLookupItem[]; keyword: string; limit: number; hasMore: boolean }>> {
  const params: Record<string, string> = { limit: String(limit) }
  if (keyword) params.keyword = keyword
  return (await http.get('/employees/lookup/', { params })) as unknown as ApiResult<{
    list: EmployeeLookupItem[]
    keyword: string
    limit: number
    hasMore: boolean
  }>
}

export async function deleteEmployee(id: number): Promise<ApiResult> {
  return (await http.delete(`/employees/${id}/`)) as unknown as ApiResult
}

/**
 * 审核员工：审核人取当前登录用户（后端换数字内码落 FCheck），
 * 审核时间取服务器当前时间（FCheckDate）。已审核的会返回 400。
 */
export async function auditEmployee(id: number): Promise<ApiResult<Employee>> {
  return (await http.post(`/employees/${id}/audit/`)) as unknown as ApiResult<Employee>
}

/** 反审核：清空审核人 / 审核时间，回到待审核（需要「反审核」权限位） */
export async function unauditEmployee(id: number): Promise<ApiResult<Employee>> {
  return (await http.post(`/employees/${id}/unaudit/`)) as unknown as ApiResult<Employee>
}

export interface BatchAuditResult {
  updated: number
  skipped: number
  missing: number
  total: number
}

/** 批量审核：只处理未审核的记录（已审核的由后端计入 skipped） */
export async function batchAuditEmployees(ids: number[]): Promise<ApiResult<BatchAuditResult>> {
  return (await http.post('/employees/batch-audit/', { ids })) as unknown as ApiResult<BatchAuditResult>
}

/** 批量反审核：只处理已审核的记录 */
export async function batchUnauditEmployees(ids: number[]): Promise<ApiResult<BatchAuditResult>> {
  return (await http.post('/employees/batch-unaudit/', { ids })) as unknown as ApiResult<BatchAuditResult>
}
