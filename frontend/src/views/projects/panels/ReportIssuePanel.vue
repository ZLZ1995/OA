<template>
  <el-alert
    v-if="!canPrintRoom && !canReturn && flowInfo?.project.project_leader_id !== auth.user?.id"
    type="info"
    :closable="false"
    title="当前账号仅可查看报告出具信息。"
    show-icon
    style="margin-bottom: 12px"
  />
  <el-alert
    v-if="!workOrderId"
    type="warning"
    :closable="false"
    title="当前项目暂无关联工单，无法办理报告出具。"
    show-icon
    style="margin-bottom: 12px"
  />

  <template v-if="workOrderId">
    <div class="issue-stage-layout">
      <div class="issue-stage-main">
        <el-form label-width="120px">
          <el-form-item label="正式合同编号">
            <el-input v-model="contractNo" :disabled="!canPrintRoom" />
          </el-form-item>
          <el-form-item label="纸质报告编号">
            <el-input v-model="paperReportNo" :disabled="!canPrintRoom || Boolean(flowInfo?.report_round)" />
          </el-form-item>
          <el-form-item label="签字评估师">
            <el-space direction="vertical" alignment="start">
              <el-input v-model="signerOne" disabled placeholder="签字评估师一" style="width: 260px" />
              <el-input v-model="signerTwo" disabled placeholder="签字评估师二" style="width: 260px" />
            </el-space>
          </el-form-item>

          <el-form-item label="签发文件">
            <div class="issue-file-grid">
              <el-card shadow="never" class="issue-file-card">
                <template #header>报告文件</template>
                <div v-if="reviewPackageFiles.length" class="download-list">
                  <div v-for="file in reviewPackageFiles" :key="file.id" class="download-item">
                    <span>{{ file.origin_file_name }}</span>
                    <el-button type="primary" link @click="download(file)">下载</el-button>
                  </div>
                </div>
                <span v-else>-</span>
              </el-card>

              <el-card shadow="never" class="issue-file-card">
                <template #header>报告附件</template>
                <div v-if="formalReportFiles.length" class="download-list">
                  <div v-for="file in formalReportFiles" :key="file.id" class="download-item">
                    <span>{{ file.origin_file_name }}</span>
                    <el-button type="primary" link @click="download(file)">下载</el-button>
                  </div>
                </div>
                <span v-else>-</span>
              </el-card>

              <el-card shadow="never" class="issue-file-card">
                <template #header>合同扫描件</template>
                <div v-if="contractFiles.length" class="download-list">
                  <div v-for="file in contractFiles" :key="file.id" class="download-item">
                    <span>{{ file.origin_file_name }}</span>
                    <el-button type="primary" link @click="download(file)">下载</el-button>
                  </div>
                </div>
                <span v-else>-</span>
              </el-card>
            </div>
          </el-form-item>

          <el-form-item label="报告扫描件">
            <el-upload v-if="canPrintRoom" :auto-upload="false" :on-change="onScanSelected" :show-file-list="false" :disabled="isUploading">
              <el-button type="primary" :disabled="isUploading">上传报告扫描件</el-button>
            </el-upload>
            <UploadProgressInline :progress="uploadProgress" />
            <div v-if="reportScanFiles.length" class="download-list">
              <div v-for="file in reportScanFiles" :key="file.id" class="download-item">
                <span>{{ file.origin_file_name }}</span>
                <el-button type="primary" link @click="download(file)">下载</el-button>
                <el-button v-if="canReplaceReportScan" type="warning" link :disabled="isUploading" @click="triggerReplace(file.id)">重新上传</el-button>
                <input
                  :ref="el => setReplaceInput(file.id, el)"
                  class="hidden-file-input"
                  type="file"
                  @change="event => onReplaceInput(file, event)"
                />
              </div>
            </div>
            <span v-if="!reportScanFiles.length && !canPrintRoom">-</span>
          </el-form-item>

          <el-form-item label="出具数量">
            <el-input-number v-model="copyCount" :min="1" :disabled="!canPrintRoom" />
          </el-form-item>
          <el-form-item label="备注">
            <el-input v-model="remark" type="textarea" :rows="3" placeholder="退回时请填写原因以及需要修改的内容" :disabled="!canPrintRoom && !canReturn" />
          </el-form-item>
          <el-form-item>
            <div class="issue-actions">
              <el-button type="primary" :disabled="!canPrintRoom" @click="issueContract">保存正式合同编号</el-button>
              <el-button type="success" :disabled="!canPrintRoom || reportScanFiles.length === 0 || isUploading" @click="issueReport">登记纸质报告出具</el-button>
              <el-button v-if="canProjectMailingStart" type="primary" plain @click="goMailing">邮寄报告</el-button>
              <template v-if="canReturn">
                <el-button type="warning" plain :disabled="returning || isUploading" @click="returnWork('FORMAL_REPORT')">退回负责人补传报告附件</el-button>
                <el-button type="warning" plain :disabled="returning || isUploading" @click="returnWork('FINAL_CONTRACT_SCAN')">退回负责人补传合同扫描件</el-button>
                <el-button type="warning" :disabled="returning || isUploading" @click="returnWork('THIRD')">退回三审处理正文</el-button>
              </template>
              <el-button type="danger" plain :disabled="!canPrintRoom" @click="contractError">合同正文退回重审</el-button>
              <el-button v-if="canReportErrorBack" type="danger" plain @click="reportErrorBack">报告有误返回文印室</el-button>
              <ReportRevisionActions :work-order-id="workOrderId" :status="flowInfo?.current_work_order_status || ''" allow-start @changed="emit('changed')" />
            </div>
          </el-form-item>
        </el-form>
      </div>

      <aside class="issue-stage-side">
        <div class="issue-note-card">
          <div class="issue-note-title">当前环节所需文件要求</div>
          <ol class="issue-note-list">
            <li>正式报告文件、报告附件、合同扫描件应可下载核对。</li>
            <li>文印室需上传清晰完整的报告扫描件。</li>
            <li>登记纸质报告出具前，确认编号、数量与扫描件一致。</li>
          </ol>
          <p class="issue-note-emphasis">本页仅展示文印处理要求，不承载送审页的“待审文件要求”或合同确认说明。</p>
        </div>
      </aside>
    </div>
  </template>
