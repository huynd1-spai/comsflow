const vnd = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 0 })

/** 1234567 -> "1.234.567" (VND, no symbol). */
export const fmtNum = (v: number | null | undefined): string => (v == null || Number.isNaN(v) ? '—' : vnd.format(Math.round(v)))
export const fmtVnd = (v: number | null | undefined): string => (v == null || Number.isNaN(v) ? '—' : `${vnd.format(Math.round(v))} ₫`)
export const fmtPct = (v: number | null | undefined, digits = 1): string =>
  v == null || Number.isNaN(v) ? '—' : `${(v * 100).toFixed(digits).replace('.', ',')}%`
export const fmtDate = (iso: string | null | undefined): string => {
  if (!iso) return '—'
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  return m ? `${m[3]}/${m[2]}/${m[1]}` : iso
}
export const todayIso = (): string => new Date().toISOString().slice(0, 10)
export const monthStart = (d = new Date()): string => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`
export const monthEnd = (d = new Date()): string => {
  const e = new Date(d.getFullYear(), d.getMonth() + 1, 0)
  return `${e.getFullYear()}-${String(e.getMonth() + 1).padStart(2, '0')}-${String(e.getDate()).padStart(2, '0')}`
}
export const profitClass = (v: number): string => (v > 0 ? 'text-emerald-600' : v < 0 ? 'text-rose-600' : 'text-ink-500')
export const CHANNEL_LABEL: Record<string, string> = { tiktok: 'TikTok Shop', shopee: 'Shopee', retail: 'Bán lẻ', all: 'Tất cả kênh', global: 'Chung' }
