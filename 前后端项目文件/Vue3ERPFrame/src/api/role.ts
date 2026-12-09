/** 角色管理接口（权限项与角色共用同一数据源，用 kind 区分）。 */
import http from './http'
import type {
  ApiResult,
  Role,
  RoleAction,
  RoleActionScopeItem,
  RoleMenuOption,
  RoleTopbarScopeItem,
} from '@/types'

export interface RoleListResult {
  list: Role[]
  total: number
  /** 内置权限项（超级管理员/管理员/普通用户），只读，供页面顶部展示 */
  permissions: Role[]
  /** 「可见菜单项」候选：可跳转的叶子菜单（系统 + 本企业自定义） */
  menuOptions: RoleMenuOption[]
}

export interface RoleForm {
  name: string
  /** 选填；不填由后端生成 role_xxxxxxxx */
  code?: string
  description?: string
  /** 可见范围：all=不限制 / custom=按所选菜单过滤（只对普通用户生效） */
  menuScope?: 'all' | 'custom'
  /** 可见菜单项（menuScope='custom' 时生效；空数组 = 一条都不给看） */
  menuIds?: string[]
  /** 顶栏项可见范围：[{topbarId, path}]（只列已选模块的顶栏组） */
  topbarItems?: RoleTopbarScopeItem[]
  /** 操作权限位（增 / 删 / 改）：必填且至少一项，后端不传默认三项全给 */
  actions?: RoleAction[]
  /** 按菜单项细分的操作权限：[{scopeType, scopeKey, actions}] */
  actionScopes?: RoleActionScopeItem[]
}

/**
 * 角色列表（角色管理页 + 各表单的「角色」下拉共用同一个接口）。
 *
 * `quiet=true` 时带 `X-Quiet: 1`，后端**不写操作日志** —— 用于「打开抽屉时顺手加载
 * 下拉选项」这类动作：它不是人在查询角色，只是给表单准备候选项。若不静默，用户管理页
 * 里就会多出一条「模块=用户管理 / 查询 / 操作对象=—（角色列表）」的噪声记录。
 * 注意：`X-Quiet` 只对 GET 生效，角色管理页自己的列表查询不要传 quiet（那是真实查看）。
 */
export async function fetchRoles(
  kind?: 'role' | 'permission',
  options: { quiet?: boolean } = {},
): Promise<ApiResult<RoleListResult>> {
  return (await http.get('/roles/', {
    params: kind ? { kind } : {},
    headers: options.quiet ? { 'X-Quiet': '1' } : undefined,
  })) as unknown as ApiResult<RoleListResult>
}

export async function createRole(payload: RoleForm): Promise<ApiResult<Role>> {
  return (await http.post('/roles/', payload)) as unknown as ApiResult<Role>
}

export async function updateRole(id: string, payload: Partial<RoleForm>): Promise<ApiResult<Role>> {
  return (await http.put(`/roles/${id}/`, payload)) as unknown as ApiResult<Role>
}

export async function deleteRole(id: string): Promise<ApiResult> {
  return (await http.delete(`/roles/${id}/`)) as unknown as ApiResult
}
