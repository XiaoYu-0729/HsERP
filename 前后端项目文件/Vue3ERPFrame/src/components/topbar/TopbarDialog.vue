<template>
  <el-dialog
    v-model="visible"
    :title="systemBar ? '编辑系统顶栏导航' : topbar ? '编辑顶栏组' : '新增顶栏组'"
    width="960px"
    destroy-on-close
    :close-on-click-modal="false"
  >
    <!-- ------------------------------ 顶栏组基本信息 ------------------------------ -->
    <el-form ref="formRef" :model="form" :rules="rules" label-width="96px">
      <div class="row-2">
        <el-form-item label="顶栏组名称" prop="name">
          <el-input v-model="form.name" placeholder="例如：报表导航" maxlength="32" :disabled="systemBar" />
        </el-form-item>
        <el-form-item label="顶栏组编码" prop="code">
          <el-input
            v-model="form.code"
            placeholder="英文唯一标识，例如 report-nav"
            maxlength="64"
            :disabled="systemBar || !!topbar"
          />
        </el-form-item>
      </div>

      <!-- 1:1：一个顶栏组只服务一个菜单模块（不同模块的顶栏内容互不复用） -->
      <el-form-item label="关联菜单项" prop="menuIds">
        <el-select
          v-model="form.menuIds"
          multiple
          :multiple-limit="1"
          filterable
          clearable
          placeholder="只能选一个：该菜单模块启用顶栏时展示本组导航"
          :disabled="systemBar"
          style="width: 100%"
        >
          <el-option
            v-for="menu in menuOptions"
            :key="menu.id"
            :label="`${'—'.repeat(menu.level - 1)}${menu.name}`"
            :value="menu.id"
            :disabled="takenMenuIds.includes(menu.id)"
          >
            <span>{{ '—'.repeat(menu.level - 1) }}{{ menu.name }}</span>
            <span v-if="takenMenuIds.includes(menu.id)" class="opt-taken">已绑定其它顶栏组</span>
          </el-option>
        </el-select>
        <div class="field-tip">
          一个顶栏组只服务「一个」菜单模块（最多选 1 个，不同模块的顶栏内容互不复用）；
          分组节点不支持关联，不选表示暂不绑定。
        </div>
      </el-form-item>

      <el-form-item label="说明">
        <el-input
          v-model="form.description"
          type="textarea"
          :rows="2"
          maxlength="255"
          show-word-limit
          :disabled="systemBar"
        />
      </el-form-item>
    </el-form>

    <!-- ------------------------------ 导航项配置 ------------------------------ -->
    <div class="section-title">
      导航项
      <span class="text-muted">共 {{ flatRows.length }} 项 · 最高 {{ maxDepth }} 级</span>
      <el-button
        class="add-btn"
        size="small"
        :icon="Plus"
        :disabled="flatRows.length >= 20"
        @click="addRoot"
      >
        添加导航项
      </el-button>
    </div>

    <el-alert
      class="tip"
      :type="systemBar ? 'warning' : 'info'"
      :closable="false"
      show-icon
      :title="systemBar
        ? '系统顶栏组：名称 / 编码 / 关联菜单由 seed 维护不可改。导航项按类型判定——「系统菜单项」（有路径的叶子）不能加子菜单；「系统节点」（路径留空的分组）与新增的自定义项都可以加，最多三级。'
        : '自由组：自定义菜单项都可以添加子菜单（最多三级）；给有路径的叶子加子级时，会自动清空它的路径并转为节点。'"
    />

    <el-table :data="flatRows" size="small" row-key="uid" empty-text="还没有导航项，点右上角「添加导航项」">
      <el-table-column label="层级" width="110">
        <template #default="{ row }">
          <div class="level-cell" :style="{ paddingLeft: row.depth * 16 + 'px' }">
            <span class="level-badge">L{{ row.depth + 1 }}</span>
            <span class="order-text">{{ row.orderLabel }}</span>
          </div>
        </template>
      </el-table-column>
      <!-- 类型：系统 = 内置只读（只能在其下加子项），自定义 = 可自由编辑 -->
      <el-table-column label="类型" width="84" align="center">
        <template #default="{ row }">
          <!-- 类型缺失 / 非布尔时按「系统」处理（fail-closed），列表里标「未识别」 -->
          <el-tag
            size="small"
            effect="plain"
            :type="row.isSystem === false ? 'primary' : 'warning'"
          >
            {{ row.isSystem === false ? '自定义' : row.isSystem === true ? '系统' : '未识别' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="标题" min-width="120">
        <template #default="{ row }">
          <el-input v-model="row.title" size="small" placeholder="标题" maxlength="32" :disabled="row.isSystem" />
        </template>
      </el-table-column>
      <el-table-column label="路径" min-width="160">
        <template #default="{ row }">
          <el-input
            v-model="row.path"
            size="small"
            :placeholder="hasChild(row.uid) ? '分组节点可留空' : '/report/sales'"
            :disabled="row.isSystem"
            @input="syncViewFromPath(row)"
          />
        </template>
      </el-table-column>
      <!--
        视图标识：**这一项指向的页面用哪张视图渲染**（TopBarItem.component）。
        · 视图由**路径**决定，同一路径只有一张视图；
        · 路径已命中已有页面（菜单表有记录，或视图注册表按路径认得出）→ 自动填充 + 锁定，不可改；
        · 路径是全新地址 → 才允许自由选择视图；
        · **系统菜单项**：视图固定为页面视图，只读；
        · 分组节点（有子项）不跳转，没有页面视图，保持「—」。
      -->
      <el-table-column label="视图标识" min-width="168">
        <template #default="{ row }">
          <span
            v-if="hasChild(row.uid)"
            class="view-cell muted"
            title="分组节点不跳转，没有页面视图"
          >—</span>
          <!-- 锁定态：系统菜单项、或该路径已有视图（含本组其它项已配好的视图） -->
          <span
            v-else-if="viewLocked(row)"
            class="view-cell locked"
            :title="viewLockReason(row)"
          >{{ viewFixedLabel(row.path, row.uid) }}</span>
          <el-select
            v-else
            v-model="row.component"
            class="view-select"
            size="small"
            filterable
            clearable
            :placeholder="viewInheritLabel(row)"
            @change="(val: string) => onViewPicked(row, val)"
          >
            <el-option
              v-for="opt in viewChoices"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            >
              <span class="view-option">
                <span class="view-key">{{ opt.value }}</span>
                <span class="view-text">{{ opt.label }}</span>
              </span>
            </el-option>
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="图标" width="150">
        <template #default="{ row }">
          <el-select
            v-model="row.icon"
            class="icon-select"
            size="small"
            filterable
            clearable
            placeholder="图标"
            :disabled="row.isSystem"
          >
            <!-- 选中态渲染真实图标预览，而不是只显示图标名文本 -->
            <template #label="{ label, value }">
              <span class="icon-pick">
                <el-icon v-if="value"><component :is="normalizeIcon(value)" /></el-icon>
                <span class="icon-name">{{ label }}</span>
              </span>
            </template>
            <el-option v-for="name in iconNames" :key="name" :label="name" :value="name">
              <span class="icon-pick">
                <el-icon><component :is="normalizeIcon(name)" /></el-icon>
                <span class="icon-name">{{ name }}</span>
              </span>
            </el-option>
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="160" align="center">
        <template #default="{ row }">
          <el-button link size="small" :disabled="row.isSystem || !canMove(row, -1)" @click="move(row, -1)">
            <el-icon><Top /></el-icon>
          </el-button>
          <el-button link size="small" :disabled="row.isSystem || !canMove(row, 1)" @click="move(row, 1)">
            <el-icon><Bottom /></el-icon>
          </el-button>
          <!-- 加子菜单：系统顶栏组一律禁用；自由组只有「节点」可用（叶子先清空路径） -->
          <el-tooltip :content="addChildTip(row)" :disabled="canAddChild(row)" placement="top">
            <span
              class="btn-wrap child-btn"
              :data-can-add="canAddChild(row) ? '1' : '0'"
              :data-add-tip="addChildTip(row)"
              :aria-label="addChildTip(row)"
            >
              <el-button
                link
                size="small"
                type="primary"
                :disabled="!canAddChild(row)"
                @click="addChild(row)"
              >
                <el-icon><Plus /></el-icon>
              </el-button>
            </span>
          </el-tooltip>
          <el-button link size="small" type="danger" :disabled="row.isSystem" @click="remove(row)">
            <el-icon><Delete /></el-icon>
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { isErrorNotified } from '@/api/http'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { Bottom, Delete, Plus, Top } from '@element-plus/icons-vue'

import { createTopbar, saveTopbarItems, updateTopbar } from '@/api/menu'
import { useMenuStore } from '@/stores/menu'
import type { MenuScope, Topbar, TopbarItem } from '@/types'
import { componentOptions } from '@/views/registry'
import { iconNames, normalizeIcon } from '@/utils/icons'

const props = defineProps<{
  modelValue: boolean
  topbar?: Topbar | null
  /** 可选的关联菜单项（同通道，已按自定义/系统过滤） */
  menuOptions: { id: string; name: string; level: number; path: string; menuType: MenuScope }[]
  /** 已被其它顶栏组占用的菜单项 id（多选时逐项置灰） */
  takenMenuIds?: string[]
  /** 系统顶栏组：组属性只读，只允许编辑导航项（系统内置项本身仍只读） */
  systemBar?: boolean
  /**
   * **全部**顶栏组（含各自的导航项）。
   *
   * 用途：视图是"路径的属性"，一个页面只有一张视图 —— 但这个页面可能先在 A 组建了
   * （比如 `files-nav` 里的 `/test` 配了 `demo-form`），后来又在 B 组建同路径的项
   * （`sys-menu-nav` 里的 `/test?`）。只查当前组就看不到 A 组的配置，B 组会显示
   * 「选择视图（该路径暂无页面）」。所以判重要能跨组兜底。
   */
  allTopbars?: Topbar[]
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'saved'): void
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value),
})

