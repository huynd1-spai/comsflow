import type { ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import { moduleById, navItemOf } from '../../lib/apps'
import { SETTINGS_PATH, useTabApp } from '../../lib/tab'
import mark from '../../assets/comsflow-mark.png'
import { AccountMenu } from './AccountMenu'
import { CommandSearch } from './CommandSearch'
import { Notifications } from './Notifications'

export function Topbar({ menuButton }: { menuButton: ReactNode }) {
  const { workspace } = useAuth()
  const { pathname } = useLocation()
  const { app, page, linked } = useTabApp()
  const pageModule = moduleById(page)
  const leaf = pathname === SETTINGS_PATH ? 'Cài đặt' : pageModule ? navItemOf(pathname)?.label : 'Dashboard tổng quan'
  const root = pageModule?.label ?? workspace?.name ?? 'Workspace'
  return (
    <header className="flex h-16 shrink-0 items-center gap-3 border-b border-ink-100 bg-white px-3 md:px-6 2xl:px-8">
      {menuButton}
      <img src={mark} alt="COMS-FLOW" className="h-8 w-8 object-contain sm:hidden" />
      <nav aria-label="Vị trí hiện tại" className="min-w-0 flex-1 max-sm:invisible">
        <ol className="flex min-w-0 items-center gap-2 text-sm">
          <li className="hidden min-w-0 truncate text-ink-500 md:block">{pageModule ? <Link to={pageModule.to} className="hover:text-ink-900">{root}</Link> : root}</li>
          <li className="hidden text-ink-500 md:block" aria-hidden>/</li>
          <li className="min-w-0 truncate font-semibold text-ink-900" aria-current="page">{leaf ?? pageModule?.label}</li>
          {linked && <li className="hidden shrink-0 rounded-md bg-brand-50 px-2 py-0.5 text-xs font-semibold text-brand-700 lg:block">Liên kết từ {moduleById(app)?.short}</li>}
        </ol>
      </nav>
      <div className="flex shrink-0 items-center gap-1 md:gap-2">
        <CommandSearch />
        <Notifications />
        <AccountMenu />
      </div>
    </header>
  )
}
