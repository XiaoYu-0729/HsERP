<template>
  <div class="page dashboard">
    <!-- 欢迎条：角色 / 企业名称 / 日期（企业按名称展示，不再露编号） -->
    <section class="hero">
      <p class="hello">{{ greeting }}，{{ userStore.displayName }}</p>
      <h1>欢迎使用 {{ APP_NAME }}</h1>
      <p class="hero-sub">
        当前角色：{{ userStore.roleLabel }}
        <span class="dot">·</span>
        企业：{{ enterpriseLabel }}
        <span class="dot">·</span>
        {{ today }}
      </p>
    </section>

    <!-- 常用菜单：按当前用户的使用频率排序，高频在前 -->
    <section v-loading="loading" class="card panel">
      <header class="panel-head">
        <div>
          <h3>常用菜单</h3>
          <p class="panel-hint">{{ hint }}</p>
        </div>
      </header>

      <div v-if="entries.length" class="entry-grid">
        <button
          v-for="(entry, index) in entries"
          :key="entry.key"
          type="button"
          class="entry"
          @click="go(entry)"
        >
          <span class="entry-icon" :style="iconStyle(index)">
            <el-icon><component :is="entry.icon" /></el-icon>
          </span>
          <span class="entry-body">
            <strong>{{ entry.title }}</strong>
            <small v-if="entry.meta">{{ entry.meta }}</small>
          </span>
          <span v-if="entry.count" class="entry-count">{{ entry.count }} 次</span>
        </button>
      </div>

      <p v-else class="entry-empty">当前账号暂无可访问的菜单</p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { fetchMenuUsage } from '@/api/system'
import { APP_NAME } from '@/config'
import { firstJumpablePath, jumpablePaths, useMenuStore } from '@/stores/menu'
import { useUserStore } from '@/stores/user'
import type { MenuNode, MenuUsageItem } from '@/types'
import { normalizeIcon } from '@/utils/icons'
import { usePageActive } from '@/utils/pageActive'

/** 首页自身的路径：它不参与「常用菜单」（用户已经站在这里了） */
const HOME_PATH = '/dashboard'
/** 最多展示几项：2 列 × 3 行 */
const MAX_ENTRIES = 6
/** 频率统计窗口（天），与后端默认值保持一致 */
const USAGE_DAYS = 90
/** 数据新鲜期：超过它就重拉一次（后端对同一用户有 60 秒缓存，代价很小） */
const FRESH_MS = 60_000

/** 卡片图标底色（按名次轮换，纯装饰） */
const ICON_TONES = [
  { bg: '#eef4ff', color: '#2563eb' },
  { bg: '#ecfdf5', color: '#059669' },
  { bg: '#fff7ed', color: '#ea580c' },
  { bg: '#f5f3ff', color: '#7c3aed' },
  { bg: '#ecfeff', color: '#0891b2' },
  { bg: '#fef2f2', color: '#dc2626' },
]

interface MenuEntry {
  key: string
  title: string
  /** 点击后跳转的路径 */
  path: string
  icon: string
  /** 副标题：所属模块 / 分组 */
  meta: string
  /** 参与频率统计的路径（顶栏模块含组内全部页面） */
  paths: string[]
  /** 菜单顺序：没有频率数据时按它排 */
  order: number
}

interface RankedEntry extends MenuEntry {
  /** 近 N 天的使用次数（0 = 还没用过） */
  count: number
  /** 最近使用时间戳（毫秒），用于次数相同时的次级排序 */
  last: number
}

const router = useRouter()
const menuStore = useMenuStore()
const userStore = useUserStore()

const loading = ref(false)
/** 后端返回的「路径 → 次数」原始数据 */
const usage = ref<MenuUsageItem[]>([])
const usageDays = ref(USAGE_DAYS)
const usageLoaded = ref(false)
const usageAt = ref(0)
/** 这份频率数据是按哪个企业拉的（切换企业后要重拉） */
const loadedEnterprise = ref('')
/** 本页是否在前台（keep-alive 挂起时不发请求，见 utils/pageActive.ts） */
const pageActive = usePageActive()

