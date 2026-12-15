// Samples, standards, QC, defect cases and dashboard: API payload types and labels.
// Shapes mirror backend/app/services/production_{samples,standards,qc,defects,dashboard}.py.
import type { Tone } from './production-model'

export interface FileInfo {
  id: string; kind: string; color: string; note: string; name: string; mime: string; sha256: string; size: number; business_date: string
  by: string; at: string | null; url: string
}

export const SAMPLE_STATUSES = ['Ý tưởng', 'Đang làm mẫu', 'Chỉnh sửa mẫu', 'Nghiệm thu mẫu', 'Chốt sản xuất'] as const
export const SAMPLE_TONE: Record<string, Tone> = { 'Ý tưởng': 'gray', 'Đang làm mẫu': 'blue', 'Chỉnh sửa mẫu': 'amber', 'Nghiệm thu mẫu': 'brand', 'Chốt sản xuất': 'green' }
export const SAMPLE_FILE_KINDS: Record<string, string> = { reference: 'Ảnh chuẩn', actual: 'Ảnh thực tế bản mẫu', measure_guide: 'Ảnh hướng dẫn đo', techpack: 'Tech pack' }

export interface SizeSpec { nominal: string | null; minus: string | null; plus: string | null }
export interface Measurement { code: string; name: string; method: string; unit: string; mode: string; colors: string[]; guide_file_id: string | null; required: boolean; sizes: Record<string, SizeSpec> }
export interface CheckItem { code: string; text: string; category: string; required: boolean }
export interface CheckAnswer { code: string; result: string; note: string }
export interface SampleContent {
  material: string; composition: string; weight: string; color_notes: string; print_position: string; stitching: string; trims: string; acceptance: string
  colors: string[]; sizes: string[]; measurements: Measurement[]; checklist: CheckItem[]; sample_check: CheckAnswer[]
}
export const SPEC_FIELDS: [keyof SampleContent & ('material' | 'composition' | 'weight' | 'color_notes' | 'print_position' | 'stitching' | 'trims' | 'acceptance'), string][] = [
  ['material', 'Chất liệu (bắt buộc khi chốt)'], ['composition', 'Thành phần'], ['weight', 'Định lượng'], ['color_notes', 'Màu / phối'],
  ['print_position', 'Vị trí in'], ['stitching', 'Đường may'], ['trims', 'Phụ liệu'], ['acceptance', 'Tiêu chí nghiệm thu']]

export interface Gap { field: string; message: string }
export interface SnapshotMeasurement { code: string; name: string; method: string; unit: string; mode: string; colors: string[]; required: boolean; sizes: Record<string, { nominal: string; minus: string; plus: string; lower: string; upper: string }> }
export interface Snapshot { measurements?: SnapshotMeasurement[]; checklist?: CheckItem[]; material?: string; acceptance?: string; scope?: { colors: string[]; sizes: string[] } }
export interface SampleVersion {
  id: string; seq: number; label: string; state: 'draft' | 'approved'; version: number; content: SampleContent; files: FileInfo[]
  approval_gaps: Gap[]; review_gaps: Gap[]; snapshot: Snapshot | null; snapshot_hash: string; approved_by: string; approved_at: string | null
  change_reason: string; effective: boolean
}
export interface SampleHeader {
  id: string; code: string; temp_code: string; product_code: string; name: string; category: string; goods_type: string | null; season: string
  owner_name: string; workshop: string; due_date: string | null; status: string; status_age_days: number; revision_rounds: number; version: number
  effective_version_id: string | null
}
export interface SampleListItem extends SampleHeader { working_seq: number | null; effective_seq: number | null; photo_url: string | null; orders: { id: string; code: string }[] }
export interface SampleList { items: SampleListItem[]; total: number; page: number; page_size: number; counts: Record<string, number>; owners: string[] }
export interface SampleDetail extends SampleHeader {
  versions: SampleVersion[]
  reviews: { id: number; version_id: string; round: number; decision: string; failed_points: string[]; note: string; requested_by: string; evidence_ids: string[]; actor: string; at: string }[]
  market_notes: { id: number; source: string; observed_on: string; confidence: string; competitor: string; channel: string; link: string; price: number | null; observed_sold: number | null; audience: string; comment: string; by: string }[]
  internal_sales: { period_start: string | null; period_end: string | null; total: number; note: string; rows: { color: string; size: string; qty: number; r2: number; r7: number; signal: string }[] }
  orders: { id: string; code: string; supplier: string; versions: string[] }[]
  history: EventRow[]
}
export interface EventRow { id: number; action: string; actor: string; reason: string; at: string }

