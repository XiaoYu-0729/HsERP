# 文件管理（多作用域 / 企业独立目录）

侧边栏**一级菜单「文件管理」**（`/files?scope=personal`，视图标识 `file-manage`，与「基础资料」同级；
原挂在「基础资料」下，已上提），页面顶部有顶栏入口：**个人文件**（系统内置），
企业可自行追加任意文件管理页。

**作用域 = 页面路径**：判定一个页面是不是文件管理页看菜单 / 顶栏项的视图标识
（`component` / `view_component`）是否为 `file-manage`，与路径写法无关 ——
`/files?scope=hr` 与自定义路径 `/test` 平级，各占一个独立的磁盘管理根目录
（`T_FILE_SCOPE.path` 记录这条路径）。

资源管理器式的单行列表浏览，**只展示名称与相对路径**：页面允许用小字显示「根目录」
（相对存储根的路径），但任何接口都不返回盘符或绝对路径。

## 1. 存储结构

```
D:/HsERP_FIle/                                  ← FILE_STORAGE_ROOT（启动时自动创建）
└── EnterpriseFolder/                            ← 各企业目录的父级（同样自动创建）
    └── ent-2610e42c3c75ef88cf27f41f62ec826f/    ← 企业根目录（企业 ID + 企业名 的密文）
        ├── .enterprise                          ← {"code": "ERP-DEMO", "name": "示例科技有限公司"}
        ├── a11548747db140f49ef55f656d1cd539/    ← 个人文件（UUID，企业级容器）
        │   ├── u-25ae227d6dc27b788d7d6468e76797e1/   ← 用户目录（用户 id + 用户名 的密文）
        │   └── u-0f3a…/
        ├── 40fbdab6c67e4cefb687e272d7c02eda/    ← 行政文件（UUID）
        └── 9df3b71e82894e6eb173c0e8044371c4/    ← 人事文件（UUID）
```

启动自检在 `apps/filestore/apps.py::ready()`，两级目录缺失即补；失败只记日志、不阻断启动。

**为什么企业目录里还要套一层 UUID**：企业根目录按「ID + 企业名」命名，便于排查但暴露了企业信息；
业务域再用一次性随机 UUID 做根，即使拿到完整文件路径也反推不出业务含义。
UUID **只生成一次**并记录在 `T_FILE_SCOPE`（`apps/filestore/models.py`），不会每次访问都换目录。

## 2. 企业目录名为什么是密文

`ent-` + `HMAC-SHA256(salt, "<企业编号>|<企业名>")[:32]`

| 目标 | 实现 |
|---|---|
| 不暴露企业信息 | 目录名看不出是哪家企业，服务器上看到目录也读不懂 |
| 字符集安全 | 只有 `[0-9a-f-]`，不会出现路径分隔符、中文编码、空格 |
| 稳定 | 同一企业每次算出来完全一样，不占数据库字段 |
| 换 salt 的影响 | `FILE_STORAGE_SALT`（留空用 `SECRET_KEY` 派生）一旦更换 = 全部企业换目录名 |

### 企业改名怎么办

只用 `code|name` 算哈希的话，企业一改名目录名就变，文件看起来"消失了"。
所以每个企业目录里写一份 `.enterprise` 元数据，解析时**先按 code 找目录**：

1. 遍历 `EnterpriseFolder/ent-*`，读 `.enterprise`，`code` 命中 → 直接用这个目录（目录名不随改名变化）；
2. 找不到 → 用当前 `code|name` 生成新目录并写入元数据。

两个目标同时成立：目录名是"ID+企业名"的密文，改名后也仍然指向原目录（脚本已验证）。

## 2.1 作用域（scope）：一个路由页 → 一个管理根目录

| 作用域 | 页面 | 磁盘位置 | 说明 |
|---|---|---|---|
| `personal` | 个人文件 | `ent-…/<uuid>/u-<用户密文>` | **唯一与用户绑定**，每人一个子目录：普通用户落在**自己所属企业**；**平台超管固定落在主机构**（`FHeader='1'`，缺省 `HsERP-001`），切企业不换目录 |
| `admin` | 行政文件 | `ent-…/<uuid>` | 企业级 |
| `hr` | 人事文件 | `ent-…/<uuid>` | 企业级 |
| 其它标识 | 管理员自绑的路由页 | `ent-…/<uuid>` | 见下条 |

**目录怎么来的**：`scopes.ensure_scope(企业, 标识)` 用 `get_or_create`（唯一约束
`UQ_FILE_SCOPE_KEY`）生成一次 UUID 目录名并落库；并发下重复插入失败会回读同一条，
保证所有请求指向同一个目录。

**谁会在什么时候被建**：

* 三个内置作用域：`seed_menus` 写入顶栏组 `files-nav`，进入页面时 `sync_route_scopes()`
  自动补齐（30 秒节流，不会每次请求都扫菜单表）；
