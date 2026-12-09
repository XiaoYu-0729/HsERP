<template>
  <div class="page">
    <div class="card">
      <!-- 工具栏：刷新 + 添加企业（按角色控制可见/可用）
           管理员（非超管）视角整条不渲染：该角色只能维护自己所属的企业，
           既没有列表可搜、也没有新建入口，页头只剩一行说明文字 -->
      <div v-if="showToolbar" class="toolbar">
        <div class="toolbar-left">
          <div>
            <h2 class="page-title">企业信息管理</h2>
            <p class="page-subtitle">
              {{ isSuperView
                ? '维护全部企业档案；可切换当前账号所属的企业'
                : '展示当前账号所属的企业信息' }}
            </p>
          </div>
        </div>
        <div class="toolbar-right">
          <template v-if="isSuperView">
            <el-input
              v-model="keyword"
              placeholder="搜索编号 / 名称 / 英文名"
              :prefix-icon="Search"
              clearable
              style="width: 220px"
              @keyup.enter="search"
              @clear="search"
            />
            <el-button type="primary" plain :icon="Search" :loading="loading" @click="search">
              搜索
            </el-button>
          </template>
          <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>

          <!-- 添加企业：超管可用；管理员可见但禁用；普通用户不显示 -->
          <template v-if="canEdit">
            <el-tooltip v-if="!canCreate" content="仅超级管理员可新建企业" placement="top">
              <span>
                <el-button type="primary" :icon="Plus" disabled>添加企业</el-button>
              </span>
            </el-tooltip>
            <el-button v-else type="primary" :icon="Plus" @click="openCreate">添加企业</el-button>
          </template>
        </div>
      </div>

      <!-- ===================== 超级管理员：企业列表 ===================== -->
      <el-table
        v-if="isSuperView"
        v-loading="loading"
        :data="enterprises"
        row-key="id"
        empty-text="还没有企业，点击右上角「添加企业」创建"
        class="company-table"
      >
        <el-table-column label="编号" width="150">
          <template #default="{ row }">
            <span class="mono">{{ row.code }}</span>
            <el-tag v-if="row.id === currentId" size="small" type="success" effect="plain" class="ml6">
              当前企业
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column label="名称" min-width="200">
          <template #default="{ row }">
            <div class="name-cell">
              <span class="name">{{ row.name }}</span>
              <span v-if="row.englishName" class="en">{{ row.englishName }}</span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="联系方式" width="170">
          <template #default="{ row }">
            <div class="sub mono">{{ row.phone || '—' }}</div>
            <div class="sub mono">{{ row.email || '—' }}</div>
          </template>
        </el-table-column>

        <el-table-column label="地址" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="sub">{{ row.address || '—' }}</span>
          </template>
        </el-table-column>

        <el-table-column label="主机构" width="70" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.isMain" size="small" type="warning" effect="plain">主</el-tag>
            <span v-else class="text-muted">—</span>
          </template>
        </el-table-column>

        <el-table-column label="创建时间" width="150">
          <template #default="{ row }">
            <span class="sub">{{ row.createdAt }}</span>
          </template>
        </el-table-column>

        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button link size="small" type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button
              link
              size="small"
              type="primary"
              :loading="switching"
              :disabled="row.id === currentId || switching"
              @click="bindTo(row)"
            >
              切换
            </el-button>
            <el-button
              link
              size="small"
              type="danger"
              :disabled="row.id === currentId"
              @click="remove(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <!-- ================ 管理员 / 普通用户：当前企业详情 ================ -->
      <template v-else>
        <div v-if="currentEnterprise" class="detail">
          <div class="detail-head">
            <div>
              <h3 class="detail-name">{{ currentEnterprise.name }}</h3>
              <p class="detail-code mono">{{ currentEnterprise.code }}</p>
            </div>
            <div class="detail-actions">
              <el-tag v-if="currentEnterprise.isMain" type="warning" effect="plain" size="small">主机构</el-tag>
              <el-button v-if="canEdit" type="primary" :icon="Edit" @click="openEdit(currentEnterprise)">
                编辑企业信息
              </el-button>
            </div>
          </div>

          <el-descriptions :column="3" border size="small">
            <el-descriptions-item label="编号">
              <span class="mono">{{ currentEnterprise.code }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="英文名">{{ currentEnterprise.englishName || '—' }}</el-descriptions-item>
            <el-descriptions-item label="创建时间">{{ currentEnterprise.createdAt }}</el-descriptions-item>

            <el-descriptions-item label="电话">{{ currentEnterprise.phone || '—' }}</el-descriptions-item>
            <el-descriptions-item label="传真">{{ currentEnterprise.fax || '—' }}</el-descriptions-item>
            <el-descriptions-item label="邮编">{{ currentEnterprise.postcode || '—' }}</el-descriptions-item>

            <el-descriptions-item label="邮箱">{{ currentEnterprise.email || '—' }}</el-descriptions-item>
            <el-descriptions-item label="网址">{{ currentEnterprise.website || '—' }}</el-descriptions-item>
            <el-descriptions-item label="法人">{{ currentEnterprise.legalPerson || '—' }}</el-descriptions-item>

            <el-descriptions-item label="地址" :span="3">{{ currentEnterprise.address || '—' }}</el-descriptions-item>
            <el-descriptions-item label="备注" :span="3">{{ currentEnterprise.remark || '—' }}</el-descriptions-item>
            <el-descriptions-item label="LOG图片地址" :span="3">
              <span class="mono">{{ currentEnterprise.logoUrl || '—' }}</span>
            </el-descriptions-item>
          </el-descriptions>

          <el-alert
            v-if="canEdit"
            class="hint"
            type="info"
            :closable="false"
            show-icon
            title="你只能修改当前账号所属的企业；如需切换到其他企业，请联系超级管理员。"
          />
        </div>

        <el-empty v-else description="当前账号还没有所属企业，请联系超级管理员" />
      </template>
    </div>

    <EnterpriseFormDrawer v-model="formVisible" :enterprise="editing" @saved="afterSaved" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRouter } from 'vue-router'
