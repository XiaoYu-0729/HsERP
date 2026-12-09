/**
 * 文件管理接口（视图标识 `file-manage` 的菜单 / 顶栏项）。
 *
 * **作用域 = 页面路径**：同一个文件管理组件被多个入口共用（个人文件 `/files/personal`、
 * 行政 `/files/hr`、以及管理员自建的任何路径如 `/test`），每个**页面路径**在服务端
 * 对应一个独立的磁盘管理根目录，互不可见。判定看视图标识 `file-manage`，
 * 与路径写法无关 —— 所以入参传的是 `page`（纯路径，**不带 `?` 查询串**）。
 */
import http from './http'
import type { ApiResult } from '@/types'

/** 文件管理页路径（本页作用域的身份，如 `/files/personal`） */
export type FileScope = string

/** 个人文件页的规范路径（后端 `scopes.PERSONAL_PAGE` 同口径） */
export const DEFAULT_FILE_SCOPE: FileScope = '/files/personal'

/**
 * 文件管理页的视图标识（后端 `scopes.FILE_MANAGE_COMPONENT` 同口径）。
 *
 * 前端需要它来判断「当前路由是不是文件管理页」：静态 `/files/*` 之外，
 * 自定义路径（如 `/test`）也是文件页，只是走兜底路由渲染同一个组件。
 */
export const FILE_MANAGE_COMPONENT = 'file-manage'

/**
 * 把页面路径规范成作用域路径（与后端 `scopes.normalize_page` 同一口径）：
 *
 * **只做校验与规范化，不做任何兼容映射**：
 * - 空值 / 不以 `/` 开头的旧 scope 令牌（`personal` / `admin` / `hr`）→ 直接抛错；
 * - **`?` 及其后参数一律丢弃**：参数是页面接口扩展用的，不参与作用域身份，
 *   所以 `/files/personal?tab=1` 的作用域就是 `/files/personal`；
 * - 去掉末尾多余的斜杠（`/a/` → `/a`，根 `/` 除外）；
 * - 只有 `/files/personal` 等于 `DEFAULT_FILE_SCOPE`。
 */
export function normalizePagePath(raw?: string | null): FileScope {
  let page = (raw || '').trim()
  if (!page) throw new Error('页面路径不能为空')
  // 参数不参与身份判定：先截掉 `?` 之后的部分
  page = page.split('?')[0].trim()
  if (!page) throw new Error('页面路径不能为空')
  if (!page.startsWith('/')) throw new Error('页面路径必须以 / 开头')
  if (page.length > 1) page = page.replace(/\/+$/, '') || '/'
  return page
}

/**
 * 取路径部分：**统一截掉 `?` 及其后参数**（前端判定唯一入口）。
 *
 * 跳转、路由匹配、菜单定位都只看 `?` 前的路径；参数原样留在菜单路径里，
 * 供页面内部调接口时使用。同时去掉末尾多余斜杠，避免「带不带尾斜杠」造成匹配异常。
 */
export function pathOnly(raw?: string | null): string {
  let page = (raw || '').trim()
  if (!page) return ''
  page = page.split('?')[0].trim()
  if (page.length > 1) page = page.replace(/\/+$/, '') || '/'
  return page
}

/**
 * 判断某个页面路径是否就是「个人文件页」——**严格比较，不给任何别名**。
 *
 * 只有 `/files/personal` 返回 `true`；`/files`、`/files/hr`、空值等**一律不算**
 * （与后端 `scopes.PERSONAL_PAGE` 同口径）。
 */
export function isPersonalFilePage(path: string): boolean {
  return path === DEFAULT_FILE_SCOPE
}

/**
 * **当前路由是不是文件管理页**（决定 FileManageView 是否处于激活状态）。
 *
 * 组件被 keep-alive 缓存后不会卸载，实例上的 `watch(route.path)` 对所有导航都会触发；
 * 只有确认「当前路由渲染的就是文件页」时才允许用当前路由去请求作用域 ——
 * 否则拿 `/menu/sidebar` 这类路径去问后端，会得到「未注册为文件管理页」的红色警告。
 *
 * 判定顺序：
 * 1. 静态路由 `/files`（系统菜单落地页，`name='files'`）→ 是；
 * 2. 兜底路由命中菜单树、且该节点的视图标识是 `file-manage` → 是（自定义路径）；
 * 3. 其余（系统页 / AI / 首页）→ 否。
 */
export function isFileManageRoute(
  route: { name?: string | symbol | null },
  viewOf?: (fullPath: string) => string,
  fullPath = '',
): boolean {
  if (route.name === 'files') return true
  if (!viewOf || !fullPath) return false
  return viewOf(fullPath) === FILE_MANAGE_COMPONENT
}

