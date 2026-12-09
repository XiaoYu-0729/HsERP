<template>
  <div class="page">
    <div class="card not-found">
      <div class="code">404</div>
      <h2>页面不存在</h2>
      <p>该地址没有对应的菜单或视图，可能是菜单被删除，或者路径拼写有误。</p>
      <p class="mono path">{{ route.fullPath }}</p>
      <div class="actions">
        <el-button type="primary" @click="router.push('/dashboard')">返回首页</el-button>
        <el-button @click="router.back()">返回上一页</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()
</script>

<style scoped>
.not-found {
  max-width: 520px;
  margin: 40px auto;
  padding: 36px 28px;
  text-align: center;
}

.code {
  font-size: 52px;
  font-weight: 700;
  line-height: 1;
  background: linear-gradient(135deg, #93c5fd, #2563eb);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

h2 {
  margin: 12px 0 8px;
  font-size: 17px;
}

p {
  margin: 0 0 6px;
  font-size: 12.5px;
  color: var(--erp-text-secondary);
  line-height: 1.7;
}

.path {
  color: #94a3b8;
}

.actions {
  margin-top: 20px;
  display: flex;
  justify-content: center;
  gap: 10px;
}
</style>
