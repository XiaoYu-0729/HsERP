<template>
  <!--
    一次性口令展示弹窗（建号 / 重置密码共用）。

    **强制确认**：没有右上角关闭按钮，点遮罩不关、按 ESC 不关，
    只能点底部「确定」退出——避免管理员手快关掉、把初始密码弄丢。
    口令只在这里出现一次，服务端只存哈希，不做任何明文持久化。
  -->
  <el-dialog
    v-model="visible"
    :title="props.title || '初始密码'"
    width="460px"
    append-to-body
    align-center
    :close-on-click-modal="false"
    :close-on-press-escape="false"
    :show-close="false"
    class="pwd-result-dialog"
    @closed="onClosed"
  >
    <div class="pwd-result">
      <p class="pwd-desc">
        {{ props.description || '账号已创建，请把下面的初始密码转告用户。' }}
      </p>

      <div v-if="props.account" class="pwd-account">
        <span class="pwd-account-label">账号</span>
        <span class="mono">{{ props.account }}</span>
      </div>

      <div class="pwd-box">
        <code class="pwd-value" data-role="pwd-value">{{ props.password }}</code>
        <el-button link type="primary" :icon="CopyDocument" @click="copy">复制</el-button>
      </div>

      <div class="pwd-tip">
        密码仅本次展示，弹窗关闭后无法再次查看；系统只保存加密后的口令，不保存明文。
      </div>
    </div>

    <template #footer>
      <div class="pwd-footer">
        <el-button type="primary" data-role="pwd-confirm" @click="confirm">确定</el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { CopyDocument } from '@element-plus/icons-vue'

const props = defineProps<{
  modelValue: boolean
  /** 一次性明文密码（8 位随机） */
  password: string
  /** 关联账号，便于核对 */
  account?: string
  title?: string
  description?: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'confirm'): void
}>()

/** 只有点「确定」才允许关闭：其它路径（遮罩 / ESC / 右上角）已被组件属性挡掉，这里再兜一层 */
const allowClose = ref(false)

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => {
    if (!value && !allowClose.value) return
    emit('update:modelValue', value)
  },
})

watch(
  () => props.modelValue,
  (open) => {
    if (open) allowClose.value = false
  },
)

function confirm() {
  allowClose.value = true
  emit('confirm')
  emit('update:modelValue', false)
}

async function copy() {
  try {
    await navigator.clipboard.writeText(props.password)
    ElMessage.success('密码已复制')
  } catch {
    ElMessage.warning('复制失败，请手动选择密码文本')
  }
}

function onClosed() {
  allowClose.value = false
}
</script>

<style scoped>
.pwd-result {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.pwd-desc {
  margin: 0;
  font-size: 13px;
  color: var(--erp-text);
  line-height: 1.6;
}

.pwd-account {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #64748b;
}

.pwd-account-label {
  color: #94a3b8;
}

.pwd-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px;
  border: 1px dashed #bfdbfe;
  border-radius: 8px;
  background: #f8fbff;
}

.pwd-value {
  font-size: 20px;
  font-weight: 600;
  letter-spacing: 2px;
  color: #1d4ed8;
  font-family: 'JetBrains Mono', Consolas, Monaco, monospace;
  user-select: all;
}

.pwd-tip {
  font-size: 11px;
  color: #94a3b8;
  line-height: 1.6;
}

.pwd-footer {
  display: flex;
  justify-content: flex-end;
}
</style>
