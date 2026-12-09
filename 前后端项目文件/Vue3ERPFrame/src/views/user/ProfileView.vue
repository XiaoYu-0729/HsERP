<template>
  <div class="page profile-page">
    <div class="card side-card">
      <el-avatar :size="64" class="avatar">{{ avatarText }}</el-avatar>
      <h3 class="name">{{ user?.displayName }}</h3>
      <p class="mono username">@{{ user?.username }}</p>
      <el-tag :type="userStore.roleTagType" effect="light" size="small">{{ user?.roleLabel }}</el-tag>

      <el-divider />

      <ul class="facts">
        <li>
          <span>企业 ID</span>
          <strong class="mono">{{ user?.enterpriseId || '—' }}</strong>
        </li>
        <li>
          <span>手机号</span>
          <strong class="mono">{{ user?.phone || '未填写' }}</strong>
        </li>
        <li>
          <span>邮箱</span>
          <strong class="mono">{{ user?.email || '未填写' }}</strong>
        </li>
        <li>
          <span>注册时间</span>
          <strong class="mono">{{ user?.dateJoined || '—' }}</strong>
        </li>
        <li>
          <span>最后登录</span>
          <strong class="mono">{{ user?.lastLogin || '—' }}</strong>
        </li>
      </ul>
    </div>

    <div class="card main-card">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="基本资料" name="basic">
          <el-form ref="profileRef" :model="profileForm" :rules="profileRules" label-width="92px" class="form">
            <el-form-item label="账号">
              <el-input :model-value="user?.username" disabled />
              <div class="field-tip">账号创建后不可修改</div>
            </el-form-item>
            <el-form-item label="昵称" prop="nickname">
              <el-input v-model="profileForm.nickname" maxlength="32" />
            </el-form-item>
            <el-form-item label="手机号" prop="phone">
              <el-input v-model="profileForm.phone" placeholder="选填" maxlength="32" />
            </el-form-item>
            <el-form-item label="邮箱" prop="email">
              <el-input v-model="profileForm.email" placeholder="选填" maxlength="254" />
            </el-form-item>
            <el-form-item>
              <el-button type="primary" :loading="savingProfile" @click="saveProfile">保存资料</el-button>
            </el-form-item>
          </el-form>
        </el-tab-pane>

        <el-tab-pane label="安全设置" name="security">
          <el-alert
            class="tip"
            type="info"
            :closable="false"
            show-icon
            title="修改密码后所有会话立即失效，需要用新密码重新登录。"
          />
          <el-form ref="pwdRef" :model="pwdForm" :rules="pwdRules" label-width="92px" class="form">
            <el-form-item label="原密码" prop="oldPassword">
              <el-input v-model="pwdForm.oldPassword" type="password" show-password />
            </el-form-item>
            <el-form-item label="新密码" prop="newPassword">
              <el-input v-model="pwdForm.newPassword" type="password" show-password placeholder="6-32 位，含字母与数字" />
            </el-form-item>
            <el-form-item label="确认密码" prop="confirmPassword">
              <el-input v-model="pwdForm.confirmPassword" type="password" show-password />
            </el-form-item>
            <el-form-item>
              <el-button type="primary" :loading="savingPwd" @click="savePassword">修改密码</el-button>
            </el-form-item>
          </el-form>

          <el-divider content-position="left">令牌策略（当前实现）</el-divider>
          <ul class="token-facts">
            <li><strong>access_token</strong> 5 分钟，放内存/sessionStorage，请求头 Bearer</li>
            <li><strong>refresh_token</strong> HttpOnly Cookie，默认 1 天，勾选免登录 7 天</li>
            <li><strong>每次刷新</strong>轮换 refresh_token，旧令牌立即作废（Redis 记录 jti）</li>
            <li><strong>绝对过期</strong>登录时间 + 7 天，到期必须重新登录</li>
          </ul>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'

import { changePassword } from '@/api/auth'
import http from '@/api/http'
import { useMenuStore } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'
import { useUserStore } from '@/stores/user'
import { clearAccessToken } from '@/utils/token'

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()
const menuStore = useMenuStore()
const tabsStore = useTabsStore()

const user = computed(() => userStore.user)
const avatarText = computed(() => (user.value?.displayName || 'U').slice(0, 1).toUpperCase())

