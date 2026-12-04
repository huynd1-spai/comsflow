import { FlowHeader } from '../../components/returns-flow'
import { ContactsPanel, DeliveryHub } from '../../components/returns-delivery-hub'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Link2, RefreshCw, UserPlus } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PeriodPicker, Spinner, Stat, Table, Td, toastResult, Pagination, Copyable } from '../../components/ui'
import { CaseTable, OfficeOnly, useReturnCarriers, useReturnMembers, useReturnWarehouses, useReturnsAccess } from '../../components/returns-parts'
import {
  MATCH_NAME, SOURCE_NAME, channelLabel, downloadFile, fmtDateTime, type CaseBrief, type CasesPage, type Receipt,
} from '../../components/returns-model'
import { usePeriod } from '../../context/PeriodContext'
import { get, post } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct } from '../../lib/format'
import { useKept } from '../../lib/kept'
import { usePageSize } from '../../lib/prefs'

const TABS = [['delivery', 'Danh sách đơn'], ['contacts', 'Danh bạ giao hoàn'], ['check', 'Chưa nhận – cần kiểm tra'], ['ledger', 'Sổ nhận thực tế'], ['differences', 'Chênh lệch & đơn chưa có hồ sơ']] as const
type Tab = (typeof TABS)[number][0]

export default function ReturnsReconcile() {
  const [params, setParams] = useSearchParams()
  const tab: Tab = TABS.find(([id]) => id === params.get('tab'))?.[0] ?? 'delivery'
  return (
    <>
      <FlowHeader title="Đối soát giao hoàn, theo đúng đầu mối." subtitle="Đối chiếu theo từng hồ sơ và kiện: cái gì lẽ ra đã về mà chưa có bằng chứng, và cái gì đã về mà chưa có nguồn." />
      <OfficeOnly>
        <div role="tablist" className="mb-4 flex flex-wrap gap-1 border-b border-ink-100">
          {TABS.map(([id, name]) => (
            <button key={id} role="tab" type="button" aria-selected={tab === id} onClick={() => setParams({ tab: id })}
              className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === id ? 'border-brand-500 font-semibold text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}>{name}</button>
          ))}
        </div>
        {tab === 'delivery' && <DeliveryHub />}
        {tab === 'contacts' && <ContactsPanel />}
        {tab === 'check' && <NeedsCheck />}
        {tab === 'ledger' && <Ledger />}
        {tab === 'differences' && <Differences />}
      </OfficeOnly>
    </>
  )
}

// ---------------------------------------------------------------- the follow-up list, one export per filter, bulk assignment

