/**
 * highlight.js 语言注册（只注册后端会映射到的那批，别把整包语言都拉进来）。
 *
 * 为什么在 `lib/core` 上注册：`@highlightjs/vue-plugin` 内部 import 的也是
 * `highlight.js/lib/core`，同一个模块实例，注册一次两边都生效。
 *
 * 注意：`.json / .xml / .sql / .csv / .txt` 不走这里——它们由 file-preview-lib 渲染，
 * 这里只管「其余代码文件」。
 */
import hljs from 'highlight.js/lib/core'

import bash from 'highlight.js/lib/languages/bash'
import c from 'highlight.js/lib/languages/c'
import cpp from 'highlight.js/lib/languages/cpp'
import csharp from 'highlight.js/lib/languages/csharp'
import css from 'highlight.js/lib/languages/css'
import dos from 'highlight.js/lib/languages/dos'
import go from 'highlight.js/lib/languages/go'
import ini from 'highlight.js/lib/languages/ini'
import java from 'highlight.js/lib/languages/java'
import javascript from 'highlight.js/lib/languages/javascript'
import kotlin from 'highlight.js/lib/languages/kotlin'
import less from 'highlight.js/lib/languages/less'
import markdown from 'highlight.js/lib/languages/markdown'
import php from 'highlight.js/lib/languages/php'
import plaintext from 'highlight.js/lib/languages/plaintext'
import powershell from 'highlight.js/lib/languages/powershell'
import python from 'highlight.js/lib/languages/python'
import ruby from 'highlight.js/lib/languages/ruby'
import rust from 'highlight.js/lib/languages/rust'
import scss from 'highlight.js/lib/languages/scss'
import swift from 'highlight.js/lib/languages/swift'
import typescript from 'highlight.js/lib/languages/typescript'
import xml from 'highlight.js/lib/languages/xml'
import yaml from 'highlight.js/lib/languages/yaml'

const languages: Record<string, any> = {
  bash,
  c,
  cpp,
  csharp,
  css,
  dos,
  go,
  ini,
  java,
  javascript,
  kotlin,
  less,
  markdown,
  php,
  plaintext,
  powershell,
  python,
  ruby,
  rust,
  scss,
  swift,
  typescript,
  xml,
  yaml,
}

Object.entries(languages).forEach(([name, definition]) => {
  hljs.registerLanguage(name, definition)
})

export { hljs }
export default hljs
