<template>
  <el-dialog
    v-model="visible"
    :title="dialogTitle"
    width="680px"
    destroy-on-close
    :close-on-click-modal="false"
    @closed="reset"
  >
    <el-alert
      v-if="readonly"
      class="readonly-tip"
      type="info"
      :closable="false"
      show-icon
      title="系统内置菜单只读，仅供查看；如需调整展示位置，请复制为自定义菜单。"
    />

    <el-form ref="formRef" :model="form" :rules="rules" label-width="126px" :disabled="readonly">
      <!-- 新建一级菜单时不显示上级选择；添加子菜单时上级固定且只读 -->
      <el-form-item v-if="mode === 'child'" label="上级菜单">
        <el-input :model-value="fixedParentName" disabled />
        <div class="field-tip">子菜单固定挂在「{{ fixedParentName }}」下，层级 L{{ childLevel }}</div>
      </el-form-item>

      <el-form-item v-else-if="mode === 'edit'" label="上级菜单">
        <el-tree-select
          v-model="form.parentId"
          :data="parentOptions"
          :props="{ label: 'name', children: 'children' }"
          node-key="id"
          check-strictly
          clearable
          placeholder="不选则为一级菜单"
          style="width: 100%"
        />
        <div class="field-tip">最多三级；自定义菜单只能挂在自定义菜单下</div>
      </el-form-item>

      <el-form-item v-else-if="mode === 'view'" label="上级菜单">
        <span>{{ fixedParentName || '—（一级菜单）' }}</span>
      </el-form-item>

      <div class="row-2">
        <el-form-item label="菜单名称" prop="name">
          <el-input v-model="form.name" placeholder="例如：报表中心" maxlength="32" />
        </el-form-item>

        <el-form-item label="图标">
          <el-select v-model="form.icon" filterable clearable placeholder="选择图标" style="width: 100%">
            <template #prefix>
              <el-icon v-if="form.icon"><component :is="form.icon" /></el-icon>
            </template>
            <el-option v-for="name in iconNames" :key="name" :label="name" :value="name">
              <span class="icon-option">
                <el-icon><component :is="name" /></el-icon>
                <span>{{ name }}</span>
              </span>
            </el-option>
          </el-select>
        </el-form-item>
      </div>

      <el-form-item label="外部链接" v-if="!form.topbarEnabled">
        <el-switch v-model="form.external" active-text="是" inactive-text="否" />
        <span class="field-tip inline">
          {{ form.external ? '路径填写完整 http(s) 地址，点击菜单在新窗口打开' : '内部路由，需以 / 开头' }}
        </span>
      </el-form-item>

      <!--
        字段顺序（需求规范）：顶栏开关 + 顶栏组 → 路由路径 → 视图标识。
        为什么把顶栏提前：**启用顶栏后路由路径由顶栏组决定**（取该组第一个导航项的路径），
        先选顶栏组，路由路径才有可选项；反过来先填路径再选顶栏，用户填的值大概率要被覆盖。
        启用顶栏后**不再单独配置「视图标识」**（隐藏该输入框）：模块内各页面渲染哪张视图，
        由顶栏组里各导航项对应的菜单决定，配置入口在「顶栏管理 · 导航项列表」的视图标识列。
        隐藏不等于清空——已有值原样保留，避免启用顶栏后自己的页面掉回占位页。
      -->
      <el-form-item label="启用顶栏组">
        <el-switch
          v-model="form.topbarEnabled"
          :disabled="isGroupNode || form.external"
          active-text="启用"
          inactive-text="关闭"
        />
        <span v-if="isGroupNode" class="field-tip inline">
          分组节点（有子菜单）不支持顶栏，请到具体页面菜单上配置
        </span>
        <span v-else-if="form.external" class="field-tip inline">
          外部链接菜单不展示顶栏
        </span>
        <span v-else class="field-tip inline">
          启用后：该模块显示所绑顶栏组的导航项；落地页 = 下面的「路由路径」（默认取组首项，可改）
        </span>
      </el-form-item>

      <el-form-item v-if="form.topbarEnabled" label="绑定顶栏组" prop="topbarId">
        <el-select
          v-model="form.topbarId"
          placeholder="请选择顶栏组"
          style="width: 100%"
          data-role="topbar-select"
        >
          <el-option
            v-for="bar in topbarOptions"
            :key="bar.id"
            :label="topbarLabel(bar)"
            :value="bar.id"
          />
        </el-select>
        <div class="field-tip">
          列出{{ formScope === 'system' ? '全部系统顶栏组' : '本企业全部自定义顶栏组' }}；
          一个顶栏组可被多个菜单模块共用，默认路由都必须落在该组的导航项里
        </div>
      </el-form-item>

      <el-form-item label="路由路径" prop="path">
        <!--
          启用顶栏组后，路径只能取自该组的导航项 → 下拉。
          没选组时下拉**禁用且空置**（不填任何候选），选了组才填充选项；
          换组时整组选项换掉、已选路径重置为新组第一项（见下方 watch）。
        -->
        <el-select
          v-if="form.topbarEnabled"
          v-model="form.path"
          style="width: 100%"
          data-role="path-select"
          :disabled="!form.topbarId || !topbarPathOptions.length"
          :placeholder="form.topbarId ? '请选择顶栏组内的导航项' : '请先选择顶栏组'"
        >
          <el-option
            v-for="option in topbarPathOptions"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
        <el-input
          v-else
          v-model="form.path"
          maxlength="255"
          data-role="path-input"
          @input="syncViewFromPath"
        />
        <div class="field-tip">
          <template v-if="form.topbarEnabled && topbarPathOptions.length">
            启用顶栏后路径由顶栏组决定（默认第一项「{{ topbarPathOptions[0]?.label || '' }}」）；切换顶栏组会重置
          </template>
          <template v-else-if="form.topbarEnabled">
            请先选择顶栏组：其导航项路径会成为这里的可选项
          </template>
          <template v-else>分组节点可留空（点击时跳转到第一个子菜单）</template>
        </div>
      </el-form-item>

      <!--
        视图标识：**由路由路径唯一决定，不允许手动切换**（对齐 `10-路由规范.md` §2.2）。

        路由规范：`/a` 存在时，`/a?x=1`、`/a?x=1&y=2`… 全部渲染 `/a` 的视图。
        所以这里只在两种情况下给下拉：
          · 路径还没被任何页面注册（全新地址）—— 由用户指定这张新页面用哪张视图；
          · 其余情况（命中基础路径）—— **锁定为只读**，用锁定态展示，杜绝"同一路径两种渲染"。
        启用顶栏 / 外部链接时整块隐藏：前者视图由顶栏导航项决定，后者没有内部页面。
      -->
      <el-form-item v-if="!form.external && !form.topbarEnabled" label="视图标识">
        <!-- 锁定态：新增且同路由已有未启用顶栏的菜单 → 强制与它一致 -->
        <div v-if="viewLockedByPath" class="view-fixed" data-role="view-fixed">
          <el-icon class="view-fixed__icon"><Lock /></el-icon>
          <span class="view-fixed__value">{{ viewFixedLabel }}</span>
          <span class="view-fixed__hint">同路由已存在，视图必须一致</span>
        </div>
        <!-- 新增（无同路由）/ 编辑：都可自由选择 -->
        <el-select
          v-else
          v-model="form.component"
          clearable
          placeholder="默认占位页"
          style="width: 100%"
          data-role="view-select"
        >
          <el-option v-for="item in componentOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
        <div class="field-tip">
          <template v-if="viewLockedByPath">
            同一路由「{{ lockedBasePath }}」下已有未启用顶栏的菜单
            <b>「{{ siblingMenuWithSamePath?.name }}」</b>，视图必须与它保持一致（
            <code>?x=1</code> 等参数差异视为同一路由）。需要更换请编辑任一菜单项
          </template>
          <template v-else>
            更换后会<strong>同步本企业、本侧边栏下所有同路由的菜单项</strong>；留空则显示占位页
          </template>
        </div>
      </el-form-item>

      <div class="row-3">
        <!-- 排序不再手填：按「通道-序号-子序号」自动编号（custom-1 / custom-1-2 / custom-1-2-3） -->
        <el-form-item label="排序">
          <el-input :model-value="autoOrderKey" readonly class="order-input" />
          <div class="field-tip">自动生成</div>
        </el-form-item>

        <!-- 可见性只有一条语义：visible=true → 非管理员也能看到；false → 仅管理员可见。
             说明文字必须跟着开关走，写死「仅管理员可见」会让开着开关的人以为普通用户看不到 -->
        <el-form-item label="非管理员是否可见">
          <el-switch
            v-model="form.visible"
            active-text="可见"
            inactive-text="隐藏"
            inline-prompt
          />
          <div class="field-tip">{{ form.visible ? '非管理员可见' : '仅管理员可见' }}</div>
        </el-form-item>

        <!-- 这列只有 4 个字，沿用 126px 标签会白空 70px（文字右对齐），
             单独按「4 字 + 12px 右内边距」给 68px，开关就紧贴上一条 -->
        <el-form-item label="是否启用" label-width="68px">
          <el-switch v-model="form.enabled" />
        </el-form-item>
      </div>

      <el-form-item label="备注">
        <el-input v-model="form.description" type="textarea" :rows="2" maxlength="255" show-word-limit />
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button @click="visible = false">{{ readonly ? '关闭' : '取消' }}</el-button>
      <el-button v-if="!readonly" type="primary" :loading="saving" @click="submit">保存</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { isErrorNotified } from '@/api/http'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { Lock } from '@element-plus/icons-vue'