function NeedsCheck() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { canManage } = useReturnsAccess()
  const carriers = useReturnCarriers()
  const members = useReturnMembers()
  const [carrier, setCarrier] = useKept('NeedsCheck.carrier', '')
  const [from, setFrom] = useKept('NeedsCheck.from', '')
  const [to, setTo] = useKept('NeedsCheck.to', '')
  const [dateType, setDateType] = useKept('NeedsCheck.dateType', 'requested')
  const [order, setOrder] = useKept('NeedsCheck.order', 'oldest')
  const [picked, setPicked] = useState<Record<string, CaseBrief>>({})
  const [assigning, setAssigning] = useState(false)
  const [assignee, setAssignee] = useState('')
  const [reason, setReason] = useState('')
  const [exportError, setExportError] = useState<unknown>(null)
  const filters = { carrier, date_type: dateType, date_from: from, date_to: to }
  const list = useQuery({
    queryKey: ['returns', 'cases', 'check', filters, order],
    queryFn: () => get<CasesPage>('/returns/cases', { ...filters, state: 'needs_check', order, limit: 200 }),
  })
  const chosen = Object.values(picked)
  const assign = useMutation({ meta: { success: 'Đã gán kiện hoàn vào hồ sơ.' },
    mutationFn: () => post<{ updated: number }>('/returns/assign', { items: chosen.map((c) => ({ id: c.id, version: c.version })), assigned_to: assignee || null, reason }),
    onSuccess: () => { setAssigning(false); setPicked({}); setReason(''); void qc.invalidateQueries({ queryKey: ['returns'] }) },
  })
  const toggle = (c: CaseBrief) => setPicked((cur) => {
    const next = { ...cur }
    if (next[c.id]) delete next[c.id]
    else if (Object.keys(next).length < 50) next[c.id] = c
    return next
  })
  const clear = () => setPicked({})
  return (
    <div className="space-y-6">
      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Hãng vận chuyển" className="w-full sm:w-52"><select value={carrier} onChange={(e) => { setCarrier(e.target.value); clear() }}><option value="">Tất cả</option>{(carriers.data ?? []).map((c) => <option key={c.id} value={c.name}>{c.name}</option>)}</select></Field>
          <Field label="Loại ngày"><select value={dateType} onChange={(e) => setDateType(e.target.value)}><option value="requested">Ngày phát sinh hoàn</option><option value="ordered">Ngày đặt đơn</option><option value="cancelled">Ngày hủy</option><option value="imported">Ngày nhập hệ thống</option></select></Field>
          <Field label="Từ ngày"><input type="date" value={from} onChange={(e) => { setFrom(e.target.value); clear() }} /></Field>
          <Field label="Đến ngày"><input type="date" value={to} onChange={(e) => { setTo(e.target.value); clear() }} /></Field>
          <Field label="Sắp xếp"><select value={order} onChange={(e) => setOrder(e.target.value)}><option value="oldest">Cũ nhất trước</option><option value="carrier">Theo hãng</option><option value="value">Giá trị cao trước</option><option value="overdue">Theo ngày dự kiến về</option></select></Field>
        </div>
        <p className="mt-2 text-xs text-ink-500">Không chọn ngày = toàn bộ hồ sơ đang mở. Gồm cả “nghi thất lạc” và “đã xác nhận mất”.</p>
      </Card>
      <Card padded={false} title={`${fmtNum(list.data?.total ?? 0)} hồ sơ cần kiểm tra`}
        actions={canManage ? (
          <>
            <Button size="sm" variant="secondary" disabled={!chosen.length} onClick={() => { assign.reset(); setAssigning(true) }}><UserPlus className="h-4 w-4" />Phân công ({chosen.length}/50)</Button>
            <Button size="sm" disabled={!list.data?.total} onClick={() => { setExportError(null); downloadFile('/returns/reports/needs-check.xlsx', 'don-chua-nhan.xlsx', filters).catch(setExportError) }}><Download className="h-4 w-4" />Xuất Excel gửi ĐVVC</Button>
          </>
        ) : undefined}>
        <div className="p-4">
          <ErrorBox error={list.error ?? exportError} />
          {list.isLoading ? <Spinner /> : <CaseTable rows={list.data?.items ?? []} onOpen={(id) => navigate(`/returns/cases?case=${id}`)} empty="Không có hồ sơ nào đang thiếu bằng chứng nhận." selection={canManage ? { picked: new Set(Object.keys(picked)), toggle } : undefined} />}
          {(list.data?.total ?? 0) > 200 && <p className="mt-2 text-xs text-ink-500">Hiển thị 200 hồ sơ đầu; file Excel gồm toàn bộ hồ sơ theo bộ lọc.</p>}
          <p className="mt-2 text-xs text-ink-500">File Excel mỗi hãng một trang, mã giữ dạng văn bản, không có thông tin khách hàng; 5 cột vàng cuối để hãng trả lời.</p>
        </div>
      </Card>
      <Modal open={assigning} title={`Phân công ${chosen.length} hồ sơ`} onClose={() => setAssigning(false)}
        footer={<><Button variant="secondary" onClick={() => setAssigning(false)}>Đóng</Button><Button loading={assign.isPending} disabled={reason.trim().length < 8} onClick={() => assign.mutate()}>Phân công</Button></>}>
        <div className="space-y-3">
          <Field label="Người phụ trách"><select value={assignee} onChange={(e) => setAssignee(e.target.value)}><option value="">— Bỏ phân công —</option>{(members.data ?? []).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></Field>
          <Field label="Lý do (ít nhất 8 ký tự) *"><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          <p className="text-xs text-ink-500">Nếu một hồ sơ vừa bị người khác sửa, không hồ sơ nào được phân công; hãy tải lại rồi chọn lại.</p>
          <ErrorBox error={assign.error} />
        </div>
      </Modal>
    </div>
  )
}

// ---------------------------------------------------------------- physical receipt ledger

