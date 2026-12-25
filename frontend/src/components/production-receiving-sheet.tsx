// The receiving grid laid out like the paper slip "Phiếu kiểm kê hàng hóa về kho": one line per code + colour,
// quantities in the S / M / L / XL columns, bag number only on the first line of a bag. Each filled cell becomes one
// SKU row for the FIFO calculator, so everything after this grid (preview, checks, confirmation) is unchanged.
import { Plus, Trash2 } from 'lucide-react'
import { useId } from 'react'
import { SIZES, newId, type ForecastItem, type IncomingRow, type Order, type Size } from './production-model'
import { Badge, Button } from './ui'

export interface SheetLine {
  id: string; bag: string; sku: string; color: string; qty: Record<Size, string>; note: string
  mode: 'auto' | 'manual' | 'unmatched'; order_id: string | null
  /** Cells a photo reading was not sure about; cleared as soon as the person edits that cell. */
  unsure?: string[]
}
export interface ColorAlias { sku: string; raw_color: string; color: string }

export const blankLine = (): SheetLine => ({ id: newId(), bag: '', sku: '', color: '', qty: { S: '', M: '', L: '', XL: '' }, note: '', mode: 'auto', order_id: null })

/** "Miu 01" and "MIU01" are the same code. */
export const normCode = (s: string): string => s.toUpperCase().replace(/\s+/g, '')
const fold = (s: string): string => s.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/đ/gi, 'd').toLowerCase().replace(/[^a-z0-9]+/g, '')
const count = (l: SheetLine): number => SIZES.reduce((n, s) => n + (Number(l.qty[s]) || 0), 0)

export interface LineMatch { state: 'empty' | 'ok' | 'new' | 'partial'; goods: string; missingSizes: Size[]; color: string }

/** Which catalogue colour a typed colour means: the same text, or the spelling remembered for this code. */
function resolveColor(items: ForecastItem[], aliases: ColorAlias[], sku: string, typed: string): string | null {
  const own = items.filter((v) => fold(v.product_code) === fold(sku))
  const exact = own.find((v) => fold(v.color) === fold(typed))
  if (exact) return exact.color
  const alias = aliases.find((a) => fold(a.sku) === fold(sku) && fold(a.raw_color) === fold(typed))
  return alias && own.some((v) => v.color === alias.color) ? alias.color : null
}

export function matchLine(l: SheetLine, items: ForecastItem[], aliases: ColorAlias[]): LineMatch {
  const filled = SIZES.filter((s) => Number(l.qty[s]) > 0)
  if (!l.sku.trim() || !l.color.trim() || !filled.length) return { state: 'empty', goods: '', missingSizes: [], color: l.color }
  const color = resolveColor(items, aliases, l.sku, l.color)
  if (!color) return { state: 'new', goods: items.find((v) => fold(v.product_code) === fold(l.sku))?.goods_type ?? '', missingSizes: [...filled], color: l.color }
  const have = (s: Size) => items.find((v) => fold(v.product_code) === fold(l.sku) && v.color === color && v.size === s)
  const missingSizes = filled.filter((s) => !have(s))
  return { state: missingSizes.length ? 'partial' : 'ok', goods: have(filled[0])?.goods_type ?? items.find((v) => fold(v.product_code) === fold(l.sku))?.goods_type ?? '', missingSizes, color }
}

/** Grid -> the rows the calculator wants. Lines without a bag number belong to the bag above them. */
export function toIncomingRows(lines: SheetLine[], items: ForecastItem[], aliases: ColorAlias[], split: Record<string, boolean>): IncomingRow[] {
  const out: IncomingRow[] = []
  let bag = ''
  for (const l of lines) {
    if (l.bag.trim()) bag = l.bag.trim()
    for (const size of SIZES) {
      const qty = Number(l.qty[size])
      if (!l.sku.trim() || !l.color.trim() || !(qty > 0)) continue
      const color = resolveColor(items, aliases, l.sku, l.color)
      const v = color ? items.find((x) => fold(x.product_code) === fold(l.sku) && x.color === color && x.size === size) : undefined
      const id = `${l.id}:${size}`
      out.push(v
        ? { id, sku: v.product_code, color: v.color, size, qty, bag, bag_group: null, line_group: null, variant_id: v.id, order_id: l.mode === 'manual' ? l.order_id : null, remember: false, mode: l.mode === 'unmatched' ? 'unmatched' : l.mode, excess_order_id: null, split_by_standard: !!split[id] }
        : { id, sku: normCode(l.sku), color: l.color.trim(), size, qty, bag, bag_group: null, line_group: null, variant_id: null, order_id: null, remember: false, mode: 'unmatched', excess_order_id: null, split_by_standard: false })
    }
  }
  return out
}