import { createMenu, fetchTopbars, updateMenu, type MenuForm } from '@/api/menu'
import { jumpablePaths, useMenuStore } from '@/stores/menu'
import type { MenuNode, MenuScope, Topbar, TopbarItem } from '@/types'
import { iconNames } from '@/utils/icons'
import { componentOptions } from '@/views/registry'

const props = defineProps<{
  modelValue: boolean
  menu?: MenuNode | null
  /** root=新建一级 / child=添加子菜单 / edit=编辑 / view=查看 */
  mode?: 'root' | 'child' | 'edit' | 'view'
  /** child 模式下的固定父级 */
  parentMenu?: MenuNode | null
  miniTree: any[]
  readonly?: boolean
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'saved'): void
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value),
})

const formRef = ref<FormInstance>()
const saving = ref(false)
const topbars = ref<Topbar[]>([])

const readonly = computed(() => props.readonly || props.mode === 'view')

/** 分组节点（已有子菜单）：节点只负责折叠展开，不允许启用/绑定顶栏组 */
const isGroupNode = computed(() => !!props.menu?.children?.length)

/**
 * 当前表单所在的通道：只有自定义菜单能在这里新建/编辑，
 * 查看系统菜单时按系统通道处理（下拉只列系统顶栏组）。
 */
const formScope = computed<MenuScope>(() => props.menu?.scope || 'custom')

