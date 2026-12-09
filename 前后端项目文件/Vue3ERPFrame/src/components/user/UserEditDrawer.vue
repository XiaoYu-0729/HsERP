<template>
  <el-drawer
    v-model="visible"
    size="min(660px, 96vw)"
    :close-on-click-modal="false"
    destroy-on-close
    @closed="afterClosed"
  >
    <template #header>
      <div class="drawer-head">
        <h3 class="drawer-title">编辑用户</h3>
        <p class="drawer-sub">
          账号创建后不可修改；员工绑定可换绑或解绑。这里维护昵称、权限、角色与密码，状态请在列表里禁用 / 启用
        </p>
      </div>
    </template>

    <!-- 头部摘要：一眼看清在编辑谁 -->
    <div v-if="user" class="user-summary">
      <el-avatar :size="38" class="avatar">{{ initial }}</el-avatar>
      <div class="summary-main">
        <div class="summary-name">
          {{ user.nickname || user.username }}
          <span class="mono summary-account">@{{ user.username }}</span>
        </div>
      </div>
      <div class="summary-tags">
        <el-tag size="small" effect="plain" :type="permissionTagType">
          {{ user.permissionLabel || user.roleLabel }}
        </el-tag>
        <!-- 与列表状态列同款：描边标签（样式见 styles/index.css 的 .status-tag）。
             状态只在列表的「禁用 / 启用」里改，抽屉里只做展示 -->
        <el-tag
          size="small"
          effect="plain"
          class="status-tag"
          :class="`is-${statusTag.value}`"
          :type="statusTag.type"
        >
          {{ statusTag.label }}
        </el-tag>
      </div>
    </div>

    <!-- 基本信息：账号只读（创建后不可改），昵称可改 -->
    <div class="edit-section">
      <div class="section-title">
        基本信息
        <!-- 企业归属不再占一个字段位置：值放进 tooltip，悬停可见 -->
        <el-tooltip placement="top">
          <template #content>
            <div class="ent-tip">
              <div>所属企业：{{ user?.enterpriseId || '未绑定企业' }}</div>
              <div class="ent-tip-sub">企业归属在创建账号时确定，不可修改</div>
            </div>
          </template>
          <el-icon class="title-info" data-role="enterprise-tip"><InfoFilled /></el-icon>
        </el-tooltip>
      </div>
      <el-form
        ref="basicFormRef"
        :model="form"
        :rules="basicRules"
        label-position="top"
        class="drawer-form-grid readonly-grid"
      >
        <el-form-item>
          <template #label>
            <span class="form-label">账号</span>
          </template>
          <!-- 账号创建后不可修改：这里恒为禁用态，后端也会拒绝改动 -->
          <el-input
            :model-value="user?.username || ''"
            name="erp-edit-account"
            disabled
            data-role="account-readonly"
          />
        </el-form-item>

        <el-form-item label="昵称" prop="nickname">
          <el-input
            v-model="form.nickname"
            name="erp-edit-nickname"
            autocomplete="off"
            placeholder="显示名称"
          />
        </el-form-item>

        <!--
          第二行：员工绑定 ｜ 创建日期。
          这两项原来单独占一个「员工绑定」分组，现并入基本信息表单并紧跟第一行，
          沿用同一套栅格（两列等宽、标签在上、说明文字在控件下方），
          因此与第一行的账号 / 昵称完全同宽同基线；窄屏由栅格的断点自动降为单列。
        -->
        <el-form-item>
          <template #label>
            <span class="form-label">
              员工绑定
              <el-tag v-if="boundMissing" size="small" type="warning" effect="plain">
                原员工已不存在
              </el-tag>
            </span>
          </template>
          <EmployeeBindSelect
            v-model="form.employeeId"
            :current="boundEmployee"
            placeholder="输入员工号 / 姓名搜索；留空表示不绑定"
          />
          <div class="field-tip">可换绑或解绑；解绑只解除关联，不删除账号，也不改账号与昵称</div>
        </el-form-item>

        <el-form-item label="创建日期">
          <!-- 建档信息：只读展示库里的值；老数据没有就「未记录」，不拿当前时间冒充 -->
          <el-input :model-value="user?.dateJoined || '未记录'" disabled />
          <div class="field-tip">建档时由系统自动写入，不可修改</div>
        </el-form-item>

        <el-form-item label="手机号">
          <el-input :model-value="user?.phone || '—'" disabled />
        </el-form-item>
        <el-form-item label="邮箱">
          <el-input :model-value="user?.email || '—'" disabled />
        </el-form-item>
      </el-form>
      <div class="field-tip">
        账号创建后不可修改；员工绑定可换绑或解绑；昵称可调整，其余资料仅作展示
      </div>
    </div>

    <!-- 权限设置 -->
    <!-- 权限 / 角色：空间够时同行，抽屉变窄时自动降为一列（见 .setting-grid 的 auto-fit） -->
    <div class="setting-grid">
      <!-- 权限设置 -->
      <div class="edit-section">
        <div class="section-title">
          权限设置
          <!-- 超管目标本身就是只读展示，不再重复挂「不能修改自己」的标签 -->
          <el-tag v-if="permissionLocked && !isSuperTarget" size="small" type="info" effect="plain">
            {{ permissionLockHint }}
          </el-tag>
        </div>

        <!-- 超级管理员的权限不在这两档里：只做展示，避免下拉出现空值 -->
        <el-input v-if="isSuperTarget" :model-value="user?.permissionLabel || '超级管理员'" disabled />
        <el-select
          v-else
          v-model="form.role"
          placeholder="请选择权限"
          :disabled="permissionLocked"
          style="width: 100%"
        >
          <el-option
            v-for="item in assignablePermissions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          >
            <div class="perm-option">
              <span>{{ item.label }}</span>
              <span v-if="PERMISSION_DESC[item.value]" class="perm-desc">{{ PERMISSION_DESC[item.value] }}</span>
            </div>
          </el-option>
        </el-select>
        <div class="field-tip">
          {{ isSuperTarget
            ? '超级管理员权限不在此调整'
            : '权限配置与企业信息管理相关：管理员可维护本企业的企业信息' }}
        </div>
      </div>

      <!-- 角色设置 -->
      <div class="edit-section">
        <div class="section-title">角色设置</div>
        <el-select
          v-model="form.roleId"
          placeholder="可不设置"
          clearable
          filterable
          style="width: 100%"
        >
          <el-option v-for="item in roleOptions" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <div class="field-tip">
          {{ roleOptions.length
            ? '角色配置划分用户在系统中的可见范围'
            : '还没有自定义角色，可先到「角色管理」新增' }}
        </div>
      </div>
    </div>

    <!-- 重置密码：固定在最下方 -->
    <div class="edit-section">
      <div class="section-title">重置密码</div>
      <div class="pwd-row">
        <span class="field-tip" style="margin-top: 0">
          点击后由系统生成 8 位随机密码并立即生效，弹窗会展示一次该密码
        </span>
        <el-button
          type="primary"
          plain
          :disabled="!canResetPassword"
          :loading="resetting"
          @click="resetPasswordNow"
        >
          重置密码
        </el-button>
      </div>
      <div v-if="!canResetPassword" class="field-tip">没有重置该用户密码的权限</div>
    </div>

    <template #footer>
      <div class="drawer-footer">
        <el-button @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
      </div>
    </template>
  </el-drawer>

  <!-- 重置结果：强制确认，只能点「确定」关闭（遮罩 / ESC / 右上角都关了） -->
  <PasswordResultDialog
    v-model="passwordVisible"
    :password="issuedPassword"
    :account="issuedAccount"
    title="密码已重置"
    description="新密码已生效，原密码立即失效。请把下面的密码转告用户。"
  />
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { isErrorNotified } from '@/api/http'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { InfoFilled } from '@element-plus/icons-vue'