* **任何绑定到 `/files` 的非节点菜单或顶栏项**（`Menu.path` / `TopBarItem.path`
  `component`/`view_component` 为 `file-manage`；兼容只填 `/files...` 路径的旧配置）
  都会被扫到，按**页面路径**登记、按菜单/顶栏标题命名，补一个管理根目录；
* 用户个人目录：**建号时同步创建**（`accounts.services.register` → `scopes.ensure_personal_dir`），
  失败只记日志不影响建号；历史账号与异常情况用 `python manage.py ensure_file_scopes` 补齐。

**路径口径**：所有接口的 `path` 都是「相对当前作用域根目录」的 `a/b`，`scope` 缺省为 `personal`。
跨作用域访问另一个作用域的文件路径一律 404，出不了自己的根。

**页面上显示什么**：页面标题取作用域记录的 `title`（个人文件 / 行政文件 / 人事文件，或自定义菜单名），
标题下面一行 11.5px 小字是 `根目录：EnterpriseFolder/ent-…/<uuid>/…`（相对存储根，不含盘符）。

## 2.2 个人文件按用户隔离（换账号不串数据）

「个人文件」是**唯一与登录用户绑定**的数据，其它作用域（行政 / 人事 / 自定义路由）只按企业维度。
隔离由三层共同保证：

| 层 | 机制 |
|---|---|
| 目录 | 个人根 = `ent-…/<uuid>/u-HMAC(用户id\|用户名)`，用户名不进路径，两人目录必不相同 |
| 接口 | 每次请求按 token 解析出的 `request.user` 现算目录；响应带 `Cache-Control: no-store` + `Vary: Authorization`，浏览器/代理不会把列表缓存给下一个账号 |
| 页面 | keep-alive 的 key 带「身份指纹」（`用户id@企业`），换账号/切企业即重建页面；文件页在身份变化时立刻清空列表/根目录/选中项并重载，每次 `onActivated` 也重新拉取 |

**为什么页面层也要管**：后端再正确，只要前端复用了上一个用户的内存状态（keep-alive 按 `route.path` 缓存），
屏幕上显示的就还是上一个人的文件 —— 这正是「切换账号后仍能看到超级管理员的个人文件」的直接原因。

**超管切换企业时**：个人文件**不重新拉取、不换目录**——

* 目录：普通用户锚定在**自己所属企业**（`T_FILE_PERSONAL`）；**超管固定锚定在主机构**
  （`scopes.personal_owner_enterprise`：`role='superuser'` → `main_enterprise_code()`），
  切到任何企业都回到同一个目录，**不会**在新企业下新建个人目录；企业级作用域则按当前企业重新解析；
* **只有主机构切换**（企业管理的 `isMain` 由 0 变 1）才会给超管换目录：
  `migrate_superadmin_personal_roots` 在新主机构下建目录、把文件搬过去、更新锚点、
  清掉空的旧用户目录（容器目录保留，仍被 `T_FILE_SCOPE` 引用）；
* 接口：切企业不触发任何 `/api/files/*` 请求（前端切企业只重算菜单/顶栏/企业列表）；
* 页面：keep-alive 的 key 只带**用户 id**，切企业不会重建「个人文件」页面；
  文件页只在「换账号」时整体清空，遇到「换企业」只在**企业级作用域**（行政/人事/自定义）重置。

对照表：

| 数据 | 换账号 | 切企业 |
|---|---|---|
| 个人文件 | 清空并重载（另一个人的目录） | **保持不变** |
| 行政 / 人事 / 自定义路由 | 清空并重载 | 换成新企业的目录 |
| 菜单 / 顶栏 / 标签 | 全部重建/清空 | 重新拉取（企业维度） |

排查顺序（三层逐层验证）：

1. **目录层**：`scopes.scope_root(user, "personal")` 对两个账号是否给出不同目录；
2. **接口层**：拿两个 token 各拉一次列表，后者必须为空（`check_file_scopes.py` 的「个人文件按用户隔离」段）；
3. **页面层**：换账号后页面必须**重新发请求**且列表为空（`verify-file-user-switch.cjs`）。

> 超级管理员的个人文件同样只对他自己可见：目录是 `u-<自己 id 的密文>`，
> 系统里没有「超管可以读别人个人文件」的旁路接口。

## 3. 接口

| 路径 | 方法 | 说明 |
|---|---|---|
| `/api/files/scope/?page=` | GET | 作用域信息：标题 / 类型 / 根目录（相对路径） |
| `/api/files/list/?path=&page=` | GET | 列目录（文件夹在前、名称排序） |
| `/api/files/upload/` | POST | multipart：`path` + `scope` + `files`（可多个） |
| `/api/files/mkdir/` | POST | JSON：`path` + `name` + `scope` |
| `/api/files/download/?path=&page=` | GET | 下载文件本体（`Content-Disposition: attachment`，文件名按 RFC 5987 编码） |
| `/api/files/delete/` | POST | JSON：`path` + `scope`；**文件夹连同内部内容一起删**，根目录永远拒绝 |

