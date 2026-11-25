import { useMutation, useQuery } from '@tanstack/react-query'
import { FileUp } from 'lucide-react'
import { useRef, useState } from 'react'
import { FIELD_LABELS, IMPORT_ACTION, type ImportPlan, type ImportResult, type ImportRun } from '../../components/marketing-model'
import { ConfirmModal, Flash, ReadOnlyNote, useCampaignList, useFlash, useInvalidateMk, useMkWrite } from '../../components/marketing-ui'
import { Badge, Button, Card, Empty, ErrorBox, Field, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { get, upload } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

export default function DataCenter() {
  const canWrite = useMkWrite()
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const camps = useCampaignList('active,draft')
  const fileRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [campaign, setCampaign] = useState('')
  const [plan, setPlan] = useState<ImportPlan | null>(null)
  const [confirmed, setConfirmed] = useState<Set<string>>(new Set())
  const [result, setResult] = useState<ImportResult | null>(null)
  const [confirming, setConfirming] = useState(false)
  const history = useQuery({ queryKey: ['marketing', 'import-history'], queryFn: () => get<ImportRun[]>('/marketing/import/history') })

  const form = (extra?: Record<string, string>) => {
    const fd = new FormData()
    fd.append('file', file!)
    if (campaign) fd.append('campaign_id', campaign)
    for (const [k, v] of Object.entries(extra ?? {})) fd.append(k, v)
    return fd
  }
  const preview = useMutation({
    mutationFn: () => upload<ImportPlan>('/marketing/import/preview', form()),
    onSuccess: (p) => { setPlan(p); setConfirmed(new Set()); setResult(null) },
  })
  const commit = useMutation({
    mutationFn: () => upload<ImportResult>('/marketing/import/commit', form({ create_accounts: [...confirmed].join(',') })),
    onSuccess: (r) => { setConfirming(false); setResult(r); setPlan(null); setFile(null); if (fileRef.current) fileRef.current.value = ''; flash.ok(`Đã nhập: ${r.created} nội dung mới, ${r.updated} cập nhật.`); invalidate() },
  })

  const s = plan?.summary ?? {}
  const writes = (s.create ?? 0) + (s.update ?? 0)
  const toggle = (h: string) => setConfirmed((c) => { const n = new Set(c); if (n.has(h)) n.delete(h); else n.add(h); return n })

  return (
    <>
      <PageHeader title="TikTok Data Center" subtitle="Nhập file hiệu quả creator / video / LIVE đã xuất từ TikTok (XLSX hoặc CSV). Xem trước rồi mới ghi; không tự tạo booking." />
      <div className="space-y-4">
        {!canWrite && <ReadOnlyNote />}
        <Notice tone="warning">Chưa có kết nối API TikTok: dữ liệu đến từ file bạn tải lên. Số liệu hiển thị trong hệ thống được gắn nhãn "từ file đã nhập".</Notice>
        <Flash items={flash.items} />

        {canWrite && (
          <Card title="1. Chọn file và chiến dịch">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="File XLSX / CSV (tối đa 40 MiB)" hint="Cột cần có: tài khoản (handle) và ID video hoặc URL; nên có ngày đăng, lượt xem, thích, bình luận, chia sẻ, đơn hàng, GMV.">
                <input ref={fileRef} type="file" accept=".xlsx,.xlsm,.csv" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setPlan(null); setResult(null) }} />
              </Field>
              <Field label="Giới hạn theo chiến dịch (tùy chọn)" hint="Chọn khi một KOC có nhiều booking đang chạy để file biết gắn vào đâu.">
                <select value={campaign} onChange={(e) => { setCampaign(e.target.value); setPlan(null) }}><option value="">Tự khớp theo ngày đăng</option>{(camps.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.code} · {c.name}</option>)}</select>
              </Field>
            </div>
            <div className="mt-3"><Button onClick={() => preview.mutate()} loading={preview.isPending} disabled={!file}><FileUp className="h-4 w-4" />Xem trước</Button></div>
            <div className="mt-3"><ErrorBox error={preview.error} /></div>
          </Card>
        )}

        {plan && (
          <Card title={`2. Xem trước: ${plan.filename}`}>
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
                <Stat label="Tạo mới" value={fmtNum(s.create ?? 0)} tone={s.create ? 'good' : undefined} /><Stat label="Cập nhật" value={fmtNum(s.update ?? 0)} /><Stat label="Không đổi" value={fmtNum(s.unchanged ?? 0)} />
                <Stat label="Handle chưa biết" value={fmtNum(s.unknown_handle ?? 0)} tone={s.unknown_handle ? 'bad' : undefined} /><Stat label="Chưa có booking" value={fmtNum((s.no_booking ?? 0) + (s.ambiguous ?? 0))} /><Stat label="Dòng lỗi" value={fmtNum(plan.errors_total)} tone={plan.errors_total ? 'bad' : undefined} />
              </div>
              <div className="space-y-1 text-sm text-ink-500">
                <div>Dòng tiêu đề: {plan.header_row > 0 ? plan.header_row : 'không tìm thấy'}{plan.sheet ? ` (sheet ${plan.sheet})` : ''}.</div>
                <div className="flex flex-wrap items-center gap-1">Cột nhận diện: {Object.entries(plan.columns).map(([k, h]) => <Badge key={k} tone="blue">{FIELD_LABELS[k] ?? k} ← {h}</Badge>)}</div>
                {plan.ignored_headers.length > 0 && <div>Cột bị bỏ qua: {plan.ignored_headers.join(', ')}</div>}
                {plan.duplicates_in_file > 0 && <div>{plan.duplicates_in_file} dòng trùng ID trong file (lấy dòng cuối).</div>}
              </div>
              {(s.locked ?? 0) > 0 && <Notice tone="info">{s.locked} nội dung đã xác minh sẽ được giữ nguyên số liệu. Bỏ xác minh ở trang Video / LIVE nếu muốn cập nhật.</Notice>}
              {(s.no_booking ?? 0) + (s.ambiguous ?? 0) > 0 && <Notice tone="warning">{(s.no_booking ?? 0)} dòng của KOC chưa có booking đang chạy và {(s.ambiguous ?? 0)} dòng khớp nhiều booking sẽ <strong>không được nhập</strong>. Hệ thống không tự tạo booking: tạo / chốt booking trước, hoặc chọn chiến dịch rồi xem trước lại.</Notice>}

              {plan.unknown_handles.length > 0 && (
                <fieldset className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                  <legend className="px-1 text-sm font-medium text-amber-900">Handle chưa có trong danh sách KOC</legend>
                  <p className="mb-2 text-sm text-amber-900">Các dòng này không được nhập. Bạn có thể xác nhận tạo KOC + tài khoản TikTok mới cho handle dưới đây (tạo đối tác loại KOC trong Dữ liệu gốc); <strong>vẫn cần tạo booking</strong> để nội dung được nhập ở lần sau.</p>
                  <ul className="space-y-1">
                    {plan.unknown_handles.map((u) => (
                      <li key={u.handle}><label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={confirmed.has(u.handle)} onChange={() => toggle(u.handle)} disabled={!canWrite} />Tạo KOC và tài khoản <strong>@{u.handle}</strong> ({u.rows} dòng)</label></li>
                    ))}
                  </ul>
                </fieldset>
              )}

              {plan.errors.length > 0 && (
                <div><h3 className="mb-1 text-sm font-semibold text-rose-700">Dòng lỗi ({plan.errors_total})</h3>
                  <ul className="max-h-40 list-disc space-y-0.5 overflow-auto pl-5 text-sm text-rose-800">{plan.errors.map((e, i) => <li key={i}>{e.row ? `Dòng ${e.row}: ` : ''}{e.message}</li>)}</ul></div>
              )}

              {plan.rows.length > 0 && (
                <Table head={[{ label: 'Dòng' }, { label: 'Tài khoản' }, { label: 'Loại' }, { label: 'ID' }, { label: 'Ngày đăng' }, { label: 'Lượt xem', right: true }, { label: 'Đơn', right: true }, { label: 'GMV', right: true }, { label: 'Kết quả' }]}>
                  {plan.rows.map((r) => {
                    const a = IMPORT_ACTION[r.action] ?? { label: r.action, tone: 'gray' as const }
                    return (<tr key={r.row}><Td>{r.row}</Td><Td>@{r.handle}</Td><Td>{r.type}</Td><Td><span className="font-mono text-xs">{r.external_id}</span></Td><Td>{fmtDate(r.post_date)}</Td><Td right>{fmtNum(r.views)}</Td><Td right>{fmtNum(r.orders)}</Td><Td right>{fmtNum(r.gmv)}</Td>
                      <Td><Badge tone={a.tone}>{a.label}</Badge>{r.campaign_code && <span className="ml-1 text-xs text-ink-500">{r.campaign_code}</span>}{r.message && <div className="max-w-[18rem] text-xs text-ink-500">{r.message}</div>}</Td></tr>)
                  })}
                </Table>
              )}
              {plan.rows_truncated > 0 && <p className="text-xs text-ink-500">Chỉ hiện 200 dòng đầu; còn {plan.rows_truncated} dòng nữa sẽ được xử lý như trên.</p>}
              <p className="text-xs text-ink-500">{plan.note}</p>
              {canWrite && <div className="flex gap-2"><Button disabled={writes === 0 && confirmed.size === 0} onClick={() => { commit.reset(); setConfirming(true) }}>3. Nhập dữ liệu</Button><Button variant="ghost" onClick={() => setPlan(null)}>Bỏ xem trước</Button></div>}
            </div>
          </Card>
        )}

        {result && (
          <Card title="Kết quả nhập">
            <div className="grid gap-3 sm:grid-cols-3"><Stat label="Nội dung tạo mới" value={fmtNum(result.created)} tone="good" /><Stat label="Cập nhật số liệu" value={fmtNum(result.updated)} /><Stat label="Bỏ qua" value={fmtNum(result.skipped)} sub="Handle chưa biết, chưa có booking, đã xác minh, không đổi, dòng lỗi" /></div>
            {result.accounts_created.length > 0 && <p className="mt-3 text-sm">Đã tạo KOC + tài khoản: {result.accounts_created.map((h) => `@${h}`).join(', ')}. Hãy tạo booking cho họ.</p>}
            {result.unknown_handles.length > 0 && <p className="mt-2 text-sm text-amber-800">Handle chưa biết (không nhập): {result.unknown_handles.map((u) => `@${u.handle}`).join(', ')}.</p>}
            <p className="mt-2 text-xs text-ink-500">{result.note}</p>
          </Card>
        )}

        <Card title="Lịch sử nhập file" padded={false}>
          {history.isLoading ? <Spinner /> : (history.data ?? []).length === 0 ? <div className="p-4"><Empty>Chưa nhập file nào.</Empty></div> : (
            <Table head={[{ label: 'Thời gian' }, { label: 'File' }, { label: 'Dòng', right: true }, { label: 'Tạo mới', right: true }, { label: 'Cập nhật', right: true }, { label: 'Bỏ qua', right: true }, { label: 'KOC mới' }]}>
              {(history.data ?? []).map((h) => <tr key={h.id}><Td>{fmtDate(h.created_at)}</Td><Td>{h.filename}</Td><Td right>{fmtNum(h.rows_total)}</Td><Td right>{fmtNum(h.created)}</Td><Td right>{fmtNum(h.updated)}</Td><Td right>{fmtNum(h.skipped)}</Td><Td>{h.accounts_created.map((x) => `@${x}`).join(', ') || '—'}</Td></tr>)}
            </Table>
          )}
        </Card>
      </div>
      {confirming && plan && (
        <ConfirmModal title="Nhập dữ liệu từ file" confirmLabel="Nhập dữ liệu" loading={commit.isPending} error={commit.error} onClose={() => setConfirming(false)} onConfirm={() => commit.mutate()}>
          <ul className="list-disc space-y-1 pl-5">
            <li>Tạo mới <strong>{s.create ?? 0}</strong> nội dung (trạng thái Đã đăng, nguồn "từ file đã nhập") và cập nhật số liệu <strong>{s.update ?? 0}</strong> nội dung theo ID.</li>
            <li>Nội dung đã xác minh được giữ nguyên; booking không bao giờ được tạo từ file.</li>
            {confirmed.size > 0 && <li>Tạo KOC và tài khoản TikTok mới cho: {[...confirmed].map((h) => `@${h}`).join(', ')}.</li>}
            <li>Hoa hồng chỉ thay đổi sau khi bạn xác minh nội dung.</li>
          </ul>
        </ConfirmModal>
      )}
    </>
  )
}
