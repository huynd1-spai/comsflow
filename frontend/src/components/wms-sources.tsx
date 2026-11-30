/** Outbound source files: multi-PDF label import, the 13-column order file and the per-file reconciliation. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, FileUp, Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { get, post, put, upload } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, Spinner, Stat, Table, Td, Copyable } from './ui'
import { MutationError, ShipmentStateBadge, WarehouseSelect, useCarriers, useWmsAccess } from './wms-ui'
import {
  CHANNEL_LABEL, STATE_NAME, downloadText, fmtDateTime, localToday, toCsv, type ImportTemplate, type ManifestHeader, type ManifestReport,
  type OrdersPreview, type OrdersTemplateInfo, type PdfPreview, type PdfSaved,
} from './wms-model'

// ---------------------------------------------------------------- label PDFs

interface PdfItem { key: string; file: File; preview?: PdfPreview; saved?: PdfSaved; error?: unknown }

export function PdfSourceImport() {
  const qc = useQueryClient()
  const carriers = useCarriers()
  const [warehouse, setWarehouse] = useState('')
  const [shop, setShop] = useState('')
  const [due, setDue] = useState(localToday())
  const [channel, setChannel] = useState('')
  const [carrier, setCarrier] = useState('')
  const [items, setItems] = useState<PdfItem[]>([])
  const [busy, setBusy] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const ready = !!warehouse && !!shop.trim() && !!due && items.length > 0

  const form = (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('warehouse_id', warehouse)
    fd.append('shop', shop.trim())
    fd.append('due_date', due)
    if (channel) fd.append('channel', channel)
    if (carrier) fd.append('carrier_id', carrier)
    return fd
  }
  const patch = (key: string, p: Partial<PdfItem>) => setItems((list) => list.map((i) => (i.key === key ? { ...i, ...p } : i)))
  /** Any change of the source information makes old previews stale. */
  const stale = () => setItems((list) => list.map((i) => ({ ...i, preview: undefined, saved: undefined, error: undefined })))

  async function previewAll() {
    setBusy('preview')
    for (const item of items) {
      try { patch(item.key, { preview: await upload<PdfPreview>('/wms/manifests/preview', form(item.file)), error: undefined, saved: undefined }) }
      catch (e) { patch(item.key, { error: e, preview: undefined }) }
    }
    setBusy('')
  }
  async function saveAll() {
    setBusy('save')
    // each file is saved on its own (all or nothing per file), one after another
    for (const item of items) {
      if (!item.preview?.can_commit || item.saved) continue
      try { patch(item.key, { saved: await upload<PdfSaved>('/wms/manifests', form(item.file)), error: undefined }) }
      catch (e) { patch(item.key, { error: e }) }
    }
    setBusy('')
    void qc.invalidateQueries({ queryKey: ['wms'] })
  }
  const savable = items.filter((i) => i.preview?.can_commit && !i.saved).length

  return (
    <Card title="Nhập tem PDF (file nguồn đơn cần xuất)">
      <div className="space-y-4">
        <Notice tone="info">
          Hỗ trợ tem <b>Shopee (SPX, GHN)</b> và <b>TikTok Shop (J&amp;T, BEST)</b> có lớp chữ; PDF ảnh hoặc khóa mật khẩu chưa đọc được. Số kiện tính theo <b>mã vận đơn duy nhất</b>, không theo số trang.
          Một trang nghi ngờ thì cả file không được lưu. Hãng phải có trong Master Data &gt; Đối tác (loại đơn vị vận chuyển).
        </Notice>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <WarehouseSelect value={warehouse} onChange={(v) => { setWarehouse(v); stale() }} label="Kho xuất *" emptyLabel="— Chọn kho —" />
          <Field label="Gian hàng *"><input value={shop} maxLength={100} onChange={(e) => { setShop(e.target.value); stale() }} placeholder="Tên shop" /></Field>
          <Field label="Ngày cần xuất *"><input type="date" value={due} onChange={(e) => { setDue(e.target.value); stale() }} /></Field>
          <Field label="Sàn"><select value={channel} onChange={(e) => { setChannel(e.target.value); stale() }}><option value="">Tự nhận dạng</option><option value="tiktok">TikTok Shop</option><option value="shopee">Shopee</option></select></Field>
          <Field label="Hãng"><select value={carrier} onChange={(e) => { setCarrier(e.target.value); stale() }}><option value="">Tự nhận dạng</option>{(carriers.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label className="field block min-w-[16rem] flex-1"><span>Chọn một hoặc nhiều file PDF (tối đa 50 MB mỗi file)</span>
            <input ref={input} type="file" accept="application/pdf,.pdf" multiple
              onChange={(e) => setItems([...(e.target.files ?? [])].map((file, i) => ({ key: `${i}-${file.name}-${file.size}`, file })))} />
          </label>
          <Button loading={busy === 'preview'} disabled={!ready || !!busy} onClick={() => void previewAll()}><FileUp className="h-4 w-4" />Đọc và xem trước</Button>
          {items.length > 0 && <Button variant="secondary" disabled={!!busy} onClick={() => { setItems([]); if (input.current) input.current.value = '' }}>Bỏ chọn</Button>}
        </div>
        {items.map((i) => (
          <div key={i.key} className="rounded-lg border border-ink-100 p-3 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <b className="break-all">{i.file.name}</b>
              {i.saved ? <Badge tone="green">{i.saved.reused ? 'Đã lưu từ trước' : 'Đã lưu'}</Badge> : i.preview ? <Badge tone={i.preview.can_commit ? 'blue' : 'red'}>{i.preview.can_commit ? 'Sẵn sàng lưu' : 'Không lưu được'}</Badge> : null}
            </div>
            {i.preview && (
              <div className="mt-2 space-y-2">
                <p>{fmtNum(i.preview.page_count)} trang → <b>{fmtNum(i.preview.shipments)} vận đơn</b> / {fmtNum(i.preview.orders)} đơn · {i.preview.channel ? CHANNEL_LABEL[i.preview.channel] : '?'} · {i.preview.carrier_name ?? (i.preview.carriers.join(', ') || '?')}
                  {' '}· {fmtNum(i.preview.duplicate_pages)} trang tem lặp · {fmtNum(i.preview.continuation_pages)} trang sản phẩm tiếp theo</p>
                <p className="text-ink-500">Đã có trong hệ thống: {fmtNum(i.preview.existing)} · đã quét: {fmtNum(i.preview.already_scanned)} · đã quét trước chờ khớp: {fmtNum(i.preview.pending_prescans)}</p>
                {i.preview.existing_manifest && !i.preview.can_commit && <Notice tone="warning">{i.preview.existing_manifest.archived ? 'File này đã bị loại bỏ: khôi phục ở trang Đối soát, mục “Theo file nguồn”.' : 'File này đã lưu với kho / shop / ngày khác.'}</Notice>}
                {i.preview.error_count > 0 && <Notice tone="danger">{fmtNum(i.preview.error_count)} trang lỗi:<ul className="mt-1 list-disc pl-5">{i.preview.errors.slice(0, 10).map((e) => <li key={`${e.page}-${e.message}`}>{e.page ? `Trang ${e.page}: ` : ''}{e.message}</li>)}</ul></Notice>}
                {i.preview.conflicts.length > 0 && <Notice tone="danger">{fmtNum(i.preview.conflicts.length)} mã xung đột:<ul className="mt-1 list-disc pl-5">{i.preview.conflicts.slice(0, 10).map((c) => <li key={c.tracking_code}><b>{c.tracking_code}</b> (trang {c.page}): {c.message}</li>)}</ul></Notice>}
              </div>
            )}
            {i.saved && <p className="mt-2">Tổng {fmtNum(i.saved.total)} vận đơn ({fmtNum(i.saved.new_shipments)} mới). Tự khớp lượt quét trước: {fmtNum(i.saved.reconciled_scans)} đã tít, {fmtNum(i.saved.reconciled_duplicates)} trùng. <Link className="font-medium text-brand-700 hover:underline" to={`/wms/reconcile?tab=sources&source=${i.saved.id}`}>Xem đối soát file →</Link></p>}
            {!!i.error && <div className="mt-2"><MutationError error={i.error} /></div>}
          </div>
        ))}
        {savable > 0 && <Button loading={busy === 'save'} disabled={!!busy} onClick={() => void saveAll()}>Lưu {fmtNum(savable)} file hợp lệ</Button>}
      </div>
    </Card>
  )
}

// ---------------------------------------------------------------- full order file

export function OrdersFileImport() {
  const qc = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [preview, setPreview] = useState<OrdersPreview | null>(null)
  const [done, setDone] = useState<OrdersPreview | null>(null)
  const [templateName, setTemplateName] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const info = useQuery({ queryKey: ['wms', 'import-template'], queryFn: () => get<OrdersTemplateInfo>('/wms/import/template'), staleTime: 300_000 })
  const templates = useQuery({ queryKey: ['wms', 'import-templates'], queryFn: () => get<ImportTemplate[]>('/wms/import/templates') })

  const send = (dry: boolean, chosen: Record<string, string>) => {
    const fd = new FormData()
    fd.append('file', file!)
    fd.append('dry_run', dry ? 'true' : 'false')
    if (Object.keys(chosen).length) fd.append('mapping', JSON.stringify(chosen))
    return upload<OrdersPreview>('/wms/import/orders', fd)
  }
  const previewMut = useMutation({ mutationFn: (m: Record<string, string>) => send(true, m), onSuccess: (r) => { setPreview(r); setDone(null) } })
  const commit = useMutation({
    mutationFn: () => send(false, mapping),
    onSuccess: (r) => { setDone(r); setPreview(null); setFile(null); setMapping({}); if (input.current) input.current.value = ''; void qc.invalidateQueries({ queryKey: ['wms'] }) },
  })
  const saveTemplate = useMutation({ meta: { success: 'Đã lưu mẫu nhập file.' },
    mutationFn: () => put<ImportTemplate>('/wms/import/templates', { name: templateName, mapping: preview!.mapping }),
    onSuccess: () => { setTemplateName(''); void qc.invalidateQueries({ queryKey: ['wms', 'import-templates'] }) },
  })
  const remap = (field: string, header: string) => {
    const next = { ...(preview?.mapping ?? {}), ...mapping, [field]: header }
    if (!header) delete next[field]
    setMapping(next)
    previewMut.mutate(next)
  }

  return (
    <Card title="Nhập file đơn hàng đầy đủ (XLSX / CSV, 13 cột)"
      actions={<Button size="sm" variant="secondary" disabled={!info.data} onClick={() => downloadText('mau-don-hang-xuat-kho.csv', toCsv([info.data!.full.headers]))}><Download className="h-4 w-4" />Tải file mẫu</Button>}>
      <div className="space-y-4">
        <Notice tone="info">Mỗi dòng là một sản phẩm của một kiện. Một dòng lỗi hoặc mâu thuẫn thì <b>cả đơn đó không được nhập</b>; đơn khác vẫn nhập. Nhập lại không đổi lịch sử quét / bàn giao; danh sách sản phẩm của đơn được thay thế (không cộng dồn). Mã dài phải để ở dạng văn bản.</Notice>
        <div className="flex flex-wrap items-end gap-3">
          <label className="field block min-w-[16rem] flex-1"><span>File đơn hàng (tối đa 10.000 dòng)</span>
            <input ref={input} type="file" accept=".xlsx,.xlsm,.csv" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setPreview(null); setDone(null); previewMut.reset(); commit.reset() }} />
          </label>
          {(templates.data?.length ?? 0) > 0 && (
            <Field label="Mẫu ánh xạ đã lưu">
              <select value="" onChange={(e) => { const t = templates.data!.find((x) => String(x.id) === e.target.value); if (t) { setMapping(t.mapping); if (file) previewMut.mutate(t.mapping) } }}>
                <option value="">— Chọn —</option>{templates.data!.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </Field>
          )}
          <Button loading={previewMut.isPending} disabled={!file} onClick={() => previewMut.mutate(mapping)}><FileUp className="h-4 w-4" />Xem trước</Button>
        </div>
        <MutationError error={previewMut.error ?? commit.error} />
        {preview && info.data && (
          <div className="space-y-3">
            <details open={preview.missing_columns.length > 0} className="rounded-lg border border-ink-100 p-3">
              <summary className="cursor-pointer text-sm font-semibold">Ánh xạ cột{preview.missing_columns.length > 0 && <span className="ml-2 text-rose-700">Thiếu: {preview.missing_columns.join(', ')}</span>}</summary>
              <div className="mt-3 grid gap-2 sm:grid-cols-3 lg:grid-cols-4">
                {Object.entries(preview.fields).map(([field, label]) => (
                  <Field key={field} label={`${label}${info.data.full.required.includes(field) ? ' *' : ''}`}>
                    <select value={preview.mapping[field] ?? ''} onChange={(e) => remap(field, e.target.value)}>
                      <option value="">— Không có —</option>{preview.headers.map((h) => <option key={h} value={h}>{h}</option>)}
                    </select>
                  </Field>
                ))}
              </div>
              <div className="mt-3 flex flex-wrap items-end gap-2">
                <Field label="Lưu ánh xạ này thành mẫu"><input value={templateName} maxLength={100} onChange={(e) => setTemplateName(e.target.value)} placeholder="Tên mẫu" /></Field>
                <Button size="sm" variant="secondary" disabled={templateName.trim().length < 2} loading={saveTemplate.isPending} onClick={() => saveTemplate.mutate()}>Lưu mẫu</Button>
              </div>
              <MutationError error={saveTemplate.error} />
            </details>
            <section className="grid grid-cols-2 gap-3 lg:grid-cols-5">
              <Stat label="Dòng trong file" value={fmtNum(preview.total_rows)} sub={`${fmtNum(preview.valid_rows)} dòng hợp lệ`} />
              <Stat label="Đơn sẽ nhập" value={fmtNum(preview.orders)} tone="good" />
              <Stat label="Kiện mới" value={fmtNum(preview.new_parcels)} sub={`${fmtNum(preview.existing_parcels)} kiện đã có`} />
              <Stat label="Đã quét trước, sẽ khớp" value={fmtNum(preview.pending_prescans)} />
              <Stat label="Dòng lỗi" value={fmtNum(preview.error_count)} tone={preview.error_count ? 'bad' : 'neutral'} />
            </section>
            {preview.errors.length > 0 && (
              <Table head={[{ label: 'Dòng', right: true }, { label: 'Mã vận đơn' }, { label: 'Lỗi' }]}>
                {preview.errors.slice(0, 100).map((e, n) => <tr key={`${e.row}-${n}`}><Td right>{e.row}</Td><Td className="font-mono">{e.code || '—'}</Td><Td className="text-rose-700">{e.message}</Td></tr>)}
              </Table>
            )}
            <Button loading={commit.isPending} disabled={preview.orders === 0} onClick={() => commit.mutate()}><Upload className="h-4 w-4" />Xác nhận nhập {fmtNum(preview.orders)} đơn</Button>
          </div>
        )}
        {done && <Notice tone="success">Đã nhập {fmtNum(done.orders)} đơn / {fmtNum(done.parcels)} kiện ({fmtNum(done.error_count)} dòng lỗi bị bỏ). Tự khớp lượt quét trước: {fmtNum(done.reconciled_scans ?? 0)} đã tít, {fmtNum(done.reconciled_duplicates ?? 0)} trùng.</Notice>}
      </div>
    </Card>
  )
}

