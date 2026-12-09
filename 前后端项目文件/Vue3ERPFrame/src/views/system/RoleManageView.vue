<template>
  <div class="page">
    <div class="panel">
      <div class="panel-head">
        <div class="head-main">
          <div class="title-row">
            <h2 class="page-title">角色管理</h2>
            <!-- 角色是企业级配置：明确当前在维护哪家企业的角色 -->
            <el-tag size="small" effect="plain">{{ enterpriseId || '未绑定企业' }}</el-tag>
          </div>
          <p class="page-subtitle">
            角色用于标识岗位 / 身份，<strong>不参与菜单鉴权</strong>；仅当前企业的角色可见，切换企业后自动刷新
          </p>
        </div>
        <div class="head-actions toolbar-right">
          <el-input
            v-model="keyword"
            placeholder="搜索角色名称 / 编码"
            :prefix-icon="Search"
            clearable
            style="width: 220px"
            @keyup.enter="search"
            @clear="search"
          />
          <el-button :icon="Refresh" :loading="loading" @click="search">刷新</el-button>
          <el-tooltip :content="denyTip('add', actions)" :disabled="actions.add" placement="top">
            <span class="btn-wrap">
              <el-button type="primary" :icon="Plus" :disabled="!actions.add" @click="openCreate">
                新增角色
              </el-button>
            </span>
          </el-tooltip>
        </div>
      </div>

      <div class="panel-body">
      <!-- 权限项：与角色同源同表，但这里是只读的，明确「它们不是角色」 -->
      <div class="perm-strip">
        <span class="perm-label">权限项</span>
        <el-tag v-for="item in permissions" :key="item.id" type="warning" effect="plain">
          {{ item.name }}
        </el-tag>
        <span class="perm-hint">
          系统内置（与角色同一数据源，<code>kind=permission</code>），决定能否进入「系统管理」，不在此维护
        </span>
      </div>

      <el-table
        :data="pagedRows"
        v-loading="loading"
        row-key="id"
        :empty-text="emptyText"
      >
        <el-table-column label="角色名称" min-width="160">
          <template #default="{ row }">
            <div class="name-cell">
              <el-icon class="icon"><Avatar /></el-icon>
              <span class="name">{{ row.name }}</span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="编码" width="150">
          <template #default="{ row }">
            <span class="mono code">{{ row.code }}</span>
          </template>
        </el-table-column>

        <el-table-column label="说明" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.description" class="sub">{{ row.description }}</span>
            <span v-else class="text-muted">—</span>
          </template>
        </el-table-column>

        <el-table-column label="使用人数" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.userCount ? 'success' : 'info'" effect="plain">{{ row.userCount || 0 }}</el-tag>
          </template>
        </el-table-column>

        <el-table-column label="可见菜单" width="100">
          <template #default="{ row }">
            <!-- all=不限制；custom 才按绑定过滤（0 项表示一个都不给看，标红提醒） -->
            <template v-if="row.menuScope === 'custom'">
              <el-tag :type="row.menuCount ? 'success' : 'danger'" effect="plain">
                {{ row.menuCount || 0 }} 项
              </el-tag>
            </template>
            <span v-else class="text-muted">不限</span>
          </template>
        </el-table-column>

        <el-table-column label="创建时间" width="172">
          <template #default="{ row }">
            <span class="sub">{{ row.createdAt || '—' }}</span>
          </template>
        </el-table-column>

        <el-table-column label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-tooltip :content="denyTip('edit', actions)" :disabled="actions.edit" placement="top">
                <span class="btn-wrap">
                  <el-button link type="primary" :disabled="!actions.edit" @click="openEdit(row)">
                    编辑
                  </el-button>
                </span>
              </el-tooltip>
              <el-tooltip :content="denyTip('delete', actions)" :disabled="actions.delete" placement="top">
                <span class="btn-wrap">
                  <el-button link type="danger" :disabled="!actions.delete" @click="remove(row)">
                    删除
                  </el-button>
                </span>
              </el-tooltip>
            </div>
          </template>
        </el-table-column>
      </el-table>

      <!-- 分页：一屏放得下时整块隐藏，避免空控件占位；翻页只切切片，搜索条件不参与重置 -->
      <div v-if="showPager" class="pager">
        <span class="pager-info">第 {{ page }} / {{ pageCount }} 页</span>
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="PAGE_SIZES"
          layout="total, sizes, prev, pager, next"
          background
          @size-change="onSizeChange"
        />
      </div>
      </div>
    </div>

    <!-- 新增 / 编辑角色：抽屉形式（与用户/企业新增保持一致） -->
    <el-drawer
      v-model="drawerVisible"
      :title="editing ? '编辑角色' : '新增角色'"
      size="660px"
      destroy-on-close
    >
      <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
        <div class="drawer-form-grid">
          <el-form-item label="角色名称" prop="name">
            <el-input v-model="form.name" placeholder="例如：财务主管" maxlength="32" show-word-limit />
          </el-form-item>

          <el-form-item label="角色编码" prop="code">
            <!-- 编辑同样可改：编码只用于标识，改完不影响已绑定该角色的用户/菜单 -->
            <el-input
              v-model="form.code"
              placeholder="3-40 位小写字母/数字/下划线，可不含字母"
              maxlength="40"
            />
            <div class="field-tip">
              {{ editing
                ? '编码在当前企业内唯一，可修改；已绑定该角色的用户与菜单配置不受影响'
                : '不填由系统自动生成（role_xxxxxxxx）；编码在企业内唯一，可纯数字' }}
            </div>
          </el-form-item>

          <el-form-item label="创建日期">
            <!-- 建档信息：打开抽屉即填当前系统时间，锁死不可改 -->
            <el-input :model-value="form.createdAt" disabled placeholder="自动取当前系统时间" />
            <div class="field-tip">自动取当前系统时间，建档后不可修改</div>
          </el-form-item>

          <el-form-item label="说明" prop="description" class="span-2">
            <el-input
              v-model="form.description"
              type="textarea"
              :rows="2"
              maxlength="255"
              show-word-limit
              placeholder="这个角色负责什么，便于他人识别"
            />
          </el-form-item>

          <!-- 可见范围：显式两档，避免「0 条绑定」到底是「不限制」还是「都不给看」说不清 -->
          <el-form-item label="可见范围" class="span-2">
            <el-radio-group v-model="form.menuScope" @change="onScopeChange" class="scope-radios">
              <el-radio value="all">不限制（{{ allScopeLabel }}）</el-radio>
              <el-radio value="custom">指定菜单项</el-radio>
            </el-radio-group>
            <div class="field-tip">
              仅作用于<strong>普通用户</strong>；超级管理员与管理员始终可见完整菜单。
              「仅管理员可见」的菜单不会出现在候选里，普通用户也永远看不到它们。
            </div>
          </el-form-item>

          <!--
            可见菜单项：层级复选树（父分组 → 子菜单，支持整组勾选）。
            候选只含「非管理员可见」的叶子；分组节点只是容器，提交时只取叶子 id。
          -->
          <el-form-item v-if="form.menuScope === 'custom'" label="可见菜单项" class="span-2">
            <div class="menu-panel">
              <div class="menu-panel-head">
                <div class="menu-panel-title">
                  <el-icon><Grid /></el-icon>
                  <span>选择该角色可见的菜单项</span>
                  <el-tag size="small" type="primary" effect="plain">已选 {{ form.menuIds.length }} 项</el-tag>
                </div>
                <span class="menu-panel-lock">
                  <el-icon><Lock /></el-icon>
                  首页 / 个人中心 固定可见
                </span>
              </div>

              <!-- 层级树：勾父级 = 整组选中（父子联动）；固定可见项置灰不可取消 -->
              <el-tree
                ref="menuTreeRef"
                :data="menuTree"
                node-key="id"
                show-checkbox
                default-expand-all
                :expand-on-click-node="false"
                :props="TREE_PROPS"
                class="menu-tree"
                data-role="menu-tree"
                @check="onTreeCheck"
              >
                <template #default="{ data }">
                  <span class="menu-tree-node">
                    <span class="menu-tree-name" :class="{ 'is-group': data.isGroup }">{{ data.label }}</span>
                    <span v-if="data.isGroup" class="menu-tree-badge">分组</span>
                    <span v-else-if="data.path" class="menu-tree-path">{{ data.path }}</span>
                    <el-icon v-if="data.alwaysVisible" class="menu-tree-lock"><Lock /></el-icon>
                  </span>
                </template>
              </el-tree>

              <div class="menu-panel-tools">
                <span class="menu-panel-total">共 {{ menuOptions.length }} 个候选菜单项</span>
                <span class="menu-panel-actions">
                  <el-button link type="primary" :disabled="!menuOptions.length" @click="selectAllMenus">
                    全选
                  </el-button>
                  <el-button link :disabled="!menuOptions.length" @click="clearMenus">清空</el-button>
                </span>
              </div>

              <!--
                顶栏项可见范围：只在「已选模块启用了顶栏」时出现。
                组内列出全部导航项：**默认项**（模块落地页，如「智能体」「个人文件」）默认勾选、
                置灰不可取消；其余项各自独立勾选，互不联动。
                文件管理的四个入口都是 /files，靠完整路径（含 ?scope=）区分。
              -->
              <div v-if="topbarGroups.length" class="topbar-scope">
                <div v-for="group in topbarGroups" :key="group.topbarId" class="topbar-scope-group">
                  <div class="topbar-scope-head">
                    <span class="topbar-scope-title">{{ group.menuName }} · {{ group.topbarName }}</span>
                    <span class="topbar-scope-tip">默认项固定可见</span>
                  </div>
                  <el-checkbox-group
                    :model-value="form.topbarItems[group.topbarId] || []"
                    class="topbar-scope-items"
                    @change="(values) => setTopbarGroup(group.topbarId, values)"
                  >
                    <el-checkbox
                      v-for="item in group.items"
                      :key="item.path"
                      :value="item.path"
                      :disabled="item.locked || item.exempt"
                    >
                      {{ item.title }}
                    </el-checkbox>
                  </el-checkbox-group>
                </div>
              </div>

              <div class="field-tip">
                勾选父级分组会整组选中；侧边栏按所选菜单过滤，父级分组会自动补全。
                候选只包含「非管理员可见」的菜单；首页与个人中心固定可见，不随此处增减。
              </div>
            </div>
          </el-form-item>
          <!--
            操作权限：按「可见范围」逐项配置。
            抽屉里只放一个入口 + 结果回显，真正的勾选在弹窗里做（按可见范围动态生成）。
          -->
          <el-form-item label="操作权限" class="span-2">
            <div class="action-panel">
              <div class="action-panel-head">
                <el-button
                  type="primary"
                  plain
                  :icon="Setting"
                  data-role="action-config"
                  @click="openActionDialog"
                >
                  配置操作权限
                </el-button>
                <span class="action-panel-count">
                  <template v-if="actionSummary.scoped">
                    已配置 <b>{{ actionSummary.rows }}</b> 项 · 共
                    <b>{{ actionSummary.total }}</b> 个权限位
                  </template>
                  <template v-else-if="form.actions.length">
                    未细分：全部可见菜单共用「{{ form.actions.map(actionShortLabel).join(' · ') }}」
                  </template>
                  <template v-else>尚未配置任何操作权限（只能查看）</template>
                </span>
              </div>

              <div v-if="actionSummary.scoped && actionSummary.items.length" class="action-chips">
                <span v-for="item in actionSummary.items" :key="item.key" class="action-chip">
                  <span class="action-chip-name">{{ item.label }}</span>
                  <span class="action-chip-actions">{{ item.actions }}</span>
                </span>
              </div>
              <div v-else class="action-empty">{{ actionEmptyHint }}</div>

              <div class="field-tip">
                选项跟着「可见范围」走：已选菜单项逐个列出，启用顶栏的模块还会列出它的顶栏菜单项。
                首页 / 个人中心不参与配置（对所有人默认开放，无需授权）。
                可以不勾任何项：保存后该角色只有查看权限，不能增删改 / 审核 / 反审核；仅对普通用户生效，管理员始终拥有全部权限。
              </div>
            </div>
          </el-form-item>
        </div>
      </el-form>

      <template #footer>
        <div class="drawer-footer">
          <el-button @click="drawerVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
        </div>
      </template>
    </el-drawer>

    <!--
      操作权限配置弹窗：选项由「可见范围」动态生成。
      弹窗内改的是草稿（draftActions），确认才写回表单；取消直接丢弃，不动原数据。
    -->
    <el-dialog
      v-model="actionDialogVisible"
      title="配置操作权限"
      width="min(720px, 94vw)"
      append-to-body
      destroy-on-close
      class="action-dialog"
    >
      <div class="action-dialog-tip">
        按「可见范围」逐项配置：启用顶栏的模块按它的顶栏菜单项展开，没有顶栏的模块直接列出该菜单项，
        两种场景用的是同一套勾选框。
      </div>

      <div class="action-dialog-toolbar">
        <span class="action-dialog-total">
          共 <b>{{ actionRows.length }}</b> 个菜单项 · 已选
          <b>{{ draftActionCount }}</b> 个权限位
        </span>
        <span class="action-dialog-actions">
          <el-button
            link
            type="primary"
            :disabled="!actionRows.length"
            data-role="action-all"
            @click="selectAllActions"
          >
            全选
          </el-button>
          <el-button
            link
            :disabled="!actionRows.length"
            data-role="action-none"
            @click="clearAllActions"
          >
            取消全选
          </el-button>
        </span>
      </div>

      <el-scrollbar max-height="52vh">
        <!-- 空状态：可见范围里没有可配置的菜单项 -->
        <div v-if="!actionRows.length" class="action-dialog-empty">
          <el-empty description="当前可见范围里没有可配置的菜单项" :image-size="72" />
          <div class="action-dialog-empty-tip">
            首页 / 个人中心默认对所有人开放，不参与权限配置。<br />
            请先在「可见范围」里选择「指定菜单项」并至少勾选一个其他菜单项，再回来配置操作权限。
          </div>
        </div>

        <template v-else>
          <!--
            统一列表：不再区分「侧边栏 / 顶栏」两套选择逻辑，所有行都是同一套勾选框。
            · 模块启用了顶栏 → 一个组框 + 组内每个顶栏菜单项一行；
            · 模块没有顶栏 → 该菜单项自己一行（不套组框）。
            行的勾选、全选/取消全选、保存与筛选行为两边完全一致。
          -->
          <div class="action-section">
            <div class="action-section-title">
              菜单项
              <span class="action-section-tip">
                共 {{ actionRows.length }} 项 · 启用顶栏的模块按顶栏菜单项展开
              </span>
              <span class="action-section-legend">每行勾选：增 / 删 / 改 / 审核 / 反审核</span>
            </div>
            <div
              v-for="group in actionGroups"
              :key="group.key"
              class="action-group"
              :class="{ boxed: group.boxed }"
            >
              <div v-if="group.boxed" class="action-group-title">{{ group.title }}</div>
              <div
                v-for="row in group.rows"
                :key="row.key"
                class="action-row"
                :data-key="row.key"
              >
                <div class="action-row-label">
                  <span class="action-row-name">{{ row.label }}</span>
                  <span class="action-row-path">{{ row.hint }}</span>
                </div>
                <el-checkbox-group v-model="draftActions[row.key]" size="small" class="action-row-checks">
                  <el-checkbox
                    v-for="option in ACTION_OPTIONS"
                    :key="option.value"
                    :value="option.value"
                    :disabled="row.locked"
                  >
                    {{ option.label }}
                  </el-checkbox>
                </el-checkbox-group>
              </div>
            </div>
          </div>
        </template>
      </el-scrollbar>

      <template #footer>
        <div class="drawer-footer">
          <el-button data-role="action-cancel" @click="actionDialogVisible = false">取消</el-button>
          <el-button type="primary" data-role="action-confirm" @click="confirmActions">确定</el-button>
        </div>
      </template>
    </el-dialog>

  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onActivated, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { Avatar, Grid, Lock, Plus, Refresh, Search, Setting } from '@element-plus/icons-vue'

