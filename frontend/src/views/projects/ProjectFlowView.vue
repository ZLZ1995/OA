<template>
  <div class="project-flow-page">
    <div class="project-flow-head">
      <div>
        <h2>项目流程</h2>
        <p>当前任务、流程导航和办理入口保持同屏可见。</p>
      </div>
      <el-button type="primary" plain @click="goHome">返回首页</el-button>
    </div>

    <el-row class="project-flow-layout" :gutter="16">
      <el-col :xl="5" :lg="6" :md="24">
        <el-card class="flow-nav-card" shadow="never">
          <template #header>项目流程导航</template>
          <el-menu :default-active="activeNode" @select="onSelectNode">
            <el-menu-item v-for="node in visibleFlowNodes" :key="node.key" :index="node.key">{{ node.label }}</el-menu-item>
          </el-menu>
        </el-card>
      </el-col>

      <el-col :xl="14" :lg="12" :md="24">
        <el-card class="flow-main-card" shadow="never">
          <template #header>
            <div class="panel-header">
              <span>当前环节办理区</span>
              <span class="panel-header-tip">优先展示当前任务所需内容</span>
            </div>
          </template>

          <el-alert
            v-if="todoBannerTitle"
            class="todo-banner"
            type="info"
            :closable="false"
            show-icon
            :title="todoBannerTitle"
          />

          <el-empty v-if="!flow" description="暂无项目数据" />

          <template v-else-if="flow.duplicate_delete_required">
            <el-alert
              type="error"
              :closable="false"
              show-icon
              title="该项目已被管理员判定为重复项目，请删除。"
              style="margin-bottom: 16px"
            />
            <el-button type="danger" :loading="duplicateDeleting" @click="deleteDuplicate">删除重复项目</el-button>
          </template>

          <component
            v-else
            :is="activePanel"
            :project-id="projectId"
            :flow-info="flow"
            :work-order-id="workOrderId"
            :can-edit="canProjectOperate"
            :can-operate="canProjectOperate"
            :user-roles="userRoles"
            :review-mode="activeNode === 'operationWorkpaperReview'"
            :user-role-in-project="flow.user_role_in_project"
            @changed="onPanelChanged"
            @navigate="onPanelNavigate"
          />
          <ReportRevisionActions v-if="flow?.report_round && workOrderId && activeNode !== 'issue'" :work-order-id="workOrderId" :status="flow.current_work_order_status || ''" @changed="onPanelChanged" />
        </el-card>
      </el-col>

      <el-col :xl="5" :lg="6" :md="24">
        <el-card class="flow-step-card" shadow="never">
          <template #header>办理流程图</template>
          <el-steps direction="vertical" :active="activeFlowStep" finish-status="success">
            <el-step v-for="step in stepTimeline" :key="step" :title="step" />
          </el-steps>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { canReviewSignoff } from '@/utils/signoffAccess'
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getProjectFlow, type ProjectFlowData } from '@/api/projectFlow'
import { deleteDuplicateProject } from '@/api/projects'
import { createWorkOrder, listWorkOrders } from '@/api/workorders'
import { useAuthStore } from '@/store/auth'
import ProjectBasicPanel from './panels/ProjectBasicPanel.vue'
import ProjectMembersPanel from './panels/ProjectMembersPanel.vue'
import ContractUploadPanel from './panels/ContractUploadPanel.vue'
import ReviewSubmitPanel from './panels/ReviewSubmitPanel.vue'
import SignoffPanel from './panels/SignoffPanel.vue'
import ReportRevisionActions from './panels/ReportRevisionActions.vue'
import ReportIssuePanel from './panels/ReportIssuePanel.vue'
import ReportMailingPanel from './panels/ReportMailingPanel.vue'
import ArchivePanel from './panels/ArchivePanel.vue'
import ContractReviewPanel from './panels/ContractReviewPanel.vue'
import OperationWorkpaperPanel from './panels/OperationWorkpaperPanel.vue'
import { workflowPanel, entryPanel, currentTodoLabel } from '@/utils/flowNavigation'

