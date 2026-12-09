<template>
  <div class="page">
    <!-- 整页一块面板：查询区与列表之间没有卡片缝隙（与用户管理 / 菜单管理一致） -->
    <div class="panel">
      <div class="panel-head">
        <div class="head-main">
          <div class="title-row">
            <h2 class="page-title">员工管理</h2>
            <el-tag size="small" effect="plain">共 {{ total }} 人</el-tag>
          </div>
          <p class="page-subtitle">
            数据源 <code>dbo.employee</code>（48 列）；<strong>按企业隔离</strong>，编号在本企业内唯一（编号 + 企业联合唯一），部门按内码关联
          </p>
        </div>
        <div class="head-actions toolbar-right">
          <el-input
            v-model="query.keyword"
            placeholder="搜索编号 / 姓名 / 身份证"
            :prefix-icon="Search"
            clearable
            style="width: 220px"
            @keyup.enter="search"
            @clear="search"
          />
          <el-select
            v-model="query.depaId"
            placeholder="全部部门"
            clearable
            filterable
            style="width: 150px"
            @change="search"
          >
            <el-option
              v-for="item in depaOptions"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
          <el-select
            v-model="query.state"
            placeholder="全部状态"
            clearable
            style="width: 120px"
            @change="search"
          >
            <el-option v-for="item in states" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <!-- 审核状态：待审核 / 审核通过（与部门列表同一口径） -->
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
              <el-button plain :icon="Checked" :disabled="!actions.audit" @click="openBatch('audit')">
                批量审核
              </el-button>
            </span>
          </el-tooltip>
          <el-tooltip :content="denyTip('unaudit', actions)" :disabled="actions.unaudit" placement="top">
            <span class="btn-wrap">
              <el-button plain :icon="RefreshLeft" :disabled="!actions.unaudit" @click="openBatch('unaudit')">
                批量反审核
              </el-button>
            </span>
          </el-tooltip>
          <el-tooltip :content="denyTip('add', actions)" :disabled="actions.add" placement="top">
            <span class="btn-wrap">
              <el-button type="primary" plain :icon="Plus" :disabled="!actions.add" @click="openCreate">
                新增员工
              </el-button>
            </span>
          </el-tooltip>
        </div>
      </div>

      <div class="panel-body">
        <el-table
          :data="rows"
          v-loading="loading"
          row-key="id"
          :empty-text="emptyText"
        >
          <el-table-column label="内码" width="76">
            <template #default="{ row }">
              <span class="id-text mono">{{ row.id }}</span>
            </template>
          </el-table-column>

          <el-table-column label="编号" width="120">
            <template #default="{ row }">
              <span class="mono code">{{ row.number }}</span>
            </template>
          </el-table-column>

          <el-table-column label="姓名" min-width="170">
            <template #default="{ row }">
              <div class="name-cell">
                <el-icon class="icon"><Postcard /></el-icon>
                <span class="name" :title="row.name">{{ row.name }}</span>
                <el-tag v-if="row.sex" size="small" effect="plain" :type="row.sex === '女' ? 'danger' : 'info'">
                  {{ row.sex }}
                </el-tag>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="部门" min-width="125" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="row.depaName">{{ row.depaName }}</span>
              <span v-else-if="row.depaId" class="sub">内码 {{ row.depaId }}</span>
              <span v-else class="text-muted">未分配</span>
            </template>
          </el-table-column>

          <el-table-column label="身份证号" width="175">
            <template #default="{ row }">
              <span class="mono sub">{{ row.idCard || '—' }}</span>
            </template>
          </el-table-column>

          <el-table-column label="人员类型" width="100" align="center">
            <template #default="{ row }">
              <el-tag v-if="row.typeLabel" size="small" effect="plain" type="warning">
                {{ row.typeLabel }}
              </el-tag>
              <span v-else class="text-muted">—</span>
            </template>
          </el-table-column>

          <el-table-column label="入职日期" width="110">
            <template #default="{ row }">
              <span class="sub">{{ (row.jobDate || '').slice(0, 10) || '—' }}</span>
            </template>
          </el-table-column>

          <el-table-column label="状态" width="88" align="center">
            <template #default="{ row }">
              <el-tag
                size="small"
                effect="plain"
                class="status-tag"
                :class="`is-${row.state === '0' ? 'resigned' : 'active'}`"
                :type="row.state === '0' ? 'danger' : 'success'"
              >
                {{ row.stateLabel || (row.state === '0' ? '离职' : '在职') }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column label="审核" width="96" align="center">
            <template #default="{ row }">
              <el-tooltip v-if="row.audited" :content="auditTipOf(row)" placement="top">
                <el-tag size="small" type="success" effect="plain">已审核</el-tag>
              </el-tooltip>
              <el-tag v-else size="small" type="info" effect="plain">待审核</el-tag>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="190" fixed="right">
            <template #default="{ row }">
              <div class="row-actions">
                <el-tooltip :content="denyTip('edit', actions)" :disabled="actions.edit" placement="top">
                  <span class="btn-wrap">
                    <el-button link type="primary" :disabled="!actions.edit" @click="openEdit(row)">
                      编辑
                    </el-button>
                  </span>
                </el-tooltip>
                <!-- 审核 / 反审核：按审核状态决定显示哪个，权限各自独立（audit / unaudit） -->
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

        <div class="pager">
          <el-pagination
            v-model:current-page="query.page"
            v-model:page-size="query.pageSize"
            :total="total"
            :page-sizes="[10, 20, 50]"
            layout="total, sizes, prev, pager, next"
            background
            @current-change="load"
            @size-change="search"
          />
        </div>
      </div>
    </div>

    <!-- 新增 / 编辑员工：字段与 employee 表一一对应 -->
    <el-drawer
      v-model="drawerVisible"
      :title="editing ? '编辑员工' : '新增员工'"
      size="660px"
      destroy-on-close
    >
      <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
        <div class="section-title">基本信息</div>
        <div class="drawer-form-grid">
          <el-form-item label="员工编号" prop="number">
            <el-input v-model="form.number" placeholder="例如：E0001" maxlength="100" show-word-limit />
            <div class="field-tip">对应列 number（nvarchar 100），全库唯一</div>
          </el-form-item>

          <el-form-item label="姓名" prop="name">
            <el-input v-model="form.name" placeholder="例如：张三" maxlength="255" show-word-limit />
            <div class="field-tip">对应列 name（nvarchar 255）</div>
          </el-form-item>

          <el-form-item label="性别">
            <el-select v-model="form.sex" placeholder="可不填" clearable style="width: 100%">
              <el-option label="男" value="男" />
              <el-option label="女" value="女" />
            </el-select>
          </el-form-item>

          <el-form-item label="学历">
            <el-select v-model="form.schoolage" placeholder="可不填" clearable filterable allow-create style="width: 100%">
              <el-option v-for="item in SCHOOLAGES" :key="item" :label="item" :value="item" />
            </el-select>
          </el-form-item>

          <el-form-item label="身份证号">
            <el-input v-model="form.idCard" placeholder="最多 100 个字符" maxlength="100" />
          </el-form-item>

          <el-form-item label="民族">
            <el-input v-model="form.nation" placeholder="例如：汉族" maxlength="100" />
          </el-form-item>

          <el-form-item label="出生日期">
            <el-date-picker
              v-model="form.birthDate"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="请选择"
              style="width: 100%"
            />
          </el-form-item>

          <el-form-item label="身份证有效期">
            <el-date-picker
              v-model="form.idCardDate"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="请选择"
              style="width: 100%"
            />
          </el-form-item>

          <el-form-item label="人员类型">
            <el-select v-model="form.type" placeholder="可不填" clearable style="width: 100%">
              <el-option v-for="item in types" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
            <div class="field-tip">对应列 type（char 1）</div>
          </el-form-item>

          <el-form-item label="状态">
            <el-select v-model="form.state" style="width: 100%">
              <el-option v-for="item in states" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
            <div class="field-tip">对应列 state（char 1，默认 '1' 在职）</div>
          </el-form-item>
        </div>

        <div class="section-title">工作信息</div>
        <div class="drawer-form-grid">
          <el-form-item label="部门" prop="depaId">
            <el-select
              v-model="form.depaId"
              placeholder="请选择部门"
              filterable
              clearable
              style="width: 100%"
              @change="onDepaChange"
            >
              <el-option
                v-for="item in depaOptions"
                :key="item.id"
                :label="`${item.name}（${item.number}）`"
                :value="item.id"
              />
            </el-select>
            <div class="field-tip">对应列 depaid（int，必填，未选落 0）</div>
          </el-form-item>

          <el-form-item label="人员部门编号">
            <el-input v-model="form.depaNumber" placeholder="选择部门后自动带出，可修改" maxlength="100" />
            <div class="field-tip">对应列 depanumber（nvarchar 100）</div>
          </el-form-item>

          <el-form-item label="职位 ID">
            <el-input-number v-model="form.jobId" :min="0" :controls="false" style="width: 100%" />
            <div class="field-tip">对应列 jobid（int，必填，未填落 0）</div>
          </el-form-item>

          <el-form-item label="入职日期">
            <el-date-picker
              v-model="form.jobDate"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="请选择"
              style="width: 100%"
            />
          </el-form-item>

          <el-form-item label="床位编号">
            <el-input v-model="form.bedNumber" placeholder="宿舍床位，可不填" maxlength="100" />
          </el-form-item>

          <el-form-item label="健康证有效期">
            <el-date-picker
              v-model="form.healthDate"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="请选择"
              style="width: 100%"
            />
          </el-form-item>

          <el-form-item label="离职日期">
            <el-date-picker
              v-model="form.dimissionTime"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="在职可留空"
              style="width: 100%"
            />
          </el-form-item>

          <el-form-item label="离职原因">
            <el-input v-model="form.reason" placeholder="离职时填写" maxlength="100" />
          </el-form-item>
        </div>

        <div class="section-title">联系方式</div>
        <div class="drawer-form-grid">
          <el-form-item label="省份">
            <el-input v-model="form.province" placeholder="例如：江苏省" maxlength="100" />
          </el-form-item>
          <el-form-item label="城市">
            <el-input v-model="form.city" placeholder="例如：苏州市" maxlength="100" />
          </el-form-item>
          <el-form-item label="地址">
            <el-input v-model="form.address" placeholder="详细地址" maxlength="100" />
          </el-form-item>
          <el-form-item label="邮件地址">
            <el-input v-model="form.email" placeholder="name@example.com" maxlength="100" />
            <div class="field-tip">对应列 fun（nvarchar 100，界面复用为邮件地址）</div>
          </el-form-item>
          <el-form-item label="备注" class="span-2">
            <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="255" show-word-limit />
          </el-form-item>
        </div>

        <div class="section-title">建档信息</div>
        <div class="drawer-form-grid">
          <el-form-item label="创建人">
            <!-- 新增即锁定为当前登录用户；编辑态展示建档人「姓名（账号）」，都不可改 -->
            <el-input :model-value="form.creator" disabled>
              <template #prefix><el-icon><User /></el-icon></template>
            </el-input>
            <div class="field-tip">
              对应列 FBiller（bigint）：新增时自动取当前登录用户，建档后不可修改
            </div>
          </el-form-item>

          <el-form-item label="创建日期">
            <!-- 建档时间：打开抽屉即填当前系统时间，锁死不可改（对应列 createdate） -->
            <el-input :model-value="form.createDate" disabled />
            <div class="field-tip">自动取当前系统时间，建档后不可修改</div>
          </el-form-item>

          <el-form-item label="类别">
            <el-input-number v-model="form.kindId" :min="0" :controls="false" style="width: 100%" />
            <div class="field-tip">对应列 fkindid（bigint，默认 0）</div>
          </el-form-item>
        </div>

        <el-collapse class="extra-collapse">
          <el-collapse-item name="extra">
            <template #title>
              <span class="extra-title">备用字段（Fvar1–Fvar10 / Fnum1–Fnum5）</span>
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
      entity="员工"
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
      title="审核员工"
      width="min(820px, 94vw)"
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
import { Checked, Plus, Postcard, Refresh, RefreshLeft, Search, User } from '@element-plus/icons-vue'

import AuditBatchDialog from '@/components/AuditBatchDialog.vue'
import {
  auditEmployee,
  batchAuditEmployees,
  batchUnauditEmployees,
  createEmployee,
  deleteEmployee,
  fetchEmployeeOptions,
  fetchEmployees,
  unauditEmployee,
  updateEmployee,
} from '@/api/employee'
import type { DepartmentOption, EmployeeOption } from '@/api/employee'
import { useMenuStore } from '@/stores/menu'
import { usePageActive } from '@/utils/pageActive'
import { useUserStore } from '@/stores/user'
import type { BatchCandidate, Employee } from '@/types'
import { nowText } from '@/utils/datetime'
import { denyTip, resolveActions } from '@/utils/permissions'

const userStore = useUserStore()
const menuStore = useMenuStore()
/** 本页是否在前台：pageActive 为 false 时不做后台补拉（见 utils/pageActive.ts） */
const pageActive = usePageActive()
/** 写操作（新增/编辑/删除）要管理员；普通用户被授权菜单后只能看 */
const canManage = computed(() => !!userStore.user?.canManage)
/** 增 / 删 / 改：管理员恒真，普通用户看操作权限位（见 utils/permissions.ts） */
const actions = computed(() => resolveActions(userStore.user))
const currentUsername = computed(() => userStore.user?.username || '')

/** 原表的备用列：Fvar1–Fvar10 / Fnum1–Fnum5（接口按 varN / numN 输出） */
const VAR_KEYS = Array.from({ length: 10 }, (_, index) => `var${index + 1}`)
const NUM_KEYS = Array.from({ length: 5 }, (_, index) => `num${index + 1}`)

const SCHOOLAGES = ['小学', '初中', '高中', '中专', '大专', '本科', '硕士', '博士']

const loading = ref(false)
const saving = ref(false)
const rows = ref<Employee[]>([])
const total = ref(0)
const states = ref<EmployeeOption[]>([
  { value: '1', label: '在职' },
  { value: '0', label: '离职' },
])
const types = ref<EmployeeOption[]>([
  { value: '1', label: '生产人员' },
  { value: '2', label: '非生产人员' },
])
/** 审核状态下拉：由列表接口下发（pending=待审核 / passed=审核通过） */
const auditStatuses = ref<EmployeeOption[]>([
  { value: 'pending', label: '待审核' },
  { value: 'passed', label: '审核通过' },
])
const depaOptions = ref<DepartmentOption[]>([])

/** 列表条件：页码 / 每页条数也在里面，改动后统一走 load */
const query = reactive({
  keyword: '',
  state: '',
  depaId: '' as number | '',
  /** 审核状态：pending=待审核 / passed=审核通过（空串=全部） */
  auditStatus: '',
  page: 1,
  pageSize: 10,
})

/** 是否有筛选条件（决定空列表的文案：还没建档 vs 没搜到） */
const hasFilter = computed(
  () => !!(query.keyword.trim() || query.state || query.depaId || query.auditStatus),
)
const emptyText = computed(() =>
  hasFilter.value
    ? '没有符合条件的员工，试试调整或清空筛选条件'
    : '还没有员工，点击右上角「新增员工」建档',
)

const drawerVisible = ref(false)
const editing = ref<Employee | null>(null)
const formRef = ref<FormInstance>()

type FormState = Record<string, any>
const form = reactive<FormState>(blank())

const rules: FormRules = {
  number: [
    { required: true, message: '请输入员工编号', trigger: 'blur' },
    { max: 100, message: '编号最多 100 个字符', trigger: 'blur' },
  ],
  name: [
    { required: true, message: '请输入姓名', trigger: 'blur' },
    { max: 255, message: '姓名最多 255 个字符', trigger: 'blur' },
  ],
}

function blank(): FormState {
  const base: FormState = {
    number: '',
    name: '',
    sex: '',
    schoolage: '',
    idCard: '',
    nation: '',
    birthDate: '',
    idCardDate: '',
    type: '',
    state: '1',
    depaId: undefined,
    depaNumber: '',
    jobId: 0,
    jobDate: '',
    bedNumber: '',
    healthDate: '',
    dimissionTime: '',
    reason: '',
    province: '',
    city: '',
    address: '',
    email: '',
    remark: '',
    kindId: 0,
    // 建档信息：创建人取当前登录用户、创建日期取当前时间，两个字段都锁死
    creator: currentUsername.value,
    createDate: nowText(),
  }
  VAR_KEYS.forEach((key) => (base[key] = ''))
  NUM_KEYS.forEach((key) => (base[key] = ''))
  return base
}

async function load() {
  loading.value = true
  try {
    const res = await fetchEmployees({
      keyword: query.keyword.trim(),
      state: query.state,
      depaId: query.depaId,
      auditStatus: query.auditStatus,
      page: query.page,
      pageSize: query.pageSize,
    })
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '员工加载失败')
      return
    }
    rows.value = res.data.list || []
    total.value = res.data.total || 0
    if (res.data.auditStatuses?.length) auditStatuses.value = res.data.auditStatuses
  } catch {
    // 错误提示已由拦截器统一处理
  } finally {
    loading.value = false
  }
}

