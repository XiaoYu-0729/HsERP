<template>
  <div class="page">
    <!--
      整页只有「一块」面板：页头（标题 + 查询条件）与列表之间不再拆成两张卡片，
      中间那条灰色间隔（两个卡片的外边距 + 底色缝隙）随之消失，视觉上连成一体。
    -->
    <div class="panel">
      <div class="panel-head">
        <div class="head-main">
          <h2 class="page-title">用户管理</h2>
          <p class="page-subtitle">
            仅显示当前企业（{{ userStore.user?.enterpriseId || '未绑定企业' }}）的用户；权限、角色、状态与密码在每行「编辑」抽屉里维护
          </p>
        </div>
        <div class="toolbar-right">
          <!-- 查询条件只保留账号 / 昵称 / 手机：列表已按企业隔离，再按企业 ID 搜索没有意义 -->
          <el-input
            v-model="query.keyword"
            placeholder="搜索账号 / 昵称 / 手机"
            :prefix-icon="Search"
            clearable
            style="width: 240px"
            @keyup.enter="search"
            @clear="search"
          />
          <el-select v-model="query.role" placeholder="全部权限" clearable style="width: 130px" @change="search">
            <el-option
              v-for="item in permissions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
          <el-button type="primary" :icon="Search" @click="search">查询</el-button>
          <el-tooltip :content="denyTip('add', actions)" :disabled="actions.add" placement="top">
            <span class="btn-wrap">
              <el-button
                v-if="canCreate"
                type="primary"
                plain
                :icon="Plus"
                :disabled="!actions.add"
                @click="goCreate"
              >
                新增用户
              </el-button>
            </span>
          </el-tooltip>
        </div>
      </div>

      <div class="panel-body">
        <el-table :data="list" v-loading="loading" row-key="id">
          <el-table-column label="用户" min-width="180">
            <template #default="{ row }">
              <div class="user-cell">
                <el-avatar :size="30" class="avatar">{{ (row.nickname || row.username).slice(0, 1) }}</el-avatar>
                <div>
                  <div class="name">{{ row.nickname || row.username }}</div>
                  <div class="mono sub">@{{ row.username }}</div>
                </div>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="企业 ID" width="120">
            <template #default="{ row }">
              <span class="mono">{{ row.enterpriseId || '—' }}</span>
            </template>
          </el-table-column>

          <el-table-column label="联系方式" min-width="150">
            <template #default="{ row }">
              <div class="mono sub">{{ row.phone || '—' }}</div>
              <div class="mono sub">{{ row.email || '—' }}</div>
            </template>
          </el-table-column>

          <!-- 权限（原「角色」）：超级管理员/管理员/普通用户，决定能否进系统管理 -->
          <el-table-column label="权限" width="120">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="row.role === 'superuser' ? 'danger' : row.role === 'admin' ? 'warning' : 'info'"
                effect="light"
              >
                {{ row.permissionLabel || row.roleLabel }}
              </el-tag>
            </template>
          </el-table-column>

          <!-- 角色：角色管理里自定义的岗位，可为空，不参与鉴权 -->
          <el-table-column label="角色" width="120" show-overflow-tooltip>
            <template #default="{ row }">
              <el-tag v-if="row.roleName" type="success" effect="plain">{{ row.roleName }}</el-tag>
              <span v-else class="text-muted">—</span>
            </template>
          </el-table-column>

          <!-- 状态：正常 / 禁用（禁用即停用：不能登录，已登录会话立即失效） -->
          <el-table-column label="状态" width="96">
            <template #default="{ row }">
              <!-- 状态列统一描边样式；「离职」用红色边框强调（只影响列表，抽屉里的单选保持默认样式） -->
              <el-tag
                size="small"
                effect="plain"
                class="status-tag"
                :class="`is-${statusOption(row).value}`"
                :type="statusOption(row).type"
              >
                {{ statusOption(row).label }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column label="最后登录" width="150">
            <template #default="{ row }">
              <span class="sub">{{ row.lastLogin || '从未登录' }}</span>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="196" fixed="right">
            <template #default="{ row }">
              <!-- 外层 flex 是为了让按钮相对行高严格居中（inline 排版会差 ~1.2px） -->
              <div class="op-cell">
                <el-tooltip :content="rowTip(row, 'edit')" :disabled="row.editable !== false && actions.edit" placement="top">
                  <span class="btn-wrap">
                    <el-button link type="primary" :disabled="row.editable === false || !actions.edit" @click="openEdit(row)">
                      编辑
                    </el-button>
                  </span>
                </el-tooltip>

                <!-- 禁用 / 启用：改的是 work_status + is_active，禁用后不能登录、已有会话立刻失效 -->
                <el-tooltip
                  :content="rowTip(row, row.isActive === false ? 'enable' : 'disable')"
                  :disabled="!isRowActionLocked(row) && actions.edit"
                  placement="top"
                >
                  <span class="btn-wrap">
                    <el-button
                      link
                      :type="row.isActive === false ? 'success' : 'warning'"
                      :disabled="isRowActionLocked(row) || !actions.edit"
                      @click="toggleStatus(row)"
                    >
                      {{ row.isActive === false ? '启用' : '禁用' }}
                    </el-button>
                  </span>
                </el-tooltip>

                <!-- 硬删除：记录从 T_ACCOUNT_USER 里彻底删掉，不可恢复 -->
                <el-tooltip :content="rowTip(row, 'delete')" :disabled="!isRowActionLocked(row) && actions.delete" placement="top">
                  <span class="btn-wrap">
                    <el-button link type="danger" :disabled="isRowActionLocked(row) || !actions.delete" @click="removeUser(row)">
                      删除
                    </el-button>
                  </span>
                </el-tooltip>
              </div>
            </template>
          </el-table-column>
        </el-table>

        <div class="pager">
          <el-pagination
            v-model:current-page="query.page"
            v-model:page-size="query.pageSize"
            :total="total"
            :page-sizes="[10, 20, 50]"
            layout="total, sizes, prev, pager, next"
            background
            @current-change="load"
            @size-change="search"
          />
        </div>
      </div>
    </div>

    <!-- 新建用户：抽屉表单（与企业抽屉保持一致的交互与布局） -->
    <UserCreateDrawer v-model="createVisible" @created="onUserCreated" />

    <!-- 编辑用户：权限 / 角色 / 重置密码 / 状态，昵称手机等只读 -->
    <UserEditDrawer
      v-model="editVisible"
      :user="editingUser"
      :permission-options="permissions"
      @saved="onUserSaved"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Search } from '@element-plus/icons-vue'

