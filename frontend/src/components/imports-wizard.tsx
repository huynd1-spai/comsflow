import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { FileSpreadsheet, UploadCloud } from 'lucide-react'
import { useId, useRef, useState, type DragEvent } from 'react'
import { Badge, Button, Card, ErrorBox, Field, Notice, Spinner, Table, Td } from './ui'
import { get, post, upload } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { DATA_QUERY_KEYS, NEEDS_LABEL, type ImportKind, type ImportPreview, type ImportRecordRow } from './imports-types'

const MAX_BYTES = 40 * 1024 * 1024
const ACCEPT = '.xlsx,.xlsm,.csv'

function fileProblem(f: File): string | null {
  if (!/\.(xlsx|xlsm|csv)$/i.test(f.name)) return 'Chỉ hỗ trợ file .xlsx hoặc .csv.'
  if (f.size > MAX_BYTES) return `File ${(f.size / 1024 / 1024).toFixed(1)} MiB vượt giới hạn 40 MiB.`
  if (f.size === 0) return 'File rỗng.'
  return null
}

export default function ImportWizard() {
  const qc = useQueryClient()
  const inputId = useId()
  const fileRef = useRef<HTMLInputElement>(null)
  const kinds = useQuery({ queryKey: ['imports', 'kinds'], queryFn: () => get<ImportKind[]>('/imports/kinds'), staleTime: 3_600_000 })

  const [kindId, setKindId] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [fileErr, setFileErr] = useState<string | null>(null)
  const [ps, setPs] = useState('')
  const [pe, setPe] = useState('')
  const [src, setSrc] = useState('')
  const [drag, setDrag] = useState(false)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [done, setDone] = useState<ImportRecordRow | null>(null)
  const [netOk, setNetOk] = useState(false)
  const [replace, setReplace] = useState(false)
  const [dup, setDup] = useState(false)

  const kind = kinds.data?.find((k) => k.id === kindId)

  const resetResult = () => { setPreview(null); setDone(null); setNetOk(false); setReplace(false); setDup(false); previewM.reset(); commitM.reset() }

  const previewM = useMutation({
    mutationFn: () => {
      const fd = new FormData()
      fd.append('kind', kindId)
      fd.append('file', file as File)
      if (kind?.needs_period) { fd.append('period_start', ps); fd.append('period_end', pe) }
      if (kind?.needs_source_channel) fd.append('source_channel', src)
      return upload<ImportPreview>('/imports/preview', fd)
    },
    onSuccess: (d) => { setPreview(d); setDone(null); setNetOk(false); setReplace(false); setDup(false) },
  })

  const commitM = useMutation({
    mutationFn: () => post<ImportRecordRow>('/imports/commit', {
      stage_id: preview?.stage_id, replace_overlaps: replace, allow_duplicate: dup, net_settlement_confirmed: netOk,
    }),
    onSuccess: (d) => {
      setDone(d)
      setPreview(null)
      setFile(null)
      if (fileRef.current) fileRef.current.value = ''
      for (const k of DATA_QUERY_KEYS) void qc.invalidateQueries({ queryKey: [k] })
    },
  })

  function pick(f: File | null | undefined) {
    resetResult()
    if (!f) { setFile(null); setFileErr(null); return }
    const p = fileProblem(f)
    setFileErr(p)
    setFile(p ? null : f)
  }
  function onDrop(e: DragEvent) {
    e.preventDefault()
    setDrag(false)
    pick(e.dataTransfer.files?.[0])
  }

  const periodBad = !!kind?.needs_period && (!ps || !pe || ps > pe)
  const srcBad = !!kind?.needs_source_channel && !src
  const canPreview = !!kind && !!file && !periodBad && !srcBad

  const blockers: string[] = []
  if (preview) {
    if (preview.needs.length) blockers.push('Còn thiếu: ' + preview.needs.map((n) => NEEDS_LABEL[n] ?? n).join(', ') + '.')
    if (preview.kind === 'tiktok_settle' && !netOk) blockers.push('Cần xác nhận cột “Số tiền quyết toán ước tính” là số quyết toán ròng.')
    if (preview.overlaps.length > 0 && !replace) blockers.push('Cần xác nhận thay thế nguồn ADS chồng kỳ.')
    if (preview.duplicate_of && !dup) blockers.push('File trùng với một lần nhập trước: cần xác nhận cho phép nhập lại.')
  }

  return (
    <Card title="Nhập file mới">
      <div className="space-y-4">
        <ol className="flex flex-wrap gap-2 text-xs text-ink-500" aria-label="Các bước">
          <li><Badge tone={!preview && !done ? 'brand' : 'gray'}>1. Chọn loại và file</Badge></li>
          <li><Badge tone={preview ? 'brand' : 'gray'}>2. Xem trước và xác nhận</Badge></li>
          <li><Badge tone={done ? 'green' : 'gray'}>3. Ghi nhận</Badge></li>
        </ol>

        {kinds.isLoading && <Spinner />}
        <ErrorBox error={kinds.error} onRetry={() => kinds.refetch()} />

        <div className="grid gap-3 md:grid-cols-2">
          <Field label="Loại file">
            <select value={kindId} onChange={(e) => { setKindId(e.target.value); resetResult() }}>
              <option value="">— Chọn loại file —</option>
              {kinds.data?.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
            </select>
          </Field>
          {kind?.needs_source_channel && (
            <Field label="Kênh nguồn" hint="Dùng để ghép đúng payout/giao dịch với TikTok hoặc Shopee.">
              <select value={src} onChange={(e) => { setSrc(e.target.value); resetResult() }}>
                <option value="">— Chọn kênh —</option>
                <option value="tiktok">TikTok Shop</option>
                <option value="shopee">Shopee</option>
              </select>
            </Field>
          )}
        </div>

        {kind?.needs_period && (
          <div className="grid gap-3 sm:grid-cols-2 md:max-w-xl">
            <Field label="Kỳ báo cáo: từ ngày" hint="Kỳ xuất báo cáo ADS (file không có chi phí từng ngày).">
              <input type="date" value={ps} max={pe || undefined} onChange={(e) => { setPs(e.target.value); resetResult() }} />
            </Field>
            <Field label="Đến ngày">
              <input type="date" value={pe} min={ps || undefined} onChange={(e) => { setPe(e.target.value); resetResult() }} />
            </Field>
            {ps && pe && ps > pe && <div className="sm:col-span-2"><Notice tone="danger">Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.</Notice></div>}
          </div>
        )}

        <div
          onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
          onDragLeave={() => setDrag(false)}
          onDrop={onDrop}
          className={clsx('flex flex-col items-center gap-2 rounded-xl border-2 border-dashed p-6 text-center transition', drag ? 'border-brand-500 bg-brand-50' : 'border-ink-300 bg-ink-50')}
        >
          {file ? <FileSpreadsheet className="h-8 w-8 text-brand-500" /> : <UploadCloud className="h-8 w-8 text-ink-300" />}
          {file ? (
            <div className="text-sm"><span className="font-medium break-all">{file.name}</span> <span className="text-ink-500">({(file.size / 1024).toLocaleString('vi-VN', { maximumFractionDigits: 0 })} KiB)</span></div>
          ) : (
            <div className="text-sm text-ink-500">Kéo thả file vào đây hoặc chọn từ máy (XLSX / CSV, tối đa 40 MiB).</div>
          )}
          <label htmlFor={inputId} className="sr-only">Chọn file nhập</label>
          <input id={inputId} ref={fileRef} type="file" accept={ACCEPT} className="!w-auto max-w-full text-xs" onChange={(e) => pick(e.target.files?.[0])} />
        </div>
        {fileErr && <Notice tone="danger">{fileErr}</Notice>}

        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => previewM.mutate()} disabled={!canPreview} loading={previewM.isPending}>Xem trước</Button>
          {!canPreview && <span className="text-xs text-ink-500">Chọn loại file, file{kind?.needs_period ? ', kỳ báo cáo' : ''}{kind?.needs_source_channel ? ', kênh nguồn' : ''} để xem trước.</span>}
        </div>
        <ErrorBox error={previewM.error} />

        {preview && (
          <div className="space-y-3 border-t border-ink-100 pt-4">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Badge tone="brand">{kind?.label ?? preview.kind}</Badge>
              <span>Sheet <b>{preview.sheet}</b></span>
              <span className="text-ink-500">·</span>
              <span><b className="num">{fmtNum(preview.rows)}</b> dòng dữ liệu hợp lệ</span>
            </div>

            {preview.duplicate_of && (
              <Notice tone="danger">
                <b>File này đã được nhập trước đó</b> (trùng mã băm nội dung). Nhập lại không cộng thêm dòng mới nhưng sẽ ghi đè các dòng trùng khóa bằng cùng dữ liệu. Chỉ tiếp tục nếu bạn thực sự muốn nhập lại.
                <label className="mt-2 flex items-start gap-2 font-medium"><input type="checkbox" className="mt-1" checked={dup} onChange={(e) => setDup(e.target.checked)} />Tôi hiểu file đã được nhập và vẫn muốn nhập lại (allow_duplicate)</label>
              </Notice>
            )}

            {preview.overlaps.length > 0 && (
              <Notice tone="warning">
                <b>Kỳ ADS chồng với nguồn đã nhập:</b> nếu giữ cả hai, chi phí quảng cáo sẽ bị tính hai lần.
                <ul className="mt-1 list-disc pl-5">
                  {preview.overlaps.map((o) => <li key={`${o.from}-${o.to}`}>{fmtDate(o.from)} → {fmtDate(o.to)}</li>)}
                </ul>
                <label className="mt-2 flex items-start gap-2 font-medium"><input type="checkbox" className="mt-1" checked={replace} onChange={(e) => setReplace(e.target.checked)} />Thay thế nguồn ADS chồng kỳ</label>
              </Notice>
            )}

            {preview.needs.length > 0 && (
              <Notice tone="danger">Còn thiếu thông tin bắt buộc: {preview.needs.map((n) => NEEDS_LABEL[n] ?? n).join(', ')}. Nhập đủ rồi bấm “Xem trước” lại.</Notice>
            )}

            {preview.warnings.length > 0 && (
              <Notice tone="warning">
                <div className="font-medium">Cảnh báo khi đọc file</div>
                <ul className="mt-1 list-disc pl-5">{preview.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
              </Notice>
            )}

            <div>
              <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-500">Tiêu đề cột nhận diện được ({preview.headers.length})</div>
              <div className="flex flex-wrap gap-1">{preview.headers.map((h, i) => <span key={i} className="rounded bg-ink-100 px-1.5 py-0.5 text-xs text-ink-700">{h}</span>)}</div>
            </div>

            <div>
              <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-500">Dòng mẫu (tối đa 5 dòng đầu, 14 cột đầu)</div>
              <div className="rounded-lg border border-ink-100">
                <Table head={Array.from({ length: Math.max(0, ...preview.sample.map((r) => r.length)) }, (_, i) => ({ label: `Cột ${i + 1}` }))}>
                  {preview.sample.map((r, i) => (
                    <tr key={i}>{r.map((c, j) => <Td key={j} className="max-w-[16rem] truncate whitespace-nowrap">{c == null ? '' : String(c)}</Td>)}</tr>
                  ))}
                </Table>
              </div>
            </div>

            {preview.kind === 'tiktok_settle' && (
              <Notice tone="info">
                <label className="flex items-start gap-2 font-medium"><input type="checkbox" className="mt-1" checked={netOk} onChange={(e) => setNetOk(e.target.checked)} />Tôi xác nhận cột ‘Số tiền quyết toán ước tính’ là số quyết toán ròng</label>
                <p className="mt-1 text-xs">Hệ thống dùng cột này làm doanh thu “sẽ quyết toán”. Nếu file xuất sai cột, lợi nhuận sẽ lệch.</p>
              </Notice>
            )}

            {blockers.length > 0 && <ul className="list-disc pl-5 text-xs text-amber-800">{blockers.map((b) => <li key={b}>{b}</li>)}</ul>}
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => commitM.mutate()} disabled={blockers.length > 0} loading={commitM.isPending}>Ghi nhận {fmtNum(preview.rows)} dòng</Button>
              <Button variant="ghost" onClick={() => { resetResult() }}>Hủy xem trước</Button>
            </div>
            <ErrorBox error={commitM.error} />
          </div>
        )}

        {done && (
          <Notice tone="success">
            <div className="font-medium">Đã ghi nhận “{done.filename}” ({done.label})</div>
            <div className="mt-1 flex flex-wrap gap-x-4 text-sm"><span>Tổng: <b className="num">{fmtNum(done.rows_total)}</b></span><span>Dòng mới: <b className="num">{fmtNum(done.rows_new)}</b></span><span>Dòng cập nhật: <b className="num">{fmtNum(done.rows_updated)}</b></span></div>
            <p className="mt-1 text-xs">Dữ liệu chồng khóa được cập nhật, không cộng thêm: nhập lại cùng đơn/cùng kỳ chỉ ghi đè bản cũ nên số liệu không bị nhân đôi.</p>
            {done.warnings.length > 0 && <ul className="mt-1 list-disc pl-5 text-xs">{done.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>}
          </Notice>
        )}
      </div>
    </Card>
  )
}