import { createRole, deleteRole, fetchRoles, updateRole } from '@/api/role'
import { useMenuStore } from '@/stores/menu'
import { usePageActive } from '@/utils/pageActive'
import { useUserStore } from '@/stores/user'
import { nowText } from '@/utils/datetime'
import { actionShortLabel, denyTip, isActionExemptPath, resolveActions } from '@/utils/permissions'
import type { Role, RoleAction, RoleMenuOption, RoleTopbarOptionItem } from '@/types'

const userStore = useUserStore()
const menuStore = useMenuStore()
/** 本页是否在前台：pageActive 为 false 时不做后台补拉（见 utils/pageActive.ts） */
const pageActive = usePageActive()
/** 管理员及以上可维护角色（角色不参与鉴权，放开给他们是安全的） */
const canManage = computed(() => !!userStore.user?.canManage)
/** 增 / 删 / 改 / 审核 / 反审核：管理员恒真，普通用户看操作权限位（见 utils/permissions.ts） */
const actions = computed(() => resolveActions(userStore.user))
/** 当前企业编号：列表按它隔离，页头展示出来避免「看到的到底是谁的数据」这种疑问 */
const enterpriseId = computed(() => userStore.user?.enterpriseId || '')
/** 已加载的数据版本：与 menuStore.dataVersion 不一致说明切换过企业，需要重拉 */
const loadedVersion = ref(-1)
/** 已加载的菜单配置版本：菜单/顶栏改过（路径、增删项）就要重拉候选 */
const loadedMenuVersion = ref(-1)