import { deleteUser, fetchUsers, updateUserStatus } from '@/api/user'
import UserCreateDrawer from '@/components/user/UserCreateDrawer.vue'
import UserEditDrawer from '@/components/user/UserEditDrawer.vue'
import { workStatusOption } from '@/components/user/userMeta'
import { useUserStore } from '@/stores/user'
import type { UserInfo } from '@/types'
import { denyTip, resolveActions } from '@/utils/permissions'

const userStore = useUserStore()
/** 管理员及以上都能新增用户；编辑入口按后端返回的 editable 决定是否可用 */
const canCreate = computed(() => userStore.permissions.canManageUser)
/** 增 / 删 / 改：管理员恒真，普通用户看操作权限位（见 utils/permissions.ts） */
const actions = computed(() => resolveActions(userStore.user))

const loading = ref(false)
const list = ref<UserInfo[]>([])
const total = ref(0)
/** 权限选项（超级管理员/管理员/普通用户），来源是后端 ROLE_CHOICES */
const permissions = ref<{ value: string; label: string }[]>([
  { value: 'superuser', label: '超级管理员' },
  { value: 'admin', label: '管理员' },
  { value: 'user', label: '普通用户' },
])

const query = reactive({ keyword: '', role: '', page: 1, pageSize: 10 })

async function load() {
  loading.value = true
  try {
    const res = await fetchUsers({ ...query, role: query.role || undefined })
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '加载失败')
      return
    }
    list.value = res.data.list
    total.value = res.data.total
    const perms = res.data.permissions || res.data.roles
    if (perms?.length) permissions.value = perms
  } catch {
    // 拦截器已提示
  } finally {
    loading.value = false
  }
}

function search() {
  query.page = 1
  load()
}

onMounted(load)

/**
 * 页面被 keep-alive 缓存：从「新增用户」返回时不会重新 mount，
 * 这里在再次激活时刷新一次，保证新建的账号立刻出现在列表里。
 */
let firstActivated = true
onActivated(() => {
  if (firstActivated) {
    firstActivated = false
    return
  }
  load()
})

const createVisible = ref(false)

function goCreate() {
  createVisible.value = true
}

