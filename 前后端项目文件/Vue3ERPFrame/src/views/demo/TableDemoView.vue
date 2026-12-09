<template>
  <div class="page">
    <div class="card">
      <div class="toolbar">
        <div>
          <h2 class="page-title">表格示例</h2>
          <p class="page-subtitle">演示标签页 keep-alive：切到别的页面再回来，筛选条件还在</p>
        </div>
        <div class="toolbar-right">
          <el-input v-model="keyword" placeholder="搜索单号/客户" :prefix-icon="Search" clearable style="width: 200px" />
          <el-select v-model="status" placeholder="全部状态" clearable style="width: 130px">
            <el-option label="待审核" value="pending" />
            <el-option label="已通过" value="approved" />
            <el-option label="已驳回" value="rejected" />
          </el-select>
        </div>
      </div>

      <el-table :data="pagedRows" row-key="id" stripe>
        <el-table-column prop="orderNo" label="订单号" width="150">
          <template #default="{ row }">
            <span class="mono">{{ row.orderNo }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="customer" label="客户" min-width="150" />
        <el-table-column prop="amount" label="金额" width="130" align="right" sortable>
          <template #default="{ row }">
            <span class="amount">¥ {{ row.amount.toLocaleString('zh-CN') }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="statusType(row.status)" effect="light">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="owner" label="负责人" width="110" />
        <el-table-column prop="createdAt" label="创建时间" width="170">
          <template #default="{ row }">
            <span class="text-muted">{{ row.createdAt }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="120">
          <template #default="{ row }">
            <el-button link size="small" type="primary" @click="detail(row)">查看</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="filtered.length"
          :page-sizes="[5, 10, 20]"
          layout="total, sizes, prev, pager, next"
          background
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Search } from '@element-plus/icons-vue'

interface Row {
  id: number
  orderNo: string
  customer: string
  amount: number
  status: 'pending' | 'approved' | 'rejected'
  owner: string
  createdAt: string
}

const keyword = ref('')
const status = ref('')
const page = ref(1)
const pageSize = ref(10)

/** 静态演示数据：真实项目里换成接口分页 */
const rows: Row[] = Array.from({ length: 26 }, (_, index) => {
  const statuses: Row['status'][] = ['pending', 'approved', 'rejected']
  return {
    id: index + 1,
    orderNo: `SO-2026${String(index + 1).padStart(4, '0')}`,
    customer: ['恒远制造', '云途科技', '海纳供应链', '启明电子', '天工材料'][index % 5],
    amount: 12000 + index * 1370,
    status: statuses[index % 3],
    owner: ['张敏', '李伟', '王芳', '陈晨'][index % 4],
    createdAt: `2026-10-${String((index % 27) + 1).padStart(2, '0')} 10:${String(index % 60).padStart(2, '0')}:00`,
  }
})

const filtered = computed(() =>
  rows.filter((row) => {
    const matchKeyword =
      !keyword.value ||
      row.orderNo.toLowerCase().includes(keyword.value.toLowerCase()) ||
      row.customer.includes(keyword.value)
    const matchStatus = !status.value || row.status === status.value
    return matchKeyword && matchStatus
  }),
)

const pagedRows = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return filtered.value.slice(start, start + pageSize.value)
})

function statusLabel(value: string) {
  return { pending: '待审核', approved: '已通过', rejected: '已驳回' }[value] || value
}

function statusType(value: string) {
  return value === 'approved' ? 'success' : value === 'rejected' ? 'danger' : 'warning'
}

function detail(row: Row) {
  ElMessage.info(`订单 ${row.orderNo}：${row.customer} · ¥${row.amount.toLocaleString('zh-CN')}`)
}
</script>

<style scoped>
.pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 14px;
}

.amount {
  font-family: Consolas, monospace;
  color: #b91c1c;
}
</style>
