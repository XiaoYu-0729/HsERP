<template>
  <div class="page recharge-page">
    <div class="panel">
      <header class="panel-head">
        <div>
          <h2 class="page-title">充值</h2>
          <p class="page-subtitle">
            为 AI 助手账户充值。当前为<b>演示模式</b>：不接入微信 / 支付宝，提交后直接写入余额。
          </p>
        </div>
        <div class="head-actions">
          <el-tag v-if="balance?.unlimited" type="danger" effect="light" size="small">超级管理员 · 不受余额限制</el-tag>
          <el-tag v-else type="primary" effect="light" size="small">余额 ¥{{ balance?.amount ?? '0.00' }}</el-tag>
        </div>
      </header>

      <div class="balance-card">
        <div class="balance-main">
          <span class="balance-label">当前余额</span>
          <span class="balance-value">
            <span class="unit">¥</span>{{ balance?.amount ?? '0.00' }}
          </span>
        </div>
        <div class="balance-meta">
          <span>累计充值 ¥{{ balance?.totalRecharged ?? '0.00' }}</span>
          <span>累计消费 ¥{{ balance?.totalSpent ?? '0.00' }}</span>
          <span v-if="balance?.lastRechargeAt">最近充值 {{ balance.lastRechargeAt }}</span>
        </div>
        <p class="price-hint">
          计费口径：输入 <b>¥{{ balance?.price.inputPer1M ?? '3.00' }}</b> / 百万 token，
          输出 <b>¥{{ balance?.price.outputPer1M ?? '15.00' }}</b> / 百万 token，
          单次最低 <b>¥{{ balance?.price.minCharge ?? '0.01' }}</b>。
          每次提问前会按问题长度估算并预扣，余额不足时直接拦截。
        </p>
      </div>

      <section class="amount-section">
        <h3 class="section-title">选择金额</h3>
        <div class="quick-amounts">
          <button
            v-for="item in QUICK_AMOUNTS"
            :key="item"
            type="button"
            class="quick-amount"
            :class="{ active: amount === item }"
            @click="pickQuick(item)"
          >
            ¥{{ item }}
          </button>
        </div>

        <div class="custom-row">
          <span class="custom-label">自定义金额</span>
          <el-input
            v-model="customAmount"
            class="custom-input"
            placeholder="请输入 0.01 ~ 10000"
            :prefix-icon="Money"
            clearable
            @input="onCustomInput"
          />
          <span class="custom-unit">元</span>
        </div>

        <div class="submit-row">
          <el-button type="primary" :loading="submitting" :disabled="!canSubmit" @click="submit">
            立即充值
          </el-button>
          <span class="submit-hint">{{ submitHint }}</span>
        </div>
      </section>

      <!-- 支付方式：只做展示与后续接入占位，不含任何真实支付调用 -->
      <section class="pay-section">
        <h3 class="section-title">支付方式</h3>
        <div class="pay-methods">
          <div v-for="item in PAY_METHODS" :key="item.key" class="pay-method" :class="{ disabled: !item.enabled }">
            <span class="pay-icon" :style="{ background: item.color }">{{ item.short }}</span>
            <div class="pay-text">
              <span class="pay-name">{{ item.name }}</span>
              <span class="pay-desc">{{ item.enabled ? '已接入' : '暂未开通（占位）' }}</span>
            </div>
            <el-tag size="small" :type="item.enabled ? 'success' : 'info'" effect="plain">
              {{ item.enabled ? '可用' : '未接入' }}
            </el-tag>
          </div>
        </div>
        <p class="pay-note">
          以上仅为界面占位。真实接入时需要：创建支付订单 → 支付渠道回调 → 校验签名与金额 → 再调用后端结算接口加余额。
          <b>当前版本不会发起任何支付请求</b>，点击「立即充值」是直接写入数据库余额。
        </p>

        <!--
          后续接入真实支付时的调用骨架（保持注释，避免误以为已经实现）：

          const order = await createRechargeOrder(amount)        // 后端生成订单号 + 预下单参数
          await payWithChannel(order)                           // 唤起微信/支付宝收银台
          await waitForCallback(order.orderId)                  // 轮询后端订单状态
          balance.value = await fetchAiBalance()                // 回调确认后再刷新余额
        -->
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { isErrorNotified } from '@/api/http'
import { ElMessage } from 'element-plus'
import { Money } from '@element-plus/icons-vue'

import { fetchAiBalance, rechargeAi, type AiBalance } from '@/api/ai'

/** 快捷金额（元） */
const QUICK_AMOUNTS = [10, 50, 100, 500]

