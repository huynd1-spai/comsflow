import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileUp, ListChecks } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Field, Notice, PageHeader, Spinner } from '../../components/ui'
import { PlanTable, SummaryLine, type PlanGroup, type PlanSummary } from '../../components/returns-import'
import { ReadOnlyNotice, useReturnsWrite } from '../../components/returns-parts'
import { CHANNEL_OPTIONS, errText, type CasesPage } from '../../components/returns-model'
import { usePeriod } from '../../context/PeriodContext'
import { get, post, upload } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

interface FilePreview {
  filename: string; sheet: string; header_row: number; columns: Record<string, number>; rows: number; errors: { row: number; message: string }[]; error_count: number
  duplicate_rows: number; warnings: string[]; summary: PlanSummary; groups: PlanGroup[]; source: string
}
interface OrdersPreview { summary: PlanSummary; groups: PlanGroup[]; total_orders: number; source: string; notes: string[] }
interface CommitResult { created: number; items_added: number; skipped_existing: number }
const FIELD_NAME: Record<string, string> = { tracking: 'Mã vận đơn', order: 'Mã đơn hàng', channel: 'Kênh', reason: 'Lý do', product: 'Sản phẩm / SKU', variation: 'Phân loại', qty: 'Số lượng', date: 'Ngày', carrier: 'ĐVVC' }

export default function ReturnsImportData() {
  const canWrite = useReturnsWrite()
  return (
    <>
      <PageHeader title="Nhập dữ liệu hoàn / hủy" subtitle="Tạo hồ sơ hoàn dự kiến từ file Excel/CSV hoặc từ các đơn đã hoàn / hủy trong module Đơn hàng. Xem trước rồi mới ghi; nhập lại cùng dữ liệu không tạo trùng." />
      {!canWrite ? <ReadOnlyNotice /> : (
        <div className="space-y-6">
          <FileImport />
          <OrdersImport />
        </div>
      )}
      <RecentImports />
    </>
  )
}