</template>

<script setup lang="ts">
import ReportRevisionActions from './ReportRevisionActions.vue'
import { computed, onMounted, ref, watch, type ComponentPublicInstance } from 'vue'
import { ElMessage, type UploadFile } from 'element-plus'
import UploadProgressInline from '@/components/common/UploadProgressInline.vue'
import { getPrintRoomInfo, issueOfficialContract, issuePaperReport, markContractError, reportError, rollbackThird, returnOwnerUpload, type ReturnFileCategory } from '@/api/printRoom'
import { downloadWorkOrderFile, listWorkOrderFiles, replaceWorkOrderFile, uploadWorkOrderFile, type WorkOrderFileItem } from '@/api/files'
import type { ProjectFlowData } from '@/api/projectFlow'
import { startReportMailing } from '@/api/reportMailing'
import { useAuthStore } from '@/store/auth'
import type { UploadProgressState } from '@/types/upload'

const props = defineProps<{
  projectId?: number
  workOrderId?: number
  canEdit?: boolean
  canOperate: boolean
  userRoles?: string[]
  userRoleInProject?: string
  flowInfo?: ProjectFlowData
}>()
const emit = defineEmits<{
  (e: 'changed'): void
  (e: 'navigate', key: string): void
}>()
const auth = useAuthStore()

const contractNo = ref('')
const paperReportNo = ref('')
const copyCount = ref(1)
const remark = ref('')
const signerOne = ref('')
const signerTwo = ref('')
const contractFiles = ref<WorkOrderFileItem[]>([])
const formalReportFiles = ref<WorkOrderFileItem[]>([])
const reportScanFiles = ref<WorkOrderFileItem[]>([])
const reviewPackageFiles = ref<WorkOrderFileItem[]>([])
const replaceInputs = new Map<number, HTMLInputElement>()
const uploadProgress = ref<UploadProgressState | null>(null)
const REVIEW_STAGE_ORDER: Record<string, number> = {
  REVIEW_FIRST: 1,
  REVIEW_SECOND: 2,
  REVIEW_THIRD: 3,
  REVIEW_EXTERNAL_FIRST: 4,
  REVIEW_EXTERNAL_SECOND: 5,
  REVIEW_EXTERNAL_THIRD: 6
}

