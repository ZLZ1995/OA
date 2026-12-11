<template>
  <el-button v-if="allowStart && history?.can_start" type="primary" plain @click="openStart">发起报告修订</el-button>
  <el-button v-if="history?.round_no" plain @click="openHistory">
    {{ latest?.issued ? '查看修订记录' : '查看本轮修订' }}
  </el-button>
  <el-dialog v-model="starting" title="发起报告修订" width="min(560px, 92vw)" append-to-body>
    <p>{{ latest?.paper_no }} · {{ roundTitle(latest?.number || 0) }} · {{ date(latest?.issued_at) }}</p>
    <el-form label-position="top">
      <el-form-item label="客户修改意见" required><el-input v-model="feedback" type="textarea" :rows="3" /></el-form-item>
      <el-form-item label="拟修改事项" required><el-input v-model="changes" type="textarea" :rows="3" /></el-form-item>
      <el-form-item label="客户来函（选填）"><input type="file" @change="selectFile" /></el-form-item>
    </el-form>
    <template #footer><el-button @click="starting=false">取消</el-button>
      <el-button type="primary" :loading="busy" :disabled="!feedback.trim() || !changes.trim()" @click="start">确认并进入待提交一审</el-button></template>
  </el-dialog>
  <el-dialog v-model="showing" title="报告修订记录" width="min(820px, 95vw)" append-to-body>
    <el-select v-model="selected" aria-label="出具轮次" @change="resetForm">
      <el-option v-for="r in history?.items" :key="r.number" :value="r.number" :label="roundTitle(r.number)" />
    </el-select>
    <template v-if="item">
      <p><b>{{ item.paper_no }}</b> · {{ statusText(item) }}</p>
      <p v-if="item.issued">出具 {{ date(item.issued_at) }} · {{ item.copies }} 份 · 文印经办 {{ item.printer }}</p>
      <p v-if="item.archived_at">{{ item.number ? '补充归档' : '归档' }}　{{ date(item.archived_at) }}</p>
      <p v-if="item.signers.length">签字评估师　{{ item.signers.join('、') }}</p>
      <p v-if="item.feedback">客户意见　{{ item.feedback }}</p>
      <p v-if="item.changes">拟修改事项　{{ item.changes }}</p>
      <el-button v-if="item.evidence_file_id" link @click="downloadWorkOrderFile(item.evidence_file_id)">下载客户来函</el-button>
      <template v-if="item.recovery">
        <h4>原件处置</h4>
        <p>原出具 {{ item.recovery.total }} 份 · {{ recoveryText(item.recovery) }}</p>
        <p v-if="item.recovery.disposition">签发人 {{ item.recovery.approved_by }} 的处置意见　{{ item.recovery.disposition }}</p>
        <p v-if="item.recovery.closed_reason">最终处置　{{ item.recovery.closed_reason }}</p>
        <el-form v-if="history?.leader && !item.recovery.closed_reason && (!item.issued || item.recovery.remaining > 0)" label-position="top">
          <el-form-item label="未发出份数"><el-input-number v-model="unissued" :min="0" :max="item.recovery.total" :disabled="item.issued"/></el-form-item>
          <el-form-item label="已收回份数"><el-input-number v-model="recovered" :min="item.issued ? item.recovery.recovered || 0 : 0" :max="item.recovery.total - unissued"/></el-form-item>
          <el-form-item v-if="item.issued && item.recovery.approved_by && recovered + unissued < item.recovery.total" label="最终处置说明（填写后结束追收）"><el-input v-model="closure" /></el-form-item>
          <el-button :loading="busy" @click="save">保存原件处置</el-button>
        </el-form>
        <div v-if="history?.can_approve && item.number === history.round_no && !item.issued && item.recovery.unissued != null && item.recovery.remaining > 0">
          <el-input v-model="decision" type="textarea" placeholder="填写未收齐原件的处置意见"/>
          <el-button :disabled="!decision.trim()" :loading="busy" @click="approve">确认处置并允许重出</el-button>
        </div>
      </template>
      <h4>审核与签发记录</h4>
      <p v-for="(r,i) in item.reviews" :key="'r'+i">{{ date(r.at) }}　{{ label(r.stage) }} · {{ label(r.action) }}　{{ r.by }}　{{ r.text }}</p>
      <p v-for="(e,i) in item.events" :key="'e'+i">{{ date(e.at) }}　{{ label(e.action) }}　{{ e.by }}　{{ e.text }}</p>
      <h4>本轮文件</h4>
      <p v-for="f in item.files" :key="f.id">{{ label(f.stage) }} · {{ label(f.category) }}　<el-button link type="primary" @click="downloadWorkOrderFile(f.id, f.name)">{{ f.name }}</el-button></p>
      <h4>寄送记录</h4>
      <p v-for="(m,i) in item.mailing" :key="'m'+i">{{ date(m.at) }}　{{ m.receiver }}　{{ m.express }}　{{ label(m.status) }}</p>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { loadRevisions, startRevision, saveRecovery, approveDisposition, type Recovery, type ReportRound, type RevisionHistory } from '@/api/reportRevisions'
