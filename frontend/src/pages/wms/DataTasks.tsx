import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Download, FileUp, Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Stat, Table, Td, toastResult, Copyable } from '../../components/ui'
import { MutationError, OfficeOnly, ReadOnlyNotice, WarehouseSelect, useCarriers, useWmsAccess } from '../../components/wms-ui'
import { OrdersFileImport, PdfSourceImport } from '../../components/wms-sources'
import {
  IMPORT_TEMPLATE_CSV, STATUS_NAME, STATUS_ORDER, downloadText, exportShipmentsCsv, localToday,
  type ImportResult, type ImportRow, type Shipment, type ShipmentStatus,
} from '../../components/wms-model'
import { ApiError, post, put, upload } from '../../lib/api'
import { fmtNum } from '../../lib/format'

const ACTION: Record<ImportRow['action'], { label: string; tone: 'green' | 'blue' | 'gray' | 'red' }> = {
  create: { label: 'Tạo mới', tone: 'green' }, update: { label: 'Cập nhật', tone: 'blue' }, skip: { label: 'Bỏ qua', tone: 'gray' }, error: { label: 'Lỗi', tone: 'red' },
}

export default function WmsDataTasks() {
  const { canManage } = useWmsAccess()
  return (
    <>
      <PageHeader title="Nhập dữ liệu / tác vụ dữ liệu" subtitle="Nhập đơn cần xuất (tem PDF, file đơn hàng đầy đủ hoặc danh sách rút gọn), cấu hình tiền tố mã, dọn dữ liệu an toàn và xuất file." />
      <OfficeOnly>
        {!canManage && <div className="mb-4"><ReadOnlyNotice /></div>}
        <div className="space-y-6">
          {canManage && <PdfSourceImport />}
          {canManage && <OrdersFileImport />}
          {canManage && <ImportWizard />}
          <PrefixConfig canManage={canManage} />
          <StaleTask canManage={canManage} />
          <ExportCard />
        </div>
      </OfficeOnly>
    </>
  )
}

// ---------------------------------------------------------------- import wizard