import { Edit, Plus, Refresh, Search } from '@element-plus/icons-vue'

import { bindEnterprise, deleteEnterprise, fetchEnterprises } from '@/api/enterprise'
import { DEFAULT_FILE_SCOPE } from '@/api/files'
import EnterpriseFormDrawer from '@/components/enterprise/EnterpriseFormDrawer.vue'
import { useMenuStore } from '@/stores/menu'
import { useTabsStore } from '@/stores/tabs'
import { useUserStore } from '@/stores/user'
import type { Enterprise } from '@/types'

const userStore = useUserStore()
const menuStore = useMenuStore()
const tabsStore = useTabsStore()
const router = useRouter()

const loading = ref(false)
const keyword = ref('')
/** 正在切换企业：期间禁用「切换」，避免并发切换导致状态错乱 */
const switching = ref(false)

const enterprises = ref<Enterprise[]>([])
const currentId = ref('')
/** 超级管理员：可新建 / 删除 / 切换企业，页面为企业列表 */
const canCreate = ref(false)
/** 管理员及以上：可编辑企业资料 */
const canEdit = ref(false)

const formVisible = ref(false)
const editing = ref<Enterprise | null>(null)

/** 超管看列表，其余角色看自己所属的那家 */
const isSuperView = computed(() => canCreate.value)

/**
 * 页头工具栏（标题 + 副标题 + 搜索/刷新/添加企业）是否渲染。
 *
 * 只对「管理员」角色隐藏：他只能维护自己所属的企业，列表/搜索/新建都用不上。
 * 超级管理员保留（要列表与新建），普通用户走不到本页（路由 403），不受影响。
 */
const showToolbar = computed(() => userStore.role !== 'admin')

const currentEnterprise = computed(
  () => enterprises.value.find((item) => item.id === currentId.value) || null,
)

/**
 * 拉取企业列表。
 *
 * `quiet`：程序内部补拉（例如切换企业后刷新本页缓存），不带审计记录 ——
 * 否则这条发生在「已切到新企业」之后的 GET 会被记成新企业的「企业信息查看」。
 */
async function load(options: { quiet?: boolean } = {}) {
  loading.value = true
  try {
    const res = await fetchEnterprises(
      isSuperView.value ? keyword.value : '',
      { quiet: options.quiet },
    )
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '企业信息加载失败')
      return
    }
    enterprises.value = res.data.list
    currentId.value = res.data.currentId
    canCreate.value = res.data.canCreate
    canEdit.value = res.data.canEdit
  } catch {
    // 拦截器已提示
  } finally {
    loading.value = false
  }
}

/** 搜索与刷新走同一个加载逻辑：刷新时保留当前关键字，符合工具栏直觉 */
function search() {
  load()
}

function openCreate() {
  editing.value = null
  formVisible.value = true
}

function openEdit(row: Enterprise) {
  editing.value = row
  formVisible.value = true
}

async function afterSaved() {
  await load()
  // 企业档案改完后同步本地用户信息：编号决定数据边界，名称用于侧边栏顶部展示。
  // 两者都可能被这次编辑改掉（改名 / 改编号），这里直接按最新详情回填，不用再请求一次。
  if (currentEnterprise.value && userStore.user) {
    userStore.setUser({
      ...userStore.user,
      enterpriseId: currentEnterprise.value.code,
      enterpriseName: currentEnterprise.value.name,
    })
  }
}

