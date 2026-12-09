<template>
  <div class="employee-bind">
    <!--
      「员工绑定」：远程实时搜索（逐字输入即查），从员工表里选一名员工。
      用 el-select 的 remote 模式，loading / 无匹配文案由组件自带。
      两类不可选，直接在下拉里置灰并说明原因：
        · 已被别的账号占用 → 「已绑定 xxx」；
        · 未审核通过 / 已离职 → 「待审核」「已离职」（后端绑定接口同样会拦）
    -->
    <el-select
      :model-value="props.modelValue ?? undefined"
      filterable
      remote
      clearable
      reserve-keyword
      :remote-method="onSearch"
      :loading="loading"
      :placeholder="props.placeholder || '输入员工号 / 姓名实时搜索'"
      :no-match-text="'没有匹配的员工，试试完整员工号或姓名'"
      :no-data-text="'没有匹配的员工，试试完整员工号或姓名'"
      loading-text="正在搜索员工…"
      popper-class="employee-bind-popper"
      class="bind-select"
      @change="onChange"
      @visible-change="onVisible"
    >
      <el-option
        v-for="item in options"
        :key="item.id"
        :value="item.id"
        :label="`${item.number || '无编号'} · ${item.name || '未命名'}`"
        :disabled="isTaken(item) || isBlocked(item)"
      >
        <div class="emp-option">
          <span class="emp-no mono">{{ item.number || '—' }}</span>
          <span class="emp-name">{{ item.name || '未命名' }}</span>
          <span class="emp-depa">{{ item.depaName || '未分配部门' }}</span>
          <!-- 重复绑定：给出占用者账号，避免用户反复试同一个员工 -->
          <el-tag v-if="isTaken(item)" size="small" type="info" effect="plain">
            已绑定 {{ item.boundUserName }}
          </el-tag>
          <!-- 不可绑：未审核 / 离职，与后端「审核通过且在职能绑」口径一致 -->
          <el-tag v-else-if="isBlocked(item)" size="small" type="warning" effect="plain">
            {{ blockLabel(item) }}
          </el-tag>
          <el-tag v-else-if="item.id === props.modelValue" size="small" type="success" effect="plain">
            当前绑定
          </el-tag>
        </div>
      </el-option>
    </el-select>

    <!-- 数据来源：明确告诉用户账号 / 昵称是谁带出来的 -->
    <div v-if="bound" class="bind-source">
      <el-icon class="bind-icon"><Link /></el-icon>
      <span>
        已绑定 <strong>{{ bound.number }}</strong> · {{ bound.name }}
        <span class="bind-from">（来源：员工管理）</span>
      </span>
      <el-button link type="primary" size="small" @click="clear">解绑</el-button>
    </div>
    <div v-else class="field-tip">
      仅可绑定<strong>审核通过且在职</strong>的员工；绑定后账号默认填员工号（可修改，账号与员工号相互独立），
      昵称默认取员工姓名；不绑定则手动填写。
    </div>

    <!-- 当前绑定的员工已不满足条件（被反审核 / 离职）：解释账号为什么被禁用 -->
    <div v-if="bound && bound.bindable === false && bound.bindBlockReason" class="field-tip danger">
      {{ bound.bindBlockReason }}
    </div>

    <div v-if="tips" class="field-tip warn">{{ tips }}</div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Link } from '@element-plus/icons-vue'

import { lookupEmployees } from '@/api/employee'
import type { EmployeeBinding, EmployeeLookupItem } from '@/types'

const props = defineProps<{
  /** 已绑定的员工内码（null = 未绑定） */
  modelValue: number | null
  /** 当前绑定（或刚选中的）员工，用于回填下拉选项与「数据来源」展示 */
  current?: EmployeeBinding | null
  placeholder?: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: number | null): void
  /** 选中 / 解绑后把员工对象交给上层，用于联动账号与昵称 */
  (e: 'change', value: EmployeeBinding | null): void
}>()

const loading = ref(false)
const options = ref<EmployeeLookupItem[]>([])
const tips = ref('')
/** 搜索序号：慢请求回来时如果已经不是最新一次搜索，直接丢弃，避免结果串台 */
let seq = 0
let timer: ReturnType<typeof setTimeout> | undefined

const bound = computed(() => (props.current && props.modelValue === props.current.id ? props.current : null))