/** 作用域信息：页面标题 + 根目录展示路径（相对存储根） */
export interface FileScopeInfo {
  /** 页面路径（作用域身份） */
  key: FileScope
  title: string
  /** personal | enterprise */
  kind: string
  /** `EnterpriseFolder/ent-…/8f14…/u-9b2c…`（不含盘符） */
  rootPath: string
  rootName: string
}

/** 取当前作用域信息（页面头部标题、根目录路径都来自这里） */
export async function fetchFileScope(scope: FileScope = DEFAULT_FILE_SCOPE): Promise<ApiResult<FileScopeInfo>> {
  return (await http.get('/files/scope/', { params: { page: scope } })) as unknown as ApiResult<FileScopeInfo>
}

/** 目录里的一项：只含展示所需信息，**没有任何服务器路径** */
export interface FileEntry {
  name: string
  kind: 'dir' | 'file'
  /** 文件字节数；文件夹恒为 0 */
  size: number
  /** `YYYY-MM-DD HH:mm:ss` */
  modifiedAt: string
  /** 相对当前作用域根目录的路径（`a/b`），用于进入子目录 */
  path: string
}

export interface FileListResult {
  /** 当前目录的相对路径，根目录为空串 */
  path: string
  /** 上一级路径，根目录为空串 */
  parent: string
  entries: FileEntry[]
  dirCount: number
  fileCount: number
}

/** 列出目录（path 为空 = 当前作用域的根目录） */
export async function fetchFileList(
  path = '',
  scope: FileScope = DEFAULT_FILE_SCOPE,
): Promise<ApiResult<FileListResult>> {
  return (await http.get('/files/list/', { params: { path, page: scope } })) as unknown as ApiResult<FileListResult>
}

/** 上传（可多选）。后端会对同名文件自动加 `(1)` 后缀 */
export async function uploadFiles(
  path: string,
  files: File[],
  scope: FileScope = DEFAULT_FILE_SCOPE,
): Promise<ApiResult<{ saved: { name: string; renamed: boolean; original: string; size: number }[]; count: number }>> {
  const form = new FormData()
  form.append('path', path)
  form.append('page', scope)
  files.forEach((file) => form.append('files', file))
  // 不要手动写 Content-Type：multipart 必须由浏览器带上 boundary。
  // 手动指定 'multipart/form-data'（无 boundary）时后端解析不出字段，
  // 会退回 400「请选择要上传的文件」，甚至直接返回原生 400 页面。
  return (await http.post('/files/upload/', form)) as unknown as ApiResult<{
    saved: { name: string; renamed: boolean; original: string; size: number }[]
    count: number
  }>
}

/** 新建文件夹（同名会返回 409） */
export async function createFolder(
  path: string,
  name: string,
  scope: FileScope = DEFAULT_FILE_SCOPE,
): Promise<ApiResult<{ name: string; path: string }>> {
  return (await http.post('/files/mkdir/', { path, name, page: scope })) as unknown as ApiResult<{ name: string; path: string }>
}

/**
 * 删除文件 / 文件夹。
 *
 * 文件夹是**连同内部内容一起删**（前端必须自己二次确认），
 * 根目录永远删不了（后端 `delete_entry` 会拒绝空路径）。
 */
export async function deleteEntry(
  path: string,
  scope: FileScope = DEFAULT_FILE_SCOPE,
): Promise<ApiResult<{ name: string; path: string; kind: 'dir' | 'file' }>> {
  return (await http.post('/files/delete/', { path, page: scope })) as unknown as ApiResult<{
    name: string
    path: string
    kind: 'dir' | 'file'
  }>
}

/**
 * 取文件本体用于**下载**（附件形式）。
 *
 * 返回 Blob，调用方自己造一个 `<a download>` 触发保存。
 * 为什么不用 `window.open(url)` 直接下：接口靠 `Authorization` 头鉴权，
 * 浏览器导航带不上这个头，必然 401。
 *
 * 后端失败时回的是 JSON 而不是文件流，这里按 Content-Type 区分并抛出原因。
 */
export async function downloadFile(path: string, scope: FileScope = DEFAULT_FILE_SCOPE): Promise<Blob> {
  const payload = (await http.get('/files/download/', {
    params: { path, page: scope },
    responseType: 'blob',
  })) as unknown as Blob

  const type = payload?.type || ''
  if (type.includes('json')) {
    const text = await payload.text()
    let message = '下载失败'
    try {
      const body = JSON.parse(text)
      message = body?.msg || message
    } catch {
      /* 解析不了就用默认文案 */
    }
    throw new Error(message)
  }
  if (!payload || payload.size === 0) {
    throw new Error('文件内容为空，无法下载')
  }
  return payload
}

