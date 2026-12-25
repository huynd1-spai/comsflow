import clsx from 'clsx'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { Children, isValidElement, useEffect, useRef, useState, type ReactNode } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'
import { PAGE_SIZES, usePageSize } from '../../lib/prefs'
import { fmtNum } from '../../lib/format'
import { session } from '../../lib/api'
import { Button } from './Button'

export function Pagination({ page, pageSize, total, onPage, onPageSize, unit = 'dòng', busy }:
  { page: number; pageSize: number; total: number; onPage: (p: number) => void; onPageSize?: (n: number) => void; unit?: string; busy?: boolean }) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  const from = total ? (page - 1) * pageSize + 1 : 0
  return (
    <nav aria-label="Phân trang" className="flex flex-wrap items-center justify-between gap-3 border-t border-ink-100 px-4 py-3 text-[13px] sm:px-5">
      <span className="num text-ink-500">Hiển thị {fmtNum(from)}–{fmtNum(Math.min(page * pageSize, total))} trong {fmtNum(total)} {unit}</span>
      <div className="flex flex-wrap items-center gap-3">
        {onPageSize && <label className="flex items-center gap-2 text-ink-500">Số dòng
          <select className="!w-auto !min-h-8 !py-1" value={pageSize} onChange={(e) => onPageSize(Number(e.target.value))} aria-label="Số dòng mỗi trang">
            {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>}
        <div className="flex items-center gap-2">
          <Button type="button" size="sm" variant="secondary" disabled={page <= 1 || busy} onClick={() => onPage(page - 1)}><ChevronLeft className="h-4 w-4" />Trước</Button>
          <span className="num font-medium text-ink-700">Trang {page}/{pages}</span>
          <Button type="button" size="sm" variant="secondary" disabled={page >= pages || busy} onClick={() => onPage(page + 1)}>Sau<ChevronRight className="h-4 w-4" /></Button>
        </div>
      </div>
    </nav>
  )
}

export interface Column { label: ReactNode; right?: boolean; className?: string }

const isSummaryRow = (row: ReactNode) => isValidElement(row) && /(^|\s)bg-(ink-50|subtle)(\s|$)/.test(String((row.props as { className?: string }).className ?? ''))

/** Keeps the current page in the address bar (`?page=` by default) so it survives a reload and coming back. */
function usePageParam(name: string, enabled: boolean): [number, (p: number) => void] {
  const { pathname } = useLocation()
  const [params, setParams] = useSearchParams()
  const page = enabled ? Math.max(1, Number(params.get(name)) || 1) : 1
  const set = (p: number) => {
    const next = new URLSearchParams(window.location.search)
    if (p <= 1) next.delete(name); else next.set(name, String(p))
    setParams(next, { replace: true })
  }
  // Also remembered per screen, so coming back through the menu (no parameters) lands on the same page.
  const memory = `comsflow.kept.page.${session.workspace ?? ''}.${pathname}.${name}`
  const restore = useRef<number | null>(null)
  if (restore.current === null) {
    let saved = 1
    if (enabled && !params.has(name)) { try { saved = Number(sessionStorage.getItem(memory)) || 1 } catch { /* storage blocked */ } }
    restore.current = saved
  }
  useEffect(() => {
    if (!enabled) return
    if (restore.current! > 1) { set(restore.current!); restore.current = 1; return }
    try { sessionStorage.setItem(memory, String(page)) } catch { /* storage blocked */ }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, memory, enabled])
  return [page, set]
}

/**
 * Data table: grey header, 48px+ rows, right-aligned numbers, hover highlight, horizontal scroll inside its own box.
 * `paginate` splits the rows into pages (a trailing total row stays on every page). Give each paginated table on a
 * page its own `pageParam`. Do not paginate tables whose rows hold unsaved inputs.
 */
export function Table({ head, children, className, paginate, pageParam = 'page', unit, resetKey = '', stack }:
  { head: Column[]; children: ReactNode; className?: string; paginate?: boolean; pageParam?: string; unit?: string; resetKey?: string; stack?: boolean }) {
  const [pageSize, setPageSize] = usePageSize()
  const [wanted, setPage] = usePageParam(pageParam, !!paginate)
  const rows = paginate ? Children.toArray(children) : []
  const summary = rows.length && isSummaryRow(rows[rows.length - 1]) ? rows.pop() : null
  const pages = Math.max(1, Math.ceil(rows.length / pageSize))
  const page = Math.min(wanted, pages)
  const showPager = !!paginate && rows.length > PAGE_SIZES[0]

  // New filters (`resetKey`) start again from the first page.
  const [lastKey, setLastKey] = useState(resetKey)
  useEffect(() => {
    if (lastKey === resetKey) return
    setLastKey(resetKey)
    if (wanted > 1) setPage(1)
  })

  // A filter that leaves fewer pages also corrects the address bar.
  const [seen, setSeen] = useState(rows.length)
  useEffect(() => {
    if (!paginate || seen === rows.length) return
    setSeen(rows.length)
    if (wanted > pages && rows.length) setPage(pages)
  })

  return (
    <div className="rounded-[inherit]">
      <div className={clsx('scroll-thin overflow-x-auto rounded-[inherit]', className)}>
        <table className={clsx('w-full text-sm', stack && 'stack')}>
          <thead>
            <tr className="border-b border-ink-100 bg-subtle text-[13px] text-ink-500">
              {head.map((h, i) => <th key={i} scope="col" className={clsx('h-11 whitespace-nowrap px-3 py-2 font-semibold first:pl-5 last:pr-5', h.right ? 'text-right' : 'text-left', h.className)}>{h.label}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-ink-100 [&>tr:not([class*='bg-']):hover]:bg-subtle">
            {paginate ? <>{rows.slice((page - 1) * pageSize, page * pageSize)}{summary}</> : children}
          </tbody>
        </table>
      </div>
      {showPager && <Pagination page={page} pageSize={pageSize} total={rows.length} onPage={setPage} onPageSize={(n) => { setPageSize(n); setPage(1) }} unit={unit} />}
    </div>
  )
}

/** ``label``: the column name, shown above the value when a `.stack` table turns into cards on a phone. */
export const Td = ({ children, right, className, label }: { children?: ReactNode; right?: boolean; className?: string; label?: string }) =>
  <td data-label={label} className={clsx('h-13 px-3 py-2.5 first:pl-5 last:pr-5', right && 'num text-right', className)}>{children}</td>
