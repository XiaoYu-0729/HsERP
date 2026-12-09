/** 企业（机构）接口。 */
import http from './http'
import type { ApiResult, Enterprise, UserInfo } from '@/types'

export interface EnterpriseListResult {
  list: Enterprise[]
  /** 当前登录用户所属的企业，下拉框默认选中它 */
  currentId: string
  currentCode: string
  currentName: string
  /** 超级管理员：可新建/删除/切换企业，页面为企业列表 */
  canCreate: boolean
  /** 管理员及以上：可编辑企业资料 */
  canEdit: boolean
}

/**
 * 新建/编辑企业的提交体。
 * `createdAt` 只在**新建**时可传（建档时间允许手工指定）；编辑接口会忽略它。
 */
export type EnterpriseForm = Omit<Enterprise, 'id' | 'createdAt' | 'updatedAt'> & {
  createdAt?: string
}

/**
 * 企业列表。
 *
 * `quiet=true` 时带上 `X-Quiet: 1`，后端**不写操作日志** —— 用于「程序自己的补拉」
 * （切换企业后刷新当前页缓存），避免那条 GET 被记成新企业名下的一次「企业信息查看」。
 * 人主动打开页面 / 点查询属于普通请求，照常留痕。
 */
export async function fetchEnterprises(
  keyword = '',
  options: { quiet?: boolean } = {},
): Promise<ApiResult<EnterpriseListResult>> {
  return (await http.get('/enterprises/', {
    params: keyword ? { keyword } : {},
    headers: options.quiet ? { 'X-Quiet': '1' } : undefined,
  })) as unknown as ApiResult<EnterpriseListResult>
}

export async function createEnterprise(payload: EnterpriseForm): Promise<ApiResult<Enterprise>> {
  return (await http.post('/enterprises/', payload)) as unknown as ApiResult<Enterprise>
}

export async function updateEnterprise(
  id: string,
  payload: Partial<EnterpriseForm>,
): Promise<ApiResult<Enterprise>> {
  return (await http.put(`/enterprises/${id}/`, payload)) as unknown as ApiResult<Enterprise>
}

export async function deleteEnterprise(id: string): Promise<ApiResult> {
  return (await http.delete(`/enterprises/${id}/`)) as unknown as ApiResult
}

/** 把当前登录用户切换到选中的企业 */
export async function bindEnterprise(
  enterpriseId: string,
): Promise<ApiResult<{ enterprise: Enterprise; user: UserInfo }>> {
  return (await http.put('/enterprises/bind/', { enterpriseId })) as unknown as ApiResult<{
    enterprise: Enterprise
    user: UserInfo
  }>
}