async function bindTo(row: Enterprise) {
  // 连续快速点击时只认第一次：避免两次切换并发，DB 与内存状态出现两套结果
  if (switching.value) return
  try {
    await ElMessageBox.confirm(
      `确定切换到「${row.name}」吗？切换后你将以该企业身份使用系统。`,
      '切换到企业',
      { type: 'warning', confirmButtonText: '切换', cancelButtonText: '取消' },
    )
  } catch {
    return
  }

  switching.value = true
  try {
    const res = await bindEnterprise(row.id)
    if (res.code !== 200 || !res.data) {
      ElMessage.error(res.msg || '切换失败')
      return
    }
    userStore.setUser(res.data.user)

    /*
     * 企业变了 => 侧边栏 / 顶栏都要按新企业重算。
     *
     * 顺序很关键：先 invalidate（把所有 keep-alive 页面的菜单数据标记为过期），再 load。
     * 这样即便这次重拉因为网络问题失败，菜单管理页重新进入时版本号已经对不上，
     * 会自己再拉一次 —— 而不是一直显示上一家企业的列表。
     */
    menuStore.invalidate()
    try {
      await menuStore.load(true)
    } catch (error: any) {
      ElMessage.warning(error?.message || '菜单数据同步失败，稍后进入页面会自动重试')
    }

    /*
     * 别家企业的标签页一并关掉（keep-alive 缓存由各页面的版本号自检兜底）。
     *
     * 例外：**个人文件**。它绑定的是用户而不是企业（后端 `scopes.personal_root` 有稳定锚点），
     * 切企业时既不该关它的标签，也不该把页面踢走或让它重新拉数据 ——
     * 只同步企业维度的东西：菜单 / 顶栏 / 本页的企业列表。
     *
     * 注意：现在每个文件域都有自己的路径（`/files/personal`、`/files/hr`…），
     * 标签里存的就是各自的 `route.path`，所以**直接比路径**即可，不需要再看查询串。
     *
     * 判定口径与后端一致（严格比较，不给别名）：只有路径恰为 `/files/personal`
     * 才算个人文件页；`/files`、`/files/hr` 都不算。
     */
    const current = router.currentRoute.value
    const stayingOnPersonal = current.path === DEFAULT_FILE_SCOPE

    const fallback =
      tabsStore.closeAll((tab) => stayingOnPersonal && tab.path === DEFAULT_FILE_SCOPE) || '/dashboard'
    if (!stayingOnPersonal && current.path !== fallback) {
      await router.replace(fallback)
    }
    ElMessage.success(res.msg || '已切换到该企业，菜单与权限已同步')
    /*
     * 这里必须用 quiet：切换动作本身已经由后端记在**原企业**名下（企业快照取请求进入时的值），
     * 而这次补拉发生在切换之后，若不静默就会被记成「新企业的企业信息查看」——即串企业的那条。
     * 它只是把本页缓存的 currentId 刷新一下，不是用户的一次独立查看。
     */
    await load({ quiet: true })
  } finally {
    switching.value = false
  }
}

async function remove(row: Enterprise) {
  try {
    await ElMessageBox.confirm(`确定删除企业「${row.name}」吗？该操作不可撤销。`, '删除企业', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }

  const res = await deleteEnterprise(row.id)
  if (res.code !== 200) {
    ElMessage.error(res.msg || '删除失败')
    return
  }
  ElMessage.success('企业已删除')
  await load()
}

onMounted(load)
</script>

<style scoped>
.card {
  padding: 16px 18px 18px;
}

.toolbar {
  margin-bottom: 14px;
}

.company-table {
  width: 100%;
}

.name-cell {
  display: flex;
  flex-direction: column;
  line-height: 1.35;
}

.name {
  font-weight: 500;
}

.en {
  font-size: 11px;
  color: #94a3b8;
}

.sub {
  font-size: 12px;
  color: #64748b;
}

.mono {
  font-family: 'JetBrains Mono', Consolas, monospace;
  font-size: 12px;
}

.ml6 {
  margin-left: 6px;
}

.detail {
  padding-top: 4px;
}

.detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 14px;
  margin-bottom: 14px;
  border-bottom: 1px dashed var(--erp-border);
}

.detail-name {
  margin: 0;
  font-size: 16px;
}

.detail-code {
  margin: 4px 0 0;
  color: #94a3b8;
  font-size: 12px;
}

.detail-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.hint {
  margin-top: 14px;
}
</style>