function FileImport() {
  const qc = useQueryClient()
  const ref = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [channel, setChannel] = useState('')
  const [done, setDone] = useState<CommitResult | null>(null)
  const form = () => { const f = new FormData(); if (file) f.append('file', file); f.append('default_channel', channel); return f }
  const preview = useMutation({ mutationFn: () => upload<FilePreview>('/returns/import/file/preview', form()), onMutate: () => setDone(null) })
  const commit = useMutation({
    mutationFn: () => upload<CommitResult>('/returns/import/file/commit', form()),
    onSuccess: (r) => { setDone(r); preview.reset(); void qc.invalidateQueries({ queryKey: ['returns'] }) },
  })
  const p = preview.data
  return (
    <Card title="1. Từ file Excel / CSV (mã vận đơn, mã đơn hàng, kênh, lý do, SKU, số lượng, ngày)">
      <div className="space-y-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_220px_auto] sm:items-end">
          <Field label="File .xlsx hoặc .csv" hint="Tiêu đề cột linh hoạt (tiếng Việt hoặc Anh); dòng tiêu đề được tự tìm trong 30 dòng đầu."><input ref={ref} type="file" accept=".xlsx,.xlsm,.csv,.txt" onChange={(e) => { setFile(e.target.files?.[0] ?? null); preview.reset(); setDone(null) }} /></Field>
          <Field label="Kênh mặc định (nếu file không có cột kênh)">
            <select value={channel} onChange={(e) => setChannel(e.target.value)}><option value="">— Không đặt —</option>{CHANNEL_OPTIONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
          </Field>
          <Button disabled={!file} loading={preview.isPending} onClick={() => preview.mutate()}><FileUp className="h-4 w-4" />Xem trước</Button>
        </div>
        {preview.error && <ErrorBox error={preview.error} />}
        {done && <Notice tone="success">Đã tạo {done.created} hồ sơ mới, bổ sung {done.items_added} dòng hàng, bỏ qua {done.skipped_existing} hồ sơ đã có. <Link className="underline" to="/returns/receiving">Sang nhận kiện →</Link></Notice>}
        {p && (
          <div className="space-y-3">
            <div className="text-sm text-ink-700">Sheet “{p.sheet}”, dòng tiêu đề {p.header_row}, {fmtNum(p.rows)} dòng dữ liệu. Cột nhận diện: {Object.entries(p.columns).map(([k]) => FIELD_NAME[k] ?? k).join(', ')}.</div>
            {p.warnings.map((w) => <Notice key={w} tone="warning">{w}</Notice>)}
            {p.error_count > 0 && (
              <Notice tone="danger"><div>{p.error_count} dòng bị bỏ qua vì lỗi:</div><ul className="list-disc pl-5">{p.errors.slice(0, 8).map((e) => <li key={e.row}>Dòng {e.row}: {e.message}</li>)}</ul></Notice>
            )}
            <SummaryLine s={p.summary} />
            <PlanTable groups={p.groups} />
            {p.groups.length < p.summary.new_cases + p.summary.add_items_cases + p.summary.existing_cases && <div className="text-xs text-ink-500">Chỉ hiển thị {p.groups.length} nhóm đầu tiên; khi ghi sẽ xử lý toàn bộ file.</div>}
            {commit.error && <ErrorBox error={commit.error} />}
            <Button loading={commit.isPending} disabled={p.summary.new_cases + p.summary.add_items_cases === 0} onClick={() => commit.mutate()}><ListChecks className="h-4 w-4" />Tạo hồ sơ hoàn dự kiến</Button>
            {p.summary.new_cases + p.summary.add_items_cases === 0 && <span className="ml-2 text-sm text-ink-500">Không có gì mới để ghi.</span>}
          </div>
        )}
      </div>
    </Card>
  )
}

function OrdersImport() {
  const { from, to } = usePeriod()
  const qc = useQueryClient()
  const [channels, setChannels] = useState<string[]>(['tiktok', 'shopee'])
  const [cancelled, setCancelled] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [done, setDone] = useState<CommitResult | null>(null)
  const q = { date_from: from, date_to: to, channels: channels.join(','), include_cancelled: cancelled }
  const preview = useMutation({
    mutationFn: () => get<OrdersPreview>('/returns/import/orders/preview', q),
    onMutate: () => setDone(null),
    onSuccess: (r) => setSelected(new Set(r.groups.filter((g) => g.outcome !== 'exists').map((g) => g.key))),
  })
  const commit = useMutation({
    mutationFn: () => post<CommitResult>('/returns/import/orders/commit', { date_from: from, date_to: to, channels, include_cancelled: cancelled, keys: [...selected] }),
    onSuccess: (r) => { setDone(r); preview.reset(); void qc.invalidateQueries({ queryKey: ['returns'] }) },
  })
  const toggle = (k: string) => setSelected((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n })
  const p = preview.data
  const toggleChannel = (c: string) => setChannels((cs) => (cs.includes(c) ? cs.filter((x) => x !== c) : [...cs, c]))
  return (
    <Card title="2. Tạo từ đơn đã hoàn / trả (module Đơn hàng)">
      <div className="space-y-3">
        <p className="text-sm text-ink-700">Lấy các đơn TikTok / Shopee có trạng thái Hoàn/trả trong kỳ <b>{fmtDate(from)} – {fmtDate(to)}</b> (đổi kỳ ở thanh trên cùng). Dữ liệu đơn đến từ file đã nhập ở Tài chính, chưa có kết nối API sàn.</p>
        <div className="flex flex-wrap items-center gap-4 text-sm">
          {['tiktok', 'shopee'].map((c) => <label key={c} className="flex items-center gap-2"><input type="checkbox" checked={channels.includes(c)} onChange={() => toggleChannel(c)} />{c === 'tiktok' ? 'TikTok Shop' : 'Shopee'}</label>)}
          <label className="flex items-center gap-2"><input type="checkbox" checked={cancelled} onChange={(e) => setCancelled(e.target.checked)} />Gồm cả đơn Đã hủy (chỉ khi hàng đã giao đi và quay về)</label>
          <Button loading={preview.isPending} disabled={!channels.length} onClick={() => preview.mutate()}>Xem trước</Button>
        </div>
        {preview.error && <ErrorBox error={preview.error} />}
        {done && <Notice tone="success">Đã tạo {done.created} hồ sơ mới, bỏ qua {done.skipped_existing} hồ sơ đã có.</Notice>}
        {p && (
          <div className="space-y-3">
            {p.total_orders === 0 ? <Empty>Không có đơn hoàn / hủy nào trong kỳ và kênh đã chọn.</Empty> : (
              <>
                <SummaryLine s={p.summary} />
                <PlanTable groups={p.groups} selected={selected} onToggle={toggle} />
                <ul className="list-disc pl-5 text-xs text-ink-500">{p.notes.map((n) => <li key={n}>{n}</li>)}</ul>
                {commit.error && <ErrorBox error={commit.error} />}
                <Button loading={commit.isPending} disabled={!selected.size} onClick={() => commit.mutate()}>Tạo {selected.size} hồ sơ đã chọn</Button>
              </>
            )}
          </div>
        )}
        {commit.error && !p && <div className="text-sm text-rose-700">{errText(commit.error)}</div>}
      </div>
    </Card>
  )
}

function RecentImports() {
  const list = useQuery({ queryKey: ['returns', 'recent-imports'], queryFn: () => get<CasesPage>('/returns/cases', { status: 'expected', limit: 10, order: 'recent' }) })
  return (
    <Card title="Hồ sơ dự kiến mới tạo gần đây" className="mt-6">
      {list.isLoading ? <Spinner /> : !list.data?.items.length ? <div className="text-sm text-ink-500">Chưa có hồ sơ dự kiến nào.</div> : (
        <ul className="divide-y divide-ink-100 text-sm">
          {list.data.items.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span><span className="font-medium">{c.number}</span> · <span className="num">{c.tracking_code || c.order_number}</span> · {c.items.map((i) => `${i.product_code}×${i.qty_expected}`).join(', ')}</span>
              <Badge tone="gray">{fmtDate(c.return_date)}</Badge>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}