const isPrintRoomRole = computed(() => Boolean(props.userRoles?.includes('PRINT_ROOM')))
const isAssignedPrintRoomHandler = computed(() => Boolean(
  auth.user?.id &&
  (
    props.flowInfo?.current_handler_user_id === auth.user.id ||
    props.flowInfo?.print_room_handler_id === auth.user.id
  )
))
const isReportIssueStage = computed(() =>
  props.flowInfo?.current_work_order_status === 'PRINTROOM_PROCESSING' ||
  props.flowInfo?.project.current_step === '报告出具'
)
const canHandlePrintRoom = computed(() => Boolean(
  isReportIssueStage.value &&
  !props.flowInfo?.can_route_legacy_print_return &&
  (
    props.userRoles?.some(role => ['PRINT_ROOM', 'ADMIN', '文印室'].includes(role)) ||
    isAssignedPrintRoomHandler.value ||
    props.flowInfo?.user_role_in_project === '文印室'
  )
))
const canReplaceReportScan = computed(() => canHandlePrintRoom.value)
const canPrintRoom = computed(() => Boolean(
  canHandlePrintRoom.value
))
const returning = ref(false)
const canReturn = computed(() => props.flowInfo?.can_route_legacy_print_return ||
  ['PRINTROOM_PROCESSING', 'THIRD_APPROVED_WAIT_PRINTROOM'].includes(props.flowInfo?.current_work_order_status || '') &&
  (props.userRoles?.includes('ADMIN') || (props.userRoles?.includes('PRINT_ROOM') && props.flowInfo?.print_room_handler_id === auth.user?.id))
)
const canReportErrorBack = computed(() => Boolean(
  props.userRoles?.some(role => ['PROJECT_LEADER', 'PROJECT_MEMBER', 'ADMIN'].includes(role)) &&
  !isPrintRoomRole.value &&
  ['PAPER_REPORT_ISSUED'].includes(props.flowInfo?.current_work_order_status || '')
))
const canProjectMailingStart = computed(() => Boolean(
  props.userRoles?.some(role => ['PROJECT_LEADER', 'PROJECT_MEMBER', 'ADMIN'].includes(role)) &&
  !isPrintRoomRole.value &&
  ['PAPER_REPORT_ISSUED', 'REPORT_MAILING', 'REPORT_MAILING_COMPLETED'].includes(props.flowInfo?.current_work_order_status || '')
))
const isUploading = computed(() => uploadProgress.value?.status === 'uploading')

async function loadFiles() {
  signerOne.value = props.flowInfo?.signer_one || ''
  signerTwo.value = props.flowInfo?.signer_two || ''
  copyCount.value = props.flowInfo?.formal_report_count || copyCount.value
  if (!props.workOrderId) {
    contractFiles.value = []
    formalReportFiles.value = []
    reportScanFiles.value = []
    reviewPackageFiles.value = []
    return
  }
  const info = await getPrintRoomInfo(props.workOrderId)
  contractNo.value = info.contract_no || ''
  paperReportNo.value = info.paper_report_no || ''
  copyCount.value = info.copy_count || info.formal_report_count || props.flowInfo?.formal_report_count || copyCount.value || 1
  remark.value = info.remark || ''
  const files = (await listWorkOrderFiles(props.workOrderId)).items
  contractFiles.value = latestByCategory(files, 'FINAL_CONTRACT_SCAN')
  formalReportFiles.value = latestByCategory(files, 'FORMAL_REPORT')
  reportScanFiles.value = latestByCategory(files, 'REPORT_SCAN')
  reviewPackageFiles.value = latestReviewPackage(files)
}

function activeManualFiles(files: WorkOrderFileItem[]) {
  return files.filter(file => file.is_current && file.source_type !== 'SIGNOFF_SYNC')
}

function fileSortValue(file: WorkOrderFileItem) {
  const uploadedAt = file.uploaded_at ? new Date(file.uploaded_at).getTime() : 0
  return uploadedAt || file.id
}

function latestByCategory(files: WorkOrderFileItem[], category: string) {
  const candidates = activeManualFiles(files).filter(file => file.file_category === category || file.business_stage === category)
  if (!candidates.length) return []
  return [candidates.sort((a, b) => fileSortValue(b) - fileSortValue(a) || b.version_no - a.version_no || b.id - a.id)[0]]
}

function latestReviewPackage(files: WorkOrderFileItem[]) {
  const candidates = activeManualFiles(files).filter(file => file.file_category === 'REPORT_ZIP' && file.business_stage.startsWith('REVIEW_'))
  if (!candidates.length) return []
  const maxStageOrder = Math.max(...candidates.map(file => REVIEW_STAGE_ORDER[file.business_stage] || 0))
  const finalStageFiles = candidates.filter(file => (REVIEW_STAGE_ORDER[file.business_stage] || 0) === maxStageOrder)
  const maxVersion = Math.max(...finalStageFiles.map(file => file.version_no || 0))
  return finalStageFiles
    .filter(file => (file.version_no || 0) === maxVersion)
    .sort((a, b) => fileSortValue(b) - fileSortValue(a) || b.id - a.id)
    .slice(0, 1)
}

async function issueContract() {
  if (!props.workOrderId || !contractNo.value.trim()) {
    ElMessage.warning('请填写正式合同编号')
    return
  }
  await issueOfficialContract({ work_order_id: props.workOrderId, contract_no: contractNo.value.trim(), remark: remark.value || undefined })
  ElMessage.success('正式合同出具成功')
  emit('changed')
}

async function issueReport() {
  if (!props.workOrderId || !paperReportNo.value.trim()) {
    ElMessage.warning('请填写纸质报告编号')
    return
  }
  if (!reportScanFiles.value.length) {
    ElMessage.warning('请先上传报告扫描件')
    return
  }
  await issuePaperReport({
    report_round: props.flowInfo?.report_round || 0,
    work_order_id: props.workOrderId,
    paper_report_no: paperReportNo.value.trim(),
    copy_count: copyCount.value,
    remark: remark.value || undefined,
  })
  ElMessage.success('纸质报告登记成功')
  emit('changed')
}

