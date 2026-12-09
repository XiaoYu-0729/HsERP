<template>
  <div class="page">
    <div class="panel">
      <div class="panel-head">
        <div class="head-main">
          <h2 class="page-title">操作日志</h2>
          <p class="page-subtitle">
            记录「谁 / 在哪个企业 / 进入哪个模块 / 点了什么按钮 / 结果如何」；数据范围限当前企业（{{ enterpriseLabel }}）
          </p>
          <div class="summary">
            <span class="stat">共 <b>{{ total }}</b> 条</span>
            <span class="divider">·</span>
            <span class="stat">
              本页成功 <b>{{ pageStats.success }}</b> · 失败 <b class="fail">{{ pageStats.fail }}</b>
            </span>
            <span class="divider">·</span>
            <span class="stat">时间{{ order === 'asc' ? '正序' : '倒序' }}</span>
            <span class="divider">·</span>
            <!-- 自动刷新：页面可见时每 15 秒静默重拉一次，新操作无需手动刷新即可出现 -->
            <span class="stat refresh-stat">
              自动刷新
              <el-switch v-model="autoRefresh" size="small" class="refresh-switch" />
              <span class="sub">{{ lastRefreshText }}</span>
            </span>
          </div>
        </div>

        <div class="toolbar-right">
          <el-input
            v-model="query.keyword"
            placeholder="用户账号 / 昵称 / 操作对象"
            :prefix-icon="Search"
            clearable
            style="width: 210px"
            @keyup.enter="search"
            @clear="search"
          />
          <el-select v-model="query.module" placeholder="全部模块" clearable filterable style="width: 150px" @change="search">
            <el-option v-for="item in modules" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <el-select v-model="query.action" placeholder="全部操作类型" clearable style="width: 140px" @change="search">
            <el-option v-for="item in actions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <el-select v-model="query.result" placeholder="全部结果" clearable style="width: 120px" @change="search">
            <el-option v-for="item in results" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <el-date-picker
            v-model="dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            range-separator="至"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            unlink-panels
            style="width: 240px"
            @change="onRangeChange"
          />
          <el-button type="primary" :icon="Search" @click="search">查询</el-button>
          <el-button :icon="Refresh" :loading="refreshing" @click="refreshNow">刷新</el-button>
          <el-button :icon="RefreshLeft" @click="reset">重置</el-button>
        </div>
      </div>

      <div class="panel-body">
        <el-table
          :data="list"
          v-loading="loading"
          row-key="id"
          :default-sort="{ prop: 'createdAt', order: 'descending' }"
          @sort-change="onSortChange"
        >
          <!-- 只允许「倒序 ⇄ 正序」两态：默认的三态会经过「未排序」，那一态没有业务含义 -->
          <el-table-column
            label="操作时间"
            prop="createdAt"
            width="170"
            sortable="custom"
            :sort-orders="['descending', 'ascending']"
          >
            <template #default="{ row }">
              <span class="mono">{{ row.createdAt }}</span>
            </template>
          </el-table-column>

          <el-table-column label="操作用户" min-width="210">
            <template #default="{ row }">
              <div class="user-cell">
                <el-avatar :size="28" class="avatar" :class="{ 'avatar-super': row.role === 'superuser' }">
                  {{ (row.nickname || row.username).slice(0, 1) }}
                </el-avatar>
                <div class="user-main">
                  <div class="name">
                    <span class="name-text">{{ row.nickname || row.username }}</span>
                    <el-tag size="small" effect="light" :type="roleTagType(row.role)" class="role-tag">
                      {{ roleLabel(row.role) }}
                    </el-tag>
                  </div>
                  <div class="mono sub">@{{ row.username }}</div>
                </div>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="所在企业" width="140">
            <template #default="{ row }">
              <div class="ellipsis" :title="`${row.enterpriseName}（${row.enterpriseId}）`">
                {{ row.enterpriseName || row.enterpriseId || '—' }}
              </div>
              <div class="mono sub">{{ row.enterpriseId || '—' }}</div>
            </template>
          </el-table-column>

          <!-- 进入的模块：模块本身 + （启用顶栏时）本次进入的顶栏菜单项。
               未启用顶栏的记录 topbarItem 为空，这里只显示模块名，不占第二行。 -->
          <el-table-column label="进入的模块" width="150">
            <template #default="{ row }">
              <div v-if="row.module || row.topbarItem" class="ellipsis" :title="navTitle(row)">
                {{ row.module || '—' }}
              </div>
              <div v-if="row.topbarItem" class="mono sub">顶栏 · {{ row.topbarItem }}</div>
              <span v-if="!row.module && !row.topbarItem" class="text-muted">—</span>
            </template>
          </el-table-column>

          <el-table-column label="点击的按钮" width="120">
            <template #default="{ row }">
              <el-tag v-if="row.button" size="small" effect="plain" type="info">{{ row.button }}</el-tag>
              <span v-else class="text-muted">—</span>
            </template>
          </el-table-column>

          <el-table-column label="操作类型" width="100">
            <template #default="{ row }">
              <el-tag size="small" effect="light" :type="actionTagType(row.action)">
                {{ row.actionLabel || row.action || '—' }}
              </el-tag>
            </template>
          </el-table-column>

          <!-- 操作对象：主行是对象摘要（列表查询记为「用户列表（12 条）」），
               副行是对象类型。没有摘要时只显示一个「—」，不再让孤零零的类型词
               （如「用户」）冒充对象。 -->
          <el-table-column label="操作对象" min-width="140">
            <template #default="{ row }">
              <div class="ellipsis" :title="row.target || row.targetType">{{ row.target || '—' }}</div>
              <div v-if="row.target && row.targetType" class="sub">{{ row.targetType }}</div>
            </template>
          </el-table-column>

          <el-table-column label="操作结果" width="150">
            <template #default="{ row }">
              <el-tooltip
                v-if="row.result === 'fail'"
                placement="top"
                :content="`code ${row.bizCode}｜${row.errorMsg || '操作失败'}`"
              >
                <el-tag size="small" effect="light" type="danger">失败</el-tag>
              </el-tooltip>
              <el-tag v-else size="small" effect="light" type="success">成功</el-tag>
              <span class="sub duration">· {{ row.durationMs }} ms</span>
            </template>
          </el-table-column>
        </el-table>

        <el-empty v-if="!loading && !list.length" description="当前企业在该时间范围内没有操作日志" />

        <div class="pager">
          <el-pagination
            v-model:current-page="query.page"
            v-model:page-size="query.pageSize"
            :total="total"
            :page-sizes="[10, 20, 50, 100]"
            layout="total, sizes, prev, pager, next, jumper"
            background
            @current-change="load"
            @size-change="search"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onDeactivated, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Refresh, RefreshLeft, Search } from '@element-plus/icons-vue'