/**
 * 「视图标识」列：导航项自己的 component（TopBarItem.component）。
 *
 * 取值规则（**路径决定视图，视图不允许和路径打架**）：
 *  · **路径命中已有页面**（菜单表里有同一路径，或视图注册表认得出这条路径）→
 *    视图**自动填充并锁定**，不允许手改：同一个页面只有一张视图，
 *    否则会出现「同一路径、两种渲染」的错乱（这也是之前顶栏项显示「默认占位页」的根因）；
 *  · 路径还没被任何页面注册（全新自定义路径）→ 才允许自由选择视图；
 *  · 分组节点（有子项）不跳转，没有页面视图，保持「—」。
 *
 * 视图的**事实来源**优先级：菜单表同路径的 component > 菜单表基路径（`/a` 之于 `/a?x=1`）
 * 的 component > 视图注册表按路径推断（见 `inferComponentByPath`）。
 */
const menuStore = useMenuStore()

/** 可选视图：视图注册表的全部 key（去掉「空值 = 默认占位页」那条，空由 clearable 表达） */
const viewChoices = componentOptions.filter((opt) => !!opt.value)

/**
 * **全平台视图表**：`基础路径 → 当前生效的视图标识`。
 *
 * 这是"一个页面只有一张视图"这条规则的**唯一运行时真值来源**。
 *
 * 为什么必须集中放一张表，而不是每次去遍历各组的 items：
 *  · 视图是**路径的属性**，不是某个顶栏组、某个导航项的属性；
 *  · 同一基础路径的项可能散在多个顶栏组里（`/test?x=2` 在 A 组、`/test` 在 B 组），
 *    它们必须**永远一致**，否则保存后同一页面会出现多张视图；
 *  · 只要有一处改动（用户在下拉里选、导入数据、跨组继承），就写这张表，
 *    所有组的界面立刻一起变 —— 不依赖"哪个组先打开"。
 *
 * 键是 `pathBase()` 归一后的**基础路径**（`/test`），所以
 * `/test`、`/test?x=2`、`/test?y=1&x=2` 天然映射到同一条记录；
 * 不同基础路径（`/test` 与 `/other`）互不干扰。
 *
 * 值为空串表示"这个路径还没有视图"（与"没有这条记录"区分：
 * 前者是已识别但未配置，后者是全局都没有）。
 */
const platformViews = ref<Map<string, string>>(new Map())

/**
 * 每个基础路径取值时的**权重**（内部辅助，不参与渲染）。
 *
 * 同一路径可能在菜单表、当前组、其它组里都有值，必须定个胜负：
 * 100 = 菜单表/白名单（页面自身定义）> 50 = 当前编辑组 > 10 = 其它组。
 */
const platformWeight = ref<Map<string, number>>(new Map())

