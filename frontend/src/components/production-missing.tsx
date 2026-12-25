// "Why is this SKU not calculated, and fix it here": the hover card on a status badge and the form that fills the gaps.
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router-dom'
import { STAGES, type ForecastItem, type ForecastTable, type Variant } from './production-model'
import { usePermissions } from './production-parts'
import { Button, ErrorBox, Modal, toastResult } from './ui'
import { put } from '../lib/api'
import { fmtNum } from '../lib/format'

const WIDTH = 288

/** A SKU whose 0 means "not calculated", not "enough stock": still on trial, or an input is missing. */
export const notComputed = (s: ForecastItem) => s.forecast.need <= 0 && ['new', 'unknown', 'invalid'].includes(s.forecast.flag)

/** Everything this one SKU still needs before the system can suggest a quantity. */
function missingOf(s: ForecastItem): string[] {
  if (s.forecast.flag === 'invalid') return [s.forecast.basis]
  return [
    s.health === 'Mở bán' ? 'Đang "Mở bán": hệ thống chỉ tự tính khi là "Tăng trưởng"' : !STAGES.some((v) => v === s.health) && 'Chưa chọn vòng đời',
    s.stock == null && 'Chưa nhập tồn kho ERP',
    !s.forecast.sale && 'Chưa có mức bán/ngày',
  ].filter((x): x is string => !!x)
}

/** Wraps a badge (or any short text): hovering says what is missing; clicking opens the form. */
export function MissingHint({ skus, onFix, children }: { skus: ForecastItem[]; onFix: (ids: number[]) => void; children: ReactNode }) {
  const perms = usePermissions()
  const id = useId()
  const ref = useRef<HTMLButtonElement>(null)
  const timer = useRef<number>(undefined)
  const [pos, setPos] = useState<{ top?: number; bottom?: number; left: number } | null>(null)
  const idle = skus.filter(notComputed)

  const keep = () => window.clearTimeout(timer.current)
  const hide = useCallback(() => { window.clearTimeout(timer.current); setPos(null) }, [])
  const later = () => { keep(); timer.current = window.setTimeout(hide, 200) } // time to move the pointer onto the card
  const show = () => {
    keep()
    const r = ref.current?.getBoundingClientRect()
    if (!r) return
    const left = Math.max(8, Math.min(r.right - WIDTH, window.innerWidth - WIDTH - 8))
    setPos(r.bottom > window.innerHeight * 0.6 ? { bottom: window.innerHeight - r.top + 6, left } : { top: r.bottom + 6, left })
  }

  useEffect(() => {
    if (!pos) return
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') hide() }
    window.addEventListener('keydown', key)
    window.addEventListener('scroll', hide, true)
    return () => { window.removeEventListener('keydown', key); window.removeEventListener('scroll', hide, true) }
  }, [pos, hide])
  useEffect(() => () => window.clearTimeout(timer.current), [])

  if (!idle.length) return <>{children}</>
  const fix = () => { hide(); onFix(idle.map((s) => s.id)) }

  return (
    <>
      <button ref={ref} type="button" aria-describedby={pos ? id : undefined} onMouseEnter={show} onMouseLeave={later} onFocus={show} onBlur={later}
        onClick={(e) => { e.stopPropagation(); if (perms.plan) fix(); else show() }} className="cursor-pointer rounded-md">{children}</button>
      {pos && createPortal(
        <div id={id} role="tooltip" style={{ ...pos, width: WIDTH }} onMouseEnter={keep} onMouseLeave={later} onMouseDown={(e) => e.preventDefault()}
          className="fixed z-[55] rounded-lg border border-ink-100 bg-white p-3 text-left text-xs font-normal normal-case text-ink-900 shadow-xl">
          <div className="mb-1.5 text-sm font-semibold">Còn thiếu để tính đề xuất</div>
          <ul className="max-h-48 space-y-1.5 overflow-y-auto">
            {idle.map((s) => (
              <li key={s.id}><b>Size {s.size}</b>
                <ul className="list-disc pl-4 text-ink-700">{missingOf(s).map((m) => <li key={m}>{m}</li>)}</ul>
              </li>
            ))}
          </ul>
          <div className="mt-2.5 border-t border-ink-100 pt-2.5">
            {perms.plan ? <Button size="sm" onClick={fix}>Bổ sung ngay</Button> : <span className="text-ink-500">Nhờ người có quyền lập kế hoạch bổ sung.</span>}
          </div>
        </div>,
        document.body,
      )}
    </>
  )
}

interface Draft { health?: string; stock?: string; pilot?: string }
const whole = (text: string, max: number) => /^\d+$/.test(text.trim()) && Number(text) <= max