import { fetchOperationLogs } from '@/api/log'
import { useUserStore } from '@/stores/user'
import type { OperationLogItem } from '@/types'
import { dateText } from '@/utils/datetime'
import { usePageActive } from '@/utils/pageActive'

const userStore = useUserStore()
/** 本页是否在前台：挂起期间不因企业变化补拉（否则会记成当前页面的查询） */
const pageActive = usePageActive()

/** 副标题里的数据边界：只有企业一条，超管也不例外 */
const enterpriseLabel = computed(() => userStore.user?.enterpriseId || '未绑定企业')

const loading = ref(false)
/** 静默刷新中（不遮列表，只在「刷新」按钮上转圈） */
const refreshing = ref(false)
const list = ref<OperationLogItem[]>([])
const total = ref(0)
/** 时间排序方向：默认倒序（最近的操作在前） */
const order = ref<'asc' | 'desc'>('desc')

/** 下拉数据源（模块来自本企业实际出现过的值；类型/结果为后端常量表） */
const modules = ref<{ value: string; label: string }[]>([])
/** 常量兜底：接口返回前先有选项，避免首屏下拉是空的（接口回来即被覆盖） */
const actions = ref<{ value: string; label: string }[]>([
  { value: 'add', label: '新增' },
  { value: 'delete', label: '删除' },
  { value: 'edit', label: '修改' },
  { value: 'query', label: '查询' },
  { value: 'audit', label: '审核' },
  { value: 'unaudit', label: '反审核' },
  { value: 'export', label: '导出' },
  { value: 'switch', label: '切换企业' },
])
const results = ref<{ value: string; label: string }[]>([
  { value: 'success', label: '成功' },
  { value: 'fail', label: '失败' },
])