/**
 * 打开弹窗那一刻，每行**原本**有没有视图值（`uid → true`）。
 *
 * 用途：区分"这个值是本组自己的"和"刚刚从平台表补进来的"。
 * 新建的行不会出现在这里 —— 它们填路径时拿到的值必然来自别处（别组/菜单/白名单），
 * 所以不该让本组就地当主控。
 */
const enteredWithValue = ref<Map<string, boolean>>(new Map())

/**
 * 写入某基础路径的视图，并**同步到所有组里该路径的行**。
 *
 * 这是所有视图变更的唯一出口（用户选择 / 路径改动 / 跨组继承）。
 * 三步一体，保证内存里立刻一致：
 *  1. 更新 `platformViews`（真值）；
 *  2. 刷新**当前组**的行（`items.value`，界面就在这）；
 *  3. 刷新**其它组缓存**（`props.allTopbars` 的 items），下次打开别组时读到的就是新值。
 *
 * `sourceUid` 省略时表示"不排除任何行"（外部写入场景）。
 */
function setPlatformView(base: string, component: string, sourceUid = ''): void {
  if (!base) return
  const comp = (component || '').trim()
  platformViews.value.set(base, comp)

  // 当前组：直接改行对象（v-model 绑的就是它们）
  items.value.forEach((row) => {
    if (row.uid === sourceUid) return
    if (rowKindOf(row) !== 'custom') return
    if (pathBase(row.path) !== base) return
    row.component = comp
  })

  // 其它组的缓存：改了也不会立即渲染，但下次打开弹窗就用这份数据装配，避免读到旧值
  for (const bar of props.allTopbars || []) {
    if (props.topbar && bar.id === props.topbar.id) continue
    const applyTo = (nodes: TopbarItem[]) => {
      for (const node of nodes) {
        if (node.path && pathBase(node.path) === base) node.component = comp
        if (node.children?.length) applyTo(node.children)
      }
    }
    applyTo(bar.items || [])
  }
}

/** 读某基础路径的**平台视图**（`found=false` 表示全局还没有这条路径） */
function platformViewOf(base: string): { found: boolean; component: string } {
  if (!base) return { found: false, component: '' }
  if (platformViews.value.has(base)) {
    return { found: true, component: platformViews.value.get(base) || '' }
  }
  return { found: false, component: '' }
}

/**
 * 从**当前编辑中的行**找同一路径的「基准视图」。
 *
 * 为什么需要它：顶栏组里常有多个项指向同一个自定义页面
 * （比如 `/test`、`/test?x=1`、`/test?y=2` 都渲染同一张视图）。
 * 这个页面可能**没有任何菜单记录**（`/test` 就是典型），
 * 只查菜单表 / 白名单认不出它 —— 于是第二个项显示「暂无页面」、视图改不动、也没锁定。
 *
 * 规则（与「同一路径只有一张视图」一致）：
 *  · 按**路径部分**归组（`/test` 与 `/test?x=1` 是同一页面，参数只影响页面内取数）；
 *  · 取组内**第一个有 component 的行**作为基准（界面上排在前面的那行就是"第一个"）；
 *  · `selfUid` 用来跳过自己（自己就是基准时不能拿自己当依据）。
 *
 * 返回 `{ found, component }`：`found=true` 表示"这条路径在本组里已经有一张视图了"，
 * 调用方据此**锁定**本行，并把基准值填进来。
 */
function groupViewOf(path: string, selfUid: string): { found: boolean; component: string } {
  const base = pathBase(path)
  if (!base) return { found: false, component: '' }

  const sameBase = (r: EditRow) => rowKindOf(r) === 'custom' && pathBase(r.path) === base
  const peers = items.value.filter((r) => r.uid !== selfUid && sameBase(r))
  const self = items.value.find((r) => r.uid === selfUid)
  const own = (self?.component || '').trim()

  // 主控 = 本组该路径的**第一行**（按界面顺序）。它是本组改视图的唯一入口。
  const firstOfGroup = items.value.find(sameBase)
  const isMaster = !!firstOfGroup && firstOfGroup.uid === selfUid

  // ★ 平台视图优先：这张页面在**任何组**里已经定过视图 → 一切以它为准。
  //   这是跨组实时同步的关键 —— 不需要看"自己是第几行""值是不是借来的"，
  //   全局只有一个答案，所有组的所有行都读它。
  const platform = platformViewOf(base)
  if (platform.found) {
    // 关键例外：**本组主控保持可编辑**，否则保存后再打开全员锁定，视图再也改不了。
    //
    //   但"主控"只在**本组自己定过**这张页面时成立：
    //   如果本行是新建的、值是从别的顶栏组借来的（`componentSource === 'global'`），
    //   本组并没有决定过这张页面的视图，就该**只读跟随**，不能就地改。
    const borrowed = self?.componentSource === 'global'
    if (isMaster && !borrowed) return { found: false, component: '' }
    return { found: true, component: platform.component }
  }

  // ① 不是主控 → 一律跟随主控并锁定（同一路径只有一张视图）
  if (!isMaster) {
    for (const row of peers) {
      const comp = (row.component || '').trim()
      if (comp) return { found: true, component: comp }
    }
    // 主控还没配视图（或自己就是唯一一行）时，看看能不能从别处借
    const global = otherGroupViewOf(base)
    if (global.found) return global
    return { found: false, component: '' }
  }

  // ② 主控自己已经有值，且这个值不是「从别的组借来的」→ 本组已定视图，保持可编辑
  const borrowed = self?.componentSource === 'global'
  if (own && !borrowed) return { found: false, component: '' }

  // ③ 主控还没定过视图（没值，或值只是跨组借来的）→ 借用别的顶栏组的，并**锁定**
  //    （视图是路径的属性，全局一个页面一张视图；借来的值本组不应擅改）
  const global = otherGroupViewOf(base)
  if (global.found) return global

  // ④ 全局都没有 → 主控可自由选择，成为新的视图来源
  return { found: false, component: '' }
}

/**
 * 在**其它顶栏组**里找同一路径的视图（跨组继承）。
 *
 * 只在"本组没有任何一行给出视图"时调用，优先级低于本组内的基准项 ——
 * 本组的配置更贴近当前语境，跨组只是兜底。
 *
 * 取第一个配了视图的项；同组内如果多条（历史脏数据）也取排序靠前的第一条。
 */
