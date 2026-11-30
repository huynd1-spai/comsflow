import { useSyncExternalStore } from 'react'

/** Per-device display preferences. */
export const PAGE_SIZES = [10, 20, 50, 100] as const
const KEY = 'comsflow.pageSize'
const listeners = new Set<() => void>()

function read(): number {
  try { const n = Number(localStorage.getItem(KEY)); return (PAGE_SIZES as readonly number[]).includes(n) ? n : 20 } catch { return 20 }
}
let current = read()

export function setPageSizePref(n: number) {
  current = n
  try { localStorage.setItem(KEY, String(n)) } catch { /* storage blocked: keep it for this visit */ }
  listeners.forEach((l) => l())
}

export function usePageSize(): [number, (n: number) => void] {
  const value = useSyncExternalStore((l) => { listeners.add(l); return () => { listeners.delete(l) } }, () => current)
  return [value, setPageSizePref]
}
