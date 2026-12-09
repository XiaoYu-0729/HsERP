<template>
  <div class="page">
    <div class="panel">
      <div class="panel-head">
        <div class="head-main">
          <div class="title-row">
            <h2 class="page-title">部门管理</h2>
            <!-- 部门是企业级配置：明确当前在维护哪家企业的部门 -->
            <el-tag size="small" effect="plain">{{ enterpriseId || '未绑定企业' }}</el-tag>
          </div>
          <p class="page-subtitle">
            仅显示当前企业的部门（归属表 <code>T_DEPT_ENTERPRISE</code>），切换企业后自动刷新；
            数据源 <code>dbo.department</code>，编号与名称在全库唯一
          </p>
        </div>
        <div class="head-actions toolbar-right">
          <el-input
            v-model="query.keyword"
            placeholder="搜索编号 / 名称"
            :prefix-icon="Search"
            clearable
            style="width: 200px"
            @keyup.enter="search"
            @clear="search"
          />
          <el-select
            v-model="query.state"
            placeholder="全部状态"
            clearable
            style="width: 130px"
            @change="search"
          >
            <el-option v-for="item in states" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <!-- 审核状态：待审核 / 审核通过（表里只有审核人 / 审核时间两列，没有驳回态） -->
          <el-select
            v-model="query.auditStatus"
            placeholder="全部审核状态"
            clearable
            style="width: 140px"
            @change="search"
          >
            <el-option
              v-for="item in auditStatuses"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
          <el-button type="primary" :icon="Search" @click="search">查询</el-button>
          <el-button @click="reset">重置</el-button>
          <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
          <el-tooltip :content="denyTip('audit', actions)" :disabled="actions.audit" placement="top">
            <span class="btn-wrap">
              <el-button
                plain
                :icon="Checked"
                :disabled="!actions.audit"
                @click="openBatch('audit')"
              >
                批量审核
              </el-button>
            </span>
          </el-tooltip>
          <el-tooltip :content="denyTip('unaudit', actions)" :disabled="actions.unaudit" placement="top">
            <span class="btn-wrap">
              <el-button
                plain
                :icon="RefreshLeft"
                :disabled="!actions.unaudit"
                @click="openBatch('unaudit')"
              >
                批量反审核
              </el-button>
            </span>
          </el-tooltip>
          <el-tooltip :content="denyTip('add', actions)" :disabled="actions.add" placement="top">
            <span class="btn-wrap">
              <el-button type="primary" :icon="Plus" :disabled="!actions.add" @click="openCreate">
                新增部门
              </el-button>
            </span>
          </el-tooltip>
        </div>
      </div>

      <div class="panel-body">
      <el-table :data="rows" v-loading="loading" row-key="id" :empty-text="emptyText">
        <el-table-column label="内码" width="76" align="center">
          <template #default="{ row }">
            <span class="mono id-text">{{ row.id }}</span>
          </template>
        </el-table-column>

        <el-table-column label="编号" width="130" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="mono code">{{ row.number }}</span>
          </template>
        </el-table-column>

        <el-table-column label="名称" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">
            <div class="name-cell">
              <el-icon class="icon"><Grid /></el-icon>
              <span class="name">{{ row.name }}</span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="分类 ID" width="88" align="center">
          <template #default="{ row }">
            <span class="sub">{{ row.kindId }}</span>
          </template>
        </el-table-column>

        <!-- 创建人 / 审核人：表里存数字内码（FBiller / FCheck），列表显示反查出来的姓名 -->
        <el-table-column label="创建人" width="110" align="center" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="sub">{{ row.creatorName || row.creator || '—' }}</span>
          </template>
        </el-table-column>

        <el-table-column label="创建日期" width="164">
          <template #default="{ row }">
            <span class="sub">{{ row.billDate || '—' }}</span>
          </template>
        </el-table-column>

        <el-table-column label="审核人" width="110" align="center" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="sub">{{ row.auditorName || row.auditor || '—' }}</span>
          </template>
        </el-table-column>

        <el-table-column label="审核日期" width="164">
          <template #default="{ row }">
            <span class="sub">{{ row.checkDate || '—' }}</span>
          </template>
        </el-table-column>

        <el-table-column label="状态" width="88">
          <template #default="{ row }">
            <el-tag v-if="row.state === '1'" type="success" effect="plain">正常</el-tag>
            <el-tag v-else-if="row.state === 'd'" type="info" effect="plain">禁用</el-tag>
            <span v-else class="text-muted">—</span>
          </template>
        </el-table-column>

        <!-- 审核状态看「审核人 / 审核日期」两列即可；不再单开一列，避免被固定操作列遮住 -->
        <el-table-column label="操作" width="196" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-tooltip :content="denyTip('edit', actions)" :disabled="actions.edit" placement="top">
                <span class="btn-wrap">
                  <el-button link type="primary" :disabled="!actions.edit" @click="openEdit(row)">
                    编辑
                  </el-button>
                </span>
              </el-tooltip>
              <!-- 审核 / 反审核：按审核状态决定哪个按钮出现，权限各自独立（audit / unaudit） -->
              <el-tooltip
                v-if="!row.audited"
                :content="actions.audit ? '填写审核人 / 审核时间并提交' : denyTip('audit', actions)"
                placement="top"
              >
                <span class="btn-wrap">
                  <el-button link type="warning" :disabled="!actions.audit" @click="openAudit(row)">
                    审核
                  </el-button>
                </span>
              </el-tooltip>
              <el-tooltip
                v-else
                :content="actions.unaudit ? '清空审核人 / 审核时间，回到待审核' : denyTip('unaudit', actions)"
                placement="top"
              >
                <span class="btn-wrap">
                  <el-button link type="info" :disabled="!actions.unaudit" @click="unaudit(row)">
                    反审核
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

      <div class="table-foot">
        <span class="sub">共 {{ total }} 个部门</span>
        <span class="sub">
          备用列：Fvar1–Fvar20（nvarchar 255）· Fnum1–Fnum5（numeric 19,6）在「编辑」里维护
        </span>
      </div>
      </div>
    </div>

    <!-- 新增 / 编辑部门：字段与 department 表一一对应 -->
    <el-drawer
      v-model="drawerVisible"
      :title="editing ? '编辑部门' : '新增部门'"
      size="660px"
      destroy-on-close
    >
      <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
        <div class="drawer-form-grid">
          <el-form-item label="部门编号" prop="number">
            <el-input v-model="form.number" placeholder="例如：D001" maxlength="50" show-word-limit />
            <div class="field-tip">对应列 Number（nvarchar 50），唯一</div>
          </el-form-item>

          <el-form-item label="部门名称" prop="name">
            <el-input v-model="form.name" placeholder="例如：财务部" maxlength="50" show-word-limit />
            <div class="field-tip">对应列 Name（nvarchar 50），唯一</div>
          </el-form-item>

          <!-- 第二行：建档信息紧跟在编号 / 名称之后；创建人新增即锁定为当前登录用户，建档后同样只读 -->
          <el-form-item label="创建人" prop="creator">
            <el-input
              v-model="form.creator"
              disabled
              :placeholder="creatorPlaceholder"
              maxlength="150"
            >
              <template #prefix><el-icon><User /></el-icon></template>
            </el-input>
            <div class="field-tip">
              {{ editing
                ? '创建人建档后不可修改；仅展示建档人（对应列 FBiller，存用户数字内码）'
                : '自动取当前登录用户，不可修改（对应列 FBiller，保存时反查成用户数字内码）' }}
            </div>
          </el-form-item>

          <el-form-item label="创建日期">
            <!-- 建档信息：打开抽屉即填当前系统时间，锁死不可改（对应列 FBillDate） -->
            <el-date-picker
              v-model="form.billDate"
              type="datetime"
              value-format="YYYY-MM-DD HH:mm:ss"
              :placeholder="editing ? '未记录' : '自动取当前系统时间'"
              disabled
              :clearable="false"
              style="width: 100%"
            />
            <div class="field-tip">自动取当前系统时间，建档后不可修改（对应列 FBillDate）</div>
          </el-form-item>

          <el-form-item label="分类 ID">
            <el-input-number v-model="form.kindId" :min="0" :controls="false" style="width: 100%" />
            <div class="field-tip">对应列 FKindid（int，默认 0）</div>
          </el-form-item>

          <el-form-item label="状态">
            <el-select v-model="form.state" style="width: 100%">
              <el-option v-for="item in states" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
            <div class="field-tip">对应列 FState（char 1，默认 '1'）</div>
          </el-form-item>
        </div>

        <el-collapse class="extra-collapse">
          <el-collapse-item name="extra">
            <template #title>
              <span class="extra-title">备用字段（Fvar1–Fvar20 / Fnum1–Fnum5）</span>
            </template>
            <div class="drawer-form-grid">
              <el-form-item v-for="key in VAR_KEYS" :key="key" :label="`备用字符 ${key.slice(3)}`">
                <el-input v-model="form[key]" maxlength="255" placeholder="可空，最长 255" />
              </el-form-item>
              <el-form-item v-for="key in NUM_KEYS" :key="key" :label="`备用数值 ${key.slice(3)}`">
                <el-input v-model="form[key]" placeholder="可空，最多 6 位小数" />
              </el-form-item>
            </div>
          </el-collapse-item>
        </el-collapse>
      </el-form>

      <template #footer>
        <div class="drawer-footer">
          <el-button @click="drawerVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
        </div>
      </template>
    </el-drawer>

    <!-- 批量审核 / 批量反审核：搜索 + 多选，跨搜索累积已选 -->
    <AuditBatchDialog
      v-model="batchVisible"
      :mode="batchMode"
      entity="部门"
      :fetch-candidates="fetchBatchCandidates"
      :submit="submitBatch"
      @done="load"
    />

    <!--
      审核：只读展示当前行的全部字段，下面自动带出审核人（当前登录用户，显示用户名）
      与审核时间（当前系统时间，不可修改）；确认后写回 FCheck / FCheckDate 并刷新列表。
    -->
    <el-dialog
      v-model="auditVisible"
      title="审核部门"
      width="min(760px, 94vw)"
      class="audit-dialog"
      destroy-on-close
    >
      <div v-if="auditing" class="audit-body">
        <el-scrollbar max-height="44vh">
          <el-descriptions :column="2" border size="small" class="audit-desc">
            <el-descriptions-item v-for="item in auditItems" :key="item.label" :label="item.label">
              <span :class="item.mono ? 'mono' : ''">{{ item.value }}</span>
            </el-descriptions-item>
          </el-descriptions>
        </el-scrollbar>

        <div class="audit-fill">
          <div class="audit-fill-title">审核信息（自动填充，不可修改）</div>
          <el-form label-position="top" class="audit-fill-grid">
            <el-form-item label="审核人">
              <el-input :model-value="currentUsername" disabled>
                <template #prefix><el-icon><User /></el-icon></template>
              </el-input>
              <div class="field-tip">当前登录用户；提交时按该用户 id 写入审核人列 FCheck</div>
            </el-form-item>
            <el-form-item label="审核时间">
              <el-input :model-value="auditTime" disabled />
              <div class="field-tip">取当前系统时间，随审核一起写入 FCheckDate</div>
            </el-form-item>
          </el-form>
        </div>
      </div>
      <template #footer>
        <el-button @click="auditVisible = false">取消</el-button>
        <el-button type="primary" :loading="auditSaving" @click="submitAudit">确认审核</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { Checked, Grid, Plus, Refresh, RefreshLeft, Search, User } from '@element-plus/icons-vue'