const baseFlowNodes = [
  { key: 'basic', label: '项目基本信息' },
  { key: 'members', label: '项目组成员' },
  { key: 'contract', label: '合同初审上传' },
  { key: 'contractReview', label: '合同初审审核' },
  { key: 'review', label: '报告送审' },
  { key: 'operationWorkpaper', label: '操作类底稿提交' },
  { key: 'operationWorkpaperReview', label: '操作类底稿审核' },
  { key: 'externalAuditConfirm', label: '外部审核确认' },
  { key: 'externalReview', label: '外部审核复核' },
  { key: 'signoff', label: '签发审核' },
  { key: 'issue', label: '报告出具' },
  { key: 'mailing', label: '报告邮寄' },
  { key: 'archive', label: '报告归档' },
]

const panelMap: Record<string, any> = {
  basic: ProjectBasicPanel,
  members: ProjectMembersPanel,
  contract: ContractUploadPanel,
  contractReview: ContractReviewPanel,
  review: ReviewSubmitPanel,
  operationWorkpaper: OperationWorkpaperPanel,
  operationWorkpaperReview: OperationWorkpaperPanel,
  externalAuditConfirm: ReviewSubmitPanel,
  externalReview: ReviewSubmitPanel,
  signoff: SignoffPanel,
  issue: ReportIssuePanel,
  mailing: ReportMailingPanel,
  archive: ArchivePanel,
}

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const projectId = Number(route.params.id)
const flow = ref<ProjectFlowData | null>(null)
const workOrderId = ref<number>()
const activeNode = ref('basic')
const duplicateDeleting = ref(false)

const userRoles = computed(() => auth.user?.roles || [])
const canProjectOperate = computed(() => Boolean(flow.value?.can_operate))
const activePanel = computed(() => panelMap[activeNode.value] || ProjectBasicPanel)
const todoPanelQuery = computed(() => (typeof route.query.todoPanel === 'string' ? route.query.todoPanel : ''))

const availableNodes = computed(() => {
  const nodes = baseFlowNodes.filter(node => flow.value?.parallel_workpaper_enabled || !node.key.startsWith('operationWorkpaper'))
  if (flow.value?.project.project_source === 'EXTERNAL') {
    return nodes.filter(node => node.key !== 'members')
  }
  return nodes
})

const stepTimeline = computed(() => flow.value?.flow_steps || [])
const activeFlowStep = computed(() => {
  const current = flow.value?.project.current_step
  if (!current || !stepTimeline.value.length) return 0
  const idx = stepTimeline.value.indexOf(current)
  if (flow.value?.parallel_workpaper_enabled && ['三审', '待操作类底稿审核通过'].includes(current)) {
    return stepTimeline.value.indexOf('三审 ∥ 操作类底稿审核')
  }
  return idx >= 0 ? idx : 0
})

