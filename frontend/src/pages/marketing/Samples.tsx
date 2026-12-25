import { useMutation } from '@tanstack/react-query'
import { Link2, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ExportReportButton, EMPTY_FILTERS, KocSummaryTable, ReportCharts, ReportFilterBar, ReportKpis, ReportWarnings, useSampleReport, type ReportFilters } from '../../components/marketing-report'
import { SAMPLE_STATUSES, SOURCE_LABEL, sampleTone, type SampleListData, type SampleRow } from '../../components/marketing-ref-model'
import { LinkOrderModal, SampleFormModal } from '../../components/marketing-sample-form'
import { ConfirmModal, Flash, ReadOnlyNote, useFlash, useInvalidateMk, useMkWrite } from '../../components/marketing-ui'
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Table, Td, ActionMenu, useConfirm } from '../../components/ui'
import { ApiError, del, get, post } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'
import { useKept } from '../../lib/kept'

type ColumnKey = 'code' | 'koc' | 'source' | 'status' | 'items' | 'tracking' | 'ship_cost' | 'total' | 'created' | 'agency' | 'carrier' | 'ship_date' | 'delivered' | 'extras' | 'booking' | 'order' | 'notes'
const COLUMNS: [ColumnKey, string, (s: SampleRow) => React.ReactNode, boolean?][] = [
  ['code', 'Mã đơn', (s) => <span className="font-medium">{s.code}</span>],
  ['koc', 'KOC nhận', (s) => <><Link to={`/marketing/kocs/${s.koc_id}`} className="text-brand-700 hover:underline">{s.koc_name}</Link><div className="text-xs text-ink-500">{s.username ? `@${s.username}` : ''}</div></>],
  ['source', 'Nguồn', (s) => SOURCE_LABEL[s.source_type]],
  ['status', 'Trạng thái', () => null],
  ['items', 'Sản phẩm', (s) => <div className="max-w-[14rem] text-xs">{s.items.map((i) => `${i.sku_code || i.product_code} × ${i.qty}`).join(', ')}</div>],
  ['tracking', 'Mã vận đơn', (s) => s.tracking || '—'],
  ['ship_cost', 'Phí ship', (s) => fmtNum(s.ship_cost), true],
  ['total', 'Tổng tiền đơn', (s) => <>{fmtNum(s.total_cost)}{s.missing_cost && <div><Badge tone="amber">Thiếu giá vốn</Badge></div>}</>, true],
  ['created', 'Ngày tạo', (s) => fmtDate(s.created_date)],
  ['agency', 'Agency', (s) => s.agency_name || '—'],
  ['carrier', 'Hãng vận chuyển', (s) => s.carrier || '—'],
  ['ship_date', 'Ngày xuất kho', (s) => fmtDate(s.ship_date)],
  ['delivered', 'Ngày giao', (s) => fmtDate(s.delivered_date)],
  ['extras', 'Đóng gói + khác', (s) => fmtNum(s.packing_cost + s.other_cost), true],
  ['booking', 'Booking', (s) => <span className="text-xs">{s.booking_label ?? '—'}</span>],
  ['order', 'Đơn nội bộ', (s) => (s.order ? <Link to="/orders/sales" className="text-xs text-brand-700 underline">{s.order.number} · {s.order.status_label}</Link> : '—')],
  ['notes', 'Ghi chú', (s) => <span className="text-xs">{s.notes || '—'}</span>],
]
const DEFAULT_COLUMNS: ColumnKey[] = ['code', 'koc', 'source', 'status', 'items', 'tracking', 'ship_cost', 'total', 'created']

