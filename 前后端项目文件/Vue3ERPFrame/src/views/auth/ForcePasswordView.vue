<template>
  <!--
    首次登录强制改密页：独立于后台布局（没有侧边栏/顶栏），只能改密或退出。
    进入条件：后端 user.mustChangePassword = true（建号时密码由系统随机生成）。
  -->
  <div class="force-pwd-page">
    <div class="force-pwd-card">
      <div class="brand">
        <div class="brand-mark">Hs</div>
        <div>
          <h1>修改初始密码</h1>
          <p class="brand-sub">首次登录需要先设置你自己的密码</p>
        </div>
      </div>

      <el-alert
        class="notice"
        type="warning"
        :closable="false"
        show-icon
        title="当前账号使用的是系统生成的初始密码"
        description="为了账号安全，请直接设置一个新密码（无需输入初始密码）；设置成功后需要重新登录，之后才能使用系统功能。"
      />

      <div class="account-line">
        <span class="account-label">账号</span>
        <span class="mono">{{ user?.username || '—' }}</span>
        <span class="account-name">{{ user?.displayName || '' }}</span>
      </div>

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        autocomplete="off"
        @keyup.enter="submit"
      >
        <!-- 首次设置：只填新密码 + 确认，不需要原密码（后端按 mustChangePassword 放行） -->
        <el-form-item label="新密码" prop="newPassword">
          <el-input
            v-model="form.newPassword"
            type="password"
            show-password
            name="erp-force-new-password"
            autocomplete="new-password"
            placeholder="6-32 位，必须同时包含字母和数字"
          />
        </el-form-item>
        <el-form-item label="确认新密码" prop="confirmPassword">
          <el-input
            v-model="form.confirmPassword"
            type="password"
            show-password
            name="erp-force-confirm-password"
            autocomplete="new-password"
            placeholder="请再次输入新密码"
          />
        </el-form-item>

        <div class="actions">
          <el-button @click="logout">退出登录</el-button>
          <el-button type="primary" :loading="saving" @click="submit">确认设置</el-button>
        </div>
      </el-form>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { isErrorNotified, setSessionEnding } from '@/api/http'
import { useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'

import { changeInitialPassword, logout as logoutApi } from '@/api/auth'
import { useMenuStore } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'
import { useUserStore } from '@/stores/user'
import { clearAccessToken } from '@/utils/token'

const router = useRouter()
const userStore = useUserStore()
const menuStore = useMenuStore()
const tabsStore = useTabsStore()

const user = computed(() => userStore.user)
const formRef = ref<FormInstance>()
const saving = ref(false)
const form = reactive({ newPassword: '', confirmPassword: '' })

const rules: FormRules = {
  newPassword: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    { min: 6, max: 32, message: '密码长度需为 6-32 位', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback) => {
        if (!value || (/[A-Za-z]/.test(value) && /\d/.test(value))) {
          callback()
          return
        }
        callback(new Error('密码必须同时包含字母和数字'))
      },
      trigger: 'blur',
    },
  ],
  confirmPassword: [
    { required: true, message: '请再次输入新密码', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback) => {
        if (value === form.newPassword) {
          callback()
          return
        }
        callback(new Error('两次输入的新密码不一致'))
      },
      trigger: 'blur',
    },
  ],
}

/** 清空本地会话（后端已经 revoke 了 refresh 会话） */
async function resetSession() {
  clearAccessToken()
  userStore.clear()
  menuStore.clear()
  tabsStore.reset()
}

async function submit() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  saving.value = true
  try {
    // 首次设置：不发原密码，只提交新密码与确认
    const res = await changeInitialPassword({
      newPassword: form.newPassword,
      confirmPassword: form.confirmPassword,
    })
    if (res.code !== 200) {
      ElMessage.error(res.msg || '密码设置失败')
      return
    }
    ElMessage.success('密码设置成功，请用新密码重新登录')
    await resetSession()
    await router.replace('/login')
  } catch (error: any) {
    if (error?.message && !isErrorNotified(error)) ElMessage.error(error.message)
  } finally {
    saving.value = false
  }
}

async function logout() {
  setSessionEnding(true)
  try {
    await logoutApi()
  } catch {
    // 忽略：本地清理才是关键
  }
  await resetSession()
  await router.replace('/login')
}
</script>

<style scoped>
.force-pwd-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: linear-gradient(135deg, #eef2ff, #f8fafc 45%, #e0f2fe);
}

.force-pwd-card {
  width: min(440px, 100%);
  padding: 26px 26px 20px;
  border: 1px solid var(--erp-border);
  border-radius: 14px;
  background: #fff;
  box-shadow: 0 18px 40px rgba(15, 23, 42, 0.08);
}

.brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
}

.brand-mark {
  width: 40px;
  height: 40px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  color: #fff;
  background: linear-gradient(135deg, #2563eb, #1d4ed8);
}

.brand h1 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: var(--erp-text);
}

.brand-sub {
  margin: 2px 0 0;
  font-size: 12px;
  color: #94a3b8;
}

.notice {
  margin-bottom: 14px;
}

.account-line {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 14px;
  padding: 8px 10px;
  border: 1px solid var(--erp-border);
  border-radius: 8px;
  background: #f8fafc;
  font-size: 12px;
}

.account-label {
  color: #94a3b8;
}

.account-name {
  margin-left: auto;
  color: #64748b;
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 4px;
}
</style>