/**
 * 绑定下拉：列出**同通道的全部顶栏组**，可自由选择。
 *
 * 唯一的过滤是通道隔离（系统侧边栏 ↔ 系统顶栏组、自定义 ↔ 自定义顶栏组）——
 * 这是后端的硬约束（`channels.ensure_binding`），跨通道保存会被拒。
 *
 * 绑定关系是 **1:n**：一个顶栏组可以被多个菜单模块共用。
 * 已被别的模块使用时不加任何限制（可继续选择），只在选项文案里标注「已被 X 使用」，
 * 让管理员知道改动会影响哪些模块；每个模块的默认路由都必须落在该组导航项里。
 */
const topbarOptions = computed(() =>
  topbars.value.filter(
    (bar) => (bar.scope || (bar.isSystem ? 'system' : 'custom')) === formScope.value,
  ),
)

const menuStore = useMenuStore()

/** 该顶栏组当前还被哪些菜单使用（排除正在编辑的菜单自己） */
function topbarOccupant(bar: Topbar): string {
  const selfId = form.id || ''
  return (bar.menuIds || [])
    .filter((id) => id !== selfId)
    .map((id) => menuStore.nodeById[id]?.name)
    .filter(Boolean)
    .join('、')
}

/** 下拉选项文案：名称 + 项数 +（若已被别的模块使用）共享者 */
function topbarLabel(bar: Topbar): string {
  const base = `${bar.name}（${bar.itemCount} 项）`
  const shared = topbarOccupant(bar)
  return shared ? `${base} · 已被「${shared}」使用（可共用）` : base
}

const dialogTitle = computed(() => {
  if (readonly.value) return '查看菜单'
  if (props.mode === 'child') return '添加子菜单'
  if (props.mode === 'edit') return '编辑菜单'
  return '新建一级菜单'
})

/** 固定父级名称：child 模式取传入的父菜单，view/edit 从精简树里按 parentId 反查 */
const fixedParentName = computed(() => {
  if (props.mode === 'child') return props.parentMenu?.name || ''
  const findName = (nodes: any[]): string => {
    for (const node of nodes) {
      if (node.id === form.parentId) return node.name
      const hit = findName(node.children || [])
      if (hit) return hit
    }
    return ''
  }
  return form.parentId ? findName(props.miniTree || []) : ''
})

