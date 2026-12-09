<template>
  <div class="page">
    <div class="card forbidden">
      <div class="code">403</div>
      <h2>没有访问权限</h2>
      <p>当前角色「{{ userStore.roleLabel }}」无权访问该页面，请联系管理员调整角色。</p>
      <div class="actions">
        <el-button type="primary" @click="router.push('/dashboard')">返回首页</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'

import { useUserStore } from '@/stores/user'

const router = useRouter()
const userStore = useUserStore()
</script>

<style scoped>
.forbidden {
  max-width: 520px;
  margin: 40px auto;
  padding: 36px 28px;
  text-align: center;
}

.code {
  font-size: 52px;
  font-weight: 700;
  line-height: 1;
  background: linear-gradient(135deg, #fca5a5, #dc2626);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

h2 {
  margin: 12px 0 8px;
  font-size: 17px;
}

p {
  margin: 0;
  font-size: 12.5px;
  color: var(--erp-text-secondary);
}

.actions {
  margin-top: 20px;
}
</style>
