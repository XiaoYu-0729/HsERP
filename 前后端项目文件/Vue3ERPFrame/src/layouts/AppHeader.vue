<template>
  <header class="app-header" :style="{ '--brand-w': brandWidth }">
    <div class="brand" :class="{ collapsed: menuStore.sidebarCollapsed }">
      <div class="logo">E</div>
      <div class="brand-text">
        <strong>{{ APP_NAME }}</strong>
        <!-- 副标题：当前企业名称（原来是「Vue3 · Element Plus」这种技术栈文案）。
             数据来源是登录/引导接口下发的 user.enterpriseName，超管切换企业后
             随 user store 一起刷新；管理员与普通用户恒为所属企业。 -->
        <span class="brand-sub" :title="enterpriseLabel">{{ enterpriseLabel }}</span>
      </div>
    </div>

    <el-button
      class="collapse-btn"
      text
      :icon="menuStore.sidebarCollapsed ? Expand : Fold"
      :title="menuStore.sidebarCollapsed ? '展开菜单' : '收起菜单'"
      @click="menuStore.toggleSidebar()"
    />

    <!-- 标签栏上方只显示「一个」名字：有顶栏取当前顶栏项，无顶栏回退侧边栏模块名。
         不再渲染父级链（面包屑），避免「文件管理 / 测试」这种重复信息。 -->
    <div v-if="pageLabel" class="breadcrumb page-label" :title="pageLabel">{{ pageLabel }}</div>

    <div class="spacer" />

    <el-tag size="small" :type="userStore.roleTagType" effect="light" class="role-tag">
      {{ userStore.roleLabel }}
    </el-tag>

    <el-dropdown trigger="click" @command="onCommand">
      <div class="user-trigger">
        <el-avatar :size="28" class="avatar">{{ avatarText }}</el-avatar>
        <span class="user-name">{{ userStore.displayName }}</span>
        <el-icon class="arrow"><ArrowDown /></el-icon>
      </div>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item command="profile" :icon="User">个人中心</el-dropdown-item>
          <el-dropdown-item command="password" :icon="Lock">修改密码</el-dropdown-item>
          <el-dropdown-item command="logout" divided :icon="SwitchButton">退出登录</el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
  </header>
</template>

<script setup lang="ts">
import { setSessionEnding } from '@/api/http'
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown, Expand, Fold, Lock, SwitchButton, User } from '@element-plus/icons-vue'

import { logout as logoutApi } from '@/api/auth'
import { APP_NAME } from '@/config'
import { useMenuStore } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'
import { useUserStore } from '@/stores/user'
import { clearAccessToken } from '@/utils/token'

const route = useRoute()
const router = useRouter()
const menuStore = useMenuStore()
const userStore = useUserStore()
const tabsStore = useTabsStore()

/**
 * 侧边栏顶部的副标题 = 当前企业名称。
 *
 * 取值来源：`userStore.user.enterpriseName` —— 由后端 `User.to_payload()` 下发
 * （按 `enterpriseId` 回查企业表，服务端缓存 60s），登录 / 刷新令牌 / bootstrap /
 * 切换企业（`PUT /api/enterprises/bind/` 返回新的 user）都会带上它，所以：
 *
 * - 超级管理员切换企业 → `userStore.setUser(res.data.user)` → 这里自动变成新企业名；
 * - 管理员 / 普通用户 → 其 `enterpriseId` 不会变，名称恒定；
 * - 名称缺失（未绑企业 / 老接口）→ 退回企业编号，再不行显示「未绑定企业」，
 *   保证位置不空着、也不影响布局。
 */
const enterpriseLabel = computed(
  () => userStore.user?.enterpriseName || userStore.user?.enterpriseId || '未绑定企业',
)

/**
 * 标签栏上方那行文本（**只显示一个名字**）。
 *
 * 规则（2026-12-08 需求，实现在 `menuStore.headerTitleOf`）：
 *
 * 1. 当前侧边栏菜单项**已启用并绑定顶栏** → 显示「对应顶栏导航项」的名称；
 * 2. 该菜单项**未启用顶栏 / 没绑到顶栏项** → 显示「侧边栏菜单项」自己的名称；
 * 3. 不是菜单节点（顶栏承载的页面）→ 显示「顶栏里命中这一项」的名称；
 * 4. 都查不到（404 / 手输地址）→ 用路由 `meta.title`，再没有就留空。
 *
 * 刻意**不拼面包屑**、不显示路径：顶栏本身就是「模块内导航」，把
 * 「文件管理 / 测试」这种父级链一起摆出来属于重复信息，用户只要知道
 * "现在这一屏是哪一项" 即可。
 *
 * 必须严格跟随**当前路由的完整路径**、不做任何「沿用上一个值」的兜底：
 * 同一组件被多个路由共用（`/files/personal`、`/files/hr` 与自定义 `/test` 都渲染文件页），
 * 保留旧值就会在切换后显示上一页的名字；只取 `route.path` 则会让
 * 同一路由的不同参数入口（`/ces?x=8` / `/ces?x=66&y=1`）显示成同一个名字。
 */