const roleFlowNodes = computed(() => {
  const roleName = flow.value?.user_role_in_project || ''
  const roles = userRoles.value
  const currentStatus = flow.value?.current_work_order_status || ''
  const contractPrintRoomStatus = flow.value?.contract_print_room_status || ''
  const undertakingUnit = flow.value?.project.undertaking_unit || ''
  const canHandleSignoff =
    roles.includes('ADMIN') ||
    roles.includes('CHIEF_APPRAISER') ||
    (undertakingUnit === '中勤' && roles.includes('CHIEF_APPRAISER_ZQ')) ||
    (undertakingUnit === '中立国际' && roles.includes('CHIEF_APPRAISER_ZLGJ'))
  const canSeeAll = ['管理员', '项目负责人', '项目组成员', '创建人'].includes(roleName)

  if (canSeeAll) return availableNodes.value
  if (roles.includes('PRINT_ROOM') && auth.user?.id === flow.value?.print_room_handler_id &&
      ['PRINTROOM_PROCESSING', 'THIRD_APPROVED_WAIT_PRINTROOM'].includes(currentStatus)) {
    return availableNodes.value.filter(node => ['issue', 'mailing'].includes(node.key))
  }
  if (
    roleName === '合同审核人' ||
    (roles.includes('CONTRACT_REVIEWER') && ['WAIT_CONTRACT_REVIEW_SUBMIT', 'CONTRACT_REVIEWING', 'CONTRACT_REJECTED'].includes(currentStatus))
  ) {
    return availableNodes.value.filter(node => ['basic', 'contractReview'].includes(node.key))
  }
  if (roleName.includes('审老师') || roles.some(role => ['FIRST_REVIEWER', 'SECOND_REVIEWER', 'THIRD_REVIEWER'].includes(role))) {
    const reviewerNodeKeys = new Set(['review'])
    if (flow.value?.can_route_legacy_print_return) reviewerNodeKeys.add('issue')
    if (['THIRD_APPROVED_WAIT_OWNER_CONFIRM_SEND', 'WAIT_OWNER_EXTERNAL_AUDIT_CONFIRM'].includes(currentStatus)) {
      reviewerNodeKeys.add('externalAuditConfirm')
    }
    if (currentStatus.startsWith('WAIT_EXTERNAL_') || currentStatus.startsWith('EXTERNAL_')) {
      reviewerNodeKeys.add('externalReview')
    }
    return availableNodes.value.filter(node => reviewerNodeKeys.has(node.key))
  }
  if (roleName === '文印室' || roles.includes('PRINT_ROOM')) {
    if (['WAIT_PRINT_ROOM_PROCESS', 'WAIT_PROJECT_LEADER_CONTRACT_CONFIRM'].includes(contractPrintRoomStatus)) {
      return availableNodes.value.filter(node => ['basic', 'contractReview'].includes(node.key))
    }
    return availableNodes.value.filter(node => ['issue', 'mailing'].includes(node.key))
  }
  if (roleName === '首席评估师' || canHandleSignoff) {
    return availableNodes.value.filter(node => node.key === 'signoff')
  }
  if (roles.includes('ARCHIVE_MANAGER')) {
    return availableNodes.value.filter(node => node.key === 'archive')
  }
  return availableNodes.value.filter(node => node.key === activeNode.value)
})

const visibleFlowNodes = computed(() => {
  const nodes = [...roleFlowNodes.value]
  if (canReviewSignoff(flow.value, userRoles.value, auth.user?.id) && !nodes.some(node => node.key === 'signoff')) {
    const signoff = availableNodes.value.find(node => node.key === 'signoff')
    if (signoff) nodes.push(signoff)
  }
  if (flow.value?.contract_review_status === 'CONTRACT_REVIEWING' &&
      flow.value.contract_reviewer_id === auth.user?.id && !nodes.some(n => n.key === 'contractReview')) {
    const review = availableNodes.value.find(n => n.key === 'contractReview')
    if (review) nodes.push(review)
  }
  if (flow.value?.parallel_workpaper_enabled && userRoles.value.includes('ARCHIVE_MANAGER') && !nodes.some(n => n.key === 'operationWorkpaperReview')) {
    const review = availableNodes.value.find(n => n.key === 'operationWorkpaperReview')
    if (review) nodes.push(review)
  }
  return nodes
})

const activeNodeLabel = computed(() => {
  const node = availableNodes.value.find(item => item.key === activeNode.value)
  return node?.label || ''
})

const todoBannerTitle = computed(() => {
  if (!flow.value) return ''
  const label = currentTodoLabel(resolveCurrentTodoLabel(), flow.value.project.current_step, activeNodeLabel.value)
  if (!label) return ''
  return `当前待办环节：${flow.value.report_round ? `第 ${flow.value.report_round} 次修订 · ` : ''}${label} ｜ 当前办理账号：${currentHandlerAccountLabel.value}`
})