function Ledger() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { canManage } = useReturnsAccess()
  const warehouses = useReturnWarehouses()
  const [state, setState] = useKept('Ledger.state', 'waiting')
  const [q, setQ] = useKept('Ledger.q', '')
  const [linking, setLinking] = useState<Receipt | null>(null)
  const setInfo = toastResult
  const [pageSize, setPageSize] = usePageSize()
  const [page, setPage] = useKept('Ledger.page', 1)
  const list = useQuery({ queryKey: ['returns', 'receipts', state, q, page, pageSize], queryFn: () => get<{ total: number; items: Receipt[] }>('/returns/receipts', { match_state: state, q, limit: pageSize, offset: (page - 1) * pageSize }), placeholderData: (prev) => prev })
  const total = list.data?.total
  useEffect(() => { if (total !== undefined && page > 1 && (page - 1) * pageSize >= total) setPage(1) }, [total, page, pageSize, setPage])
  const rematch = useMutation({
    mutationFn: () => post<{ matched: number; ambiguous: number; checked: number }>('/returns/receipts/reconcile'),
    onSuccess: (r) => { setInfo(`Đã kiểm ${fmtNum(r.checked)} bản ghi: ghép được ${fmtNum(r.matched)}, cần xác minh ${fmtNum(r.ambiguous)}.`); void qc.invalidateQueries({ queryKey: ['returns'] }) },
  })
  const warehouseName = (id: number) => warehouses.data?.find((w) => w.id === id)?.name ?? ''
  return (
    <Card padded={false} title={`Sổ nhận thực tế (${fmtNum(list.data?.total ?? 0)})`}
      actions={(
        <>
          <input className="!w-44" aria-label="Tìm mã trong sổ" placeholder="Tìm mã…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1) }} />
          <select className="!w-auto" aria-label="Trạng thái đối chiếu" value={state} onChange={(e) => { setState(e.target.value); setPage(1) }}><option value="waiting">Chờ đối chiếu</option><option value="">Tất cả</option><option value="matched">Đã ghép</option><option value="unmatched">Chưa có nguồn</option><option value="ambiguous">Cần xác minh</option></select>
          {canManage && <Button size="sm" variant="secondary" loading={rematch.isPending} onClick={() => rematch.mutate()}><RefreshCw className="h-4 w-4" />Đối chiếu lại</Button>}
        </>
      )}>
      <div className="space-y-3 p-4">
        <p className="text-sm text-ink-500">Mỗi dòng là bằng chứng một kiện đã về kho (quét tại trạm hoặc file kho đã nhận). Bản ghi tự ghép khi đúng mã, đúng kho và chỉ khớp một hồ sơ; không ghép theo tên, ngày hay giá trị.</p>
        <ErrorBox error={list.error ?? rematch.error} />
        {list.isLoading && <Spinner />}
        {list.data && list.data.items.length === 0 && <Empty>Không có bản ghi nào.</Empty>}
        {list.data && list.data.items.length > 0 && (
          <Table head={[{ label: 'Nhận lúc' }, { label: 'Mã vận đơn / mã đơn' }, { label: 'Kho' }, { label: 'Người nhận' }, { label: 'ĐVVC / người giao' }, { label: 'Nguồn' }, { label: 'SKU nhận' }, { label: 'Đối chiếu' }, { label: '' }]}>
            {list.data.items.map((r) => (
              <tr key={r.id} className={r.active ? '' : 'text-ink-500'}>
                <Td className="num whitespace-nowrap">{fmtDateTime(r.received_at)}</Td>
                <Td><div className="font-mono"><Copyable value={r.tracking_code} label="mã vận đơn">{r.tracking_code || '—'}</Copyable></div><div className="text-xs text-ink-500">{r.order_code}{r.shop ? ` · ${r.shop}` : ''}</div></Td>
                <Td>{warehouseName(r.warehouse_id)}</Td>
                <Td>{r.employee_source || r.by}</Td>
                <Td>{[r.carrier_name, r.courier_name].filter(Boolean).join(' · ') || '—'}</Td>
                <Td>{SOURCE_NAME[r.source] ?? r.source}</Td>
                <Td className="text-xs">{r.sku_evidence.map((e) => `${e.sku} × ${e.quantity}`).join(', ') || '—'}</Td>
                <Td>
                  {!r.active ? <Badge tone="gray">Đã hoàn tác</Badge> : <Badge tone={r.match_state === 'matched' ? 'green' : 'amber'}>{MATCH_NAME[r.match_state] ?? r.match_state}</Badge>}
                  {r.case_id && <button type="button" className="ml-2 text-xs text-brand-700 underline" onClick={() => navigate(`/returns/cases?case=${r.case_id}`)}>{r.case_number}</button>}
                </Td>
                <Td>{canManage && r.active && r.match_state !== 'matched' && <Button size="sm" variant="secondary" onClick={() => setLinking(r)}><Link2 className="h-4 w-4" />Ghép tay</Button>}</Td>
              </tr>
            ))}
          </Table>
        )}
      </div>
      {(list.data?.total ?? 0) > 0 && <Pagination page={page} pageSize={pageSize} total={list.data!.total} unit="bản ghi" busy={list.isFetching} onPage={setPage} onPageSize={(n) => { setPageSize(n); setPage(1) }} />}
      {linking && <LinkDialog receipt={linking} onClose={() => setLinking(null)} onDone={() => { setLinking(null); void qc.invalidateQueries({ queryKey: ['returns'] }) }} />}
    </Card>
  )
}

