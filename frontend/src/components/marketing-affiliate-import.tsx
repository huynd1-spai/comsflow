// Creator List import wizard (Upload -> Mapping -> Kiểm tra -> Đối soát -> Xác nhận) and batch history with rollback.
import { useMutation, useQuery } from '@tanstack/react-query'
import { Download, FileUp, RotateCcw } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { get, post, upload } from '../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../lib/format'
import { batchLabel, downloadFile, type Batch } from './marketing-ref-model'
import { ConfirmModal, Flash, ReadOnlyNote, useFlash, useInvalidateMk, useMkWrite } from './marketing-ui'
import { Badge, Button, Card, Empty, ErrorBox, Field, Notice, Spinner, Stat, Table, Td } from './ui'

interface Preview {
  filename: string; sheet: string; header_row: number; headers: string[]; mapping: Record<string, number>; columns: { key: string; label: string; required: boolean }[]; description_rows: number
  totals: { gmv: number; orders: number; rows: number; positive: number; commission: number }; errors: { row: number; message: string }[]; errors_total: number
  sample: { row_no: number; username: string; gmv: number; orders: number; live_gmv: number; video_gmv: number }[]; matched: number; unmatched: number
  duplicate_batch: Batch | null; supersedes: Batch | null; overlaps: Batch[]; suggested_period: { start: string; end: string } | null; can_commit: boolean; note: string
}
interface CommitResult { duplicate: boolean; batch: Batch; superseded: string | null; overlaps: Batch[]; message: string }
const STEPS = ['Tải file', 'Mapping cột', 'Kiểm tra', 'Đối soát', 'Xác nhận']
const BATCH_STATUS = { active: ['Đang dùng', 'green'], superseded: ['Đã bị thay thế', 'gray'], rolled_back: ['Đã hoàn tác', 'amber'] } as const

