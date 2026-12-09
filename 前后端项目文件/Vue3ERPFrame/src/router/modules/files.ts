import type { NavModule } from './types'

/**
 * 文件管理（侧边栏**一级菜单**，与「基础资料」「个人中心」同级）。
 *
 * 菜单结构由后端 `seed_data.SYSTEM_MENUS` 维护；这里把 `/files/personal` 注册成静态路由，
 * 让 `moduleOfPath()` 认得出它属于哪个模块 —— 标签标题、兜底落地路径、模块上下文都有据可依。
 *
 * **路径即作用域**：每个文件管理页都是一条**纯路径**（不带 `?`），
 * `/files/personal` 是个人文件页；同一 `/files` 下的其它文件域（如 `/files/hr`）
 * 走兜底路由渲染同一个组件，各自拥有独立的管理根目录。
 * 需要扩展的子路由（例如 `/files/personal` 下的详情页）都写在 `files/` 前缀下。
 */
export const filesModule: NavModule = {
  key: 'files',
  label: '文件管理',
  sort: 35,
  defaultPath: '/files/personal',
  routes: [
    {
      // 个人文件页：唯一「个人」作用域
      path: 'files/personal',
      name: 'files-personal',
      component: () => import('@/views/files/FileManageView.vue'),
      // 不做角色限制：菜单对所有人可见，目录本身按企业隔离（后端 filestore 兜底）
      meta: { title: '个人文件', icon: 'FolderOpened' },
    },
    {
      // 其它文件域（/files/hr、/files/admin、/files/xxx…）复用同一个组件，
      // 作用域 = 当前路由路径；是否可访问由「有没有对应菜单 / 顶栏项」决定。
      // 放在 `files/personal` 之后，避免抢占精确匹配。
      path: 'files/:domain',
      name: 'files-domain',
      component: () => import('@/views/files/FileManageView.vue'),
      meta: { title: '文件管理', icon: 'FolderOpened' },
    },
  ],
}
