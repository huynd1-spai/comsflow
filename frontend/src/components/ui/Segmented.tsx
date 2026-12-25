import clsx from 'clsx'
import type { ReactNode } from 'react'

/** A short set of choices shown side by side; use it instead of a dropdown when there are only a few. */
export function Segmented<K extends string>({ value, onChange, options, label, className }:
  { value: K; onChange: (k: K) => void; options: [K, ReactNode][]; label: string; className?: string }) {
  return (
    <div role="group" aria-label={label} className={clsx('scroll-thin inline-flex max-w-full gap-0.5 overflow-x-auto rounded-[10px] bg-muted p-[3px] max-md:[scrollbar-width:none]', className)}>
      {options.map(([k, text]) => (
        <button key={k} type="button" aria-pressed={value === k} onClick={() => onChange(k)}
          className={clsx('flex min-h-[34px] items-center gap-1.5 whitespace-nowrap rounded-lg px-3 text-[13.5px] transition max-md:min-h-[38px]',
            value === k ? 'bg-white font-semibold text-ink-900 shadow-sm' : 'font-medium text-ink-700 hover:text-ink-900')}>
          {text}
        </button>
      ))}
    </div>
  )
}