const loading = ref(false)
const saving = ref(false)
const keyword = ref('')
/** 实际生效的搜索词：回车 / 清空时才更新，避免输入过程中空状态文案先跳 */
const appliedKeyword = ref('')
const rows = ref<Role[]>([])
const permissions = ref<Role[]>([])
/** 「可见菜单项」候选（可跳转的叶子菜单） */
const menuOptions = ref<RoleMenuOption[]>([])

/** 每页条数候选：与用户 / 员工列表保持同一口径 */
const PAGE_SIZES = [10, 20, 50]
/**
 * 分页只切「已过滤结果」的切片：
 * `rows` 始终是搜索命中的全部记录，`page / pageSize` 只决定渲染哪一段，
 * 所以翻页不会重新发请求，也不会把已设置的关键字丢掉。
 */
const page = ref(1)
const pageSize = ref(PAGE_SIZES[0])
/** 过滤后的总条数（不是当前页条数） */
const total = computed(() => rows.value.length)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
/** 当前页要渲染的行 */
const pagedRows = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return rows.value.slice(start, start + pageSize.value)
})
/** 一屏装得下就不显示分页控件（数据为空 / 很少时不留空壳） */
const showPager = computed(() => total.value > PAGE_SIZES[0])
/** 空状态文案跟随搜索条件，区分「还没建」与「没搜到」 */
const emptyText = computed(() =>
  appliedKeyword.value
    ? `没有找到与「${appliedKeyword.value}」匹配的角色`
    : '还没有自定义角色，点击右上角「新增角色」创建',
)

/** 页码越界（删到最后一页空了、或换了每页条数）收回到最后一页 */
function clampPage() {
  if (page.value > pageCount.value) page.value = pageCount.value
  if (page.value < 1) page.value = 1
}

/** 搜索 / 刷新：回到第一页再拉数据（关键字仍在 keyword 里，条件不会丢） */
function search() {
  page.value = 1
  load()
}

/** 换每页条数：回到第一页，避免停在已不存在的页码上 */
function onSizeChange() {
  page.value = 1
}

/** 「不限制」的括号文案：直接列出普通用户可见的菜单（候选即全部可见项） */
const allScopeLabel = computed(() => {
  const names = menuOptions.value.map((item) => item.name)
  if (!names.length) return '当前没有可分配给普通用户的菜单'
  const shown = names.slice(0, 8).join('、')
  const tail = names.length > 8 ? ` 等 ${names.length} 项` : ''
  return `普通用户可见：${shown}${tail}`
})

/** 可见菜单树节点：分组节点只作容器（不参与提交），叶子才是可绑定的菜单项 */
interface MenuTreeNode {
  id: string
  label: string
  path?: string
  isGroup: boolean
  alwaysVisible: boolean
  /** 固定可见项：复选框置灰，不可取消 */
  disabled?: boolean
  children?: MenuTreeNode[]
}

/** el-tree 字段映射：label / children 固定，disabled 用同名属性 */
const TREE_PROPS = { label: 'label', children: 'children', disabled: 'disabled' }

/** 固定可见的菜单 id（首页 / 个人中心）：勾选后置灰，不能取消 */
const lockedIds = computed(() =>
  menuOptions.value.filter((item) => item.alwaysVisible).map((item) => item.id),
)

/**
 * 把扁平候选还原成**层级树**。
 *
 * 后端候选只有叶子（分组不入库，勾了会变成点不开的空目录），但每条都带
 * `ancestorIds / ancestorNames`（从根到父），据此补出分组容器：
 *  - 分组节点可勾选 → 整组选中（el-tree 父子联动），提交时只取叶子；
 *  - 固定可见项（首页 / 个人中心）disabled，不可取消；
 *  - 候选本身已在后端过滤掉「仅管理员可见」，这里不再重复过滤。
 */
const menuTree = computed<MenuTreeNode[]>(() => {
  const nodes = new Map<string, MenuTreeNode>()
  const parentOf = new Map<string, string>()

  menuOptions.value.forEach((item) => {
    const chainIds = item.ancestorIds || []
    const chainNames = item.ancestorNames || []
    chainIds.forEach((id, index) => {
      if (!nodes.has(id)) {
        nodes.set(id, {
          id,
          label: chainNames[index] || '未命名分组',
          isGroup: true,
          alwaysVisible: false,
          children: [],
        })
      }
      if (!parentOf.has(id)) parentOf.set(id, index > 0 ? chainIds[index - 1] : '')
    })

    nodes.set(item.id, {
      id: item.id,
      label: item.name,
      path: item.path,
      isGroup: false,
      alwaysVisible: item.alwaysVisible,
      disabled: item.alwaysVisible,
      children: [],
    })
    parentOf.set(item.id, chainIds[chainIds.length - 1] || '')
  })

  const roots: MenuTreeNode[] = []
  nodes.forEach((node) => {
    const parentId = parentOf.get(node.id) || ''
    const parent = parentId ? nodes.get(parentId) : undefined
    if (parent) parent.children!.push(node)
    else roots.push(node)
  })
  return roots
})

/** 模块 id → 候选（拿它绑的顶栏组与组内可跳转项） */
const optionById = computed(() => {
  const map: Record<string, RoleMenuOption> = {}
  menuOptions.value.forEach((item) => {
    map[item.id] = item
  })
  return map
})

/**
 * 某模块的「默认顶栏项」：**后端算好的完整路径**（模块自己的路由在组内 → 否则组首项）。
 *
 * 两个要点：
 *  1. 用**完整路径**（含 `?scope=`）比较：文件管理的几个作用域都是 `/files`，
 *     只比路径会把「行政文件」也当成默认项锁死；
 *  2. 默认项一律「默认勾选 + 置灰不可取消」（与「智能体」同款）：
 *     恒定项（个人文件）也在列，只是保存时后端不进权限记录。
 */
function defaultTopbarPath(option: RoleMenuOption): string {
  const items = option.topbarItems || []
  if (!items.length) return ''
  const livePath = menuStore.nodeById[option.id]?.path || option.path || ''
  const candidate = option.topbarDefaultPath ?? livePath
  if (candidate && items.some((item) => item.path === candidate)) return candidate
  // 模块配的默认路由不在组内（历史脏数据）：与后端一致，锁组首项
  return items[0].path
}

interface TopbarScopeGroup {
  topbarId: string
  topbarName: string
  menuName: string
  /** 固定可见（置灰不可取消）的默认项 */
  defaultPath: string
  items: RoleTopbarOptionItem[]
}

/**
 * 「顶栏项可见范围」的组：只看**已选模块里启用了顶栏**的项。
 * 多个模块共享同一顶栏组时只出现一次（页面级权限/可见性本就共享）。
 *
 * 组内列出**全部导航项**，默认项（模块落地页，如「智能体」「个人文件」）
 * 默认勾选并置灰不可取消，其余项各自独立勾选 —— 勾一个不会带动别的
 * （按完整路径区分，不是按页面路径）。所有模块共用这一套渲染，没有特例分支。
 */
const topbarGroups = computed<TopbarScopeGroup[]>(() => {
  const groups: TopbarScopeGroup[] = []
  const seen = new Set<string>()
  form.menuIds.forEach((id) => {
    const option = optionById.value[id]
    if (!option?.topbarId || !option.topbarItems?.length) return
    if (seen.has(option.topbarId)) return
    seen.add(option.topbarId)
    groups.push({
      topbarId: option.topbarId,
      topbarName: option.topbarName || '',
      menuName: option.name,
      defaultPath: defaultTopbarPath(option),
      items: option.topbarItems,
    })
  })
  return groups
})