import { fetchRoles } from '@/api/role'
import { resetUserPassword, updateUser, type UpdateUserPayload } from '@/api/user'
import EmployeeBindSelect from '@/components/user/EmployeeBindSelect.vue'
import PasswordResultDialog from '@/components/user/PasswordResultDialog.vue'
import { PERMISSION_DESC, workStatusOption } from '@/components/user/userMeta'
import { useUserStore } from '@/stores/user'
import type { Role, UserInfo } from '@/types'

const props = defineProps<{
  modelValue: boolean
  /** 要编辑的用户（由列表行传入） */
  user: UserInfo | null
  /** 权限下拉选项（来自列表接口的 permissions） */
  permissionOptions: { value: string; label: string }[]
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'saved'): void
}>()

const userStore = useUserStore()
const isSelf = computed(() => !!props.user && props.user.id === userStore.user?.id)

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value),
})

const initial = computed(() => (props.user?.nickname || props.user?.username || '?').slice(0, 1))
const permissionTagType = computed(() => {
  const role = props.user?.permission || props.user?.role
  return role === 'superuser' ? 'danger' : role === 'admin' ? 'warning' : 'info'
})

/** 目标是超级管理员：权限不在这两档里，界面只读展示 */
const isSuperTarget = computed(() => (props.user?.permission || props.user?.role) === 'superuser')

