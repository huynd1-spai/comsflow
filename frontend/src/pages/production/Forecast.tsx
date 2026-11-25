import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, ChevronRight, ClipboardPlus } from 'lucide-react'
import { Fragment, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Modal, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { ForecastBadge, ReadOnlyNotice, useCanWrite } from '../../components/production-parts'
import {
  FORECAST_LABEL, WINDOW_LABEL, fmtDec, fmtTrend,
  type Forecast, type ForecastItem, type ForecastStatus, type ProductionOrder, type Window,
} from '../../components/production-model'
import { get, post } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'

type CreateResult = { orders: ProductionOrder[]; skipped: { product_code: string; reason: string }[] }
const STATUS_ORDER: ForecastStatus[] = ['stockout-risk', 'low', 'ok', 'overstock']

export default function ProductionForecast() {
  const qc = useQueryClient()
  const canWrite = useCanWrite()
  const [window_, setWindow] = useState<Window>('blend')
  const [filter, setFilter] = useState<'' | ForecastStatus>('')
  const [q, setQ] = useState('')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [open, setOpen] = useState<string | null>(null)
  const [confirm, setConfirm] = useState(false)
  const [result, setResult] = useState<CreateResult | null>(null)

  const fc = useQuery({ queryKey: ['production', 'forecast', window_], queryFn: () => get<Forecast>('/production/forecast', { window: window_ }) })
  const items = useMemo(() => {
    const n = q.trim().toLowerCase()
    return (fc.data?.items ?? []).filter((r) => (!filter || r.status === filter) && (!n || r.product_code.toLowerCase().includes(n) || r.name.toLowerCase().includes(n)))
  }, [fc.data, filter, q])

  const create = useMutation({
    mutationFn: () => post<CreateResult>('/production/orders/from-forecast', { product_codes: [...selected], window: window_, skip_covered: true }),
    onSuccess: (r) => {
      setConfirm(false); setResult(r); setSelected(new Set())
      void qc.invalidateQueries({ queryKey: ['production'] })
    },
  })

  const toggle = (code: string) => setSelected((s) => { const n = new Set(s); if (n.has(code)) n.delete(code); else n.add(code); return n })
  const needing = (fc.data?.items ?? []).filter((r) => r.suggested_after_drafts > 0 && r.status !== 'overstock')
  const chosen = (fc.data?.items ?? []).filter((r) => selected.has(r.product_code))
  const suppliers = new Set(chosen.filter((r) => r.suggested_after_drafts > 0).map((r) => r.supplier_id ?? 'none'))

  return (
    <>
      <PageHeader
        title="Dự kiến sản xuất"
        subtitle={fc.data ? `Tính đến ${fmtDate(fc.data.as_of)} · doanh số mới nhất đã nhập: ${fmtDate(fc.data.last_sale_date)}` : 'Gợi ý số lượng cần sản xuất từ tồn kho, hàng đang về và tốc độ bán.'}
        actions={canWrite ? (
          <Button disabled={selected.size === 0} onClick={() => { create.reset(); setConfirm(true) }}>
            <ClipboardPlus className="h-4 w-4" />Tạo lệnh từ gợi ý ({selected.size})
          </Button>
        ) : undefined}
      />
      <div className="space-y-4">
        <ReadOnlyNotice />
        {result && (
          <Notice tone={result.orders.length ? 'success' : 'warning'}>
            {result.orders.length ? <>Đã tạo {result.orders.length} lệnh Nháp: {result.orders.map((o) => <Link key={o.id} to="/production/orders" className="mr-2 font-medium underline">{o.number}</Link>)}. Kiểm tra rồi phát hành ở trang Lệnh sản xuất.</> : 'Không tạo lệnh nào.'}
            {result.skipped.length > 0 && <ul className="mt-1 list-disc pl-5">{result.skipped.map((s) => <li key={s.product_code}><b>{s.product_code}</b>: {s.reason}</li>)}</ul>}
          </Notice>
        )}
        <ErrorBox error={fc.error} onRetry={() => fc.refetch()} />
        {fc.isLoading && <Spinner />}

        {fc.data && (
          <>
            <section aria-label="Tổng hợp" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="Nguy cơ hết hàng" value={fc.data.counts['stockout-risk']} tone={fc.data.counts['stockout-risk'] ? 'bad' : 'neutral'} sub="Tồn + đang về không đủ cho thời gian sản xuất" />
              <Stat label="Sắp hết" value={fc.data.counts.low} sub="Đã chạm điểm đặt hàng" />
              <Stat label="Tồn dư" value={fc.data.counts.overstock} sub="Hơn 2 lần (sản xuất + tồn mục tiêu)" />
              <Stat label="Cần sản xuất" value={fc.data.to_produce} sub="Có số lượng gợi ý > 0" />
            </section>

            <Card>
              <div className="flex flex-wrap items-end gap-3">
                <label className="field block min-w-[12rem]">
                  <span>Tốc độ bán tính theo</span>
                  <select value={window_} onChange={(e) => setWindow(e.target.value as Window)}>
                    {(Object.keys(WINDOW_LABEL) as Window[]).map((w) => <option key={w} value={w}>{WINDOW_LABEL[w]}</option>)}
                  </select>
                </label>
                <label className="field block min-w-[10rem]">
                  <span>Trạng thái</span>
                  <select value={filter} onChange={(e) => setFilter(e.target.value as '' | ForecastStatus)}>
                    <option value="">Tất cả</option>
                    {STATUS_ORDER.map((s) => <option key={s} value={s}>{FORECAST_LABEL[s]}</option>)}
                  </select>
                </label>
                <label className="field block min-w-[12rem] flex-1">
                  <span>Tìm mã / tên sản phẩm</span>
                  <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="VD: MIU88" />
                </label>
                {canWrite && <Button variant="secondary" onClick={() => setSelected(new Set(needing.map((r) => r.product_code)))}>Chọn các mục cần sản xuất ({needing.length})</Button>}
                {selected.size > 0 && <Button variant="ghost" onClick={() => setSelected(new Set())}>Bỏ chọn</Button>}
              </div>
            </Card>

            <Card padded={false}>
              {items.length === 0 ? <div className="p-4"><Empty>Chưa có sản phẩm nào phù hợp. Sản phẩm xuất hiện khi có trong Dữ liệu gốc, có doanh số hoặc có tồn kho.</Empty></div> : (
                <Table head={[{ label: '' }, { label: 'Sản phẩm' }, { label: 'Tồn kho', right: true }, { label: 'Đang về', right: true }, { label: 'Nháp', right: true },
                  { label: 'Bán / ngày', right: true }, { label: 'Xu hướng', right: true }, { label: 'Ngày tồn', right: true }, { label: 'Điểm đặt hàng', right: true },
                  { label: 'Gợi ý SX', right: true }, { label: 'Trạng thái' }]}>
                  {items.map((r) => <ForecastRow key={r.product_code} r={r} canWrite={canWrite} checked={selected.has(r.product_code)} onCheck={() => toggle(r.product_code)}
                    expanded={open === r.product_code} onExpand={() => setOpen(open === r.product_code ? null : r.product_code)} />)}
                </Table>
              )}
            </Card>
            <ul className="space-y-1 text-xs text-ink-500">{fc.data.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          </>
        )}
      </div>

      <Modal open={confirm} title="Tạo lệnh sản xuất từ gợi ý" onClose={() => setConfirm(false)}
        footer={<><Button variant="secondary" onClick={() => setConfirm(false)}>Đóng</Button><Button loading={create.isPending} onClick={() => create.mutate()}>Tạo lệnh Nháp</Button></>}>
        <div className="space-y-3 text-sm">
          <p>Hệ thống tạo <b>mỗi nhà cung cấp mặc định một lệnh Nháp</b> (sản phẩm chưa có NCC vào một lệnh riêng). Máy chủ tính lại gợi ý ở thời điểm bấm; chưa gì được phát hành và chưa tác động tồn kho.</p>
          <ul className="max-h-60 divide-y divide-ink-100 overflow-y-auto rounded-lg border border-ink-100">
            {chosen.map((r) => (
              <li key={r.product_code} className="flex items-center justify-between gap-3 px-3 py-2">
                <span><b>{r.product_code}</b> <span className="text-ink-500">{r.supplier_name ?? 'Chưa có NCC'}</span></span>
                <span className="num">{r.suggested_after_drafts > 0 ? `${fmtNum(r.suggested_after_drafts)} cái` : <Badge>không cần</Badge>}</span>
              </li>
            ))}
          </ul>
          <p className="text-ink-500">Sẽ tạo tối đa {suppliers.size} lệnh. Sản phẩm đã có lệnh Nháp/đang chạy bao phủ nhu cầu sẽ được bỏ qua để không tạo trùng.</p>
          <ErrorBox error={create.error} />
        </div>
      </Modal>
    </>
  )
}

function ForecastRow({ r, canWrite, checked, onCheck, expanded, onExpand }:
  { r: ForecastItem; canWrite: boolean; checked: boolean; onCheck: () => void; expanded: boolean; onExpand: () => void }) {
  return (
    <Fragment>
      <tr className={r.status === 'stockout-risk' ? 'bg-rose-50/40' : undefined}>
        <Td>{canWrite && <input type="checkbox" checked={checked} onChange={onCheck} aria-label={`Chọn ${r.product_code}`} />}</Td>
        <Td>
          <button className="flex items-center gap-1 text-left font-medium text-ink-900 hover:text-brand-700" onClick={onExpand} aria-expanded={expanded} aria-label={`Giải thích số liệu ${r.product_code}`}>
            {expanded ? <ChevronDown className="h-4 w-4 shrink-0" /> : <ChevronRight className="h-4 w-4 shrink-0" />}{r.product_code}
          </button>
          <div className="pl-5 text-xs text-ink-500">{r.name || 'Chưa có trong Dữ liệu gốc'}{!r.configured && ' · mặc định'}</div>
        </Td>
        <Td right className={r.on_hand <= 0 ? 'text-rose-600' : ''}>{fmtNum(r.on_hand)}</Td>
        <Td right>{fmtNum(r.incoming)}</Td>
        <Td right className="text-ink-500">{r.draft_qty ? fmtNum(r.draft_qty) : '—'}</Td>
        <Td right>{fmtDec(r.velocity.used)}</Td>
        <Td right className={r.trend_pct != null && r.trend_pct < -0.2 ? 'text-rose-600' : r.trend_pct != null && r.trend_pct > 0.2 ? 'text-emerald-600' : ''}>{fmtTrend(r.trend_pct)}</Td>
        <Td right>{r.days_of_cover == null ? '—' : fmtDec(r.days_of_cover)}</Td>
        <Td right>{fmtNum(r.reorder_point)}</Td>
        <Td right className="font-semibold">{r.suggested_qty > 0 ? fmtNum(r.suggested_qty) : '—'}{r.est_value ? <div className="text-xs font-normal text-ink-500">{fmtVnd(r.est_value)}</div> : null}</Td>
        <Td><ForecastBadge status={r.status} /></Td>
      </tr>
      {expanded && (
        <tr className="bg-ink-50">
          <td colSpan={11} className="px-4 py-3 text-sm">
            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-500">Cách tính</div>
                <ol className="list-decimal space-y-1 pl-5">{r.explain.map((l) => <li key={l}>{l}</li>)}</ol>
              </div>
              <div>
                <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-500">Thông số đầu vào</div>
                <dl className="grid grid-cols-2 gap-x-4 gap-y-1">
                  <dt className="text-ink-500">Thời gian sản xuất</dt><dd className="num text-right">{r.settings.lead_time_days} ngày</dd>
                  <dt className="text-ink-500">Tồn an toàn</dt><dd className="num text-right">{fmtNum(r.settings.safety_stock_units)}</dd>
                  <dt className="text-ink-500">Tồn mục tiêu</dt><dd className="num text-right">{r.settings.target_cover_days} ngày</dd>
                  <dt className="text-ink-500">MOQ / bội số lô</dt><dd className="num text-right">{fmtNum(r.settings.moq)} / {fmtNum(r.settings.batch_size)}</dd>
                  <dt className="text-ink-500">Bán 7 / 14 / 30 ngày</dt><dd className="num text-right">{fmtDec(r.velocity.v7)} / {fmtDec(r.velocity.v14)} / {fmtDec(r.velocity.v30)}</dd>
                  <dt className="text-ink-500">Nhà cung cấp</dt><dd className="text-right">{r.supplier_name ?? '—'}</dd>
                  <dt className="text-ink-500">Gợi ý sau khi trừ lệnh Nháp</dt><dd className="num text-right">{fmtNum(r.suggested_after_drafts)}</dd>
                </dl>
                {!r.configured && <p className="mt-2 text-xs text-ink-500">Sản phẩm chưa có thiết lập riêng nên dùng giá trị mặc định. <Link to="/production/config" className="underline">Thiết lập sản phẩm</Link></p>}
              </div>
            </div>
          </td>
        </tr>
      )}
    </Fragment>
  )
}