// ---------------------------------------------------------------------------
// 默认查询条件：时间 = 当前系统时间往前 30 天（含今天）
// 操作日志按天累积量级比登录日志大，默认给一个窗口，避免一进页面就全表扫描
// ---------------------------------------------------------------------------
const DEFAULT_RANGE_DAYS = 30

/**
 * 默认时间范围 `[开始, 结束]`，格式与日期选择器一致（`YYYY-MM-DD`）。
 * 结束取当前系统时间所在日期，后端按当天 23:59:59.999999 解释，含今天全部记录。
 */
function defaultDateRange(): [string, string] {
  const end = new Date()
  const start = new Date(end)
  start.setDate(start.getDate() - DEFAULT_RANGE_DAYS)
  return [dateText(start), dateText(end)]
}

const dateRange = ref<[string, string] | null>(defaultDateRange())
/** 用户是否手动改过时间范围：没改过时，默认窗口可随「今天」一起往后滚 */
const rangeTouched = ref(false)

const query = reactive({
  keyword: '',
  module: '',
  action: '',
  result: '',
  page: 1,
  pageSize: 10,
})

/** 当前登录人所在企业（切换企业后它会变，是「要不要重拉」的唯一判据） */
const currentEnterprise = computed(() => userStore.user?.enterpriseId || '')
/** 本页数据是按哪个企业加载的（keep-alive 复活时用来判断数据是否过期） */
const loadedEnterprise = ref('')
/** 请求序号：只接受最新一次请求的结果，避免旧企业的慢响应覆盖新企业数据 */
let requestSeq = 0

// ---------------------------------------------------------------------------
// 自动刷新（解决「新操作要手动刷新才出现」）
// ---------------------------------------------------------------------------
/**
 * 轮询间隔。
 *
 * 操作日志是审计数据，15 秒的延迟足够「即时可见」，又不至于一直压着数据库；
 * 想立刻看最新可以点「刷新」（或直接把开关关掉，专心核对当页）。
 */
const AUTO_REFRESH_MS = 15_000
/** 自动刷新开关（用户可关：逐条核对时不想被刷走） */
const autoRefresh = ref(true)
/** 上次成功刷新的时间戳（概览区提示「最近 xx:xx:xx」） */
const touchedAt = ref(0)
const lastRefreshText = computed(() => {
  if (!touchedAt.value) return '等待首次加载'
  const text = new Date(touchedAt.value).toLocaleTimeString('zh-CN', { hour12: false })
  return autoRefresh.value ? `最近 ${text}` : `已暂停（最近 ${text}）`
})
/** 计时器句柄（number 类型：浏览器环境） */
let refreshTimer: number | null = null

function startAutoRefresh() {
  stopAutoRefresh()
  if (!autoRefresh.value) return
  refreshTimer = window.setInterval(() => {
    // 浏览器标签在后台（切走 / 最小化）时不发请求：既省资源，也避免回来看到过期数据
    if (document.visibilityState !== 'visible') return
    // 正在手动查询 / 上一条刷新还没回来时让路，避免请求堆叠
    if (loading.value || refreshing.value) return
    load({ silent: true, quiet: true })
  }, AUTO_REFRESH_MS)
}

function stopAutoRefresh() {
  if (refreshTimer !== null) {
    window.clearInterval(refreshTimer)
    refreshTimer = null
  }
}

/** 从后台切回前台：立即补一次，并把计时器重启（后台期间计时器可能已漂移） */
function onVisibilityChange() {
  if (document.visibilityState !== 'visible') return
  load({ silent: true, quiet: true })
  startAutoRefresh()
}