/** 下拉选项（部门 / 状态 / 人员类型）：进页面拉一次，失败不影响列表 */
async function loadOptions() {
  try {
    const res = await fetchEmployeeOptions()
    if (res.code !== 200 || !res.data) return
    depaOptions.value = res.data.departments || []
    if (res.data.states?.length) states.value = res.data.states
    if (res.data.types?.length) types.value = res.data.types
  } catch {
    // 拦截器已提示
  }
}

function search() {
  query.page = 1
  load()
}

/** 重置：清空关键字 / 部门 / 状态 / 审核状态，页码回到 1 后重新查询 */
function reset() {
  query.keyword = ''
  query.state = ''
  query.depaId = ''
  query.auditStatus = ''
  query.page = 1
  load()
}

/** 选部门后自动带出「人员部门编号」（表里是独立列，带出后仍可手改） */
function onDepaChange(value: number | '') {
  const matched = depaOptions.value.find((item) => item.id === value)
  if (matched) form.depaNumber = matched.number
}

function openCreate() {
  editing.value = null
  Object.assign(form, blank())
  drawerVisible.value = true
}

/** 编辑态创建人展示「姓名（账号）」；缺失回退「未记录」 */
function creatorDisplay(row: Employee): string {
  const name = String(row.creatorName || '').trim()
  const account = String(row.creator || '').trim()
  if (name && account && name !== account) return `${name}（${account}）`
  return name || account || '未记录'
}

