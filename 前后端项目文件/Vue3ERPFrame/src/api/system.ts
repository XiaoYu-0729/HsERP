/** 系统接口。 */
import http from './http'
import type { ApiResult, MenuUsageItem } from '@/types'

/** 「常用菜单」接口的返回体 */
export interface MenuUsageResult {
  /** 统计窗口（天）：由后端回显，前端据此展示「近 N 天」 */
  days: number
  /** 按使用次数降序的页面路径 */
  items: MenuUsageItem[]
}

/**
 * 当前用户的菜单使用频率（首页「常用菜单」的排序依据）。
 *
 * 数据来自后端对操作日志的聚合（`GET /api/system/menu-usage/`）：同一页面
 * 次数越多排得越前，次数相同时最近用过的靠前。只返回路径与次数，
 * 标题 / 图标 / 权限由前端按自己的菜单树解析。
 */
export async function fetchMenuUsage(days = 90): Promise<ApiResult<MenuUsageResult>> {
  return (await http.get('/system/menu-usage/', {
    params: { days },
  })) as unknown as ApiResult<MenuUsageResult>
}
