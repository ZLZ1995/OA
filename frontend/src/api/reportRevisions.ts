import http from './http'

export interface Recovery {
  total: number
  unissued: number | null
  recovered: number | null
  remaining: number
  disposition?: string
  approved_by?: string
  closed_reason?: string
}
export interface ReportRound {
  number: number
  issued: boolean
  paper_no: string
  archived_at?: string
  issued_at?: string
  copies?: number
  printer?: string
  feedback?: string
  changes?: string
  evidence_file_id?: number
  recovery?: Recovery
  signers: string[]
  reviews: { stage: string, action: string, by: string, text?: string, at: string }[]
  files: { id: number, name: string, stage: string, category: string }[]
  mailing: { receiver?: string, express?: string, at: string, status: string }[]
  events: { action: string, text?: string, by: string, at: string }[]
}
export interface RevisionHistory {
  round_no: number
  items: ReportRound[]
  leader: boolean
  can_start: boolean
  can_approve: boolean
}
export async function loadRevisions(id: number) {
  return (await http.get<RevisionHistory>(`/report-revisions/${id}`)).data
}
export function startRevision(id: number, payload: { from_round: number, feedback: string, changes: string, evidence_file_id?: number }) {
  return http.post(`/report-revisions/${id}`, payload)
}
export function saveRecovery(id: number, number: number, payload: { unissued: number, recovered: number, close_reason?: string }) {
  return http.put(`/report-revisions/${id}/${number}/recovery`, payload)
}
export function approveDisposition(id: number, number: number, payload: { unissued: number, recovered: number, disposition: string }) {
  return http.put(`/report-revisions/${id}/${number}/disposition`, payload)
}
