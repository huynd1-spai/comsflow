import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Menu } from 'lucide-react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import { moduleById, navItemOf } from '../../lib/apps'
import { SETTINGS_PATH, useTabApp } from '../../lib/tab'
import { useDialogFocus } from '../ui'
import { Sidebar } from './Sidebar'
import { Topbar } from './Topbar'

/** Arrow / Home / End keys on any tab list in the app: move to the tab and select it. */
export function useTabListKeys() {
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const tab = (e.target as HTMLElement).closest?.('[role="tab"]')
      const list = tab?.closest('[role="tablist"]')
      if (!tab || !list || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return
      const tabs = [...list.querySelectorAll<HTMLElement>('[role="tab"]:not([disabled])')]
      const at = tabs.indexOf(tab as HTMLElement)
      const next = e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : (at + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length
      e.preventDefault()
      tabs[next].focus()
      tabs[next].click()
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])
}

/** Sidebar (fixed from 1280px, a drawer below that), header, and the scrolling content area. */
export default function AppShell() {
  const { workspace } = useAuth()
  const loc = useLocation()
  const { page } = useTabApp()
  const [menu, setMenu] = useState(false)
  const drawer = useRef<HTMLDivElement>(null)
  const main = useRef<HTMLElement>(null)
  useDialogFocus(menu, drawer, () => setMenu(false))
  useTabListKeys()

  const current = navItemOf(loc.pathname)
  const pageModule = moduleById(page)
  // Each module lives in its own tab, so the tab title has to say which one it is.
  useEffect(() => {
    const parts = pageModule ? [current?.label, pageModule.short] : loc.pathname === SETTINGS_PATH ? ['Cài đặt'] : []
    document.title = [...parts, 'COMS-FLOW'].filter(Boolean).join(' · ')
  }, [pageModule, current?.label, loc.pathname])
  useEffect(() => { main.current?.scrollTo({ top: 0 }); setMenu(false) }, [loc.pathname])

  // Growing back to desktop closes the drawer, so it does not keep the focus trap.
  useEffect(() => {
    const wide = window.matchMedia('(min-width: 1280px)')
    const change = () => { if (wide.matches) setMenu(false) }
    wide.addEventListener('change', change)
    return () => wide.removeEventListener('change', change)
  }, [])

  return (
    <div className="flex h-full">
      <a href="#content" className="sr-only z-[90] rounded-lg bg-white px-4 py-2 font-semibold text-brand-700 shadow-md focus:not-sr-only focus:fixed focus:left-3 focus:top-3">Bỏ qua menu, tới nội dung</a>
      <div ref={drawer} tabIndex={-1} className="outline-none xl:flex"><Sidebar open={menu} onClose={() => setMenu(false)} /></div>
      {menu && <div className="fixed inset-0 z-40 bg-ink-900/45 xl:hidden" onClick={() => setMenu(false)} aria-hidden />}
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar menuButton={<button type="button" className="grid h-10 w-10 shrink-0 place-items-center rounded-lg border border-ink-200 bg-white text-ink-700 xl:hidden" onClick={() => setMenu(true)} aria-label="Mở menu" aria-expanded={menu} aria-controls="app-sidebar"><Menu className="h-5 w-5" /></button>} />
        <LinkedBack />
        {/* Remount on workspace change so no screen keeps the previous workspace's data. */}
        <main ref={main} id="content" tabIndex={-1} className="flex-1 overflow-y-auto p-4 outline-none md:p-6 2xl:p-8"><div key={workspace?.id ?? ''} className="mx-auto w-full max-w-[1600px]"><Outlet /></div></main>
      </div>
    </div>
  )
}

/** Below desktop width the sidebar is hidden, so the way back from a linked page stays on screen. */
function LinkedBack() {
  const { app, linked, back } = useTabApp()
  if (!linked) return null
  return (
    <div className="border-b border-brand-200 bg-brand-50 px-4 py-2 xl:hidden">
      <Link to={back} className="inline-flex min-h-9 items-center gap-2 text-[13px] font-semibold text-brand-700"><ArrowLeft className="h-4 w-4" aria-hidden />Quay lại {navItemOf(back.split('?')[0])?.label ?? moduleById(app)?.short}</Link>
    </div>
  )
}