/** 弹窗创建成功后刷新列表（当前页保持在用户管理） */
function onUserCreated() {
  query.page = 1
  load()
}

/* ---------------------------------------------------------------- 编辑抽屉 */
const editVisible = ref(false)
const editingUser = ref<UserInfo | null>(null)

/** 状态标签的取值/文案/颜色：回退逻辑集中在 userMeta 里，模板只调一次 */
function statusOption(row: UserInfo) {
  return workStatusOption(row.workStatus, row.isActive)
}

/** 当前登录人自己的行：不能禁用、不能删除（避免把自己锁在系统外） */
function isSelf(row: UserInfo): boolean {
  return row.id === userStore.user?.id
}

/**
 * 「禁用 / 删除」的额外保护：跨企业 / 超管目标 / **自己** 都不许动。
 * 编辑不受这条限制——自己仍然可以打开抽屉看自己的信息、重置密码。
 */
function isRowActionLocked(row: UserInfo): boolean {
  return row.editable === false || isSelf(row)
}

/** 按钮 tooltip：区分「受保护」和「没权限」两种原因，别一律说没权限 */
function rowTip(row: UserInfo, action: 'edit' | 'enable' | 'disable' | 'delete'): string {
  if (action !== 'edit' && isSelf(row)) return '不能操作自己的账号'
  if (row.editable === false) return '该账号不在可编辑范围（跨企业或超级管理员）'
  if (action === 'delete') return denyTip('delete', actions)
  return denyTip('edit', actions)
}

function openEdit(row: UserInfo) {
  editingUser.value = { ...row }
  editVisible.value = true
}

/* ------------------------------------------------------------ 禁用 / 启用 */
async function toggleStatus(row: UserInfo) {
  const disabling = row.isActive !== false
  const who = row.nickname || row.username
  try {
    await ElMessageBox.confirm(
      disabling
        ? `禁用「${who}」后，该账号将无法登录，已登录的会话也会立即失效。`
        : `启用后「${who}」可以重新登录系统。`,
      disabling ? '禁用账号' : '启用账号',
      {
        type: 'warning',
        confirmButtonText: disabling ? '禁用' : '启用',
        cancelButtonText: '取消',
      },
    )
  } catch {
    return
  }
  const res = await updateUserStatus(row.id, !disabling)
  if (res.code !== 200) {
    ElMessage.error(res.msg || (disabling ? '禁用失败' : '启用失败'))
    return
  }
  ElMessage.success(disabling ? '账号已禁用' : '账号已启用')
  await load()
}

/* ------------------------------------------------------------ 删除（硬删除） */
async function removeUser(row: UserInfo) {
  const who = row.nickname || row.username
  try {
    await ElMessageBox.confirm(
      `删除后「${who}」的账号记录会被彻底移除，无法恢复（该账号创建过的部门 / 员工档案仍会保留创建记录，但账号不能再登录）。`,
      '删除用户',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger',
      },
    )
  } catch {
    return
  }
  const res = await deleteUser(row.id)
  if (res.code !== 200) {
    ElMessage.error(res.msg || '删除失败')
    return
  }
  ElMessage.success(`用户「${who}」已删除`)
  // 删掉当页最后一条时回退一页，避免停在空白页
  if (list.value.length === 1 && query.page > 1) query.page -= 1
  await load()
}

function onUserSaved() {
  load()
}
</script>

<style scoped>
.btn-wrap {
  display: inline-flex;
}

/* ---------------- 一整块面板：查询区与列表之间不再有卡片缝隙 ---------------- */
.panel {
  background: var(--erp-card-bg);
  border: 1px solid var(--erp-border);
  border-radius: var(--erp-radius);
  box-shadow: var(--erp-shadow);
  overflow: hidden;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 14px 16px 8px;
}

.head-main {
  min-width: 0;
}

.panel-body {
  padding: 4px 16px 16px;
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 10px;
}

.avatar {
  background: linear-gradient(135deg, #93c5fd, #2563eb);
  color: #fff;
  font-size: 12px;
}

.name {
  font-weight: 500;
  display: flex;
  align-items: center;
  gap: 6px;
}

.sub {
  font-size: 11px;
  color: #94a3b8;
}

.pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 14px;
}

.op-cell {
  display: flex;
  align-items: center;
  height: 100%;
}


.tiny {
  font-size: 11px;
}
</style>
