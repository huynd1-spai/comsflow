import { useCallback, useEffect, useState } from 'react'

/** Sidebar "Danh mục" groups of the 8 ERP modules (same idea as the COMS-FLOW App Hub). Edit here to regroup. */
export interface Category { id: string; label: string; modules: string[]; tone: string; bg: string }

export const CATEGORIES: Category[] = [
  { id: 'warehouse', label: 'Kho vận', modules: ['wms', 'returns', 'production'], tone: '#c2540a', bg: '#fff1e6' },
  { id: 'sales', label: 'Bán hàng & Đối tác', modules: ['orders', 'marketing'], tone: '#1d5fbf', bg: '#eaf2fd' },
  { id: 'finance', label: 'Tài chính', modules: ['finance'], tone: '#067647', bg: '#e8f6ee' },
  { id: 'admin', label: 'Dữ liệu & Quản trị', modules: ['master', 'bi'], tone: '#475467', bg: '#eff1f5' },
]

export const categoryOf = (moduleId: string): Category | undefined => CATEGORIES.find((c) => c.modules.includes(moduleId))

const PIN_KEY = 'comsflow.erp.pinned.v1'
const RECENT_KEY = 'comsflow.erp.recent.v1'
const EVT = 'comsflow:hub'

function read<T>(key: string, fallback: T): T {
  try { const v = JSON.parse(localStorage.getItem(key) ?? 'null'); return (v ?? fallback) as T } catch { return fallback }
}
function write(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* private mode / blocked storage: keep working without persistence */ }
  window.dispatchEvent(new Event(EVT))
}

function useStored<T>(key: string, fallback: T): [T, (v: T) => void] {
  const [val, setVal] = useState<T>(() => read(key, fallback))
  useEffect(() => {
    const sync = () => setVal(read(key, fallback))
    window.addEventListener(EVT, sync)
    window.addEventListener('storage', sync)
    return () => { window.removeEventListener(EVT, sync); window.removeEventListener('storage', sync) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return [val, (v: T) => write(key, v)]
}

export function usePinned() {
  const [pinned, setPinned] = useStored<string[]>(PIN_KEY, [])
  const toggle = useCallback((id: string) => setPinned(pinned.includes(id) ? pinned.filter((x) => x !== id) : [...pinned, id]), [pinned, setPinned])
  return { pinned, toggle }
}

export interface RecentItem { id: string; at: number }
export function useRecent() {
  const [recent, setRecent] = useStored<RecentItem[]>(RECENT_KEY, [])
  const touch = useCallback((id: string) => setRecent([{ id, at: Date.now() }, ...recent.filter((r) => r.id !== id)].slice(0, 7)), [recent, setRecent])
  return { recent, touch }
}

export function timeLabel(at: number): string {
  const d = Date.now() - at
  if (d < 60_000) return 'Vừa truy cập'
  if (d < 3_600_000) return `${Math.floor(d / 60_000)} phút trước`
  if (d < 86_400_000) return `${Math.floor(d / 3_600_000)} giờ trước`
  return new Date(at).toLocaleDateString('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric' })
}
