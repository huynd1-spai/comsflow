import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Pencil, RotateCcw, Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { ReadOnlyNotice, toInt, useCanWrite, useLookups } from '../../components/production-parts'
import { WINDOW_LABEL, type ImportPreview, type SettingRow, type SettingsPayload, type Window } from '../../components/production-model'
import { Badge, Button, Card, Empty, ErrorBox, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { ApiError, del, get, put, session, upload } from '../../lib/api'
import { fmtNum, fmtVnd } from '../../lib/format'

const FIELDS: { key: 'lead_time_days' | 'safety_stock_units' | 'target_cover_days' | 'moq' | 'batch_size'; label: string; hint: string }[] = [
  { key: 'lead_time_days', label: 'Thời gian sản xuất (ngày)', hint: 'Từ lúc đặt tới lúc hàng về kho.' },
  { key: 'safety_stock_units', label: 'Tồn an toàn (cái)', hint: 'Mức tồn tối thiểu muốn giữ.' },
  { key: 'target_cover_days', label: 'Số ngày tồn mục tiêu', hint: 'Muốn đủ bán bao nhiêu ngày sau khi hàng về.' },
  { key: 'moq', label: 'MOQ - đặt tối thiểu', hint: 'Số lượng tối thiểu nhà cung cấp nhận.' },
  { key: 'batch_size', label: 'Bội số lô', hint: 'Số lượng đặt được làm tròn lên theo bội số này.' },
]

export default function ProductionConfig() {
  const qc = useQueryClient()
  const canWrite = useCanWrite()
  const lk = useLookups()
  const [edit, setEdit] = useState<SettingRow | null>(null)
  const [reset, setReset] = useState<SettingRow | null>(null)
  const [flash, setFlash] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const q = useQuery({ queryKey: ['production', 'settings'], queryFn: () => get<SettingsPayload>('/production/settings') })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['production'] }) }
  const rows = (q.data?.items ?? []).filter((r) => { const n = search.trim().toLowerCase(); return !n || r.product_code.toLowerCase().includes(n) || r.name.toLowerCase().includes(n) })

  const doReset = useMutation({
    mutationFn: (r: SettingRow) => del(`/production/settings/${r.product_code}`),
    onSuccess: (_x, r) => { setReset(null); setFlash(`Đã đưa ${r.product_code} về giá trị mặc định.`); refresh() },
  })

  return (
    <>
      <PageHeader title="Thiết lập sản phẩm & dữ liệu" subtitle="Thông số lập kế hoạch cho từng sản phẩm, tham số chung và nhập/xuất dữ liệu CSV." />
      <div className="space-y-4">
        <ReadOnlyNotice />
        {flash && <Notice tone="success">{flash}</Notice>}
        <ParamsCard canWrite={canWrite} onSaved={() => { setFlash('Đã lưu tham số chung.'); refresh() }} />

        <Card title="Thông số theo sản phẩm" padded={false}>
          <div className="p-4 pb-2"><Notice tone="info">Sản phẩm chưa thiết lập dùng mặc định: sản xuất {q.data?.defaults.lead_time_days ?? 14} ngày, tồn an toàn {q.data?.defaults.safety_stock_units ?? 0}, tồn mục tiêu {q.data?.defaults.target_cover_days ?? 30} ngày, MOQ {q.data?.defaults.moq ?? 1}, lô {q.data?.defaults.batch_size ?? 1}. Nhà cung cấp lấy từ Dữ liệu gốc (đối tác loại NCC).</Notice></div>
          <div className="px-4 pb-2"><label className="field block max-w-sm"><span>Tìm mã / tên sản phẩm</span><input type="search" value={search} onChange={(e) => setSearch(e.target.value)} /></label></div>
          <ErrorBox error={q.error} onRetry={() => q.refetch()} />
          {q.isLoading && <Spinner />}
          {q.data && (rows.length === 0 ? <div className="p-4"><Empty>Chưa có sản phẩm. Thêm sản phẩm ở Dữ liệu gốc hoặc nhập file CSV bên dưới.</Empty></div> : (
            <Table head={[{ label: 'Sản phẩm' }, { label: 'SX (ngày)', right: true }, { label: 'An toàn', right: true }, { label: 'Tồn mục tiêu (ngày)', right: true }, { label: 'MOQ', right: true }, { label: 'Lô', right: true },
              { label: 'NCC mặc định' }, { label: 'Giá vốn dự kiến', right: true }, { label: 'Cờ' }, { label: '', right: true }]}>
              {rows.map((r) => (
                <tr key={r.product_code} className={r.active ? '' : 'text-ink-300'}>
                  <Td><b>{r.product_code}</b><div className="text-xs text-ink-500">{r.name || 'Chưa có trong Dữ liệu gốc'}</div></Td>
                  <Td right>{r.lead_time_days}</Td><Td right>{fmtNum(r.safety_stock_units)}</Td><Td right>{r.target_cover_days}</Td><Td right>{fmtNum(r.moq)}</Td><Td right>{fmtNum(r.batch_size)}</Td>
                  <Td>{r.default_supplier_name ?? '—'}</Td><Td right>{r.planned_unit_cost != null ? fmtVnd(r.planned_unit_cost) : '—'}</Td>
                  <Td>{!r.configured && <Badge>Mặc định</Badge>} {r.auto_enabled && <Badge tone="brand">Tự động</Badge>} {!r.active && <Badge tone="amber">Tắt</Badge>}</Td>
                  <Td right><div className="flex justify-end gap-1">{canWrite && <Button size="sm" variant="ghost" aria-label={`Sửa ${r.product_code}`} onClick={() => setEdit(r)}><Pencil className="h-4 w-4" /></Button>}
                    {canWrite && r.configured && <Button size="sm" variant="ghost" aria-label={`Đặt lại ${r.product_code}`} onClick={() => { doReset.reset(); setReset(r) }}><RotateCcw className="h-4 w-4" /></Button>}</div></Td>
                </tr>
              ))}
            </Table>
          ))}
        </Card>

        <DataTasks canWrite={canWrite} onDone={(t) => { setFlash(t); refresh() }} />
      </div>

      {edit && q.data && <SettingModal row={edit} limits={q.data.limits} suppliers={lk.data?.suppliers ?? []} onClose={() => setEdit(null)} onSaved={(r) => { setEdit(null); setFlash(`Đã lưu thiết lập ${r.product_code}.`); refresh() }} />}
      <Modal open={!!reset} title={`Đặt lại ${reset?.product_code ?? ''} về mặc định`} onClose={() => setReset(null)}
        footer={<><Button variant="secondary" onClick={() => setReset(null)}>Không</Button><Button variant="danger" loading={doReset.isPending} onClick={() => reset && doReset.mutate(reset)}>Đặt lại mặc định</Button></>}>
        <div className="space-y-2 text-sm"><p>Xóa thiết lập riêng của sản phẩm này; dự kiến sản xuất sẽ dùng giá trị mặc định. Lệnh sản xuất và tồn kho không bị ảnh hưởng.</p><ErrorBox error={doReset.error} /></div>
      </Modal>
    </>
  )
}

