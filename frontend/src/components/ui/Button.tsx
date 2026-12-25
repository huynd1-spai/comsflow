import clsx from 'clsx'
import { Loader2 } from 'lucide-react'
import type { ButtonHTMLAttributes } from 'react'

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger'
const BASE = 'relative inline-flex items-center justify-center rounded-lg font-semibold transition disabled:cursor-not-allowed disabled:opacity-50'
const SIZES = { sm: 'min-h-8 px-3 py-1.5 text-[13px] max-md:min-h-10', md: 'min-h-10 px-4 py-2 text-sm max-md:min-h-11' }
const VARIANTS: Record<ButtonVariant, string> = {
  primary: 'bg-brand-600 text-white shadow-sm enabled:hover:bg-brand-800',
  secondary: 'border border-ink-200 bg-white text-ink-800 shadow-sm enabled:hover:bg-subtle enabled:hover:border-ink-300',
  ghost: 'text-ink-700 enabled:hover:bg-muted',
  danger: 'bg-danger text-white shadow-sm enabled:hover:bg-rose-700',
}

/** Classes only, for links that have to look like a button. */
export const buttonClass = (variant: ButtonVariant = 'primary', size: 'sm' | 'md' = 'md') =>
  clsx(BASE, 'gap-2', SIZES[size], VARIANTS[variant].replaceAll('enabled:', ''))

export function Button({ variant = 'primary', size = 'md', loading, className, children, disabled, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant; size?: 'sm' | 'md'; loading?: boolean }) {
  // A button used as a tab or on/off filter shows its state with a soft orange tint, so solid orange stays for actions.
  const selected = rest.role === 'tab' ? rest['aria-selected'] : rest['aria-pressed']
  const look = selected === undefined ? VARIANTS[variant]
    : selected === true || selected === 'true' ? 'border border-brand-200 bg-brand-50 text-brand-700'
    : 'border border-ink-200 bg-white text-ink-700 hover:bg-subtle'
  return (
    <button className={clsx(BASE, SIZES[size], look, className)} disabled={disabled || loading} aria-busy={loading || undefined} {...rest}>
      {/* The label stays in place (invisible) while loading, so the button keeps its size. */}
      <span className={clsx('inline-flex items-center justify-center gap-2', loading && 'invisible')}>{children}</span>
      {loading && <span className="absolute inset-0 grid place-items-center"><Loader2 className="h-4 w-4 animate-spin" aria-hidden /><span className="sr-only">Đang xử lý…</span></span>}
    </button>
  )
}