function otherGroupViewOf(base: string): { found: boolean; component: string } {
  for (const bar of props.allTopbars || []) {
    // 跳过当前正在编辑的组（它的数据在 items 里，可能已被用户改动，不能拿旧的覆盖）
    if (props.topbar && bar.id === props.topbar.id) continue
    const hit = findViewInTree(bar.items || [], base)
    // 找到了同路径项且有视图 → 正常继承
    if (hit) return { found: true, component: hit }
    // 找到了同路径项但**它自己也没配视图** → 这个路径在别的组"用过但没有视图"。
    // 不能当成「该路径暂无页面」：路径确实存在（有人建过项），只是视图还没人定。
    // 返回 found=true + 空 component，界面就会显示「默认占位页」而不是误导性的"暂无页面"，
    // 同时仍允许用户在下拉里自己指定（`viewLocked` 对空 component 不锁定）。
    if (hasPathInTree(bar.items || [], base)) {
      return { found: true, component: '' }
    }
  }
  return { found: false, component: '' }
}

/** 在导航项树里递归找「路径部分等于 base」的项（不管有没有视图） */
function hasPathInTree(nodes: TopbarItem[], base: string): boolean {
  for (const node of nodes) {
    if (node.path && pathBase(node.path) === base) return true
    if (node.children?.length && hasPathInTree(node.children, base)) return true
  }
  return false
}

/** 在导航项树里递归找「路径部分等于 base 且有视图」的第一项 */
function findViewInTree(nodes: TopbarItem[], base: string): string {
  for (const node of nodes) {
    if (node.path && pathBase(node.path) === base) {
      const comp = (node.component || '').trim()
      if (comp) return comp
    }
    if (node.children?.length) {
      const nested = findViewInTree(node.children, base)
      if (nested) return nested
    }
  }
  return ''
}

/** 路径部分（截参数 + 去末尾斜杠），与后端 `path_only` 同口径 */
function pathBase(path: string): string {
  let base = (path || '').split('?')[0].trim()
  if (base.length > 1) base = base.replace(/\/+$/, '') || '/'
  return base
}

function viewInfoOf(path: string, selfUid = ''): { found: boolean; component: string } {
  const base = pathBase(path)
  if (!base) return { found: false, component: '' }
  // 1) 同路径菜单（或同路径部分的菜单，`/a?x=1` 继承 `/a`）
  const node = menuStore.nodeByPath[base]
  if (node) return { found: true, component: node.component || '' }
  // 2) 页面白名单按路径**精确**推断（覆盖 `/menu/topbar` 这类「有页面但菜单表没记录」的入口）
  const inferred = inferComponentByPath(base)
  if (inferred) return { found: true, component: inferred }
  // 3) **全平台视图表**：任何组里定过的视图都在这里，读到的永远是当前最新值。
  //    这是跨组实时同步的基础 —— 锁定行渲染的就是这个值，所以 A 组一改，B 组的锁定行跟着变。
  const platform = platformViewOf(base)
  if (platform.found) return platform
  // 4) 兜底：本组基准项 / 跨组已有项（用于"表还没建好"的首个渲染帧）
  return groupViewOf(path, selfUid)
}

/** 未选择时的占位文案：明确告诉用户「留空会继承什么」 */
function viewInheritLabel(row: EditRow): string {
  const info = viewInfoOf(row.path, row.uid)
  if (!info.found) return '选择视图（该路径暂无页面）'
  // found 但没视图：路径是真的（别组建过项），只是还没人定过视图
  if (!info.component) return '选择视图（该页面尚未配置视图）'
  return `继承：${info.component}`
}

/**
 * 视图是否**锁定**（不允许手改）：
 *  · 系统菜单项（`isSystem !== false`）→ 锁定（系统页面只读，视图由菜单决定）；
 *  · 自定义项但**同一路径已有确定的视图**（菜单记录 / 白名单 / 本组或跨组其它项）→ 锁定。
 *
 * 注意 `found=true` 且 **component 为空**的情形：路径有人用过（别组建过项），
 * 但那个项自己也没配视图 —— 这时**不能锁**，否则这个页面的视图永远没人能定。
 * 只有"已经有一张确定的视图"才该锁死跟随。
 */
function viewLocked(row: EditRow): boolean {
  if (rowKindOf(row) !== 'custom') return true
  // ⚠ 必须走 `groupViewOf` 而不是 `viewInfoOf`：
  //   `viewInfoOf` 第 3 步直接读平台视图表，会**绕过** groupViewOf 里的「本组主控可编辑」例外，
  //   结果主控也被锁死，谁都没法改这张页面的视图（2026-12-08 踩过）。
  //   groupViewOf 是"这一行该不该锁"的权威判定，viewInfoOf 只负责"值是什么"。
  const info = groupViewOf(row.path, row.uid)
  return info.found && !!info.component
}

/**
 * 锁定态显示的视图值（= 该路径解析出的视图；没有就是默认占位页）。
 *
 * 显示**中文标签**而不是原始 key：同一路径的基准行是可编辑下拉（显示「示例：表单 demo-form」），
 * 跟随行是锁定文本；两边用同一套文案，用户才能一眼看出"这两行是同一张视图"。
 */
function viewFixedLabel(path: string, selfUid = ''): string {
  const info = viewInfoOf(path, selfUid)
  const key = (info.component || '').trim()
  if (!key) return '默认占位页'
  const opt = viewChoices.find((o) => o.value === key)
  return opt ? opt.label : key
}

/** 锁定原因（tooltip 用） */
function viewLockReason(row: EditRow): string {
  if (rowKindOf(row) !== 'custom') {
    return `系统菜单项只读：视图固定为「${viewFixedLabel(row.path, row.uid)}」，由该路径的页面决定`
  }
  return `同一路径已有视图「${viewFixedLabel(row.path, row.uid)}」，不能修改（同一页面只有一张视图）`
}

/**
 * 按路径推断视图（视图注册表兜底）。
 *
 * 很多页面在菜单表里**没有自己的记录**（`/menu/topbar` 与 `/menu/sidebar` 是同一页面的
 * 两个入口，侧边栏只需要一条；`/ai/recharge` 同理），此时只能按路径推断。
 *
 * ⚠ **必须精确匹配，不能用前缀**：
 *   - `/files/personal` 有文件管理视图，但 `/files`、`/files/`、`/files/hr`（未注册）
 *     **都不该**被推断成 file-manage —— 那会给一个不存在的页面凭空安上视图；
 *   - 只有该路径**确实是注册过的页面**时才推断，所以这里列的是**页面白名单**，
 *     与 `router/modules/*.ts` 的路由规划一一对应。
 */