const pageLabel = computed(() => {
  // 用**完整路径**（含查询串）：同一路由的多个参数入口（`/ces?x=8`、`/ces?x=66&y=1`）
  // 必须各自显示自己的名字，否则会因基路径相同而串成第一条（2026-12-08 修）。
  const full = route.fullPath || route.path || ''
  // 来源判定统一交给 store（按"是否启用并绑定了顶栏"决定取菜单名还是顶栏项名）
  const label = menuStore.headerTitleOf(full)
  if (label) return label
  // 都查不到（404 / 手输地址）：用路由自带标题，没有就留空
  return (route.meta.title as string) || ''
})

const avatarText = computed(() => (userStore.displayName || 'U').slice(0, 1).toUpperCase())
/** 品牌区宽度跟随侧栏折叠，避免折叠后深色块比侧栏宽、露出一段空白 */
const brandWidth = computed(() => (menuStore.sidebarCollapsed ? '64px' : '220px'))

async function onCommand(command: string) {
  if (command === 'profile') {
    router.push('/profile')
    return
  }
  if (command === 'password') {
    router.push({ path: '/profile', query: { tab: 'security' } })
    return
  }
  if (command === 'logout') {
    try {
      await ElMessageBox.confirm('退出后需要重新登录，确定退出吗？', '退出登录', {
        type: 'warning',
        confirmButtonText: '退出',
        cancelButtonText: '取消',
      })
    } catch {
      return
    }
    setSessionEnding(true)
    try {
      await logoutApi()
    } catch {
      // 后端不可达也要让本地状态干净，否则用户会卡在「已失效但看起来已登录」的状态
    }
    clearAccessToken()
    userStore.clear()
    menuStore.clear()
    tabsStore.reset()
    ElMessage.success('已退出登录')
    router.replace('/login')
  }
}
</script>

<style scoped>
.app-header {
  display: flex;
  align-items: center;
  gap: 12px;
  height: var(--erp-header-h);
  padding: 0 16px 0 0;
  background: #ffffff;
  /* 分隔线不能用 border-bottom：它会横跨深色品牌区，在侧栏顶部形成一条白线。
     改为绝对定位的伪元素，只画在右侧浅色区域，品牌区与侧栏连成整块。 */
  position: relative;
  z-index: 10;
}

.app-header::after {
  content: '';
  position: absolute;
  left: var(--brand-w, 220px);
  right: 0;
  bottom: 0;
  height: 1px;
  background: var(--erp-border);
  pointer-events: none;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  width: var(--brand-w, 220px);
  height: 100%;
  padding-left: 16px;
  background: var(--erp-sidebar-bg);
  flex-shrink: 0;
  overflow: hidden;
  transition: width 0.2s ease, padding-left 0.2s ease;
}

/* 折叠态：logo 居中，文字隐藏，宽度与侧栏保持一致 */
.brand.collapsed {
  padding-left: 0;
  justify-content: center;
}

.brand.collapsed .brand-text {
  display: none;
}

.logo {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: linear-gradient(135deg, #3b82f6, #1d4ed8);
  color: #fff;
  font-weight: 700;
  font-size: 15px;
}

.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
  color: #fff;
  /* 企业名可能很长：允许收缩，超出用省略号，不把品牌区撑宽、也不挤掉折叠按钮 */
  min-width: 0;
}

.brand-text strong {
  font-size: 14px;
  letter-spacing: 0.3px;
}

.brand-text span {
  font-size: 10px;
  color: #7d8aa3;
}

.brand-text .brand-sub {
  /* 与原有技术栈文案同一位置、同一字号；只多一条「超长省略」的约束 */
  max-width: 158px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.collapse-btn {
  color: #475569;
}

/* 头部那行「当前页面名」：单个标题样式（原来是 el-breadcrumb 的父级链） */
.page-label {
  font-size: 13px;
  font-weight: 500;
  color: #334155;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 40vw;
}

.spacer {
  flex: 1;
}

.role-tag {
  border-radius: 10px;
}

.user-trigger {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 8px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.15s;
}

.user-trigger:hover {
  background: #f1f5f9;
}

.avatar {
  background: linear-gradient(135deg, #60a5fa, #2563eb);
  color: #fff;
  font-size: 13px;
}

.user-name {
  font-size: 13px;
  color: #334155;
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.arrow {
  color: #94a3b8;
  font-size: 12px;
}
</style>
