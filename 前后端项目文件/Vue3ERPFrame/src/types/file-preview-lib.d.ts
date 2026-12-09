/**
 * `file-preview-lib` 没有自带类型声明（package.json 里没有 types 字段），
 * 这里按实际暴露的 API 补一份最小声明，避免 `any` 满天飞。
 *
 * 依据：dist/file-preview-lib.es.min.js 的导出
 *   FilePreviewCore / CodePreview / PdfPreview / WordPreview / ExcelPreview /
 *   createFilePreview / default（Vue3 组件）
 */
declare module 'file-preview-lib' {
  import type { DefineComponent } from 'vue'

  /** 模块渲染函数的入参（库内部约定） */
  export interface PreviewModuleContext {
    core: FilePreviewCore
    file: File | Blob
    container: HTMLElement
    config: Record<string, any>
  }

  export interface FilePreviewOptions {
    theme?: 'light' | 'dark'
    maxFileSize?: number
    pdf?: Record<string, any>
    docx?: Record<string, any>
    xlsx?: Record<string, any>
    code?: { lineNumbers?: boolean; highlight?: boolean }
    image?: Record<string, any>
    onSuccess?: () => void
    onError?: (error: Error) => void
    onUnsupported?: (type: string) => void
  }

  export class FilePreviewCore {
    constructor(container: HTMLElement | string, options?: FilePreviewOptions)
    container: HTMLElement
    config: FilePreviewOptions
    /** 注册某个（或某些）扩展名的渲染模块，返回 this 便于链式调用 */
    registerModule(fileTypes: string | string[], render: (ctx: PreviewModuleContext) => Promise<void> | void): this
    /** 渲染一个文件；内部已捕获异常并走 onError */
    preview(file: File | Blob): Promise<void>
  }

  export const CodePreview: (ctx: PreviewModuleContext) => Promise<void>
  export const PdfPreview: (ctx: PreviewModuleContext) => Promise<void>
  export const WordPreview: (ctx: PreviewModuleContext) => Promise<void>
  export const ExcelPreview: (ctx: PreviewModuleContext) => Promise<void>
  export function createFilePreview(container: HTMLElement | string, options?: FilePreviewOptions): FilePreviewCore

  const FilePreview: DefineComponent<any, any, any>
  export default FilePreview
}