// ---------------------------------------------------------------- per-file reconciliation

export function SourceFiles({ selected, onSelect }: { selected: string; onSelect: (id: string) => void }) {
  const [archived, setArchived] = useState(false)
  const list = useQuery({ queryKey: ['wms', 'manifests', archived], queryFn: () => get<ManifestHeader[]>('/wms/manifests', { archived }) })
  if (selected) return <SourceReport id={selected} onBack={() => onSelect('')} />
  return (
    <Card title="Theo file nguồn (tem PDF)" padded={false}
      actions={<label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} />Xem file đã loại bỏ</label>}>
      <div className="p-4">
        {list.isLoading && <Spinner />}
        <ErrorBox error={list.error} onRetry={() => list.refetch()} />
        {list.data && list.data.length === 0 && <Empty>{archived ? 'Chưa loại bỏ file nào.' : <>Chưa có file nguồn. Nhập tem PDF ở trang <Link className="text-brand-700 underline" to="/wms/data">Nhập dữ liệu</Link>.</>}</Empty>}
        {list.data && list.data.length > 0 && (
          <Table paginate unit="file" pageParam="p224" head={[{ label: 'File' }, { label: 'Ngày cần xuất' }, { label: 'Kho' }, { label: 'Sàn / hãng' }, { label: 'Gian hàng' }, { label: 'Vận đơn', right: true }, { label: 'Nhập lúc' }, ...(archived ? [{ label: 'Lý do loại bỏ' }] : [])]}>
            {list.data.map((m) => (
              <tr key={m.id}>
                <Td><button type="button" className="break-all text-left font-medium text-brand-700 hover:underline" onClick={() => onSelect(m.id)}>{m.filename}</button></Td>
                <Td className="whitespace-nowrap">{fmtDate(m.due_date)}</Td>
                <Td>{m.warehouse_name || '—'}</Td>
                <Td>{CHANNEL_LABEL[m.order_channel] ?? m.order_channel} / {m.carrier_name}</Td>
                <Td>{m.shop}</Td>
                <Td right>{fmtNum(m.expected)}</Td>
                <Td className="num whitespace-nowrap">{fmtDateTime(m.created_at)} · {m.by}</Td>
                {archived && <Td className="text-xs">{m.archive_reason}</Td>}
              </tr>
            ))}
          </Table>
        )}
      </div>
    </Card>
  )
}

