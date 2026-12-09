/**
 * 账号（username）格式校验：前后端同一套规则的**前端副本**。
 *
 * 规则（与后端 `apps/accounts/services.py::validate_username` 一一对应）：
 *
 * 1. 长度 4-20 位；
 * 2. 字符集：字母、数字、下划线（_）、点（.）、连字符（-）；
 *    **不要求包含字母** —— 纯数字（工号）、下划线为主的符号账号都合法；
 * 3. 首尾不能是点或连字符（`.abc` / `abc-` 这类容易误读）。
 *
 * 唯一性（忽略大小写）只能由后端判断，前端不做预判，提交后按接口返回提示。
 *
 * ⚠️ 改这里的规则时，务必同步改后端，否则会出现「前端放行、后端 400」或反之。
 */
export const USERNAME_MIN = 4
export const USERNAME_MAX = 20

/** 允许的字符集（整体匹配用） */
const CHARSET_RE = /^[A-Za-z0-9_.-]+$/
/** 首尾是点或连字符 */
const EDGE_RE = /^[.-]|[.-]$/

/** 输入框 placeholder / 规则说明统一用这句，避免多处文案不一致 */
export const USERNAME_RULE_TEXT = '4-20 位，字母/数字/下划线/点/连字符（字母非必填）'

/** 返回错误文案；合法返回空串（方便直接喂给 el-form 的 validator） */
export function validateUsername(value: string): string {
  const text = (value || '').trim()
  if (!text) return '请输入账号'
  if (text.length < USERNAME_MIN || text.length > USERNAME_MAX) {
    return `账号长度需为 ${USERNAME_MIN}-${USERNAME_MAX} 位`
  }
  if (!CHARSET_RE.test(text)) return '账号仅支持字母、数字、下划线（_）、点（.）、连字符（-）'
  if (EDGE_RE.test(text)) return '账号不能以点（.）或连字符（-）开头或结尾'
  return ''
}
