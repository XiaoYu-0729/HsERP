<template>
  <div class="page empty-page">
    <div class="card empty-card">
      <el-icon class="empty-icon"><Lock /></el-icon>
      <h2 class="empty-title">当前没有可见的侧边栏菜单</h2>
      <p class="empty-desc">
        你的账号角色
        <el-tag v-if="roleName" type="warning" effect="plain" size="small">{{ roleName }}</el-tag>
        <span v-else>（未绑定角色）</span>
        没有配置任何可访问的菜单项，因此侧边栏为空。
      </p>
      <ul class="empty-tips">
        <li>如果你是普通用户：请联系管理员，在「角色管理 → 编辑角色 → 可见菜单项」里为你的角色勾选菜单。</li>
        <li>如果刚才还能用：可能是这些菜单被停用或删除了，刷新一次再试。</li>
      </ul>
      <div class="empty-actions">
        <el-button :icon="Refresh" :loading="loading" @click="reload">重新加载</el-button>
        <el-button type="primary" plain :icon="SwitchButton" @click="logout">退出登录</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 「无可见菜单」提示页。
 *
 * 触发场景：普通用户所属角色配置了菜单项，但这些菜单项全部被停用/删除，
 * 或者角色只绑了一些当前企业看不到的自定义菜单 —— 后端 bootstrap 会返回空树
 * 与空的 defaultPath，路由守卫统一把请求落到这里，避免出现「空白侧边栏 + 403」。
 */
import { setSessionEnding } from '@/api/http'
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Lock, Refresh, SwitchButton } from '@element-plus/icons-vue'

import { logout as logoutApi } from '@/api/auth'
import { useMenuStore } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'

const route = useRoute()
const router = useRouter()
const menuStore = useMenuStore()
const tabsStore = useTabsStore()
const loading = ref(false)

const roleName = computed(() => menuStore.roleScope.roleName)

// 之前打开过的标签大多属于「已被过滤掉」的菜单，留着只会点出 403；只保留当前这一页
onMounted(() => {
  const keep = route.path
  tabsStore.tabs
    .filter((tab) => tab.path !== keep)
    .map((tab) => tab.path)
    .forEach((tabPath) => tabsStore.close(tabPath))
})

async function reload() {
  loading.value = true
  try {
    await menuStore.load(true)
    if (menuStore.defaultPath) {
      await router.replace(menuStore.defaultPath)
      return
    }
    ElMessage.warning('仍然没有可见菜单，请联系管理员调整角色配置')
  } catch {
    ElMessage.error('加载失败，请稍后再试')
  } finally {
    loading.value = false
  }
}

async function logout() {
  try {
    await logoutApi()
  } catch {
    // 登出失败也要把本地状态清干净
  }
  menuStore.clear()
  tabsStore.closeAll()
  await router.replace('/login')
}
</script>

<style scoped>
.empty-page {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: calc(100vh - 180px);
}

.empty-card {
  max-width: 560px;
  padding: 32px 28px;
  text-align: center;
}

.empty-icon {
  font-size: 40px;
  color: var(--erp-primary);
}

.empty-title {
  margin: 12px 0 8px;
  font-size: 18px;
  font-weight: 600;
  color: #0f172a;
}

.empty-desc {
  margin: 0 0 12px;
  color: #475569;
  line-height: 1.7;
}

.empty-tips {
  margin: 0 0 20px;
  padding-left: 18px;
  text-align: left;
  color: #64748b;
  font-size: 12px;
  line-height: 1.8;
}

.empty-actions {
  display: flex;
  justify-content: center;
  gap: 10px;
}
</style>