返回体只含 `name` / `kind` / `size` / `modifiedAt` / `path`（**相对当前作用域的根目录**），
不含盘符或绝对路径；只有 `scope` 接口会回一条相对存储根的展示路径（`EnterpriseFolder/ent-…/…`），
用于页面上的小字「根目录」。

## 3.1 界面：左右分栏 / 窄屏弹框

| 场景 | 行为 |
|---|---|
| 宽（容器 ≥ 880px） | 左栏**单行列表**（图标 + 名称 + 类型/大小 + 时间 + 操作）；右栏常驻预览：点文件夹显示内部层级树，点文件显示只读内容 |
| 窄（容器 < 880px） | 只保留左栏；点击文件夹/文件弹出只读弹框，内容可滚动、可关闭 |

* **交互**：单击预览、双击文件夹进入；进入目录后面包屑与 `?path=` 同步变化；
* **阈值依据**：用 `ResizeObserver` 观察容器实际宽度（侧边栏折叠会改变可用宽度，`window.innerWidth` 会误判）；
* **只读**：文本用 `<pre>`、Word/PDF 由前端自己渲染成纸页，不提供任何编辑入口，顶部固定「只读」标签。

## 3.1 目录布局与自动创建

存储根由 `FILE_STORAGE_ROOT` 指定（默认 `D:/HsERP_FIle`），所有目录都在它下面：

```
D:/HsERP_FIle/
└── EnterpriseFolder/                                  ← 所有企业目录的父级
    └── ent-<HMAC(salt, "企业编号|企业名")[:32]>/      ← 企业根（带 .enterprise 标记）
        ├── <uuid>/                                    ← 报表设计
        ├── <uuid>/                                    ← 个人文件（所有用户共用这个容器）
        │   └── u-<HMAC(salt, "用户id|用户名")[:32]>/  ← 某个用户的个人文件根
        ├── <uuid>/                                    ← 行政文件
        ├── <uuid>/                                    ← 人事文件
        └── <uuid>/                                    ← 自定义文件管理页（任意路径，如 /test）
```

| 目录 | 什么时候建 | 代码位置 |
|---|---|---|
| `D:/HsERP_FIle`、`EnterpriseFolder` | **服务启动**（`AppConfig.ready`，幂等） | `apps/filestore/apps.py` → `directories.ensure_storage()` |
| 企业根 `ent-<密文>/`（含 `.enterprise`） | **创建企业**；缺失时任何一次访问都会重建 | `apps/enterprises/services.py::_init_enterprise_dirs` |
| 报表设计 `<uuid>/` | **不预建**：进入报表设计页时按需创建/重建 | `apps/report/views.py::ensure_design_root` |
| 个人文件容器 `<uuid>/` | **创建企业**（只预建这一个）；缺失时打开个人文件页会重建 | 同上 + `scopes.scope_root/personal_root` |
| 业务文件页 `<uuid>/` | **不预建**：有 `file-manage` 菜单 / 顶栏项（`/files?scope=admin`、`/test` 等）时按需创建 | `scopes.ensure_scope` |
| 自定义文件菜单 `<uuid>/` | **保存菜单/顶栏项时**立即建；缺失时打开文件页会重建 | `apps/menus/services.py::_ensure_file_scopes` + `scopes.sync_route_scopes` |
| 用户个人目录 `u-<密文>/` | **创建账号**；缺失时打开个人文件页会重建 | `apps/accounts/services.py::_ensure_personal_folder` |

* 目录名**只生成一次**（`<uuid>` 落 `T_FILE_SCOPE`，`u-<密文>` 落 `T_FILE_PERSONAL`），之后一直复用；
  企业改名不会换目录（`enterprise_home` 先按 `.enterprise` 里的 `code` 找）；
* `.enterprise` 是身份标记，**不能删**：删了会被当成新企业目录重建，旧数据变孤儿；
* 建目录失败**只记日志**，绝不回滚建企业 / 建号 / 保存菜单这些主流程；
* 补齐历史数据：`python manage.py ensure_file_scopes`（幂等，`--dry-run` 只统计）。

## 3.2 行内操作：下载 / 删除

| 行类型 | 按钮 | 说明 |
|---|---|---|
| 文件 | 下载 + 删除 | 下载走 `/api/files/download/`，取回 Blob 后用 `<a download>` 触发保存；删除二次确认 |
| 文件夹 | 删除 | 删除会**连同其中的全部内容**一起删，确认框里明确写出；取消不会动任何东西 |

### 尺寸与对齐

| 场景 | 行高 | 按钮 | 间距 |
|---|---|---|---|
| 桌面（容器 ≥ 880px） | 34px | 贴合文字（约 30 × 26px） | flex 4px，**文字间视觉约 10px** |
| 窄屏 / 触屏（< 880px） | 44px | 约 34 × 34px | flex 6px，视觉约 14px |