/**
 * 补齐默认项 + 清掉无效组。
 *
 * 默认规则：模块被选中时，它「默认跳转路径」对应的顶栏项自动可见（组内没有该路径就用组首项），
 * 保证侧边栏点进模块时顶栏一定有一项可高亮。老角色没有顶栏记录时也走这里补齐。
 *
 * `defaultPath` 为空 = 默认项是恒定项（个人文件），对所有人恒可见，
 * 不需要往勾选清单里补任何东西。
 */
function ensureTopbarDefaults() {
  const allowed = new Set(topbarGroups.value.map((group) => group.topbarId))
  Object.keys(form.topbarItems).forEach((topbarId) => {
    if (!allowed.has(topbarId)) delete form.topbarItems[topbarId]
  })
  topbarGroups.value.forEach((group) => {
    const current = form.topbarItems[group.topbarId] || []
    const valid = current.filter((path) => group.items.some((item) => item.path === path))
    // 锁定项在界面上「不可取消」，所以每次对齐都要补进来：
    //   * defaultPath = 模块落地页；
    //   * item.locked = 后端标记的恒定全权页（AI 助手 → 智能体 / 充值）；
    //   * item.exempt = 恒定可见项（文件管理 → 个人文件）。
    // 这样即使老角色只存了「智能体」、或这次是新选中 AI 模块，两个入口都会同时勾上。
    // 只补 locked（模块默认项 / AI 两入口）；个人文件是 exempt：恒可见但不进勾选清单
    const fixed = group.items.filter((item) => item.locked).map((item) => item.path)
    if (group.defaultPath) fixed.unshift(group.defaultPath)
    fixed.forEach((path) => {
      if (path && !valid.includes(path)) valid.push(path)
    })
    form.topbarItems[group.topbarId] = valid
  })
}

/** 某组顶栏项的选择变化（模板里的 checkbox-group 回写） */
function setTopbarGroup(topbarId: string, values: unknown) {
  form.topbarItems[topbarId] = (values as string[]) || []
}

/**
 * 可见范围的**勾选联动**：选中某个模块时，额外把它的哪些顶栏项一起勾上。
 *
 * 「AI助手 → 充值」曾靠这里联动一次性勾上，但用户可以取消、老角色也不会补回。
 * 现在它已改为**恒定锁定项**（后端 topbarItems.locked + ensureTopbarDefaults 补齐），
 * 这里保留仅为兼容：新选中 AI 模块时先勾上，后续会被锁定逻辑兜住。
 */
const TOPBAR_AUTO_ITEMS: Record<string, string[]> = {
  '/ai/chat': ['/ai/recharge'],
}

/** 勾选联动：新增模块补默认项；取消模块清空它那一组的选择 */
function syncTopbarScope(prev: string[], next: string[]) {
  const prevSet = new Set(prev)
  const nextSet = new Set(next)

  prev
    .filter((id) => !nextSet.has(id))
    .forEach((id) => {
      const option = optionById.value[id]
      if (option?.topbarId) delete form.topbarItems[option.topbarId]
    })

  next
    .filter((id) => !prevSet.has(id))
    .forEach((id) => {
      const option = optionById.value[id]
      if (!option?.topbarId || !option.topbarItems?.length) return
      if (form.topbarItems[option.topbarId]?.length) return
      // 新加的模块只勾「默认项」（勾选且置灰），其余项由管理员按需勾选 ——
      // 不再默认全选，避免看起来像「勾一个带一片」
      const picks = [defaultTopbarPath(option)]
      const auto = TOPBAR_AUTO_ITEMS[(option.path || '').split('?')[0]] || []
      auto.forEach((path) => {
        if (option.topbarItems!.some((item) => item.path === path)) picks.push(path)
      })
      form.topbarItems[option.topbarId] = [...new Set(picks.filter(Boolean))]
    })

  ensureTopbarDefaults()
}

/** 操作权限候选：与后端 ACTION_* 一一对应，label 用「增 / 删 / 改 / 审核 / 反审核」与列表列一致 */
const ACTION_OPTIONS: { value: RoleAction; label: string; tip: string }[] = [
  { value: 'add', label: '增', tip: '可新增（各管理页的新增按钮可用）' },
  { value: 'delete', label: '删', tip: '可删除（操作列的删除按钮可用）' },
  { value: 'edit', label: '改', tip: '可编辑（操作列的编辑按钮可用）' },
  { value: 'audit', label: '审核', tip: '可审核 / 批量审核（部门、员工）' },
  { value: 'unaudit', label: '反审核', tip: '可反审核 / 批量反审核（清空审核人、审核时间）' },
]

const drawerVisible = ref(false)
const editing = ref<Role | null>(null)
/** 可见菜单树实例（回显 / 全选 / 清空都要直接操作它） */
const menuTreeRef = ref<any>(null)
const formRef = ref<FormInstance>()
const form = reactive({
  name: '',
  code: '',
  description: '',
  /** 创建日期：只读展示，新增取当前时间、编辑取库里的值；不参与提交 */
  createdAt: '',
  /** all=不限制，custom=按所选菜单过滤 */
  menuScope: 'all' as 'all' | 'custom',
  menuIds: [] as string[],
  /** 顶栏项可见范围：topbarId → 允许的路径（只在模块启用顶栏时存在） */
  topbarItems: {} as Record<string, string[]>,
  /** 操作权限位：增 / 删 / 改 / 审核 / 反审核（= 下面 actionScopes 的并集）；允许为空（只读角色） */
  actions: [] as RoleAction[],
  /**
   * 按菜单项细分的操作权限：key 为 `menu:<菜单 id>` / `page:<页面路径>`。
   * 空对象 = 未细分（全部可见菜单共用 form.actions）。
   */
  actionScopes: {} as Record<string, RoleAction[]>,
})

const rules = computed<FormRules>(() => ({
  name: [{ required: true, message: '请输入角色名称', trigger: 'blur' }],
  // 操作权限**不做必填校验**：允许一项都不勾（= 只读角色，只能看不能写），
  // 空数组会如实提交给后端，由后端按 fail-closed 存成空权限
  code: [
    {
      validator: (_rule, value: string, callback) => {
        const text = String(value || '').trim()
        // 新增可留空（后端自动生成）；编辑不允许清空，否则保存后编码会变成旧值、界面看着像没改
        if (!text) {
          callback(editing.value ? new Error('请输入角色编码') : undefined)
          return
        }
        // 后端会把编码统一转小写，这里按同样的口径校验，避免「前端不让输、后端其实接受」
        // 规则与 apps/accounts/views_role.py 的 CODE_RE 保持一致：3-40 位小写字母/数字/下划线，
        // **不要求以字母开头**（业务允许纯数字编码，如 "0001"）
        if (!/^[a-z0-9_]{3,40}$/.test(text.toLowerCase())) {
          callback(new Error('编码需为 3-40 位小写字母/数字/下划线'))
          return
        }
        callback()
      },
      trigger: 'blur',
    },
  ],
}))

/* ------------------------------------------------------- 操作权限（按菜单项细分） */
/** 权限行：`menu:<id>` = 侧边栏菜单项，`page:<路径>` = 顶栏菜单项 */
interface ActionRow {
  key: string
  scopeType: 'menu' | 'page'
  scopeKey: string
  label: string
  hint: string
  /** 该行属于哪个模块：老数据是按模块（menu:<id>）存的，回显时用它兜底 */
  ownerMenuId?: string
  /** 权限锁定（恒为全权、复选框禁用）：恒定项 + AI 助手两入口 */
  locked?: boolean
}

/**
 * 恒为全权、且界面不可修改的页面（完整路径）：
 * AI 助手的两个入口 —— 不给它俩全权，用户问完问题没法充值、也发不出提问。
 *
 * 文件管理的「个人文件」不在这里：它由顶栏项的 `exempt` 标记推导（见 actionGroups）。
 */
const ACTION_LOCKED_PATHS = ['/ai/chat', '/ai/recharge']

/** 弹窗里的一组：有顶栏的模块套一个组框，无顶栏的模块直接一行（boxed=false） */
interface ActionGroup {
  key: string
  title: string
  boxed: boolean
  rows: ActionRow[]
}

