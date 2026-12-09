<template>
  <aside class="app-sidebar" :class="{ collapsed: menuStore.sidebarCollapsed }">
    <el-scrollbar class="menu-scroll">
      <!-- 普通用户的角色没有可用菜单：给一句明确提示，而不是一片空白 -->
      <div v-if="menuStore.noVisibleMenu" class="sidebar-empty">
        <el-icon><Lock /></el-icon>
        <p>当前角色未配置可见菜单</p>
        <span>{{ menuStore.roleScope.roleName || '未绑定角色' }}</span>
      </div>
      <el-menu
        ref="menuRef"
        class="side-menu"
        popper-class="side-menu-popup"
        :default-active="activeIndex"
        :default-openeds="openeds"
        :collapse="menuStore.sidebarCollapsed"
        :collapse-transition="false"
        unique-opened
      >
        <!-- key 用后端算好的唯一序号（system-1 / custom-1…），保证两组序号互不冲突 -->
        <SidebarItem v-for="node in menuStore.menus" :key="node.orderKey || node.id" :node="node" />
      </el-menu>
    </el-scrollbar>

    <div class="sidebar-footer">
      <template v-if="!menuStore.sidebarCollapsed">
        <span v-if="menuStore.noVisibleMenu">无可见菜单</span>
        <template v-else>
          <span>共 {{ menuCount }} 个菜单 · 支持三级</span>
          <!-- 可见范围被收紧时明确告知，避免用户以为菜单丢了：
               绑了角色 → 说明是角色限定的；没绑角色 → 说明默认只给首页与个人中心 -->
          <span v-if="menuStore.roleScope.restricted" class="scope-tip">
            <template v-if="menuStore.roleScope.roleId">
              角色「{{ menuStore.roleScope.roleName || '已绑定' }}」限定可见范围
            </template>
            <template v-else>未绑定角色：默认仅可见首页与个人中心</template>
          </span>
        </template>
      </template>
      <span v-else>···</span>
    </div>
  </aside>
</template>

<script setup lang="ts">
import { computed, nextTick, provide, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import { Lock } from '@element-plus/icons-vue'

import { useMenuStore } from '@/stores/menu'
import type { MenuNode } from '@/types'
import SidebarItem from './SidebarItem.vue'
import { SIDEBAR_OPEN_GROUP } from './sidebarContext'

const route = useRoute()
const menuStore = useMenuStore()

/**
 * 侧边栏高亮什么：**模块**，不是页面。
 *
 * 「页面」这一层由顶栏负责（顶栏组里列出模块内的页面并高亮当前项）。
 * 所以当所在模块是一个「顶栏模块」（页面全由顶栏承载）时，侧边栏高亮在模块入口上，
 * 两边各管一层，避免同一条路由在侧边栏和顶栏里都亮一次。
 *
 * 基准路径取自 `sidebarActivePath`（导航来源），不是 `route.path`：
 * 顶栏点导航项只换页面，侧边栏的高亮必须停在原模块上不动。
 *
 * 唯一的例外是**跨模块**：顶栏项跳到别的模块的页面时，模块已经换了，
 * 高亮再停在旧模块上就和页面自相矛盾 —— 这时跟到目标模块。
 */
const activePath = computed(() => {
  const fromSource = menuStore.sidebarActivePath || route.path
  const targetModule = menuStore.moduleRootOf(route.path)
  const sourceModule = menuStore.moduleRootOf(fromSource)
  if (targetModule && targetModule.id !== sourceModule?.id) return route.path
  return fromSource
})

const activeIndex = computed(() => {
  const root = menuStore.moduleRootOf(activePath.value)
  if (root) return root.path || `group:${root.id}`
  return activePath.value
})

/** 自动展开当前页面的所有上级分组，否则 F5 后高亮项藏在折叠的子菜单里 */
const openeds = computed(() => {
  const chain: string[] = []
  const node = menuStore.nodeByPath[activePath.value]
  if (!node) return chain
  let cursor: MenuNode | undefined = node
  while (cursor?.parentId && menuStore.nodeById[cursor.parentId]) {
    cursor = menuStore.nodeById[cursor.parentId]
    // 顶栏模块在侧边栏里只渲染成一个入口（没有子菜单可展开），跳过
    if (menuStore.isTopbarModule(cursor)) continue
    // 必须与 SidebarItem 的 :index 完全一致（有 path 用 path，纯分组用 group:id），
    // 否则 open() 在 el-menu 里查不到对应 sub-menu，自动展开会静默失效
    chain.push(cursor.path || `group:${cursor.id}`)
  }
  return chain
})

const menuCount = computed(() => Object.keys(menuStore.nodeByPath).length)

const menuRef = ref<any>(null)

/**
 * 把「展开某个分组」暴露给递归的 SidebarItem。
 *
 * 为什么需要：父菜单的名称同时承担「跳转」和「展开」两个动作，
 * 只靠点击冒泡的 toggle 会出现「跳转没发生、反而把展开的收起」的怪现象
 * （见 SidebarItem 的 go()）。这里提供幂等的 open，让名称点击始终落在「展开」上。
 */
function openGroup(key: string) {
  try {
    menuRef.value?.open?.(key)
  } catch {
    // 分组尚未注册到 el-menu（刚渲染/刚切通道），忽略：路由变化时下面那个 watch 会再同步一次
  }
}

provide(SIDEBAR_OPEN_GROUP, openGroup)

/**
 * el-menu 的 default-openeds 只在首次渲染时生效，路由变化后需要主动展开上级分组，
 * 否则「从首页直接跳三级页面」时高亮项会藏在折叠的子菜单里。
 */
watch(
  () => route.path,
  async () => {
    await nextTick()
    if (menuStore.sidebarCollapsed) return
    // 子菜单可能还没注册到 el-menu 内部，open() 会抛错，这里逐个兜住
    await new Promise((resolve) => setTimeout(resolve, 0))
    openeds.value.forEach((key) => {
      try {
        menuRef.value?.open?.(key)
      } catch {
        // 忽略：下一次路由变化会重新同步展开状态
      }
    })
  },
  { immediate: true },
)
</script>

<style scoped>
.sidebar-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 40px 16px;
  color: #94a3b8;
  text-align: center;
}