* **间距要按「文字到文字」量**：按钮是 `link` 类型（没有可见边框），
  一旦给固定 `width`，文字在宽度里居中，两侧就多出**看不见的内边距** ——
  之前 `width: 52px` + `gap: 8px` 时 flex 间距只有 8px，看起来却隔了 36px。
  现在按钮 `width: auto` + `padding: 0 2px`，视觉间距 ≈ 2 + 4 + 2 = 8~10px；
* **Element Plus 的相邻按钮外边距要归零**：`.el-button + .el-button { margin-left: 12px }`
  会和容器 `gap` 叠加（旧版实测 14px，且与目录行不一致）；
* **靠右对齐**：`.row-actions` 用 `justify-content: flex-end`，所以「目录行只有一个删除」
  与「文件行有下载+删除」的删除按钮**右边缘完全重合**，不需要占位块；
* 触屏加 `touch-action: manipulation`，去掉点按延迟与双击缩放；
  窄屏按钮仍有 34 × 34px 热区（高于 24px 的最小可点尺寸）。

### 删除语义（以服务端为准）

* **先确认、后删除**：弹确认框（文件夹文案写明「及其中全部内容」），取消不发任何请求；
* **只有接口成功才提示「已删除」**：不做乐观更新，页面上的行数永远等于磁盘上的真实状态；
* **后端删完再验一次**：`services.delete_entry` 在 `unlink` / `rmtree` 之后检查目标是否真的不存在，
  仍存在就抛 `PermissionError`（Windows 上「文件被占用」时 `unlink` 可能不报错），
  接口返回失败而不是假装成功；
* **失败也要刷新**：典型是别人已经删掉了（404）——前端 `catch` 后同样重拉当前目录，
  避免留一行点不动的幽灵记录；具体原因（文件不存在 / 被占用 / 无权限）由后端 `msg` 原样提示；
* **不误伤预览**：删的正好是右栏正在看的那个文件时清空预览，删的是别的文件则保留；
* **不动选中态**：两个按钮都 `@click.stop`，点它不会把该行变成「正在预览」；
* **下载为什么不用 `window.open`**：接口靠 `Authorization` 头鉴权，浏览器导航带不上头会 401，
  所以前端拿 Blob 再本地触发保存（附件大小上限 `FILE_DOWNLOAD_MAX_MB`，默认 200MB）；
* **安全边界照旧**：只接受相对路径，`..` / 盘符 / 目录外路径后端一律 400，跨企业一律 404，
  根目录永远不可删。

新增两个接口支撑预览：

| 路径 | 说明 |
|---|---|
| `/api/files/preview/?path=` | 只读内容，按类型分派（见下表） |
| `/api/files/tree/?path=` | 文件夹内部层级（扁平 + `depth`，限 4 层 / 300 项，超出标 `truncated`） |

### 渲染规则（按优先级，顺序即优先级）

`preview` 接口只回 `kind` + 语言 + 文本内容，前端据此选渲染器。**判断必须按顺序来**，
否则 `.sql` / `.txt` 会被"代码文件"那条规则抢走。

| 顺序 | 类型 | `kind` | 渲染器 | 说明 |
|---|---|---|---|---|
| 1 | `.docx` `.docm` `.dotx` `.dotm` | `office` | `vue3-office-preview` | 浏览器直接解析 OOXML |
| 1 | `.doc` | `office` + `converted=true` | 同上 | 先由 `/api/files/docx/` 转成**临时 .docx** 再渲染 |
| 2 | `.json` `.xml` `.sql` `.csv` `.tsv` `.txt` | `rich` | `file-preview-lib` | 库自带的代码模块（行号 + 高亮） |
| 3 | 其余代码：js/ts/py/java/go/rs/php/css/html/vue/md/yaml/sh… | `code` | `@highlightjs/vue-plugin` | 语言 id 由服务端给出，前端只负责喂 `code` |
| 4 | `.pdf` | `pdf` | pdf.js（canvas） | 与 Word 一致的纸页样式 |
| 4 | `.xlsx` `.xlsm` `.xls` | `excel` | `vue3-office-preview` | `.xls` 走 `options.xls` |
| 5 | 其他 | `binary` / `tooLarge` | — | 给明确说明与「下载原文件」 |

* `.doc` 实为改名 docx（zip）：按 docx 直接渲染，**不转换**（`converted=false`）；
* 文本类一律在**服务端解码**（UTF-8(BOM) → UTF-8 → GB18030 → GBK）再给前端，
  否则 GBK 文件会被组件按 UTF-8 读成乱码；
* 文本预览上限 512KB（`MAX_TEXT_BYTES`），Office 30MB（`MAX_OFFICE_BYTES`）。

### 预览前的"便宜校验"

组件在浏览器里解析，坏了要等前端报错才知道。服务端只做**存在性**检查（不解析内容）：

