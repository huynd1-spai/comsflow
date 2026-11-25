export interface ImportKind { id: string; label: string; channel: string; needs_period: boolean; needs_source_channel: boolean }

export interface ImportPreview {
  stage_id: string
  kind: string
  filename: string | null
  sheet: string
  headers: string[]
  sample: (string | number | null)[][]
  rows: number
  warnings: string[]
  needs: string[]
  duplicate_of: string | null
  overlaps: { from: string; to: string; upload_id: string | null }[]
}

export interface ImportRecordRow {
  id: string
  channel: string
  kind: string
  label: string
  filename: string
  sheet: string
  period_start: string | null
  period_end: string | null
  rows_total: number
  rows_new: number
  rows_updated: number
  warnings: string[]
  has_source_file: boolean
  created_at: string
}

export interface ImportList { imports: ImportRecordRow[]; pending_storage_cleanup: string[] }

export interface Coverage { days: number; covered: number; missing: string[] }
export type CoverageResponse = Record<string, Coverage>

export const NEEDS_LABEL: Record<string, string> = {
  period: 'kỳ báo cáo (từ ngày – đến ngày)',
  source_channel: 'kênh nguồn (TikTok hoặc Shopee)',
}

/** Queries that depend on imported data; invalidated after commit/delete. */
export const DATA_QUERY_KEYS = ['imports', 'overview', 'tiktok', 'shopee', 'alerts', 'reconcile', 'retail'] as const