function ImportWizard() {
  const qc = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportResult | null>(null)
  const [done, setDone] = useState<ImportResult | null>(null)
  const [warehouse, setWarehouse] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const send = (dry: boolean) => {
    const fd = new FormData()
    fd.append('file', file!)
    fd.append('dry_run', dry ? 'true' : 'false')
    if (warehouse) fd.append('warehouse_id', warehouse)
    return upload<ImportResult>('/wms/shipments/import', fd)
  }
  const previewMut = useMutation({ mutationFn: () => send(true), onSuccess: (r) => { setPreview(r); setDone(null) } })
  const commitMut = useMutation({
    mutationFn: () => send(false),
    onSuccess: (r) => { setDone(r); setPreview(null); setFile(null); if (input.current) input.current.value = ''; void qc.invalidateQueries({ queryKey: ['wms'] }) },
  })
  const reset = () => { setFile(null); setPreview(null); setDone(null); previewMut.reset(); commitMut.reset(); if (input.current) input.current.value = '' }
  const step = done ? 3 : preview ? 2 : 1
  const importable = preview ? preview.created + preview.updated : 0

  return (
    <Card title="Nhập danh sách vận đơn rút gọn (4 cột)" actions={<Button size="sm" variant="secondary" onClick={() => downloadText('mau-nhap-van-don.csv', IMPORT_TEMPLATE_CSV)}><Download className="h-4 w-4" />Tải file mẫu</Button>}>
      <ol className="mb-4 flex flex-wrap gap-3 text-sm" aria-label="Các bước">
        {['Chọn file', 'Xem trước', 'Hoàn tất'].map((t, i) => (
          <li key={t} aria-current={step === i + 1 ? 'step' : undefined} className={`rounded-full px-3 py-1 ${step === i + 1 ? 'bg-brand-600 font-medium text-white' : 'bg-ink-100 text-ink-700'}`}>{i + 1}. {t}</li>
        ))}
      </ol>
      <div className="space-y-4">
        <Notice tone="info">
          Cột <b>Mã vận đơn</b> (bắt buộc), <b>Mã đơn hàng</b>, <b>Đơn vị vận chuyển</b>, <b>Ngày</b>. Nhập lại cùng mã vận đơn sẽ cập nhật liên kết đơn / ĐVVC và
          <b> không bao giờ hạ trạng thái</b> vận đơn đã quét hoặc đã bàn giao. Dữ liệu chỉ từ file bạn tải lên, chưa có kết nối API vận chuyển.
        </Notice>
        {step !== 3 && (
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-full sm:w-52"><WarehouseSelect value={warehouse} onChange={(v) => { setWarehouse(v); setPreview(null) }} label="Kho cho vận đơn mới" emptyLabel="— Không chọn —" /></div>
            <label className="field block min-w-[16rem] flex-1"><span>File vận đơn (.xlsx hoặc .csv, tối đa 40 MiB)</span>
              <input ref={input} type="file" accept=".xlsx,.xlsm,.csv,.txt" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setPreview(null); previewMut.reset() }} />
            </label>
            <Button loading={previewMut.isPending} disabled={!file} onClick={() => previewMut.mutate()}><FileUp className="h-4 w-4" />Xem trước</Button>
          </div>
        )}
        <MutationError error={previewMut.error ?? commitMut.error} />

        {preview && (
          <div className="space-y-3">
            <section aria-label="Kết quả xem trước" className="grid grid-cols-2 gap-4 lg:grid-cols-5">
              <Stat label="Tổng số dòng" value={fmtNum(preview.total_rows)} />
              <Stat label="Sẽ tạo mới" value={fmtNum(preview.created)} tone="good" />
              <Stat label="Sẽ cập nhật" value={fmtNum(preview.updated)} />
              <Stat label="Bỏ qua" value={fmtNum(preview.skipped)} sub="Trùng, không đổi, đã hủy" />
              <Stat label="Dòng lỗi" value={fmtNum(preview.error_count)} tone={preview.error_count ? 'bad' : 'neutral'} sub="Không được nhập" />
            </section>
            {preview.pending_prescans > 0 && <Notice tone="info">{fmtNum(preview.pending_prescans)} mã trong file đã được quét trước: sẽ tự khớp thành “đã tít” với giờ và người quét ban đầu.</Notice>}
            {preview.warnings.map((w) => <Notice key={w} tone="warning">{w}</Notice>)}
            {preview.error_count > 0 && (
              <div>
                <h3 className="mb-1 text-sm font-semibold text-rose-700">Dòng lỗi (sẽ bị bỏ qua khi nhập)</h3>
                <Table head={[{ label: 'Dòng', right: true }, { label: 'Mã vận đơn' }, { label: 'Lỗi' }]}>
                  {preview.errors.slice(0, 100).map((e) => <tr key={e.row}><Td right>{e.row}</Td><Td className="font-mono">{e.code || '—'}</Td><Td className="text-rose-700">{e.message}</Td></tr>)}
                </Table>
              </div>
            )}
            <div>
              <h3 className="mb-1 text-sm font-semibold">Xem trước {Math.min(preview.preview.length, 300)} dòng đầu</h3>
              <Table head={[{ label: 'Dòng', right: true }, { label: 'Mã vận đơn' }, { label: 'Mã đơn hàng' }, { label: 'ĐVVC' }, { label: 'Ngày' }, { label: 'Hành động' }, { label: 'Ghi chú' }]}>
                {preview.preview.map((r) => (
                  <tr key={r.row}>
                    <Td right>{r.row}</Td><Td className="font-mono">{r.code}</Td><Td>{r.order || '—'}</Td><Td>{r.carrier || '—'}</Td><Td>{r.date || '—'}</Td>
                    <Td><Badge tone={ACTION[r.action].tone}>{ACTION[r.action].label}</Badge></Td><Td className="text-xs text-ink-500">{r.message}</Td>
                  </tr>
                ))}
              </Table>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button loading={commitMut.isPending} disabled={importable === 0} onClick={() => commitMut.mutate()}>Xác nhận nhập {fmtNum(importable)} dòng</Button>
              <Button variant="secondary" onClick={reset}>Hủy</Button>
            </div>
            {importable === 0 && <p className="text-sm text-ink-500">Không có dòng hợp lệ nào để nhập; hãy sửa file và xem trước lại.</p>}
          </div>
        )}

        {done && (
          <div className="space-y-3">
            <Notice tone="success">Đã nhập xong từ "{done.filename}": tạo mới {fmtNum(done.created)}, cập nhật {fmtNum(done.updated)}, bỏ qua {fmtNum(done.skipped)}, lỗi {fmtNum(done.error_count)}.{(done.reconciled_scans ?? 0) + (done.reconciled_duplicates ?? 0) > 0 && ` Tự khớp lượt quét trước: ${fmtNum(done.reconciled_scans ?? 0)} đã tít, ${fmtNum(done.reconciled_duplicates ?? 0)} trùng.`}</Notice>
            <Button variant="secondary" onClick={reset}><Upload className="h-4 w-4" />Nhập file khác</Button>
          </div>
        )}
      </div>
    </Card>
  )
}