function ParamsCard({ canWrite, onSaved }: { canWrite: boolean; onSaved: () => void }) {
  const lk = useLookups()
  const [tol, setTol] = useState<string | null>(null)
  const [win, setWin] = useState<Window | null>(null)
  const save = useMutation({
    mutationFn: () => put('/production/params', { receipt_tolerance_pct: Number((tol ?? String(lk.data?.params.receipt_tolerance_pct ?? 5)).replace(',', '.')), forecast_window: win ?? lk.data?.params.forecast_window ?? 'blend' }),
    onSuccess: () => { setTol(null); setWin(null); void lk.refetch(); onSaved() },
  })
  const p = lk.data?.params
  return (
    <Card title="Tham số chung">
      <div className="flex flex-wrap items-end gap-3">
        <label className="field block min-w-[14rem]"><span>Dung sai nhận hàng vượt số đặt (%)</span>
          <input inputMode="decimal" className="num text-right" disabled={!canWrite} value={tol ?? String(p?.receipt_tolerance_pct ?? 5)} onChange={(e) => setTol(e.target.value)} /></label>
        <label className="field block min-w-[14rem]"><span>Cách tính tốc độ bán mặc định</span>
          <select disabled={!canWrite} value={win ?? p?.forecast_window ?? 'blend'} onChange={(e) => setWin(e.target.value as Window)}>{(Object.keys(WINDOW_LABEL) as Window[]).map((w) => <option key={w} value={w}>{WINDOW_LABEL[w]}</option>)}</select></label>
        {canWrite && <Button loading={save.isPending} disabled={tol === null && win === null} onClick={() => save.mutate()}>Lưu tham số</Button>}
      </div>
      <p className="mt-2 text-xs text-ink-500">Dung sai: nhận tối đa "số đặt + dung sai"; nhận vượt số đặt (trong dung sai) bắt buộc ghi chú lý do, vượt dung sai bị từ chối.</p>
      <div className="mt-2"><ErrorBox error={save.error} /></div>
    </Card>
  )
}