/* ------------------------------------------------------------ 审核 */
const auditVisible = ref(false)
/** 正在审核的行：弹窗里的「全部字段」都从它来 */
const auditing = ref<Employee | null>(null)
const auditSaving = ref(false)
/** 审核时间：打开弹窗即填当前系统时间，字段锁死（真正落库以服务端时间为准） */
const auditTime = ref('')

interface AuditItem {
  label: string
  value: string
  mono?: boolean
}

/** 列表里「已审核」标签的悬浮说明：审核人 · 时间 */
function auditTipOf(row: Employee): string {
  const who = String(row.auditorName || row.auditor || '').trim()
  const when = String(row.checkDate || '').trim()
  return [who ? `审核人：${who}` : '', when ? `审核时间：${when}` : ''].filter(Boolean).join(' · ') || '已审核'
}

/** 弹窗字段清单：员工表全部业务字段 + 有值的备用列 */
const auditItems = computed<AuditItem[]>(() => {
  const row = auditing.value
  if (!row) return []
  const depa = row.depaName
    ? row.depaName
    : row.depaId
      ? `内码 ${row.depaId}`
      : '未分配'
  const items: AuditItem[] = [
    { label: '内码', value: String(row.id), mono: true },
    { label: '员工编号', value: row.number || '—', mono: true },
    { label: '姓名', value: row.name || '—' },
    { label: '性别', value: row.sex || '—' },
    { label: '学历', value: row.schoolage || '—' },
    { label: '身份证号', value: row.idCard || '—', mono: true },
    { label: '出生日期', value: row.birthDate || '—' },
    { label: '身份证有效期', value: row.idCardDate || '—' },
    { label: '省份', value: row.province || '—' },
    { label: '城市', value: row.city || '—' },
    { label: '地址', value: row.address || '—' },
    { label: '入职日期', value: row.jobDate || '—' },
    { label: '部门', value: depa },
    { label: '职位内码', value: String(row.jobId ?? 0) },
    { label: '床位编号', value: row.bedNumber || '—' },
    { label: '健康证有效期', value: row.healthDate || '—' },
    { label: '人员类型', value: row.typeLabel || row.type || '—' },
    { label: '状态', value: row.stateLabel || (row.state === '0' ? '离职' : '在职') },
    { label: '民族', value: row.nation || '—' },
    { label: '邮件地址', value: row.email || '—' },
    { label: '备注', value: row.remark || '—' },
    { label: '离职原因', value: row.reason || '—' },
    { label: '离职日期', value: row.dimissionTime || '—' },
    { label: '创建人', value: creatorDisplay(row) },
    { label: '创建日期', value: row.createDate || '—' },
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
async function unaudit(row: Employee) {
  try {
    await ElMessageBox.confirm(
      `确定反审核员工「${row.name}」吗？反审核后审核人 / 审核时间会被清空，需要重新审核。` +
        '若该员工已绑定账号，账号会被同步禁用（解绑 / 重新启用需到用户管理处理）。',
      '反审核',
      { type: 'warning', confirmButtonText: '反审核', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  const res = await unauditEmployee(row.id)
  if (res.code !== 200) {
    ElMessage.error(res.msg || '反审核失败')
    return
  }
  // 提示由后端拼：反审核本身 + 「已同步禁用 N 个绑定账号」
  ElMessage.success(res.msg || '员工已反审核')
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
  const res = await fetchEmployees({
    keyword,
    auditStatus: mode === 'audit' ? 'pending' : 'passed',
    page: 1,
    // 弹窗里一次取够（上限 200）；更多时提示用搜索缩小范围
    pageSize: 200,
  })
  const list: BatchCandidate[] = (res.data?.list || []).map((item) => ({
    id: item.id,
    number: item.number,
    name: item.name,
    extra: item.depaName || '',
  }))
  return { list, total: res.data?.total ?? list.length }
}

function submitBatch(ids: number[]) {
  return batchMode.value === 'audit'
    ? batchAuditEmployees(ids)
    : batchUnauditEmployees(ids)
}

function openAudit(row: Employee) {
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
    const res = await auditEmployee(row.id)
    if (res.code !== 200) {
      ElMessage.error(res.msg || '审核失败')
      return
    }
    ElMessage.success('员工已审核')
    auditVisible.value = false
    // 刷新列表：审核标签变为「已审核」，该行的「审核」按钮消失
    await load()
  } catch {
    // 拦截器已提示
  } finally {
    auditSaving.value = false
  }
}

function openEdit(row: Employee) {
  editing.value = row
  Object.assign(form, blank(), row, {
    // 只读展示串，不提交（后端 update 忽略创建人）
    creator: creatorDisplay(row),
    // 历史数据可能没有建档时间：留空 + 锁死，不拿当前时间冒充
    createDate: row.createDate || '',
    depaId: row.depaId || undefined,
  })
  drawerVisible.value = true
}

async function submit() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  // 在职 → 离职：会联动禁用该员工绑定的账号，保存前先确认（避免误改状态把人锁在系统外）
  if (editing.value && editing.value.state !== '0' && form.state === '0') {
    try {
      await ElMessageBox.confirm(
        `确定把员工「${form.name}」改为离职吗？该员工绑定的账号会被同步禁用（只禁用，不解绑）。`,
        '改为离职',
        { type: 'warning', confirmButtonText: '确认离职', cancelButtonText: '取消' },
      )
    } catch {
      return
    }
  }

  // 只提交表里存在的列；空串走后端转 NULL
  const payload: Record<string, any> = {
    number: form.number,
    name: form.name,
    sex: form.sex,
    schoolage: form.schoolage,
    idCard: form.idCard,
    nation: form.nation,
    birthDate: form.birthDate || '',
    idCardDate: form.idCardDate || '',
    type: form.type,
    state: form.state,
    depaId: form.depaId || 0,
    depaNumber: form.depaNumber,
    jobId: form.jobId || 0,
    jobDate: form.jobDate || '',
    bedNumber: form.bedNumber,
    healthDate: form.healthDate || '',
    dimissionTime: form.dimissionTime || '',
    reason: form.reason,
    province: form.province,
    city: form.city,
    address: form.address,
    email: form.email,
    remark: form.remark,
    kindId: form.kindId || 0,
    createDate: form.createDate || '',
  }
  // 创建人只在新增时提交（传账号文本，后端反查成数字内码写 FBiller）
  if (!editing.value) payload.creator = currentUsername.value
  VAR_KEYS.forEach((key) => (payload[key] = form[key] ?? ''))
  NUM_KEYS.forEach((key) => (payload[key] = form[key] ?? ''))

  saving.value = true
  try {
    const res = editing.value
      ? await updateEmployee(editing.value.id, payload)
      : await createEmployee(payload)
    if (res.code !== 200) {
      ElMessage.error(res.msg || '保存失败')
      return
    }
    ElMessage.success(editing.value ? '员工已更新' : '员工已创建')
    drawerVisible.value = false
    await load()
  } catch (error: any) {
    if (error?.message) ElMessage.error(error.message)
  } finally {
    saving.value = false
  }
}

async function remove(row: Employee) {
  try {
    await ElMessageBox.confirm(
      `确定删除员工「${row.name}」（编号 ${row.number}）吗？` +
        '该员工绑定的账号会被一并删除并注销（无法恢复），删除后请勿再用其登录。',
      '删除员工',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
      },
    )
  } catch {
    return
  }
  const res = await deleteEmployee(row.id)
  if (res.code !== 200) {
    ElMessage.error(res.msg || '删除失败')
    return
  }
  ElMessage.success(res.msg || '员工已删除')
  // 删完当前页可能空了：往前退一页再拉，避免停在空白页
  if (rows.value.length === 1 && query.page > 1) query.page -= 1
  await load()
}

/** keep-alive 唤回时补一次数据刷新（菜单/企业切换后保证看到的是最新数据） */
const loadedVersion = ref(-1)
function ensureFresh() {
  if (loadedVersion.value === menuStore.dataVersion) return
  loadedVersion.value = menuStore.dataVersion
  load()
  loadOptions()
}

onMounted(() => {
  loadedVersion.value = menuStore.dataVersion
  load()
  loadOptions()
})
onActivated(ensureFresh)
// 同上：离开本页时不后台补拉（避免把请求记到当前所在页面的模块名下）
watch(() => menuStore.dataVersion, () => {
  if (!pageActive.value) return
  ensureFresh()
})
</script>

<style scoped>
.btn-wrap {
  display: inline-flex;
}

/* 一整块面板：与用户管理 / 菜单管理同一套数值 */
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
  gap: 4px;
}

.tiny {
  font-size: 11px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 14px;
}

/* 抽屉里的分节标题：与部门 / 角色抽屉的字号保持一致 */
.section-title {
  margin: 6px 0 10px;
  font-size: 13px;
  font-weight: 600;
  color: var(--erp-text);
}

.extra-collapse {
  margin-top: 4px;
  border-top: 1px dashed var(--erp-border);
}

.extra-title {
  font-size: 12px;
  color: #64748b;
}

.drawer-form-grid :deep(.el-form-item__content) {
  flex-direction: column;
  align-items: stretch;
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
  width: 104px;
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
