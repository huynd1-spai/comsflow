import clsx from 'clsx'
import type { ReactNode } from 'react'

/** Underline tabs. Arrow keys are handled for every tab list by the app shell. */
export function Tabs<K extends string>({ value, onChange, tabs, label }: { value: K; onChange: (k: K) => void; tabs: [K, ReactNode][]; label?: string }) {
  return (
    <div role="tablist" aria-label={label} className="scroll-thin flex gap-1 overflow-x-auto overflow-y-hidden border-b border-ink-100">
      {tabs.map(([k, text]) => (
        <button key={k} type="button" role="tab" aria-selected={value === k} tabIndex={value === k ? 0 : -1} onClick={() => onChange(k)}
          className={clsx('-mb-px min-h-10 whitespace-nowrap border-b-2 px-3.5 text-sm font-semibold transition', value === k ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-900')}>
          {text}
        </button>
      ))}
    </div>
  )
}