function SettingModal({ row, limits, suppliers, onClose, onSaved }: { row: SettingRow; limits: Record<string, [number, number]>; suppliers: { id: string; code: string; name: string }[]; onClose: () => void; onSaved: (r: SettingRow) => void }) {
  const qc = useQueryClient()
  const [f, setF] = useState<Record<string, string>>({
    lead_time_days: String(row.lead_time_days), safety_stock_units: String(row.safety_stock_units), target_cover_days: String(row.target_cover_days),
    moq: String(row.moq), batch_size: String(row.batch_size), planned_unit_cost: row.planned_unit_cost == null ? '' : String(row.planned_unit_cost),
  })
  const [supplier, setSupplier] = useState(row.default_supplier_partner_id ?? '')
  const [auto, setAuto] = useState(row.auto_enabled)
  const [active, setActive] = useState(row.active)
  const [errs, setErrs] = useState<string[]>([])
  const save = useMutation({
    mutationFn: () => put<SettingRow>(`/production/settings/${row.product_code}`, {
      lead_time_days: toInt(f.lead_time_days), safety_stock_units: toInt(f.safety_stock_units), target_cover_days: toInt(f.target_cover_days), moq: toInt(f.moq), batch_size: toInt(f.batch_size),
      planned_unit_cost: f.planned_unit_cost.trim() === '' ? null : toInt(f.planned_unit_cost), default_supplier_partner_id: supplier || null, auto_enabled: auto, active,
      version: row.configured ? row.version : undefined,
    }),
    onSuccess: onSaved,
    onError: (e) => { if (e instanceof ApiError && e.status === 409) void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  function submit(e: React.FormEvent) {
    e.preventDefault()
    const out: string[] = []
    for (const k of [...FIELDS.map((x) => x.key), 'planned_unit_cost'] as string[]) {
      if (k === 'planned_unit_cost' && f[k].trim() === '') continue
      const [lo, hi] = limits[k] ?? [0, 1e9]; const n = toInt(f[k])
      if (!Number.isFinite(n) || n < lo || n > hi) out.push(`${FIELDS.find((x) => x.key === k)?.label ?? 'Giá vốn dự kiến'}: số nguyên từ ${fmtNum(lo)} đến ${fmtNum(hi)}.`)
    }
    setErrs(out)
    if (!out.length) save.mutate()
  }
  return (
    <Modal open title={`Thiết lập ${row.product_code}`} onClose={onClose} footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button type="submit" form="set-form" loading={save.isPending}>Lưu</Button></>}>
      <form id="set-form" onSubmit={submit} className="space-y-3" noValidate>
        <div className="grid gap-3 sm:grid-cols-2">
          {FIELDS.map((x) => <label key={x.key} className="field block"><span>{x.label}</span><input inputMode="numeric" className="num text-right" value={f[x.key]} onChange={(e) => setF({ ...f, [x.key]: e.target.value })} /><small className="mt-1 block text-xs text-ink-500">{x.hint}</small></label>)}
          <label className="field block"><span>Giá vốn dự kiến (₫/cái)</span><input inputMode="numeric" className="num text-right" value={f.planned_unit_cost} onChange={(e) => setF({ ...f, planned_unit_cost: e.target.value })} /><small className="mt-1 block text-xs text-ink-500">Dùng làm đơn giá khi tạo lệnh từ gợi ý; không ghi vào Tài chính.</small></label>
        </div>
        <label className="field block"><span>Nhà cung cấp mặc định</span><select value={supplier} onChange={(e) => setSupplier(e.target.value)}><option value="">— Chưa chọn —</option>{suppliers.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.code})</option>)}</select></label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />Bật nhập hàng tự động (được "Chạy theo cờ tự động" ở trang Nhập hàng tự động xử lý)</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />Đang hoạt động (tắt thì ẩn khỏi Dự kiến sản xuất)</label>
        {errs.length > 0 && <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800"><ul className="list-disc pl-5">{errs.map((e) => <li key={e}>{e}</li>)}</ul></div>}
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

function DataTasks({ canWrite, onDone }: { canWrite: boolean; onDone: (msg: string) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [dlError, setDlError] = useState('')
  const send = (commit: boolean) => { const fd = new FormData(); fd.append('file', file!); return upload<ImportPreview>(`/production/settings-import?commit=${commit}`, fd) }
  const prev = useMutation({ mutationFn: () => send(false), onSuccess: setPreview })
  const commit = useMutation({ mutationFn: () => send(true), onSuccess: (r) => { setPreview(null); setFile(null); if (input.current) input.current.value = ''; onDone(`Đã nhập thiết lập cho ${r.summary.valid} sản phẩm (${r.summary.create} mới, ${r.summary.update} cập nhật).`) } })

  async function download() {
    setDlError('')
    try {
      const res = await fetch('/api/production/settings-export', { headers: { Authorization: `Bearer ${session.token ?? ''}`, 'X-Workspace-Id': session.workspace ?? '' } })
      if (!res.ok) throw new Error(`Lỗi ${res.status}`)
      const url = URL.createObjectURL(await res.blob())
      const a = document.createElement('a'); a.href = url; a.download = 'production-settings.csv'; a.click(); URL.revokeObjectURL(url)
    } catch (e) { setDlError(e instanceof Error ? e.message : 'Không tải được file.') }
  }

  return (
    <Card title="Dữ liệu: xuất / nhập CSV">
      <div className="space-y-3 text-sm">
        <p>File CSV/XLSX có dòng tiêu đề: <code>product_code, lead_time_days, safety_stock_units, target_cover_days, moq, batch_size, supplier_code, planned_unit_cost, auto_enabled, active</code>. Ô trống giữ nguyên giá trị hiện có (hoặc mặc định nếu sản phẩm mới). <code>supplier_code</code> là mã đối tác loại NCC trong Dữ liệu gốc.</p>
        <div className="flex flex-wrap items-end gap-3">
          <Button variant="secondary" onClick={download}><Download className="h-4 w-4" />Xuất CSV thiết lập hiện tại</Button>
          {canWrite && <>
            <label className="field block"><span>Chọn file để nhập</span><input ref={input} type="file" accept=".csv,.xlsx,.xlsm,.txt" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setPreview(null) }} /></label>
            <Button disabled={!file} loading={prev.isPending} onClick={() => prev.mutate()}><Upload className="h-4 w-4" />Xem trước</Button></>}
        </div>
        {dlError && <div role="alert" className="text-rose-700">{dlError}</div>}
        <ErrorBox error={prev.error} /><ErrorBox error={commit.error} />
        {preview && (
          <div className="space-y-2">
            <Notice tone={preview.summary.invalid ? 'warning' : 'success'}>{preview.summary.rows} dòng: {preview.summary.valid} hợp lệ ({preview.summary.create} mới, {preview.summary.update} cập nhật), {preview.summary.invalid} lỗi. {preview.summary.invalid ? 'Sửa file rồi chọn lại; chưa lưu gì.' : 'Chưa lưu gì cho tới khi bạn bấm Lưu.'}</Notice>
            {preview.errors.length > 0 && <ul className="max-h-40 list-disc overflow-y-auto pl-5 text-rose-700">{preview.errors.map((e) => <li key={e}>{e}</li>)}</ul>}
            <Table head={[{ label: 'Dòng' }, { label: 'Mã' }, { label: 'Hành động' }, { label: 'Kết quả' }]}>
              {preview.rows.slice(0, 50).map((r) => <tr key={r.row}><Td>{r.row}</Td><Td>{r.product_code || '—'}</Td><Td>{r.action === 'create' ? 'Tạo mới' : 'Cập nhật'}</Td><Td>{r.errors.length ? <span className="text-rose-700">{r.errors.join('; ')}</span> : <Badge tone="green">Hợp lệ</Badge>}</Td></tr>)}
            </Table>
            <Button disabled={preview.summary.invalid > 0 || preview.summary.valid === 0} loading={commit.isPending} onClick={() => commit.mutate()}>Lưu {preview.summary.valid} dòng</Button>
          </div>
        )}
      </div>
    </Card>
  )
}