/** 本页内的成功 / 失败条数（只统计当前页，避免额外的聚合查询） */
const pageStats = computed(() => {
  const fail = list.value.filter((item) => item.result === 'fail').length
  return { fail, success: list.value.length - fail }
})

/**
 * 拉取列表。
 *
 * 两个开关分别管「界面表现」和「审计留痕」，不要混用：
 *
 * * ``silent``：静默刷新（定时轮询用）——不显示表格骨架屏，避免页面每 15 秒闪一下；
 * * ``quiet``：带 ``X-Quiet: 1``，后端**不写操作日志**。定时轮询、回到页面时的自动补拉、
 *   切到前台时的补拉都该 quiet；只有人主动打开页面 / 点「查询」「刷新」才留痕。
 *
 * 请求序号保证「只有最新一次请求能写结果、能关 loading」，手动查询与轮询交错也不会互相踩。
 */
async function load(options: { silent?: boolean; quiet?: boolean } = {}) {
  const seq = ++requestSeq
  const enterpriseAtRequest = currentEnterprise.value
  const silent = Boolean(options.silent)
  const quiet = Boolean(options.quiet)
  if (silent) refreshing.value = true
  else loading.value = true
  try {
    const res = await fetchOperationLogs({
      keyword: query.keyword.trim() || undefined,
      module: query.module || undefined,
      action: query.action || undefined,
      result: query.result || undefined,
      startTime: dateRange.value?.[0],
      endTime: dateRange.value?.[1],
      order: order.value,
      page: query.page,
      pageSize: query.pageSize,
    }, { quiet })
    if (seq !== requestSeq) return
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '加载失败')
      return
    }
    list.value = res.data.list
    total.value = res.data.total
    loadedEnterprise.value = enterpriseAtRequest
    touchedAt.value = Date.now()
    modules.value = res.data.modules?.length ? res.data.modules : []
    if (res.data.actions?.length) actions.value = res.data.actions
    if (res.data.results?.length) results.value = res.data.results
  } catch {
    // 拦截器已提示
  } finally {
    if (seq === requestSeq) {
      loading.value = false
      refreshing.value = false
    }
  }
}

/**
 * 刷新按钮：强制静默重拉一次（保留当前筛选与页码）。
 * 定时轮询与它走同一个入口，只是由计时器触发。
 */
async function refreshNow() {
  await load({ silent: true })
}

function search() {
  query.page = 1
  load()
}

/** 时间范围变化：标记「用户已手动选过」，之后重新激活页面不再自动滚动默认窗口 */
function onRangeChange() {
  rangeTouched.value = true
  search()
}

/** 表格排序：只认「操作时间」这一列，其余列不排序（避免无索引字段的深分页） */
function onSortChange({ prop, order: sortOrder }: { prop: string; order: string | null }) {
  if (prop !== 'createdAt') return
  // 列上已限制为两态（descending ⇄ ascending）；万一拿到 null 也按倒序处理
  const next = sortOrder === 'ascending' ? 'asc' : 'desc'
  if (next === order.value) return
  order.value = next
  search()
}

/** 重置：回到默认条件（近 30 天、全部模块/类型/结果、时间倒序） */
function reset() {
  query.keyword = ''
  query.module = ''
  query.action = ''
  query.result = ''
  order.value = 'desc'
  dateRange.value = defaultDateRange()
  rangeTouched.value = false
  search()
}

/** 模块列的悬浮说明：把顶栏组也带上，便于区分「同一模块下的不同顶栏项」 */
function navTitle(row: OperationLogItem): string {
  const parts = [row.module || '—']
  if (row.topbarItem) parts.push(`${row.topbar || '顶栏'} / ${row.topbarItem}`)
  return parts.join(' · ')
}

/** 角色标签配色：与用户管理 / 登录日志保持同一套颜色语义 */
function roleTagType(role: string): 'danger' | 'warning' | 'info' {
  if (role === 'superuser') return 'danger'
  if (role === 'admin') return 'warning'
  return 'info'
}