/** 权限下拉只保留「管理员 / 普通用户」两档（超管不通过界面授予） */
const assignablePermissions = computed(() => {
  const list = props.permissionOptions.filter((item) => item.value === 'admin' || item.value === 'user')
  return list.length
    ? list
    : [
        { value: 'admin', label: '管理员' },
        { value: 'user', label: '普通用户' },
      ]
})

/** 权限：管理员也能改，唯一硬限制是「不能改自己」（与后端规则一致，前端先置灰） */
const permissionLocked = computed(() => isSelf.value)
const permissionLockHint = '不能修改自己'
/** 重置密码：管理员与超管都能做；不可编辑的行（跨企业 / 超管目标）才禁用 */
const canResetPassword = computed(() => props.user?.editable !== false)

/** 当前绑定的员工对象（用于下拉回填与「当前绑定」标记） */
const boundEmployee = computed(() => props.user?.employee || null)
/** 绑定了员工、但员工记录已被删除（提示 + 允许重新选择） */
const boundMissing = computed(() => !!props.user?.employeeBound && !props.user?.employee)

const basicFormRef = ref<FormInstance>()

const form = reactive({
  nickname: '',
  role: 'user',
  roleId: '',
  /** 员工绑定：可换绑 / 解绑（null = 不绑定） */
  employeeId: null as number | null,
})

/** 头部摘要的状态标签：只反映**已保存**的状态（状态只在列表的禁用 / 启用里改） */
const statusTag = computed(() => workStatusOption(props.user?.workStatus, props.user?.isActive))

/**
 * 昵称校验：只在「改动过」时生效。
 * 历史昵称为空 / 超长的老数据不该因为保存别的字段被卡住；一旦真的改了，按新增的规则校验。
 */
const basicRules = computed<FormRules>(() => ({
  nickname: [
    {
      validator: (_rule, value: string, callback) => {
        if (value === (props.user?.nickname || '')) {
          callback()
          return
        }
        if (!value) {
          callback(new Error('请输入昵称'))
          return
        }
        if (value.length > 32) {
          callback(new Error('昵称最多 32 个字符'))
          return
        }
        callback()
      },
      trigger: 'blur',
    },
  ],
}))

const roleOptions = ref<Role[]>([])

async function loadRoles() {
  try {
    // quiet：打开抽屉加载下拉候选，不是人在查询角色，不写操作日志
    const res = await fetchRoles('role', { quiet: true })
    if (res.code === 200 && res.data) {
      roleOptions.value = (res.data.list || []).filter((item) => item.kind === 'role')
    }
  } catch {
    roleOptions.value = []
  }
}

/** 每次打开都按当前行回填，避免上一次编辑的残留值 */
watch(
  () => props.modelValue,
  (open) => {
    if (!open || !props.user) return
    form.nickname = props.user.nickname || ''
    form.role = props.user.permission || props.user.role || 'user'
    form.roleId = props.user.roleId || ''
    form.employeeId = props.user.employeeId || null
    loadRoles()
  },
)

function afterClosed() {
  saving.value = false
  resetting.value = false
  basicFormRef.value?.clearValidate()
}

const saving = ref(false)

async function submit() {
  if (!props.user) return
  const valid = await basicFormRef.value?.validate().catch(() => false)
  if (!valid) return

  // 只提交真正可改的字段：账号不可改（后端同样拒绝），员工绑定可换绑 / 解绑
  const payload: UpdateUserPayload = {
    roleId: form.roleId || '',
    nickname: form.nickname.trim(),
    employeeId: form.employeeId,
  }
  // 权限：仅超管、且不是自己时才提交（后端同样会拦，这里只是少一个报错路径）
  if (!permissionLocked.value) payload.permission = form.role

  saving.value = true
  try {
    const res = await updateUser(props.user.id, payload)
    if (res.code !== 200) {
      ElMessage.error(res.msg || '保存失败')
      return
    }
    ElMessage.success('用户已更新')
    visible.value = false
    emit('saved')
  } catch (error: any) {
    if (error?.message && !isErrorNotified(error)) ElMessage.error(error.message)
  } finally {
    saving.value = false
  }
}

