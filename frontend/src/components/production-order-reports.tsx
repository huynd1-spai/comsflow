// Read-only reports: quantities still pending per code x colour x size, and the share of products on order.
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ShareChart } from './production-share-chart'
import { Fragment, useState } from 'react'
import { get } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { SIZES, STATUSES } from './production-model'
import { Bars, ExportButtons } from './production-parts'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Spinner, Stat, Table, Td, Copyable } from './ui'
import { useKept } from '../lib/kept'

interface Source { id: string; code: string; supplier: string; status: string; delivery: string | null; overdue: boolean; quantities: Record<string, number>; pending: number }
interface PendingRow { sku: string; color: string; quantities: Record<string, number>; pending: number; sources: Source[]; due: string | null; overdue: boolean }
interface Pending {
  rows: PendingRow[]; products: { sku: string; pending: number; share: number }[]; slices: { sku: string; pending: number; share: number; other: boolean }[]
  total: number; order_count: number; overdue_orders: number; size_totals: Record<string, number>
}
const pct = (v: number) => `${v.toFixed(1).replace('.', ',')}%`

export function PendingPanel({ onOpen }: { onOpen: (id: string) => void }) {
  const [f, setF] = useKept('PendingPanel.f', { query: '', sku: '', size: '', status: '', include_drafts: false, include_paused: false })
  const [sources, setSources] = useState<{ title: string; rows: Source[]; size: string } | null>(null)
  const [limit, setLimit] = useState(100)
  const query = { ...f, include_drafts: f.include_drafts ? true : undefined, include_paused: f.include_paused ? true : undefined }
  const q = useQuery({ queryKey: ['production', 'pending', f], queryFn: () => get<Pending>('/production/reports/pending', query), placeholderData: keepPreviousData })
  const d = q.data
  return (
    <Card title="Chờ sản xuất theo mã · màu · size" padded={false} actions={<ExportButtons kind="pending-production" query={query} />}>
      <div className="flex flex-wrap items-end gap-3 p-4 pb-2">
        <Field label="Tìm (mã, màu, size, lệnh, xưởng)" className="min-w-[14rem] flex-1"><input type="search" value={f.query} onChange={(e) => setF({ ...f, query: e.target.value })} placeholder="VD: miu66 xam tieu" /></Field>
        <Field label="Size"><select value={f.size} onChange={(e) => setF({ ...f, size: e.target.value })}><option value="">Tất cả</option>{SIZES.map((s) => <option key={s}>{s}</option>)}</select></Field>
        <Field label="Trạng thái nội bộ"><select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="">Tất cả</option>{STATUSES.map((s) => <option key={s}>{s}</option>)}</select></Field>
        <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={f.include_drafts} onChange={(e) => setF({ ...f, include_drafts: e.target.checked })} />Tính lệnh Nháp</label>
        <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={f.include_paused} onChange={(e) => setF({ ...f, include_paused: e.target.checked })} />Tính lệnh Tạm dừng</label>
        {f.sku && <Button size="sm" variant="ghost" onClick={() => setF({ ...f, sku: '' })}>Bỏ lọc mã {f.sku}</Button>}
      </div>
      <div className="px-4 pb-2 text-xs text-ink-500">"Còn chờ" = số đặt trừ số đã nhận (phần xưởng chưa giao). Lệnh đã xóa hoặc hủy phần chờ luôn bị loại.</div>
      <ErrorBox error={q.error} />
      {q.isLoading && <Spinner />}
      {d && (d.rows.length === 0 ? <div className="p-4"><Empty>Không có số lượng còn chờ phù hợp.</Empty></div> : (
        <div className="space-y-4 p-4 pt-0">
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-[20rem_minmax(0,1fr)]">
            <div className="min-w-0">
              <div className="mb-1 text-sm font-semibold">Tỷ trọng số còn chờ theo mã — tổng {fmtNum(d.total)}</div>
              <Bars rows={d.slices.map((s) => ({ key: s.sku, label: s.sku, value: s.pending, share: s.share }))} picked={f.sku}
                onPick={(key) => { if (!d.slices.find((s) => s.sku === key)?.other) setF({ ...f, sku: f.sku === key ? '' : key }) }} />
            </div>
            <div className="min-w-0">
              <Table head={[{ label: 'Mã' }, { label: 'Màu' }, ...SIZES.map((s) => ({ label: s, right: true })), { label: 'Tổng', right: true }, { label: 'Hẹn sớm nhất' }, { label: 'Nguồn' }]}>
                {d.rows.slice(0, limit).map((r) => (
                  <tr key={`${r.sku}-${r.color}`}>
                    <Td><b>{r.sku}</b></Td><Td>{r.color}<div className="text-[11px] text-ink-500">{pct(d.total ? (r.pending / d.total) * 100 : 0)}</div></Td>
                    {SIZES.map((s) => <Td key={s} right>{r.quantities[s] ? <button type="button" className="num underline decoration-dotted" aria-label={`Lệnh nguồn ${r.sku} ${r.color} ${s}`} onClick={() => setSources({ title: `${r.sku} · ${r.color} · ${s}`, size: s, rows: r.sources.filter((x) => x.quantities[s] > 0) })}>{fmtNum(r.quantities[s])}</button> : '0'}</Td>)}
                    <Td right className="font-semibold">{fmtNum(r.pending)}</Td>
                    <Td>{r.due ? fmtDate(r.due) : '—'} {r.overdue && <Badge tone="red">Quá hạn</Badge>}</Td>
                    <Td><Button size="sm" variant="ghost" onClick={() => setSources({ title: `${r.sku} · ${r.color}`, size: '', rows: r.sources })}>{r.sources.length} lệnh</Button></Td>
                  </tr>
                ))}
                <tr className="font-semibold"><Td>TỔNG</Td><Td>{d.order_count} lệnh</Td>{SIZES.map((s) => <Td key={s} right>{fmtNum(d.size_totals[s])}</Td>)}<Td right>{fmtNum(d.total)}</Td><Td>{d.overdue_orders} lệnh quá hạn</Td><Td /></tr>
              </Table>
              {d.rows.length > limit && <Button size="sm" variant="secondary" onClick={() => setLimit(limit + 100)}>Xem thêm 100 nhóm</Button>}
            </div>
          </div>
        </div>
      ))}
      <Modal open={!!sources} wide title={`Lệnh nguồn — ${sources?.title ?? ''}`} onClose={() => setSources(null)}>
        <Table head={[{ label: 'Lệnh' }, { label: 'Xưởng' }, { label: 'Nội bộ' }, ...(sources?.size ? [{ label: sources.size, right: true }] : SIZES.map((s) => ({ label: s, right: true }))), { label: 'Hẹn giao' }]}>
          {sources?.rows.map((s) => (
            <tr key={s.id}><Td><Copyable value={s.code} label="mã lệnh"><button type="button" className="font-semibold text-brand-700 hover:underline" onClick={() => { setSources(null); onOpen(s.id) }}>{s.code}</button></Copyable></Td><Td>{s.supplier}</Td><Td>{s.status}</Td>
              {(sources.size ? [sources.size] : [...SIZES]).map((z) => <Td key={z} right>{fmtNum(s.quantities[z])}</Td>)}<Td>{s.delivery ? fmtDate(s.delivery) : '—'}</Td></tr>
          ))}
        </Table>
      </Modal>
    </Card>
  )
}

