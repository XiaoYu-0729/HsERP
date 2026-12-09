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
        <h3 class="drawer-title">新增用户</h3>
        <p class="drawer-sub">
          账号会自动归属到你当前所在的企业（{{ currentEnterprise || '未绑定企业' }}），创建后不可修改；
          如需在其他企业下建号，请先切换到目标企业
        </p>
      </div>
    </template>

    <!--
      关闭浏览器自动填充：Chrome 会把保存的账号/密码灌进「账号」「邮箱」等字段。
      做法：form autocomplete=off + 两个不可见的诱饵输入框（把 Chrome 的自动填充吃掉）
      + 每个业务字段给非标准 name。
      注：本抽屉已不再提供密码输入（后端随机生成），诱饵仅用于挡住账号类自动填充。
    -->
    <div class="autofill-guard" aria-hidden="true">
      <input type="text" tabindex="-1" autocomplete="username" readonly />
      <input type="password" tabindex="-1" autocomplete="current-password" readonly />
    </div>

    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-position="top"
      class="drawer-form-grid"
      autocomplete="off"
    >
      <el-form-item prop="username">
        <template #label>
          <span class="form-label">
            账号
            <el-tag v-if="boundEmployee" size="small" type="success" effect="plain">
              来自员工
            </el-tag>
          </span>
        </template>
        <el-input
          v-model="form.username"
          name="erp-login-account"
          autocomplete="off"
          data-form-type="other"
          :maxlength="USERNAME_MAX"
          :placeholder="boundEmployee ? '已按所选员工号填充，可修改' : USERNAME_RULE_TEXT"
          clearable
        />
        <!-- 规则写死在输入框下方：placeholder 会被输入内容盖掉，规则需要一直可见 -->
        <div v-if="boundEmployee" class="field-tip">
          绑定员工只是把员工号填进来作默认值，账号与员工号相互独立，可以改成别的账号；
          留空则使用员工号。
        </div>
        <div v-else class="field-tip">4-20 位，可用字母、数字、下划线、点、连字符；不要求包含字母，纯数字（如工号）也可以</div>
      </el-form-item>

      <el-form-item prop="nickname">
        <template #label>
          <span class="form-label">
            昵称
            <el-tag v-if="boundEmployee" size="small" type="info" effect="plain">
              已按员工姓名填充
            </el-tag>
          </span>
        </template>
        <el-input
          v-model="form.nickname"
          name="erp-user-nickname"
          autocomplete="off"
          data-form-type="other"
          :placeholder="boundEmployee ? '已按员工姓名填充，可继续修改' : '显示名称'"
          clearable
        />
      </el-form-item>

      <!--
        第二行：员工绑定 ｜ 创建日期
        两格宽度相同（各占一列），标签同在上方、输入框同一条基线，间距统一由 .drawer-form-grid 控制。
      -->
      <el-form-item label="员工绑定" prop="employeeId">
        <EmployeeBindSelect v-model="form.employeeId" :current="boundEmployee" @change="onBindChange" />
      </el-form-item>

      <el-form-item label="创建日期">
        <!-- 建档信息：打开抽屉即填当前系统时间，锁死不可改；不参与提交（后端 date_joined 自动写） -->
        <el-input :model-value="createdAt" disabled />
        <div class="field-tip">自动取当前系统时间，建档后不可修改</div>
      </el-form-item>

      <el-form-item label="权限" prop="role">
        <el-select v-model="form.role" placeholder="请选择权限" style="width: 100%">
          <el-option
            v-for="item in permissionOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          >
            <div class="role-option">
              <span>{{ item.label }}</span>
              <span v-if="PERMISSION_DESC[item.value]" class="role-desc">{{ PERMISSION_DESC[item.value] }}</span>
            </div>
          </el-option>
        </el-select>
        <div class="field-tip">普通用户不具备「系统管理」下所有菜单的使用权限</div>
      </el-form-item>

      <!-- 角色：角色管理里自定义的岗位，可为空，不影响菜单权限 -->
      <el-form-item label="角色">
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
          {{ roleOptions.length ? '角色用于标识岗位，不参与鉴权；可留空' : '还没有自定义角色，可先到「角色管理」新增' }}
        </div>
      </el-form-item>

      <el-form-item label="手机号（选填）" prop="phone">
        <el-input
          v-model="form.phone"
          name="erp-user-phone"
          autocomplete="off"
          data-form-type="other"
          placeholder="用于接收通知"
          clearable
        />
      </el-form-item>

      <el-form-item label="邮箱（选填）" prop="email">
        <el-input
          v-model="form.email"
          name="erp-user-mail"
          autocomplete="off"
          data-form-type="other"
          data-lpignore="true"
          placeholder="name@example.com"
          clearable
        />
      </el-form-item>

      <!--
        系统行为提示（两行同一块）：
        * 企业归属由后端取「操作人当前所在企业」，界面不提供选择；
        * 密码由后端随机生成，创建成功后弹窗展示一次。
        两行字体 / 颜色 / 行距一致，块级换行，不跟任何输入框挤在一行。
      -->
      <div class="form-tips span-2" data-role="enterprise-note">
        <div class="form-tip-line">
          所属企业：{{ currentEnterprise || '未绑定企业' }}（自动归属当前企业，创建后不可修改）
        </div>
        <div class="form-tip-line">
          密码由系统随机生成 8 位，创建成功后弹窗展示一次，请及时转告用户
        </div>
      </div>
    </el-form>

    <template #footer>
      <div class="drawer-footer">
        <el-button @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="loading" @click="submit">保存</el-button>
      </div>
    </template>
  </el-drawer>

  <!-- 初始密码：关不掉，只能点「确定」；点完才关闭抽屉并刷新列表 -->
  <PasswordResultDialog
    v-model="passwordVisible"
    :password="issuedPassword"
    :account="issuedAccount"
    title="用户创建成功"
    description="账号已创建，请把下面的初始密码转告用户（首次登录后建议自行修改）。"
    @confirm="afterPasswordConfirmed"
  />