/** 员工已被别的账号占用（自己当前绑定的那个不算） */
function isTaken(item: EmployeeLookupItem): boolean {
  return item.bound && item.id !== props.modelValue
}

/** 员工不可绑：未审核通过或已离职（后端 bindable 判定，缺省按可绑处理以兼容旧载荷） */
function isBlocked(item: EmployeeBinding): boolean {
  return item.bindable === false
}

/** 不可绑原因的短标签：审核优先（未审核的员工连在不在职都还没确认） */
function blockLabel(item: EmployeeBinding): string {
  return item.audited === false ? '待审核' : '已离职'
}

/** 始终保留当前绑定项：搜索换关键字后，下拉里也要能显示「当前绑的是谁」 */
function withCurrent(list: EmployeeLookupItem[]): EmployeeLookupItem[] {
  const current = props.current
  if (!current || list.some((item) => item.id === current.id)) return list
  return [{ ...current, bound: false, boundUserId: '', boundUserName: '' }, ...list]
}

async function fetchOptions(keyword: string) {
  const current = ++seq
  loading.value = true
  tips.value = ''
  try {
    const res = await lookupEmployees(keyword, 20)
    if (current !== seq) return
    if (res.code !== 200 || !res.data) {
      options.value = withCurrent([])
      tips.value = res.msg || '员工列表加载失败，请稍后重试'
      return
    }
    options.value = withCurrent(res.data.list || [])
    if (res.data.hasMore) tips.value = '匹配员工较多，只显示前 20 位，请输入更完整的员工号或姓名'
  } catch (error: any) {
    if (current !== seq) return
    options.value = withCurrent([])
    tips.value = error?.message || '员工列表加载失败，请稍后重试'
  } finally {
    if (current === seq) loading.value = false
  }
}

/** 逐字搜索：240ms 防抖，避免每敲一个字母都打一次接口 */
function onSearch(keyword: string) {
  if (timer) clearTimeout(timer)
  loading.value = true
  timer = setTimeout(() => fetchOptions((keyword || '').trim()), 240)
}

function onVisible(open: boolean) {
  if (open && !options.value.length) fetchOptions('')
}

function onChange(value: number | null) {
  if (value === null || value === undefined) {
    emit('update:modelValue', null)
    emit('change', null)
    return
  }
  const picked = options.value.find((item) => item.id === value) || null
  // 双保险：下拉项已置灰，这里再拦一次，避免键盘 / 浏览器自动填充绕过
  if (picked && isBlocked(picked)) {
    tips.value = picked.bindBlockReason || '该员工未审核通过或已离职，不能绑定'
    emit('update:modelValue', null)
    emit('change', null)
    return
  }
  tips.value = ''
  emit('update:modelValue', value)
  emit('change', picked)
}

/** 解绑：清空选中项，账号 / 昵称由上层恢复可编辑（不改动已填内容） */
function clear() {
  emit('update:modelValue', null)
  emit('change', null)
}

// 打开抽屉时先把当前绑定塞进选项，否则 el-select 只能显示一个内码数字
watch(
  () => props.current,
  (current) => {
    if (current && !options.value.some((item) => item.id === current.id)) {
      options.value = withCurrent(options.value)
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer)
})

defineExpose({ reload: () => fetchOptions('') })
</script>

<style scoped>
.employee-bind {
  width: 100%;
}

.bind-select {
  width: 100%;
  /* inline-block 会按文字基线排，多出 1px 左右的行间空隙；
     改成 block 后与同行的 el-input 完全同基线 */
  display: block;
}

.emp-option {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.emp-no {
  flex: none;
  font-size: 12px;
  color: #475569;
}

.emp-name {
  flex: none;
  font-weight: 500;
}

.emp-depa {
  flex: 1;
  min-width: 0;
  font-size: 11px;
  color: #94a3b8;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.bind-source {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 4px;
  font-size: 11px;
  color: #16a34a;
  line-height: 1.6;
}

.bind-icon {
  font-size: 12px;
}

.bind-from {
  color: #94a3b8;
}

.field-tip {
  font-size: 11px;
  color: #94a3b8;
  line-height: 1.5;
  margin-top: 2px;
}

.field-tip.warn {
  color: #d97706;
}

/* 当前绑定已失效（员工被反审核 / 离职）：账号被联动禁用，用警示色说明原因 */
.field-tip.danger {
  color: #dc2626;
}
</style>