import AuditBatchDialog from '@/components/AuditBatchDialog.vue'
import {
  auditDepartment,
  batchAuditDepartments,
  batchUnauditDepartments,
  createDepartment,
  deleteDepartment,
  fetchDepartments,
  unauditDepartment,
  updateDepartment,
} from '@/api/department'
import { useMenuStore } from '@/stores/menu'
import { usePageActive } from '@/utils/pageActive'
import { useUserStore } from '@/stores/user'
import type { BatchCandidate, Department } from '@/types'
import { nowText } from '@/utils/datetime'
import { denyTip, resolveActions } from '@/utils/permissions'

const userStore = useUserStore()
const menuStore = useMenuStore()
/** 本页是否在前台：pageActive 为 false 时不做后台补拉（见 utils/pageActive.ts） */
const pageActive = usePageActive()
/** 读：菜单可见即可查看；写（新增/编辑/删除）才要求 canManage —— 普通用户进来看只读列表 */
const canManage = computed(() => !!userStore.user?.canManage)
/** 增 / 删 / 改：管理员恒真，普通用户看操作权限位（见 utils/permissions.ts） */
const actions = computed(() => resolveActions(userStore.user))
/** 当前企业编号：列表按它隔离，页头展示出来 */
const enterpriseId = ref('')
/** 当前登录用户账号：新建部门时默认填进「创建人」 */
const currentUsername = computed(() => userStore.user?.username || '')
/** 创建人占位文案：编辑态是只读展示，值由 creatorDisplay() 兜底，不再给占位提示 */
const creatorPlaceholder = computed(() =>
  editing.value ? '' : '默认当前登录用户（不可修改）',
)
/** 已加载的数据版本：与 menuStore.dataVersion 不一致说明切换过企业，需要重拉 */
const loadedVersion = ref(-1)