function LinkDialog({ receipt, onClose, onDone }: { receipt: Receipt; onClose: () => void; onDone: () => void }) {
  const [search, setSearch] = useState(receipt.tracking_code || receipt.order_code)
  const [caseId, setCaseId] = useState('')
  const [parcelId, setParcelId] = useState('')
  const [reason, setReason] = useState('')
  const found = useQuery({ queryKey: ['returns', 'cases', 'link', search], queryFn: () => get<CasesPage>('/returns/cases', { q: search, limit: 20 }), enabled: search.trim().length >= 3 })
  const chosen = found.data?.items.find((c) => c.id === caseId)
  const detail = useQuery({ queryKey: ['returns', 'case', caseId], queryFn: () => get<{ parcels: { id: string; tracking_code: string; active: boolean }[] }>(`/returns/cases/${caseId}`), enabled: !!caseId })
  const parcels = (detail.data?.parcels ?? []).filter((p) => p.active && (!receipt.tracking_code || p.tracking_code === receipt.tracking_code))
  const verify = useMutation({ meta: { success: 'Đã xác nhận kết quả kiểm đếm.' },
    mutationFn: () => post(`/returns/receipts/${receipt.id}/verify`, { version: receipt.version, case_id: caseId, parcel_id: parcelId || parcels[0]?.id || null, reason }),
    onSuccess: onDone,
  })
  return (
    <Modal open wide title={`Ghép bản ghi nhận ${receipt.tracking_code || receipt.order_code}`} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button loading={verify.isPending} disabled={!chosen || reason.trim().length < 8} onClick={() => verify.mutate()}>Xác nhận ghép</Button></>}>
      <div className="space-y-3 text-sm">
        <Field label="Tìm hồ sơ (mã đơn, mã yêu cầu, mã vận đơn)"><input value={search} onChange={(e) => { setSearch(e.target.value); setCaseId('') }} /></Field>
        {found.data && found.data.items.length === 0 && <p className="text-ink-500">Không tìm thấy hồ sơ. Nếu mã vận đơn chưa có trong hồ sơ nào, thêm mã vào hồ sơ đúng (Xử lý hậu mãi) hoặc nhập file hoàn của sàn.</p>}
        <ul className="max-h-48 divide-y divide-ink-100 overflow-y-auto">
          {found.data?.items.map((c) => (
            <li key={c.id}><label className="flex items-center gap-2 py-2"><input type="radio" name="case" checked={caseId === c.id} onChange={() => { setCaseId(c.id); setParcelId('') }} /><span><b>{c.number}</b> · {channelLabel(c.order_channel)} {c.shop} · đơn {c.order_number} · {c.tracking_codes.join(', ') || 'chưa có mã'} · {c.state_label}</span></label></li>
          ))}
        </ul>
        {parcels.length > 1 && <Field label="Kiện"><select value={parcelId} onChange={(e) => setParcelId(e.target.value)}>{parcels.map((p) => <option key={p.id} value={p.id}>{p.tracking_code}</option>)}</select></Field>}
        <Field label="Căn cứ xác minh (ít nhất 8 ký tự) *"><textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <ErrorBox error={verify.error} />
      </div>
    </Modal>
  )
}

// ---------------------------------------------------------------- quantity differences and orders without a case