| 后缀 | 检查 | 不通过时的说明 |
|---|---|---|
| `.docx` | zip 且含 `word/document.xml` | 「无法解析该 Word 文档（可能已损坏…）」 |
| `.doc` | `D0CF11E0` OLE 魔数；是 zip 则按 docx 处理 | 「不是标准的 .doc 文件（可能是 RTF / HTML 改扩展名）」 |
| `.xlsx` / `.xlsm` | zip 且含 `xl/workbook.xml` | 「无法解析该 Excel（可能已损坏、被加密…）」 |
| `.xls` | OLE 魔数；也接受改名的 xlsx | 「不是标准的 Excel 文件…」 |

> `.doc` 的**内容**校验留给转换环节（`docxconv` → 422），避免为了预览去全量解析 20MB 的 OLE 文件。

## 3.2 Word：`vue3-office-preview`（`.doc` 先转 docx）

| 格式 | 数据来源 | 渲染 |
|---|---|---|
| `.docx` / `.docm` / `.dotx` / `.dotm` | `/api/files/raw/` 取 blob | `VueOfficeDocx` |
| `.doc` | `/api/files/docx/` 取转换后的 blob | 同上（`converted=true`） |

前端统一 `fetch → Blob → 组件`：组件内部 `fetch` 不会带鉴权头，所以不能把 URL 直接给它。

### `.doc → .docx` 的引擎链（`docxconv.py`）

| 顺序 | 引擎 | 条件 | 说明 |
|---|---|---|---|
| 1 | `libreoffice` | `soffice` 能跑起来（`--version` 真调一次） | `--convert-to docx`，保留格式/图片/表格 |
| 2 | `builtin` | 始终可用（纯标准库） | `doc_legacy` 抽正文 → `docxwriter` 组装 OOXML，**只有文字** |
| — | `passthrough` | 源文件其实是 zip（改名 docx） | 原样复制，字节级一致 |

`FILE_DOCX_ENGINE=auto`（默认）/ `libreoffice` / `builtin` / `none`；
显式指定 `libreoffice` 但找不到 soffice 时回落内置并记 warning。

`docxwriter` 生成的最小包包含：`[Content_Types].xml`、`_rels/.rels`、`word/document.xml`、
`word/_rels/document.xml.rels`、`word/styles.xml`（docx-preview 缺 rels/styles 会直接报错）。

**分页**：docx 里没有"自动分页"（那是排版软件算的），不插分页符 docx-preview 会渲染成
一张两万多像素的长纸。`docxwriter` 按「每行约 45 字、每页约 38 行」估算，跨页时插入
`<w:br w:type="page"/>`，让 `.doc` 转出来仍是多页文档（21 页样本实测 22 页）。

### 临时 docx 的生命周期

```
源文件（只读）──复制──▶ work/<uuid>/source.doc ──引擎──▶ work/<uuid>/source.docx
                                                              │
                                                  原子 move   ▼
                                            <缓存目录>/<hash>.docx  ──TTL 到期/GC──▶ 删除
```

* **原文件绝不修改**：只 `copyfile` 到工作目录，转换只碰副本（测试比对 size / mtime_ns / sha256）；
* **缓存键** = `sha1(绝对路径 + 大小 + mtime_ns + 引擎 + CACHE_VERSION)[:32]`，源文件一改就失效；
* **缓存目录** = `<FILE_STORAGE_ROOT>/.docx-cache`，**不在企业目录里**；被配进 `EnterpriseFolder/**` 会被拒绝并回落；
* **并发**：同文件 `O_EXCL` 文件锁排队 + `FILE_DOCX_CONCURRENCY` 限流；锁陈旧（2× 超时）自动破；
* **清理**：TTL（`FILE_DOCX_CACHE_TTL`，默认 900s）到点重转；每进程最多 5 分钟扫一次；
  `manage.py file_docx_gc [--apply] [--ttl N]` 兜底；`work/<uuid>` 在 `finally` 里删；
* **失败**：坏文件 422、超大 413、关闭 501、排队 503、超时 504，都带 `data.hint`。

## 3.3 数据类文本：`file-preview-lib`

`FilePreviewCore` 建实例 → `registerModule(["json","xml","sql","txt"], CodePreview)` → `preview(file)`。
不用它的 Vue 组件，是因为上游 1.0.0 有三个坑：

| 坑 | 现象 | 我们的处理 |
|---|---|---|
| 模块表里**没有 txt** | `.txt` 被判「不支持」 | 自己注册 `json/xml/sql/csv/txt` |
| 组件的 watcher 在 setup 就跑 | 首次挂载不渲染 | 直接建 `FilePreviewCore`，挂载后再 `preview` |
| `formatCsv` 返回**二维数组**，下游按字符串 `split` | `.csv` 抛 `content.split is not a function` | `csvAsPlainText`：以 `.txt` 名义交给同一个 `CodePreview` |
| `dist/style.css` 只有一个 `background-color:red` | 无样式 | 不用它的样式文件，字体/间距自己写 |
| 容器内联 `box-shadow: 0 2px 12px rgba(0,0,0,.05)` + `border-radius:8px` | 内容下方出现一条横贯整宽的阴影线，像分割线 | `.rich-host` 用 `!important` 压掉 shadow/圆角/`min-height:500px`，滚动交给 `.preview-body` |