const EXACT_PATH_VIEWS: Record<string, string> = {
  // 菜单管理：两个入口渲染同一张视图（侧边栏只有 /menu/sidebar 一条菜单记录）
  '/menu/sidebar': 'system-menu',
  '/menu/topbar': 'system-menu',
  // 文件管理：**只有 /files/personal 是文件页**；/files 与其它 /files/* 都不是
  '/files/personal': 'file-manage',
  // AI 助手：/ai/recharge 没有菜单记录，需要显式列出
  '/ai/chat': 'ai-chat',
  '/ai/recharge': 'ai-recharge',
  // 系统管理
  '/system/user': 'system-user',
  '/system/role': 'system-role',
  '/system/enterprise': 'system-enterprise',
  '/system/department': 'system-org',
  '/system/employee': 'system-org',
  '/system/log/login': 'system-log',
  '/system/log/operation': 'system-log',
  '/report/design': 'report-design',
  '/dashboard': 'dashboard',
  '/profile': 'profile',
}

function inferComponentByPath(path: string): string {
  // 精确匹配：`/files/` 规范化后是 `/files`，不在白名单里 → 不推断
  return EXACT_PATH_VIEWS[path] || ''
}

/**
 * 路径变化时同步视图（只由**用户改路径**触发）。
 *
 *  · 同一路径已有视图（菜单记录 / 白名单 / **本组其它项**）→ **跟随**那个视图；
 *  · 路径改到全新地址（本组第一条该路径）→ 清空视图，让它成为这张页面的**基准**；
 *  · 顺带把同组里所有「同路径的其它行」一起刷新 —— 基准变了，跟随着要跟着变。
 *
 * ⚠ **不要在「打开弹窗」时逐行调用它**：那时行里带着库里已有的 `component`，
 * 而自定义路径（`/test?x=1` 这类没有对应菜单的页面）若组内还没基准，
 * `viewInfoOf().found` 为 false，调用结果就是**把用户已经配好的视图清空**。
 * 打开时的对齐请用 `syncViewOnOpen`。
 */
function syncViewFromPath(row: EditRow): void {
  if (rowKindOf(row) !== 'custom') return
  const base = pathBase(row.path)
  const info = viewInfoOf(row.path, row.uid)
  row.component = info.found ? info.component : ''
  // 标记来源（决定"能不能编辑"）：
  //   · 本组有兄弟行给出视图 → 本组内部关系，主控在那里，自己只读 → 'global'
  //   · 值来自菜单/白名单 → 页面自身定义，只读 → 'global'
  //   · **值来自别的顶栏组**（平台表里已有、但本组此前没配过）→ 'global'，只读跟随
  //   · 本组第一行 + 全局都没有 → 自己是新主控，可编辑 → ''
  const peerHasView = items.value.some(
    (r) => r.uid !== row.uid && rowKindOf(r) === 'custom' && pathBase(r.path) === base && (r.component || '').trim(),
  )
  const menuKnows = !!menuStore.nodeByPath[base] || !!EXACT_PATH_VIEWS[base]
  const isFirstHere = items.value.find(
    (r) => rowKindOf(r) === 'custom' && pathBase(r.path) === base,
  )?.uid === row.uid
  // ★ "本组自己定的"的唯一判据：值是**这次输入前就存在本行上**的（不是刚从平台表补的）。
  //   刚补进来的值一定来自别处（别组 / 菜单 / 白名单），不该让本组就地当主控。
  const hadOwnBefore = !!enteredWithValue.value.get(row.uid)
  const borrowed = info.found && (!isFirstHere || peerHasView || menuKnows || !hadOwnBefore)
  row.componentSource = borrowed ? 'global' : ''

  // 只有**本组主控**的改动才写平台表（主控 = 本组第一行，且值不是借来的）。
  // 跟随者只是被动同步，不能反过来覆盖全局答案。
  if (!row.componentSource) {
    setPlatformView(base, row.component, row.uid)
  } else {
    propagateGroupView(base, row.uid, row.component)
  }
}

/**
 * 用户在视图下拉里选了一张视图（`el-select` 的 `change`）。
 *
 * 这一行就是该路径的**基准**（能点开下拉说明它没被锁定），选了之后：
 * 同一路径的其它行必须**立刻跟着变**，否则保存后同一路径会出现多张视图。
 */
function onViewPicked(row: EditRow, value: string): void {
  const comp = (value || '').trim()
  row.component = comp
  // 用户主动选的 → 这张页面的视图由本组"定下来"了，不再是跨组借来的
  row.componentSource = ''
  // ★ 走统一出口：写平台视图表 + 同步本组其它行 + 同步其它组缓存。
  //   这样别的顶栏组里同基础路径的项，下次打开（甚至此刻已缓存的）都是新值。
  setPlatformView(pathBase(row.path), comp, row.uid)
}

/**
 * 把基准视图同步给同组「同路径」的其它行（**动态联动**）。
 *
 * 场景：`/test` 建了 3 个项，第 1 个把视图从 A 改成 B —— 另外两个必须立刻变 B，
 * 否则保存后会出现「同一路径、三张视图」的自相矛盾状态。
 *
 * `sourceUid` 那一行不动（它是基准本身）；路径为空（分组节点）不参与。
 */
function propagateGroupView(base: string, sourceUid: string, component: string): void {
  if (!base) return
  items.value.forEach((row) => {
    if (row.uid === sourceUid) return
    if (rowKindOf(row) !== 'custom') return
    if (pathBase(row.path) !== base) return
    // 跟随基准：基准为空时它们也留空（一起回到「未选」）
    row.component = component
    // 不清 `componentSource`：被联动的行如果本来就是跨组借来的，仍然是只读跟随，
    // 不能因为这次同步就变成"本组自己定的"。
  })
}

/**
 * 打开弹窗时的视图对齐（**只补不删 + 组内归一**）：
 *
 *  · 行里已经有 `component` → 原样保留（那是用户自己选的，路由匹配不到页面也不能清）；
 *  · 行里没有 `component`，但路径已有视图（菜单 / 白名单 / **本组其它项**）→ 补上；
 *  · 最后再跑一遍**组内归一**：同一路径若出现多个不同视图，以**第一条**为准，其余跟随
 *    （历史脏数据 / 手工改库都可能造成这种不一致，打开时顺手纠正成"同一页面一张视图"）。
 */