import { downloadWorkOrderFile, uploadWorkOrderFile } from '@/api/files'

const props = defineProps<{ workOrderId: number, allowStart?: boolean, status?: string }>()
const emit = defineEmits<{ (e: 'changed'): void }>()
const history = ref<RevisionHistory>()
const selected = ref(0)
const latest = computed(() => history.value?.items[history.value.items.length - 1])
const item = computed(() => history.value?.items.find(r => r.number === selected.value))
const starting = ref(false), showing = ref(false), busy = ref(false)
const feedback = ref(''), changes = ref(''), closure = ref(''), decision = ref('')
const unissued = ref(0), recovered = ref(0)
const upload = ref<File>(), evidenceId = ref<number>()
const fromRound = ref(0)
const date = (value?: string) => value ? new Date(value).toLocaleString('zh-CN') : ''
const roundTitle = (n: number) => n ? `第 ${n} 次修订` : '首次出具'
const labels: Record<string,string> = { FIRST:'一审', SECOND:'二审', THIRD:'三审', SUBMIT:'送审', APPROVE:'通过', REJECT_RETURN:'退回', APPROVE_SIGNOFF:'签发通过', ARCHIVE_FINALIZE:'归档完成', REPORT_RECOVERY:'旧件登记', REPORT_RECOVERY_DISPOSITION:'处置确认', REPORT_ZIP:'报告资料包', REPORT_SCAN:'报告扫描件', FORMAL_REPORT:'报告附件', FINAL_CONTRACT_SCAN:'合同扫描件', REVIEW_OPINION:'审核意见', REVIEW_REPLY:'审核回复', ARCHIVE:'归档', SUBMITTED:'已提交邮寄', PRINT_ROOM_DONE:'已填快递单', CONFIRMED:'确认寄出' }
function label(value: string) { return labels[value] || labels[value.replace(/^REVIEW_/, '')] || value }
function statusText(r: ReportRound) {
  const next = history.value?.items.find(other => other.number === r.number + 1)
  if (next) return next.issued ? '已由' + roundTitle(next.number) + '版替代' : '已停止发放，修订中'
  return r.issued ? '已出具' : '修订中'
}
function recoveryText(r: Recovery) {
  if (r.unissued == null) return '待核实'
  return `未发出 ${r.unissued} 份，已收回 ${r.recovered} 份，未收回 ${r.remaining} 份`
}
async function refresh() { history.value = await loadRevisions(props.workOrderId) }
const route = useRoute()
watch(() => [props.workOrderId, props.status, route.query.revisionRound], async () => {
  await refresh()
  const target = Number(route.query.revisionRound)
  if (target > 0 && history.value?.items.some(r => r.number === target)) {
    selected.value = target
    resetForm()
    showing.value = true
  }
}, { immediate:true })
function resetForm() {
  unissued.value = item.value?.recovery?.unissued || 0
  recovered.value = item.value?.recovery?.recovered || 0
  closure.value = decision.value = ''
}
async function openHistory() {
  await refresh()
  selected.value = history.value?.round_no || 0
  resetForm()
  showing.value = true
}
function openStart() {
  fromRound.value = history.value!.round_no
  feedback.value = changes.value = ''
  upload.value = undefined
  evidenceId.value = undefined
  starting.value = true
}
function selectFile(e: Event) {
  upload.value = (e.target as HTMLInputElement).files?.[0]
  evidenceId.value = undefined
}
async function perform(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try { await action(); await refresh(); resetForm(); emit('changed') }
  catch (error: any) { ElMessage.error(error?.response?.data?.detail || '操作失败，请刷新后重试') }
  finally { busy.value = false }
}
function start() { return perform(async () => {
  if (upload.value && !evidenceId.value) evidenceId.value = (await uploadWorkOrderFile({
    work_order_id: props.workOrderId, file_category:'REVISION_EVIDENCE', business_stage:'REVISION', file:upload.value
  })).id
  await startRevision(props.workOrderId, {from_round:fromRound.value, feedback:feedback.value, changes:changes.value, evidence_file_id:evidenceId.value})
  starting.value = false
  ElMessage.success('修订已发起，请提交修订稿一审')
}) }
function save() { return perform(async () => {
  await saveRecovery(props.workOrderId, selected.value, {unissued:unissued.value, recovered:recovered.value, close_reason:closure.value || undefined})
  ElMessage.success('原件处置已保存')
}) }
function approve() { return perform(async () => {
  const r = item.value!.recovery!
  await approveDisposition(props.workOrderId, selected.value, {unissued:r.unissued!, recovered:r.recovered!, disposition:decision.value})
  ElMessage.success('已确认处置意见')
}) }
</script>