## 3.4 其余代码文件：`@highlightjs/vue-plugin`

* 语言在 `src/plugins/highlightjs.ts` 里往 `highlight.js/lib/core` 注册（插件内部用的是同一个实例）；
* 组件用 `hljsVuePlugin.component` 局部注册，模板里 `<component :is="HighlightCode" :code :language :autodetect="false" />`；
* 语言 id 由后端给（`CODE_LANGUAGES`），前端不做二次推断，避免两边规则漂移；
* 主题用 `highlight.js/styles/github.css`（浅色，和 Element Plus 一致）。

## 3.5 布局与状态

* `.page` 用 `height: calc(100% + 16px); margin-bottom: -16px` 抵消 `.app-content` 的 padding，
  让两栏贴到可视区底部；`overflow: hidden` 保证**整页不滚动**；
* `.body` 是 `flex: 1; min-height: 0`，把剩余高度分给左右两栏；
* 左列表 `.list-pane` 与右预览 `.preview-body` 各自 `overflow: auto` + `overscroll-behavior: contain`，
  滚动不会传递给外层；PDF 的纸页也交给它统一滚动（放大后可横向滚）；
* docx 用「纵向长图」式排版（`.office-wrap` 不自己滚，交给 `.preview-body`），
  Excel 反之——组件内部有横向/纵向滚动，所以 `.office-wrap--excel` 固定 `height: 100%`。

### 各渲染器的容器

| 渲染器 | 容器 | 滚动 |
|---|---|---|
| Word（docx） | `.office-wrap`（不自己滚） | 交给 `.preview-body`，避免嵌套滚动条 |
| Excel | `.office-wrap--excel`（固定 `height:100%`） | 组件内部横/纵向滚动 |
| file-preview-lib | `.rich-host` | 库会把容器 `style` 整个覆盖（含 `min-height:500px`），外层留内边距即可 |
| highlight.js | `.code-wrap` | 自身 `overflow:auto` |
| PDF | `.pdf-pages`（不自己滚） | 交给 `.preview-body` |

### 尺寸自适应（不裁切、不变形）

**Word（docx）**：`docx-preview` 把纸张写死成 `210mm`（约 794px），而右侧预览区通常只有 500~700px，
不处理就是「左边留白 + 右边被裁」。做法是 `transform: scale(k)` + 负边距：

* `k = (容器宽 - 内边距) / 纸张原始宽 × 用户缩放`，`0.15 ~ 4` 之间夹紧；
* 每个 `section.docx` 设 `transform-origin: top left` + `scale(k)`，
  再用 `margin-right: -(w*(1-k))`、`margin-bottom: -(h*(1-k)) + 页间距*k` 把多出来的布局占位收回，
  这样父容器 `scrollWidth/scrollHeight` 才是对的（不会横向溢出，也不会留大片空白）；
* **为什么不用 CSS `zoom`**：在这个 flex 结构里 Chrome 会把 zoom 作用两次（`offsetWidth` 已缩放、绘制又缩一次），
  实测 `0.7406` 变成 `0.55`，字小到看不清；
* `ResizeObserver` 盯住 `.preview-body`（侧边栏折叠、窗口缩放、窄屏弹框都会触发），
  用 `requestAnimationFrame` 合并重算；切换文件时断开；
* 纸张宽度用 `210mm !important` 锁死，防止库里 `width:100%` 的规则把缩放算乱；
* 组件自带的 `padding: 30px 20px` 收紧到 `6px 8px`；
* `.vue-office-docx` 用 `width: fit-content` + `overflow: visible`，**不在组件内自建滚动条**：
  否则长文档放大后横向滚动条会落在文档最底部（几万像素处），用户根本够不到；
  横向滚动统一交给 `.preview-body`，两根滚动条都固定在视口边缘。

**PDF**：用 `pdfjs-dist` 把每页画到 `<canvas>`，**不再用 `<iframe>` + 浏览器内置阅读器**。
原因是内置阅读器会在纸页四周画自己的背景，颜色跟着浏览器/系统主题走（深色模式下几乎是黑的），
CSS 完全改不了，所以它和 Word 的 `#fafafa` 永远对不上：

* 纸页 `width = 容器宽 - 24`（`.pdf-pages` 左右内边距），高度按该页宽高比，**不用 flex 居中**——
  `align-items: center` 在内容超宽时会把左右两侧一起裁掉且无法横向滚动，改用子项 `margin: 0 auto`；
* canvas 的像素尺寸按 `min(devicePixelRatio, 2)` 放大，纸宽变化/缩放后重画，保证放大不糊；
* **懒渲染**：`IntersectionObserver`（`rootMargin: 600px`）只画可见页，几百页的 PDF 不会一次吃满内存；
* 缩放时先改 CSS 尺寸（立即跟手），去抖 160ms 后再按新尺寸重画；
* 底部统一 `--el-fill-color-lighter`，纸页白色 + `0 1px 6px rgb(0 0 0 / 14%)` 投影，10px 间距，
  与 Word 的 `.docx-wrapper` 完全一致。