/**
 * 新增时自动算出的排序编号（与后端 `assign_order_keys` 同一套规则）：
 * 一级 `custom-N`；子级 `父编号-N`（同级从 1 开始，不同父级各自计数）。
 * 编辑时直接显示菜单自己的编号。
 */
const autoOrderKey = computed(() => {
  if (props.menu?.orderKey) return props.menu.orderKey
  if (props.mode === 'child' && props.parentMenu) {
    const parentKey = props.parentMenu.orderKey || ''
    const next = (props.parentMenu.children?.length || 0) + 1
    return parentKey ? `${parentKey}-${next}` : `custom-${next}`
  }
  const customRoots = (props.miniTree || []).filter(
    (node: any) => (node.scope || node.menuType) === 'custom',
  )
  return `custom-${customRoots.length + 1}`
})

/** 添加子菜单后的层级（父级 L2 → 子级 L3） */
const childLevel = computed(() => Math.min((props.parentMenu?.level || 1) + 1, 3))

const emptyForm = (): MenuForm & { id?: string } => ({
  name: '',
  icon: 'Menu',
  path: '',
  component: '',
  // 新建一级菜单固定为空；添加子菜单固定为选中的父级
  parentId: props.mode === 'child' ? props.parentMenu?.id || '' : '',
  sort: 10,
  topbarEnabled: false,
  topbarId: '',
  external: false,
  visible: true,
  enabled: true,
  description: '',
})

const form = reactive(emptyForm())

/**
 * 页面白名单：**确实存在的路由** → 它该用的视图标识。
 *
 * 与 `router/modules/*.ts` 一一对应，也与 `TopbarDialog` 的同名表保持一致。
 * 只用于「填了个已存在路由但忘了选视图」的自动填充，不做任何前缀猜测
 * （否则 `/files/` 会被推成 `file-manage`，凭空给不存在的页面安视图）。
 */
const EXACT_PATH_VIEWS: Record<string, string> = {
  '/dashboard': 'dashboard',
  '/profile': 'profile',
  '/menu/sidebar': 'system-menu',
  '/menu/topbar': 'system-menu',
  '/files/personal': 'file-manage',
  '/ai/chat': 'ai-chat',
  '/ai/recharge': 'ai-recharge',
  '/system/user': 'system-user',
  '/system/role': 'system-role',
  '/system/enterprise': 'system-enterprise',
  '/system/department': 'system-org',
  '/system/employee': 'system-org',
  '/system/log/login': 'system-log',
  '/system/log/operation': 'system-log',
  '/report/design': 'report-design',
}

/**
 * 把「用户填的路由路径」归一成**页面路径**（截掉 `?` 参数与末尾斜杠）。
 *
 * 为什么必须截：菜单路径允许写成 `/ai/chat?`、`/ai/chat?tab=1` 这种带参数的形式
 * （`?` 后是页面接口扩展参数，不参与路由跳转）。做「这个路径有没有对应页面」的判定时
 * 只能看**路径部分**，否则 `/ai/chat?` 会因为多一个 `?` 而匹配不到 `/ai/chat`。
 */
function pagePathOf(raw: string): string {
  let base = (raw || '').trim().split('?')[0]
  if (base.length > 1) base = base.replace(/\/+$/, '') || '/'
  return base
}

/**
 * 按路径找该页面应有的视图（**只认确实存在的页面**）。
 *
 * 优先级：
 *  1. 菜单树里同一路径的节点（`/ai/chat?tab=1` 借 `/ai/chat` 的视图，`?` 不影响）；
 *  2. 静态白名单（`/menu/topbar` 这类「有页面但菜单里没有独立记录」的入口）；
 *  3. **顶栏导航项**（`/test` 这类企业自建页面 —— 菜单表和白名单都没有，
 *     视图只存在于顶栏项里。2026-12-08 修的 bug：漏了这一级 → 填 `/test?` 不自动带出视图）。
 *
 * 都找不到返回空串 —— 表示这是一条全新路径，交给用户自己选视图。
 */