function roleLabel(role: string): string {
  if (role === 'superuser') return '超级管理员'
  if (role === 'admin') return '管理员'
  if (role === 'user') return '普通用户'
  return '历史记录'
}

/** 操作类型配色：删除红、新增绿、写操作橙、审核蓝、其余灰 */
function actionTagType(action: string): 'success' | 'info' | 'warning' | 'danger' | 'primary' {
  if (action === 'delete') return 'danger'
  if (action === 'add') return 'success'
  if (action === 'edit' || action === 'switch') return 'warning'
  if (action === 'audit' || action === 'unaudit') return 'primary'
  return 'info'
}

onMounted(() => {
  load()
  startAutoRefresh()
  document.addEventListener('visibilitychange', onVisibilityChange)
})

onUnmounted(() => {
  stopAutoRefresh()
  document.removeEventListener('visibilitychange', onVisibilityChange)
})

/** 离开本页（keep-alive 失活）就停掉轮询，别在别的页面后台空转 */
onDeactivated(stopAutoRefresh)

/** 开关变化：立即生效 */
watch(autoRefresh, (on) => {
  if (on) {
    startAutoRefresh()
    load({ silent: true, quiet: true })
  } else {
    stopAutoRefresh()
  }
})

/**
 * 企业切换后自动重拉。
 *
 * 切企业发生在「企业信息」页，本页只是 keep-alive 缓存里的实例，不会重新挂载；
 * 不监听就会停在上一个企业的日志上——那正是「切换后还能看到原企业记录」的界面成因。
 */
watch(currentEnterprise, (next, prev) => {
  if (!prev || next === prev) return
  // 同登录日志：本页挂起时不做后台补拉，回到本页由 onActivated 兜底（quiet 刷新）
  if (!pageActive.value) return
  query.page = 1
  load()
})

/** 首次激活由 onMounted 负责，这里只处理「从缓存里回来」的情况 */
let activatedOnce = false
onActivated(() => {
  if (!activatedOnce) {
    activatedOnce = true
    return
  }
  let rangeRolled = false
  if (!rangeTouched.value) {
    const next = defaultDateRange()
    if (next[0] !== dateRange.value?.[0] || next[1] !== dateRange.value?.[1]) {
      dateRange.value = next
      rangeRolled = true
    }
  }
  // 回到本页先在后台补一次：在别的页面刚做过的操作要立刻能看到，不必手动刷新
  startAutoRefresh()
  if (loadedEnterprise.value !== currentEnterprise.value) {
    query.page = 1
    load()
    return
  }
  if (rangeRolled) search()
  // 自动补拉不算一次「查看」：quiet 只刷新界面，不再写一条日志（避免来回切页刷屏）
  else load({ silent: true, quiet: true })
})
</script>

<style scoped>
/* 与「登录日志」「用户管理」共用同一套面板结构 */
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

.summary {
  margin-top: 6px;
  font-size: 12px;
  color: var(--erp-text-secondary);
}

.summary b {
  color: var(--erp-primary);
  font-weight: 600;
}

.summary b.fail {
  color: #dc2626;
}

/* 自动刷新：开关与「最近一次刷新时间」跟在统计项后面，和其余统计同级 */
.refresh-stat {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.refresh-switch {
  --el-switch-on-color: var(--erp-primary);
}

.divider {
  margin: 0 6px;
  opacity: 0.6;
}

.panel-body {
  padding: 4px 16px 16px;
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.avatar {
  background: linear-gradient(135deg, #93c5fd, #2563eb);
  color: #fff;
  font-size: 12px;
  flex: none;
}

.avatar-super {
  background: linear-gradient(135deg, #fca5a5, #dc2626);
}

.user-main {
  min-width: 0;
}

.name {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 500;
  min-width: 0;
}

.name-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.role-tag {
  flex: none;
}

.sub {
  font-size: 11px;
  color: #94a3b8;
}

.duration {
  margin-left: 4px;
}

.ellipsis {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 14px;
}
</style>