export interface StandardRef { type: string; id: string; hash: string; label: string; origin: string }
export interface Source {
  id: string | null; receipt_line_id: number | null; unmatched_id: string | null; receipt_id: string | null; receipt_number: string
  order_id: string | null; order_code: string; sku: string; color: string; size: string; qty: number; supplier: string; date: string; received_at: string
  origin: string; case_id: string | null; standard: StandardRef | null; state: 'pending' | 'blocked' | 'legacy' | 'done'
  pending_first: number; blocked: number; accepted: number; rework_open: number; reqc: number; rejected: number
}
export interface SourceList { items: Source[]; total: number; units_by_state: Record<string, number>; suppliers: string[] }
export const SOURCE_STATE: Record<string, { label: string; tone: Tone }> = {
  pending: { label: 'Chờ QC', tone: 'brand' }, blocked: { label: 'Chưa có mẫu chuẩn (treo)', tone: 'amber' },
  legacy: { label: 'Hàng cũ chưa đánh giá', tone: 'purple' }, done: { label: 'Đã kiểm xong', tone: 'green' },
}

export const DISPOSITION_LABEL: Record<string, string> = { accept: 'Đạt', rework: 'Cần sửa', reject: 'Loại / hỏng' }
export interface Disposition { disposition: string; qty: number; defect_codes: string[]; severity: string; note: string }
export interface QcLine { source_id: string; checked_qty: number; dispositions: Disposition[] }
export interface Override { reason: string; evidence_id: string }
export interface QcMeasure { sample_no: number; code: string; size: string; value: string; unit: string; override: Override | null }
export interface QcAnswer { code: string; result: string; note: string; override: Override | null }
export interface QcContent { lines: QcLine[]; measurements: QcMeasure[]; checklist: QcAnswer[]; note: string }
export interface BatchSummary {
  id: string; code: string; state: 'draft' | 'submitted' | 'approved'; round: 'first' | 're_qc'; case_id: string | null; sku: string; color: string
  size: string; supplier: string; version: number; checked: number; accept: number | null; rework: number | null; reject: number | null
  created_by: string; submitted_by: string; approved_by: string; approved_at: string | null
}
export const BATCH_STATE: Record<string, { label: string; tone: Tone }> = { draft: { label: 'Đang kiểm', tone: 'gray' }, submitted: { label: 'Chờ duyệt kết quả', tone: 'brand' }, approved: { label: 'Đã duyệt', tone: 'green' } }
export interface BatchDetail extends BatchSummary {
  content: QcContent & { source_ids: string[] }; sources: Source[]; available: Record<string, number>
  standard: { label: string; hash: string; snapshot: Snapshot; files: FileInfo[] }
  files: FileInfo[]; file_kinds: Record<string, string>; missing: string[]; cases: { id: string; code: string; qty: number; origin: string }[]
  dispositions: (Disposition & { source_id: string })[]; history: EventRow[]
  result?: { stock?: StockPosting } | null
}
/** What approving a QC batch did to the shared stock ledger (setting "Nhập kho khi duyệt QC"). */
export interface StockPosting { posted: boolean; qty: number; warehouse_id: number | null; warehouse_name: string; movements: number; reason: string }
export interface Criteria { version: number; severities: string[]; defect_codes: { code: string; name: string; active: boolean }[] }