async function onScanSelected(file: UploadFile) {
  if (!props.workOrderId || !file.raw) return
  try {
    await uploadWorkOrderFile({
      work_order_id: props.workOrderId,
      file_category: 'REPORT_SCAN',
      business_stage: 'REPORT_SCAN',
      file: file.raw,
      onProgress: (progress) => {
        uploadProgress.value = progress
      }
    })
    ElMessage.success('报告扫描件已上传')
    await loadFiles()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '报告扫描件上传失败')
  }
}

function setReplaceInput(fileId: number, el: Element | ComponentPublicInstance | null) {
  if (el instanceof HTMLInputElement) {
    replaceInputs.set(fileId, el)
  }
}

function triggerReplace(fileId: number) {
  replaceInputs.get(fileId)?.click()
}

async function onReplaceInput(row: WorkOrderFileItem, event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  await replaceWorkOrderFile(row.id, file, (progress) => {
    uploadProgress.value = progress
  })
  ElMessage.success('报告扫描件已替换')
  input.value = ''
  await loadFiles()
}

async function returnWork(target: ReturnFileCategory | 'THIRD') {
  if (!props.workOrderId || returning.value) return
  const reason = remark.value.trim()
  if (!reason) {
    ElMessage.warning('请先在备注中填写退回原因')
    return
  }
  returning.value = true
  try {
    const payload = { work_order_id: props.workOrderId, remark: reason }
    const result = target === 'THIRD'
      ? await rollbackThird(payload)
      : await returnOwnerUpload({ ...payload, file_category: target })
    ElMessage.success(result.message)
    emit('changed')
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '退回失败')
    if (error?.response?.status === 409) emit('changed')
  } finally {
    returning.value = false
  }
}

async function contractError() {
  if (!props.workOrderId) return
  await markContractError({ work_order_id: props.workOrderId, remark: remark.value || undefined })
  ElMessage.success('已退回合同初稿上传')
  emit('changed')
}

async function reportErrorBack() {
  if (!props.workOrderId) return
  await reportError({ work_order_id: props.workOrderId, remark: remark.value || undefined })
  ElMessage.success('已退回文印室')
  emit('changed')
}

async function goMailing() {
  if (!props.workOrderId) {
    ElMessage.warning('当前项目暂无关联工单')
    return
  }
  try {
    if (!['REPORT_MAILING', 'REPORT_MAILING_COMPLETED'].includes(props.flowInfo?.current_work_order_status || '')) {
      await startReportMailing(props.workOrderId, props.flowInfo?.report_round)
      ElMessage.success('已进入报告邮寄')
    }
    emit('navigate', 'mailing')
    emit('changed')
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '进入报告邮寄失败')
  }
}

function download(file: WorkOrderFileItem) {
  downloadWorkOrderFile(file.id, file.origin_file_name)
}

onMounted(loadFiles)
watch(() => [props.workOrderId, props.flowInfo?.signer_one, props.flowInfo?.signer_two, props.flowInfo?.current_work_order_status], loadFiles)
</script>

<style scoped>
.download-list {
  display: grid;
  gap: 6px;
}

.issue-stage-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 300px;
  gap: 18px;
  align-items: start;
}

.issue-stage-main,
.issue-stage-side {
  min-width: 0;
}

.issue-note-card {
  border: 1px solid #d8e5f2;
  border-radius: 10px;
  padding: 16px;
  background: linear-gradient(180deg, #f8fbff 0%, #ffffff 100%);
  position: sticky;
  top: 0;
}

.issue-note-title {
  color: #0c3157;
  font-size: 15px;
  font-weight: 700;
}

.issue-note-list {
  margin: 12px 0 0;
  padding-left: 20px;
  color: #475569;
  line-height: 1.7;
}

.issue-note-emphasis {
  margin: 12px 0 0;
  color: #d45b2c;
  font-size: 12px;
  line-height: 1.6;
}

.download-item {
  display: flex;
  align-items: center;
  gap: 12px;
}

.issue-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.hidden-file-input {
  display: none;
}

.issue-file-grid {
  width: 100%;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.issue-file-card {
  min-width: 0;
  border-radius: 10px;
}

.issue-file-card :deep(.el-card__header) {
  padding-bottom: 10px;
}

.issue-file-card :deep(.el-card__body) {
  padding-top: 0;
}

@media (max-width: 900px) {
  .issue-stage-layout {
    grid-template-columns: 1fr;
  }

  .issue-note-card {
    position: static;
  }

  .issue-file-grid {
    grid-template-columns: 1fr;
  }
}
</style>
