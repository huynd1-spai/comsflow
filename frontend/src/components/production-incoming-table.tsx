// Bag → code / colour → S | M | L | XL table of an incoming-goods slip. The stored data stays one row per SKU cell.
import { Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { fmtDate } from '../lib/format'
import { SIZES, newId, type ForecastItem, type IncomingRow, type Order, type Size } from './production-model'
import { Button } from './ui'

interface Line { id: string; sku: string; color: string; cells: Partial<Record<Size, IncomingRow>> }
interface Bag { id: string; label: string; lines: Line[] }

/** Two cells of the same SKU in one bag stay on separate lines: quantities are never merged or overwritten. */
export function toBags(rows: IncomingRow[]): Bag[] {
  const bags: Bag[] = []
  for (const row of rows) {
    const bagId = row.bag_group ?? `label:${row.bag}`
    let bag = bags.find((b) => b.id === bagId)
    if (!bag) { bag = { id: bagId, label: row.bag, lines: [] }; bags.push(bag) }
    const lineId = row.line_group ?? `${row.sku}\u0000${row.color}`
    let line = bag.lines.find((l) => (l.id === lineId || l.id.startsWith(`${lineId}#`)) && !l.cells[row.size])
    if (!line) { line = { id: bag.lines.some((l) => l.id === lineId) ? `${lineId}#${row.id}` : lineId, sku: row.sku, color: row.color, cells: {} }; bag.lines.push(line) }
    line.cells[row.size] = row
  }
  return bags
}

export function newLine(bagGroup: string, bag: string, sku = '', color = ''): IncomingRow[] {
  const lineGroup = newId()
  return SIZES.map((size) => ({ id: newId(), sku, color, size, qty: 0, bag, bag_group: bagGroup, line_group: lineGroup, variant_id: null, order_id: null, remember: false, mode: 'auto', excess_order_id: null }))
}

const variantOf = (catalogue: ForecastItem[], sku: string, color: string, size: Size) =>
  catalogue.find((v) => v.product_code === sku.trim().toUpperCase() && v.color.trim().toLowerCase() === color.trim().toLowerCase() && v.size === size)

export function IncomingTable({ rows, catalogue, orders, aliases, supplier, locked, onChange }: {
  rows: IncomingRow[]; catalogue: ForecastItem[]; orders: Order[]; aliases: { sku: string; raw_color: string; color: string }[]; supplier: string; locked: boolean; onChange: (rows: IncomingRow[]) => void
}) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const bags = toBags(rows)
  const codes = [...new Set([...catalogue.map((v) => v.product_code), ...orders.flatMap((o) => o.lines.map((l) => l.sku))])].sort()
  const colorsOf = (sku: string) => [...new Set([...catalogue.filter((v) => v.product_code === sku.toUpperCase()).map((v) => v.color), ...orders.flatMap((o) => o.lines.filter((l) => l.sku === sku.toUpperCase()).map((l) => l.color))])]
  const patch = (ids: string[], change: (r: IncomingRow) => Partial<IncomingRow>) => onChange(rows.map((r) => (ids.includes(r.id) ? { ...r, ...change(r) } : r)))
  const idsOf = (line: Line) => SIZES.flatMap((s) => (line.cells[s] ? [line.cells[s]!.id] : []))

  function setIdentity(line: Line, sku: string, color: string) {
    // picking another code or colour drops earlier order choices of this line
    patch(idsOf(line), (r) => ({ sku, color, variant_id: variantOf(catalogue, sku, color, r.size)?.id ?? null, order_id: null, excess_order_id: null }))
  }
  function setQty(bag: Bag, line: Line, size: Size, text: string) {
    const qty = text.trim() === '' ? null : Math.max(0, Math.min(1_000_000, Math.floor(Number(text) || 0)))
    const cell = line.cells[size]
    if (cell) return patch([cell.id], () => ({ qty }))
    const [first] = newLine(bag.id, bag.label, line.sku, line.color)
    const sample = Object.values(line.cells)[0]
    onChange([...rows, { ...first, size, qty, line_group: sample?.line_group ?? first.line_group, variant_id: variantOf(catalogue, line.sku, line.color, size)?.id ?? null }])
  }
  function addBag() {
    const next = String(Math.max(0, ...bags.map((b) => (/^\d+$/.test(b.label) ? Number(b.label) : 0))) + 1)
    onChange([...rows, ...newLine(newId(), next)])
  }
  const hint = (sku: string, raw: string) => {
    const norm = raw.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/đ/gi, 'd').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()
    return aliases.find((a) => a.sku === sku.toUpperCase() && a.raw_color === norm)?.color
  }
  const orderOptions = (cell: IncomingRow) => orders.filter((o) => !o.deleted_at && !o.cancelled && (!supplier || o.supplier === supplier) &&
    o.lines.some((l) => l.size === cell.size && l.sku === cell.sku.trim().toUpperCase() && (cell.mode === 'manual' ? true : l.color.toLowerCase() === cell.color.trim().toLowerCase())))
  const label = (o: Order, cell: IncomingRow) => {
    const l = o.lines.find((x) => x.size === cell.size && x.sku === cell.sku.trim().toUpperCase() && x.color.toLowerCase() === cell.color.trim().toLowerCase()) ?? o.lines.find((x) => x.size === cell.size && x.sku === cell.sku.trim().toUpperCase())
    return `${o.code} · ${o.supplier} · ${fmtDate(o.date)}${l ? ` · ${l.color} còn ${Math.max(0, l.qty - l.received)}` : ''}`
  }
  const sum = (list: IncomingRow[]) => list.reduce((n, r) => n + (r.qty ?? 0), 0)

  return (
    <div className="space-y-3">
      <datalist id="in-codes">{codes.map((c) => <option key={c} value={c} />)}</datalist>
      {bags.map((bag) => {
        const bagRows = bag.lines.flatMap((l) => Object.values(l.cells))
        return (
          <fieldset key={bag.id} disabled={locked} className="rounded-xl border border-ink-100">
            <div className="flex flex-wrap items-center gap-2 rounded-t-xl bg-ink-50 px-3 py-2">
              <label className="flex items-center gap-2 text-sm font-semibold">Bao <input className="!w-24" aria-label="Số bao" maxLength={80} value={bag.label} onChange={(e) => patch(bagRows.map((r) => r.id), () => ({ bag: e.target.value, bag_group: bag.id.startsWith('label:') ? newId() : bag.id }))} /></label>
              <span className="text-sm text-ink-500">{bag.lines.length} dòng màu · {sum(bagRows)} sp</span>
              <Button type="button" size="sm" variant="ghost" className="ml-auto" onClick={() => { if (window.confirm(`Bỏ cả bao ${bag.label || '(không số)'} khỏi phiếu nháp?`)) onChange(rows.filter((r) => !bagRows.some((x) => x.id === r.id))) }}><Trash2 className="h-4 w-4 text-rose-600" />Bỏ bao</Button>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-sm">
                <thead><tr className="text-xs uppercase text-ink-500">{['Mã trên phiếu', 'Màu trên phiếu', ...SIZES, 'Tổng', 'Cách cộng vào lệnh', ''].map((h, i) => <th key={i} className="px-2 py-1 text-left">{h}</th>)}</tr></thead>
                <tbody className="divide-y divide-ink-100">
                  {bag.lines.map((line) => {
                    const cells = Object.values(line.cells) as IncomingRow[]
                    const mode = cells.every((c) => c.mode === cells[0].mode) ? cells[0].mode : 'mixed'
                    const known = !!line.sku && colorsOf(line.sku).some((c) => c.toLowerCase() === line.color.trim().toLowerCase())
                    const suggestion = !known && line.color ? hint(line.sku, line.color) : undefined
                    const showDetail = expanded.has(`${bag.id}|${line.id}`) || cells.some((c) => c.mode === 'manual' || c.excess_order_id)
                    return [
                      <tr key={line.id}>
                        <td className="px-2 py-1 align-top"><input className="!w-32" list="in-codes" aria-label="Mã trên phiếu" maxLength={90} value={line.sku} onChange={(e) => setIdentity(line, e.target.value.toUpperCase(), line.color)} /></td>
                        <td className="px-2 py-1 align-top">
                          <input className="!w-52" list={`in-colors-${line.id}`} aria-label="Màu trên phiếu" maxLength={200} value={line.color} onChange={(e) => setIdentity(line, line.sku, e.target.value)} />
                          <datalist id={`in-colors-${line.id}`}>{colorsOf(line.sku).map((c) => <option key={c} value={c} />)}</datalist>
                          {line.sku && line.color && !known && <div className="text-[11px] text-amber-700">Màu chưa có trên app{suggestion && <> · <button type="button" className="underline" onClick={() => setIdentity(line, line.sku, suggestion)}>quy ước đã lưu: {suggestion}</button></>}</div>}
                        </td>
                        {SIZES.map((s) => <td key={s} className="px-1 py-1 align-top"><input inputMode="numeric" className="num !w-16 text-right" aria-label={`Số lượng ${line.sku} ${line.color} ${s}`} value={line.cells[s]?.qty ?? (line.cells[s] ? '' : 0)} onChange={(e) => setQty(bag, line, s, e.target.value)} /></td>)}
                        <td className="num px-2 py-1 align-top font-semibold">{sum(cells)}</td>
                        <td className="px-2 py-1 align-top">
                          <select className="!w-56" aria-label="Cách cộng vào lệnh" value={mode} onChange={(e) => { const m = e.target.value as IncomingRow['mode']; patch(idsOf(line), () => ({ mode: m, order_id: null, excess_order_id: null })) }}>
                            <option value="auto">Tự động cộng dồn (lệnh cũ trước)</option><option value="manual">Chọn lệnh theo từng size</option><option value="unmatched">Chưa đối chiếu lệnh</option>{mode === 'mixed' && <option value="mixed" disabled>Khác nhau theo size</option>}
                          </select>
                          <button type="button" className="mt-0.5 block text-[11px] underline" onClick={() => setExpanded((s) => { const n = new Set(s); const k = `${bag.id}|${line.id}`; if (n.has(k)) n.delete(k); else n.add(k); return n })}>Lệnh / giao dư theo size</button>
                        </td>
                        <td className="px-2 py-1 align-top"><Button type="button" size="sm" variant="ghost" aria-label="Bỏ dòng màu" onClick={() => onChange(rows.filter((r) => !cells.some((x) => x.id === r.id)))}><Trash2 className="h-4 w-4 text-rose-600" /></Button></td>
                      </tr>,
                      showDetail && (
                        <tr key={`${line.id}-detail`} className="bg-ink-50/60"><td colSpan={9} className="px-3 py-2">
                          <div className="grid gap-2 sm:grid-cols-2">
                            {SIZES.filter((s) => (line.cells[s]?.qty ?? 0) > 0).map((s) => {
                              const cell = line.cells[s]!
                              return (
                                <label key={s} className="field block"><span>{s}: {cell.mode === 'manual' ? 'lệnh nhận' : cell.mode === 'auto' ? 'lệnh nhận phần dư (nếu hàng về vượt số còn thiếu)' : 'không gắn lệnh'}</span>
                                  {cell.mode !== 'unmatched' && <select value={(cell.mode === 'manual' ? cell.order_id : cell.excess_order_id) ?? ''} onChange={(e) => {
                                    const oid = e.target.value || null
                                    if (cell.mode === 'manual') {
                                      const l = orders.find((o) => o.id === oid)?.lines.find((x) => x.size === s && x.sku === cell.sku.toUpperCase() && x.color.toLowerCase() === cell.color.trim().toLowerCase()) ?? orders.find((o) => o.id === oid)?.lines.find((x) => x.size === s && x.sku === cell.sku.toUpperCase())
                                      patch([cell.id], () => ({ order_id: oid, variant_id: l?.variant_id ?? cell.variant_id }))
                                    } else patch([cell.id], () => ({ excess_order_id: oid }))
                                  }}><option value="">{cell.mode === 'manual' ? '— Chọn lệnh —' : '— Không chọn —'}</option>{orderOptions(cell).map((o) => <option key={o.id} value={o.id}>{label(o, cell)}</option>)}</select>}
                                </label>
                              )
                            })}
                          </div>
                          {cells.some((c) => c.mode === 'manual') && <label className="mt-1 flex items-center gap-2 text-xs"><input type="checkbox" checked={cells.every((c) => c.remember)} onChange={(e) => patch(idsOf(line), () => ({ remember: e.target.checked }))} />Ghi nhớ cách viết màu này cho mã {line.sku}</label>}
                        </td></tr>
                      ),
                    ]
                  })}
                </tbody>
              </table>
            </div>
            <div className="flex flex-wrap gap-2 px-3 py-2">
              <Button type="button" size="sm" variant="secondary" onClick={() => onChange([...rows, ...newLine(bag.id, bag.label)])}><Plus className="h-4 w-4" />Thêm mã / màu vào bao</Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => onChange([...rows, ...newLine(bag.id, bag.label, bag.lines.at(-1)?.sku ?? '')])}>Thêm màu cùng mã</Button>
            </div>
          </fieldset>
        )
      })}
      <div className="flex flex-wrap items-center gap-3">
        {!locked && <Button type="button" variant="secondary" onClick={addBag}><Plus className="h-4 w-4" />Thêm bao</Button>}
        <span className="text-sm">Toàn phiếu: {SIZES.map((s) => <span key={s} className="mr-2">{s} <b className="num">{sum(rows.filter((r) => r.size === s))}</b></span>)}· Tổng <b className="num">{sum(rows)}</b></span>
      </div>
    </div>
  )
}
