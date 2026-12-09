/** 用户管理接口。 */
import http from './http'
import type { ApiResult, UserInfo } from '@/types'

export interface UserQuery {
  keyword?: string
  role?: string
  page?: number
  pageSize?: number
}

/**
 * 建号入参。
 *
 * **不含 `enterpriseId`**：企业归属由后端取操作人当前所在企业
 * （管理员=自己的企业；超管=当前切换到的企业），前端无从指定；
 * 想在其他企业下建号，先切换企业再来创建。
 */
export interface CreateUserPayload {
  /** 账号：绑定员工时由后端按员工号覆盖，前端传值不生效 */
  username: string
  nickname: string
  /** 权限：admin（管理员）/ user（普通用户） */
  role: string
  /** 角色：角色管理里自定义的角色 id，可为空 */
  roleId?: string
  phone?: string
  email?: string
  /**
   * 员工绑定（dbo.employee 内码）。
   * 传了由后端把账号强制改成员工号（创建后不可再改），昵称以员工姓名为初始值；
   * 不传 = 不绑定。**界面不再传密码**：由服务端生成 8 位随机密码并在响应里回显一次。
   */
  employeeId?: number | null
}

/** 创建结果：多带一个只在本次响应出现的初始密码 */
export interface CreatedUser extends UserInfo {
  initialPassword?: string
}

/**
 * 新建用户（原「注册」）。
 * 只有管理员及以上能调用：后端 POST /api/auth/users/ 要求 can_manage，
 * 普通用户调用会拿到 403。
 */
export async function createUser(payload: CreateUserPayload): Promise<ApiResult<CreatedUser>> {
  return (await http.post('/auth/users/', payload)) as unknown as ApiResult<CreatedUser>
}

export async function fetchUsers(query: UserQuery): Promise<
  ApiResult<{
    list: UserInfo[]
    total: number
    page: number
    pageSize: number
    /** 权限项（历史键名 roles，语义是「权限」） */
    roles: { value: string; label: string }[]
    permissions?: { value: string; label: string }[]
    /** 状态下拉：正常 / 禁用 */
    workStatuses?: { value: string; label: string }[]
  }>
> {
  return (await http.get('/auth/users/', { params: query })) as unknown as ApiResult<any>
}

export interface UpdateUserPayload {
  /** 权限（仅超级管理员可改） */
  permission?: string
  /** 角色（角色管理里的自定义角色 id，空串表示清空） */
  roleId?: string
  /** 状态：active=正常 / disabled=禁用 */
  workStatus?: string
  /** 昵称：始终可改（绑定员工时只是初始取员工姓名） */
  nickname?: string
  /** 员工绑定：传新内码 = 换绑，传 null / 0 = 解绑；不传表示不变 */
  employeeId?: number | null
}

/**
 * 编辑用户：昵称 / 权限 / 角色 / 员工绑定（状态走列表的禁用 / 启用按钮）。
 * 手机、邮箱、所属企业只做展示，后端即使收到也不会改。
 */
export async function updateUser(id: string, payload: UpdateUserPayload): Promise<ApiResult<UserInfo>> {
  return (await http.put(`/auth/users/${id}/`, payload)) as unknown as ApiResult<UserInfo>
}

export async function updateUserRole(id: string, role: string): Promise<ApiResult<UserInfo>> {
  return (await http.put(`/auth/users/${id}/role/`, { role })) as unknown as ApiResult<UserInfo>
}

/** 调整「角色」（角色管理里自定义的岗位）；传空串表示清空 */
export async function updateUserCustomRole(id: string, roleId: string): Promise<ApiResult<UserInfo>> {
  return (await http.put(`/auth/users/${id}/custom-role/`, { roleId })) as unknown as ApiResult<UserInfo>
}

export async function updateUserStatus(id: string, isActive: boolean): Promise<ApiResult<UserInfo>> {
  return (await http.put(`/auth/users/${id}/status/`, { isActive })) as unknown as ApiResult<UserInfo>
}

/**
 * 重置密码：**不传新密码**，由服务端生成 8 位随机口令。
 * 返回的明文只在本次响应里出现一次，前端用强制确认的弹窗展示。
 */
/** 硬删除用户：后端直接把 T_ACCOUNT_USER 里的记录删掉，不可恢复 */
export async function deleteUser(id: string): Promise<ApiResult> {
  return (await http.delete(`/auth/users/${id}/`)) as unknown as ApiResult
}

export async function resetUserPassword(
  id: string,
): Promise<ApiResult<{ password: string; username: string }>> {
  return (await http.put(`/auth/users/${id}/password/`)) as unknown as ApiResult<{
    password: string
    username: string
  }>
}
