import { FlowHeader } from '../../components/returns-flow'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileUp, Plus, Trash2, Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PeriodPicker, Spinner, Stat, Table, Td, Copyable, buttonClass } from '../../components/ui'
import { V25Import } from '../../components/returns-v25-import'
import { OfficeOnly, ReadOnlyNotice, useReturnWarehouses, useReturnsAccess, useReturnsConfig } from '../../components/returns-parts'
import { channelLabel, errText, fmtDateTime, labelOf, type ReturnCase } from '../../components/returns-model'
import { usePeriod } from '../../context/PeriodContext'
import { get, post, upload } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

const TABS = [['files', 'File nguồn'], ['orders', 'Từ module Đơn hàng'], ['manual', 'Tạo hồ sơ thủ công'], ['history', 'Lịch sử nhập'], ['v25', 'Nhập từ app V25']] as const
type Tab = (typeof TABS)[number][0]

export default function ReturnsImportData() {
  const [params, setParams] = useSearchParams()
  const { canManage } = useReturnsAccess()
  const tab: Tab = TABS.find(([id]) => id === params.get('tab'))?.[0] ?? 'files'
  return (
    <>
      <FlowHeader title="Một nơi nhập, mọi đơn hàng." subtitle="File hoàn của sàn, file đơn giao thất bại, file kho đã nhận. Nhập lại file mới hơn sẽ cập nhật nguồn, không đụng tới việc kho đã làm." step="import" />
      <OfficeOnly>
        {!canManage && <div className="mb-4"><ReadOnlyNotice /></div>}
        <div role="tablist" className="mb-4 flex flex-wrap gap-1 border-b border-ink-100">
          {TABS.filter(([id]) => canManage || id === 'history').map(([id, name]) => (
            <button key={id} role="tab" type="button" aria-selected={tab === id} onClick={() => setParams({ tab: id })}
              className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === id ? 'border-brand-500 font-semibold text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}>{name}</button>
          ))}
        </div>
        {!canManage || tab === 'history' ? <History /> : tab === 'v25' ? <V25Import /> : tab === 'files' ? <SourceFile /> : tab === 'orders' ? <FromOrders /> : <Manual />}
      </OfficeOnly>
    </>
  )
}

// ---------------------------------------------------------------- the three kinds of source file

interface Change { sku: string; field: string; before?: unknown; after?: unknown; financial: boolean }
const FIELD_NAME: Record<string, string> = {
  status: 'Trạng thái sàn', substatus: 'Trạng thái phụ', type: 'Loại yêu cầu', tracking: 'Vận đơn hoàn', source_carrier: 'Hãng trong file', seller_sku: 'Seller SKU',
  quantity: 'Số lượng', unit_amount: 'Đơn giá', order_amount: 'Giá trị đơn', name: 'Tên sản phẩm', variant: 'Phân loại', reason: 'Lý do', refundAmount: 'Tiền hoàn',
  refund_amount: 'Tiền hoàn', return_value: 'Giá trị hàng hoàn', returnValue: 'Giá trị hàng hoàn', requested: 'Ngày yêu cầu',
}
const changeText = (c: Change) => `${FIELD_NAME[c.field] ?? c.field}${c.sku ? ` (${c.sku})` : ''}`
interface PreviewRow {
  key: string; order: string; tracking: string[]; lines: { sku: string; variant: string; quantity: number }[]; date: string | null; status: string
  obligation_label: string | null; case_number: string | null; outcome: 'new' | 'update' | 'unchanged'; changes: Change[]; has_error: boolean
}
interface Preview {
  kind: string; filename: string; sheet: string; headers: string[]; mapping: Record<string, string>; ambiguous: Record<string, string[]>
  fields: Record<string, string>; required: string[]; tiktok: boolean; shopee?: boolean
  excluded?: { code: string; status: string; substatus: string; message: string; count: number }[]
  summary: {
    rows: number; valid: number; errors: number; duplicates: number; requests: number; orders: number; tracking: number; new_requests: number
    existing_requests: number; unchanged: number; status_changes: number; financial_changes: number; warnings: number; from_date: string | null; to_date: string | null
  }
  rows: PreviewRow[]; errors: { row: number; message: string }[]; warnings: { row: number; message: string }[]; fingerprint: string
  reused: boolean; can_commit: boolean
}
interface Result { reused: boolean; created: number; updated: number; unchanged: number; receipts: number; matched: number; ambiguous: number; superseded: number }