// ---------------------------------------------------------------- carrier prefixes

function PrefixConfig({ canManage }: { canManage: boolean }) {
  const qc = useQueryClient()
  const carriers = useCarriers()
  const [draft, setDraft] = useState<Record<string, string>>({})
  const save = useMutation({ meta: { success: 'Đã lưu tiền tố đơn vị vận chuyển.' },
    mutationFn: ({ id, text }: { id: string; text: string }) => put(`/wms/carriers/${id}/prefixes`, { tracking_prefixes: text.split(/[,;\s]+/).filter(Boolean) }),
    onSuccess: (_r, v) => { setDraft((d) => { const n = { ...d }; delete n[v.id]; return n }); void qc.invalidateQueries({ queryKey: ['wms', 'carriers'] }) },
  })
  return (
    <Card title="Tiền tố mã vận đơn theo đơn vị vận chuyển" padded={false}>
      <div className="space-y-3 p-4">
        <p className="text-sm text-ink-500">Tiền tố dài nhất khớp (VD: SPX, GHN) và mẫu mã của hãng chỉ dùng để gợi ý cho mã chưa có nguồn và để điền hãng khi thêm tay / nhập danh sách. ĐVVC được quản lý ở Master Data &gt; Đối tác (loại DVVC); chỉ tiền tố được lưu tại đây.</p>
        {carriers.isLoading ? null : (carriers.data ?? []).length === 0 ? <Empty>Chưa có đơn vị vận chuyển. Thêm đối tác loại DVVC trong Master Data.</Empty> : (
          <Table head={[{ label: 'ĐVVC' }, { label: 'Tiền tố (cách nhau bằng dấu phẩy)' }, ...(canManage ? [{ label: '' }] : [])]}>
            {(carriers.data ?? []).map((c) => {
              const text = draft[c.id] ?? c.tracking_prefixes.join(', ')
              return (
                <tr key={c.id}>
                  <Td className="font-medium">{c.name}</Td>
                  <Td>{canManage ? <input aria-label={`Tiền tố của ${c.name}`} value={text} onChange={(e) => setDraft({ ...draft, [c.id]: e.target.value })} placeholder="SPX, SPXVN" /> : (text || '—')}</Td>
                  {canManage && <Td><Button size="sm" variant="secondary" disabled={draft[c.id] === undefined} loading={save.isPending && save.variables?.id === c.id} onClick={() => save.mutate({ id: c.id, text })}>Lưu</Button></Td>}
                </tr>
              )
            })}
          </Table>
        )}
        <MutationError error={save.error} />
        {!canManage && <p className="text-xs text-ink-500">Chỉ Owner, Admin và Quản lý được sửa tiền tố.</p>}
      </div>
    </Card>
  )
}

// ---------------------------------------------------------------- stale imported shipments

interface StalePreview { days: number; count: number; sample: Shipment[] }

