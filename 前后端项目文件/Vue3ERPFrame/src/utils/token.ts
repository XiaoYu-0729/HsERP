/**
 * access_token 存放策略：
 *
 * - 放 sessionStorage 而不是 localStorage：关掉标签页即失效，降低 XSS 后的暴露窗口；
 * - 新开标签页没有令牌时，路由守卫会自动用 HttpOnly Cookie 里的 refresh_token 换一次；
 * - refresh_token 只存在 Cookie 里，JS 永远读不到，前端也从不持久化它。
 */
const TOKEN_KEY = 'erp_access_token'

let memo = sessionStorage.getItem(TOKEN_KEY) || ''

export function getAccessToken(): string {
  return memo
}

export function setAccessToken(token: string): void {
  memo = token || ''
  if (memo) {
    sessionStorage.setItem(TOKEN_KEY, memo)
  } else {
    sessionStorage.removeItem(TOKEN_KEY)
  }
}

export function clearAccessToken(): void {
  setAccessToken('')
}
