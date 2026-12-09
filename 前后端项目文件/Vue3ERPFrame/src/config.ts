/**
 * 应用级常量。
 *
 * 系统名称统一从这里取，避免散落在各组件里改漏。
 * 值来自 `.env` 的 `VITE_APP_TITLE`（index.html 的 <title> 也用同一个变量）。
 */
export const APP_NAME = import.meta.env.VITE_APP_TITLE || 'HsERP'

/** 浏览器标题：`首页 · HsERP` */
export function formatDocTitle(pageTitle?: string): string {
  return pageTitle ? `${pageTitle} · ${APP_NAME}` : APP_NAME
}
