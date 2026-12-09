<template>
  <div class="login-page">
    <!-- 左侧品牌区：纯展示，移动端隐藏 -->
    <section class="brand-panel">
      <div class="brand-head">
        <div class="logo">E</div>
        <div>
          <h1>{{ APP_NAME }}</h1>
          <p>Vue3 + Element Plus + Django + SQL Server</p>
        </div>
      </div>

      <ul class="feature-list">
        <li>
          <el-icon><Grid /></el-icon>
          <div>
            <strong>菜单自定义</strong>
            <span>最多三级、自定义路由、系统菜单只读</span>
          </div>
        </li>
        <li>
          <el-icon><Expand /></el-icon>
          <div>
            <strong>菜单级顶栏</strong>
            <span>切换菜单顶栏自动跟随，各菜单独立配置</span>
          </div>
        </li>
        <li>
          <el-icon><Key /></el-icon>
          <div>
            <strong>JWT 双令牌</strong>
            <span>access 5 分钟、refresh 轮换、绝对过期 7 天</span>
          </div>
        </li>
      </ul>

      <p class="brand-foot">© 2026 HsERP · 前后端分离模板</p>
    </section>

    <!-- 右侧表单 -->
    <section class="form-panel">
      <div class="form-card">
        <h2>账号登录</h2>
        <p class="subtitle">请使用企业账号登录管理后台</p>

        <el-form ref="formRef" :model="form" :rules="rules" size="large" @keyup.enter="submit">
          <!--
            企业下拉：账号已改为「企业内唯一」，登录必须先选定所属企业。
            * 打开下拉时列出可选企业（按编号排序，最多 50 家）；输入即远程过滤；
            * 选择后记录企业编号，提交时随登录请求一起发送；
            * 默认选中：上次登录用过的企业（本地记住）> 只有一家时自动选中；
            * 没有任何可选企业时给出明确提示，并禁用登录。
          -->
          <el-form-item prop="enterprise">
            <el-select
              v-model="form.enterprise"
              filterable
              remote
              clearable
              :remote-method="searchEnterpriseOptions"
              :loading="enterpriseLoading"
              :prefix-icon="OfficeBuilding"
              placeholder="请选择所属企业"
              class="block-input"
              popper-class="enterprise-select-popper"
              :no-data-text="enterpriseEmptyText"
              @visible-change="onEnterpriseVisible"
            >
              <el-option
                v-for="item in enterprises"
                :key="item.code"
                :value="item.code"
                :label="item.name"
              >
                <div class="ent-option">
                  <span class="ent-name">{{ item.name }}</span>
                  <span class="ent-code">{{ item.code }}</span>
                </div>
              </el-option>
            </el-select>
            <div v-if="enterpriseUnavailable" class="field-tip warn">
              暂无可选企业，请联系管理员开通后再登录。
            </div>
          </el-form-item>

          <el-form-item prop="username">
            <el-input v-model="form.username" placeholder="请输入账号" :prefix-icon="User" clearable />
          </el-form-item>

          <el-form-item prop="password">
            <el-input
              v-model="form.password"
              type="password"
              placeholder="请输入密码"
              :prefix-icon="Lock"
              show-password
            />
          </el-form-item>

          <el-form-item v-if="captcha.enabled" prop="captchaCode">
            <div class="captcha-row">
              <el-input
                v-model="form.captchaCode"
                placeholder="请输入验证码"
                :prefix-icon="Picture"
                maxlength="6"
                clearable
              />
              <div class="captcha-img" title="点击刷新验证码" @click="loadCaptcha">
                <img v-if="captcha.image" :src="captcha.image" alt="验证码" />
                <el-icon v-else class="loading"><Loading /></el-icon>
              </div>
            </div>
          </el-form-item>

          <div class="form-options">
            <el-checkbox v-model="form.remember">7 天免登录</el-checkbox>
            <span class="hint">默认保持 1 天</span>
          </div>

          <!--
            不在按钮上做 disabled：禁用态没有反馈，一旦判定条件出错用户会完全卡死
            （历史问题：按「当前过滤结果集为空」禁用，搜索无匹配时即便已选企业也点不动）。
            企业未选（或确实没有可选企业）交给 el-form 校验，点击后直接给出原因。
          -->
          <el-button type="primary" class="submit-btn" :loading="loading" @click="submit">
            登 录
          </el-button>
        </el-form>

        <el-alert
          class="demo-tip"
          type="info"
          :closable="false"
          show-icon
          title="演示账号：admin / Admin123456（先输入企业名并选择所属企业）"
        />
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { Expand, Grid, Key, Loading, Lock, OfficeBuilding, Picture, User } from '@element-plus/icons-vue'

import { fetchCaptcha, login, searchEnterprises } from '@/api/auth'
import type { EnterpriseOption } from '@/api/auth'
import { APP_NAME } from '@/config'
import { useMenuStore } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'
import { useUserStore } from '@/stores/user'
import { setAccessToken } from '@/utils/token'
import { setSessionEnding } from '@/api/http'