</template>

<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { isErrorNotified } from '@/api/http'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'

import { fetchRoles } from '@/api/role'
import { createUser } from '@/api/user'
import EmployeeBindSelect from '@/components/user/EmployeeBindSelect.vue'
import PasswordResultDialog from '@/components/user/PasswordResultDialog.vue'
import { PERMISSION_DESC } from '@/components/user/userMeta'
import { nowText } from '@/utils/datetime'
import { USERNAME_MAX, USERNAME_RULE_TEXT, validateUsername } from '@/utils/username'
import { useUserStore } from '@/stores/user'
import type { EmployeeBinding, Role } from '@/types'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'created'): void
}>()

const userStore = useUserStore()
const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value),
})

/** 当前所在企业：只用于文案提示，真正的归属由后端按 actor.enterprise_id 决定 */
const currentEnterprise = computed(() => userStore.user?.enterpriseId || '')

/** 权限选项（原「角色」，改名后语义是「权限」）；备注只保留「管理员」一条 */
const permissionOptions = [
  { value: 'admin', label: '管理员' },
  { value: 'user', label: '普通用户' },
]

/** 角色选项：取自「角色管理」里自定义的角色（kind=role），可为空 */
const roleOptions = ref<Role[]>([])

const formRef = ref<FormInstance>()
const loading = ref(false)

const blank = () => ({
  /** 员工绑定：null = 不绑定；绑定后账号 / 昵称以员工档案为准 */
  employeeId: null as number | null,
  username: '',
  nickname: '',
  role: 'user',
  roleId: '',
  phone: '',
  email: '',
})

const form = reactive(blank())

/** 创建日期：只读展示，打开抽屉时刷新为当前系统时间（真实值由后端 date_joined 写入） */
const createdAt = ref(nowText())

/** 当前绑定的员工（null = 未绑定）：账号锁定、昵称初始值都看它 */
const boundEmployee = ref<EmployeeBinding | null>(null)

/**
 * 选中 / 解绑员工后的联动：
 * * 绑定：账号 = 员工号并**锁死**（创建后也不可改）；昵称以员工姓名为**初始值**，仍可继续编辑；
 * * 解绑：保留已带入的值，账号恢复可手工填写（未绑定时才能自己定账号）。
 */
function onBindChange(employee: EmployeeBinding | null) {
  // 账号与员工号是两件事：选中员工只做「默认填充」。
  // 只用员工号覆盖「空值」或「上一个员工号」，管理员已经改过的账号不覆盖。
  const previousNo = boundEmployee.value?.number || ''
  const previousName = boundEmployee.value?.name || ''
  boundEmployee.value = employee
  if (!employee) {
    nextTick(() => formRef.value?.clearValidate(['username']))
    return
  }
  if (!form.username || form.username === previousNo) form.username = employee.number
  // 昵称列宽 32：员工姓名超长时截断，避免保存时被后端拦下
  if (!form.nickname || form.nickname === previousName || form.nickname === previousNo) {
    form.nickname = (employee.name || employee.number).slice(0, 32)
  }
  nextTick(() => {
    // 账号是员工号（可能是纯数字），先清掉手工输入留下的红字
    formRef.value?.validateField(['username']).catch(() => {})
  })
}

