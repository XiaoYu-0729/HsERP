<template>
  <div class="page">
    <div class="panel">
      <div class="panel-head">
        <div class="head-main">
          <h2 class="page-title">登录日志</h2>
          <p class="page-subtitle">
            一次登录会话一行，记录登录时间与退出时间；所有角色合并展示，行内标签区分角色类型（{{ scopeHint }}）
          </p>
          <div class="summary">
            <span class="stat">
              今日登录 <b>{{ summary.todayCount }}</b> 次
            </span>
            <span class="divider">·</span>
            <span class="stat">
              当前在线 <b>{{ summary.onlineCount }}</b> 个会话
            </span>
          </div>
        </div>

        <div class="toolbar-right">
          <!-- 已移除「全部用户」下拉：按人查直接用右侧关键字框（账号 / 昵称 / IP 模糊匹配），
               少一个控件、少一次下拉候选查询，筛选口径不变 -->
          <el-input
            v-model="query.keyword"
            placeholder="账号 / 昵称 / IP"
            :prefix-icon="Search"
            clearable
            style="width: 200px"
            @keyup.enter="search"
            @clear="search"
          />
          <el-date-picker
            v-model="dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            range-separator="至"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            unlink-panels
            style="width: 250px"
            @change="onRangeChange"
          />
          <el-select v-model="query.status" placeholder="全部状态" clearable style="width: 120px" @change="search">
            <el-option v-for="item in statuses" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <el-select v-model="query.role" placeholder="全部权限" clearable style="width: 130px" @change="search">
            <el-option v-for="item in roles" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <el-button type="primary" :icon="Search" @click="search">查询</el-button>
          <el-button :icon="Refresh" @click="reset">重置</el-button>
        </div>
      </div>

      <div class="panel-body">
        <el-table :data="list" v-loading="loading" row-key="id">
          <el-table-column label="用户" min-width="180">
            <template #default="{ row }">
              <div class="user-cell">
                <el-avatar :size="30" class="avatar" :class="{ 'avatar-super': row.role === 'superuser' }">
                  {{ (row.nickname || row.username).slice(0, 1) }}
                </el-avatar>
                <div>
                  <div class="name">
                    <span class="name-text">{{ row.nickname || row.username }}</span>
                    <!-- 角色标识：合并列表里每一行都能直接看出角色类型（超管/管理员/普通用户） -->
                    <el-tag size="small" effect="light" :type="roleTagType(row.role)" :class="`role-tag is-${row.role || 'unknown'}`">
                      {{ row.roleLabel || '历史记录' }}
                    </el-tag>
                  </div>
                  <div class="mono sub">@{{ row.username }}</div>
                </div>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="登录时间" width="170">
            <template #default="{ row }">
              <span class="mono">{{ row.loginAt }}</span>
            </template>
          </el-table-column>

          <el-table-column label="退出时间" width="170">
            <template #default="{ row }">
              <span v-if="row.logoutAt" class="mono">{{ row.logoutAt }}</span>
              <span v-else class="text-muted">未退出</span>
            </template>
          </el-table-column>

          <el-table-column label="在线时长" width="110">
            <template #default="{ row }">
              <span class="sub">{{ durationText(row.durationSeconds) }}</span>
            </template>
          </el-table-column>

          <!-- 登录 IP：只展示 IPv4 地址。MAC 已从列表移除（不再反查系统邻居表，跨网段也拿不到），
               列宽 140；比 170 省出的 30px 分给「退出时间 / 在线时长 / 退出方式」各 10px，
               表格总宽仍为 1000px，窄屏表现与之前一致。 -->
          <el-table-column label="登录 IP" width="140">
            <template #default="{ row }">
              <span class="mono sub">{{ row.loginIp || '—' }}</span>
            </template>
          </el-table-column>

          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag size="small" effect="light" :type="statusType(row.status)">
                {{ row.statusLabel }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column label="退出方式" width="130">
            <template #default="{ row }">
              <span v-if="row.logoutTypeLabel" class="sub">{{ row.logoutTypeLabel }}</span>
              <span v-else class="text-muted">—</span>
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
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Refresh, Search } from '@element-plus/icons-vue'

import { fetchLoginLogs } from '@/api/log'
import { useUserStore } from '@/stores/user'
import type { LoginLogItem } from '@/types'
import { dateText } from '@/utils/datetime'
import { usePageActive } from '@/utils/pageActive'

const userStore = useUserStore()
/** 本页是否在前台：挂起期间不因企业变化补拉（否则会记成当前页面的查询） */
const pageActive = usePageActive()

/**
 * 副标题里的数据边界提示。
 *
 * 数据边界只有一条：**当前企业**。超级管理员也不例外 —— 切到哪家企业就只看哪家，
 * 原企业的记录留在原企业（切换时那条以「切换企业」收尾），不会跨企业可见。
 */
const scopeHint = computed(() => `限当前企业 ${userStore.user?.enterpriseId || '未绑定企业'}`)