/** 当前企业：切换企业后它才变，是「要不要重拉」的唯一判据 */
const currentEnterprise = computed(() => userStore.user?.enterpriseId || '')

/** 企业名称：后端随用户信息下发；没有名字时只说「未绑定企业」，不再回退展示编号 */
const enterpriseLabel = computed(() => userStore.user?.enterpriseName || '未绑定企业')

const greeting = computed(() => {
  const hour = new Date().getHours()
  if (hour < 6) return '凌晨好'
  if (hour < 12) return '上午好'
  if (hour < 14) return '中午好'
  if (hour < 18) return '下午好'
  return '晚上好'
})

const today = new Date().toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' })

/**
 * 候选菜单：从当前用户**可见的菜单树**里取，权限由后端下发的树决定。
 *
 * * 叶子菜单 → 直接是一个入口；
 * * 顶栏模块 → 模块内页面都在顶栏组里，入口取落地页，频率按整组页面合计
 *   （用户点的是组内某一页，但「最近常用的是这个模块」才是他要找的入口）。
 */
const menuEntries = computed<MenuEntry[]>(() => {
  const list: MenuEntry[] = []
  const seen = new Set<string>()
  let order = 0

  const push = (entry: Omit<MenuEntry, 'order'>) => {
    // 统一按「去掉查询串的路径」去重：同一页面的两个页内视图只留一个入口
    const key = (entry.path || '').trim()
    if (!key || key === HOME_PATH || seen.has(key)) return
    seen.add(key)
    list.push({ ...entry, order: order++ })
  }

  const walk = (nodes: MenuNode[], parentName: string) => {
    nodes.forEach((node) => {
      if (menuStore.isTopbarModule(node)) {
        const bar = menuStore.boundTopbarOf(node)
        const pages = bar ? jumpablePaths(bar.items || []) : []
        const landing =
          node.topbarHomePath ||
          node.defaultPath ||
          firstJumpablePath(bar?.items || []) ||
          node.path
        push({
          key: node.id,
          title: node.name,
          path: landing,
          icon: normalizeIcon(node.icon),
          meta: parentName || node.description || '',
          paths: Array.from(new Set([landing, ...pages, node.path].filter(Boolean))),
        })
        return
      }
      if (node.children?.length) {
        walk(node.children, node.name)
        return
      }
      // 外链菜单直接新开窗口，放在首页入口里容易被误点，这里只收站内页面
      if (!node.path || node.external) return
      push({
        key: node.id,
        title: node.name,
        path: node.path,
        icon: normalizeIcon(node.icon),
        meta: parentName || node.description || '',
        paths: [node.path],
      })
    })
  }

  walk(menuStore.menus, '')
  return list
})

/** 路径 → 使用频次（同一路径的多个查询串版本在这里合并） */
const usageMap = computed(() => {
  const map = new Map<string, { count: number; last: number }>()
  usage.value.forEach((item) => {
    const key = (item.path || '').trim()
    if (!key) return
    const last = Date.parse((item.lastAt || '').replace(/-/g, '/')) || 0
    const hit = map.get(key)
    if (hit) {
      hit.count += item.count || 0
      hit.last = Math.max(hit.last, last)
    } else {
      map.set(key, { count: item.count || 0, last })
    }
  })
  return map
})

/** 常用菜单：次数降序 → 最近使用降序 → 菜单顺序 */
const entries = computed<RankedEntry[]>(() => {
  const ranked = menuEntries.value.map((entry) => {
    let count = 0
    let last = 0
    entry.paths.forEach((path) => {
      const hit = usageMap.value.get((path || '').trim())
      if (!hit) return
      count += hit.count
      last = Math.max(last, hit.last)
    })
    return { ...entry, count, last }
  })
  ranked.sort((a, b) => b.count - a.count || b.last - a.last || a.order - b.order)
  return ranked.slice(0, MAX_ENTRIES)
})