### Ctrl + 滚轮缩放（以指针为中心）

预览区只接管「Ctrl（macOS 上 ⌘）+ 滚轮」，普通滚轮完全交回浏览器，滚动行为不变。
事件挂在 `.preview-body` 上（`preventDefault` 阻止浏览器整页缩放），按文件类型分两种处理：

| 类型 | 缩放对象 | 实现 | 范围 |
|---|---|---|---|
| Word（docx） | 内容整体 | `docxZoom` 叠加到贴合比例，仍走 `transform: scale` | 40% ~ 300% |
| Excel | 内容整体 | `.excel-table` 上的 CSS `zoom` | 40% ~ 300% |
| JSON/XML/SQL/CSV/TXT、代码 | 只改字号 | `--rich-font` / `--code-font` | 9 ~ 32px |
| PDF | 内容整体（纸页宽度 + 重画） | 40% ~ 300% |
| 二进制 / 失败态 | 不处理 | — | — |

**以指针为中心**的实现（锚点补偿，避免内容「跳走」）：

* Word：`transform` 不参与布局，缩放前后各量一次指针所在 `section.docx` 的矩形，
  算 `dx = after.left + (指针 - before.left) * ratio - 指针`，再补到滚动容器上（实测偏差 < 1px）；
* Excel / 文本：内容坐标随缩放线性变化，按 `scroll' = (scroll + 指针偏移) * ratio - 指针偏移` 补偿；
  字号类要等 `nextTick`（CSS 变量生效后）再补；
* **横竖轴分别量**：`.excel-table` 与外层容器的滚动容器不是同一个，
  用同一个元素同时算 x/y 会导致锚点算错（踩过：内容坐标 600 → 293）。

几个细节：

* 步进 `factor = exp(-deltaY * 0.0015)`，再夹到 `[0.84, 1.16]`：触控板的小 `deltaY` 走得细，
  鼠标滚轮一格约 16%，连续滚不会跳变；
* Excel 的 `.excel-table` 必须同时 `width: max-content`：库默认 `width:auto` + `table-layout:fixed`，
  表格宽度会被容器卡住，放大后右侧列只会被裁掉、滚不过去（实测 `scrollWidth` 一直是 604）；
* 工作表标签不参与缩放（标签页数、当前表序号保持不变）；
* 顶部出现「116% / 16.2px」小标签，点一下复位；切换文件自动回到默认；
* 左侧列表、页头等区域不挂监听，Ctrl+滚轮在那里不影响预览。

### 加载与失败状态

| 状态 | 表现 |
|---|---|
| 读取文件 | 遮罩「正在读取文档… / 正在读取文件…」 |
| 解析中 | Word 的组件 loading；拿到 blob 后收起我们的遮罩，避免两层叠 |
| Office 超时 | 30 秒仍未 `rendered`/`error` → 「文档解析超时」+ 下载兜底 |
| 任意失败 | 统一 `.preview-fail`：红色标题（`#b91c1c`）+ hint + 「重新尝试」「下载原文件」 |
| PDF 解析失败 | 文件损坏 / 加密：`PDF 解析失败` 或 `PDF 已加密，无法在线预览`，红字 + 重试 + 下载 |

## 3.6 上传：400 从哪来

`POST /api/files/upload/`（`multipart/form-data`，字段 `files`，可多个；`path` 为目标子目录）
在统一信封里返回 `code`，但**框架层的错误会绕过信封**，直接给一个 HTML 400。两者要分开看：

| 现象 | 原因 | 处理 |
|---|---|---|
| HTTP 400 + HTML `Bad Request (400)` | ① 请求体超过 `DATA_UPLOAD_MAX_MEMORY_SIZE`（默认 2.5MB）；② multipart 缺 `boundary` | ① 已修：`ApiView` 不再预读 multipart 的 `request.body`；② 前端不要手写 `Content-Type` |
| `code=400` + `没有收到上传的文件（字段名应为 files）` | 字段名不对，或 `Content-Type` 丢了 boundary | 用 `files`；让浏览器自动加 boundary |
| `code=400` + 具体文件名错误 | `clean_name` 拒绝：`< > : " / \ | ? *`、结尾空格/点、`CON` 之类保留名、>120 字符 | 改名后重传 |
| `code=400` + `一次最多上传 20 个文件` | 超过 `FILE_UPLOAD_MAX_COUNT` | 分批 |
| `code=400` + `路径不能包含「..」` | `path` 非法 | 传相对子路径 |
| `code=413` | 超过 `FILE_UPLOAD_MAX_MB`（默认 100MB） | 调大配置或分片 |
| `code=404` `上传目录不存在` | `path` 指向已删除/不存在的目录 | 先刷新列表 |
| `code=401` | token 过期 | 前端会自动 refresh 重试一次 |

