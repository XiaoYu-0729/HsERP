<template>
  <div class="page">
    <div class="card">
      <div class="toolbar">
        <div>
          <h2 class="page-title">表单示例</h2>
          <p class="page-subtitle">这个页面在菜单里配置了「启用顶栏 + 绑定示例导航」，注意顶部横向导航是否跟着切换</p>
        </div>
        <el-tag effect="plain">视图标识：demo-form</el-tag>
      </div>

      <el-form ref="formRef" :model="form" :rules="rules" label-width="92px" class="form">
        <el-row :gutter="18">
          <el-col :span="12">
            <el-form-item label="客户名称" prop="name">
              <el-input v-model="form.name" placeholder="请输入客户名称" maxlength="40" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户编号" prop="code">
              <el-input v-model="form.code" placeholder="例如 CUS-2026001" maxlength="32" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户类型" prop="type">
              <el-select v-model="form.type" placeholder="请选择" style="width: 100%">
                <el-option label="直客" value="direct" />
                <el-option label="渠道商" value="channel" />
                <el-option label="战略客户" value="strategic" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="签约日期" prop="date">
              <el-date-picker v-model="form.date" type="date" placeholder="选择日期" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="信用额度" prop="credit">
              <el-input-number v-model="form.credit" :min="0" :step="1000" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="是否含税">
              <el-radio-group v-model="form.tax">
                <el-radio :value="true">含税</el-radio>
                <el-radio :value="false">不含税</el-radio>
              </el-radio-group>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="备注">
              <el-input v-model="form.remark" type="textarea" :rows="3" maxlength="200" show-word-limit />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item>
          <el-button type="primary" :loading="submitting" @click="submit">提交</el-button>
          <el-button @click="reset">重置</el-button>
        </el-form-item>
      </el-form>
    </div>

    <div v-if="submitted" class="card result">
      <h3>提交结果（仅前端演示，未落库）</h3>
      <pre class="mono">{{ submitted }}</pre>
    </div>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'

const formRef = ref<FormInstance>()
const submitting = ref(false)
const submitted = ref('')

const form = reactive({
  name: '',
  code: '',
  type: '',
  date: '',
  credit: 0,
  tax: true,
  remark: '',
})

const rules: FormRules = {
  name: [{ required: true, message: '请输入客户名称', trigger: 'blur' }],
  code: [{ required: true, message: '请输入客户编号', trigger: 'blur' }],
  type: [{ required: true, message: '请选择客户类型', trigger: 'change' }],
}

async function submit() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  try {
    await new Promise((resolve) => setTimeout(resolve, 300))
    submitted.value = JSON.stringify(form, null, 2)
    ElMessage.success('提交成功（演示）')
  } finally {
    submitting.value = false
  }
}

function reset() {
  formRef.value?.resetFields()
  submitted.value = ''
}
</script>

<style scoped>
.form {
  max-width: 820px;
  margin-top: 8px;
}

.result {
  margin-top: 12px;
  padding: 16px 18px;
}

.result h3 {
  margin: 0 0 10px;
  font-size: 13px;
}

.result pre {
  margin: 0;
  padding: 12px;
  border-radius: 8px;
  background: #0f172a;
  color: #cbd5e1;
  font-size: 12px;
  line-height: 1.6;
  overflow: auto;
}
</style>
