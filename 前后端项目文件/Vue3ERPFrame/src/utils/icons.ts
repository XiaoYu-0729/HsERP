/** Element Plus 图标工具：全部图标在 main.ts 里全局注册，这里负责校验与展示。 */
import * as ElementPlusIconsVue from '@element-plus/icons-vue'

export const iconNames = Object.keys(ElementPlusIconsVue)

const iconSet = new Set(iconNames)

/** 菜单里填了不存在的图标名时回落到 Menu，避免渲染报错 */
export function normalizeIcon(name?: string): string {
  return name && iconSet.has(name) ? name : 'Menu'
}

export function isValidIcon(name?: string): boolean {
  return !!name && iconSet.has(name)
}