function viewOfPagePath(path: string): string {
  const base = pagePathOf(path)
  if (!base) return ''
  const node = menuStore.nodeByPath[base]
  if (node?.component) return node.component
  // 节点存在但没配视图（占位页）时也视为"已识别"，不再往下猜
  if (node) return ''
  const inferred = EXACT_PATH_VIEWS[base]
  if (inferred) return inferred
  // 顶栏项：所有顶栏组里同路径且配了视图的第一项
  return menuStore.topbarComponentOf(base)
}

/**
 * 该路径是否**已能匹配到页面**（决定视图是否锁定只读）。
 *
 * 与 `viewOfPagePath` 的区别：这里**不管有没有视图**，只要"有人建过这个页面"就算已识别。
 * 顶栏里有 `/test` 但没配视图时，属于"页面存在、视图待定"，应允许用户选，但提示要准确。
 */
function pagePathKnown(path: string): boolean {
  const base = pagePathOf(path)
  if (!base) return false
  if (menuStore.nodeByPath[base]) return true
  if (EXACT_PATH_VIEWS[base]) return true
  return !!menuStore.topbarItemOfExact(base)
}

/**
 * 路由路径变化时**自动带出该路径已定义的视图**（新增 / 编辑都生效）。
 *
 * 规则（2026-12-08 需求）：
 *  · **查询范围仅限当前企业 + 当前侧边栏通道**（数据源 `menuStore.menus` 本身只含
 *    登录企业；再按 `scope` 过滤，不做跨栏匹配）；
 *  · 命中**有效路径且该路径已有视图** → 自动填入，用户可继续改（编辑不锁定）；
 *  · 无匹配 / 视图为空 → **保留用户已选的值**，不清空、不覆盖；
 *  · 多个候选（同路由不同参数）→ 取**第一个有视图**的（菜单树顺序），
 *    并且**不因为候选多而放弃填充** —— 这是"重复路径"场景。
 *
 * 注意"避免误覆盖"的边界：只有在**真的匹配到视图**时才写 `form.component`；
 * 用户手填的视图在无匹配时会原样保留。
 */
function syncViewFromPath(): void {
  if (form.external || form.topbarEnabled) return
  if (!form.path.trim()) return

  // ① 新增且同路由已有未启用顶栏的菜单 → 强制跟随它（与界面锁定态一致）
  if (!isEditMode.value && siblingMenuWithSamePath.value) {
    form.component = (siblingMenuWithSamePath.value.component || '').trim()
    return
  }

  // ② 该路径下已定义的视图（企业内 + 同侧边栏通道）。
  //    编辑时也走这里：改路径就该带出新路径的视图，而不是留着旧路径的。
  const hit = componentOfDefinedPath(form.path)
  if (hit) {
    form.component = hit
    return
  }

  // ③ 没匹配到 → 什么都不做：保留用户输入 / 原有的值（不做清空，避免误覆盖）
}

/**
 * 在**当前企业、当前侧边栏通道**内，找该路径已定义的视图。
 *
 * · 先按**完整路径**精确找（能区分 `/ces?x=8` 与 `/ces?x=66&y=1`）；
 * · 再按**路径部分**退让（`/ces?`、`/ces?新参数` 都能带出 `/ces` 这一页的视图）；
 * · 多个候选时取第一个**有视图**的（重复路径/多参数场景），跳过视图为空的；
 * · 全程不看顶栏项 —— 顶栏与侧边栏是两条通道，不跨栏取视图。
 *
 * 返回空串表示"该路径下没有已定义的视图"。
 */
function componentOfDefinedPath(raw: string): string {
  const full = (raw || '').trim()
  const base = pagePathOf(full)
  if (!base) return ''

  const sameScope = menuStore.flatMenus.filter((n) => (n.scope || n.menuType) === formScope.value)
  // 编辑时排除自己：改路径后不该被"自己的旧视图"带偏
  const selfId = isEditMode.value ? props.menu?.id : ''
  const pool = sameScope.filter((n) => n.id !== selfId)

  // ① 完整路径精确
  for (const n of pool) {
    if ((n.path || '').trim() === full) {
      const comp = (n.component || '').trim()
      if (comp) return comp
    }
  }
  // ② 路径部分相同（含参数差异）
  for (const n of pool) {
    if (pagePathOf(n.path || '') === base) {
      const comp = (n.component || '').trim()
      if (comp) return comp
    }
  }
  return ''
}

