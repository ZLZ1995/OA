import assert from 'node:assert/strict'
import test from 'node:test'
import type { ProjectFlowData } from '@/api/projectFlow'
import { canReviewSignoff } from './signoffAccess'

test('签发按钮对兼任审核老师的项目首席和管理员可用', () => {
  const flow = {
    project: { undertaking_unit: '中勤' },
    current_work_order_status: 'SIGNOFF_REVIEWING',
    chief_appraiser_user_id: 11,
  } as ProjectFlowData
  assert.equal(canReviewSignoff(flow, ['THIRD_REVIEWER', 'CHIEF_APPRAISER_ZQ'], 11), true)
  assert.equal(canReviewSignoff(flow, ['ADMIN'], 2), true)
  assert.equal(canReviewSignoff(flow, ['CHIEF_APPRAISER_ZQ'], 12), false)
  assert.equal(canReviewSignoff(flow, ['CHIEF_APPRAISER_ZLGJ'], 11), false)
  flow.current_work_order_status = 'PRINTROOM_PROCESSING'
  assert.equal(canReviewSignoff(flow, ['ADMIN'], 2), false)
})
