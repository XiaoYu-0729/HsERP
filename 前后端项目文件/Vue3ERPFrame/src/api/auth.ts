/** 认证相关接口。登录/注册/验证码走裸实例，避免被 401 续期逻辑干扰。 */
import http, { rawHttp } from './http'
import type { ApiResult, LoginResult, UserInfo } from '@/types'

export interface CaptchaData {
  enabled: boolean
  captchaId: string
  image: string
  expiresIn: number
}

export interface LoginPayload {
  /** 企业编号（登录页选中企业后传 code；为空时后端仅在账号全库唯一时才允许登录） */
  enterprise: string
  username: string
  password: string
  captchaId: string
  captchaCode: string
  remember: boolean
}

export interface EnterpriseOption {
  code: string
  name: string
}

export async function fetchCaptcha(): Promise<ApiResult<CaptchaData>> {
  const { data } = await rawHttp.get<ApiResult<CaptchaData>>('/auth/captcha/')
  return data
}

/**
 * 登录页企业下拉的数据源（免登录，后端有频率限制）。
 * `keyword` 为空时返回按编号排序的前 N 家（用于下拉初始化），非空时模糊匹配。
 */
export async function searchEnterprises(
  keyword: string,
  limit?: number,
): Promise<ApiResult<{ list: EnterpriseOption[]; keyword: string; limit: number }>> {
  const { data } = await rawHttp.get<ApiResult<{ list: EnterpriseOption[]; keyword: string; limit: number }>>(
    '/auth/enterprises/',
    { params: limit ? { keyword, limit } : { keyword } },
  )
  return data
}

export async function login(payload: LoginPayload): Promise<ApiResult<LoginResult>> {
  const { data } = await rawHttp.post<ApiResult<LoginResult>>('/auth/login/', payload)
  return data
}

export async function logout(): Promise<ApiResult> {
  const { data } = await rawHttp.post<ApiResult>('/auth/logout/')
  return data
}

export async function changePassword(payload: {
  oldPassword: string
  newPassword: string
  confirmPassword: string
}): Promise<ApiResult> {
  // 改密需要 Bearer 令牌（后端按登录用户校验原密码），必须走带拦截器的 http 实例；
  // rawHttp 不带 Authorization，会被当成未登录（历史遗留：个人中心改密同样受影响）。
  // 注意 http 的响应拦截器已经把信封解包成 body，这里直接返回 body，不能再取 .data。
  return (await http.put('/auth/password/', payload)) as unknown as ApiResult
}

/**
 * 首次登录设置新密码：**不传原密码**，仅凭当前会话 + `mustChangePassword` 标记。
 * 后端会拒绝「非首次登录」的账号（400），那种情况要走 changePassword。
 */
export async function changeInitialPassword(payload: {
  newPassword: string
  confirmPassword: string
}): Promise<ApiResult> {
  return (await http.put('/auth/password/initial/', payload)) as unknown as ApiResult
}

export type { UserInfo }