/** 管理员不校验企业字段（值来自当前账号）；超级管理员必须选择 */
const rules = computed<FormRules>(() => ({
  username: [
    { required: true, message: '请输入账号', trigger: 'blur' },
    {
      // 绑定员工时账号固定为员工号，员工号可能是纯数字 / 带横线，不再套手工建号的格式规则
      validator: (_rule, value: string, callback) => {
        if (boundEmployee.value) {
          callback()
          return
        }
        const message = validateUsername(value || '')
        message ? callback(new Error(message)) : callback()
      },
      trigger: 'blur',
    },
  ],
  nickname: [
    { required: true, message: '请输入昵称', trigger: 'blur' },
    { max: 32, message: '昵称最多 32 个字符', trigger: 'blur' },
  ],
  role: [{ required: true, message: '请选择权限', trigger: 'change' }],
  phone: [{ pattern: /^$|^\+?\d{6,20}$/, message: '手机号格式不正确', trigger: 'blur' }],
  email: [{ type: 'email', message: '邮箱格式不正确', trigger: 'blur' }],
}))

/** 角色下拉：只取自定义角色（kind=role），拿不到就留空，不影响建号。
 *  quiet：这是给表单准备的候选值，不是人在「查询角色」，不写操作日志（见 api/role.ts）。 */
async function loadRoles() {
  try {
    const res = await fetchRoles('role', { quiet: true })
    if (res.code === 200 && res.data) {
      roleOptions.value = (res.data.list || []).filter((item) => item.kind === 'role')
    }
  } catch {
    roleOptions.value = []
  }
}

/** 每次打开都从空白开始，避免上一次取消后残留输入 */
watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    Object.assign(form, blank())
    boundEmployee.value = null
    createdAt.value = nowText()
    formRef.value?.clearValidate()
    loadRoles()
  },
)

function afterClosed() {
  Object.assign(form, blank())
  boundEmployee.value = null
  loading.value = false
  formRef.value?.clearValidate()
}

async function submit() {
  // 校验是异步的：这里先挡住重复点击，避免两次请求各弹一次错误
  if (loading.value) return
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  loading.value = true
  try {
    const res = await createUser({
      ...form,
      roleId: form.roleId || undefined,
      employeeId: form.employeeId || undefined,
    })
    if (res.code !== 200) {
      ElMessage.error(res.msg || '创建失败')
      return
    }
    ElMessage.success(`用户「${res.data?.username || form.username}」已创建`)
    issuedAccount.value = res.data?.username || form.username
    issuedPassword.value = res.data?.initialPassword || ''
    if (issuedPassword.value) {
      // 先弹「初始密码」墙：只有点确定才关抽屉、刷新列表，避免手快漏看密码
      passwordVisible.value = true
    } else {
      visible.value = false
      emit('created')
    }
  } catch (error: any) {
    if (error?.message && !isErrorNotified(error)) ElMessage.error(error.message)
  } finally {
    loading.value = false
  }
}

/* ------------------------------------------------------------ 初始密码弹窗 */
const passwordVisible = ref(false)
const issuedPassword = ref('')
const issuedAccount = ref('')

/** 弹窗点「确定」后：关抽屉并让列表刷新（新账号立刻出现） */
function afterPasswordConfirmed() {
  visible.value = false
  emit('created')
}
</script>

<style scoped>
/*
 * 防浏览器自动填充的诱饵输入框：必须真实存在且可被识别，
 * 但要完全不可见、不可聚焦、不占布局。
 */
.autofill-guard {
  position: absolute;
  left: -9999px;
  top: 0;
  width: 1px;
  height: 1px;
  overflow: hidden;
  opacity: 0;
  pointer-events: none;
}

/*
 * 系统行为提示：所属企业 + 密码说明合并为一块，块内两行。
 * 两行共用同一套字号 / 颜色 / 行高，行间只加 2px，视觉上是一组说明而不是两条独立提示。
 */
.form-tips {
  margin: 0 0 14px;
  padding: 9px 11px;
  border: 1px dashed var(--erp-border);
  border-radius: 6px;
  background: #f8fafc;
}

.form-tip-line {
  font-size: 11px;
  color: #94a3b8;
  line-height: 1.6;
}

.form-tip-line + .form-tip-line {
  margin-top: 2px;
}

.form-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.role-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.role-desc {
  font-size: 11px;
  color: #94a3b8;
}

.field-tip.warn {
  color: #d97706;
}
</style>
