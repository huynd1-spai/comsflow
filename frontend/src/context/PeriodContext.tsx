import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { monthEnd, monthStart } from '../lib/format'

interface Period { from: string; to: string }
interface PeriodState extends Period { set: (p: Period) => void }
const KEY = 'comsflow.period'
const Ctx = createContext<PeriodState | null>(null)
const UsageCtx = createContext<{ count: number; add: (n: number) => void } | null>(null)

const ISO = /^\d{4}-\d{2}-\d{2}$/

function load(): Period {
  // A link from the dashboard carries its period, so the list it opens counts the same days.
  const q = new URLSearchParams(window.location.search)
  const a = q.get('from') ?? '', b = q.get('to') ?? ''
  if (ISO.test(a) && ISO.test(b)) return { from: a, to: b }
  try {
    const raw = localStorage.getItem(KEY)
    if (raw) {
      const p = JSON.parse(raw) as Period
      if (ISO.test(p.from) && ISO.test(p.to)) return p
    }
  } catch { /* ignore */ }
  return { from: monthStart(), to: monthEnd() }
}

/** One period shared by every report screen, so channel filters and comparisons stay consistent. */
export function PeriodProvider({ children }: { children: ReactNode }) {
  const [p, setP] = useState<Period>(load)
  const [count, setCount] = useState(0)
  const value = useMemo<PeriodState>(() => ({
    ...p,
    set(next) {
      setP(next)
      try { localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* ignore */ }
    },
  }), [p])
  const usage = useMemo(() => ({ count, add: (n: number) => setCount((c) => c + n) }), [count])
  return <Ctx.Provider value={value}><UsageCtx.Provider value={usage}>{children}</UsageCtx.Provider></Ctx.Provider>
}

/** The period without announcing it: for the picker itself. */
export function usePeriodState(): PeriodState {
  const v = useContext(Ctx)
  if (!v) throw new Error('usePeriod outside PeriodProvider')
  return v
}

/** Screens that read the period call this; the page header then shows the period filter. */
export function usePeriod(): PeriodState {
  const add = useContext(UsageCtx)?.add
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { add?.(1); return () => add?.(-1) }, [])
  return usePeriodState()
}

export const usePeriodInUse = (): boolean => (useContext(UsageCtx)?.count ?? 0) > 0