/** One form for the chosen SKUs: lifecycle, ERP stock and, while on trial, the test quantity. Only changed fields are sent. */
export function MissingDataModal({ ids, items, onClose }: { ids: number[]; items: ForecastItem[]; onClose: () => void }) {
  const qc = useQueryClient()
  const [drafts, setDrafts] = useState<Record<number, Draft>>({})
  const skus = ids.map((i) => items.find((s) => s.id === i)).filter((s): s is ForecastItem => !!s)
  const set = (i: number, change: Draft) => setDrafts((d) => ({ ...d, [i]: { ...d[i], ...change } }))

  const changes = skus.map((s) => {
    const d = drafts[s.id] ?? {}
    const patch: Partial<Variant> = {}
    let error = ''
    if (d.health !== undefined && d.health !== s.health) patch.health = d.health
    if (d.stock !== undefined) {
      if (d.stock.trim() === '') { if (s.stock != null) patch.stock = null }
      else if (!whole(d.stock, 1_000_000_000)) error = 'Tồn kho phải là số nguyên không âm.'
      else if (Number(d.stock) !== s.stock) patch.stock = Number(d.stock)
    }
    if (d.pilot !== undefined && (d.health ?? s.health) === 'Mở bán') {
      if (!whole(d.pilot || '0', 100_000)) error = 'SL test phải là số nguyên từ 0 đến 100.000.'
      else if (Number(d.pilot) !== s.pilot_qty) patch.pilot_qty = Number(d.pilot)
    }
    return { s, patch, error }
  })
  const pending = changes.filter((c) => Object.keys(c.patch).length > 0)
  const invalid = changes.some((c) => c.error)

  const save = useMutation({
    mutationFn: async () => { for (const c of pending) await put(`/production/variants/${c.s.id}`, { version: c.s.version, ...c.patch }) },
    onSuccess: async () => {
      await qc.refetchQueries({ queryKey: ['production', 'forecast'] })
      const now = qc.getQueryData<ForecastTable>(['production', 'forecast'])?.items.filter((s) => ids.includes(s.id)) ?? []
      const need = now.reduce((n, s) => n + s.forecast.need, 0)
      const left = now.filter(notComputed).length
      toastResult(`Đã lưu. Đề xuất đặt ${fmtNum(need)} cái${left ? `, còn ${fmtNum(left)} SKU chưa đủ dữ liệu` : ''}.`)
      void qc.invalidateQueries({ queryKey: ['production'] })
      onClose()
    },
    onError: () => { void qc.invalidateQueries({ queryKey: ['production'] }) }, // part of the list may have been saved
  })

  return (
    <Modal open title="Bổ sung dữ liệu để tính đề xuất" subtitle={'Chỉ SKU "Tăng trưởng" đã nhập tồn mới được tự tính. Hết hàng thì nhập 0.'} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button loading={save.isPending} disabled={!pending.length || invalid} onClick={() => save.mutate()}>Lưu {pending.length > 0 && `${fmtNum(pending.length)} SKU`}</Button></>}>
      <div className="space-y-3">
        <ul className="max-h-[55vh] divide-y divide-ink-100 overflow-y-auto">
          {changes.map(({ s, error }) => {
            const d = drafts[s.id] ?? {}
            const health = d.health ?? s.health
            const missing = missingOf(s)
            const name = `${s.product_code} · ${s.color} · size ${s.size}`
            return (
              <li key={s.id} className="py-3 first:pt-0">
                <div className="text-sm font-semibold">{name}</div>
                {notComputed(s) && <div className="text-xs text-warning">{missing.join(' · ')}</div>}
                <div className="mt-2 flex flex-wrap items-end gap-3">
                  <label className="text-xs font-medium text-ink-700">Vòng đời
                    <select className="mt-1 block !w-36" aria-label={`Vòng đời ${name}`} value={health} onChange={(e) => set(s.id, { health: e.target.value })}>{STAGES.map((v) => <option key={v}>{v}</option>)}</select>
                  </label>
                  <label className="text-xs font-medium text-ink-700">Tồn kho ERP (cái)
                    <input className="num mt-1 block !w-32" inputMode="numeric" aria-label={`Tồn kho ERP ${name}`} placeholder="chưa nhập" value={d.stock ?? (s.stock == null ? '' : String(s.stock))} onChange={(e) => set(s.id, { stock: e.target.value })} />
                  </label>
                  {health === 'Mở bán' && (
                    <label className="text-xs font-medium text-ink-700">SL test muốn đặt
                      <input className="num mt-1 block !w-32" inputMode="numeric" aria-label={`SL test ${name}`} value={d.pilot ?? String(s.pilot_qty)} onChange={(e) => set(s.id, { pilot: e.target.value })} />
                    </label>
                  )}
                </div>
                {!s.forecast.sale && <p className="mt-1.5 text-xs">Chưa có mức bán: <Link className="font-semibold underline" to="/production/analysis">chuyển số bán từ Dữ liệu bán hàng</Link>.</p>}
                {error && <p role="alert" className="mt-1.5 text-xs text-rose-700">{error}</p>}
              </li>
            )
          })}
        </ul>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}