/* ---------------------------------------------------------------- 重置密码 */
const resetting = ref(false)
const passwordVisible = ref(false)
const issuedPassword = ref('')
const issuedAccount = ref('')

/**
 * 重置密码：点一下就由服务端生成 8 位随机口令并生效，
 * 明文只在响应里出现一次，这里用强制确认的弹窗展示。
 */
async function resetPasswordNow() {
  if (!props.user) return
  resetting.value = true
  try {
    const res = await resetUserPassword(props.user.id)
    if (res.code !== 200 || !res.data?.password) {
      ElMessage.error(res.msg || '重置失败')
      return
    }
    issuedPassword.value = res.data.password
    issuedAccount.value = res.data.username || props.user.username
    passwordVisible.value = true
  } catch (error: any) {
    if (error?.message && !isErrorNotified(error)) ElMessage.error(error.message)
  } finally {
    resetting.value = false
  }
}
</script>

<style scoped>
.user-summary {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  margin-bottom: 8px;
  border: 1px solid var(--erp-border);
  border-radius: 8px;
  background: #f8fafc;
}

.avatar {
  flex: none;
  background: linear-gradient(135deg, #93c5fd, #2563eb);
  color: #fff;
  font-size: 14px;
}

.summary-main {
  min-width: 0;
  flex: 1;
}

.summary-name {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 14px;
  font-weight: 600;
  color: var(--erp-text);
}

.summary-account {
  font-size: 11px;
  font-weight: 400;
  color: #94a3b8;
}

.summary-sub {
  margin-top: 2px;
  font-size: 11px;
  color: #94a3b8;
}

.summary-tags {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: none;
}

.edit-section {
  padding: 12px 0 4px;
  border-bottom: 1px dashed var(--erp-border);
}

.edit-section:last-of-type {
  border-bottom: none;
}

/*
 * 权限 / 角色并排：auto-fit + minmax 让「空间够就同行、不够自动堆成一列」，
 * 不用媒体查询也适配窄屏/缩放；分隔线交给容器，避免两列各画一条对不齐。
 */
.setting-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 0 20px;
  border-bottom: 1px dashed var(--erp-border);
}

.setting-grid .edit-section {
  border-bottom: none;
  min-width: 0;
}

.section-title {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--erp-text);
}

.readonly-grid :deep(.el-form-item) {
  margin-bottom: 10px;
}

/* 抽屉里 EP 的 form-item content 是 flex 行，说明文字会被挤到控件右边，一律纵向 */
.drawer-form-grid :deep(.el-form-item__content) {
  flex-direction: column;
  align-items: stretch;
}

.readonly-grid :deep(.el-input.is-disabled .el-input__wrapper) {
  background: #f8fafc;
  box-shadow: 0 0 0 1px var(--erp-border) inset;
}

.readonly-grid :deep(.el-input.is-disabled .el-input__inner) {
  color: #64748b;
  -webkit-text-fill-color: #64748b;
}

.title-info {
  font-size: 13px;
  color: #94a3b8;
  cursor: help;
}

.title-info:hover {
  color: var(--erp-primary-dark);
}

.ent-tip {
  font-size: 12px;
  line-height: 1.6;
}

.ent-tip-sub {
  color: #cbd5e1;
  font-size: 11px;
}

.form-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.perm-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.perm-desc {
  font-size: 11px;
  color: #94a3b8;
}

.pwd-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

/* 未绑定员工：只读框里显示「该账号没有绑定员工」，用浅色避免看起来像占位符 */
.is-empty-binding :deep(.el-input__inner) {
  color: #94a3b8;
  -webkit-text-fill-color: #94a3b8;
}

.field-tip.warn {
  color: #d97706;
}

.field-tip {
  font-size: 11px;
  color: #94a3b8;
  line-height: 1.5;
  margin-top: 2px;
}
</style>
