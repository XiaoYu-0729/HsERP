/**
 * 用户管理里几处共用的文案 / 选项。
 *
 * 权限备注只在「管理员」一项上保留一句业务说明（其余项留白，下拉更干净）；
 * 状态是列表与抽屉摘要的唯一来源，避免两处各写一套 label / 颜色。
 *
 * 第 73 轮起状态收敛为两档：正常 / 禁用。
 * 禁用 = is_active=False：不能登录，已登录的会话在下一次请求就会被踢出。
 */
export const PERMISSION_DESC: Record<string, string> = {
  admin: '企业管理员，对企业信息进行维护',
}

export interface WorkStatusOption {
  value: string
  label: string
  /** el-tag 的 type */
  type: 'success' | 'warning' | 'danger' | 'info'
  /** 补充说明（列表/抽屉里的提示文案） */
  desc: string
}

export const WORK_STATUS_OPTIONS: WorkStatusOption[] = [
  { value: 'active', label: '正常', type: 'success', desc: '可正常登录并使用系统功能' },
  { value: 'disabled', label: '禁用', type: 'info', desc: '禁止登录，已登录的会话也会立即失效' },
]

/** 兜底取状态选项：老接口没返回 workStatus 时按 isActive 推（false → 禁用） */
export function workStatusOption(value?: string, isActive?: boolean): WorkStatusOption {
  const key = value || (isActive === false ? 'disabled' : 'active')
  return WORK_STATUS_OPTIONS.find((item) => item.value === key) || WORK_STATUS_OPTIONS[0]
}