/**
 * 该菜单项是否不参与操作权限配置（首页 / 个人中心）。
 *
 * 与后端 `ACTION_EXEMPT_PATHS` 同口径：不生成权限项、不落库、不校验，
 * 任何用户在这两个页面上都拥有全部动作。`actionExempt` 由接口下发；
 * 老接口没有该字段时按「固定可见项」兜底（两者本就应该同一批）。
 */
function isActionExemptOption(option?: RoleMenuOption): boolean {
  if (!option) return false
  return option.actionExempt ?? (!!option.alwaysVisible || isActionExemptPath(option.path))
}

const actionDialogVisible = ref(false)
/** 弹窗内的草稿：确认才写回 form.actionScopes，取消直接丢弃（不动原数据） */
const draftActions = ref<Record<string, RoleAction[]>>({})

/**
 * 「可见范围」里的模块项：
 *  - 不限制 → 全部候选菜单（此时所有菜单都可见，权限自然要能逐项配）；
 *  - 指定菜单项 → 已勾选的叶子。
 * 外链页面没有可写的管理接口，不列。
 */
const scopeMenuOptions = computed<RoleMenuOption[]>(() => {
  const list =
    form.menuScope === 'all'
      ? menuOptions.value
      : form.menuIds
          .map((id) => optionById.value[id])
          .filter((item): item is RoleMenuOption => !!item)
  return list.filter((item) => !item.external)
})

/**
 * 弹窗里的**唯一一套**清单：不再拆「侧边栏菜单项 / 顶栏菜单项」两个区。
 *
 * 每个模块只出现一次：
 *  · 模块启用了顶栏 → 一个组框（`模块名 · 顶栏组名`），组内每个顶栏菜单项一行；
 *    只列该角色「可见」的顶栏项（可见范围不限制时 = 组内全部项）；
 *  · 模块没有顶栏 → 该菜单项自己一行，不套组框。
 *
 * 两种场景的行是同一个类型、同一套勾选框，勾选 / 全选 / 保存行为完全一致；
 * 差别只在「是否用组框把同一模块的多个页面收在一起」。
 *
 * 同一页面路径只出现一次（如 /report/sales 同时出现在示例导航与报表导航里）：
 * 谁先出现归谁，避免两行绑同一个 key、勾一个两行一起变。
 */
const actionGroups = computed<ActionGroup[]>(() => {
  const groups: ActionGroup[] = []
  const seenKeys = new Set<string>()

  scopeMenuOptions.value.forEach((option) => {
    // 首页 / 个人中心不生成权限项：它们对所有人恒开放，配了也不会生效
    if (isActionExemptOption(option)) return
    const barItems = option.topbarItems || []
    if (option.topbarId && barItems.length) {
      const visible =
        form.menuScope === 'all'
          ? barItems
          : barItems.filter((item) =>
              (form.topbarItems[option.topbarId] || []).includes(item.path),
            )
      const rows: ActionRow[] = []
      visible.forEach((item) => {
        const fullPath = (item.path || '').trim()
        const base = fullPath.split('?')[0]
        // 顶栏组若覆盖到固定页（异常配置），同样不出行
        if (!fullPath || isActionExemptPath(base)) return
        // key 用**完整路径**：文件管理的几个入口都是 /files，只按页面路径会并成一行，
        // 也就没法分别配置「个人文件 / 行政文件 / …」的增删改
        const key = `page:${fullPath}`
        if (seenKeys.has(key)) return
        seenKeys.add(key)
        rows.push({
          key,
          scopeType: 'page',
          scopeKey: fullPath,
          label: item.title,
          hint: fullPath,
          ownerMenuId: option.id,
          // 恒定项（文件管理 → 个人文件）+ AI 助手两入口：权限恒为全权，界面上禁用勾选
          locked: !!item.exempt || ACTION_LOCKED_PATHS.includes(fullPath),
        })
      })
      // 顶栏项一个都不在可见范围里 → 退回「模块自己一行」，否则整块没法配
      if (rows.length) {
        groups.push({
          key: `bar:${option.topbarId}`,
          title: `${option.name} · ${option.topbarName}`,
          boxed: true,
          rows,
        })
        return
      }
    }

    const key = `menu:${option.id}`
    if (seenKeys.has(key)) return
    seenKeys.add(key)
    groups.push({
      key,
      title: option.name,
      boxed: false,
      rows: [
        {
          key,
          scopeType: 'menu',
          scopeKey: option.id,
          label: option.name,
          hint: option.path || '',
        },
      ],
    })
  })

  return groups
})

/** 弹窗里的全部行（组框内 + 独立行，按展示顺序打平） */
const actionRows = computed<ActionRow[]>(() =>
  actionGroups.value.flatMap((group) => group.rows),
)

/** 锁定行的 key：界面恒为全权、但**不作为权限记录提交**（可见即全权） */
const lockedActionKeys = computed(
  () => new Set(actionRows.value.filter((row) => row.locked).map((row) => row.key)),
)

/** 抽屉里的回显：有细分就列条目，没有就说清楚「共用全局权限」 */
const actionSummary = computed(() => {
  const scoped = Object.keys(form.actionScopes).length > 0
  if (!scoped) {
    return {
      scoped: false,
      rows: 0,
      total: form.actions.length,
      items: [] as { key: string; label: string; actions: string }[],
    }
  }
  const items = actionRows.value
    .filter((row) => form.actionScopes[row.key] !== undefined)
    .map((row) => ({ key: row.key, label: row.label, actions: form.actionScopes[row.key] || [] }))
    .filter((item) => item.actions.length)
  return {
    scoped: true,
    rows: items.length,
    total: items.reduce((sum, item) => sum + item.actions.length, 0),
    items: items.map((item) => ({
      key: item.key,
      label: item.label,
      actions: item.actions.map((action) => actionShortLabel(action)).join('·'),
    })),
  }
})

/** 没有 chips 可展示时的说明：区分「已配置但全空」「还没配」「配了但要逐项勾」 */
const actionEmptyHint = computed(() => {
  if (actionSummary.value.scoped) {
    return '已配置的菜单项都没有勾选任何权限：该角色只能查看，不能写。'
  }
  if (!form.actions.length) {
    return '尚未勾选任何权限：保存后该角色只能查看，不能增删改 / 审核 / 反审核。'
  }
  return '点击「配置操作权限」，按可见范围里的菜单项逐条勾选权限。'
})

/** 弹窗里已勾选的权限位总数（工具栏文案） */
const draftActionCount = computed(() =>
  Object.values(draftActions.value).reduce((sum, list) => sum + (list?.length || 0), 0),
)

/**
 * 权限行的「初始权限位」规则（第 92 轮口径）：
 *
 * 1. **锁定行**（顶栏项标了 `exempt`，如文件管理 → 个人文件；以及 `ACTION_LOCKED_PATHS`
 *    里的 AI 助手两入口）：默认全选，且复选框禁用；
 * 2. **其余全部默认不勾**：新角色不再"一建号就有权"，要什么勾什么。
 */
function defaultActionsFor(row: ActionRow): RoleAction[] {
  const all = ACTION_OPTIONS.map((option) => option.value)
  return row.locked ? [...all] : []
}

/**
 * 打开弹窗：以已保存的细分权限为底；没有配置过的行按上面的规则取初值。
 */
function openActionDialog() {
  const next: Record<string, RoleAction[]> = {}
  actionRows.value.forEach((row) => {
    const saved = form.actionScopes[row.key]
    // 老数据是按模块（menu:<id>）存的：有顶栏的模块现在拆成顶栏菜单项，
    // 取模块那条记录当初值，避免升级后看起来「权限丢了」
    const legacy =
      row.ownerMenuId !== undefined ? form.actionScopes[`menu:${row.ownerMenuId}`] : undefined
    // 更老的数据把顶栏项只按页面路径（去查询串）存：文件管理四个入口共用一条，
    // 这里让每个入口都继承它，升级后行为不变（下次保存会写成各自完整路径）
    const legacyPageKey =
      row.scopeType === 'page' ? `page:${row.scopeKey.split('?')[0]}` : ''
    const legacyPage =
      legacyPageKey && legacyPageKey !== row.key
        ? form.actionScopes[legacyPageKey]
        : undefined
    const fallback = saved ?? legacy ?? legacyPage
    // 锁定行永远全权：即使老数据里配过更少的权限，也不让它把个人空间锁死
    next[row.key] = row.locked
      ? [...defaultActionsFor(row)]
      : [...(fallback ?? defaultActionsFor(row))]
  })
  draftActions.value = next
  actionDialogVisible.value = true
}