/** 原表的备用列：Fvar1–Fvar20 / Fnum1–Fnum5（接口按 varN / numN 输出） */
const VAR_KEYS = Array.from({ length: 20 }, (_, index) => `var${index + 1}`)
const NUM_KEYS = Array.from({ length: 5 }, (_, index) => `num${index + 1}`)

const loading = ref(false)
const saving = ref(false)
const rows = ref<Department[]>([])
const total = ref(0)
const states = ref<{ value: string; label: string }[]>([
  { value: '1', label: '正常' },
  { value: 'd', label: '禁用' },
])
/** 审核状态下拉：由接口下发（pending=待审核 / passed=审核通过） */
const auditStatuses = ref<{ value: string; label: string }[]>([
  { value: 'pending', label: '待审核' },
  { value: 'passed', label: '审核通过' },
])
const query = reactive({ keyword: '', state: '', auditStatus: '' })

/** 是否有筛选条件（决定空列表的文案：还没建 vs 没搜到） */
const hasFilter = computed(
  () => !!(query.keyword.trim() || query.state || query.auditStatus),
)
const emptyText = computed(() =>
  hasFilter.value
    ? '没有符合条件的部门，试试调整或清空筛选条件'
    : '还没有部门，点击右上角「新增部门」创建',
)

const drawerVisible = ref(false)
const editing = ref<Department | null>(null)
const formRef = ref<FormInstance>()

