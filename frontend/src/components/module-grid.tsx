import clsx from 'clsx'
import { ArrowUpRight, Lock, Star } from 'lucide-react'
import { canOpen, type AppModule } from '../lib/apps'
import { session } from '../lib/api'
import { useAuth } from '../context/AuthContext'
import { categoryOf, usePinned, useRecent } from '../lib/hub'

/** Module launcher cards. Every module opens in its own tab, starting on the workspace selected here. */
export function ModuleGrid({ modules }: { modules: AppModule[] }) {
  const { workspace } = useAuth()
  const { pinned, toggle } = usePinned()
  const { touch } = useRecent()
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
      {modules.map((m) => {
        const c = categoryOf(m.id)
        const Icon = m.icon
        const ok = canOpen(m.id, workspace)
        const starred = pinned.includes(m.id)
        return (
          <div key={m.id} className={clsx('flex flex-col rounded-xl border border-ink-100 bg-white p-5 shadow-sm transition', ok ? 'hover:border-brand-500 hover:shadow-md' : 'bg-subtle')}>
            <div className="flex items-start justify-between gap-3">
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg" style={{ background: c?.bg, color: c?.tone }}><Icon className="h-5 w-5" strokeWidth={1.75} aria-hidden /></span>
              <button type="button" onClick={() => toggle(m.id)} aria-pressed={starred} aria-label={starred ? `Bỏ ghim ${m.label}` : `Ghim ${m.label}`} className={clsx('grid h-9 w-9 place-items-center rounded-lg transition', starred ? 'text-brand-500 hover:bg-brand-50' : 'text-ink-500 hover:bg-muted hover:text-ink-900')}>
                <Star className="h-4 w-4" fill={starred ? 'currentColor' : 'none'} aria-hidden />
              </button>
            </div>
            <h3 className="mt-3 text-base font-semibold leading-snug text-ink-900">{m.label}</h3>
            <p className="mt-1 flex-1 text-[13px] text-ink-500">{m.desc}</p>
            <div className="mt-4 flex min-h-9 items-center justify-between gap-2 border-t border-ink-100 pt-3">
              <span className="truncate text-xs text-ink-500">{c?.label}</span>
              {ok ? (
                <a href={m.to} target="_blank" rel="noopener" onClick={() => { session.workspace = workspace?.id ?? null; touch(m.id) }} className="inline-flex min-h-8 shrink-0 items-center gap-1 text-[13px] font-semibold text-brand-700 hover:underline" aria-label={`Mở ${m.label} ở tab mới`}>Mở phân hệ <ArrowUpRight className="h-4 w-4" aria-hidden /></a>
              ) : (
                <span className="inline-flex shrink-0 items-center gap-1.5 text-xs font-medium text-ink-500"><Lock className="h-3.5 w-3.5" aria-hidden />Cần quyền cao hơn</span>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}