**历史 bug（已修）**：`ApiView._parse_body()` 对所有 POST 先执行 `request.body`，
而 Django 的 `body` 属性会用 `DATA_UPLOAD_MAX_MEMORY_SIZE` 卡体积，
于是 **任何 >2.5MB 的上传都返回原生 400**（≤2.5MB 正常，所以小文件测不出来）。
现在 multipart / 表单走 `request.POST`（Django 按流解析、大文件自动落临时文件），
只有 `application/json` 才读 `body`。回归用例：`check_file_store.py` 的「超过 2.5MB 的文件能正常上传」。

排查三步：① Network 里看 `Content-Type` 有没有 `boundary`；
② 看响应是 HTML 还是 JSON（HTML 基本是框架层 400）；③ 服务端日志搜 `RequestDataTooBig` / `SuspiciousOperation`。

## 4. 安全边界

| 风险 | 处理 |
|---|---|
| 路径越界 | 前端只能传相对子路径；逐段 `clean_name()` + `safe_join()` 归一化后必须在企业目录内 |
| `..` / 绝对路径 / 盘符 | 直接 400（`路径不能包含「..」`、`名称不能包含 < > : " / \ | ? *`） |
| Windows 保留名 | `CON`/`PRN`/`AUX`/`NUL`/`COM1-9`/`LPT1-9` 拒绝（含带扩展名，如 `CON.txt`） |
| 尾部空格/点 | 拒绝（Windows 会静默去掉，导致"看起来同名其实不同"） |
| 超长名 | 120 字符上限 |
| 超大文件 | `FILE_UPLOAD_MAX_MB`（默认 100MB）→ 413 |
| 单次过多 | `FILE_UPLOAD_MAX_COUNT`（默认 20）→ 400 |
| 符号链接越界 | `is_symlink()` 的项一律当普通文件、不可进入 |
| 跨企业访问 | 目录由 `request.user.enterprise_id` 推导，前端传不进别人企业的路径 |

## 5. 重名策略

* **上传**：自动改名为 `报表 (1).csv`、`报表 (2).csv`……，响应里 `renamed=true` 并回传最终名，前端提示；
* **新建文件夹**：同名直接 `409`（文件夹是用户主动命名的，悄悄加序号会让人找不到刚建的那个）。

## 6. 前端刷新一致性

当前目录写进 URL：`/files?path=合同/2026`。

* 进入子目录 → `router.replace({ query: { path } })`；
* 刷新 / 复制链接再打开 → `onMounted` 读 `route.query.path` 还原；
* keep-alive 回来 → 再对一次 URL，避免停在旧目录。

## 7. 校验

```bash
# 后端（临时根目录，不污染 D:/HsERP_FIle）
python scripts/check_file_store.py    # 72 项：映射、改名、上传、建夹、越界、隔离、路径不泄露、渲染器分派、作用域目录层级
python scripts/check_file_scopes.py   # 53 项：三层目录、作用域隔离与稳定、建号建目录、菜单补齐、用户间隔离、禁缓存、CSRF、切企业个人文件不变
python scripts/check_file_docx.py     # 51 项：引擎选择、docx 产物、原文件只读、缓存失效、并发、清理、失败提示

# 前端（先造样例文件，跑完再清）
python .verify/fixtures/preview_fixtures.py create
node .verify/verify-files.cjs          # 16 项：菜单、单行列表、新建、上传、进目录、刷新保持、根目录小字
node .verify/verify-file-scopes.cjs    # 24 项：三个顶栏入口、标题随路由、作用域隔离、刷新保持、不新开标签
node .verify/verify-file-user-switch.cjs  # 12 项：换账号后重新拉取、看不到上一用户文件、切回后自己的还在、no-store
node .verify/verify-enterprise-switch-files.cjs  # 13 项：切企业时不发文件请求、个人文件根目录与列表不变、行政/人事跟着切
node .verify/verify-preview-modes.cjs  # 48 项：Word（doc/docx）、file-preview-lib 五类、highlight.js、PDF 画布
node .verify/verify-doc-layout.cjs     # 17 项：分栏高度、各自滚动、doc 转 docx 多页渲染、纸张贴合
node .verify/verify-split.cjs          # 20 项：宽/窄屏、层级树、弹框
node .verify/verify-pdf-preview.cjs    # 22 项：.doc 转换失败、Word/Excel 解析失败、损坏 PDF、重试
node .verify/verify-zoom.cjs           # 35 项：Ctrl+滚轮 缩放（Word/Excel/PDF/文本）、指针锚点、边界、复位
python .verify/fixtures/preview_fixtures.py clean
```

`check_file_store.py` / `check_file_scopes.py` / `check_file_docx.py` 用 `override_settings(FILE_STORAGE_ROOT=临时目录)`，
不会污染 `D:/HsERP_FIle`；UI 脚本会往管理员企业目录写 `校验-*` 样例，用完记得 `clean`。