/**
 * 视图是否**被锁定**（不允许手动选择）。
 *
 * 规则（2026-12-08 最终口径）：
 *  - **编辑**：一律**解锁**，视图全部可选。改完由后端联动同企业、同侧边栏下
 *    所有同路由（路径相同、忽略参数）的菜单项。
 *  - **新增 / 添加子菜单**：默认**解锁**（可以自己选视图）；
 *    但若该路由在当前企业、当前侧边栏下**已存在未启用顶栏的菜单项**（同路径，忽略参数），
 *    则**锁定**并强制与已有的那个保持一致 —— 同一路由不允许出现两张视图。
 *  - 启用顶栏 / 外部链接：整块不显示（视图由顶栏导航项决定 / 没有内部页面）。
 */
const viewLockedByPath = computed(() => {
  if (form.external || form.topbarEnabled) return false
  // 编辑：永远解锁
  if (isEditMode.value) return false
  // 新增：只有「同路由已存在未启用顶栏的菜单」时才锁定
  return !!siblingMenuWithSamePath.value
})

/** 新增时命中的「同路由且未启用顶栏」的已有菜单（没有则为 undefined） */
const siblingMenuWithSamePath = computed(() => {
  const base = pagePathOf(form.path)
  if (!base) return undefined
  // 编辑时排除自己：不能因为自己就锁住自己
  const selfId = isEditMode.value ? props.menu?.id : ''
  return (
    menuStore.flatMenus.find(
      (n) =>
        n.id !== selfId &&
        // **只看当前侧边栏通道**（系统 / 自定义各查各的），不跨栏匹配
        (n.scope || n.menuType) === formScope.value &&
        // **只看未启用顶栏的**：启用顶栏的菜单视图由顶栏组决定，不参与这条规则
        !n.topbarEnabled &&
        // 同路由 = 路径部分相同（忽略 `?` 后参数）
        pagePathOf(n.path || '') === base,
    ) || undefined
  )
})

/** 是否「编辑已有菜单」（新增 / 添加子菜单都不算） */
const isEditMode = computed(() => props.mode === 'edit')

/** 被锁定时展示的**基础路径**（用户填的可能是带参数的变体，提示里要指明它跟随的是谁） */
const lockedBasePath = computed(() => pagePathOf(form.path))

/** 被锁定时展示的视图（中文标签 + key，与顶栏弹窗的显示口径一致） */
/**
 * 锁定态显示的视图值。
 *
 * 优先级：
 *  1. **新增且同路由已有未启用顶栏的菜单** → 用那个菜单的视图（强制一致，这才是锁定原因）；
 *  2. 否则按路径推断（菜单树 / 白名单 / 顶栏项）。
 * 这样提示文案和实际会落库的值永远一致，不会出现"显示默认占位页、保存后却是 demo-table"。
 */
const viewFixedLabel = computed(() => {
  // 新增：同路由已有菜单 → 强制跟随它
  if (!isEditMode.value && siblingMenuWithSamePath.value) {
    const key = (siblingMenuWithSamePath.value.component || '').trim()
    if (!key) return '默认占位页'
    return componentOptions.find((opt) => opt.value === key)?.label || key
  }
  const key = viewOfPagePath(form.path)
  if (!key) return '默认占位页'
  const label = componentOptions.find((opt) => opt.value === key)?.label
  return label || key
})

/** 当前选中（或回显）的顶栏组：回显用「绑定的那个」，关掉启用后重新打开时下拉还在原值 */
const selectedBar = computed(() => {
  const id = form.topbarId || props.menu?.boundTopbarId || ''
  return topbars.value.find((bar) => bar.id === id)
})

/** 该顶栏组里可选的跳转路径（按界面顺序，深度优先） */
const topbarPaths = computed(() => jumpablePaths(selectedBar.value?.items || []))

/** 路径下拉的选项：标题 + 路径，让「第一项」一眼可辨 */
const topbarPathOptions = computed(() => {
  const options: { value: string; label: string }[] = []
  const walk = (nodes: TopbarItem[]) => {
    ;(nodes || []).forEach((node) => {
      if (node.path && !options.some((option) => option.value === node.path)) {
        options.push({ value: node.path, label: `${node.title} · ${node.path}` })
      }
      if (node.children?.length) walk(node.children)
    })
  }
  walk(selectedBar.value?.items || [])
  return options
})

