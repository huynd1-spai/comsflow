import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'

/**
 * Search, filters and page of a list screen. They live in the address bar and are remembered per screen for this tab,
 * so opening a detail page and coming back shows the same list. A link that carries any of these keys wins over memory.
 */
export function useListState<K extends string>(defaults: Record<K, string>): [Record<K, string>, (patch: Partial<Record<K, string>>) => void] {
  const { pathname } = useLocation()
  const [params, setParams] = useSearchParams()
  const keys = Object.keys(defaults) as K[]
  const memory = `comsflow.list.${pathname}`
  const inUrl = keys.some((k) => params.has(k)) || params.has('page')
  // Memory is read only when the screen opens without filters in its address; afterwards the address is the truth,
  // so clearing the filters can never bring the old ones back.
  const [opened] = useState<Record<string, string> | null>(() => {
    if (inUrl) return null
    try { const v = JSON.parse(sessionStorage.getItem(memory) ?? '{}') as Record<string, string>; return Object.keys(v).length ? v : null } catch { return null }
  })
  const restoring = useRef(opened)
  if (inUrl) restoring.current = null
  const state = Object.fromEntries(keys.map((k) => [k, params.get(k) ?? restoring.current?.[k] ?? defaults[k]])) as Record<K, string>

  const write = useCallback((values: Record<string, string>) => {
    const next = new URLSearchParams(window.location.search)
    for (const k of Object.keys(defaults)) { if (values[k] && values[k] !== defaults[k as K]) next.set(k, values[k]); else next.delete(k) }
    next.delete('page')
    setParams(next, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [setParams])

  // Put the remembered filters back in the address bar, page included.
  useEffect(() => {
    if (!restoring.current) return
    const next = new URLSearchParams(window.location.search)
    Object.entries(restoring.current).forEach(([k, v]) => { if (v) next.set(k, v) })
    setParams(next, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const snapshot = JSON.stringify({ ...Object.fromEntries(keys.filter((k) => state[k] !== defaults[k]).map((k) => [k, state[k]])), ...(params.get('page') ? { page: params.get('page') } : {}) })
  useEffect(() => {
    if (restoring.current) return
    try { sessionStorage.setItem(memory, snapshot) } catch { /* storage blocked */ }
  }, [memory, snapshot])

  // Several calls in one event build on each other; the setter keeps its identity so effects can depend on it.
  const latest = useRef(state)
  latest.current = state
  const set = useCallback((patch: Partial<Record<K, string>>) => {
    const values = { ...latest.current, ...patch }
    latest.current = values
    restoring.current = null
    write(values)
  }, [write])
  return [state, set]
}

/**
 * Page number of a server-paged list, kept in the address bar. It returns to page 1 when `resetKey` (the filters,
 * period and page size) changes after the first render, so a smaller result never leaves an empty page.
 */
export function useUrlPage(resetKey: string, name = 'page'): [number, (p: number) => void] {
  const [params, setParams] = useSearchParams()
  const page = Math.max(1, Number(params.get(name)) || 1)
  const set = useCallback((p: number) => {
    const next = new URLSearchParams(window.location.search)
    if (p <= 1) next.delete(name); else next.set(name, String(p))
    setParams(next, { replace: true })
  }, [name, setParams])
  const seen = useRef(resetKey)
  useEffect(() => {
    if (seen.current === resetKey) return
    seen.current = resetKey
    set(1)
  }, [resetKey, set])
  return [page, set]
}