const hint = computed(() => {
  if (entries.value.some((entry) => entry.count > 0)) {
    return `按近 ${usageDays.value} 天的使用频率排序，越常用越靠前`
  }
  return usageLoaded.value ? '暂无使用记录，先按菜单顺序排列' : '按菜单顺序排列'
})

function iconStyle(index: number) {
  const tone = ICON_TONES[index % ICON_TONES.length]
  return { background: tone.bg, color: tone.color }
}

function go(entry: MenuEntry) {
  if (!entry.path) return
  router.push(entry.path).catch(() => {
    // 重复导航 / 被守卫拦下：路由没变，保持在首页即可
  })
}

async function load() {
  loading.value = true
  const enterpriseAtRequest = currentEnterprise.value
  try {
    const res = await fetchMenuUsage(USAGE_DAYS)
    if (res.code === 200 && res.data) {
      usage.value = res.data.items || []
      usageDays.value = res.data.days || USAGE_DAYS
      usageLoaded.value = true
      usageAt.value = Date.now()
      loadedEnterprise.value = enterpriseAtRequest
    }
  } catch {
    // 拿不到频率不影响首页可用：菜单照常按菜单顺序展示，不弹错误提示打扰用户
  } finally {
    loading.value = false
  }
}

onMounted(load)

/**
 * 企业变了要重拉频率（频率是「用户 × 企业」维度的）。
 *
 * 首页被 keep-alive 缓存：超管在企业信息页切换企业后 `router.replace('/dashboard')`
 * 只是把缓存实例重新激活，`onMounted` 不会再跑，数据会停在上一家企业。
 * 这里两处兜住：前台切企业立即重拉；从别的页面切完再回来时由 `onActivated` 补一次。
 */
watch(currentEnterprise, (next, prev) => {
  if (!prev || next === prev || !pageActive.value) return
  load()
})

/** 回到首页时刷新：刚去过的菜单可能已经改变了排序（超过新鲜期才重拉） */
onActivated(() => {
  if (loading.value) return
  if (loadedEnterprise.value !== currentEnterprise.value) return load()
  if (Date.now() - usageAt.value > FRESH_MS) load()
})
</script>

<style scoped>
.dashboard {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.hero {
  padding: 24px 26px;
  border-radius: 12px;
  color: #fff;
  background: radial-gradient(700px 220px at 12% 0%, #1d4ed8 0%, #172554 55%, #101a2e 100%);
}

.hello {
  margin: 0 0 6px;
  font-size: 12px;
  color: #a9bce0;
}

.hero h1 {
  margin: 0;
  font-size: 22px;
  letter-spacing: 0.5px;
}

.hero-sub {
  margin: 10px 0 0;
  font-size: 12px;
  color: #9fb0d0;
}

.dot {
  margin: 0 6px;
  opacity: 0.6;
}

.panel {
  padding: 16px 18px 20px;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.panel-head h3 {
  margin: 0;
  font-size: 14px;
}

.panel-hint {
  margin: 4px 0 0;
  font-size: 11px;
  color: #94a3b8;
}

.entry-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

@media (max-width: 1180px) {
  .entry-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 720px) {
  .entry-grid {
    grid-template-columns: 1fr;
  }
}

.entry {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--erp-border);
  border-radius: 10px;
  background: #fff;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s, transform 0.15s;
}

.entry:hover {
  border-color: #bfd3fb;
  background: #f8fbff;
  transform: translateY(-1px);
}

.entry-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 9px;
  font-size: 16px;
  flex-shrink: 0;
}

.entry-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}

.entry-body strong {
  font-size: 13px;
  font-weight: 600;
  color: var(--erp-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.entry-body small {
  font-size: 11px;
  color: #94a3b8;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.entry-count {
  flex-shrink: 0;
  padding: 1px 7px;
  border-radius: 9px;
  background: #f1f5f9;
  font-size: 11px;
  color: #94a3b8;
}

.entry-empty {
  margin: 4px 0 6px;
  padding: 26px 0;
  text-align: center;
  font-size: 13px;
  color: #94a3b8;
}
</style>