.sidebar-empty .el-icon {
  font-size: 22px;
}

.sidebar-empty p {
  margin: 0;
  font-size: 13px;
  color: #cbd5e1;
}

.sidebar-empty span {
  font-size: 11px;
  color: #64748b;
}

.scope-tip {
  display: block;
  margin-top: 2px;
  color: #94a3b8;
}

.app-sidebar {
  display: flex;
  flex-direction: column;
  width: 220px;
  background: var(--erp-sidebar-bg);
  transition: width 0.2s ease;
  flex-shrink: 0;
}

.app-sidebar.collapsed {
  width: 64px;
}

.menu-scroll {
  flex: 1;
  min-height: 0;
}

.side-menu {
  border-right: none;
  /* 顶部留白收窄到 6px：与 header 底部衔接更紧，避免看起来有一道缝 */
  padding: 6px 8px 8px;
  --el-menu-bg-color: transparent;
  --el-menu-text-color: var(--erp-sidebar-text);
  --el-menu-hover-bg-color: rgba(255, 255, 255, 0.06);
  --el-menu-active-color: #ffffff;
  --el-menu-item-height: 40px;
  --el-menu-sub-item-height: 38px;
}

/* 统一图标盒尺寸与间距：Element Plus 默认 24px 宽 + 5px 外边距，
   会让图标在盒内偏左、与文字之间显出一道空隙 */
.side-menu:not(.el-menu--collapse) :deep(.el-menu-item .el-icon),
.side-menu:not(.el-menu--collapse) :deep(.el-sub-menu__title .el-icon) {
  width: 18px;
  margin-right: 6px;
  font-size: 16px;
  flex-shrink: 0;
}

.side-menu:not(.el-menu--collapse) {
  width: 100%;
}

.side-menu :deep(.el-menu-item),
.side-menu :deep(.el-sub-menu__title) {
  border-radius: 6px;
  margin-bottom: 2px;
  font-size: 13px;
}

.side-menu :deep(.el-menu-item.is-active) {
  background: linear-gradient(90deg, rgba(37, 99, 235, 0.95), rgba(37, 99, 235, 0.55));
  color: #fff;
  font-weight: 500;
}

/*
 * 一级分组：只要下面有子菜单命中当前路由，Element Plus 就会给 el-sub-menu 加 .is-active。
 * 之前这里只改了文字颜色（#fff），和未选中态（#b9c4d8）差别太细，看起来像「没高亮」。
 * 这里补上和叶子菜单同色系的底色（略浅一档，保持「叶子是当前页、分组是所属模块」的层级感）。
 */
.side-menu :deep(.el-sub-menu.is-active > .el-sub-menu__title) {
  background: linear-gradient(90deg, rgba(37, 99, 235, 0.55), rgba(37, 99, 235, 0.2));
  color: #fff;
  font-weight: 500;
}

/* 悬停不要盖掉选中态（否则鼠标划过当前项时高亮会"闪没"） */
.side-menu :deep(.el-menu-item:not(.is-active):hover),
.side-menu :deep(.el-sub-menu:not(.is-active) > .el-sub-menu__title:hover) {
  background: rgba(255, 255, 255, 0.07);
}

/*
 * ---------------- 收缩态：图标水平居中 ----------------
 * Element Plus 是按「菜单宽 = 64px、图标 24px」来算内边距的（左右各 20px）。
 * 而 .side-menu 自己带了 8px 左右 padding，收缩后内容区只剩 48px，
 * 20px 内边距里塞不下图标 → 图标被顶到右边（实测偏右 8px）。
 * 收缩时去掉水平内边距、清掉内边距并强制 flex 居中，图标就稳定居中。
 */
.side-menu.el-menu--collapse {
  padding-left: 0;
  padding-right: 0;
}

.side-menu.el-menu--collapse :deep(.el-menu-item),
.side-menu.el-menu--collapse :deep(.el-sub-menu__title) {
  padding: 0 !important;
  justify-content: center;
}

/*
 * 收缩态下 Element Plus 会在内容外面套一层 .el-menu-tooltip__trigger（用于悬浮提示），
 * 嵌套层级的这层 div 是 width:100% 且左对齐的，只给 li 加 justify-content 只会把它居中，
 * 里面的图标仍贴在左边（实测偏左 20px）。所以这一层也要撑满并居中。
 */
.side-menu.el-menu--collapse :deep(.el-menu-tooltip__trigger) {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  padding: 0;
}

/* 收缩态只留图标：标题文字与展开箭头都收起来 */
.side-menu.el-menu--collapse :deep(.label) {
  display: none;
}

.side-menu.el-menu--collapse :deep(.el-sub-menu__icon-arrow) {
  display: none;
}

.sidebar-footer {
  min-height: 34px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  padding: 5px 10px;
  font-size: 11px;
  line-height: 1.5;
  color: #5b6880;
  text-align: center;
  border-top: 1px solid rgba(255, 255, 255, 0.06);
}

/* 角色名可能很长：单行省略，别把两行挤成三行 */
.sidebar-footer > span {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