function selectAllActions() {
  const all = ACTION_OPTIONS.map((option) => option.value)
  const next: Record<string, RoleAction[]> = {}
  actionRows.value.forEach((row) => {
    next[row.key] = [...all]
  })
  draftActions.value = next
}

function clearAllActions() {
  const next: Record<string, RoleAction[]> = {}
  actionRows.value.forEach((row) => {
    // 锁定行（个人文件）不可取消：清空时跳过它
    next[row.key] = row.locked ? [...defaultActionsFor(row)] : []
  })
  draftActions.value = next
}

/** 确认：草稿写回表单（只保留当前可见范围里的行，范围缩小后的旧行自动丢弃） */
function confirmActions() {
  const next: Record<string, RoleAction[]> = {}
  actionRows.value.forEach((row) => {
    next[row.key] = row.locked
      ? [...defaultActionsFor(row)]
      : [...(draftActions.value[row.key] || [])]
  })
  form.actionScopes = next
  syncActionsFromScopes()
  actionDialogVisible.value = false
}

/** form.actions = 各菜单项权限的并集（列表「操作权限」列与提交入参都用它） */
function syncActionsFromScopes() {
  // 并集为空是合法状态（只读角色）：如实写回 []，不补默认值，也不阻断保存
  const merged = new Set<RoleAction>()
  Object.values(form.actionScopes).forEach((list) =>
    (list || []).forEach((action) => merged.add(action)),
  )
  form.actions = ACTION_OPTIONS.map((option) => option.value).filter((action) => merged.has(action))
}

/**
 * 提交前收敛：可见范围缩小后，把已不在范围里的权限行丢掉。
 * 否则「取消某个模块 → 保存」会在库里留下永远匹配不上的记录，
 * 而且 form.actions（并集）会把它们算进来，导致剩余页面被放宽。
 */
function pruneActionScopes() {
  const rows = actionRows.value
  if (!rows.length) {
    // 可见范围里没有可配置项：清空细分（与弹窗的「空状态」一致）
    if (Object.keys(form.actionScopes).length) {
      form.actionScopes = {}
      syncActionsFromScopes()
    }
    return
  }
  // 与「打开弹窗再确认」等价：没打开过弹窗也按同一套初值落库，
  // 保证「界面看到的默认」= 「存进去的默认」。
  // 老数据的两种存法先搬到当前行上：
  //  · 按模块存（menu:<id>）→ 有顶栏的模块现在拆成顶栏菜单项；
  //  · 按页面路径存（page:/files）→ 现在每个入口一行（page:/files?scope=…）。
  const next: Record<string, RoleAction[]> = {}
  rows.forEach((row) => {
    let value = form.actionScopes[row.key]
    if (value === undefined) {
      const legacyKeys: string[] = []
      if (row.ownerMenuId) legacyKeys.push(`menu:${row.ownerMenuId}`)
      if (row.scopeType === 'page') legacyKeys.push(`page:${row.scopeKey.split('?')[0]}`)
      const hit = legacyKeys.find((key) => form.actionScopes[key] !== undefined)
      if (hit) value = form.actionScopes[hit]
    }
    // 锁定行（个人文件）恒为全权，任何历史配置都不生效
    next[row.key] = row.locked ? [...defaultActionsFor(row)] : [...(value ?? defaultActionsFor(row))]
  })
  form.actionScopes = next
  syncActionsFromScopes()
}

async function load() {
  // 先记版本再发请求：请求期间若又切了企业，本次结果会在 ensureFresh 里被判过期
  loadedVersion.value = menuStore.dataVersion
  loadedMenuVersion.value = menuStore.menuVersion
  loading.value = true
  try {
    const res = await fetchRoles()
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '角色加载失败')
      return
    }
    const all = res.data.list || []
    permissions.value = res.data.permissions?.length
      ? res.data.permissions
      : all.filter((item) => item.kind === 'permission')
    menuOptions.value = res.data.menuOptions || []
    const text = keyword.value.trim().toLowerCase()
    appliedKeyword.value = keyword.value.trim()
    rows.value = all
      .filter((item) => item.kind === 'role')
      .filter(
        (item) =>
          !text ||
          item.name.toLowerCase().includes(text) ||
          item.code.toLowerCase().includes(text),
      )
    // 数据变少（搜索 / 删除）后页码可能越界，收回到有效页
    clampPage()
  } catch {
    // 拦截器已提示
  } finally {
    loading.value = false
  }
}

/** 按「固定可见项在前、其余按候选顺序」重排 id 列表 */
function orderMenuIds(ids: string[]) {
  const locked = new Set(lockedIds.value)
  const rank = new Map(menuOptions.value.map((item, index) => [item.id, index]))
  return [...ids].sort((a, b) => {
    const diff = (locked.has(a) ? 0 : 1) - (locked.has(b) ? 0 : 1)
    return diff || (rank.get(a) ?? 0) - (rank.get(b) ?? 0)
  })
}

/** 把固定可见项补进已选（顺序按候选表，避免每次保存顺序抖动） */
function ensureLocked(ids: string[] = form.menuIds) {
  form.menuIds = normalizeMenuIds(ids)
}

function openCreate() {
  editing.value = null
  Object.assign(form, {
    name: '',
    code: '',
    description: '',
    menuScope: 'all',
    menuIds: [],
    topbarItems: {},
    // 操作权限默认「全不选」：新号不该自带写权限。
    // 弹窗（配置操作权限）会按行给出默认值 —— 个人文件恒为全权（锁定），
    // 智能体 / 充值默认全选，其余默认不勾；保存时按同一套初值落库（见 pruneActionScopes）。
    actions: [] as RoleAction[],
    actionScopes: {},
    createdAt: nowText(),
  })
  ensureLocked([])
  drawerVisible.value = true
  nextTick(syncTreeFromForm)
}

function openEdit(row: Role) {
  editing.value = row
  Object.assign(form, {
    name: row.name,
    code: row.code,
    description: row.description,
    menuScope: (row.menuScope as 'all' | 'custom') || 'all',
    // 回显：列表接口已经把该角色绑定的菜单 id 一起返回
    menuIds: [...(row.menuIds || [])],
    // 顶栏项可见范围回显：扁平 [{topbarId, path}] → 按组聚合
    topbarItems: (() => {
      const map: Record<string, string[]> = {}
      ;(row.topbarItems || []).forEach((item) => {
        if (!map[item.topbarId]) map[item.topbarId] = []
        map[item.topbarId].push(item.path)
      })
      return map
    })(),
    // 回显操作权限位：老数据没有该字段时留空，由必填校验提示补选
    actions: [...(row.actions || [])],
    // 回显「按菜单项细分的权限」：后端给的是 [{scopeType, scopeKey, actions}]
    actionScopes: (() => {
      const map: Record<string, RoleAction[]> = {}
      ;(row.actionScopes || []).forEach((item) => {
        // 固定页（首页 / 个人中心）的历史记录直接丢弃：不生成权限项、不参与保存
        if (item.scopeType === 'page' && isActionExemptPath(item.scopeKey)) return
        if (item.scopeType === 'menu' && isActionExemptOption(optionById.value[item.scopeKey])) return
        map[`${item.scopeType}:${item.scopeKey}`] = [...(item.actions || [])]
      })
      return map
    })(),
    // 创建日期只读展示：老数据没有就显示「未记录」，不拿当前时间冒充
    createdAt: row.createdAt || '未记录',
  })
  // 老数据可能没绑固定项（历史角色），回显时补上，保证界面与后端规则一致
  ensureLocked()
  // 老数据没有顶栏记录时按「默认项可见」补齐，保证打开即与后端规则一致
  ensureTopbarDefaults()
  drawerVisible.value = true
  nextTick(syncTreeFromForm)
}

/* ------------------------------------------------------- 可见菜单项（层级复选树） */
/**
 * 归一化：补上固定可见项（首页 / 个人中心），并按「锁定项在前、其余按候选顺序」排序。
 */
function normalizeMenuIds(ids: string[]) {
  const merged = new Set(ids)
  lockedIds.value.forEach((id) => merged.add(id))
  return orderMenuIds([...merged])
}