/**
 * 支付方式：只做展示。
 * `enabled: false` 表示当前版本没接入，点不动也不会发请求。
 */
const PAY_METHODS = [
  { key: 'wechat', name: '微信支付', short: '微', color: '#07c160', enabled: false },
  { key: 'alipay', name: '支付宝', short: '支', color: '#1677ff', enabled: false },
  { key: 'balance', name: '余额直充（演示）', short: '充', color: '#909399', enabled: true },
]

const balance = ref<AiBalance | null>(null)
const amount = ref(10)
const customAmount = ref('')
const submitting = ref(false)

/** 实际使用的金额：自定义优先 */
const finalAmount = computed(() => {
  const custom = Number(customAmount.value)
  if (customAmount.value.trim() && Number.isFinite(custom) && custom > 0) return custom
  return amount.value
})

const maxAmount = computed(() => Number(balance.value?.price.rechargeMax ?? 10000))

const canSubmit = computed(() => {
  const value = finalAmount.value
  return Number.isFinite(value) && value > 0 && value <= maxAmount.value && !submitting.value
})

const submitHint = computed(() => {
  if (!canSubmit.value) return `请输入 0.01 ~ ${maxAmount.value} 之间的金额`
  return `本次将充值 ¥${finalAmount.value.toFixed(2)}`
})

function pickQuick(value: number) {
  amount.value = value
  customAmount.value = ''
}

/** 只允许数字与最多两位小数，避免把 "abc" 送到后端 */
function onCustomInput(value: string) {
  customAmount.value = String(value || '').replace(/[^\d.]/g, '').replace(/^(\d*\.\d{0,2}).*$/, '$1')
}

async function loadBalance() {
  try {
    const res = await fetchAiBalance()
    if (res.code === 200 && res.data) balance.value = res.data
  } catch {
    // 余额拉不到不阻断页面：充值按钮仍可用，成功后会用返回体刷新
  }
}

async function submit() {
  const value = finalAmount.value
  if (!canSubmit.value) {
    ElMessage.warning(`请输入 0.01 ~ ${maxAmount.value} 之间的金额`)
    return
  }
  submitting.value = true
  try {
    const res = await rechargeAi(value.toFixed(2))
    if (res.code === 200 && res.data) {
      balance.value = res.data
      ElMessage.success(`充值成功：+¥${res.data.recharged}，当前余额 ¥${res.data.amount}`)
      customAmount.value = ''
    } else {
      ElMessage.error(res.msg || '充值失败')
    }
  } catch (error: any) {
    if (!isErrorNotified(error)) ElMessage.error(error?.message || '充值失败')
  } finally {
    submitting.value = false
  }
}

onMounted(loadBalance)
</script>

<style scoped>
.recharge-page {
  display: flex;
}

.panel {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 20px 22px 24px;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.page-title {
  margin: 0 0 6px;
  font-size: 18px;
  font-weight: 600;
}

.page-subtitle {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--el-text-color-secondary);
}

.balance-card {
  padding: 18px 20px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;
  background: var(--el-fill-color-lighter);
}

.balance-main {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.balance-label {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.balance-value {
  font-size: 30px;
  font-weight: 600;
  letter-spacing: 0.5px;
  color: var(--el-color-primary);
}

.balance-value .unit {
  font-size: 16px;
  margin-right: 2px;
}

.balance-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-top: 8px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.price-hint {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--el-text-color-secondary);
}

.section-title {
  margin: 0 0 12px;
  font-size: 14px;
  font-weight: 600;
}

.quick-amounts {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.quick-amount {
  min-width: 88px;
  height: 38px;
  padding: 0 16px;
  border: 1px solid var(--el-border-color);
  border-radius: 8px;
  background: var(--el-bg-color);
  color: var(--el-text-color-primary);
  font-size: 14px;
  cursor: pointer;
  transition: all 0.15s;
}

.quick-amount:hover {
  border-color: var(--el-color-primary);
  color: var(--el-color-primary);
}

.quick-amount.active {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
  color: var(--el-color-primary);
  font-weight: 600;
}

.custom-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 14px;
}

.custom-label {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.custom-input {
  width: 220px;
}

.custom-unit {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.submit-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 18px;
}

.submit-hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.pay-section {
  padding-top: 6px;
  border-top: 1px dashed var(--el-border-color-lighter);
}

.pay-methods {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.pay-method {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 240px;
  padding: 10px 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
}

.pay-method.disabled {
  opacity: 0.72;
}

.pay-icon {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  color: #fff;
  font-size: 13px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.pay-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
}

.pay-name {
  font-size: 13px;
}

.pay-desc {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.pay-note {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--el-text-color-secondary);
}
</style>
