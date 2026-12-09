<template>
  <el-drawer
    v-model="visible"
    :title="isEdit ? '编辑企业信息' : '添加企业'"
    size="660px"
    :close-on-click-modal="false"
    destroy-on-close
    @closed="afterClosed"
  >
    <template #header>
      <div class="drawer-head">
        <h3 class="drawer-title">{{ isEdit ? '编辑企业信息' : '添加企业' }}</h3>
        <p class="drawer-sub">
          {{ isEdit ? '企业编号可修改，保存后会同步更新该企业下账号、角色、菜单与部门的归属'
            : '填写企业档案；创建时间自动取当前系统时间，不可修改' }}
        </p>
      </div>
    </template>

    <el-form ref="formRef" :model="form" :rules="rules" label-position="top" class="drawer-form-grid">
      <el-form-item label="编号" prop="code">
        <!-- 编辑同样可改：后端会把账号 / 角色 / 菜单 / 部门的归属一起迁到新编号 -->
        <el-input v-model="form.code" maxlength="20" show-word-limit />
        <div class="field-tip">
          {{ isEdit
            ? '最多 20 个字符；企业编号可修改，保存后该企业下账号、角色、菜单、部门的归属会同步更新'
            : '最多 20 个字符，建档后仍可修改' }}
        </div>
      </el-form-item>

      <el-form-item label="名称" prop="name">
        <el-input v-model="form.name" maxlength="128" />
      </el-form-item>

      <el-form-item label="英文名" prop="englishName">
        <el-input v-model="form.englishName" maxlength="128" />
      </el-form-item>

      <el-form-item label="创建时间" prop="createdAt">
        <!-- 建档信息：自动取当前系统时间并锁死，新增/编辑都不可修改 -->
        <el-date-picker
          v-model="form.createdAt"
          type="datetime"
          value-format="YYYY-MM-DD HH:mm:ss"
          format="YYYY-MM-DD HH:mm:ss"
          placeholder="自动取当前系统时间"
          disabled
          :clearable="false"
          style="width: 100%"
        />
        <div class="field-tip">自动取当前系统时间，建档后不可修改</div>
      </el-form-item>

      <el-form-item label="电话" prop="phone">
        <el-input v-model="form.phone" maxlength="32" />
      </el-form-item>

      <el-form-item label="传真" prop="fax">
        <el-input v-model="form.fax" maxlength="32" />
      </el-form-item>

      <el-form-item label="邮编" prop="postcode">
        <el-input v-model="form.postcode" maxlength="16" />
      </el-form-item>

      <el-form-item label="邮箱" prop="email">
        <el-input v-model="form.email" maxlength="254" />
      </el-form-item>

      <el-form-item label="网址" prop="website">
        <el-input v-model="form.website" maxlength="255" />
      </el-form-item>

      <el-form-item label="法人" prop="legalPerson">
        <el-input v-model="form.legalPerson" maxlength="64" />
      </el-form-item>

      <el-form-item label="地址" prop="address" class="span-2">
        <el-input v-model="form.address" maxlength="255" />
      </el-form-item>

      <el-form-item label="备注" prop="remark" class="span-2">
        <el-input v-model="form.remark" type="textarea" :rows="3" maxlength="500" show-word-limit />
      </el-form-item>

      <el-form-item label="主机构">
        <el-checkbox v-model="form.isMain">设为主机构</el-checkbox>
      </el-form-item>

      <el-form-item label="LOG图片地址" prop="logoUrl" class="span-2">
        <div class="logo-row">
          <el-input v-model="form.logoUrl" maxlength="255" placeholder="https://..." />
          <el-button :disabled="!form.logoUrl" @click="logoVisible = true">图片</el-button>
        </div>
      </el-form-item>
    </el-form>

    <template #footer>
      <div class="drawer-footer">
        <el-button @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">
          {{ isEdit ? '保存' : '创建' }}
        </el-button>
      </div>
    </template>

    <el-dialog v-model="logoVisible" title="LOG 图片预览" width="420px" append-to-body>
      <div class="logo-preview">
        <el-image :src="form.logoUrl" fit="contain" style="max-height: 320px; width: 100%">
          <template #error>
            <div class="logo-empty">图片加载失败，请检查地址</div>
          </template>
        </el-image>
      </div>
    </el-dialog>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { isErrorNotified } from '@/api/http'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'