function syncViewOnOpen(): void {
  // ── 第 -1 步：记下每行**原本**有没有视图值 ──
  // 后面判断"值是本组自己的还是刚从平台表补进来的"全靠这份快照。
  // 必须在任何对齐动作之前拍，否则全被补成有值，就分不清来源了。
  enteredWithValue.value = new Map(
    items.value
      .filter((row) => rowKindOf(row) === 'custom')
      .map((row) => [row.uid, !!(row.component || '').trim()] as [string, boolean]),
  )

  // ── 第 0 步：重建**全平台视图表** ──
  // 扫描**所有**顶栏组（当前组用 items，别组用 allTopbars 缓存），把每个基础路径
  // 已经确定的视图收进 `platformViews`。之后所有组、所有行都读这一份，天然一致。
  //
  // 取值优先级（同一路径多组都有值时，谁说了算）：
  //   1. 菜单表 / 白名单 —— 页面自身的定义最权威；
  //   2. **当前编辑组** —— 用户正在看的这份配置；
  //   3. 其它组 —— 按 allTopbars 顺序，取第一个有值的。
  platformViews.value = new Map()

  const collect = (base: string, comp: string, weight: number) => {
    if (!base || !comp) return
    const prev = platformViews.value.get(base)
    // 权重大的赢；同权重保留先到的（顺序即优先级）
    if (prev === undefined || weight > (platformWeight.value.get(base) ?? -1)) {
      platformViews.value.set(base, comp)
      platformWeight.value.set(base, weight)
    }
  }
  platformWeight.value = new Map()

  // 1) 菜单表 + 白名单（最高优先）
  items.value.forEach((row) => {
    const base = pathBase(row.path)
    if (!base) return
    const node = menuStore.nodeByPath[base]
    if (node?.component) collect(base, node.component, 100)
    const inferred = EXACT_PATH_VIEWS[base]
    if (inferred) collect(base, inferred, 100)
  })

  // 2) 当前编辑组（次高）
  items.value.forEach((row) => {
    if (rowKindOf(row) !== 'custom') return
    collect(pathBase(row.path), (row.component || '').trim(), 50)
  })

  // 3) 其它顶栏组
  for (const bar of props.allTopbars || []) {
    if (props.topbar && bar.id === props.topbar.id) continue
    const walk = (nodes: TopbarItem[]) => {
      for (const node of nodes) {
        if (node.path) collect(pathBase(node.path), (node.component || '').trim(), 10)
        if (node.children?.length) walk(node.children)
      }
    }
    walk(bar.items || [])
  }

  // ── 第 1 步：用平台视图对齐当前组的每一行 ──
  const seenBase = new Set<string>()
  items.value.forEach((row) => {
    if (rowKindOf(row) !== 'custom') return
    const base = pathBase(row.path)
    if (!base) return
    const platform = platformViewOf(base)
    if (!platform.found) return

    const own = (row.component || '').trim()
    const isFirst = !seenBase.has(base)
    seenBase.add(base)
    row.component = platform.component

    // 来源标记只影响"能不能编辑"（`viewLocked` 读它）：
    //   · 本组该路径的**第一行** = 主控，可编辑（改视图的唯一入口）→ ''；
    //   · 其余行 = 跟随者，只读 → 'global'（复用该标记表示"非主控、只读跟随"）。
    //   · 第一行但值原本为空（本次刚从平台表补进来）→ 也算"借来的"，
    //     标记 'global'，等用户在本组主动选一次才转为本组主控。
    if (isFirst) row.componentSource = own ? '' : 'global'
    else if (own !== platform.component) row.componentSource = 'global'
  })
}

const formRef = ref<FormInstance>()
const saving = ref(false)

/** 排序已从表单移除（顶栏组按创建时间排）；关联菜单项是多选（1:n） */
const form = reactive<{ name: string; code: string; description: string; menuIds: string[] }>({
  name: '',
  code: '',
  description: '',
  menuIds: [],
})

const rules: FormRules = {
  name: [{ required: true, message: '请输入顶栏组名称', trigger: 'blur' }],
  code: [
    { required: true, message: '请输入顶栏组编码', trigger: 'blur' },
    { pattern: /^[a-z][a-z0-9-]{2,63}$/, message: '小写字母开头，可含数字与中划线', trigger: 'blur' },
  ],
}

/** 编辑期用扁平结构 + parentUid 表示层级，提交时再组装成嵌套 */
interface EditRow {
  uid: string
  parentUid: string
  /** 已有导航项的 id（系统内置项必须带回，后端靠它识别「不可改的那几条」） */
  id?: string
  /**
   * 菜单项类型：true=系统菜单项、false=自定义菜单项、undefined=类型缺失（识别异常）。
   * 判定加子菜单时 undefined 按系统菜单项处理（fail-closed），不默认当成自定义。
   */
  isSystem?: boolean
  title: string
  path: string
  icon: string
  /** 视图标识：该项指向页面的渲染视图；空 = 继承目标菜单的 component */
  component: string
  /**
   * 视图值的**来源**（前端内部状态，不提交）：
   *  · `''`（默认）—— 库里原有的值，或用户在本弹窗里主动选的 → 本组可编辑（主控）；
   *  · `'global'` —— 从**其它顶栏组**借来的（本组这条路径还没定过视图）→ 只读跟随。
   *
   * 为什么需要这个标记：跨组继承时值会被 `syncViewOnOpen` 写进 `component`，
   * 之后光看 `component` 非空就分不清"本组定的"还是"借来的"，会被误判成可编辑。
   */
  componentSource?: 'global' | ''
  /** 展示用的层级与同级序号：直接写回同一批对象，避免「拷贝对象」导致 v-model 改不动模型 */
  depth: number
  orderLabel: string
}

const items = ref<EditRow[]>([])
let uidSeed = 0
const nextUid = () => `r${Date.now()}_${uidSeed++}`

/** 表格行：与 items 中的对象是同一引用（不是副本），所以表格里改标题/路径能直接写回模型 */
const flatRows = ref<EditRow[]>([])

function rebuildRows() {
  const out: EditRow[] = []
  const walk = (parentUid: string, depth: number) => {
    const siblings = items.value.filter((row) => row.parentUid === parentUid)
    siblings.forEach((row, index) => {
      row.depth = depth
      row.orderLabel = `${index + 1}`
      out.push(row)
      walk(row.uid, depth + 1)
    })
  }
  walk('', 0)
  flatRows.value = out
}