const route = useRoute()
const router = useRouter()
const menuStore = useMenuStore()
const userStore = useUserStore()
const tabsStore = useTabsStore()

const formRef = ref<FormInstance>()
const loading = ref(false)

const form = reactive({
  // 选中的企业编号（提交给后端；空串时后端会因无法消歧而拒绝）
  enterprise: '',
  username: 'admin',
  password: 'Admin123456',
  captchaCode: '',
  remember: false,
})

const captcha = reactive({
  enabled: true,
  id: '',
  image: '',
})

// 验证码是否必填取决于后端开关（AUTH_CAPTCHA_ENABLED），关闭时表单不展示也不校验
const rules = computed<FormRules>(() => ({
  enterprise: [{ required: true, message: '请选择所属企业', trigger: 'change' }],
  username: [{ required: true, message: '请输入账号', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
  captchaCode: captcha.enabled
    ? [{ required: true, message: '请输入验证码', trigger: 'blur' }]
    : [],
}))

// ---------------------------------------------------------------------------
// 企业下拉：初始化列表 + 远程过滤 + 默认选中 + 空列表提示
// ---------------------------------------------------------------------------
// 记住上次登录成功的企业：下次打开登录页默认选中它（多企业账号不用每次重选）
const LAST_ENTERPRISE_KEY = 'hs_erp_last_enterprise'

const enterprises = ref<EnterpriseOption[]>([])
const enterpriseLoading = ref(false)
const enterpriseReady = ref(false)
const enterpriseError = ref('')
// 全量列表的条数（只在「无关键词」的请求里更新）：不能用过滤结果判断「有没有企业」，
// 否则搜索无匹配时会把「已选中企业」的登录按钮误锁成不可点。
const enterpriseTotal = ref<number | null>(null)
const enterpriseKeyword = ref('')
let enterpriseTimer: ReturnType<typeof setTimeout> | null = null

// 确实没有任何可选企业（全量为空且没有报错）
const enterpriseUnavailable = computed(
  () => enterpriseTotal.value === 0 && !enterpriseError.value,
)

// 下拉空文本：请求失败 > 搜索无匹配 > 全量为空，三种情况分开说
const enterpriseEmptyText = computed(() => {
  if (enterpriseError.value) return enterpriseError.value
  if (enterpriseKeyword.value) return '没有匹配的企业，试试企业名称或编号'
  return '暂无可选企业，请联系管理员开通'
})

function currentEnterpriseValid(list: EnterpriseOption[]) {
  return !!form.enterprise && list.some((item) => item.code === form.enterprise)
}

/** 默认选中：已选且仍存在 > 上次登录用过的 > 只有一家时自动选中 > 不选 */
function applyDefaultEnterprise(list: EnterpriseOption[]) {
  if (currentEnterpriseValid(list)) return
  let remembered = ''
  try {
    remembered = localStorage.getItem(LAST_ENTERPRISE_KEY) || ''
  } catch {
    remembered = ''
  }
  if (remembered && list.some((item) => item.code === remembered)) {
    form.enterprise = remembered
    return
  }
  form.enterprise = list.length === 1 ? list[0].code : ''
}

async function loadEnterpriseOptions(keyword = '') {
  enterpriseLoading.value = true
  enterpriseError.value = ''
  enterpriseKeyword.value = keyword
  try {
    const res = await searchEnterprises(keyword, 50)
    if (res.code !== 200 || !res.data) {
      enterpriseError.value = res.msg || '企业列表加载失败'
      return
    }
    enterprises.value = res.data.list || []
    enterpriseReady.value = true
    // 只在「未输入关键词」时记录全量条数并套默认值：
    // 搜索结果是过滤后的子集，拿它判断「有没有企业」会误伤已选中的场景
    if (!keyword) {
      enterpriseTotal.value = enterprises.value.length
      applyDefaultEnterprise(enterprises.value)
    }
  } catch {
    enterpriseError.value = '企业列表加载失败，请检查网络后重试'
  } finally {
    enterpriseLoading.value = false
  }
}

/** 输入即过滤（200ms 防抖）；清空关键词时回到完整列表 */
function searchEnterpriseOptions(keyword: string) {
  const text = (keyword || '').trim()
  if (enterpriseTimer) clearTimeout(enterpriseTimer)
  enterpriseTimer = setTimeout(() => loadEnterpriseOptions(text), 200)
}

function onEnterpriseVisible(open: boolean) {
  // 首屏预取失败（网络抖动等）时，展开下拉再补拉一次；成功过就不再重复请求
  if (open && !enterpriseReady.value) loadEnterpriseOptions('')
}

function rememberEnterprise(code: string) {
  try {
    if (code) localStorage.setItem(LAST_ENTERPRISE_KEY, code)
  } catch {
    // 隐私模式下 localStorage 可能不可写：记不住就算了，不影响登录
  }
}

async function loadCaptcha() {
  try {
    const res = await fetchCaptcha()
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '验证码加载失败')
      return
    }
    captcha.enabled = res.data.enabled
    captcha.id = res.data.captchaId
    captcha.image = res.data.image
  } catch {
    captcha.image = ''
  }
}