function StaleTask({ canManage }: { canManage: boolean }) {
  const qc = useQueryClient()
  const [days, setDays] = useState(30)
  const [pv, setPv] = useState<StalePreview | null>(null)
  const [confirm, setConfirm] = useState(false)
  const setResult = toastResult
  const preview = useMutation({ mutationFn: () => post<StalePreview>('/wms/tasks/cancel-stale-imports', { days, dry_run: true }), onSuccess: (r) => { setPv(r); setResult('') } })
  const run = useMutation({
    mutationFn: () => post<{ cancelled: number }>('/wms/tasks/cancel-stale-imports', { days: pv!.days, dry_run: false, expected_count: pv!.count }),
    onSuccess: (r) => { setConfirm(false); setPv(null); setResult(`Đã hủy ${fmtNum(r.cancelled)} vận đơn.`); void qc.invalidateQueries({ queryKey: ['wms'] }) },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) { setConfirm(false); setPv(null) } },
  })
  return (
    <Card title="Tác vụ: hủy vận đơn nhập từ file chưa quét quá N ngày">
      <div className="space-y-3">
        <p className="text-sm text-ink-500">Chỉ ảnh hưởng vận đơn <b>nhập từ file</b> (tem PDF, file đơn hàng, danh sách), đang "Chờ quét", chưa từng quét và chưa nằm trong phiếu bàn giao, có ngày (trên file) cũ hơn N ngày. Vận đơn chỉ chuyển sang "Đã hủy" (giữ lịch sử), không bị xóa.</p>
        {!canManage ? <p className="text-sm text-ink-500">Chỉ Owner, Admin và Quản lý được chạy tác vụ này.</p> : (
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Số ngày (N)" className="w-32"><input type="number" min={1} max={365} value={days} onChange={(e) => { setDays(Number(e.target.value) || 1); setPv(null) }} /></Field>
            <Button variant="secondary" loading={preview.isPending} onClick={() => preview.mutate()}>Xem trước số lượng</Button>
          </div>
        )}
        <MutationError error={preview.error} />
        {pv && (
          <div className="space-y-2">
            <Notice tone={pv.count ? 'warning' : 'info'}>{pv.count ? <>Có <b>{fmtNum(pv.count)}</b> vận đơn sẽ bị hủy (cũ hơn {pv.days} ngày).</> : `Không có vận đơn nào cũ hơn ${pv.days} ngày.`}</Notice>
            {pv.sample.length > 0 && (
              <Table head={[{ label: 'Mã vận đơn' }, { label: 'Mã đơn' }, { label: 'ĐVVC' }, { label: 'Ngày' }]}>
                {pv.sample.map((s) => <tr key={s.id}><Td className="font-mono"><Copyable value={s.tracking_code} label="mã vận đơn">{s.tracking_code}</Copyable></Td><Td>{s.order_number || '—'}</Td><Td>{s.carrier_name || '—'}</Td><Td>{s.ship_date ?? '—'}</Td></tr>)}
              </Table>
            )}
            {pv.count > 20 && <p className="text-xs text-ink-500">Hiển thị 20 vận đơn đầu tiên.</p>}
            {pv.count > 0 && <Button variant="danger" onClick={() => { run.reset(); setConfirm(true) }}>Hủy {fmtNum(pv.count)} vận đơn…</Button>}
          </div>
        )}
      </div>
      <Modal open={confirm} title="Xác nhận hủy hàng loạt" onClose={() => setConfirm(false)}
        footer={<><Button variant="secondary" onClick={() => setConfirm(false)}>Không hủy</Button><Button variant="danger" loading={run.isPending} onClick={() => run.mutate()}>Hủy {fmtNum(pv?.count ?? 0)} vận đơn</Button></>}>
        <div className="space-y-3 text-sm">
          <p>Hủy <b>{fmtNum(pv?.count ?? 0)}</b> vận đơn nhập từ file chưa quét quá {pv?.days} ngày. Vận đơn đã hủy không xuất kho được và không mở lại được; lịch sử vẫn được giữ.</p>
          <MutationError error={run.error} />
        </div>
      </Modal>
    </Card>
  )
}

// ---------------------------------------------------------------- export

function ExportCard() {
  const [status, setStatus] = useState<'' | ShipmentStatus>('')
  const setMsg = toastResult
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<unknown>(null)
  async function run() {
    setBusy(true); setMsg(''); setErr(null)
    try {
      const { csv, count, truncated } = await exportShipmentsCsv({ status: status || undefined })
      downloadText(`van-don_${status || 'tat-ca'}_${localToday()}.csv`, csv)
      setMsg(`Đã xuất ${fmtNum(count)} vận đơn${truncated ? ' (giới hạn 20.000 dòng)' : ''}.`)
    } catch (e) { setErr(e) } finally { setBusy(false) }
  }
  return (
    <Card title="Xuất dữ liệu vận đơn (CSV)">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Trạng thái" className="w-full sm:w-56">
          <select value={status} onChange={(e) => setStatus(e.target.value as '' | ShipmentStatus)}>
            <option value="">Tất cả trạng thái</option>
            {STATUS_ORDER.map((s) => <option key={s} value={s}>{STATUS_NAME[s]}</option>)}
          </select>
        </Field>
        <Button variant="secondary" loading={busy} onClick={run}><Download className="h-4 w-4" />Xuất CSV</Button>
      </div>
      <div className="mt-3 space-y-2"><ErrorBox error={err} /></div>
    </Card>
  )
}