export const CASE_STATUS: Record<string, { label: string; tone: Tone }> = {
  OPEN: { label: 'Mới ghi nhận', tone: 'amber' }, PLAN_APPROVED: { label: 'Đã duyệt phương án', tone: 'blue' }, IN_ACTION: { label: 'Đang xử lý', tone: 'brand' },
  AWAIT_REQC: { label: 'Chờ tái QC', tone: 'brand' }, RESOLVED: { label: 'Đã giải quyết', tone: 'green' }, CLOSED: { label: 'Đã đóng', tone: 'gray' },
}
export interface CaseRow {
  id: string; code: string; parent: string; supplier: string; order_id: string | null; order_code: string; receipt_number: string; sku: string
  color: string; size: string; standard: string; qc_code: string; defect_codes: string[]; severity: string; initial: number; open: number; held: number
  workshop: number; reqc: number; rejected_pending: number; accepted: number; rejected: number; split: number; replacement_approved: number
  replacement_delivered: number; plan: string; plan_label: string; location: string; assignee: string; due_date: string | null; overdue: boolean
  status: string; age_days: number; version: number
}
export interface CaseList { items: CaseRow[]; open_units: number; options: Record<'supplier' | 'sku' | 'standard' | 'assignee' | 'severity', string[]> }
export interface CaseDetail extends CaseRow {
  defect_names: string[]; source: Source; qc_batch: BatchDetail; reinspections: BatchSummary[]; files: FileInfo[]; file_kinds: Record<string, string>
  plans: Record<string, string>; bucket_labels: Record<string, string>; children: { id: string; code: string; initial: number; open: number }[]
  actions: { id: number; action: string; qty: number; moves: [string, string, number][]; reason: string; document_ref: string; date: string; due_date: string | null; actor: string; at: string; file_ids: string[]; executor?: { id: string; name: string } | null }[]
  /** Active suppliers that may carry out send-repair / return / scrap. */
  executors: { id: string; name: string }[]
}
export const ACTION_LABEL: Record<string, string> = {
  propose_plan: 'Đề xuất phương án', approve_plan: 'Duyệt phương án', assign: 'Phân công / vị trí', send_repair: 'Gửi sửa', rework_return: 'Nhận lại hàng sửa',
  return_goods: 'Hoàn trả xưởng', scrap: 'Loại bỏ (biên bản)', accept_loss: 'Chấp nhận mất / thiếu', split: 'Tách case', approve_replacement: 'Duyệt giao bù',
  replacement_approve: 'Duyệt giao bù', replacement_cancel: 'Bỏ phần giao bù', cancel_replacement: 'Bỏ phần giao bù', replacement_delivery: 'Nhận hàng giao bù (mới)',
  reqc_result: 'Kết quả tái QC', close: 'Đóng case', reopen: 'Mở lại case',
}

export interface Metric {
  key: string; label: string; unit: string; value: number | null; numerator: number; denominator: number | null; basis: string; note: string
  date_axis: string; excluded: { count: number; reasons: Record<string, number> }; rows: number
}
export interface DashboardData {
  cutoff: string; basis: string; basis_label: string; metrics: Metric[]; defect_codes: { code: string; units: number }[]
  suppliers: { supplier: string; otd_pct: number | null; otd_due_qty: number; fpy_pct: number | null; checked: number; open_defects: number; oldest_rework_days: number | null }[]
  alerts: { code: string; severity: 'danger' | 'warning'; count: number; message: string; link: string }[]
  samples: Record<string, number>; note: string
  options: { suppliers: string[]; skus: string[]; colors: string[]; sizes?: string[]; statuses: string[]; orders?: { id: string; code: string; supplier: string; stage: string }[] }
}
export interface DrillRow { supplier: string; order_id: string | null; order_code: string; sku: string; color: string; size: string; receipt_number: string; qc_code: string; case_code: string; case_id?: string; date: string; note: string; flag?: '' | 'legacy_unassessed'; qty: number; base: number | null }

export interface ClosingCheck {
  totals: Record<string, number>; blockers: string[]; needs: { accept_shortage: boolean; accept_excess: boolean; accept_unassessed: boolean }
  lines: { line_id: number; sku: string; color: string; size: string; ordered: number; received: number; accepted: number; shortage_physical: number; shortage_quality: number; excess: number; open_defects: number }[]
}
export interface OrderStandards {
  ready: boolean; version: number
  lines: { line_id: number; sku: string; color: string; size: string; qty: number; chosen: string | null; resolved: string | null; resolved_label: string; how: string; problem: string; options: { version_id: string; label: string; effective: boolean }[] }[]
}
/** One promised version of a line's delivery schedule (order detail `schedule_history`). version 1 is the baseline OTD is measured against. */
export interface ScheduleVersion {
  version: number; is_baseline: boolean; is_current: boolean; at: string; by: string; by_id: string | null; reason: string; total_qty: number; last_due_date: string
  batches: { batch_no: number; qty: number; due_at: string; due_date: string; owner: string }[]
}
export interface ScheduleHistoryLine { line_id: number; sku: string; color: string; size: string; changes: number; slip_days: number; versions: ScheduleVersion[] }
export interface Batch { id: string; line_id: number; kind: 'original' | 'replacement'; baseline: number; batch_no: number; qty: number; due_date: string; due_at: string; assigned: number; on_time: number; waiting: number; state: string; owner: string; reason: string; approved_by: string }

export interface PermissionsPage {
  capabilities: Record<string, string>; mine: string[]; can_edit: boolean
  members: { user_id: string; email: string; name: string; role: string; can_read: boolean; custom: boolean; version: number; capabilities: string[]; defaults: string[] }[]
}