const loading = ref(false)
const list = ref<LoginLogItem[]>([])
const total = ref(0)
/**
 * 状态下拉。首次渲染先用本地兜底项，避免接口返回前把 `value` 原样显示成「online」；
 * 接口一回来就被后端下发的 `statuses` 覆盖（以服务端为准）。
 */
const statuses = ref<{ value: string; label: string }[]>([
  { value: 'online', label: '在线' },
  // idle = 空闲离线：没退出、凭证未到期，回来还能免登录
  { value: 'idle', label: '离线' },
  { value: 'logged_out', label: '已退出' },
  { value: 'expired', label: '会话过期' },
])
/** 权限筛选选项（超级管理员 / 管理员 / 普通用户），来源是后端 ROLE_CHOICES */
const roles = ref<{ value: string; label: string }[]>([])
const summary = reactive({ todayCount: 0, onlineCount: 0 })

// ---------------------------------------------------------------------------
// 默认查询条件：状态=在线，时间=当前系统时间往前 30 天（含今天）
// ---------------------------------------------------------------------------
/** 默认状态：只看在线会话 */
const DEFAULT_STATUS = 'online'
/** 默认时间窗口长度（天）：一个月按 30 天算 */
const DEFAULT_RANGE_DAYS = 30

/**
 * 默认时间范围 `[开始, 结束]`，格式与日期选择器一致（`YYYY-MM-DD`）。
 *
 * 结束取**当前系统时间**所在日期：后端对纯日期按「起始 00:00:00 / 结束 23:59:59.999999」
 * 解释，所以「到今天就截止」会把今天已产生的记录全部包含进来，不会漏掉当天的登录。
 * 开始用 `setDate(date - 30)` 而不是「减 30×24 小时的毫秒数」：跨月、跨年、夏令时都不会偏一天。
 */
function defaultDateRange(): [string, string] {
  const end = new Date()
  const start = new Date(end)
  start.setDate(start.getDate() - DEFAULT_RANGE_DAYS)
  return [dateText(start), dateText(end)]
}

/** 日期范围：值为 `['YYYY-MM-DD', 'YYYY-MM-DD']`，由 value-format 保证；首次进入即为默认窗口 */
const dateRange = ref<[string, string] | null>(defaultDateRange())

/** 用户是否手动改过时间范围：没改过时，默认窗口可以随「今天」一起往后滚 */
const rangeTouched = ref(false)

const query = reactive({
  keyword: '',
  // 默认只看「在线」：进页面先关注当前还挂着哪些会话
  status: DEFAULT_STATUS,
  role: '',
  page: 1,
  pageSize: 10,
})

/** 当前登录人所在企业（切换企业后它会变，是「要不要重拉」的唯一判据） */
const currentEnterprise = computed(() => userStore.user?.enterpriseId || '')

/**
 * 本页数据是按哪个企业加载的。
 *
 * 页面被 keep-alive 缓存（见 AppLayout 的 `<keep-alive :max="12">`），从企业信息页切回来
 * 不会重新 `onMounted`；靠这个标记在「重新激活」时判断数据是否已经过期。
 */
const loadedEnterprise = ref('')

/**
 * 请求序号：只接受**最新一次**请求的结果。
 *
 * 快速连续切换企业时，先发的请求可能后返回（响应乱序）。没有这个令牌的话，
 * 旧企业的响应会把新企业的列表覆盖回去 —— 也就是「切了但还显示上一家」的另一种成因。
 */
let requestSeq = 0

async function load() {
  const seq = ++requestSeq
  // 记下这次请求对应的企业：响应回来时企业可能又变了，用 loadedEnterprise 兜住
  const enterpriseAtRequest = currentEnterprise.value
  loading.value = true
  try {
    const res = await fetchLoginLogs({
      keyword: query.keyword.trim() || undefined,
      status: query.status || undefined,
      role: query.role || undefined,
      startTime: dateRange.value?.[0],
      endTime: dateRange.value?.[1],
      page: query.page,
      pageSize: query.pageSize,
    })
    // 已经有更新的请求发出（例如刚切了企业）：这次结果作废，避免旧数据覆盖新数据
    if (seq !== requestSeq) return
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '加载失败')
      return
    }
    list.value = res.data.list
    total.value = res.data.total
    loadedEnterprise.value = enterpriseAtRequest
    // 下拉选项跟着数据边界走（状态 / 角色由后端下发）
    if (res.data.statuses?.length) statuses.value = res.data.statuses
    if (res.data.roles?.length) roles.value = res.data.roles
    summary.todayCount = res.data.summary?.todayCount ?? 0
    summary.onlineCount = res.data.summary?.onlineCount ?? 0
  } catch {
    // 拦截器已提示
  } finally {
    // 只有最新一次请求才有权关掉 loading，否则旧请求结束时会把新请求的骨架屏提前关掉
    if (seq === requestSeq) loading.value = false
  }
}

