import { Check, ChevronDown, LogOut, Settings } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import { SETTINGS_PATH } from '../../lib/tab'
import { ROLE_LABEL, initialOf } from './account'
import { usePopover } from './usePopover'

const ITEM = 'flex min-h-10 w-full items-center gap-2.5 rounded-lg px-3 text-left text-sm font-medium text-ink-700 hover:bg-muted'

export function AccountMenu() {
  const { me, workspace, logout, selectWorkspace } = useAuth()
  const { open, setOpen, box } = usePopover()
  const name = me?.full_name || me?.email || 'Tài khoản'
  return (
    <div ref={box} className="relative">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={`Menu tài khoản của ${name}`} className="flex min-h-10 items-center gap-2 rounded-lg py-1 pl-1 pr-1 hover:bg-muted lg:pr-2">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-brand-100 text-sm font-semibold text-brand-800" aria-hidden>{initialOf(me)}</span>
        <span className="hidden max-w-40 text-left leading-tight lg:block">
          <span className="block truncate text-[13px] font-semibold text-ink-900">{name}</span>
          <span className="block truncate text-xs text-ink-500">{workspace ? ROLE_LABEL[workspace.role] ?? workspace.role : ''}</span>
        </span>
        <ChevronDown className="hidden h-4 w-4 text-ink-300 lg:block" aria-hidden />
      </button>
      {open && (
        <div className="absolute right-0 top-12 z-50 w-72 rounded-xl border border-ink-100 bg-white p-2 shadow-xl">
          <div className="border-b border-ink-100 px-3 pb-2.5 pt-1">
            <div className="truncate text-sm font-semibold text-ink-900">{name}</div>
            <div className="truncate text-xs text-ink-500">{me?.email}</div>
          </div>
          {me && me.workspaces.length > 1 && (
            <div className="border-b border-ink-100 py-2">
              <div className="px-3 pb-1 text-xs font-semibold text-ink-500">Workspace (chỉ đổi ở tab này)</div>
              {me.workspaces.map((w) => (
                <button key={w.id} type="button" aria-pressed={w.id === workspace?.id} onClick={() => { selectWorkspace(w.id); setOpen(false) }} className={ITEM}>
                  <span className="min-w-0 flex-1 truncate">{w.name}</span>{w.id === workspace?.id && <Check className="h-4 w-4 text-brand-700" aria-hidden />}
                </button>
              ))}
            </div>
          )}
          <div className="pt-2">
            <Link to={SETTINGS_PATH} onClick={() => setOpen(false)} className={ITEM}><Settings className="h-4 w-4 text-ink-500" aria-hidden />Cài đặt tài khoản</Link>
            <button type="button" onClick={logout} className={ITEM}><LogOut className="h-4 w-4 text-ink-500" aria-hidden />Đăng xuất (mọi tab)</button>
          </div>
        </div>
      )}
    </div>
  )
}