/** 只读预览结果：前端按 `kind` 选渲染器 */
export interface FilePreview {
  name: string
  path: string
  size: number
  modifiedAt: string
  readonly: true
  /**
   * 渲染器分派（优先级由后端保证，前端只按 kind 走）：
   * - office：Word（vue3-office-preview，`.doc` 需先取转换后的 docx）
   * - excel：Excel（vue3-office-preview）
   * - rich：JSON / XML / SQL / CSV / TXT（file-preview-lib）
   * - code：其余代码文件（@highlightjs/vue-plugin）
   * - pdf：浏览器原生阅读器
   * - image：图片（浏览器原生 <img>）
   * - binary / tooLarge：只给说明
   */
  kind: 'office' | 'excel' | 'rich' | 'code' | 'pdf' | 'image' | 'binary' | 'tooLarge'
  /** image 专用：服务端给出的 MIME（png/jpeg/gif/webp/svg…） */
  mime?: string
  /** Word 专用：目前固定 word（留着是为了以后加别的 office 渲染器） */
  renderer?: string
  /** rich / code 的语法标识（file-preview-lib 的扩展名，或 highlight.js 语言 id） */
  language?: string
  /** rich / code 的文本内容（服务端已按 UTF-8 / GB18030 解码好） */
  content?: string
  encoding?: string
  /** 原扩展名：doc / docx / xlsx / xls … */
  sourceKind?: string
  /** true = 服务端刚从 .doc 转出的临时 docx（走 /files/docx/，不是 /files/raw/） */
  converted?: boolean
  /** 转换引擎的名字（LibreOffice / 内置转换 / 原样复用） */
  engine?: string
  message?: string
  /** 给用户的下一步建议（例如「请下载后查看」） */
  hint?: string
}

/** 目录树的一行（扁平，带 depth 层级） */
export interface FileTreeNode {
  name: string
  kind: 'dir' | 'file'
  depth: number
  size: number
  path: string
}

export interface FileTreeResult {
  path: string
  nodes: FileTreeNode[]
  truncated: boolean
  limit: number
}

/** 只读预览单个文件（不修改任何内容） */
export async function fetchFilePreview(
  path: string,
  scope: FileScope = DEFAULT_FILE_SCOPE,
): Promise<ApiResult<FilePreview>> {
  return (await http.get('/files/preview/', { params: { path, page: scope } })) as unknown as ApiResult<FilePreview>
}

/** 文件夹内部的层级内容（右侧面板 / 窄屏弹框用） */
export async function fetchFileTree(
  path: string,
  scope: FileScope = DEFAULT_FILE_SCOPE,
): Promise<ApiResult<FileTreeResult>> {
  return (await http.get('/files/tree/', { params: { path, page: scope } })) as unknown as ApiResult<FileTreeResult>
}

/**
 * 取文件本体（PDF 等交给浏览器内置阅读器渲染）。
 * 返回 Blob，调用方自己 `URL.createObjectURL`，用完记得 `revokeObjectURL`。
 */
export async function renameFileEntry(
  path: string,
  name: string,
  scope: FileScope = DEFAULT_FILE_SCOPE,
): Promise<ApiResult<{ name: string; path: string; kind: string }>> {
  return (await http.post('/files/rename/', { path, name, page: scope })) as unknown as ApiResult<{
    name: string
    path: string
    kind: string
  }>
}

/** 移动文件 / 文件夹到本作用域内另一个目录（target 为相对根目录的路径，空串=根） */
export async function moveFileEntry(
  path: string,
  target: string,
  scope: FileScope = DEFAULT_FILE_SCOPE,
): Promise<ApiResult<{ name: string; path: string; kind: string; target: string }>> {
  return (await http.post('/files/move/', { path, target, page: scope })) as unknown as ApiResult<{
    name: string
    path: string
    kind: string
    target: string
  }>
}

export async function fetchFileRaw(path: string, scope: FileScope = DEFAULT_FILE_SCOPE): Promise<Blob> {
  return (await http.get('/files/raw/', {
    params: { path, page: scope },
    responseType: 'blob',
  })) as unknown as Blob
}

/**
 * 取 `.doc` 转换后的临时 `.docx`（前端拿到 blob 再交给 `VueOfficeDocx`）。
 *
 * 后端失败时返回的是 JSON（统一 `code` 约定）而不是 docx 流，所以这里先看
 * Content-Type：不是 docx 就把 body 读出来当错误消息抛出去，页面直接展示原因。
 */
export async function fetchFileDocx(path: string, scope: FileScope = DEFAULT_FILE_SCOPE): Promise<Blob> {
  const payload = (await http.get('/files/docx/', {
    params: { path, page: scope },
    responseType: 'blob',
  })) as unknown as Blob

  const type = payload?.type || ''
  if (type.includes('json')) {
    const text = await payload.text()
    let message = '文档转换失败'
    let hint = ''
    try {
      const body = JSON.parse(text)
      message = body?.msg || message
      hint = body?.data?.hint || ''
    } catch {
      /* 解析不了就用默认文案 */
    }
    const error = new Error(message) as Error & { hint?: string }
    error.hint = hint
    throw error
  }
  if (!payload || payload.size === 0) {
    throw new Error('转换结果为空，请稍后重试')
  }
  return payload
}