async function submit() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  loading.value = true
  try {
    const res = await login({
      enterprise: form.enterprise.trim(),
      username: form.username.trim(),
      password: form.password,
      captchaId: captcha.id,
      captchaCode: form.captchaCode.trim(),
      remember: form.remember,
    })

    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '登录失败')
      // 验证码是一次性的，失败后必须换一张，否则用户会一直看到「验证码错误」
      form.captchaCode = ''
      await loadCaptcha()
      return
    }

    setSessionEnding(false)
    setAccessToken(res.data.accessToken)
    rememberEnterprise(form.enterprise)
    userStore.setUser(res.data.user)
    tabsStore.reset()

    // 首次登录（系统生成的初始密码）→ 先改密，改完才允许进系统
    if (res.data.user.mustChangePassword) {
      ElMessage.warning('首次登录请先修改初始密码')
      await router.replace('/change-password')
      return
    }

    await menuStore.load(true)

    ElMessage.success(`欢迎回来，${res.data.user.displayName}`)
    const redirect = (route.query.redirect as string) || ''
    router.replace(redirect && redirect !== '/login' ? redirect : menuStore.defaultPath || '/no-menu')
  } catch (error: any) {
    ElMessage.error(error?.message || '登录失败，请检查后端服务是否已启动')
    await loadCaptcha()
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  const preset = (route.query.username as string) || ''
  if (preset) {
    form.username = preset
    form.password = ''
  }
  loadCaptcha()
  // 预取一次企业列表：默认选中（上次企业 / 唯一企业）必须在首屏就生效
  loadEnterpriseOptions('')
})
</script>

<style scoped>
.block-input {
  width: 100%;
}

/* 企业下拉选中后的提示行（无可选企业时给出原因） */
.field-tip {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--el-text-color-secondary);
}

.field-tip.warn {
  color: var(--el-color-warning);
}

.ent-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
}

.ent-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ent-code {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}

.login-page {
  display: flex;
  min-height: 100vh;
  background: #f4f6fb;
}

.brand-panel {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  width: 46%;
  padding: 48px;
  color: #fff;
  background: radial-gradient(1200px 600px at 10% 10%, #1e3a8a 0%, #0f172a 55%, #0b1222 100%);
  position: relative;
  overflow: hidden;
}

.brand-panel::after {
  content: '';
  position: absolute;
  inset: auto -120px -160px auto;
  width: 420px;
  height: 420px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(59, 130, 246, 0.35), transparent 65%);
}

.brand-head {
  display: flex;
  align-items: center;
  gap: 14px;
  position: relative;
  z-index: 1;
}

.logo {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  font-weight: 700;
  background: linear-gradient(135deg, #60a5fa, #1d4ed8);
}

.brand-head h1 {
  margin: 0;
  font-size: 22px;
  letter-spacing: 0.5px;
}

.brand-head p {
  margin: 4px 0 0;
  font-size: 12px;
  color: #93a4c3;
}

.feature-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 22px;
  position: relative;
  z-index: 1;
}

.feature-list li {
  display: flex;
  gap: 14px;
  align-items: flex-start;
}

.feature-list .el-icon {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: rgba(59, 130, 246, 0.18);
  color: #93c5fd;
  font-size: 16px;
  flex-shrink: 0;
}

.feature-list strong {
  display: block;
  font-size: 14px;
  margin-bottom: 3px;
}

.feature-list span {
  font-size: 12px;
  color: #8b9ab7;
}

.brand-foot {
  margin: 0;
  font-size: 11px;
  color: #5c6a85;
  position: relative;
  z-index: 1;
}

.form-panel {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 32px;
}

.form-card {
  width: 100%;
  max-width: 380px;
  background: #fff;
  border-radius: 14px;
  padding: 32px 30px 26px;
  box-shadow: 0 12px 40px rgba(16, 26, 46, 0.08);
}

.form-card h2 {
  margin: 0;
  font-size: 20px;
}

.subtitle {
  margin: 6px 0 22px;
  font-size: 12px;
  color: var(--erp-text-secondary);
}

.captcha-row {
  display: flex;
  gap: 10px;
  width: 100%;
}

.captcha-img {
  width: 118px;
  height: 40px;
  border-radius: 6px;
  border: 1px solid var(--erp-border);
  overflow: hidden;
  cursor: pointer;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #f8fafd;
}

.captcha-img img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.loading {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.form-options {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 2px 0 18px;
}

.hint {
  font-size: 11px;
  color: #9aa5b8;
}

.submit-btn {
  width: 100%;
  height: 42px;
  font-size: 14px;
  letter-spacing: 4px;
}

.demo-tip {
  margin-top: 20px;
}

@media (max-width: 900px) {
  .brand-panel {
    display: none;
  }
}
</style>