import { createEnterprise, updateEnterprise, type EnterpriseForm } from '@/api/enterprise'
import type { Enterprise } from '@/types'
import { nowText } from '@/utils/datetime'

const props = defineProps<{ modelValue: boolean; enterprise?: Enterprise | null }>()
const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'saved'): void
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value),
})

const isEdit = computed(() => !!props.enterprise?.id)

const formRef = ref<FormInstance>()
const saving = ref(false)
const logoVisible = ref(false)

const blank = (): EnterpriseForm & { id: string; createdAt: string } => ({
  id: '',
  code: '',
  name: '',
  englishName: '',
  phone: '',
  fax: '',
  postcode: '',
  email: '',
  website: '',
  legalPerson: '',
  address: '',
  remark: '',
  isMain: false,
  logoUrl: '',
  // 新建时直接展示当前系统时间；真实值仍由后端 created_at 写入
  createdAt: nowText(),
})

const form = reactive(blank())

const rules = computed<FormRules>(() => ({
  code: [
    { required: true, message: '请输入企业编号', trigger: 'blur' },
    { max: 20, message: '编号最多 20 个字符', trigger: 'blur' },
  ],
  name: [{ required: true, message: '请输入企业名称', trigger: 'blur' }],
  email: [{ type: 'email', message: '邮箱格式不正确', trigger: 'blur' }],
  // 创建时间由系统自动填充且锁死，不需要用户校验
}))

watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    Object.assign(form, blank())
    if (props.enterprise) {
      Object.assign(form, {
        id: props.enterprise.id,
        code: props.enterprise.code,
        name: props.enterprise.name,
        englishName: props.enterprise.englishName,
        phone: props.enterprise.phone,
        fax: props.enterprise.fax,
        postcode: props.enterprise.postcode,
        email: props.enterprise.email,
        website: props.enterprise.website,
        legalPerson: props.enterprise.legalPerson,
        address: props.enterprise.address,
        remark: props.enterprise.remark,
        isMain: props.enterprise.isMain,
        logoUrl: props.enterprise.logoUrl,
        createdAt: props.enterprise.createdAt,
      })
    }
    formRef.value?.clearValidate()
  },
)

function afterClosed() {
  saving.value = false
  logoVisible.value = false
}

async function submit() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  saving.value = true
  try {
    const payload: EnterpriseForm = {
      // 只有新建才提交创建时间；编辑接口会忽略该字段
      ...(isEdit.value ? {} : { createdAt: form.createdAt }),
      code: form.code,
      name: form.name,
      englishName: form.englishName,
      phone: form.phone,
      fax: form.fax,
      postcode: form.postcode,
      email: form.email,
      website: form.website,
      legalPerson: form.legalPerson,
      address: form.address,
      remark: form.remark,
      isMain: form.isMain,
      logoUrl: form.logoUrl,
    }

    const res = isEdit.value
      ? await updateEnterprise(form.id, payload)
      : await createEnterprise(payload)

    if (res.code !== 200) {
      ElMessage.error(res.msg || '保存失败')
      return
    }
    ElMessage.success(isEdit.value ? '企业信息已保存' : '企业已创建')
    visible.value = false
    emit('saved')
  } catch (error: any) {
    if (error?.message && !isErrorNotified(error)) ElMessage.error(error.message)
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.logo-row {
  display: flex;
  gap: 8px;
  width: 100%;
}

.logo-preview {
  display: flex;
  justify-content: center;
  min-height: 120px;
}

.logo-empty {
  color: #94a3b8;
  font-size: 12px;
  padding: 40px 0;
}

</style>