export default function Samples() {
  const [ask, askDialog] = useConfirm()
  const canWrite = useMkWrite()
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const [filters, setFilters] = useKept<ReportFilters>('filters', EMPTY_FILTERS)
  const report = useSampleReport(filters)
  // the report rows carry no linked-order / booking labels: merge them from the sample list
  const list = useQuery({ queryKey: ['marketing', 'samples'], queryFn: () => get<SampleListData>('/marketing/samples') })
  const [view, setView] = useKept<'koc' | 'orders'>('view', 'orders')
  const [columns, setColumns] = useState<Set<ColumnKey>>(new Set(DEFAULT_COLUMNS))
  const [form, setForm] = useState<{ sample: SampleRow | null } | null>(null)
  const [linking, setLinking] = useState(false)
  const [archive, setArchive] = useState<SampleRow | null>(null)
  const d = report.data
  const extra = new Map((list.data?.items ?? []).map((s) => [s.id, s]))
  const rows = (d?.rows ?? []).map((r) => ({ ...r, ...(extra.get(r.id) ?? {}) }))
  const shown = COLUMNS.filter(([k]) => columns.has(k))

  const saved = (s: SampleRow, msg: string) => { if (s.warnings?.length) flash.warn(`${msg} ${s.warnings.join(' ')}`); else flash.ok(msg); invalidate() }
  const status = useMutation({ meta: { success: 'Đã đổi trạng thái đơn mẫu.' },
    mutationFn: ({ s, to }: { s: SampleRow; to: string }) => post<SampleRow>(`/marketing/samples/${s.id}/status`, { status: to, version: s.version }),
    onSuccess: (s) => saved(s, `${s.code} chuyển sang "${s.status}".`),
    onError: (e) => { if (e instanceof ApiError && e.status === 409) invalidate() },
  })
  const remove = useMutation({ mutationFn: (s: SampleRow) => del(`/marketing/samples/${s.id}`), onSuccess: () => { setArchive(null); flash.ok('Đã lưu trữ đơn mẫu.'); invalidate() } })
  const adopt = useMutation({ mutationFn: () => post<{ adopted: number; skipped: string[] }>('/marketing/samples/adopt-legacy'), onSuccess: (r) => { flash.ok(`Đã chuyển ${r.adopted} liên kết cũ thành đơn mẫu${r.skipped.length ? `, bỏ qua ${r.skipped.length}` : ''}.`); invalidate() } })

  return (
    <>
      <PageHeader title="Đơn hàng mẫu" subtitle="Theo dõi hàng gửi KOC từ lúc tạo đến khi giao, chi phí và cơ cấu SKU. Booking không bắt buộc."
        actions={<><ExportReportButton kind="samples" filters={filters} label="Xuất Excel (3 sheet)" />{canWrite && <><Button variant="secondary" onClick={() => setLinking(true)}><Link2 className="h-4 w-4" />Gắn đơn có sẵn</Button><Button onClick={() => setForm({ sample: null })}><Plus className="h-4 w-4" />Tạo đơn mẫu</Button></>}</>} />
      <div className="space-y-6">
        {!canWrite && <ReadOnlyNote />}
        <Flash items={flash.items} />
        {!!list.data?.legacy_pending && <Notice tone="warning">Còn {list.data.legacy_pending} đơn nội bộ gắn theo cách cũ chưa thành đơn mẫu nên chưa có trong báo cáo.{canWrite && <Button size="sm" variant="secondary" className="ml-2" loading={adopt.isPending} onClick={() => ask({ title: 'Chuyển thành đơn mẫu?', confirmLabel: 'Chuyển tất cả', body: <>Tạo đơn mẫu cho <b>{list.data?.legacy_pending}</b> đơn nội bộ đang gắn theo cách cũ. Các đơn này sẽ được tính vào báo cáo.</>, onConfirm: () => adopt.mutate() })}>Chuyển thành đơn mẫu</Button>}</Notice>}
        <ErrorBox error={report.error ?? list.error ?? status.error ?? adopt.error} onRetry={() => { void report.refetch(); void list.refetch() }} />
        <ReportFilterBar f={filters} onChange={setFilters} data={d} />
        {report.isLoading && <Spinner />}
        {d && (
          <>
            <ReportWarnings d={d} />
            <ReportKpis d={d} />
            <ReportCharts d={d} f={filters} onChange={setFilters} />
            <Card padded={false} title={`Danh sách gửi mẫu (${rows.length} / ${d.total_samples} đơn)`}
              actions={<><Button size="sm" variant={view === 'orders' ? 'primary' : 'ghost'} onClick={() => setView('orders')}>Theo từng đơn</Button><Button size="sm" variant={view === 'koc' ? 'primary' : 'ghost'} onClick={() => setView('koc')}>Theo KOC</Button></>}>
              {view === 'koc' ? <KocSummaryTable rows={d.kocs} /> : (
                <>
                  <details className="px-4 py-2 text-sm"><summary className="cursor-pointer font-medium">Cột hiển thị ({shown.length})</summary>
                    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">{COLUMNS.map(([k, label]) => <label key={k} className="flex items-center gap-1.5"><input type="checkbox" checked={columns.has(k)} onChange={() => setColumns((s) => { const n = new Set(s); if (!n.has(k)) n.add(k); else if (n.size > 1) n.delete(k); return n })} />{label}</label>)}<Button size="sm" variant="ghost" onClick={() => setColumns(new Set(DEFAULT_COLUMNS))}>Mặc định</Button></div>
                  </details>
                  {rows.length === 0 ? <div className="p-4"><Empty>{d.total_samples ? 'Không có đơn khớp bộ lọc.' : 'Chưa có đơn mẫu.'}</Empty></div> : (
                    <Table paginate unit="đơn" resetKey={JSON.stringify(filters)} head={[...shown.map(([, label, , right]) => ({ label, right })), ...(canWrite ? [{ label: 'Thao tác', right: true }] : [])]}>
                      {rows.map((s) => (
                        <tr key={s.id} className={s.status === 'Đã hủy' ? 'opacity-60' : ''}>
                          {shown.map(([k, , render, right]) => <Td key={k} right={right}>{k !== 'status' ? render(s) : canWrite ? (
                            <select className="!w-auto min-w-[10rem]" aria-label={`Trạng thái ${s.code}`} value={s.status} disabled={status.isPending} onChange={(e) => { const to = e.target.value; if (to !== 'Đã hủy') status.mutate({ s, to }); else ask({ title: `Hủy đơn mẫu ${s.code}?`, confirmLabel: 'Hủy đơn mẫu', variant: 'danger', body: 'Đơn chuyển sang Đã hủy và không còn tính vào chi phí gửi mẫu.', onConfirm: () => status.mutate({ s, to }) }) }}>{SAMPLE_STATUSES.map((x) => <option key={x}>{x}</option>)}</select>
                          ) : <Badge tone={sampleTone(s.status)}>{s.status}</Badge>}</Td>)}
                          {canWrite && <Td right><ActionMenu label={`Thao tác với đơn mẫu ${s.code}`} actions={[
                            { label: 'Sửa đơn mẫu', icon: Pencil, onSelect: () => setForm({ sample: s }) },
                            { label: 'Lưu trữ', icon: Trash2, danger: true, onSelect: () => { remove.reset(); setArchive(s) } },
                          ]} /></Td>}
                        </tr>
                      ))}
                    </Table>
                  )}
                </>
              )}
            </Card>
            <Notice tone="info"><ul className="space-y-0.5">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul></Notice>
          </>
        )}
      </div>
      {form && <SampleFormModal sample={form.sample} onClose={() => setForm(null)} onSaved={(s) => { setForm(null); saved(s, `Đã lưu đơn mẫu ${s.code}.`) }} />}
      {linking && <LinkOrderModal onClose={() => setLinking(false)} onSaved={(s) => { setLinking(false); saved(s, `Đã gắn đơn, tạo đơn mẫu ${s.code}.`) }} />}
      {archive && <ConfirmModal title="Lưu trữ đơn mẫu" confirmLabel="Lưu trữ" variant="danger" loading={remove.isPending} error={remove.error} onClose={() => setArchive(null)} onConfirm={() => remove.mutate(archive)}>
        Đơn mẫu <strong>{archive.code}</strong> sẽ ẩn khỏi mọi danh sách và báo cáo (lịch sử vẫn giữ). Đơn nội bộ do đơn mẫu tạo mà còn Nháp sẽ bị hủy; nếu hàng đã xuất, hãy chuyển sang "Đã hủy" trước. Đơn gắn từ Đơn hàng chỉ được gỡ liên kết.
      </ConfirmModal>}
      {askDialog}
    </>
  )
}
