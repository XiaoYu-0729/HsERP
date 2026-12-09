/**
 * 管理页「增 / 删 / 改」按钮的可用性判定（前端唯一入口）。
 *
 * 规则与后端 `apps/accounts/permissions.py` 完全一致，避免「界面能点、接口 403」：
 *
 * * **管理员 / 超级管理员**（`canManage === true`）：默认拥有全部权限，不看操作权限位；
 * * **固定可见页（首页 / 个人中心）**：任何账号都拥有全部权限——
 *   这两个页面不参与「配置操作权限」，配置里即使有记录也不生效；
 * * **普通用户**：先看「按菜单项细分的权限」（`user.permissionMap[当前页面路径]`），
 *   没有命中再回落到 `rolePermissions`（= 角色全局默认，后端下发 `role.action_list`）；
 *   没绑角色或数组为空 → 一个都不能做（fail-closed）。
 *
 * 权限位只影响「能不能写」，不影响「能不能看」——能不能看到页面仍由菜单可见性决定。
 */
import type { RoleAction, UserInfo } from '@/types'

/**
 * 不参与操作权限配置的页面：首页 / 个人中心。
 *
 * 与后端 `apps/menus/role_menu.py` 的 `ACTION_EXEMPT_PATHS` 同一口径：
 * 这两个页面上任何账号都拥有全部动作，既不能配、也不校验。
 */
export const ACTION_EXEMPT_PATHS = ['/dashboard', '/profile']

/** 该页面是否不参与操作权限配置（去尾斜杠后比较，容忍 /profile/ 这类写法） */
export function isActionExemptPath(path?: string | null): boolean {
  const key = String(path || '').split('?')[0].split('#')[0].replace(/\/+$/, '').toLowerCase()
  return !!key && ACTION_EXEMPT_PATHS.includes(key)
}

export interface ActionFlags {
  /** 增：所有「新增」按钮 */
  add: boolean
  /** 删：操作列「删除」按钮 */
  delete: boolean
  /** 改：操作列「编辑」按钮 */
  edit: boolean
  /** 审核：部门 / 员工的「审核」与「批量审核」 */
  audit: boolean
  /** 反审核：部门 / 员工的「反审核」与「批量反审核」 */
  unaudit: boolean
}

const ALL_ACTIONS: RoleAction[] = ['add', 'delete', 'edit', 'audit', 'unaudit']

/** 中文动作名，用于禁用提示（句子用「新增 / 删除 / 编辑」更通顺） */
export const ACTION_LABELS: Record<RoleAction, string> = {
  add: '新增',
  delete: '删除',
  edit: '编辑',
  audit: '审核',
  unaudit: '反审核',
}

/** 短标签：角色表单与列表统一用「增 / 删 / 改」这三个字，和字段名对齐 */
export const ACTION_SHORT_LABELS: Record<RoleAction, string> = {
  add: '增',
  delete: '删',
  edit: '改',
  audit: '审',
  unaudit: '反审',
}

/** 单个权限位的短标签（列表列展示用） */
export function actionShortLabel(action: RoleAction): string {
  return ACTION_SHORT_LABELS[action] || action
}

const NONE: ActionFlags = { add: false, delete: false, edit: false, audit: false, unaudit: false }
const ALL: ActionFlags = { add: true, delete: true, edit: true, audit: true, unaudit: true }

/** 当前页面地址（path + query；只用于查覆盖表，不做响应式依赖） */
function currentPagePath(): string {
  if (typeof window === 'undefined') return ''
  return `${window.location.pathname}${window.location.search}`
}

/**
 * 解析当前账号的动作权限。
 *
 * @param user 登录用户（`useUserStore().user`），可为空（未登录 → 全禁）
 * @param path 页面地址，默认取当前地址（含查询串）；页面级权限按它查 `permissionMap`
 *
 * 查找顺序：**完整路径（含查询串）→ 去查询串的路径**。
 * 前者用于「同一页面按作用域分别授权」（文件管理：`/files?scope=admin` 与 `?scope=hr`
 * 是两条独立配置），后者兼容只按页面路径存的历史数据。
 */
export function resolveActions(user?: UserInfo | null, path?: string): ActionFlags {
  if (!user) return { ...NONE }
  // 管理员与超管不受操作权限位限制
  if (user.canManage) return { ...ALL }
  const rawPath = (path ?? currentPagePath()).split('#')[0].replace(/\/+$/, '')
  const pagePath = rawPath.split('?')[0]
  // 首页 / 个人中心不参与权限配置：任何账号都放行（与后端 action_list_for 一致）
  if (isActionExemptPath(pagePath)) return { ...ALL }
  const map = user.permissionMap || {}
  // 「按菜单项细分」优先；没有配置过这个页面就回落到角色全局权限位（与后端同一顺序）
  const scoped = (rawPath && map[rawPath]) ?? (pagePath && map[pagePath]) ?? undefined
  const granted = new Set<RoleAction>(scoped ?? user.rolePermissions ?? [])
  return {
    add: granted.has('add'),
    delete: granted.has('delete'),
    edit: granted.has('edit'),
    audit: granted.has('audit'),
    unaudit: granted.has('unaudit'),
  }
}

/** 禁用时的提示文案：说清楚「缺哪项权限」，而不是只灰着不解释 */
export function denyTip(action: RoleAction, flags: ActionFlags): string {
  if (flags[action]) return ''
  return `当前角色没有「${ACTION_LABELS[action]}」权限，请联系管理员在「角色管理」中开启`
}

/** 操作权限的中文标签（列表/详情展示用，如「增、删」） */
export function actionLabelsOf(actions?: RoleAction[] | null): string {
  const list = (actions || []).filter((item) => ALL_ACTIONS.includes(item))
  return list.length ? list.map((item) => ACTION_SHORT_LABELS[item]).join('、') : '无'
}
