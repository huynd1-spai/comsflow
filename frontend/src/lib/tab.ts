import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'
import { moduleOfPath } from './apps'
import type { ModuleId } from './types'

/**
 * Which app this browser tab belongs to. The first module visited in a tab owns it; visiting another module from inside it
 * is a "linked" page: the sidebar stays on the owning app and offers a way back to where the user came from.
 * Stored in sessionStorage so it is per tab and survives a reload. Account settings keep the tab's app.
 */
interface TabState { app: ModuleId; back: string }
const KEY = 'comsflow.tab'
export const SETTINGS_PATH = '/settings'

function load(): TabState | null {
  try {
    const v = JSON.parse(sessionStorage.getItem(KEY) ?? 'null') as TabState | null
    return v && v.app && typeof v.back === 'string' ? v : null
  } catch { return null }
}

export function useTabApp(): { app: ModuleId | ''; page: ModuleId | ''; linked: boolean; back: string } {
  const { pathname, search } = useLocation()
  const page = moduleOfPath(pathname)
  const saved = load()
  const settings = pathname === SETTINGS_PATH
  const app = page ? (saved?.app ?? page) : settings ? (saved?.app ?? '') : ''
  const linked = !!page && app !== page
  const back = linked || (settings && saved) ? saved!.back : pathname + search

  useEffect(() => {
    try {
      if (!page) { if (!settings) sessionStorage.removeItem(KEY) }
      else if (!linked) sessionStorage.setItem(KEY, JSON.stringify({ app: page, back: pathname + search }))
    } catch { /* storage blocked: the sidebar then simply follows the current page */ }
  }, [page, linked, settings, pathname, search])

  return { app, page, linked, back }
}