const KIND_HELP: Record<string, string> = {
  customer_return: 'File Trả hàng / Hoàn tiền tải từ sàn. Mỗi yêu cầu hoàn (không phải mỗi đơn) là một hồ sơ.',
  delivery_failed: 'File đơn giao thất bại / hàng giao lại về kho.',
  warehouse_receipt: 'File kho đã nhận thực tế (mã vận đơn hoặc mã đơn, thời điểm nhận, SKU và số lượng nếu có). Chỉ tạo bằng chứng trong sổ nhận, không tạo hồ sơ.',
}
const show = (v: unknown) => (v === null || v === undefined || v === '' ? '—' : typeof v === 'object' ? JSON.stringify(v) : String(v))

function SourceFile() {
  const qc = useQueryClient()
  const cfg = useReturnsConfig()
  const warehouses = useReturnWarehouses()
  const [kind, setKind] = useState('customer_return')
  const [channel, setChannel] = useState('tiktok')
  const [shop, setShop] = useState('')
  const [warehouse, setWarehouse] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [preview, setPreview] = useState<Preview | null>(null)
  const [done, setDone] = useState<Result | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const warehouseId = warehouse || String(warehouses.data?.[0]?.id ?? '')
  const ready = !!file && !!warehouseId
  const [dragging, setDragging] = useState(false)
  const pick = (f: File | null) => { setFile(f); setMapping({}); setPreview(null); setDone(null); read.reset(); commit.reset(); if (f) window.setTimeout(() => read.mutate({}), 0) }
  const form = (m: Record<string, string>, fingerprint?: string) => {
    const fd = new FormData()
    fd.append('file', file!)
    fd.append('kind', kind)
    fd.append('channel', channel)
    fd.append('shop', shop.trim())
    fd.append('warehouse_id', warehouseId)
    if (Object.keys(m).length) fd.append('mapping', JSON.stringify(m))
    if (fingerprint) fd.append('fingerprint', fingerprint)
    return fd
  }
  const read = useMutation({
    mutationFn: async (m: Record<string, string>) => {
      try { return await upload<Preview>('/returns/import/preview', form(m)) } catch (e) {
        // the server names the channel it recognised: switch and read again instead of making the person choose first
        if (channel !== 'shopee' && /Shopee/.test(errText(e))) { setChannel('shopee'); const fd = form(m); fd.set('channel', 'shopee'); return await upload<Preview>('/returns/import/preview', fd) }
        if (channel !== 'tiktok' && /TikTok/.test(errText(e))) { setChannel('tiktok'); const fd = form(m); fd.set('channel', 'tiktok'); return await upload<Preview>('/returns/import/preview', fd) }
        throw e
      }
    },
    onSuccess: (r) => { setPreview(r); setDone(null) } })
  const commit = useMutation({
    mutationFn: () => upload<Result>('/returns/import/commit', form(mapping, preview!.fingerprint)),
    onSuccess: (r) => { setDone(r); setPreview(null); setFile(null); setMapping({}); if (input.current) input.current.value = ''; void qc.invalidateQueries({ queryKey: ['returns'] }) },
  })
  const stale = () => { setPreview(null); setDone(null); read.reset(); commit.reset() }
  const remap = (field: string, header: string) => {
    const next = { ...(preview?.mapping ?? {}), ...mapping, [field]: header }
    if (!header) delete next[field]
    setMapping(next)
    read.mutate(next)
  }
  const s = preview?.summary

  return (
    <div className="space-y-6">
      <Card title="Nhập dữ liệu TikTok / Shopee" description="Chọn file để tự đọc khoảng ngày. Kiểm tra và xác nhận trước khi ghi.">
        <div className="space-y-4">
          <div role="button" tabIndex={0} aria-label="Kéo thả hoặc chọn file CSV / Excel"
            onClick={() => input.current?.click()} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.current?.click() } }}
            onDragOver={(e) => { e.preventDefault(); setDragging(true) }} onDragLeave={() => setDragging(false)}
            onDrop={(e) => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files?.[0] ?? null) }}
            className={`flex cursor-pointer flex-col items-center gap-2 rounded-xl border-2 border-dashed px-6 py-10 text-center transition ${dragging ? 'border-brand-500 bg-brand-50' : 'border-ink-200 hover:border-brand-200'}`}>
            <FileUp className="h-8 w-8 text-brand-600" aria-hidden />
            <div className="text-base font-semibold text-ink-900">{file ? file.name : 'Kéo thả file CSV / Excel vào đây'}</div>
            <div className="text-sm text-ink-500">{file ? 'Bấm để chọn file khác.' : 'Khoảng ngày được nhận diện từ nội dung file, không dựa vào tên file.'}</div>
            <span className={buttonClass('secondary')}>Chọn file từ thiết bị</span>
            <div className="text-xs text-ink-500">CSV UTF-8, XLSX hoặc XLS · tối đa 5 MB/file</div>
            <input ref={input} type="file" accept=".xlsx,.xlsm,.csv" className="sr-only" tabIndex={-1} onChange={(e) => pick(e.target.files?.[0] ?? null)} />
          </div>
          <details className="rounded-lg border border-ink-100 p-3">
            <summary className="cursor-pointer text-sm font-medium text-ink-700">Phân loại file và nơi nhận (thường tự nhận diện)</summary>
            <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Field label="Loại file"><select value={kind} onChange={(e) => { setKind(e.target.value); setMapping({}); stale() }}>{(cfg.data?.kinds ?? []).map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}</select></Field>
              <Field label="Sàn / kênh" hint="Tự đổi khi file là Shopee."><select value={channel} onChange={(e) => { setChannel(e.target.value); stale() }}>{(cfg.data?.channels ?? ['tiktok', 'shopee']).map((c) => <option key={c} value={c}>{channelLabel(c)}</option>)}</select></Field>
              <Field label="Gian hàng" hint="Để trống nếu chỉ có một gian hàng."><input value={shop} maxLength={120} onChange={(e) => { setShop(e.target.value); stale() }} /></Field>
              <Field label="Kho nhận hàng hoàn"><select value={warehouseId} onChange={(e) => { setWarehouse(e.target.value); stale() }}>{(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></Field>
            </div>
            <div className="mt-3 text-sm">{KIND_HELP[kind] ?? ''}</div>
            <div className="mt-3"><Button variant="secondary" disabled={!ready} loading={read.isPending} onClick={() => read.mutate(mapping)}>Đọc lại với lựa chọn này</Button></div>
          </details>
          <ErrorBox error={read.error ?? commit.error} />
          {read.isPending && <Spinner />}
        </div>
      </Card>

      {preview && s && (
        <>
          {preview.shopee && <Notice tone="info">Đã nhận dạng file Shopee (tiêu đề tiếng Việt, mã gói hàng, chỉ hoàn tiền / yêu cầu bị từ chối được suy từ trạng thái). Chọn kênh Shopee khi nhập.</Notice>}
          {!!preview.excluded?.length && <Notice tone="warning"><b>Dòng bị loại khỏi lần nhập này:</b><ul className="list-disc pl-5">{preview.excluded.map((e) => <li key={`${e.code}-${e.status}-${e.substatus}`}>{fmtNum(e.count)} dòng: {e.message}{e.status ? ` (${e.status}${e.substatus ? ` · ${e.substatus}` : ''})` : ''}</li>)}</ul></Notice>}
          {preview.reused && <Notice tone="info">File này (cùng nội dung và thông tin nguồn) đã được nhập trước đó: nhập lại không thay đổi gì.</Notice>}
          <Card title="Ghép cột">
            <p className="mb-2 text-sm text-ink-500">Cột được nhận theo đúng tên đầy đủ{preview.tiktok ? ' (file hoàn TikTok: mã vận đơn hoàn lấy từ cột Return Logistics Tracking ID, không dùng mã vận đơn chiều đi)' : ''}. Kiểm tra trước khi nhập. Sheet: {preview.sheet}.</p>
            {Object.keys(preview.ambiguous).length > 0 && (
              <div className="mb-2"><Notice tone="warning">Có nhiều cột cùng nghĩa, chưa tự chọn: {Object.entries(preview.ambiguous).map(([f, hs]) => `${preview.fields[f] ?? f} (${hs.join(' / ')})`).join('; ')}. Hãy chọn đúng cột.</Notice></div>
            )}
            <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-4">
              {Object.entries(preview.fields).map(([field, label]) => (
                <Field key={field} label={`${label}${preview.required.includes(field) ? ' *' : ''}`}>
                  <select value={preview.mapping[field] ?? ''} onChange={(e) => remap(field, e.target.value)}><option value="">— Không có —</option>{preview.headers.filter(Boolean).map((h) => <option key={h} value={h}>{h}</option>)}</select>
                </Field>
              ))}
            </div>
          </Card>
          <section className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat label="Dòng hợp lệ" value={`${fmtNum(s.valid)} / ${fmtNum(s.rows)}`} sub={`${fmtNum(s.duplicates)} dòng trùng hệt được bỏ qua`} />
            <Stat label={kind === 'warehouse_receipt' ? 'Bản ghi nhận' : 'Yêu cầu hoàn'} value={fmtNum(s.requests)} sub={`${fmtNum(s.orders)} đơn · ${fmtNum(s.tracking)} mã vận đơn`} />
            <Stat label="Mới / đã có" value={`${fmtNum(s.new_requests)} / ${fmtNum(s.existing_requests)}`} sub={`${fmtNum(s.unchanged)} không đổi · ${fmtNum(s.status_changes)} đổi trạng thái · ${fmtNum(s.financial_changes)} đổi tiền`} />
            <Stat label="Dòng lỗi" value={fmtNum(s.errors)} sub={`${fmtNum(s.warnings)} cảnh báo · ${s.from_date ? `${fmtDate(s.from_date.slice(0, 10))} – ${fmtDate((s.to_date ?? '').slice(0, 10))}` : ''}`} tone={s.errors ? 'bad' : 'neutral'} />
          </section>
          {preview.errors.length > 0 && (
            <Card title="Dòng lỗi: phải sửa hết thì mới nhập được (không lưu một phần)" padded={false}>
              <Table head={[{ label: 'Dòng', right: true }, { label: 'Lỗi' }]}>{preview.errors.slice(0, 100).map((e, i) => <tr key={`${e.row}-${i}`}><Td right>{e.row}</Td><Td className="text-rose-700">{e.message}</Td></tr>)}</Table>
            </Card>
          )}
          {preview.warnings.length > 0 && <Notice tone="warning"><ul className="list-disc pl-5">{preview.warnings.slice(0, 10).map((w, i) => <li key={i}>Dòng {w.row}: {w.message}</li>)}</ul></Notice>}
          <Card title="Đối chiếu trước khi nhập" padded={false}>
            <Table head={[{ label: kind === 'warehouse_receipt' ? 'Đơn / mã' : 'Yêu cầu · đơn' }, { label: 'Vận đơn hoàn' }, { label: 'Sản phẩm' }, { label: 'Ngày' }, { label: 'Trạng thái sàn' }, { label: 'Kết quả' }]}>
              {preview.rows.map((r) => (
                <tr key={r.key} className={r.has_error ? 'bg-rose-50' : ''}>
                  <Td><div className="font-mono text-xs">{r.key.split('|').pop()}</div><div className="text-xs text-ink-500">{r.order}</div></Td>
                  <Td className="font-mono text-xs">{r.tracking.join(', ') || '—'}</Td>
                  <Td className="text-xs">{r.lines.map((l) => `${l.sku}${l.variant ? ` (${l.variant})` : ''} × ${l.quantity}`).join(', ')}</Td>
                  <Td className="whitespace-nowrap text-xs">{r.date ? fmtDateTime(r.date) : '—'}</Td>
                  <Td className="text-xs">{r.status || '—'}{r.obligation_label && <div className="text-ink-500">{r.obligation_label}</div>}</Td>
                  <Td className="text-xs">
                    {kind === 'warehouse_receipt' ? 'Ghi sổ nhận' : <Badge tone={r.outcome === 'new' ? 'green' : r.outcome === 'update' ? 'blue' : 'gray'}>{r.outcome === 'new' ? 'Hồ sơ mới' : r.outcome === 'update' ? `Cập nhật ${r.case_number}` : 'Không đổi'}</Badge>}
                    {r.changes.slice(0, 4).map((c, i) => <div key={i} className={c.financial ? 'text-rose-700' : 'text-ink-500'}>{changeText(c)}: {show(c.before)} → {show(c.after)}</div>)}
                  </Td>
                </tr>
              ))}
            </Table>
          </Card>
          <Button disabled={!preview.can_commit} loading={commit.isPending} onClick={() => commit.mutate()}><Upload className="h-4 w-4" />Xác nhận nhập</Button>
        </>
      )}
      {done && (
        <Notice tone="success">
          {done.reused ? 'File đã nhập trước đó, không thay đổi gì.' : `Đã nhập: ${fmtNum(done.created)} hồ sơ mới, ${fmtNum(done.updated)} cập nhật, ${fmtNum(done.unchanged)} không đổi, ${fmtNum(done.receipts)} bản ghi nhận mới. Ghép bản ghi nhận: ${fmtNum(done.matched)} khớp, ${fmtNum(done.ambiguous)} cần xác minh.${done.superseded ? ` Thay thế ${fmtNum(done.superseded)} hồ sơ tạo tạm từ đơn hàng.` : ''}`}
          {' '}<Link className="font-medium underline" to="/returns/reconcile">Mở đối soát</Link>
        </Notice>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- placeholders from the Orders module

interface OrderGroup {
  key: string; order_number: string; order_channel: string; return_date: string; reason_text: string; tracking_code: string; order_status?: string | null
  items: { product_code: string; variation: string; qty: number }[]; outcome: 'new' | 'exists'; case_number: string | null
}

function FromOrders() {
  const qc = useQueryClient()
  const { from, to } = usePeriod()
  const warehouses = useReturnWarehouses()
  const [cancelled, setCancelled] = useState(false)
  const [warehouse, setWarehouse] = useState('')
  const [skip, setSkip] = useState<Set<string>>(new Set())
  const preview = useMutation({
    mutationFn: () => get<{ total_orders: number; new_cases: number; existing_cases: number; groups: OrderGroup[]; notes: string[] }>('/returns/import/orders/preview', { date_from: from, date_to: to, include_cancelled: cancelled }),
    onSuccess: () => setSkip(new Set()),
  })
  const chosen = (preview.data?.groups ?? []).filter((g) => g.outcome === 'new' && !skip.has(g.key))
  const commit = useMutation({
    mutationFn: () => post<{ created: number; skipped_existing: number }>('/returns/import/orders/commit', { date_from: from, date_to: to, include_cancelled: cancelled, warehouse_id: warehouse ? Number(warehouse) : null, keys: chosen.map((g) => g.key) }),
    onSuccess: () => { preview.reset(); void qc.invalidateQueries({ queryKey: ['returns'] }) },
  })
  return (
    <div className="space-y-4">
      <Notice tone="info">Nguồn phụ khi chưa có file hoàn của sàn: tạo hồ sơ “cần xác minh” từ đơn hoàn / hủy đã nhập ở <Link className="underline" to="/orders/list">Đơn hàng</Link>.</Notice>
      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <PeriodPicker />
          <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={cancelled} onChange={(e) => { setCancelled(e.target.checked); preview.reset() }} />Gồm đơn đã hủy</label>
          <Field label="Kho nhận" className="w-full sm:w-52"><select value={warehouse} onChange={(e) => setWarehouse(e.target.value)}><option value="">— Chưa xác định —</option>{(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></Field>
          <Button variant="secondary" loading={preview.isPending} onClick={() => { commit.reset(); preview.mutate() }}>Xem trước</Button>
        </div>
        <div className="mt-3 space-y-2">
          <ErrorBox error={preview.error ?? commit.error} />
          {commit.data && <Notice tone="success">Đã tạo {fmtNum(commit.data.created)} hồ sơ ({fmtNum(commit.data.skipped_existing)} đơn đã có hồ sơ).</Notice>}
        </div>
      </Card>
      {preview.data && (
        <Card padded={false} title={`${fmtNum(preview.data.total_orders)} đơn · ${fmtNum(preview.data.new_cases)} chưa có hồ sơ`}
          actions={<Button size="sm" loading={commit.isPending} disabled={!chosen.length} onClick={() => commit.mutate()}>Tạo {fmtNum(chosen.length)} hồ sơ</Button>}>
          {preview.data.groups.length === 0 ? <div className="p-4"><Empty>Không có đơn hoàn / hủy trong kỳ.</Empty></div> : (
            <Table head={[{ label: 'Chọn' }, { label: 'Đơn hàng' }, { label: 'Kênh' }, { label: 'Ngày' }, { label: 'Lý do' }, { label: 'Sản phẩm' }, { label: 'Kết quả' }]}>
              {preview.data.groups.map((g) => (
                <tr key={g.key} className={g.outcome === 'exists' ? 'text-ink-500' : ''}>
                  <Td><input type="checkbox" aria-label={`Chọn ${g.order_number}`} disabled={g.outcome === 'exists'} checked={g.outcome === 'new' && !skip.has(g.key)}
                    onChange={() => setSkip((cur) => { const n = new Set(cur); if (n.has(g.key)) n.delete(g.key); else n.add(g.key); return n })} /></Td>
                  <Td><div className="font-mono"><Copyable value={g.order_number} label="mã đơn">{g.order_number}</Copyable></div><div className="text-xs text-ink-500">{g.tracking_code}</div></Td>
                  <Td>{channelLabel(g.order_channel)}</Td>
                  <Td>{fmtDate(g.return_date)}</Td>
                  <Td>{g.reason_text || '—'}</Td>
                  <Td className="text-xs">{g.items.map((i) => `${i.product_code} × ${i.qty}`).join(', ') || '—'}</Td>
                  <Td>{g.outcome === 'new' ? <Badge tone="green">Tạo mới</Badge> : <Badge tone="gray">Đã có {g.case_number}</Badge>}</Td>
                </tr>
              ))}
            </Table>
          )}
          <div className="p-4"><Notice tone="warning"><ul className="list-disc pl-5">{preview.data.notes.map((n) => <li key={n}>{n}</li>)}</ul></Notice></div>
        </Card>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- one case by hand

function Manual() {
  const qc = useQueryClient()
  const cfg = useReturnsConfig()
  const warehouses = useReturnWarehouses()
  const blank = { tracking_code: '', order_channel: 'tiktok', shop: '', order_number: '', carrier: '', warehouse_id: '', reason_id: '', note: '' }
  const [form, setForm] = useState(blank)
  const [lines, setLines] = useState([{ product_code: '', variation: '', qty_expected: 1 }])
  const [created, setCreated] = useState<ReturnCase | null>(null)
  const save = useMutation({
    mutationFn: () => post<ReturnCase>('/returns/cases', {
      ...form, warehouse_id: form.warehouse_id ? Number(form.warehouse_id) : null, reason_id: form.reason_id ? Number(form.reason_id) : null,
      items: lines.filter((l) => l.product_code.trim()),
    }),
    onSuccess: (c) => { setCreated(c); setForm(blank); setLines([{ product_code: '', variation: '', qty_expected: 1 }]); void qc.invalidateQueries({ queryKey: ['returns'] }) },
  })
  const set = (k: keyof typeof blank, v: string) => setForm((f) => ({ ...f, [k]: v }))
  const setLine = (i: number, patch: Partial<(typeof lines)[number]>) => setLines((all) => all.map((l, n) => (n === i ? { ...l, ...patch } : l)))
  return (
    <Card title="Tạo hồ sơ hoàn thủ công">
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Mã vận đơn hoàn"><input value={form.tracking_code} onChange={(e) => set('tracking_code', e.target.value)} /></Field>
          <Field label="Mã đơn hàng"><input value={form.order_number} onChange={(e) => set('order_number', e.target.value)} /></Field>
          <Field label="Kênh"><select value={form.order_channel} onChange={(e) => set('order_channel', e.target.value)}>{(cfg.data?.channels ?? []).map((c) => <option key={c} value={c}>{channelLabel(c)}</option>)}</select></Field>
          <Field label="Gian hàng"><input value={form.shop} onChange={(e) => set('shop', e.target.value)} /></Field>
          <Field label="Hãng vận chuyển"><input value={form.carrier} onChange={(e) => set('carrier', e.target.value)} /></Field>
          <Field label="Kho nhận"><select value={form.warehouse_id} onChange={(e) => set('warehouse_id', e.target.value)}><option value="">— Chưa xác định —</option>{(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></Field>
          <Field label="Lý do"><select value={form.reason_id} onChange={(e) => set('reason_id', e.target.value)}><option value="">— Chưa rõ —</option>{(cfg.data?.reasons ?? []).filter((r) => r.active).map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}</select></Field>
          <Field label="Ghi chú"><input value={form.note} onChange={(e) => set('note', e.target.value)} /></Field>
        </div>
        {lines.map((l, i) => (
          <div key={i} className="grid gap-2 sm:grid-cols-[1fr_1fr_8rem_auto] sm:items-end">
            <Field label="Mã sản phẩm"><input value={l.product_code} onChange={(e) => setLine(i, { product_code: e.target.value })} /></Field>
            <Field label="Phân loại"><input value={l.variation} onChange={(e) => setLine(i, { variation: e.target.value })} /></Field>
            <Field label="Số lượng"><input type="number" min={1} value={l.qty_expected} onChange={(e) => setLine(i, { qty_expected: Math.max(1, Number(e.target.value) || 1) })} /></Field>
            <Button variant="ghost" aria-label="Bỏ dòng" disabled={lines.length === 1} onClick={() => setLines((all) => all.filter((_, n) => n !== i))}><Trash2 className="h-4 w-4" /></Button>
          </div>
        ))}
        <Button size="sm" variant="secondary" onClick={() => setLines((all) => [...all, { product_code: '', variation: '', qty_expected: 1 }])}><Plus className="h-4 w-4" />Thêm dòng</Button>
        <ErrorBox error={save.error} />
        {created && <Notice tone="success">Đã tạo hồ sơ <Link className="font-medium underline" to={`/returns/cases?case=${created.id}`}>{created.number}</Link>.</Notice>}
        <div><Button loading={save.isPending} disabled={!form.tracking_code.trim() && !form.order_number.trim()} onClick={() => save.mutate()}>Tạo hồ sơ</Button></div>
      </div>
    </Card>
  )
}

// ---------------------------------------------------------------- import history

interface ImportRecord { id: string; kind: string; kind_label: string; filename: string; order_channel: string; shop: string; rows: number; summary: Record<string, number>; by: string; at: string }

function History() {
  const cfg = useReturnsConfig()
  const [open, setOpen] = useState<ImportRecord | null>(null)
  const list = useQuery({ queryKey: ['returns', 'import-history'], queryFn: () => get<ImportRecord[]>('/returns/import/history') })
  const changes = useQuery({
    queryKey: ['returns', 'import-changes', open?.id],
    queryFn: () => get<{ case_id: string; number: string; external_id: string; changes: Change[] }[]>(`/returns/import/history/${open!.id}/changes`), enabled: !!open,
  })
  return (
    <Card title="Lịch sử nhập file" padded={false}>
      <div className="p-4">
        {list.isLoading && <Spinner />}
        {list.error && <Notice tone="danger">{errText(list.error)}</Notice>}
        {list.data && list.data.length === 0 && <Empty>Chưa nhập file nào.</Empty>}
        {list.data && list.data.length > 0 && (
          <Table paginate unit="lần nhập" pageParam="p314" head={[{ label: 'Lúc' }, { label: 'File' }, { label: 'Loại' }, { label: 'Sàn / shop' }, { label: 'Dòng', right: true }, { label: 'Mới', right: true }, { label: 'Cập nhật', right: true }, { label: 'Sổ nhận', right: true }, { label: 'Người nhập' }, { label: '' }]}>
            {list.data.map((r) => (
              <tr key={r.id}>
                <Td className="num whitespace-nowrap">{fmtDateTime(r.at)}</Td><Td className="break-all">{r.filename}</Td>
                <Td>{r.kind_label || labelOf(cfg.data?.kinds, r.kind)}</Td><Td>{channelLabel(r.order_channel)} · {r.shop}</Td>
                <Td right>{fmtNum(r.rows)}</Td><Td right>{fmtNum(r.summary.created ?? 0)}</Td><Td right>{fmtNum(r.summary.updated ?? 0)}</Td><Td right>{fmtNum(r.summary.receipts ?? 0)}</Td><Td>{r.by}</Td>
                <Td>{r.kind !== 'warehouse_receipt' && <Button size="sm" variant="ghost" onClick={() => setOpen(r)}>Thay đổi</Button>}</Td>
              </tr>
            ))}
          </Table>
        )}
      </div>
      <Modal open={!!open} wide title={`Thay đổi từ ${open?.filename ?? ''}`} onClose={() => setOpen(null)}>
        {changes.isLoading ? <Spinner /> : (
          <ul className="max-h-[60vh] divide-y divide-ink-100 overflow-y-auto text-sm">
            {(changes.data ?? []).map((c) => (
              <li key={c.case_id} className="py-2">
                <Link className="font-medium text-brand-700 hover:underline" to={`/returns/cases?case=${c.case_id}`}>{c.number}</Link> <span className="text-ink-500">{c.external_id}</span>
                {c.changes.length === 0 ? <span className="ml-2 text-ink-500">mới tạo hoặc không đổi</span> : c.changes.map((x, i) => <div key={i} className={x.financial ? 'text-rose-700' : 'text-ink-700'}>{changeText(x)}: {show(x.before)} → {show(x.after)}</div>)}
              </li>
            ))}
          </ul>
        )}
      </Modal>
    </Card>
  )
}