const currentHandlerAccountLabel = computed(() => {
  if (!flow.value) return '无'
  if (activeNode.value === 'contractReview' && flow.value.contract_review_status === 'CONTRACT_REVIEWING')
    return flow.value.contract_reviewer_name || '合同审核人'
  const status = flow.value.current_work_order_status || ''
  if (status === 'ARCHIVED') return '无'
  return flow.value.current_handler_username || (flow.value.current_handler_user_id ? '待确认' : '待分配')
})

function resolveCurrentTodoLabel() {
  if (!flow.value) return ''
  const status = flow.value.current_work_order_status
  if (activeNode.value === 'contractReview' && flow.value.contract_review_status === 'CONTRACT_REVIEWING') return '合同初稿审核'
  const isCurrentHandler = Boolean(auth.user?.id && flow.value.current_handler_user_id === auth.user.id)
  const isProjectLeader = Boolean(auth.user?.id && flow.value.project.project_leader_id === auth.user.id)
  if (status === 'FIRST_APPROVED_WAIT_LEADER_SUBMIT_SECOND') {
    return isCurrentHandler && isProjectLeader ? '请选择二审老师并提交审核' : '待一审老师决定二审流向'
  }
  if (status === 'SECOND_APPROVED_WAIT_LEADER_SUBMIT_THIRD') {
    return isCurrentHandler && isProjectLeader ? '请选择三审老师并提交审核' : '待二审老师决定三审流向'
  }
  if (status === 'THIRD_APPROVED_WAIT_OWNER_CONFIRM_SEND') {
    return isCurrentHandler ? '请向项目负责人发送外部审核确认' : '待三审老师发送外部审核确认'
  }
  if (status === 'WAIT_OWNER_EXTERNAL_AUDIT_CONFIRM') {
    return isCurrentHandler || isProjectLeader ? '请确认是否涉及外部审核' : '待项目负责人确认是否涉及外部审核'
  }
  if (status === 'WAIT_EXTERNAL_FIRST_REVIEW_SUBMIT') {
    return isCurrentHandler || isProjectLeader ? '请上传外审资料并提交外部一审复核' : '待项目负责人提交外部一审复核'
  }
  return ''
}

function preferredNodeForCurrentStatus() {
  if (flow.value?.can_route_legacy_print_return) return 'issue'
  if (flow.value?.contract_review_status === 'CONTRACT_REVIEWING' &&
      auth.user?.id === flow.value.contract_reviewer_id) return 'contractReview'
  return workflowPanel(flow.value?.current_work_order_status || '')
}

function syncActiveNodeFromWorkflowStatus() {
  const preferredNode = preferredNodeForCurrentStatus()
  if (!preferredNode) return
  if (availableNodes.value.some(node => node.key === preferredNode)) {
    activeNode.value = preferredNode
  }
}

function ensureVisibleActiveNode() {
  if (!visibleFlowNodes.value.some(node => node.key === activeNode.value)) {
    activeNode.value = visibleFlowNodes.value[0]?.key || availableNodes.value[0]?.key || 'basic'
  }
}

function syncActiveNodeFromTodoQuery() {
  const queryNode = entryPanel(todoPanelQuery.value, flow.value?.current_work_order_status || '')
  if (!queryNode) return

  const visibleNode = visibleFlowNodes.value.find(node => node.key === queryNode)
  if (visibleNode) {
    activeNode.value = visibleNode.key
    return
  }

  const availableNode = availableNodes.value.find(node => node.key === queryNode)
  if (availableNode) {
    activeNode.value = availableNode.key
  }
}

function onSelectNode(key: string) {
  activeNode.value = key
}

function goHome() {
  router.push('/dashboard')
}