/** 表单是 department 表的超集：核心列 + 25 个备用列 */
type FormState = Record<string, any>
const form = reactive<FormState>(blank())

const rules: FormRules = {
  number: [{ required: true, message: '请输入部门编号', trigger: 'blur' }],
  name: [{ required: true, message: '请输入部门名称', trigger: 'blur' }],
  // 新增必须填（默认已带当前用户）；编辑留空表示「不改动原值」，所以只在新增时校验
  creator: [
    {
      validator: (_rule, value, callback) => {
        if (!editing.value && !String(value || '').trim()) {
          callback(new Error('请输入创建人（系统账号）'))
          return
        }
        callback()
      },
      trigger: 'blur',
    },
  ],
}

function blank(): FormState {
  const base: FormState = {
    number: '',
    name: '',
    kindId: 0,
    // 创建人录的是**用户名**，新增默认当前登录用户；保存时后端反查成数字内码。
    // 审核人 / 审核日期已从表单下线，这里不再有对应键（后端也不接收）。
    creator: currentUsername.value,
    // 打开抽屉即填当前系统时间；字段锁死，提交的就是这个值
    billDate: nowText(),
    state: '1',
  }
  VAR_KEYS.forEach((key) => (base[key] = ''))
  NUM_KEYS.forEach((key) => (base[key] = ''))
  return base
}

async function load() {
  // 先记版本再发请求：请求期间若又切了企业，本次结果会在 ensureFresh 里被判过期
  loadedVersion.value = menuStore.dataVersion
  loading.value = true
  try {
    const res = await fetchDepartments({
      keyword: query.keyword.trim(),
      state: query.state,
      auditStatus: query.auditStatus,
    })
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '部门加载失败')
      return
    }
    rows.value = res.data.list || []
    total.value = res.data.total || 0
    if (res.data.states?.length) states.value = res.data.states
    if (res.data.auditStatuses?.length) auditStatuses.value = res.data.auditStatuses
    enterpriseId.value = res.data.enterpriseId || userStore.user?.enterpriseId || ''
  } catch {
    // 错误提示已由拦截器统一处理
  } finally {
    loading.value = false
  }
}

function search() {
  load()
}