interface ShareSource { id: string; code: string; supplier: string; delivery: string | null; placed: number; received: number; pending: number; share_in_order: number; overdue: boolean }
export interface ShareProduct { sku: string; placed: number; received: number; pending: number; share: number; order_count: number; supplier_count: number; overdue_orders: number; colors: { color: string; quantities: Record<string, number>; total: number }[]; sources: ShareSource[] }
interface Share {
  basis: 'pending' | 'placed'; totals: { placed: number; received: number; pending: number; products: number; orders: number; overdue_orders: number }
  products: ShareProduct[]; options: { suppliers: string[]; skus: string[]; orders: { id: string; code: string }[] }
}

export function ShareReport({ onOpen }: { onOpen: (id: string) => void }) {
  const [f, setF] = useKept('ShareReport.f', { date_from: '', date_to: '', order_id: '', supplier: '', sku: '', scope: 'pending', basis: 'pending', include_drafts: false, include_paused: false })
  const [open, setOpen] = useState<string | null>(null)
  const [view, setView] = useKept<'list' | 'chart'>('ShareReport.view', 'list')
  const query = { ...f, include_drafts: f.include_drafts ? true : undefined, include_paused: f.include_paused ? true : undefined }
  const q = useQuery({ queryKey: ['production', 'share', f], queryFn: () => get<Share>('/production/reports/share', query), placeholderData: keepPreviousData })
  const d = q.data
  const basisLabel = f.basis === 'pending' ? 'Còn chờ' : 'Đã đặt'
  return (
    <div className="space-y-4">
      <Card title="Tỷ trọng mã chờ sản xuất" description="Cùng một số liệu, hai cách xem: danh sách và biểu đồ tương tác."
        actions={<><div className="flex rounded-lg bg-muted p-1" role="group" aria-label="Cách hiển thị">
          {([['list', 'Danh sách'], ['chart', 'Biểu đồ']] as const).map(([k, text]) => <button key={k} type="button" aria-pressed={view === k} onClick={() => setView(k)}
            className={`min-h-8 rounded-md px-3 text-[13px] font-medium transition ${view === k ? 'bg-white text-brand-700 shadow-sm' : 'text-ink-700 hover:text-ink-900'}`}>{text}</button>)}
        </div><ExportButtons kind="production-report" query={query} /></>}>
        <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-4">
          <Field label="Lập lệnh từ ngày"><input type="date" value={f.date_from} onChange={(e) => setF({ ...f, date_from: e.target.value })} /></Field>
          <Field label="Đến ngày"><input type="date" value={f.date_to} onChange={(e) => setF({ ...f, date_to: e.target.value })} /></Field>
          <Field label="Lệnh"><select value={f.order_id} onChange={(e) => setF({ ...f, order_id: e.target.value })}><option value="">Tất cả</option>{d?.options.orders.map((o) => <option key={o.id} value={o.id}>{o.code}</option>)}</select></Field>
          <Field label="Xưởng"><select value={f.supplier} onChange={(e) => setF({ ...f, supplier: e.target.value })}><option value="">Tất cả</option>{d?.options.suppliers.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Mã sản phẩm"><select value={f.sku} onChange={(e) => setF({ ...f, sku: e.target.value })}><option value="">Tất cả</option>{d?.options.skus.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Phạm vi"><select value={f.scope} onChange={(e) => setF({ ...f, scope: e.target.value })}><option value="pending">Đang gối (mã còn chờ)</option><option value="all">Toàn bộ</option></select></Field>
          <Field label="Cơ sở tỷ trọng"><select value={f.basis} onChange={(e) => setF({ ...f, basis: e.target.value })}><option value="pending">Số còn chờ</option><option value="placed">Số đã đặt</option></select></Field>
          <div className="flex flex-col justify-end gap-1 text-sm">
            <label className="flex items-center gap-2"><input type="checkbox" checked={f.include_drafts} onChange={(e) => setF({ ...f, include_drafts: e.target.checked })} />Tính lệnh Nháp</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={f.include_paused} onChange={(e) => setF({ ...f, include_paused: e.target.checked })} />Tính lệnh Tạm dừng</label>
          </div>
        </div>
      </Card>
      <ErrorBox error={q.error} />
      {q.isLoading && <Spinner />}
      {d && (
        <>
          <section className="grid grid-cols-2 gap-3 lg:grid-cols-5" aria-label="Tổng hợp báo cáo">
            <Stat label="Số mã / lệnh" value={`${d.totals.products} / ${d.totals.orders}`} />
            <Stat label="Đã đặt" value={fmtNum(d.totals.placed)} /><Stat label="Đã nhận" value={fmtNum(d.totals.received)} />
            <Stat label="Còn chờ" value={fmtNum(d.totals.pending)} /><Stat label="Lệnh quá hạn" value={d.totals.overdue_orders} tone={d.totals.overdue_orders ? 'bad' : 'neutral'} />
          </section>
          {d.products.length === 0 ? <Empty>Không có dữ liệu theo bộ lọc.</Empty> : view === 'chart' ? (
            <ShareChart products={d.products} basis={d.basis} picked={open} onPick={setOpen} onOpenOrder={onOpen} />
          ) : (
            <>
              <Card title={`Top mã theo ${basisLabel.toLowerCase()}`}><Bars rows={d.products.slice(0, 10).map((p) => ({ key: p.sku, label: p.sku, value: p[d.basis], share: p.share }))} onPick={(k) => setOpen(open === k ? null : k)} picked={open ?? ''} /></Card>
              <Card padded={false}>
                <Table head={[{ label: 'Mã' }, { label: 'Tỷ trọng', right: true }, { label: 'Đã đặt', right: true }, { label: 'Đã nhận', right: true }, { label: 'Còn chờ', right: true }, { label: 'Lệnh / xưởng / màu' }, { label: '' }]}>
                  {d.products.map((p) => (
                    <Fragment key={p.sku}>
                      <tr><Td><b>{p.sku}</b> {p.overdue_orders > 0 && <Badge tone="red">{p.overdue_orders} lệnh quá hạn</Badge>}</Td><Td right>{pct(p.share)}</Td><Td right>{fmtNum(p.placed)}</Td><Td right>{fmtNum(p.received)}</Td><Td right>{fmtNum(p.pending)}</Td><Td>{p.order_count} / {p.supplier_count} / {p.colors.length}</Td>
                        <Td><Button size="sm" variant="ghost" aria-expanded={open === p.sku} onClick={() => setOpen(open === p.sku ? null : p.sku)}>{open === p.sku ? 'Thu gọn' : 'Chi tiết'}</Button></Td></tr>
                      {open === p.sku && (
                        <tr className="bg-ink-50"><td colSpan={7} className="space-y-3 p-3">
                          <div className="text-xs font-semibold uppercase text-ink-500">Màu × size — {basisLabel.toLowerCase()}</div>
                          <Table head={[{ label: 'Màu' }, ...SIZES.map((s) => ({ label: s, right: true })), { label: 'Tổng', right: true }]}>
                            {p.colors.map((c) => <tr key={c.color}><Td>{c.color}</Td>{SIZES.map((s) => <Td key={s} right>{fmtNum(c.quantities[s])}</Td>)}<Td right>{fmtNum(c.total)}</Td></tr>)}
                          </Table>
                          <div className="text-xs font-semibold uppercase text-ink-500">Các lệnh đang có {p.sku}</div>
                          <Table head={[{ label: 'Lệnh' }, { label: 'Xưởng' }, { label: 'Hẹn giao' }, { label: 'Đặt', right: true }, { label: 'Nhận', right: true }, { label: 'Còn chờ', right: true }, { label: 'Tỷ trọng mã trong lệnh', right: true }]}>
                            {p.sources.map((s) => <tr key={s.id}><Td><Copyable value={s.code} label="mã lệnh"><button type="button" className="font-semibold text-brand-700 hover:underline" onClick={() => onOpen(s.id)}>{s.code}</button></Copyable></Td><Td>{s.supplier}</Td><Td>{s.delivery ? fmtDate(s.delivery) : '—'} {s.overdue && <Badge tone="red">Quá hạn</Badge>}</Td><Td right>{fmtNum(s.placed)}</Td><Td right>{fmtNum(s.received)}</Td><Td right>{fmtNum(s.pending)}</Td><Td right>{pct(s.share_in_order)}</Td></tr>)}
                          </Table>
                        </td></tr>
                      )}
                    </Fragment>
                  ))}
                </Table>
              </Card>
              <p className="text-xs text-ink-500">Tỷ trọng tính theo số lượng, không theo số lệnh hay doanh thu. "Tỷ trọng mã trong lệnh" lấy mẫu số là toàn bộ lệnh gốc.</p>
            </>
          )}
        </>
      )}
    </div>
  )
}