const maxDepth = computed(() =>
  flatRows.value.length ? Math.max(...flatRows.value.map((r) => r.depth + 1)) : 0,
)

function hasChild(uid: string) {
  return items.value.some((row) => row.parentUid === uid)
}

/**
 * 菜单项的三类判定（**唯一依据：项类型 + 是否节点**，与它挂在哪个组无关）：
 *
 * | kind          | 判定依据                                       | 能否加子菜单 |
 * |---------------|------------------------------------------------|--------------|
 * | `system-node` | `isSystem === true` 且路径留空（节点）          | ✅ 允许 |
 * | `custom`      | `isSystem === false`（自定义菜单项，含叶子）    | ✅ 允许 |
 * | `system-leaf` | `isSystem === true` 且路径非空（系统菜单项）    | ❌ 禁止 |
 * | `unknown`     | `isSystem` 缺失 / 非布尔（类型识别异常）        | ❌ 禁止（fail-closed，按系统菜单项处理） |
 *
 * 「节点」只看路径是否留空：有路径就是可跳转的叶子，路径空就是可展开的分组容器。
 * 判定每次渲染实时计算，不缓存 —— 清空/填上路径、组切换后按钮状态立即重判。
 */
type RowKind = 'system-node' | 'system-leaf' | 'custom' | 'unknown'

function rowKindOf(row: EditRow): RowKind {
  const isNode = !row.path.trim()
  if (row.isSystem === false) return 'custom'
  if (row.isSystem === true) return isNode ? 'system-node' : 'system-leaf'
  // 类型缺失 / 识别异常：按系统菜单项处理，宁可少给入口也不放开
  return 'unknown'
}

/**
 * 能否给这一行「添加子菜单」：
 *  1. **层级深度**：最多三级，已在第三级（depth >= 2）不能再加（对所有类型一致）；
 *  2. **项类型**：系统节点 / 自定义 → 允许；系统菜单项 / 类型未识别 → 禁止。
 *
 * 与后端 `menus.services._assert_child_rules` 同一口径：
 * 界面禁用只是第一道，接口会再按库里的 `is_system` 拦一次。
 */
function canAddChild(row: EditRow) {
  if (row.depth >= 2) return false
  const kind = rowKindOf(row)
  return kind === 'system-node' || kind === 'custom'
}

/** 禁用原因（tooltip / 点击兜底提示共用同一段文案，避免两处说法不一致） */
function addChildTip(row: EditRow) {
  if (row.depth >= 2) {
    return '顶栏组最多三级，当前项已在第三级，不能再加子菜单'
  }
  const kind = rowKindOf(row)
  if (kind === 'system-leaf') {
    return '系统菜单项不支持添加子菜单；如需扩展，请在系统节点或自定义菜单项下添加'
  }
  if (kind === 'unknown') {
    return '该菜单项的类型未识别（类型字段缺失），已按系统菜单项处理，暂不支持添加子菜单'
  }
  return '添加子菜单'
}

function flatten(nodes: TopbarItem[], parentUid: string) {
  nodes.forEach((node) => {
    const uid = nextUid()
    items.value.push({
      uid,
      parentUid,
      id: node.id,
      // 保留原始三态：undefined 交给 rowKindOf 判为「未识别」，不能强行折成 false
      isSystem: node.isSystem,
      title: node.title,
      path: node.path || '',
      icon: node.icon || '',
      component: node.component || '',
      // 库里带回来的值默认算「本组自己定的」，跨组借用的会在 syncViewOnOpen 里打标记
      componentSource: '',
      depth: 0,
      orderLabel: '',
    })
    if (node.children?.length) flatten(node.children, uid)
  })
}

watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    form.name = props.topbar?.name || ''
    form.code = props.topbar?.code || ''
    form.description = props.topbar?.description || ''
    form.menuIds = [...(props.topbar?.menuIds || [])]
    items.value = []
    uidSeed = 0
    flatten(props.topbar?.items || [], '')
    rebuildRows()
    // 打开即**对齐视图**（只补不删 + 组内归一）：已有视图保持原样，缺的按已有信息补，
    // 同一路径出现多个不同视图时以第一条为基准。
    // 这里**不能**逐行调 `syncViewFromPath` —— 它会把「自定义路径 + 已有视图」的行清空。
    syncViewOnOpen()
  },
)

function addRoot() {
  items.value.push({
    uid: nextUid(),
    parentUid: '',
    isSystem: false,
    title: '',
    path: '',
    icon: '',
    component: '',
    componentSource: '',
    depth: 0,
    orderLabel: '',
  })
  rebuildRows()
}

/** 子项插到该行所有后代之后，保证列表顺序直观 */
function addChild(row: EditRow) {
  // 兜底：按钮已经禁用，这里再判一次（键盘/脚本等非点击入口也能拿到明确提示）
  if (!canAddChild(row)) {
    ElMessage.warning(addChildTip(row))
    return
  }

  // 自定义菜单项：即使原来是叶子（有路径）也允许加子级 —— 加完它就是节点，
  // 路径自动清空（有子级的节点点击只展开、不跳转），否则就成了「既跳转又展开」的矛盾结构
  if (rowKindOf(row) === 'custom' && row.path.trim()) {
    row.path = ''
    ElMessage.info(`「${row.title || '未命名导航项'}」已转为节点，路径已自动清空（有子级的节点不跳转）`)
  }

  const newRow: EditRow = {
    uid: nextUid(),
    parentUid: row.uid,
    // 在系统项下新建的子项，自己也是「自定义」
    isSystem: false,
    title: '',
    path: '',
    icon: '',
    component: '',
    componentSource: '',
    depth: row.depth + 1,
    orderLabel: '',
  }
  const lastDescendant = lastIndexOfSubtree(row.uid)
  items.value.splice(lastDescendant + 1, 0, newRow)
  rebuildRows()
}

function lastIndexOfSubtree(uid: string): number {
  let last = items.value.findIndex((item) => item.uid === uid)
  items.value.forEach((item, index) => {
    if (item.uid === uid) return
    if (index > last && item.parentUid === uid) last = Math.max(last, index)
  })
  // 递归找更深的后代
  let changed = true
  while (changed) {
    changed = false
    items.value.forEach((item, index) => {
      if (index <= last) return
      if (last >= 0 && items.value[last]?.uid === item.parentUid) {
        last = index
        changed = true
      }
    })
  }
  return last
}