/** 重置：清空关键字 / 状态 / 审核状态，再按无条件重新查询 */
function reset() {
  query.keyword = ''
  query.state = ''
  query.auditStatus = ''
  load()
}

function openCreate() {
  editing.value = null
  Object.assign(form, blank())
  drawerVisible.value = true
}

/** 只读状态下的创建人展示：姓名（账号）；两者都缺就回退「未记录」 */
function creatorDisplay(row: Department): string {
  const name = (row.creatorName || '').trim()
  const account = (row.creator || '').trim()
  if (name && account && name !== account) return `${name}（${account}）`
  return name || account || '未记录'
}

/* ------------------------------------------------------------ 审核 */
const auditVisible = ref(false)
/** 正在审核的行：弹窗里的「全部字段」都从它来 */
const auditing = ref<Department | null>(null)
const auditSaving = ref(false)
/** 审核时间：打开弹窗即填当前系统时间，字段锁死（真正落库以服务端时间为准） */
const auditTime = ref('')

interface AuditItem {
  label: string
  value: string
  mono?: boolean
}

/** 弹窗里的字段清单：核心列 + 有值的备用列（空备用列不列，避免 25 行干扰） */
const auditItems = computed<AuditItem[]>(() => {
  const row = auditing.value
  if (!row) return []
  const items: AuditItem[] = [
    { label: '内码', value: String(row.id), mono: true },
    { label: '部门编号', value: row.number || '—', mono: true },
    { label: '部门名称', value: row.name || '—' },
    { label: '分类 ID', value: String(row.kindId ?? 0) },
    { label: '状态', value: row.stateLabel || (row.state === 'd' ? '禁用' : '正常') },
    { label: '创建人', value: creatorDisplay(row) },
    { label: '创建日期', value: row.billDate || '—' },
  ]
  VAR_KEYS.forEach((key, index) => {
    const value = String((row as Record<string, any>)[key] || '')
    if (value) items.push({ label: `备用字符 ${index + 1}`, value })
  })
  NUM_KEYS.forEach((key, index) => {
    const value = String((row as Record<string, any>)[key] || '')
    if (value) items.push({ label: `备用数值 ${index + 1}`, value, mono: true })
  })
  return items
})

