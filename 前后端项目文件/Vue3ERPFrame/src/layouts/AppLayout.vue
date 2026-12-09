<template>
  <div class="app-layout">
    <AppHeader />
    <div class="app-body">
      <AppSidebar />
      <section class="app-main">
        <TabsBar />
        <!--
          顶栏跟着「当前页面所属的侧边栏模块」走：
          模块没启用顶栏 → 整块不存在（不占高度、不留占位条），内容直接贴到标签栏下面；
          模块启用了顶栏 → 模块内跳转（含点顶栏项）顶栏保持显示，高亮跟随当前项。
          异常页（404 等没有菜单节点的路径）沿用进入前的顶栏，不允许「一跳就没了」。
        -->
        <AppTopbar v-if="shownTopbar" :topbar="shownTopbar" />
        <main class="app-content" :class="{ 'no-topbar': !shownTopbar }">
          <!--
            这里**不能**再套 <transition>：
            Transition 的 out-in 与 KeepAlive 的「DOM 移出/移回」会互相打架 ——
            旧页面被移出后 Transition 的 leave 收尾找不到元素，于是把新页面追加进
            .app-content 而不替换，切换几次就会看到多个 .page 叠加（占位页尤其明显）。
            入场渐显改由 `.app-content > *` 的 CSS 动画实现：既保留标签页缓存（keep-alive），
            又不依赖 DOM 替换时序。
          -->
          <router-view v-slot="{ Component }">
            <!--
              keep-alive 里只能有一个子节点（注释也算子节点，写进去会报
              "expects exactly one child component"），所以说明放在外面。

              key 里带上**用户 id**（不是「用户+企业」）：
              * 换账号 → key 变 → 页面重建，绝不会把上一个用户的实例还给新账号；
              * 超管切企业 → key 不变 → 「个人文件」这类与用户绑定的页面保持原状态，
                不重新挂载也就不会重新拉数据。企业维度的页面自己监听
                `menuStore.dataVersion` / 当前企业并在需要时刷新。
            -->
            <keep-alive :max="12">
              <component :is="Component" :key="`${userStore.userId}:${route.path}`" />
            </keep-alive>
          </router-view>
        </main>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useMenuStore } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'
import { useUserStore } from '@/stores/user'
import type { Topbar } from '@/types'
import AppHeader from './AppHeader.vue'
import AppSidebar from './AppSidebar.vue'
import AppTopbar from './AppTopbar.vue'
import TabsBar from './TabsBar.vue'

const route = useRoute()
const router = useRouter()
const menuStore = useMenuStore()
const userStore = useUserStore()
const tabsStore = useTabsStore()

/**
 * 换了账号，标签页必须清空：
 * 标签是 sessionStorage 持久化的，不清就会把上一个身份的页面留在新用户面前。
 */
watch(
  () => userStore.userId,
  (next, prev) => {
    if (prev && next !== prev) tabsStore.reset()
  },
)

/** 按模块解析出来的顶栏（页面自身绑定 → 模块覆盖 → 顶栏项覆盖） */
const resolvedTopbar = computed<Topbar | undefined>(() => menuStore.topbarOf(route.path))

/**
 * 「上一个有效顶栏」快照。
 *
 * 异常页（404 / 手输错误地址）在菜单树里没有节点，`topbarOf` 自然拿不到值；
 * 如果直接把它当成「不显示顶栏」，用户从菜单管理顶栏点错一个链接就会看到顶栏整条消失。
 * 这里记住最后一次真正生效的顶栏，异常页沿用 —— 顶栏是**模块上下文**，
 * 不应该因为落到了一个不存在的页面就被卸载。
 *
 * 已知页面不受影响：`nodeByPath` 里有节点时严格按该页面的模块解析，
 * 没有就该没有（例如系统管理下的用户管理）。
 */
const lastTopbar = ref<Topbar | undefined>()
watch(
  resolvedTopbar,
  (bar) => {
    if (bar) lastTopbar.value = bar
  },
  { immediate: true },
)

/** 当前页在菜单树里查不到（404 / 异常页） */
const isUnmappedPage = computed(() => !menuStore.nodeByPath[route.path])

/** 实际渲染哪条顶栏 */
const shownTopbar = computed<Topbar | undefined>(() => {
  if (resolvedTopbar.value) return resolvedTopbar.value
  return isUnmappedPage.value ? lastTopbar.value : undefined
})

/**
 * 顶栏/菜单配置变更后的标签回落。
 *
 * 例：某模块原本启用顶栏、落地页是顶栏第一项 A；改成关闭顶栏后落地页变成 B，
 * 旧标签 A 已不属于任何模块（`tabs.reconcile` 会移除它）。
 * 如果用户当时正停在 A，这里把页面送回菜单树里仍然有效的默认页，
 * 避免停留在一个「侧边栏里已经没有」的页面上。
 *
 * 只在**当前路由确实不在菜单树里**时才跳，防止刚打开页面就被抢走。
 */
watch(
  () => menuStore.tabsFallbackPath,
  (target) => {
    if (!target) return
    menuStore.tabsFallbackPath = ''
    // 顶栏组落地路径可能不在侧边栏菜单树上，用模块路径集合判断才不会误跳
    if (menuStore.modulePaths.has(route.path)) return
    router.replace(target).catch(() => {
      // 重复导航 / 守卫拦截：目标不可达时保持原页面，不制造额外跳转
    })
  },
  // 刷新页面时 bootstrap 在首次导航的 beforeEach 里就完成了收敛，而布局组件
  // 要等导航结束才挂载 —— 不加 immediate 会漏掉这次回落，页面就停在失效路径上。
  { immediate: true },
)
</script>

<style scoped>
.app-layout {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
}

.app-body {
  display: flex;
  flex: 1;
  min-height: 0;
}

.app-main {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  background: var(--erp-page-bg);
}

.app-content {
  flex: 1;
  overflow: auto;
  padding: 16px;
}

/* 无顶栏时标签栏与内容之间不需要额外留白，内边距略收一点视觉更连贯 */
.app-content.no-topbar {
  padding-top: 14px;
}

.page-fade-enter-active,
.page-fade-leave-active {
  transition: opacity 0.16s ease, transform 0.16s ease;
}

.page-fade-enter-from {
  opacity: 0;
  transform: translateY(6px);
}

.page-fade-leave-to {
  opacity: 0;
}
</style>