const ROW_FILTERS = [['', 'Tất cả'], ['unscanned', 'Chưa tít'], ['not_handed', 'Chưa bàn giao'], ['exceptions', 'Ngoại lệ']] as const

function SourceReport({ id, onBack }: { id: string; onBack: () => void }) {
  const qc = useQueryClient()
  const { canManage } = useWmsAccess()
  const [filter, setFilter] = useState('')
  const [acting, setActing] = useState(false)
  const [reason, setReason] = useState('')
  const q = useQuery({ queryKey: ['wms', 'manifest', id], queryFn: () => get<ManifestReport>(`/wms/manifests/${id}`), refetchInterval: 15_000 })
  const archived = !!q.data?.manifest.archived_at
  const act = useMutation({ meta: { success: 'Đã cập nhật danh sách cần xuất.' },
    mutationFn: () => post(`/wms/manifests/${id}/${archived ? 'restore' : 'archive'}`, { reason }),
    onSuccess: () => { setActing(false); setReason(''); void qc.invalidateQueries({ queryKey: ['wms'] }) },
  })
  const d = q.data
  const rows = (d?.rows ?? []).filter((r) => (filter === 'unscanned' ? !r.scanned_at : filter === 'not_handed' ? !r.handed_over_at : filter === 'exceptions' ? r.context_changed || ['cancelled', 'blocked', 'review'].includes(r.state) : true))
  return (
    <div className="space-y-4">
      <Button variant="ghost" onClick={onBack}>← Danh sách file nguồn</Button>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && (
        <>
          <Card title={<span className="break-all">{d.manifest.filename} {archived && <Badge tone="red">Đã loại bỏ</Badge>}</span>}
            actions={canManage ? <Button size="sm" variant="secondary" onClick={() => setActing(true)}>{archived ? 'Khôi phục' : 'Loại bỏ file nguồn'}</Button> : undefined}>
            <p className="text-sm text-ink-500">{CHANNEL_LABEL[d.manifest.order_channel]} / {d.manifest.carrier_name} · {d.manifest.shop} · {d.manifest.warehouse_name} · cần xuất {fmtDate(d.manifest.due_date)} · {fmtNum(d.manifest.page_count)} trang, {fmtNum(d.manifest.duplicate_pages)} trang lặp, {fmtNum(d.manifest.continuation_pages)} trang tiếp theo.</p>
            {!archived && <div className="mt-2"><Notice tone={d.totals.complete ? 'success' : d.totals.scan_complete ? 'info' : 'warning'}>{d.totals.complete ? 'Đã bàn giao đủ toàn bộ vận đơn của file.' : d.totals.scan_complete ? 'Đã tít đủ, nhưng CHƯA bàn giao đủ.' : 'Chưa tít đủ file này.'}</Notice></div>}
          </Card>
          <section className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Stat label="Vận đơn dự kiến" value={fmtNum(d.totals.expected)} sub={`${fmtNum(d.totals.orders)} đơn`} />
            <Stat label="Đã tít" value={fmtNum(d.totals.scanned)} sub={`${fmtNum(d.totals.scanned_before_import)} đã quét trước khi lưu file`} tone="good" />
            <Stat label="Chưa tít" value={fmtNum(d.totals.unscanned)} tone={d.totals.unscanned ? 'bad' : 'neutral'} />
            <Stat label="Đã bàn giao" value={fmtNum(d.totals.handed)} sub={`${fmtNum(d.totals.not_handed)} chưa bàn giao`} />
            <Stat label="Ngoại lệ" value={fmtNum(d.totals.exceptions)} sub="Hủy, chặn, đổi kho/hãng" tone={d.totals.exceptions ? 'bad' : 'neutral'} />
          </section>
          <Card padded={false} title="Danh sách vận đơn của file"
            actions={(
              <>
                <select className="!w-auto" aria-label="Lọc dòng" value={filter} onChange={(e) => setFilter(e.target.value)}>{ROW_FILTERS.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select>
                <Button size="sm" variant="secondary" onClick={() => downloadText(`doi-soat-file_${d.manifest.due_date}.csv`, toCsv([
                  ['Mã vận đơn', 'Mã đơn', 'Trang', 'Trạng thái', 'Quét lúc', 'Người quét', 'Bàn giao lúc'],
                  ...rows.map((r) => [r.tracking_code, r.order_id, r.pages.join(' '), STATE_NAME[r.state], r.scanned_at ?? '', r.scanned_by_name, r.handed_over_at ?? '']),
                ]))}><Download className="h-4 w-4" />CSV</Button>
              </>
            )}>
            <div className="p-4">
              {rows.length === 0 ? <Empty>Không có dòng nào.</Empty> : (
                <Table head={[{ label: 'Mã vận đơn' }, { label: 'Mã đơn' }, { label: 'Trang' }, { label: 'Trạng thái' }, { label: 'Quét lúc' }, { label: 'Người quét' }, { label: 'Bàn giao' }]}>
                  {rows.slice(0, 1000).map((r) => (
                    <tr key={r.id}>
                      <Td className="whitespace-nowrap font-mono"><Copyable value={r.tracking_code} label="mã vận đơn"><Link className="text-brand-700 hover:underline" to={`/wms/shipments?q=${encodeURIComponent(r.tracking_code)}`}>{r.tracking_code}</Link></Copyable></Td>
                      <Td className="font-mono text-xs">{r.order_id}</Td>
                      <Td className="text-xs">{r.pages.join(', ')}</Td>
                      <Td><ShipmentStateBadge state={r.state} />{r.context_changed && <span className="ml-1"><Badge tone="red">Đổi kho/hãng</Badge></span>}</Td>
                      <Td className="num whitespace-nowrap">{fmtDateTime(r.scanned_at)}{r.scanned_before_import && <span className="ml-1 text-xs text-ink-500">(trước khi lưu file)</span>}</Td>
                      <Td>{r.scanned_by_name || '—'}</Td>
                      <Td className="num whitespace-nowrap">{fmtDateTime(r.handed_over_at)}</Td>
                    </tr>
                  ))}
                </Table>
              )}
              {rows.length > 1000 && <p className="mt-2 text-xs text-ink-500">Hiển thị 1.000 dòng đầu; xuất CSV để xem đủ.</p>}
            </div>
          </Card>
        </>
      )}
      <Modal open={acting} title={archived ? 'Khôi phục file nguồn' : 'Loại bỏ file nguồn'} onClose={() => setActing(false)}
        footer={<><Button variant="secondary" onClick={() => setActing(false)}>Đóng</Button><Button variant={archived ? 'primary' : 'danger'} loading={act.isPending} disabled={reason.trim().length < 8} onClick={() => act.mutate()}>Xác nhận</Button></>}>
        <div className="space-y-3 text-sm">
          <p>{archived ? 'File xuất hiện lại trong danh sách đối soát.' : 'Chỉ ẩn file nguồn. Vận đơn, lượt quét và phiếu bàn giao được giữ nguyên.'}</p>
          <Field label="Lý do (ít nhất 8 ký tự) *"><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          <MutationError error={act.error} />
        </div>
      </Modal>
    </div>
  )
}