const activeTab = ref('basic')
const profileRef = ref<FormInstance>()
const pwdRef = ref<FormInstance>()
const savingProfile = ref(false)
const savingPwd = ref(false)

const profileForm = reactive({ nickname: '', phone: '', email: '' })
const pwdForm = reactive({ oldPassword: '', newPassword: '', confirmPassword: '' })

const profileRules: FormRules = {
  nickname: [{ required: true, message: '请输入昵称', trigger: 'blur' }],
  phone: [{ pattern: /^$|^\+?\d{6,20}$/, message: '手机号格式不正确', trigger: 'blur' }],
  email: [{ type: 'email', message: '邮箱格式不正确', trigger: 'blur' }],
}

const pwdRules: FormRules = {
  oldPassword: [{ required: true, message: '请输入原密码', trigger: 'blur' }],
  newPassword: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    { min: 6, max: 32, message: '长度 6-32 位', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback) => {
        if (/^(?=.*[A-Za-z])(?=.*\d)/.test(value || '')) {
          callback()
          return
        }
        callback(new Error('密码必须包含字母和数字'))
      },
      trigger: 'blur',
    },
  ],
  confirmPassword: [
    { required: true, message: '请再次输入新密码', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback) => {
        if (value === pwdForm.newPassword) {
          callback()
          return
        }
        callback(new Error('两次输入的密码不一致'))
      },
      trigger: 'blur',
    },
  ],
}

function fillProfile() {
  profileForm.nickname = user.value?.nickname || ''
  profileForm.phone = user.value?.phone || ''
  profileForm.email = user.value?.email || ''
}

async function saveProfile() {
  const valid = await profileRef.value?.validate().catch(() => false)
  if (!valid) return
  savingProfile.value = true
  try {
    const res = (await http.put('/auth/profile/', profileForm)) as any
    if (res.code !== 200) {
      ElMessage.error(res.msg || '保存失败')
      return
    }
    userStore.setUser(res.data)
    ElMessage.success('资料已更新')
  } finally {
    savingProfile.value = false
  }
}

async function savePassword() {
  const valid = await pwdRef.value?.validate().catch(() => false)
  if (!valid) return
  savingPwd.value = true
  try {
    const res = await changePassword({ ...pwdForm })
    if (res.code !== 200) {
      ElMessage.error(res.msg || '修改失败')
      return
    }
    ElMessage.success('密码已修改，请重新登录')
    clearAccessToken()
    userStore.clear()
    menuStore.clear()
    tabsStore.reset()
    setTimeout(() => router.replace('/login'), 600)
  } finally {
    savingPwd.value = false
  }
}

onMounted(() => {
  fillProfile()
  if (route.query.tab === 'security') activeTab.value = 'security'
})
</script>

<style scoped>
.profile-page {
  display: grid;
  grid-template-columns: 280px 1fr;
  gap: 12px;
  align-items: start;
}

@media (max-width: 900px) {
  .profile-page {
    grid-template-columns: 1fr;
  }
}

.side-card {
  padding: 24px 20px;
  text-align: center;
}

.avatar {
  background: linear-gradient(135deg, #60a5fa, #1d4ed8);
  color: #fff;
  font-size: 24px;
  margin-bottom: 10px;
}

.name {
  margin: 0;
  font-size: 16px;
}

.username {
  margin: 4px 0 8px;
  color: #94a3b8;
  font-size: 12px;
}

.facts {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  text-align: left;
}

.facts li {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  font-size: 12px;
}

.facts span {
  color: #94a3b8;
}

.facts strong {
  font-weight: 500;
  color: #334155;
  text-align: right;
}

.main-card {
  padding: 8px 20px 20px;
  min-height: 420px;
}

.form {
  max-width: 460px;
  margin-top: 10px;
}

.field-tip {
  font-size: 11px;
  color: #94a3b8;
}

.tip {
  margin: 10px 0 4px;
  max-width: 620px;
}

.token-facts {
  margin: 0;
  padding-left: 18px;
  font-size: 12px;
  line-height: 2;
  color: #475569;
  max-width: 620px;
}

.token-facts strong {
  color: #1f2937;
  font-family: Consolas, monospace;
}
</style>