interface ReconcileData {
  summary: {
    required_cases: number; received_cases: number; receive_rate: number | null; needs_check: number; overdue: number; waiting_receipts: number
    shared_codes: number; mismatch_cases: number; short_units: number; excess_units: number; orders_without_case: number
  }
  mismatch: CaseBrief[]
  orders_without_case: { channel: string; order_number: string; date: string; qty: number }[]
  shared_codes: { tracking_code: string; cases: number }[]
  ageing_expected: { bucket: string; count: number }[]; ageing_uninspected: { bucket: string; count: number }[]; notes: string[]
}

function Differences() {
  const { from, to } = usePeriod()
  const navigate = useNavigate()
  const [cancelled, setCancelled] = useState(false)
  const q = useQuery({ queryKey: ['returns', 'reconcile', from, to, cancelled], queryFn: () => get<ReconcileData>('/returns/reconcile', { date_from: from, date_to: to, include_cancelled_orders: cancelled }) })
  const d = q.data
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <PeriodPicker />
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={cancelled} onChange={(e) => setCancelled(e.target.checked)} />Tính cả đơn hủy của module Đơn hàng</label>
      </div>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && (
        <>
          <section className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat label="Tỷ lệ đã nhận (hồ sơ cần hàng về)" value={d.summary.receive_rate == null ? '—' : fmtPct(d.summary.receive_rate)} sub={`${fmtNum(d.summary.received_cases)} / ${fmtNum(d.summary.required_cases)} trong kỳ`} />
            <Stat label="Chưa nhận – cần kiểm tra" value={fmtNum(d.summary.needs_check)} sub={`${fmtNum(d.summary.overdue)} quá ngày dự kiến`} tone={d.summary.needs_check ? 'bad' : 'neutral'} />
            <Stat label="Bản ghi nhận chờ đối chiếu" value={fmtNum(d.summary.waiting_receipts)} sub={`${fmtNum(d.summary.shared_codes)} mã dùng chung nhiều hồ sơ`} />
            <Stat label="Hồ sơ lệch số lượng" value={fmtNum(d.summary.mismatch_cases)} sub={`thiếu ${fmtNum(d.summary.short_units)} · dư ${fmtNum(d.summary.excess_units)} sản phẩm`} tone={d.summary.mismatch_cases ? 'bad' : 'neutral'} />
          </section>
          <Card title={`Đã kiểm nhưng lệch số lượng (${fmtNum(d.mismatch.length)})`} padded={false}><CaseTable rows={d.mismatch} onOpen={(id) => navigate(`/returns/cases?case=${id}`)} empty="Không có hồ sơ lệch số lượng." /></Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title={`Đơn hoàn ở module Đơn hàng chưa có hồ sơ (${fmtNum(d.summary.orders_without_case)})`} padded={false}>
              <div className="p-4">{d.orders_without_case.length === 0 ? <Empty>Mọi đơn hoàn đều đã có hồ sơ.</Empty> : (
                <Table head={[{ label: 'Kênh' }, { label: 'Mã đơn' }, { label: 'Ngày' }, { label: 'SL', right: true }]}>
                  {d.orders_without_case.map((o) => <tr key={`${o.channel}-${o.order_number}`}><Td>{channelLabel(o.channel)}</Td><Td className="font-mono"><Copyable value={o.order_number} label="mã đơn">{o.order_number}</Copyable></Td><Td>{fmtDate(o.date)}</Td><Td right>{fmtNum(o.qty)}</Td></tr>)}
                </Table>
              )}</div>
            </Card>
            <div className="space-y-4">
              <Card title="Mã vận đơn nằm ở nhiều hồ sơ">{d.shared_codes.length === 0 ? <p className="text-sm text-ink-500">Không có.</p> : <ul className="text-sm">{d.shared_codes.map((s) => <li key={s.tracking_code} className="flex justify-between py-0.5"><span className="font-mono">{s.tracking_code}</span><span>{s.cases} hồ sơ</span></li>)}</ul>}</Card>
              <Card title="Tuổi hồ sơ chưa nhận / chưa kiểm (ngày)">
                <Table head={[{ label: 'Nhóm' }, { label: 'Chưa nhận', right: true }, { label: 'Đã nhận chưa kiểm', right: true }]}>
                  {d.ageing_expected.map((b, i) => <tr key={b.bucket}><Td>{b.bucket}</Td><Td right>{b.count}</Td><Td right>{d.ageing_uninspected[i]?.count ?? 0}</Td></tr>)}
                </Table>
              </Card>
            </div>
          </div>
          <Notice tone="info"><ul className="list-disc pl-5">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul></Notice>
        </>
      )}
    </div>
  )
}
