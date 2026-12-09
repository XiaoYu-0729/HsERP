/** 菜单 / 顶栏组接口。 */
import http from './http'
import type { ApiResult, Bootstrap, MenuNode, Topbar, TopbarItem } from '@/types'

export interface MenuForm {
  id?: string
  name: string
  icon?: string
  path?: string
  component?: string
  parentId?: string
  sort?: number
  topbarEnabled?: boolean
  topbarId?: string
  external?: boolean
  visible?: boolean
  enabled?: boolean
  description?: string
}

export async function fetchBootstrap(): Promise<ApiResult<Bootstrap>> {
  return (await http.get('/menus/bootstrap/')) as unknown as ApiResult<Bootstrap>
}

export async function fetchMenuTree(): Promise<
  ApiResult<{ tree: MenuNode[]; mini: any[]; total: number; systemCount: number; customCount: number }>
> {
  return (await http.get('/menus/tree/')) as unknown as ApiResult<any>
}

export async function createMenu(payload: MenuForm): Promise<ApiResult<MenuNode>> {
  return (await http.post('/menus/items/', payload)) as unknown as ApiResult<MenuNode>
}

export async function updateMenu(id: string, payload: MenuForm): Promise<ApiResult<MenuNode>> {
  return (await http.put(`/menus/items/${id}/`, payload)) as unknown as ApiResult<MenuNode>
}

export async function deleteMenu(id: string): Promise<ApiResult<{ deleted: number }>> {
  return (await http.delete(`/menus/items/${id}/`)) as unknown as ApiResult<any>
}

export async function fetchTopbars(): Promise<ApiResult<{ list: Topbar[] }>> {
  return (await http.get('/menus/topbars/')) as unknown as ApiResult<{ list: Topbar[] }>
}

export interface TopbarForm {
  name: string
  code: string
  description?: string
  /** 关联的侧边栏菜单项（多选；传空数组表示解绑全部） */
  menuIds?: string[]
  /** 导航项（嵌套结构，最多三级）；不传表示不改动 */
  items?: TopbarItem[]
}

export async function createTopbar(payload: TopbarForm): Promise<ApiResult<Topbar>> {
  return (await http.post('/menus/topbars/', payload)) as unknown as ApiResult<Topbar>
}

export async function updateTopbar(id: string, payload: Partial<TopbarForm>): Promise<ApiResult<Topbar>> {
  return (await http.put(`/menus/topbars/${id}/`, payload)) as unknown as ApiResult<Topbar>
}

export async function deleteTopbar(id: string): Promise<ApiResult> {
  return (await http.delete(`/menus/topbars/${id}/`)) as unknown as ApiResult
}

export async function saveTopbarItems(topbarId: string, items: any[]): Promise<ApiResult<Topbar>> {
  return (await http.put(`/menus/topbars/${topbarId}/items/`, { items })) as unknown as ApiResult<Topbar>
}