/**
 * 企业变了之后重拉列表。
 *
 * 只把页码回 1：关键字 / 状态 / 角色 / 日期都是与「哪家企业」无关的通用条件，保留更符合预期
 * （原来还要清空「用户」下拉，该控件已移除，无需再处理）。
 */
function reloadForEnterprise() {
  query.page = 1
  load()
}

function search() {
  query.page = 1
  load()
}

/**
 * 时间范围变化：标记「用户已手动选过」，之后重新激活页面不再自动滚动默认窗口，
 * 否则会把用户特意查的历史区间改掉。
 */
function onRangeChange() {
  rangeTouched.value = true
  search()
}

/** 重置：回到页面默认条件（状态=在线、近 30 天），而不是清空全部条件 */
function reset() {
  query.keyword = ''
  query.status = DEFAULT_STATUS
  query.role = ''
  // 重新按「此刻」算默认窗口，跨天后再点重置不会停在旧区间
  dateRange.value = defaultDateRange()
  rangeTouched.value = false
  search()
}

/** 在线时长：秒 → 中文可读文本（0 秒显示「<1 秒」） */
function durationText(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds || 0))
  if (total < 1) return '<1 秒'
  const day = Math.floor(total / 86400)
  const hour = Math.floor((total % 86400) / 3600)
  const minute = Math.floor((total % 3600) / 60)
  const second = total % 60
  if (day) return `${day} 天 ${hour} 小时`
  if (hour) return `${hour} 小时 ${minute} 分`
  if (minute) return `${minute} 分 ${second} 秒`
  return `${second} 秒`
}

/** 状态标签配色：在线=绿，离线=灰，会话过期=橙 */
function statusType(status: LoginLogItem['status']): 'success' | 'info' | 'warning' {
  if (status === 'online') return 'success'
  if (status === 'expired') return 'warning'
  // idle（空闲离线）与 logged_out（已退出）都用灰色：前者只是没动，后者才是真退出
  return 'info'
}

/**
 * 角色标签配色：超级管理员=红（强提示）、管理员=橙、普通用户=灰。
 * 与「用户管理」页的权限标签保持一致，避免同一角色在两个页面两种颜色。
 */
function roleTagType(role: string): 'danger' | 'warning' | 'info' {
  if (role === 'superuser') return 'danger'
  if (role === 'admin') return 'warning'
  return 'info'
}

onMounted(load)

/**
 * 企业切换的自动刷新（本问题的核心修复）。
 *
 * 切企业的动作发生在「企业信息」页，本页只是 keep-alive 缓存里的一个实例：
 * 既不会重新挂载，也没有任何数据依赖会自然触发重查，于是列表停在上一个企业。
 * 这里监听登录人的 `enterpriseId`，变了就清掉跨企业的用户筛选并重拉。
 */
watch(currentEnterprise, (next, prev) => {
  if (!prev || next === prev) return
  /*
   * 只有本页在前台时才就地重拉。人在企业信息页切企业时，本页只是 keep-alive 里的实例，
   * 若在这里发请求，X-Page-Path 是「企业信息」，这条查询会被记到企业信息模块名下。
   * 回到本页时 onActivated 会比对 loadedEnterprise 自动补拉，不会漏。
   */
  if (!pageActive.value) return
  reloadForEnterprise()
})

/** 首次激活由 onMounted 负责，这里只处理「从缓存里回来」的情况 */
let activatedOnce = false
onActivated(() => {
  if (!activatedOnce) {
    activatedOnce = true
    return
  }
  // 默认窗口没被用户改过 → 跨天后结束日期要跟着「今天」走，否则昨天打开、今天回来时
  // 今天新产生的登录记录会被默认区间挡在外面
  let rangeRolled = false
  if (!rangeTouched.value) {
    const next = defaultDateRange()
    if (next[0] !== dateRange.value?.[0] || next[1] !== dateRange.value?.[1]) {
      dateRange.value = next
      rangeRolled = true
    }
  }
  // 兜底：切换时页面处于非激活态（watcher 未生效 / 被其他地方改了用户信息），
  // 重新激活时比对标记，数据不属于当前企业就重拉，避免看到上一家企业的日志。
  if (loadedEnterprise.value !== currentEnterprise.value) {
    reloadForEnterprise()
    return
  }
  if (rangeRolled) search()
})
</script>

<style scoped>
/* 与「用户管理」共用同一套面板结构：页头（标题 + 条件）与列表连成一块，不留卡片缝隙 */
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
  gap: 10px;
}

.avatar {
  background: linear-gradient(135deg, #93c5fd, #2563eb);
  color: #fff;
  font-size: 12px;
}

.name {
  font-weight: 500;
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.name-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 角色标签：固定在名字右侧，不参与换行；颜色与用户管理页的权限标签同源 */
.role-tag {
  flex: none;
}

/* 超管头像描红：合并列表里扫一眼就能定位到超管行 */
.avatar-super {
  background: linear-gradient(135deg, #fca5a5, #dc2626);
}

.sub {
  font-size: 11px;
  color: #94a3b8;
}

.pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 14px;
}
</style>