/** 把 form.menuIds 回写到树上（勾选 + 父子联动；leafOnly 避免把分组 id 当选项） */
function syncTreeFromForm() {
  menuTreeRef.value?.setCheckedKeys([...form.menuIds], true)
}

/**
 * 勾选变化：只取**叶子**写回 form.menuIds（分组 id 不进接口，保持原字段语义），
 * 并保证固定可见项（首页 / 个人中心）不会被取消。
 */
function onTreeCheck() {
  const tree = menuTreeRef.value
  if (!tree) return
  const leaves = (tree.getCheckedKeys(true) || []) as string[]
  const prevMenuIds = form.menuIds
  form.menuIds = normalizeMenuIds(leaves)
  // 顶栏项联动：新增模块补默认项，取消模块清空它那一组
  syncTopbarScope(prevMenuIds, form.menuIds)
  if (lockedIds.value.some((id) => !leaves.includes(id))) syncTreeFromForm()
}

/** 全选：候选全部勾上（固定项本来就在） */
function selectAllMenus() {
  const prevMenuIds = form.menuIds
  form.menuIds = normalizeMenuIds(menuOptions.value.map((item) => item.id))
  syncTopbarScope(prevMenuIds, form.menuIds)
  syncTreeFromForm()
}

/** 清空：固定可见项不允许清空，否则保存后与界面显示对不上 */
function clearMenus() {
  form.menuIds = normalizeMenuIds([])
  // 模块全部取消 → 顶栏项可见范围一并清空
  form.topbarItems = {}
  syncTreeFromForm()
}

/** 切到「指定菜单项」时，固定可见项必须已在选中的清单里 */
function onScopeChange(value: string | number | boolean | undefined) {
  if (value !== 'custom') return
  ensureLocked()
  ensureTopbarDefaults()
  // 树是 v-if 渲染的：等它挂载后再回写勾选
  nextTick(syncTreeFromForm)
}

/** 抽屉打开、或候选数据后到时回写勾选（新增 / 编辑走同一条路径） */
watch(
  [drawerVisible, () => menuTree.value.length] as const,
  async ([open]) => {
    if (!open) return
    await nextTick()
    syncTreeFromForm()
    ensureTopbarDefaults()
  },
)

async function submit() {
  // 先按当前可见范围收敛权限行，再做必填校验（避免残留行把并集撑大）
  pruneActionScopes()
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  saving.value = true
  try {
    const payload = {
      name: form.name,
      code: form.code || undefined,
      description: form.description,
      // 两个字段一起传：menuScope 决定「是否限制」，menuIds 决定「限制成哪几条」。
      // 空数组也要传——它表示「一条都不给看」，省略则意味着「不修改绑定」。
      menuScope: form.menuScope,
      // 固定可见项（首页/个人中心）始终随请求带上，后端也会强制补齐
      menuIds: form.menuScope === 'custom' ? [...form.menuIds] : [],
      // 顶栏项可见范围：只送叶子路径，后端会按模块补齐默认项
      topbarItems:
        form.menuScope === 'custom'
          ? Object.entries(form.topbarItems).flatMap(([topbarId, paths]) =>
              (paths || []).map((path) => ({ topbarId, path })),
            )
          : [],
      // 操作权限位：必填且至少一项，后端再校验一次
      actions: [...form.actions],
      // 按菜单项细分的权限：key 是 `menu:<id>` / `page:<路径>`，这里拆回作用域结构
      // 锁定行（AI 助手两入口 / 个人文件）只是界面展示：可见即全权，不写进 T_ROLE_ACTION_SCOPE
      actionScopes: Object.entries(form.actionScopes)
        .filter(([key]) => !lockedActionKeys.value.has(key))
        .map(([key, actions]) => {
          const index = key.indexOf(':')
          return {
            scopeType: key.slice(0, index) as 'menu' | 'page',
            scopeKey: key.slice(index + 1),
            actions: [...(actions || [])],
          }
        }),
    }
    const res = editing.value
      ? await updateRole(editing.value.id, {
          name: payload.name,
          // 编码可改：编辑时一并提交（后端按「企业内唯一」校验）
          code: form.code.trim(),
          description: payload.description,
          menuScope: payload.menuScope,
          menuIds: payload.menuIds,
          topbarItems: payload.topbarItems,
          actionScopes: payload.actionScopes,
          actions: payload.actions,
        })
      : await createRole(payload)
    if (res.code !== 200) {
      ElMessage.error(res.msg || '保存失败')
      return
    }
    ElMessage.success(editing.value ? '角色已更新' : '角色已创建')
    drawerVisible.value = false
    await load()
  } catch (error: any) {
    if (error?.message) ElMessage.error(error.message)
  } finally {
    saving.value = false
  }
}

async function remove(row: Role) {
  try {
    await ElMessageBox.confirm(`确定删除角色「${row.name}」吗？`, '删除角色', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  const res = await deleteRole(row.id)
  if (res.code !== 200) {
    ElMessage.error(res.msg || '删除失败')
    return
  }
  ElMessage.success('角色已删除')
  await load()
}

/**
 * 版本对不上就重拉：
 *  · 换企业 → 角色列表必须换成新企业的；
 *  · 菜单/顶栏配置改过 → 候选菜单、默认跳转路径、顶栏项都要换成新的，
 *    否则 keep-alive 的角色页会一直用旧快照（改了默认路径不生效，要 F5）。
 */
function ensureFresh() {
  if (loadedVersion.value !== menuStore.dataVersion) {
    load()
    return
  }
  if (loadedMenuVersion.value !== menuStore.menuVersion) load()
}

onMounted(load)
// keep-alive 唤回不会重新 mount，这里补一次版本校验
onActivated(ensureFresh)
// 页面停留期间也可能切企业（例如企业基本信息页切换后回到这里）
// 加了 pageActive 守卫：本页不在前台时不补拉，避免请求被记到当前页面的模块名下
watch(() => menuStore.dataVersion, () => {
  if (!pageActive.value) return
  ensureFresh()
})
// 保存菜单 / 顶栏后 menuStore 会强制重拉，这里跟着刷新候选
watch(() => menuStore.menuVersion, ensureFresh)
</script>

<style scoped>
/* 一整块面板：搜索表头与列表之间不再有卡片缝隙（与用户管理 / 菜单管理一致） */
.panel {
  background: var(--erp-card-bg);
  border: 1px solid var(--erp-border);
  border-radius: var(--erp-radius);
  box-shadow: var(--erp-shadow);
  overflow: hidden;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 14px 16px 8px;
}

.head-main {
  min-width: 0;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.panel-body {
  padding: 4px 16px 16px;
}

/* 分页：与用户 / 员工列表同一版式，左侧补一句「第 N / M 页」明确当前页 */
.pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding-top: 14px;
}

.pager-info {
  font-size: 12px;
  color: #94a3b8;
}

.title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.perm-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 12px;
  margin: 8px 0 12px;
  border-radius: 6px;
  background: #f8fafc;
  border: 1px solid var(--erp-border);
}

.perm-label {
  font-size: 12px;
  color: #64748b;
  font-weight: 500;
}

.perm-hint {
  font-size: 11px;
  color: #94a3b8;
}

.perm-hint code {
  font-family: 'JetBrains Mono', Consolas, monospace;
  font-size: 11px;
  color: #0f766e;
}

.name-cell {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}

.icon {
  color: var(--erp-primary);
  font-size: 14px;
  flex: none;
}

.name {
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.code {
  color: #0f766e;
  font-size: 12px;
}

.sub {
  color: #64748b;
}

/* ---------------------------------------------------------------------------
   操作权限：抽屉里只有「入口 + 回显」，勾选在弹窗里按可见范围逐项进行
--------------------------------------------------------------------------- */
.action-panel {
  width: 100%;
  padding: 12px;
  border: 1px solid var(--erp-border);
  border-radius: 8px;
  background: #f8fafc;
}

.action-panel-head {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.action-panel-count {
  font-size: 12px;
  color: #64748b;
}

.action-panel-count b {
  color: #0f172a;
  font-size: 13px;
  font-weight: 600;
}

.action-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
  max-height: 132px;
  overflow-y: auto;
}

.action-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  border: 1px solid var(--erp-border);
  border-radius: 6px;
  background: #fff;
  font-size: 12px;
  line-height: 20px;
}

.action-chip-name {
  color: #0f172a;
  font-weight: 500;
}

.action-chip-actions {
  flex: none;
  padding: 0 6px;
  border-radius: 4px;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 11px;
}

.action-empty {
  margin-top: 10px;
  padding: 10px 12px;
  border: 1px solid #eef2f7;
  border-radius: 8px;
  background: #fff;
  color: #94a3b8;
  font-size: 12px;
  line-height: 1.6;
}

/* ---------------------------------------------------------------------------
   弹窗：说明条（弱）→ 工具栏（统计 + 批量）→ 区标题（主）→ 分组卡片（组 → 行）
   层次靠三件事拉开：字号 11 → 12 → 13、字重 400 → 500 → 600、色阶 #a3aec0 → #64748b → #0f172a
--------------------------------------------------------------------------- */
.action-dialog-tip {
  margin-bottom: 12px;
  padding: 8px 10px;
  border-radius: 6px;
  background: #f7f9fc;
  font-size: 12px;
  line-height: 1.7;
  color: #64748b;
}

.action-dialog-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding-bottom: 10px;
  border-bottom: 1px solid #eef2f7;
}