/** 路径是否被顶栏组锁定（启用顶栏 + 已选组 + 组内确实有可跳转项） */
/**
 * 启用顶栏（或切换顶栏组）时把路由路径**默认填成组内第一项**：
 * 这正是「启用顶栏的菜单项，其跳转路径必须取自所属顶栏组内某个菜单项」的默认值，
 * 用户要换也只能在组内换（下拉里没有其它选项）。
 *
 * 注意：这些 watch 必须放在 `form` 声明之后 —— watch 的 getter 在 setup 阶段会立即执行一次，
 * 提前引用 `form` 会直接 TDZ 报错，整个页面白屏。
 */
/**
 * 初始化保护：打开弹窗时会把表单整体赋值（含 topbarId / topbarEnabled），
 * 这不算「用户切换」，不能触发下面的重置逻辑，否则编辑已保存的菜单会被改掉路径。
 * 两个 watch 用 flush:'sync'，赋值期间置位即可稳定跳过。
 */
let hydrating = false

/** 切换顶栏组：路径候选整组换掉 → 重置为新组第一项（没有可选项就清空），不留上一次的值 */
watch(
  () => form.topbarId,
  () => {
    if (hydrating || !form.topbarEnabled) return
    const paths = topbarPaths.value
    form.path = paths.length ? paths[0] : ''
  },
  { flush: 'sync' },
)

/** 打开「启用顶栏」：已有组就补首项；还没选组则清空，等用户选组后再填 */
watch(
  () => form.topbarEnabled,
  (enabled) => {
    if (hydrating) return
    if (!enabled) return
    const paths = topbarPaths.value
    if (!paths.length) {
      form.path = ''
      return
    }
    if (!paths.includes(form.path)) form.path = paths[0]
  },
  { flush: 'sync' },
)

/** 外部链接与顶栏互斥：外链页面没有模块内的横向导航 */
watch(
  () => form.external,
  (external) => {
    if (external) {
      form.topbarEnabled = false
      form.topbarId = ''
    }
  },
)


const rules: FormRules = {
  name: [{ required: true, message: '请输入菜单名称', trigger: 'blur' }],
  topbarId: [
    {
      validator: (_rule, value, callback) => {
        if (form.topbarEnabled && !isGroupNode.value && !value) {
          callback(new Error('启用顶栏组后必须绑定一个顶栏组'))
          return
        }
        callback()
      },
      trigger: 'change',
    },
  ],
}

/**
 * 上级菜单候选：
 * - 排除系统菜单（不允许挂到系统菜单下）
 * - 排除自身及其子孙（避免形成环）
 * - 排除已经是第三级的节点（第四级不允许）
 */
const parentOptions = computed(() => {
  const excluded = new Set<string>()
  if (props.menu) {
    const collect = (node: MenuNode) => {
      excluded.add(node.id)
      node.children?.forEach(collect)
    }
    collect(props.menu)
  }

  const mapNodes = (nodes: any[]): any[] =>
    nodes
      .filter((node) => node.menuType !== 'system' && node.level < 3 && !excluded.has(node.id))
      .map((node) => ({
        id: node.id,
        name: node.name,
        children: mapNodes(node.children || []),
      }))

  return mapNodes(props.miniTree || [])
})

async function loadTopbars() {
  try {
    const res = await fetchTopbars()
    if (res.code === 200 && res.data) topbars.value = res.data.list
  } catch {
    topbars.value = []
  }
}

watch(
  () => props.modelValue,
  async (open) => {
    if (!open) {
      hydrating = false
      return
    }
    await loadTopbars()
    hydrating = true
    Object.assign(form, emptyForm())
    if (props.menu) {
      Object.assign(form, {
        id: props.menu.id,
        name: props.menu.name,
        icon: props.menu.icon,
        path: props.menu.path,
        component: props.menu.component,
        parentId: props.menu.parentId,
        sort: props.menu.sort,
        // 节点不展示也不允许顶栏，回显时直接按关闭处理
        topbarEnabled: props.menu.topbarEnabled && !props.menu.children?.length,
        // 用「绑定的那个」而不是「生效的那个」：关闭启用后重新打开时下拉还在原值
        topbarId: props.menu.boundTopbarId || props.menu.topbarId,
        external: props.menu.external,
        visible: props.menu.visible,
        enabled: props.menu.enabled,
        description: props.menu.description,
      })
      // 系统菜单的 topbarId 是继承来的，编辑时不应把它当成自身配置
      if (props.menu.readonly) form.topbarId = ''
      // 启用顶栏的模块：路由路径必须取自组内导航项；历史数据不在里面时归位到第一项
      if (form.topbarEnabled) {
        const paths = topbarPaths.value
        if (paths.length && !paths.includes(form.path)) form.path = paths[0]
      }
    }
    // 打开即兜一次「路径已有、视图没配」的情况（新建 / 编辑回显都适用）：
    // 老数据里常有 `/ai/chat?` 这类带参数却忘了选视图的菜单，顺手补上。
    // 只填空的视图，已配置的一律不动。
    syncViewFromPath()
    hydrating = false
  },
)

