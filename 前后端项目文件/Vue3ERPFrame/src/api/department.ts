/** 部门管理接口：数据源是 DBA 定义的 dbo.department 表。 */
import http from './http'
import type { ApiResult, Department } from '@/types'

export interface DepartmentListResult {
  list: Department[]
  total: number
  /** 状态下拉：1=正常，d=禁用（后端 STATE_CHOICES） */
  states: { value: string; label: string }[]
  /** 审核状态下拉：pending=待审核，passed=审核通过（后端唯一来源） */
  auditStatuses?: { value: string; label: string }[]
}

/** 可写字段：id 由后端取号生成，不在提交范围里 */
export type DepartmentForm = Omit<Department, 'id' | 'stateLabel'>

export async function fetchDepartments(params: {
  keyword?: string
  state?: string
  auditStatus?: string
} = {}): Promise<ApiResult<DepartmentListResult>> {
  const query: Record<string, string> = {}
  if (params.keyword) query.keyword = params.keyword
  if (params.state) query.state = params.state
  if (params.auditStatus) query.auditStatus = params.auditStatus
  return (await http.get('/departments/', { params: query })) as unknown as ApiResult<DepartmentListResult>
}

export async function createDepartment(payload: Partial<DepartmentForm>): Promise<ApiResult<Department>> {
  return (await http.post('/departments/', payload)) as unknown as ApiResult<Department>
}

export async function updateDepartment(
  id: number,
  payload: Partial<DepartmentForm>,
): Promise<ApiResult<Department>> {
  return (await http.put(`/departments/${id}/`, payload)) as unknown as ApiResult<Department>
}

export async function deleteDepartment(id: number): Promise<ApiResult> {
  return (await http.delete(`/departments/${id}/`)) as unknown as ApiResult
}

/**
 * 审核部门：审核人取当前登录用户（后端换数字内码落 FCheck），
 * 审核时间取服务器当前时间（FCheckDate）。已审核的会返回 400。
 */
export async function auditDepartment(id: number): Promise<ApiResult<Department>> {
  return (await http.post(`/departments/${id}/audit/`)) as unknown as ApiResult<Department>
}

/** 反审核：清空审核人 / 审核时间，回到待审核（需要「反审核」权限位） */
export async function unauditDepartment(id: number): Promise<ApiResult<Department>> {
  return (await http.post(`/departments/${id}/unaudit/`)) as unknown as ApiResult<Department>
}

export interface BatchAuditResult {
  updated: number
  skipped: number
  missing: number
  total: number
}

/** 批量审核：只处理未审核的记录（已审核的由后端计入 skipped） */
export async function batchAuditDepartments(ids: number[]): Promise<ApiResult<BatchAuditResult>> {
  return (await http.post('/departments/batch-audit/', { ids })) as unknown as ApiResult<BatchAuditResult>
}

/** 批量反审核：只处理已审核的记录 */
export async function batchUnauditDepartments(ids: number[]): Promise<ApiResult<BatchAuditResult>> {
  return (await http.post('/departments/batch-unaudit/', { ids })) as unknown as ApiResult<BatchAuditResult>
}