async function loadWorkOrder() {
  if (flow.value?.current_work_order_id) {
    workOrderId.value = flow.value.current_work_order_id
    return
  }

  const data = await listWorkOrders()
  const item = data.items.find(w => w.project_id === projectId)
  if (item) {
    workOrderId.value = item.id
    return
  }

  if (!flow.value?.can_operate) {
    workOrderId.value = undefined
    return
  }

  try {
    const created = await createWorkOrder({ project_id: projectId })
    workOrderId.value = created.id
  } catch (error: any) {
    const detail = error?.response?.data?.detail
    if (error?.response?.status === 400 && typeof detail === 'string' && detail.includes('工单号')) {
      const refreshed = await listWorkOrders()
      workOrderId.value = refreshed.items.find(w => w.project_id === projectId)?.id
      return
    }
    throw error
  }
}

async function load() {
  try {
    await auth.ensureUserLoaded()
    const nextFlow = await getProjectFlow(projectId)
    const statusChanged = flow.value && flow.value.current_work_order_status !== nextFlow.current_work_order_status
    flow.value = nextFlow
    if (statusChanged) {
      const { todoPanel, todoLabel, fromTodo, ...query } = route.query
      await router.replace({ path: route.path, query })
    }
    await loadWorkOrder()
    syncActiveNodeFromWorkflowStatus()
    ensureVisibleActiveNode()
    syncActiveNodeFromTodoQuery()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '无权查看该项目')
  }
}

async function onPanelChanged() {
  await load()
}

function onPanelNavigate(key: string) {
  activeNode.value = key
}

async function deleteDuplicate() {
  duplicateDeleting.value = true
  try {
    await deleteDuplicateProject(projectId)
    ElMessage.success('重复项目已删除')
    router.push('/dashboard')
  } finally {
    duplicateDeleting.value = false
  }
}

watch(visibleFlowNodes, () => {
  ensureVisibleActiveNode()
  syncActiveNodeFromTodoQuery()
})
watch(() => route.query.todoPanel, syncActiveNodeFromTodoQuery)

onMounted(load)
</script>

<style scoped>
.project-flow-page {
  display: grid;
  gap: 18px;
}

.project-flow-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.project-flow-head h2,
.project-flow-head p {
  margin: 0;
}

.project-flow-head h2 {
  font-size: 20px;
  color: #153a63;
}

.project-flow-head p {
  margin-top: 6px;
  color: #64748b;
  font-size: 13px;
}

.project-flow-layout {
  align-items: flex-start;
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.panel-header-tip {
  color: #64748b;
  font-size: 12px;
}

.flow-nav-card,
.flow-main-card,
.flow-step-card {
  min-height: 280px;
}

.flow-nav-card {
  position: sticky;
  top: 0;
}

.flow-main-card {
  border-radius: 12px;
  box-shadow: 0 12px 28px rgba(15, 23, 42, 0.05);
}

.flow-step-card {
  position: sticky;
  top: 0;
  opacity: 0.94;
}

.todo-banner {
  margin-bottom: 16px;
}

.flow-nav-card :deep(.el-menu) {
  border-right: 0;
}

.flow-nav-card :deep(.el-menu-item) {
  height: 44px;
  margin: 6px 0;
  border-radius: 6px;
  color: #475569;
  font-weight: 600;
}

.flow-nav-card :deep(.el-menu-item.is-active) {
  color: var(--zq-primary);
  background: var(--zq-primary-soft);
}

.flow-step-card :deep(.el-card__body) {
  padding: 16px 12px;
}

.flow-step-card :deep(.el-step__title) {
  font-size: 13px;
  line-height: 1.3;
  color: #64748b;
}

.flow-step-card :deep(.el-step__head.is-process) {
  color: var(--zq-primary);
}

.flow-step-card :deep(.el-step__title.is-process) {
  color: #153a63;
  font-weight: 700;
}

.flow-step-card :deep(.el-step__head.is-finish) {
  color: #22c55e;
}

@media (max-width: 992px) {
  .project-flow-head,
  .panel-header {
    flex-direction: column;
    align-items: flex-start;
  }

  .flow-nav-card,
  .flow-step-card {
    position: static;
  }
}
</style>
