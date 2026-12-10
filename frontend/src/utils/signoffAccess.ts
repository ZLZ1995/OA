import type { ProjectFlowData } from '@/api/projectFlow'

export function canReviewSignoff(flow: ProjectFlowData | null | undefined, roles: string[], userId?: number) {
  if (!flow || flow.current_work_order_status !== 'SIGNOFF_REVIEWING' || !userId) return false
  if (roles.includes('ADMIN')) return true
  if (flow.chief_appraiser_user_id && flow.chief_appraiser_user_id !== userId) return false
  const unit = flow.project.undertaking_unit.trim()
  return (unit === '中勤' && roles.includes('CHIEF_APPRAISER_ZQ')) ||
    (unit === '中立国际' && roles.includes('CHIEF_APPRAISER_ZLGJ'))
}
