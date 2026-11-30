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
/** Business days follow Vietnam time whatever the device is set to. */
export const TIME_ZONE = 'Asia/Ho_Chi_Minh'
const dayParts = new Intl.DateTimeFormat('en-CA', { timeZone: TIME_ZONE, year: 'numeric', month: '2-digit', day: '2-digit' })
export const todayIso = (): string => dayParts.format(new Date())
export const shiftIso = (iso: string, days: number): string => { const d = new Date(`${iso}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + days); return d.toISOString().slice(0, 10) }
export const monthStart = (iso: string = todayIso()): string => `${iso.slice(0, 7)}-01`
export const monthEnd = (iso: string = todayIso()): string => `${iso.slice(0, 7)}-${String(new Date(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)), 0).getDate()).padStart(2, '0')}`
const stamp = new Intl.DateTimeFormat('en-GB', { timeZone: TIME_ZONE, day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
/** dd/MM/yyyy HH:mm in Vietnam time. */
export const fmtStamp = (iso: string | null | undefined): string => {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : stamp.format(d).replace(',', '')
}
export const profitClass = (v: number): string => (v > 0 ? 'text-emerald-600' : v < 0 ? 'text-rose-600' : 'text-ink-500')
export const CHANNEL_LABEL: Record<string, string> = { tiktok: 'TikTok Shop', shopee: 'Shopee', retail: 'Bán lẻ', all: 'Tất cả kênh', global: 'Chung' }
