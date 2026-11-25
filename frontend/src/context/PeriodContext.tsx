import { createContext, useContext, useMemo, useState, type ReactNode } from 'react'
import { monthEnd, monthStart } from '../lib/format'

interface Period { from: string; to: string }
interface PeriodState extends Period { set: (p: Period) => void }
const KEY = 'comsflow.period'
const Ctx = createContext<PeriodState | null>(null)

function load(): Period {
  try {
    const raw = localStorage.getItem(KEY)
    if (raw) {
      const p = JSON.parse(raw) as Period
      if (/^\d{4}-\d{2}-\d{2}$/.test(p.from) && /^\d{4}-\d{2}-\d{2}$/.test(p.to)) return p
    }
  } catch { /* ignore */ }
  return { from: monthStart(), to: monthEnd() }
}

/** One period shared by every finance page, so channel filters and comparisons stay consistent. */
export function PeriodProvider({ children }: { children: ReactNode }) {
  const [p, setP] = useState<Period>(load)
  const value = useMemo<PeriodState>(() => ({
    ...p,
    set(next) {
      setP(next)
      try { localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* ignore */ }
    },
  }), [p])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function usePeriod(): PeriodState {
  const v = useContext(Ctx)
  if (!v) throw new Error('usePeriod outside PeriodProvider')
  return v
}