function reset() {
  formRef.value?.clearValidate()
}

async function submit() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  saving.value = true
  try {
    // 添加子菜单时上级由弹窗入口决定，不信任表单里的值
    const parentId = props.mode === 'child' ? props.parentMenu?.id || '' : form.parentId || ''
    // sort 不提交：新增由后端排到同级末尾，编辑保持原值（排序编号是算出来的，不是填的）
    const { sort: _ignoredSort, ...rest } = form
    // 节点菜单项不允许带顶栏：即便表单里留了历史值，提交时也清掉
    const payload: MenuForm = isGroupNode.value
      ? { ...rest, parentId, topbarEnabled: false, topbarId: '' }
      : { ...rest, parentId }
    // 落库前的视图校正（2026-12-08 修正）：
    //  · **编辑**：**尊重用户的选择**，绝不覆盖 —— 这正是"改了视图却没生效"的根因
    //    （旧逻辑无条件用 `viewOfPagePath` 覆盖，用户选的 demo-table 被推断值顶掉）。
    //    同步到同路由其它菜单由后端 `update_menu` 负责，前端不重复做。
    //  · **新增**：仅当"同路由已存在未启用顶栏的菜单"时强制跟随它（与界面锁定态一致），
    //    否则也用用户选的。
    if (!payload.external && !payload.topbarEnabled && !isEditMode.value) {
      if (siblingMenuWithSamePath.value) {
        payload.component = (siblingMenuWithSamePath.value.component || '').trim()
      }
    }
    const res = props.menu?.id ? await updateMenu(props.menu.id, payload) : await createMenu(payload)
    if (res.code !== 200) {
      ElMessage.error(res.msg || '保存失败')
      return
    }
    ElMessage.success(props.menu?.id ? '菜单已更新' : '菜单已创建')
    visible.value = false
    emit('saved')
  } catch (error: any) {
    if (error?.message && !isErrorNotified(error)) ElMessage.error(error.message)
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.readonly-tip {
  margin-bottom: 14px;
}

.row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

/*
 * 「排序 / 非管理员是否可见 / 是否启用」同一行。
 *
 * 前两列用 1fr 时，等分剩余空间会把「可见」开关和「是否启用」标签推得很远
 * （中间空出 200+ px），看起来像三组互不相干的东西。
 * 现在：① 排序固定 230px（输入框里要放得下 custom-1-2-3）；
 *      ② 可见性列 200px（126 标签 + 开关/说明），只隔 16px；
 *      ③ 「是否启用」列用 68px 标签（4 个字 + 12px 右内边距），
 *         否则 126px 标签框会把 4 个字右对齐、左侧白空 70px，看起来像隔了一大段；
 *      ④ 最后一列吃掉剩余宽度，行右边界与上面的整行表单项对齐。
 */
.row-3 {
  display: grid;
  grid-template-columns: 230px 200px minmax(0, 1fr);
  column-gap: 16px;
}

.field-tip {
  font-size: 11px;
  color: #94a3b8;
  line-height: 1.5;
  margin-top: 2px;
}

.field-tip.inline {
  margin-left: 10px;
  margin-top: 0;
}

/* 视图锁定态：只读展示（视图由路由决定，不允许用户切换） */
.view-fixed {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 32px;
  padding: 0 12px;
  border: 1px solid var(--el-border-color);
  border-radius: var(--el-border-radius-base, 4px);
  background: var(--el-fill-color-light);
}

.view-fixed__icon {
  color: var(--el-text-color-placeholder);
  font-size: 14px;
}

.view-fixed__value {
  color: var(--el-text-color-regular);
  font-size: 14px;
}

.view-fixed__hint {
  margin-left: auto;
  color: var(--el-text-color-placeholder);
  font-size: 11px;
}

.icon-option {
  display: flex;
  align-items: center;
  gap: 8px;
}
</style>
