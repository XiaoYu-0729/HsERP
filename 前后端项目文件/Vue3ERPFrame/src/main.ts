import { createApp } from 'vue'
import { ElMessage } from 'element-plus'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'

import 'element-plus/dist/index.css'
// Word / Excel 预览组件（docx-preview / exceljs 的页面样式都在这里，不引入等于没样式）
import 'vue3-office-preview/style.css'
import '@/styles/index.css'

import App from './App.vue'
import router from './router'
import { setForcePasswordHandler, setUnauthorizedHandler } from '@/api/http'
import { useMenuStore } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'
import { useUserStore } from '@/stores/user'
import { clearAccessToken } from '@/utils/token'
// 注册 highlight.js 语言（side effect，必须在渲染代码文件之前执行）
import '@/plugins/highlightjs'
// 注册 highlight.js 语言（side effect，必须在渲染代码文件之前执行）
import '@/plugins/highlightjs'

const app = createApp(App)
const pinia = createPinia()

app.use(pinia)
app.use(router)
app.use(ElementPlus, { locale: zhCn })

// 全量注册 Element Plus 图标：菜单配置里填写图标名即可直接渲染
for (const [name, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(name, component)
}

/** 会话彻底失效（refresh 也失败）时的统一兜底：清状态 + 跳登录 */
setUnauthorizedHandler(() => {
  clearAccessToken()
  useUserStore().clear()
  useMenuStore().clear()
  useTabsStore().reset()
  const current = router.currentRoute.value
  if (current.meta.public) return
  router.replace({ path: '/login', query: current.fullPath === '/' ? {} : { redirect: current.fullPath } })
})

/**
 * 首次登录未改密：不管当前在哪个页面，统一拽回改密页。
 * 后端已经拦掉除「改密 / 读自己资料 / 登出」外的所有接口，前端只负责把用户送过去。
 */
setForcePasswordHandler(() => {
  const current = router.currentRoute.value
  if (current.name === 'change-password' || current.meta.public) return
  ElMessage.warning('请先修改初始密码')
  router.replace('/change-password')
})

app.mount('#app')