.action-dialog-total {
  font-size: 12px;
  color: #64748b;
}

/* 数字是这行里唯一需要被一眼看到的信息：加深 + 加重 + 升一号 */
.action-dialog-total b {
  color: #0f172a;
  font-size: 13px;
  font-weight: 600;
}

.action-dialog-actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.action-dialog-actions :deep(.el-button) {
  font-size: 12px;
}

.action-dialog-empty {
  padding: 16px 0 8px;
  text-align: center;
}

.action-dialog-empty-tip {
  margin-top: 6px;
  font-size: 12px;
  color: #94a3b8;
}

/* 区标题：主信息 13px/600；右侧是弱化的图例，不抢视线 */
.action-section {
  margin-top: 14px;
}

.action-section-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 600;
  color: #1f2d3d;
}

.action-section-tip {
  font-weight: 400;
  font-size: 11px;
  color: #94a3b8;
}

.action-section-legend {
  margin-left: auto;
  font-size: 11px;
  font-weight: 400;
  color: #94a3b8;
  white-space: nowrap;
}

/* 分组卡片：有顶栏的模块 = 浅底标题条 + 白色行区（组 → 行 两级） */
.action-group {
  margin-top: 0;
}

.action-group + .action-group {
  margin-top: 6px;
}

.action-group.boxed {
  margin-top: 10px;
  border: 1px solid #e8edf5;
  border-radius: 10px;
  background: #fff;
  overflow: hidden;
}

.action-group.boxed + .action-group.boxed {
  margin-top: 10px;
}

.action-group-title {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 7px 12px;
  background: #f7f9fc;
  border-bottom: 1px solid #eef2f7;
  font-size: 12px;
  font-weight: 600;
  color: #475569;
}

/* 左侧小竖条：给分组一个锚点，长列表里更容易扫到「换组了」 */
.action-group-title::before {
  content: '';
  flex: none;
  width: 3px;
  height: 12px;
  border-radius: 2px;
  background: var(--erp-primary, #2563eb);
}

/* 行：统一 40px 节奏 + 12px 左右内边距，和卡片的标题条对齐 */
.action-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 40px;
  padding: 0 12px;
}

.action-group:not(.boxed) .action-row {
  border-radius: 8px;
}

.action-group.boxed .action-row + .action-row {
  border-top: 1px solid #f4f7fb;
}

.action-row:hover {
  background: #f8fafc;
}

.action-row-label {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}

.action-row-name {
  font-size: 13px;
  font-weight: 500;
  color: #0f172a;
  white-space: nowrap;
}

/* 路径是第三层信息：更淡、更小，长路径省略而不是换行 */
.action-row-path {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: ui-monospace, Consolas, 'Courier New', monospace;
  font-size: 11px;
  color: #94a3b8;
}

/* 勾选区固定宽度右对齐：所有行（含无顶栏的独立行）三列都对齐 */
.action-row-checks {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
  flex: none;
  /* 五项权限位（增/删/改/审核/反审核）需要更宽的固定区，避免挤到一起 */
  min-width: 208px;
}

.action-row-checks :deep(.el-checkbox) {
  height: 26px;
  margin-right: 0;
}

.action-row-checks :deep(.el-checkbox__label) {
  font-size: 12px;
  color: #475569;
}

/* 窄屏（平板竖屏 / 手机）：勾选区换到下一行、左对齐，避免名称被挤成一列字 */
@media (max-width: 760px) {
  .action-dialog-tip {
    font-size: 11.5px;
  }

  .action-section-title {
    flex-wrap: wrap;
  }

  .action-section-legend {
    display: none;
  }

  .action-row {
    flex-wrap: wrap;
    gap: 4px;
    padding: 8px 12px;
  }

  .action-row-checks {
    width: 100%;
    justify-content: flex-start;
    gap: 10px;
    min-width: 0;
  }
}

.btn-wrap {
  display: inline-flex;
}

.row-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.field-tip {
  font-size: 11px;
  color: #94a3b8;
  line-height: 1.5;
  margin-top: 2px;
}

.field-tip.warn {
  color: #b45309;
}

.field-tip code {
  font-family: 'JetBrains Mono', Consolas, monospace;
  color: #0f766e;
}

/* EP 的 form-item content 默认是 flex 行，说明文字会被挤到控件右边；抽屉里一律纵向 */
.drawer-form-grid :deep(.el-form-item__content) {
  flex-direction: column;
  align-items: stretch;
}

/* ---------------------------------------------------------------------------
   可见菜单项面板：层级复选树（父分组可整组勾选）
--------------------------------------------------------------------------- */
.menu-panel {
  width: 100%;
  padding: 12px;
  border: 1px solid var(--erp-border);
  border-radius: 8px;
  background: #f8fafc;
}

.menu-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}

.menu-panel-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 500;
  color: #0f172a;
}

.menu-panel-title .el-icon {
  color: var(--erp-primary);
  font-size: 14px;
}

.menu-panel-lock {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  color: #94a3b8;
}

/* 可见范围：括号里会列出可见菜单，允许换行 */
.scope-radios {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 18px;
}

.scope-radios :deep(.el-radio) {
  height: auto;
  margin-right: 0;
  padding: 2px 0;
}

.scope-radios :deep(.el-radio__label) {
  font-size: 13px;
  line-height: 1.6;
}

/* 层级复选树：白底卡片内滚动，父分组名字加重、叶子显示路由 */
.menu-tree {
  width: 100%;
  max-height: 320px;
  overflow-y: auto;
  padding: 6px 8px;
  background: #fff;
  border: 1px solid var(--erp-border);
  border-radius: 8px;
  --el-tree-node-hover-bg-color: #f1f5f9;
}

.menu-tree :deep(.el-tree-node__content) {
  height: 32px;
  border-radius: 6px;
}

.menu-tree-node {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.menu-tree-name {
  font-size: 13px;
  color: #0f172a;
  white-space: nowrap;
}

.menu-tree-name.is-group {
  font-weight: 500;
  color: #334155;
}

.menu-tree-badge {
  flex: none;
  padding: 0 6px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #64748b;
  font-size: 11px;
  line-height: 18px;
}

.menu-tree-path {
  color: #94a3b8;
  font-size: 11px;
  font-family: ui-monospace, Consolas, 'Courier New', monospace;
  white-space: nowrap;
}

.menu-tree-lock {
  flex: none;
  font-size: 12px;
  color: #94a3b8;
}

/* 树下方的「共 N 个候选 + 全选 / 清空」 */
.menu-panel-tools {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 10px;
}

.menu-panel-total {
  font-size: 12px;
  color: #64748b;
}

.menu-panel-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

/* 顶栏项可见范围：每个模块一组，默认项固定可见 */
.topbar-scope {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 12px;
}

.topbar-scope-group {
  padding: 10px 12px;
  border: 1px dashed var(--erp-border);
  border-radius: 8px;
  background: #fff;
}

.topbar-scope-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
}

.topbar-scope-title {
  font-size: 12.5px;
  font-weight: 500;
  color: #334155;
}

.topbar-scope-tip {
  font-size: 11px;
  color: #94a3b8;
}

.topbar-scope-items {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 16px;
}

.topbar-scope-items :deep(.el-checkbox) {
  height: 28px;
  margin-right: 0;
}

.topbar-scope-items :deep(.el-checkbox__label) {
  font-size: 12.5px;
}

</style>