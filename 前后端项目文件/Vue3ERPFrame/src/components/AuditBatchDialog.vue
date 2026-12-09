<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="min(760px, 94vw)"
    class="audit-batch-dialog"
    destroy-on-close
    @update:model-value="onVisibleChange"
  >
    <div class="batch-toolbar">
      <el-input
        v-model="keyword"
        :prefix-icon="Search"
        :placeholder="entity === '员工' ? '搜索编号 / 姓名 / 身份证' : '搜索编号 / 名称'"
        clearable
        style="width: 240px"
        @keyup.enter="search"
        @clear="search"
      />
      <el-button type="primary" :icon="Search" @click="search">查询</el-button>
      <el-button link type="primary" :disabled="!rows.length" @click="selectAllVisible">
        全选当前结果
      </el-button>
      <span class="batch-hint">仅列出{{ mode === 'audit' ? '未审核' : '已审核' }}的{{ entity }}</span>
    </div>

    <el-table
      :data="rows"
      v-loading="loading"
      row-key="id"
      size="small"
      max-height="46vh"
      :empty-text="emptyText"
      @row-click="onRowClick"
    >
      <el-table-column width="46" align="center">
        <template #default="{ row }">
          <el-checkbox
            :model-value="selected.has(row.id)"
            @change="(value) => toggle(row, !!value)"
            @click.stop
          />
        </template>
      </el-table-column>
      <el-table-column label="编号" width="160" prop="number">
        <template #default="{ row }">
          <span class="mono">{{ row.number }}</span>
        </template>
      </el-table-column>
      <el-table-column label="名称" min-width="180" prop="name" show-overflow-tooltip />
      <el-table-column v-if="entity === '员工'" label="部门" min-width="140">
        <template #default="{ row }">
          <span class="sub">{{ row.extra || '未分配' }}</span>
        </template>
      </el-table-column>
    </el-table>

    <div class="batch-foot">
      <span class="sub">
        共 {{ total }} 条<template v-if="total > rows.length">
          ，当前仅列出前 {{ rows.length }} 条，可用搜索缩小范围</template
        >
      </span>
      <span class="batch-picked">
        已选 <b>{{ selected.size }}</b> 条
        <el-button v-if="selected.size" link type="primary" @click="selected.clear()">清空</el-button>
      </span>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="!selected.size" @click="confirm">
        确认{{ mode === 'audit' ? '审核' : '反审核' }}（{{ selected.size }}）
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
/**
 * 批量审核 / 批量反审核弹窗（部门、员工共用）。
 *
 * 交互口径：
 *  · 列表只展示目标状态的数据：审核 → 未审核；反审核 → 已审核；
 *  · 勾选写进 `selected`（跨搜索保留）——搜索后勾的行也进待处理集合；
 *  · 「全选当前结果」只对当前列表生效，不清空此前的选择；
 *  · 确认后统一提交 ids，由后端逐条判断（状态已变化的计入 skipped）。
 */
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Search } from '@element-plus/icons-vue'
import type { BatchCandidate } from '@/types'

const props = defineProps<{
  modelValue: boolean
  mode: 'audit' | 'unaudit'
  /** 业务对象名称，用于标题与提示（部门 / 员工） */
  entity: string
  fetchCandidates: (params: {
    keyword: string
    mode: 'audit' | 'unaudit'
  }) => Promise<{ list: BatchCandidate[]; total: number }>
  submit: (ids: number[]) => Promise<{ code: number; msg?: string }>
}>()

const emit = defineEmits<{
  'update:modelValue': [boolean]
  done: []
}>()

const rows = ref<BatchCandidate[]>([])
const total = ref(0)
const loading = ref(false)
const saving = ref(false)
const keyword = ref('')
/** 待处理集合：跨搜索累积，id → 行（用于显示与提交） */
const selected = reactive(new Map<number, BatchCandidate>())

const title = computed(() =>
  props.mode === 'audit' ? `批量审核${props.entity}` : `批量反审核${props.entity}`,
)
const emptyText = computed(() =>
  props.mode === 'audit'
    ? `没有待审核的${props.entity}`
    : `没有已审核的${props.entity}`,
)

async function load() {
  loading.value = true
  try {
    const result = await props.fetchCandidates({ keyword: keyword.value.trim(), mode: props.mode })
    rows.value = result.list
    total.value = result.total
  } catch {
    // 拦截器已提示
  } finally {
    loading.value = false
  }
}

function search() {
  load()
}

function onVisibleChange(value: boolean) {
  emit('update:modelValue', value)
}

function onRowClick(row: BatchCandidate) {
  toggle(row)
}

function toggle(row: BatchCandidate, checked?: boolean) {
  const next = checked === undefined ? !selected.has(row.id) : checked
  if (next) selected.set(row.id, row)
  else selected.delete(row.id)
}

function selectAllVisible() {
  rows.value.forEach((row) => selected.set(row.id, row))
}

async function confirm() {
  const ids = [...selected.keys()]
  if (!ids.length) {
    ElMessage.warning('请先勾选要处理的记录')
    return
  }
  saving.value = true
  try {
    const res = await props.submit(ids)
    if (res.code !== 200) {
      ElMessage.error(res.msg || '操作失败')
      return
    }
    ElMessage.success(res.msg || '已处理')
    selected.clear()
    emit('update:modelValue', false)
    emit('done')
  } catch {
    // 拦截器已提示
  } finally {
    saving.value = false
  }
}

watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    keyword.value = ''
    selected.clear()
    rows.value = []
    total.value = 0
    load()
  },
)
</script>

<style scoped>
.batch-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}

.batch-hint {
  font-size: 12px;
  color: #94a3b8;
}

.batch-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-top: 10px;
  font-size: 12px;
}

.batch-picked {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #475569;
}

.batch-picked b {
  color: var(--erp-primary);
}

.sub {
  color: #64748b;
}

.mono {
  font-family: 'JetBrains Mono', Consolas, monospace;
  font-size: 12px;
  color: #0f766e;
}
</style>