/** 反审核：清空审核人 / 审核时间，回到待审核（需二次确认，避免误点） */
async function unaudit(row: Department) {
  try {
    await ElMessageBox.confirm(
      `确定反审核部门「${row.name}」吗？反审核后审核人 / 审核时间会被清空，需要重新审核。`,
      '反审核',
      { type: 'warning', confirmButtonText: '反审核', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  const res = await unauditDepartment(row.id)
  if (res.code !== 200) {
    ElMessage.error(res.msg || '反审核失败')
    return
  }
  ElMessage.success('部门已反审核')
  await load()
}

/* ------------------------------------------------------------ 批量审核 */
const batchVisible = ref(false)
const batchMode = ref<'audit' | 'unaudit'>('audit')

function openBatch(mode: 'audit' | 'unaudit') {
  batchMode.value = mode
  batchVisible.value = true
}

/** 候选数据：审核只看待审核、反审核只看已审核（与单条按钮的显示规则一致） */
async function fetchBatchCandidates({ keyword, mode }: { keyword: string; mode: 'audit' | 'unaudit' }) {
  const res = await fetchDepartments({
    keyword,
    auditStatus: mode === 'audit' ? 'pending' : 'passed',
  })
  const list: BatchCandidate[] = (res.data?.list || []).map((item) => ({
    id: item.id,
    number: item.number,
    name: item.name,
  }))
  return { list, total: res.data?.total ?? list.length }
}

function submitBatch(ids: number[]) {
  return batchMode.value === 'audit'
    ? batchAuditDepartments(ids)
    : batchUnauditDepartments(ids)
}

function openAudit(row: Department) {
  auditing.value = row
  auditTime.value = nowText()
  auditVisible.value = true
}

async function submitAudit() {
  const row = auditing.value
  if (!row) return
  auditSaving.value = true
  try {
    // 不传审核人 / 审核时间：由后端按当前登录用户与服务器时间写入，前端只管确认
    const res = await auditDepartment(row.id)
    if (res.code !== 200) {
      ElMessage.error(res.msg || '审核失败')
      return
    }
    ElMessage.success('部门已审核')
    auditVisible.value = false
    // 刷新列表：审核人 / 审核日期列更新，该行的「审核」按钮消失
    await load()
  } catch {
    // 拦截器已提示
  } finally {
    auditSaving.value = false
  }
}

function openEdit(row: Department) {
  editing.value = row
  // creator 在编辑态只读、也不提交，所以这里放「展示串」而不是账号；
  // 新增态仍由 blank() 填当前登录用户的账号（会提交给后端反查）
  Object.assign(form, blank(), row, {
    creator: creatorDisplay(row),
    // 历史数据可能没有建档时间：留空 + 占位「未记录」，不拿当前时间冒充
    billDate: row.billDate || '',
  })
  drawerVisible.value = true
}

async function submit() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  // 只提交表里存在的列；后端对空串会转成 NULL
  const payload: Record<string, any> = {
    number: form.number,
    name: form.name,
    kindId: form.kindId,
    billDate: form.billDate || '',
    state: form.state,
  }
  // 创建人只在**新增**时提交（传账号文本，后端反查成数字内码写 FBiller）；
  // 编辑模式该字段只读，不提交 → 后端也忽略它，建档信息不会被改写。
  const creator = String(form.creator || '').trim()
  if (!editing.value && creator) payload.creator = creator
  VAR_KEYS.forEach((key) => (payload[key] = form[key] ?? ''))
  NUM_KEYS.forEach((key) => (payload[key] = form[key] ?? ''))

  saving.value = true
  try {
    const res = editing.value
      ? await updateDepartment(editing.value.id, payload)
      : await createDepartment(payload)
    if (res.code !== 200) {
      ElMessage.error(res.msg || '保存失败')
      return
    }
    ElMessage.success(editing.value ? '部门已更新' : '部门已创建')
    drawerVisible.value = false
    await load()
  } catch (error: any) {
    if (error?.message) ElMessage.error(error.message)
  } finally {
    saving.value = false
  }
}

async function remove(row: Department) {
  try {
    await ElMessageBox.confirm(`确定删除部门「${row.name}」（编号 ${row.number}）吗？`, '删除部门', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  const res = await deleteDepartment(row.id)
  if (res.code !== 200) {
    ElMessage.error(res.msg || '删除失败')
    return
  }
  ElMessage.success('部门已删除')
  await load()
}

/** 版本对不上就重拉：切换企业后部门列表必须换成新企业的 */
function ensureFresh() {
  if (loadedVersion.value === menuStore.dataVersion) return
  load()
}

onMounted(load)
// keep-alive 唤回不会重新 mount，这里补一次版本校验
onActivated(ensureFresh)
// 页面停留期间也可能切企业。
// 注意加 pageActive 守卫：本页被 keep-alive 挂起时（人在别的页面切了企业）
// 不能在这里补拉 —— 否则这条请求会被记成「当前页面」的模块（曾经导致
// 新企业日志里多出一条「企业信息 · 查询 · 部门」）。回到本页由 onActivated 补。
watch(() => menuStore.dataVersion, () => {
  if (!pageActive.value) return
  ensureFresh()
})
</script>

<style scoped>
.btn-wrap {
  display: inline-flex;
}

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

.title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.page-subtitle code {
  font-family: 'JetBrains Mono', Consolas, monospace;
  font-size: 12px;
  color: #0f766e;
}

.id-text {
  color: #94a3b8;
  font-size: 12px;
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

.row-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.table-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 2px 0;
  font-size: 12px;
}

.extra-collapse {
  border-top: 1px solid var(--erp-border);
  margin-top: 4px;
}

.extra-title {
  font-size: 13px;
  color: #475569;
}

.field-tip {
  font-size: 11px;
  color: #94a3b8;
  line-height: 1.5;
  margin-top: 2px;
}

/* 审核弹窗：上半部分是只读字段清单，下半部分是自动填充的审核信息 */
.audit-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.audit-desc :deep(.el-descriptions__label) {
  width: 96px;
  color: #64748b;
  font-weight: 500;
  background: #f8fafc;
}

.audit-fill {
  border-top: 1px dashed var(--erp-border);
  padding-top: 12px;
}

.audit-fill-title {
  font-size: 12px;
  color: #64748b;
  margin-bottom: 8px;
}

.audit-fill-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 16px;
}
</style>
