import http from './http'

export interface WorkOrderItem {
  id: number
  work_order_no?: string
  project_id: number
  title?: string
  current_status: string
  returned_review_round?: 'FIRST' | 'SECOND' | 'THIRD' | null
  returned_reviewer_user_id?: number | null
  contract_reviewer_id?: number | null
  signer_one?: string | null
  signer_two?: string | null
  formal_report_count?: number | null
}

export async function listWorkOrders() {
  const { data } = await http.get('/work-orders')
  return data as { items: WorkOrderItem[] }
}

export async function createWorkOrder(payload: {
  work_order_no?: string
  project_id: number
  title?: string
  description?: string
}) {
  const { data } = await http.post('/work-orders', payload)
  return data as WorkOrderItem
}

export async function updateWorkOrder(workOrderId: number, payload: Partial<WorkOrderItem>) {
  const { data } = await http.patch(`/work-orders/${workOrderId}`, payload)
  return data as WorkOrderItem
}