const digits = (v: string) => v.replace(/\D/g, '').slice(0, 7)

export function ReceivingSheet({ lines, onChange, items, aliases, orders }:
  { lines: SheetLine[]; onChange: (lines: SheetLine[]) => void; items: ForecastItem[]; aliases: ColorAlias[]; orders: Order[] }) {
  const base = useId()
  const codes = [...new Set(items.map((v) => v.product_code))].sort()
  const patch = (id: string, p: Partial<SheetLine>, cell?: string) => onChange(lines.map((l) => (l.id === id ? { ...l, ...p, unsure: l.unsure?.filter((u) => u !== cell && !(u === 'total' && SIZES.includes(cell as Size))) } : l)))
  const doubt = (l: SheetLine, cell: string) => (l.unsure?.includes(cell) ? ' !border-warning !ring-2 !ring-warning/40' : '')
  const colorsOf = (sku: string) => [...new Set(items.filter((v) => fold(v.product_code) === fold(sku)).map((v) => v.color))]
  const totals = SIZES.map((s) => lines.reduce((n, l) => n + (Number(l.qty[s]) || 0), 0))

  return (
    <div className="space-y-2">
      <datalist id={`${base}-codes`}>{codes.map((c) => <option key={c} value={c} />)}</datalist>
      <div className="scroll-thin overflow-x-auto rounded-lg border border-ink-200">
        <table className="w-full min-w-[980px] border-collapse text-sm">
          <caption className="sr-only">Phiếu kiểm kê hàng hóa về kho: mỗi dòng một mã và màu, số lượng theo size</caption>
          <thead>
            <tr className="bg-subtle text-[13px] text-ink-500">
              <th scope="col" className="w-10 border-b border-ink-200 px-2 py-2 text-center font-semibold">Stt</th>
              <th scope="col" className="w-20 min-w-[5.5rem] border-b border-l border-ink-200 px-2 py-2 text-left font-semibold">Bao số</th>
              <th scope="col" className="w-32 min-w-[7.5rem] border-b border-l border-ink-200 px-2 py-2 text-left font-semibold">Mã sản phẩm</th>
              <th scope="col" className="w-20 border-b border-l border-ink-200 px-2 py-2 text-left font-semibold">Phân loại</th>
              <th scope="col" className="w-44 border-b border-l border-ink-200 px-2 py-2 text-left font-semibold">Màu</th>
              <th scope="col" className="w-14 border-b border-l border-ink-200 px-2 py-2 text-left font-semibold">ĐVT</th>
              {SIZES.map((s) => <th key={s} scope="col" className={`size-${s} size-head w-24 border-l border-ink-200 px-2 py-2`}>{s}</th>)}
              <th scope="col" className="w-20 border-b border-l border-ink-200 px-2 py-2 text-right font-semibold">Tổng số lượng</th>
              <th scope="col" className="border-b border-l border-ink-200 px-2 py-2 text-left font-semibold">Ghi chú</th>
              <th scope="col" className="w-44 border-b border-l border-ink-200 px-2 py-2 text-left font-semibold">Phân bổ cho lệnh</th>
              <th scope="col" className="w-10 border-b border-l border-ink-200"><span className="sr-only">Bỏ dòng</span></th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => {
              const m = matchLine(l, items, aliases)
              const holding = orders.filter((o) => o.lines.some((x) => fold(x.sku) === fold(l.sku)))
              const label = `dòng ${i + 1}${l.sku ? ` ${l.sku}` : ''}`
              return (
                <tr key={l.id} className="align-top odd:bg-white even:bg-subtle/40">
                  <td className="border-b border-ink-100 px-2 py-2 text-center text-ink-500">{i + 1}</td>
                  <td className="border-b border-l border-ink-100 p-1"><input className={`!min-h-9 !px-2 !py-1${doubt(l, 'bag')}`} aria-label={`Bao số ${label}`} placeholder="trống = như trên" value={l.bag} maxLength={30} onChange={(e) => patch(l.id, { bag: e.target.value }, 'bag')} /></td>
                  <td className="border-b border-l border-ink-100 p-1"><input className={`!min-h-9 !px-2 !py-1${doubt(l, 'sku')}`} list={`${base}-codes`} aria-label={`Mã sản phẩm ${label}`} placeholder="VD: MIU01" value={l.sku} maxLength={60} onChange={(e) => patch(l.id, { sku: e.target.value }, 'sku')} /></td>
                  <td className="border-b border-l border-ink-100 px-2 py-2 text-ink-700">{m.goods || <span className="text-ink-500">—</span>}</td>
                  <td className="border-b border-l border-ink-100 p-1">
                    <datalist id={`${base}-c-${l.id}`}>{colorsOf(l.sku).map((c) => <option key={c} value={c} />)}</datalist>
                    <input className={`!min-h-9 !px-2 !py-1${doubt(l, 'color')}`} list={`${base}-c-${l.id}`} aria-label={`Màu ${label}`} placeholder="VD: Trắng" value={l.color} maxLength={120} onChange={(e) => patch(l.id, { color: e.target.value }, 'color')} />
                    {m.state === 'ok' && <div className="mt-1"><Badge tone="green">Khớp danh mục{m.color !== l.color.trim() ? ` (${m.color})` : ''}</Badge></div>}
                    {m.state === 'new' && <div className="mt-1"><Badge tone="amber">Chưa có trong danh mục: ghi vào sổ chưa đối chiếu</Badge></div>}
                    {m.state === 'partial' && <div className="mt-1"><Badge tone="amber">Thiếu SKU size {m.missingSizes.join(', ')}</Badge></div>}
                  </td>
                  <td className="border-b border-l border-ink-100 px-2 py-2 text-ink-700">cái</td>
                  {SIZES.map((s) => (
                    <td key={s} className={`size-${s} border-b border-l border-ink-100 p-1 text-center`}><input className={`size-input${Number(l.qty[s]) > 0 ? ' has-quantity' : ''}${doubt(l, s)}`} inputMode="numeric" aria-label={`Số lượng size ${s} ${label}`} value={l.qty[s]} onChange={(e) => patch(l.id, { qty: { ...l.qty, [s]: digits(e.target.value) } }, s)} /></td>
                  ))}
                  <td className={`num border-b border-l border-ink-100 px-2 py-2 text-right font-semibold${l.unsure?.includes('total') ? ' bg-warning/20' : ''}`}>{count(l) || ''}</td>
                  <td className="border-b border-l border-ink-100 p-1"><input className={`!min-h-9 !px-2 !py-1${doubt(l, 'note')}`} aria-label={`Ghi chú ${label}`} value={l.note} maxLength={200} onChange={(e) => patch(l.id, { note: e.target.value }, 'note')} /></td>
                  <td className="border-b border-l border-ink-100 p-1">
                    <select className="!min-h-9 !py-1" aria-label={`Phân bổ ${label}`} value={l.mode} onChange={(e) => patch(l.id, { mode: e.target.value as SheetLine['mode'], order_id: null })}>
                      <option value="auto">Tự động: lệnh cũ trước</option><option value="manual">Chọn lệnh</option><option value="unmatched">Chưa đối chiếu lệnh</option>
                    </select>
                    {l.mode === 'manual' && (
                      <select className="mt-1 !min-h-9 !py-1" aria-label={`Lệnh nhận ${label}`} value={l.order_id ?? ''} onChange={(e) => patch(l.id, { order_id: e.target.value || null })}>
                        <option value="">Chọn lệnh</option>{holding.map((o) => <option key={o.id} value={o.id}>{o.code} · {o.supplier}</option>)}
                      </select>
                    )}
                  </td>
                  <td className="border-b border-l border-ink-100 p-1 text-center"><Button type="button" size="sm" variant="ghost" aria-label={`Bỏ ${label}`} disabled={lines.length === 1} onClick={() => onChange(lines.filter((x) => x.id !== l.id))}><Trash2 className="h-4 w-4 text-danger" /></Button></td>
                </tr>
              )
            })}
          </tbody>
          <tfoot>
            <tr className="bg-muted font-semibold">
              <td colSpan={6} className="px-2 py-2 text-right">Tổng cộng</td>
              {totals.map((t, i) => <td key={i} className="num border-l border-ink-200 px-2 py-2 text-right">{t || ''}</td>)}
              <td className="num border-l border-ink-200 px-2 py-2 text-right">{totals.reduce((a, b) => a + b, 0) || ''}</td><td colSpan={3} className="border-l border-ink-200" />
            </tr>
          </tfoot>
        </table>
      </div>
      <Button type="button" size="sm" variant="secondary" onClick={() => onChange([...lines, blankLine()])}><Plus className="h-4 w-4" />Thêm dòng</Button>
    </div>
  )
}
