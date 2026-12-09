/**
 * 时间格式化小工具。
 *
 * 后端所有「创建时间 / 创建日期」都按 `YYYY-MM-DD HH:mm:ss` 输出（本地时区，
 * 见各 `to_payload()` 里的 `timezone.localtime()`），前端展示与回填统一用这个格式，
 * 避免出现 `2026/11/04 下午11:30` 这类浏览器默认格式、回传后端被拒的问题。
 */

const pad = (value: number): string => String(value).padStart(2, '0')

/** 当前系统时间，格式 `YYYY-MM-DD HH:mm:ss`（与后端 created_at 一致） */
export function nowText(date: Date = new Date()): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

/**
 * 纯日期，格式 `YYYY-MM-DD`。
 *
 * 与 `el-date-picker` 的 `value-format="YYYY-MM-DD"` 完全一致，
 * 用于「默认查询窗口」这类需要和日期选择器同格式回填的场景（后端对纯日期按整天解释）。
 */
export function dateText(date: Date = new Date()): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}