function collectDescendants(uid: string): string[] {
  const result: string[] = []
  const stack = [uid]
  while (stack.length) {
    const current = stack.pop() as string
    items.value.forEach((item) => {
      if (item.parentUid === current) {
        result.push(item.uid)
        stack.push(item.uid)
      }
    })
  }
  return result
}

function remove(row: EditRow) {
  const doomed = new Set([row.uid, ...collectDescendants(row.uid)])
  items.value = items.value.filter((item) => !doomed.has(item.uid))
  rebuildRows()
}

/** 只允许在同级兄弟之间移动 */
function siblingsOf(parentUid: string) {
  return items.value.filter((item) => item.parentUid === parentUid)
}

function canMove(row: EditRow, offset: number) {
  const siblings = siblingsOf(row.parentUid)
  const index = siblings.findIndex((item) => item.uid === row.uid)
  return index >= 0 && index + offset >= 0 && index + offset < siblings.length
}

function move(row: EditRow, offset: number) {
  const siblings = siblingsOf(row.parentUid)
  const index = siblings.findIndex((item) => item.uid === row.uid)
  const target = siblings[index + offset]
  if (!target) return
  const a = items.value.findIndex((item) => item.uid === row.uid)
  const b = items.value.findIndex((item) => item.uid === target.uid)
  if (a < 0 || b < 0) return
  ;[items.value[a], items.value[b]] = [items.value[b], items.value[a]]
  rebuildRows()
}

function buildTree(parentUid: string): any[] {
  return items.value
    .filter((row) => row.parentUid === parentUid)
    .map((row) => {
      const children = buildTree(row.uid)
      // 已有项把 id 带回去：后端据此认出「系统内置项」并原地保留（id 稳定、不可改）
      //
      // 视图以**行上的值**为准：它已经由「打开对齐 + 改路径联动 + 选值联动」维护成
      // 「同一路径同一视图」，提交时不需要再按路径重新解析（重新解析反而可能因为
      // 基准项排在自己后面而取到不同的值）。分组节点不跳转，视图置空。
      const component = children.length ? '' : row.component || ''
      const node: any = {
        title: row.title,
        path: row.path,
        icon: row.icon,
        component,
      }
      if (row.id) node.id = row.id
      if (children.length) node.children = children
      return node
    })
}

async function submit() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  const invalid = flatRows.value.find((row) => {
    if (!row.title.trim()) return true
    // 叶子节点必须有路径；有子项的分组节点可以为空
    return !hasChild(row.uid) && !row.path.trim()
  })
  if (invalid) {
    ElMessage.warning('每个导航项都要有标题；没有子项的导航项必须填写路径')
    return
  }

  // 有子菜单的节点不能同时填路径：既跳转又展开是矛盾结构，后端同样会拒
  const groupWithPath = flatRows.value.find((row) => hasChild(row.uid) && row.path.trim())
  if (groupWithPath) {
    ElMessage.warning(
      `「${groupWithPath.title || '未命名导航项'}」已有子菜单，请清空它的路径（有子级的节点不跳转）`,
    )
    return
  }

  saving.value = true
  try {
    const payload = {
      name: form.name.trim(),
      code: form.code.trim(),
      description: form.description,
      menuIds: form.menuIds,
      items: buildTree(''),
    }
    let res
    if (props.systemBar && props.topbar) {
      // 系统组的组属性由 seed 维护（接口会 403），这里只保存导航项；
      // 系统内置项由后端按 id 识别并原样保留，新加的都是自定义项
      res = await saveTopbarItems(props.topbar.id, payload.items)
    } else {
      res = props.topbar
        ? await updateTopbar(props.topbar.id, { ...payload, code: props.topbar.code })
        : await createTopbar(payload)
    }
    if (res.code !== 200) {
      ElMessage.error(res.msg || '保存失败')
      return
    }
    ElMessage.success(
      props.systemBar ? '导航项已保存' : props.topbar ? '顶栏组已更新' : '顶栏组已创建',
    )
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
/* 图标选择：选项与选中态都渲染真实图标预览（图标 + 名称），不再是纯文本 */
.icon-pick {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  vertical-align: middle;
}

.icon-pick .el-icon {
  font-size: 15px;
  color: var(--el-text-color-regular);
}

.icon-name {
  font-size: 12px;
}

/* 视图标识列：分组节点显示「—」；页面项是可选择的视图（注册表 key） */
.view-cell {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: middle;
  font-family: ui-monospace, Consolas, 'Courier New', monospace;
  font-size: 12px;
  color: var(--el-text-color-regular);
}

.view-cell.muted {
  color: var(--el-text-color-placeholder);
}

/* 系统菜单项：视图固定只读（不是输入控件，也没有下拉箭头） */
.view-cell.locked {
  color: var(--el-text-color-secondary);
  cursor: not-allowed;
}

.view-select {
  width: 100%;
}

/* 下拉选项：key 用等宽字体，后面跟中文说明 */
.view-option {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
}

.view-key {
  font-family: ui-monospace, Consolas, 'Courier New', monospace;
  font-size: 12px;
  color: var(--el-text-color-primary);
}

.view-text {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.btn-wrap {
  display: inline-flex;
  vertical-align: middle;
}

/* 禁用的「加子菜单」按钮：保留可点击的 tooltip 命中区，但视觉上明确置灰 */
.child-btn :deep(.el-button.is-disabled) {
  color: var(--el-text-color-placeholder);
  cursor: not-allowed;
}

.row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.field-tip {
  font-size: 11px;
  color: #94a3b8;
  margin-top: 2px;
  line-height: 1.5;
}

.tip {
  margin-bottom: 10px;
}

.section-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 4px 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--erp-text);
}

.section-title .text-muted {
  font-weight: 400;
  font-size: 11px;
}

.add-btn {
  margin-left: auto;
}

.opt-taken {
  float: right;
  font-size: 11px;
  color: #94a3b8;
}

.level-cell {
  display: flex;
  align-items: center;
  gap: 6px;
}

.level-badge {
  display: inline-block;
  min-width: 26px;
  padding: 0 6px;
  border-radius: 4px;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 11px;
  line-height: 18px;
  text-align: center;
}

.order-text {
  font-size: 11px;
  color: #94a3b8;
}
</style>
