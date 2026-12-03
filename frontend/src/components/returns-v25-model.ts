// Payloads of /api/returns/v25/* (backend/app/routers/returns_v25*.py).
export interface V25Extras {
  case_id: string; customer_name: string | null; buyer_username: string | null; personal_masked: boolean
  delivery: { status: string; carrier: string; courier_name: string | null; courier_phone: string | null; branch_name: string; branch_phone: string | null; followup_at: string | null; claim_no: string; evidence_url: string; note: string; contact_id: string; revision: number }
  redelivery: { confirmed: boolean; confirmed_at: string | null; confirmed_by_name: string; delivered_at: string | null; source: string }
  refund: { check_status: string; manual_group: string; manual_reason: string; revision: number }
  v25_warehouse_status?: string; v25_processing_stage?: string
}
export interface V25Hub {
  eligible: boolean; status: string; received: boolean; redelivered: boolean; closed: boolean; mismatch: boolean; needs_followup: boolean; unassigned: boolean; overdue: boolean; due_today: boolean
  stage: string; stage_label: string; can_redeliver: boolean; status_options: string[]
}
export interface V25Refund {
  applicable: boolean; kind: string; kind_label: string; group: string; manual: { group: string; reason_code: string; reason_text: string; valid: boolean }
  source_reason: string; effective_reason: string; check: { code: string; checked: boolean; label: string; status_label: string }; revision: number; operation_id: string
}
export interface V25Case {
  id: string; number: string; order_channel: string; shop: string; order_number: string; workflow_label: string; carrier: string; tracking_codes: string[]; platform_status: string
  primary_state: string; state_label?: string; extras: V25Extras; hub: V25Hub; refund: V25Refund; report_date: { day: string; source: string; fallback: boolean; label: string }
}
export interface V25Audit { id: number; action: string; performed_by_name: string; performed_at: string | null }
export interface V25Detail extends V25Case { case: { id: string; number: string; state: string; state_label: string; version: number }; audit: V25Audit[] }
export interface V25List {
  total: number; page: number; page_size: number; items: V25Case[]; counts: Record<string, number>; metrics: Record<string, number>; carriers: string[]; statuses: string[]
  stages: { value: string; label: string }[]; personal_masked: boolean
}
export interface V25Contact { contact_id: string; carrier: string; courier_name: string | null; courier_phone: string | null; branch_name: string; branch_phone: string | null; contact_note: string; active: boolean; revision: number }