export function AffiliateImport() {
  const canWrite = useMkWrite()
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const fileRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [step, setStep] = useState(1)
  const [info, setInfo] = useState({ shop_id: '', shop_name: '', start: '', end: '' })
  const [mapping, setMapping] = useState<Record<string, number> | null>(null)
  const [plan, setPlan] = useState<Preview | null>(null)
  const [result, setResult] = useState<CommitResult | null>(null)
  const [rollback, setRollback] = useState<Batch | null>(null)
  const [exportError, setExportError] = useState<unknown>(null)
  const shops = useQuery({ queryKey: ['marketing', 'shops'], queryFn: () => get<{ id: number; name: string; channel: string }[]>('/master/shops'), staleTime: 60_000 })
  const batches = useQuery({ queryKey: ['marketing', 'affiliate-batches'], queryFn: () => get<Batch[]>('/marketing/affiliate/batches') })

  const form = (map: Record<string, number> | null, period = info) => {
    const fd = new FormData()
    fd.append('file', file!)
    if (period.shop_id) fd.append('shop_id', period.shop_id)
    fd.append('shop_name', period.shop_name)
    fd.append('start_date', period.start)
    fd.append('end_date', period.end)
    if (map) fd.append('mapping', JSON.stringify(map))
    return fd
  }
  const preview = useMutation({
    mutationFn: (v: { map: Record<string, number> | null; next: number; period?: typeof info }) => upload<Preview>('/marketing/affiliate/preview', form(v.map, v.period)),
    onSuccess: (p, v) => { setPlan(p); setMapping(p.mapping); setStep(v.next) },
  })
  const commit = useMutation({
    mutationFn: () => upload<CommitResult>('/marketing/affiliate/commit', form(mapping)),
    onSuccess: (r) => { setResult(r); reset(); if (r.duplicate) flash.warn(r.message); else flash.ok(r.message); invalidate() },
  })
  const undo = useMutation({ mutationFn: (b: Batch) => post<{ restored: string | null }>(`/marketing/affiliate/batches/${b.id}/rollback`), onSuccess: (r) => { setRollback(null); flash.ok(r.restored ? 'Đã hoàn tác và khôi phục bản trước của kỳ này.' : 'Đã hoàn tác báo cáo.'); invalidate() } })

  function reset() { setFile(null); setPlan(null); setMapping(null); setStep(1); if (fileRef.current) fileRef.current.value = '' }
  function pickFile(next: File | null) {
    setFile(next); setPlan(null); setMapping(null); setResult(null); preview.reset(); commit.reset()
    const dates = next?.name.match(/(?<!\d)(20\d{6})(?!\d)/g)
    const iso = (x: string) => `${x.slice(0, 4)}-${x.slice(4, 6)}-${x.slice(6, 8)}`
    if (dates) setInfo((s) => ({ ...s, start: iso(dates[0]), end: iso(dates[1] ?? dates[0]) }))
  }
  const infoReady = !!file && !!(info.shop_id || info.shop_name.trim()) && !!info.start && !!info.end && info.start <= info.end
  const tiktokShops = (shops.data ?? []).filter((s) => s.channel === 'tiktok')

  return (
    <div className="space-y-4">
      {!canWrite && <ReadOnlyNote />}
      <Notice tone="info">File <strong>Creator List</strong> (22 chỉ số) của TikTok Shop. Mỗi báo cáo gắn với một gian hàng và một kỳ. File cùng gian hàng, đúng cùng kỳ sẽ thay bản cũ (không cộng); kỳ chồng lấn được giữ riêng và không bao giờ cộng với nhau. File không tạo hồ sơ KOC.</Notice>
      <Flash items={flash.items} />
      {result && !result.duplicate && <Notice tone="success">Đã nhập {fmtNum(result.batch.row_count)} nhà sáng tạo, GMV {fmtVnd(result.batch.gmv)}. <Link to="/marketing/matching" className="font-medium underline">Đối soát tài khoản chưa khớp</Link></Notice>}
      {result && result.overlaps.length > 0 && <Notice tone="warning">Kỳ vừa nhập chồng lấn với: {result.overlaps.map(batchLabel).join('; ')}.</Notice>}

      {canWrite && (
        <Card title="Nhập báo cáo Creator List">
          <ol className="mb-4 flex flex-wrap gap-2 text-xs" aria-label="Các bước">{STEPS.map((s, i) => <li key={s} aria-current={step === i + 1 ? 'step' : undefined} className={`rounded-full px-3 py-1 ${step === i + 1 ? 'bg-brand-500 font-semibold text-white' : step > i + 1 ? 'bg-brand-100 text-brand-700' : 'bg-ink-100 text-ink-500'}`}>{i + 1}. {s}</li>)}</ol>
          {step === 1 && (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="File .xlsx / .csv (tối đa 40 MiB)"><input ref={fileRef} type="file" accept=".xlsx,.xlsm,.csv" onChange={(e) => pickFile(e.target.files?.[0] ?? null)} /></Field>
              <Field label="Gian hàng TikTok *">
                <select value={info.shop_id} onChange={(e) => setInfo((s) => ({ ...s, shop_id: e.target.value, shop_name: '' }))}><option value="">— Nhập tên khác bên dưới —</option>{tiktokShops.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
                {!info.shop_id && <input className="mt-1" value={info.shop_name} onChange={(e) => setInfo((s) => ({ ...s, shop_name: e.target.value }))} placeholder="Tên gian hàng" aria-label="Tên gian hàng" maxLength={200} />}
              </Field>
              <Field label="Từ ngày *" hint="Gợi ý lấy từ tên file, hãy kiểm tra lại."><input type="date" value={info.start} onChange={(e) => setInfo((s) => ({ ...s, start: e.target.value }))} /></Field>
              <Field label="Đến ngày *"><input type="date" value={info.end} min={info.start} onChange={(e) => setInfo((s) => ({ ...s, end: e.target.value }))} /></Field>
            </div>
          )}
          {step === 2 && plan && (
            <div className="space-y-2">
              <p className="text-sm text-ink-500">Dòng tiêu đề {plan.header_row}, sheet {plan.sheet}. Đã nhận {Object.values(mapping ?? {}).filter((i) => i >= 0).length}/{plan.columns.length} cột; chỉnh nếu TikTok đổi tên. Bắt buộc: các cột có dấu *.</p>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {plan.columns.map((c) => <label key={c.key} className="field block"><span>{c.label}{c.required ? ' *' : ''}</span><select value={mapping?.[c.key] ?? -1} onChange={(e) => setMapping((s) => ({ ...s, [c.key]: Number(e.target.value) }))}><option value={-1}>— Không gán —</option>{plan.headers.map((h, i) => <option key={i} value={i}>{h || `Cột ${i + 1}`}</option>)}</select></label>)}
              </div>
            </div>
          )}
          {(step === 3 || step === 5) && plan && (
            <div className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-4"><Stat label="Nhà sáng tạo" value={fmtNum(plan.totals.rows)} /><Stat label="GMV trong file" value={fmtVnd(plan.totals.gmv)} /><Stat label="Đơn Affiliate" value={fmtNum(plan.totals.orders)} /><Stat label="Creator có GMV" value={fmtNum(plan.totals.positive)} /></div>
              {plan.description_rows > 0 && <p className="text-sm text-ink-500">Đã bỏ dòng mô tả chỉ số ngay dưới tiêu đề.</p>}
              {plan.errors_total > 0 && <Notice tone="danger"><strong>{plan.errors_total} lỗi: không nhập dòng nào cho đến khi sửa.</strong><ul className="mt-1 max-h-40 list-disc overflow-auto pl-5">{plan.errors.map((e, i) => <li key={i}>{e.row ? `Dòng ${e.row}: ` : ''}{e.message}</li>)}</ul></Notice>}
              {step === 3 && plan.sample.length > 0 && <Table head={[{ label: 'Username' }, { label: 'GMV', right: true }, { label: 'Đơn', right: true }, { label: 'GMV LIVE', right: true }, { label: 'GMV Video', right: true }]}>{plan.sample.map((r) => <tr key={r.row_no}><Td>{r.username}</Td><Td right>{fmtNum(r.gmv)}</Td><Td right>{fmtNum(r.orders)}</Td><Td right>{fmtNum(r.live_gmv)}</Td><Td right>{fmtNum(r.video_gmv)}</Td></tr>)}</Table>}
              {step === 5 && (
                <div className="space-y-2 text-sm">
                  <p>File <strong>{plan.filename}</strong> · gian hàng <strong>{info.shop_id ? tiktokShops.find((s) => String(s.id) === info.shop_id)?.name : info.shop_name}</strong> · kỳ <strong>{fmtDate(info.start)} – {fmtDate(info.end)}</strong></p>
                  {plan.duplicate_batch && <Notice tone="warning">File này đã được nhập cho đúng gian hàng và kỳ ({plan.duplicate_batch.filename}). Nhập lại sẽ không cộng GMV.</Notice>}
                  {plan.supersedes && <Notice tone="warning">Sẽ thay báo cáo đang dùng của cùng kỳ: <strong>{plan.supersedes.filename}</strong> (GMV {fmtVnd(plan.supersedes.gmv)}). Có thể hoàn tác.</Notice>}
                  {plan.overlaps.length > 0 && <Notice tone="warning">Kỳ này chồng lấn với {plan.overlaps.map(batchLabel).join('; ')}. Hai báo cáo được giữ riêng, không cộng dồn.</Notice>}
                </div>
              )}
            </div>
          )}
          {step === 4 && plan && (
            <div className="grid gap-3 sm:grid-cols-2">
              <Stat label="Khớp đúng một KOC" value={fmtNum(plan.matched)} tone="good" sub="Theo username hồ sơ, tài khoản phụ và quyết định đối soát tay" />
              <Stat label="Chưa khớp" value={fmtNum(plan.unmatched)} sub="Vào nhóm Organic / Chưa khớp; không tự tạo KOC" />
              <p className="text-sm text-ink-500 sm:col-span-2">KOC có hai loại booking trong kỳ hoặc không có booking sẽ nằm ở "Chưa phân bổ", không cộng vào cả hai nhóm.</p>
            </div>
          )}
          <div className="mt-3"><ErrorBox error={preview.error ?? commit.error} /></div>
          <div className="mt-4 flex flex-wrap gap-2">
            {step > 1 && <Button variant="secondary" onClick={() => setStep(step - 1)} disabled={preview.isPending || commit.isPending}>Quay lại</Button>}
            {step === 1 && <Button onClick={() => preview.mutate({ map: null, next: 2 })} loading={preview.isPending} disabled={!infoReady}><FileUp className="h-4 w-4" />Đọc file</Button>}
            {step === 2 && <Button onClick={() => preview.mutate({ map: mapping, next: 3 })} loading={preview.isPending}>Kiểm tra</Button>}
            {step === 3 && <Button onClick={() => setStep(4)} disabled={!plan?.can_commit}>Tiếp tục đối soát</Button>}
            {step === 4 && <Button onClick={() => setStep(5)}>Tiếp tục</Button>}
            {step === 5 && <Button onClick={() => commit.mutate()} loading={commit.isPending} disabled={!plan?.can_commit}>Xác nhận nhập</Button>}
            {step > 1 && <Button variant="ghost" onClick={reset}>Chọn file khác</Button>}
          </div>
        </Card>
      )}

      <Card title="Lịch sử báo cáo" padded={false}>
        {batches.isLoading && <Spinner />}
        <div className="px-4"><ErrorBox error={batches.error ?? exportError} /></div>
        {batches.data?.length === 0 ? <div className="p-4"><Empty>Chưa nhập báo cáo nào.</Empty></div> : (
          <Table head={[{ label: 'File' }, { label: 'Gian hàng' }, { label: 'Kỳ' }, { label: 'Creator', right: true }, { label: 'GMV', right: true }, { label: 'Đơn', right: true }, { label: 'Trạng thái' }, { label: 'Nhập lúc' }, { label: 'Thao tác', right: true }]}>
            {(batches.data ?? []).map((b) => (
              <tr key={b.id}><Td>{b.filename}</Td><Td>{b.shop_name}</Td><Td>{fmtDate(b.start_date)} – {fmtDate(b.end_date)}</Td><Td right>{fmtNum(b.row_count)}</Td><Td right>{fmtNum(b.gmv)}</Td><Td right>{fmtNum(b.orders)}</Td>
                <Td><Badge tone={BATCH_STATUS[b.status][1]}>{BATCH_STATUS[b.status][0]}</Badge></Td><Td>{fmtDate(b.completed_at)}</Td>
                <Td right><span className="inline-flex gap-1">
                  {b.status === 'active' && <Button size="sm" variant="ghost" aria-label={`Xuất ${b.filename}`} onClick={() => { setExportError(null); downloadFile(`/marketing/affiliate/batches/${b.id}/export`, {}, 'gmv-affiliate.xlsx').catch(setExportError) }}><Download className="h-3.5 w-3.5" /></Button>}
                  {canWrite && b.status !== 'rolled_back' && <Button size="sm" variant="ghost" onClick={() => { undo.reset(); setRollback(b) }}><RotateCcw className="h-3.5 w-3.5" />Hoàn tác</Button>}
                </span></Td></tr>
            ))}
          </Table>
        )}
      </Card>
      {rollback && <ConfirmModal title="Hoàn tác báo cáo" confirmLabel="Hoàn tác" variant="danger" loading={undo.isPending} error={undo.error} onClose={() => setRollback(null)} onConfirm={() => undo.mutate(rollback)}>
        Báo cáo <strong>{rollback.filename}</strong> sẽ không được dùng nữa (dữ liệu gốc vẫn giữ). Nếu nó đã thay một bản của cùng kỳ thì bản đó được dùng lại.
      </ConfirmModal>}
    </div>
  )
}
