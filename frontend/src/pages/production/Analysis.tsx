// "Phân tích bán hàng": import the TikTok Shop order export, read the code → colour × size matrix, copy speeds into the forecast.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Upload } from 'lucide-react'
import { Fragment, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { KIND_LABEL, SIZES, fmtDateTime, fmtDec, matches, type SalesReport, type SalesVariant } from '../../components/production-model'
import { ExportButtons, ReadOnlyNotice, usePermissions } from '../../components/production-parts'
import { TikTokModal } from '../../components/production-tiktok'
import { TikTokSyncModal } from '../../components/production-tiktok-sync'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { usePeriod } from '../../context/PeriodContext'
import { get, post, upload } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct } from '../../lib/format'
import { SERIES } from '../../lib/chart'
import { useKept } from '../../lib/kept'

type View = 'matrix' | 'charts' | 'detail' | 'issues'
const SIGNAL_TONE: Record<string, 'green' | 'red' | 'gray' | 'blue'> = { 'Tăng trưởng': 'green', 'Giảm sút': 'red', 'Duy trì': 'blue', 'Chưa rõ': 'gray' }

export default function ProductionAnalysis() {
  const { from, to } = usePeriod()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const perms = usePermissions()
  const [view, setView] = useKept<View>('ProductionAnalysis.view', 'matrix')
  const [code, setCode] = useKept('ProductionAnalysis.code', '')
  const [search, setSearch] = useKept('ProductionAnalysis.search', '')
  const [mode, setMode] = useKept<'2' | '7'>('ProductionAnalysis.mode', '2')
  const [bucket, setBucket] = useKept('ProductionAnalysis.bucket', 'combo')
  const [open, setOpen] = useState<Set<string>>(new Set())
  const [importing, setImporting] = useState(false)
  const [tiktok, setTiktok] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [transfer, setTransfer] = useState<SalesVariant[] | null>(null)
  const [flash, setFlash] = useState('')

  const q = useQuery({ queryKey: ['production', 'sales', from, to], queryFn: () => get<SalesReport>('/production/sales/report', { date_from: from, date_to: to }), placeholderData: keepPreviousData })
  const d = q.data
  const variants = useMemo(() => (d?.variants ?? []).filter((v) => (!code || v.sku === code) && (!search || matches(`${v.sku} ${v.color} ${v.size}`, search))), [d, code, search])
  const sold = variants.filter((v) => v.qty > 0)
  const products = useMemo(() => {
    const map = new Map<string, { sku: string; qty: number; colors: Map<string, { color: string; qty: number; cells: Record<string, SalesVariant> }> }>()
    for (const v of sold) {
      const p = map.get(v.sku) ?? { sku: v.sku, qty: 0, colors: new Map() }
      const c = p.colors.get(v.color.toLowerCase()) ?? { color: v.color, qty: 0, cells: {} }
      p.qty += v.qty; c.qty += v.qty; c.cells[v.size] = v
      p.colors.set(v.color.toLowerCase(), c); map.set(v.sku, p)
    }
    return [...map.values()].sort((a, b) => b.qty - a.qty)
  }, [sold])
  const total = products.reduce((n, p) => n + p.qty, 0)
  const daily = useMemo(() => {
    const m = new Map<string, number>()
    for (const r of d?.daily ?? []) if (!code || r.sku === code) m.set(r.date, (m.get(r.date) ?? 0) + r.qty)
    return [...m].map(([date, qty]) => ({ label: date.slice(5), qty }))
  }, [d, code])
  const codes = [...new Set((d?.variants ?? []).map((v) => v.sku))].sort()
  const maxCell = Math.max(1, ...sold.map((v) => v.qty))
  const exportQuery = { date_from: from, date_to: to, sku: code, search, bucket: view === 'issues' ? bucket : undefined }

  const sync = useMutation({
    mutationFn: (list: SalesVariant[]) => post<{ count: number; created: number; kept_manual: number }>('/production/sales/sync', { mode, keys: list.map((v) => ({ sku: v.sku, color: v.color, size: v.size })) }),
    onSuccess: (r) => { setTransfer(null); setFlash(`Đã chuyển số bán của ${r.count} SKU sang dự báo (${r.created} SKU mới${r.kept_manual ? `; giữ ${r.kept_manual} cờ "ngày bất thường" do bạn đặt` : ''}).`); void qc.invalidateQueries({ queryKey: ['production'] }) },
  })

  return (
    <>
      <PageHeader title="Phân tích bán hàng" subtitle="Sản phẩm lẻ từ file xuất đơn hàng TikTok Shop · combo và dòng chưa rõ được tách riêng để đối soát."
        actions={perms.plan ? <>
          {d?.tiktok_ready && <Button variant="secondary" onClick={() => setTiktok(true)}>Xem TikTok Shop</Button>}
          {d?.tiktok_ready && <Button variant="secondary" onClick={() => setSyncing(true)}>Đồng bộ đơn TikTok</Button>}
          <Button onClick={() => setImporting(true)}><Upload className="h-4 w-4" />Nhập đơn hàng Excel / CSV</Button>
        </> : undefined} />
      <div className="space-y-6">
        <ReadOnlyNotice need="plan" />
        {flash && <Notice tone="success">{flash} <button type="button" className="font-semibold underline" onClick={() => navigate('/production/forecast')}>Mở Đề xuất gối hàng</button></Notice>}
        <Notice tone="info">{d?.source_note ?? 'Số bán lấy từ file đã nhập hoặc đơn đồng bộ từ TikTok.'}</Notice>
        {d?.last_full_day && <p className="text-sm text-ink-500">Tốc độ chuẩn tính đến ngày đủ dữ liệu gần nhất <b>{fmtDate(d.last_full_day)}</b>{d.last_date !== d.last_full_day && ` (ngày ${fmtDate(d.last_date)} chưa trọn nên bị bỏ)`}. Bộ lọc kỳ ({fmtDate(from)} – {fmtDate(to)}) chỉ đổi số lượng kỳ xem. {d.coverage_warning}</p>}
        <Card>
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Mã sản phẩm" className="min-w-[10rem]"><select value={code} onChange={(e) => setCode(e.target.value)}><option value="">Tất cả mã</option>{codes.map((c) => <option key={c}>{c}</option>)}</select></Field>
            <Field label="Tìm mã / màu / size" className="min-w-[12rem] flex-1"><input type="search" value={search} onChange={(e) => setSearch(e.target.value)} /></Field>
            <Field label="Tốc độ chuyển sang dự báo"><select value={mode} onChange={(e) => setMode(e.target.value as '2' | '7')}><option value="2">TB 2 ngày</option><option value="7">TB 7 ngày (dùng làm TB chuẩn)</option></select></Field>
            {perms.plan && <Button variant="secondary" disabled={!variants.length} onClick={() => { sync.reset(); setTransfer(variants) }}>Chuyển {variants.length} SKU đang lọc sang dự báo<ArrowRight className="h-4 w-4" /></Button>}
            {view !== 'charts' && <ExportButtons kind={view === 'issues' ? 'reconciliation' : 'sales'} query={exportQuery} />}
          </div>
        </Card>
        <div role="tablist" className="flex flex-wrap gap-1">
          {([['matrix', 'Theo mã · màu · size'], ['charts', 'Biểu đồ'], ['detail', 'Chi tiết SKU'], ['issues', 'Combo & loại trừ']] as [View, string][]).map(([k, label]) =>
            <Button key={k} role="tab" aria-selected={view === k} size="sm" variant={view === k ? 'primary' : 'secondary'} onClick={() => setView(k)}>{label}</Button>)}
        </div>
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {d && view === 'matrix' && (products.length === 0 ? <Empty>Chưa có số bán sản phẩm lẻ trong kỳ. Nhập file hoặc đổi kỳ ở thanh trên cùng.</Empty> : (
          <div className="space-y-2">
            <div className="flex gap-2"><Button size="sm" variant="ghost" onClick={() => setOpen(new Set(products.map((p) => p.sku)))}>Mở tất cả</Button><Button size="sm" variant="ghost" onClick={() => setOpen(new Set())}>Thu gọn</Button></div>
            {products.map((p) => (
              <Card key={p.sku} padded={false} title={<button type="button" aria-expanded={open.has(p.sku)} onClick={() => setOpen((s) => { const n = new Set(s); if (n.has(p.sku)) n.delete(p.sku); else n.add(p.sku); return n })}>{open.has(p.sku) ? '▾' : '▸'} {p.sku} · {fmtNum(p.qty)} sp · {fmtPct(total ? p.qty / total : 0)}</button>}>
                {open.has(p.sku) && (
                  <Table head={[{ label: 'Màu' }, ...SIZES.map((s) => ({ label: s, right: true })), { label: 'Tổng màu', right: true }, { label: 'Tỷ trọng trong mã', right: true }]}>
                    {[...p.colors.values()].sort((a, b) => b.qty - a.qty).map((c) => (
                      <tr key={c.color}><Td>{c.color}</Td>
                        {SIZES.map((s) => { const v = c.cells[s]; return <td key={s} className="num px-3 py-2 text-right" style={v ? { background: `rgba(235,105,11,${0.06 + 0.3 * (v.qty / maxCell)})` } : undefined}>{v ? <button type="button" className="underline decoration-dotted" aria-label={`Chi tiết ${p.sku} ${c.color} ${s}`} onClick={() => { setCode(p.sku); setSearch(`${c.color} ${s}`); setView('detail') }}>{fmtNum(v.qty)}</button> : '—'}</td> })}
                        <Td right className="font-semibold">{fmtNum(c.qty)}</Td><Td right>{fmtPct(p.qty ? c.qty / p.qty : 0)}</Td></tr>
                    ))}
                    <tr className="font-semibold"><Td>TỔNG MÃ</Td>{SIZES.map((s) => <Td key={s} right>{fmtNum([...p.colors.values()].reduce((n, c) => n + (c.cells[s]?.qty ?? 0), 0))}</Td>)}<Td right>{fmtNum(p.qty)}</Td><Td right>100%</Td></tr>
                  </Table>
                )}
              </Card>
            ))}
          </div>
        ))}
        {d && view === 'charts' && (
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Top mã sản phẩm">{products.length === 0 ? <Empty>Chưa có số liệu.</Empty> : (
              <div className="h-72"><ResponsiveContainer><BarChart data={products.slice(0, 10).map((p) => ({ name: p.sku, qty: p.qty }))} layout="vertical" margin={{ left: 20 }}><CartesianGrid strokeDasharray="3 3" /><XAxis type="number" /><YAxis type="category" dataKey="name" width={70} /><Tooltip /><Bar dataKey="qty" name="Sản phẩm" fill={SERIES[0]} onClick={(x: { name?: string }) => { setCode(x.name ?? ''); setView('matrix') }} /></BarChart></ResponsiveContainer></div>)}</Card>
            <Card title="Sản lượng theo ngày">{daily.length === 0 ? <Empty>Chưa có số liệu.</Empty> : (
              <div className="h-72"><ResponsiveContainer><BarChart data={daily}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="label" /><YAxis /><Tooltip /><Bar dataKey="qty" name="Sản phẩm" fill={SERIES[1]} /></BarChart></ResponsiveContainer></div>)}</Card>
          </div>
        )}
        {d && view === 'detail' && (
          <Card padded={false}>
            {variants.length === 0 ? <div className="p-4"><Empty>Không có SKU phù hợp.</Empty></div> : (
              <Table head={[{ label: 'Mã · màu' }, { label: 'Size' }, { label: 'Kỳ xem', right: true }, { label: 'Ngày 1', right: true }, { label: 'Ngày 2', right: true }, { label: 'TB 2 ngày', right: true }, { label: 'TB 7 ngày', right: true }, { label: 'Tín hiệu bán' }, { label: '', right: true }]}>
                {variants.slice(0, 500).map((v) => <tr key={`${v.sku}-${v.color}-${v.size}`}><Td><b>{v.sku}</b> · {v.color}</Td><Td>{v.size}</Td><Td right>{fmtNum(v.qty)}</Td><Td right>{v.day1}</Td><Td right>{v.day2}</Td><Td right>{fmtDec(v.r2, 2)}</Td><Td right>{fmtDec(v.r7, 2)}</Td>
                  <Td><Badge tone={SIGNAL_TONE[v.signal] ?? 'gray'}>{v.signal}</Badge> {v.viral && <Badge tone="brand">Tăng vọt</Badge>}</Td>
                  <Td right>{perms.plan && <Button size="sm" variant="ghost" onClick={() => { sync.reset(); setTransfer([v]) }}>Chuyển sang dự báo</Button>}</Td></tr>)}
              </Table>
            )}
          </Card>
        )}
        {d && view === 'issues' && (
          <Card title="Combo và dòng cần đối soát" actions={<select aria-label="Nhóm đối soát" value={bucket} onChange={(e) => setBucket(e.target.value)}>{(['combo', 'unknown', 'excluded'] as const).map((k) => <option key={k} value={k}>{KIND_LABEL[k]} ({fmtNum(d.issue_totals[k])})</option>)}</select>} padded={false}>
            {(() => { const rows = d.issues.filter((r) => r.kind === bucket && (!code || r.sku === code)); return rows.length === 0 ? <div className="p-4"><Empty>Không có dòng nào trong nhóm này.</Empty></div> : (
              <Table paginate unit="dòng" pageParam="p128" head={[{ label: 'Ngày' }, { label: 'Mã' }, { label: 'Phân loại gốc' }, { label: 'Size' }, { label: 'Số lượng', right: true }, { label: 'Lý do' }]}>
                {rows.map((r, i) => <tr key={i}><Td>{fmtDate(r.date)}</Td><Td>{r.sku}</Td><Td>{r.variation}</Td><Td>{r.size}</Td><Td right>{r.qty}</Td><Td className="text-xs">{r.reason}</Td></tr>)}
              </Table>) })()}
            <p className="px-4 py-2 text-xs text-ink-500">Các nhóm này không được cộng vào số sản phẩm lẻ. Combo đếm theo lượt combo, chưa phân bổ màu/size. Bảng hiện tối đa 500 dòng mới nhất; file xuất có đầy đủ.</p>
          </Card>
        )}
        {d && d.imports.length > 0 && (
          <Card title="File đã nhập" padded={false}>
            <Table paginate unit="file" pageParam="p136" head={[{ label: 'File' }, { label: 'Kỳ' }, { label: 'Thời điểm xuất' }, { label: 'Chế độ' }, { label: 'Dòng ghi / bỏ trùng', right: true }, { label: 'Người nhập' }]}>
              {d.imports.map((i) => <Fragment key={i.id}><tr><Td className="max-w-60 truncate">{i.filename}</Td><Td>{fmtDate(i.period_start)} – {fmtDate(i.period_end)}</Td><Td>{fmtDateTime(i.exported_at)}</Td><Td>{i.mode === 'replace' ? 'Thay thế kỳ' : i.mode === 'tiktok' ? 'Đồng bộ TikTok' : 'Bổ sung'}</Td><Td right>{i.rows} / {i.skipped}</Td><Td>{i.by}</Td></tr></Fragment>)}
            </Table>
          </Card>
        )}
      </div>

      {tiktok && <TikTokModal onClose={() => setTiktok(false)} />}
      {syncing && <TikTokSyncModal mode={mode} onClose={() => setSyncing(false)} onForecast={() => navigate('/production/forecast')} />}
      {importing && <ImportModal onClose={() => setImporting(false)} onDone={(m) => { setImporting(false); setFlash(m) }} />}
      <Modal open={!!transfer} title="Chuyển số bán sang dự báo" onClose={() => setTransfer(null)}
        footer={<><Button variant="secondary" onClick={() => setTransfer(null)}>Đóng</Button><Button loading={sync.isPending} onClick={() => transfer && sync.mutate(transfer)}>Chuyển {transfer?.length ?? 0} SKU</Button></>}>
        <p className="text-sm">Chuyển số bán ({mode === '2' ? 'TB 2 ngày' : 'TB 7 ngày làm TB chuẩn'}) của <b>{transfer?.length}</b> SKU. Giữ nguyên tồn, đang về, vòng đời và SL test. SKU mới có trạng thái "Mở bán" và chưa nhập tồn. Không tự tạo lệnh.</p>
        <ErrorBox error={sync.error} />
      </Modal>
    </>
  )
}

interface Inspect { data_rows: number; period_start: string; period_end: string; exported_at: string | null; stable_keys: boolean; sheet: string }
interface Preview {
  id: string; count: number; errors: string[]; warnings: string[]; duplicates: number; summary: Record<string, number>
  variants: { sku: string; color: string; size: string; qty: number }[]
}

function ImportModal({ onClose, onDone }: { onClose: () => void; onDone: (m: string) => void }) {
  const qc = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [exported, setExported] = useState('')
  const [mode, setMode] = useState('replace')
  const inspect = useMutation({
    mutationFn: (f: File) => { const form = new FormData(); form.append('file', f); return upload<Inspect>('/production/sales/inspect', form) },
    onSuccess: (r) => { setStart(r.period_start); setEnd(r.period_end); setExported(r.exported_at ? r.exported_at.slice(0, 16) : '') },
  })
  const preview = useMutation({
    mutationFn: () => {
      const form = new FormData()
      Object.entries({ period_start: start, period_end: end, exported_at: `${exported}:00+07:00`, mode }).forEach(([k, v]) => form.append(k, v))
      form.append('file', file!)
      return upload<Preview>('/production/sales/preview', form)
    },
  })
  const confirm = useMutation({
    mutationFn: (id: string) => post<{ added: number; skipped: number }>(`/production/sales/${id}/confirm`),
    onSuccess: (r) => { void qc.invalidateQueries({ queryKey: ['production'] }); onDone(`Đã ghi ${fmtNum(r.added)} dòng bán hàng${r.skipped ? `, bỏ qua ${r.skipped} dòng đã có` : ''}.`) },
  })
  const p = preview.data
  const info = inspect.data
  const change = <T,>(set: (v: T) => void) => (v: T) => { set(v); preview.reset() }
  return (
    <Modal open wide title="Nhập file đơn hàng TikTok Shop" onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button disabled={!p || !!p.errors.length} loading={confirm.isPending} onClick={() => p && confirm.mutate(p.id)}>Xác nhận ghi báo cáo</Button></>}>
      <div className="space-y-3 text-sm">
        <Notice tone="info">Dùng <b>file xuất đơn hàng theo SKU</b> (không phải file quyết toán), CSV hoặc XLSX tối đa 100 MB / 400.000 dòng. Thông tin người mua, địa chỉ, điện thoại không được lưu.</Notice>
        <Field label="File"><input type="file" accept=".csv,.xlsx" onChange={(e) => { const f = e.target.files?.[0] ?? null; setFile(f); preview.reset(); inspect.reset(); if (f) inspect.mutate(f) }} /></Field>
        {inspect.isPending && <Spinner label="Đang nhận diện file…" />}
        <ErrorBox error={inspect.error} />
        {info && <p className="text-ink-500">Sheet {info.sheet}: {fmtNum(info.data_rows)} dòng đơn, từ {fmtDate(info.period_start)} đến {fmtDate(info.period_end)}.{!info.stable_keys && ' File không có khóa dòng ổn định: chỉ dùng được "Thay thế kỳ".'}</p>}
        {info && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Kỳ từ ngày"><input type="date" value={start} onChange={(e) => change(setStart)(e.target.value)} /></Field>
            <Field label="Đến ngày"><input type="date" value={end} onChange={(e) => change(setEnd)(e.target.value)} /></Field>
            <Field label="Thời điểm xuất file (giờ VN)" hint={info.exported_at ? 'Nhận diện từ tên file — hãy kiểm tra lại.' : 'Không nhận diện được từ tên file: nhập đúng thời điểm xuất.'}><input type="datetime-local" value={exported} onChange={(e) => change(setExported)(e.target.value)} /></Field>
            <Field label="Cách ghi"><select value={mode} onChange={(e) => change(setMode)(e.target.value)}><option value="replace">Thay thế kỳ (dòng ngoài kỳ giữ nguyên)</option><option value="append">Nhập bổ sung (chống trùng theo đơn + dòng)</option></select></Field>
          </div>
        )}
        {info && <Button variant="secondary" disabled={!file || !start || !end || !exported} loading={preview.isPending} onClick={() => preview.mutate()}>Phân tích và xem trước</Button>}
        <ErrorBox error={preview.error} /><ErrorBox error={confirm.error} />
        {p && (
          <>
            <div className="flex flex-wrap gap-2">{Object.entries(p.summary).map(([k, v]) => <Badge key={k} tone={k === 'single' ? 'green' : 'amber'}>{KIND_LABEL[k]}: {fmtNum(v)}</Badge>)}<Badge>{fmtNum(p.count)} dòng trong kỳ</Badge></div>
            {p.warnings.map((w) => <Notice key={w} tone="warning">{w}</Notice>)}
            {p.errors.length > 0 && <Notice tone="danger"><ul className="max-h-40 list-disc overflow-y-auto pl-4">{p.errors.slice(0, 50).map((e) => <li key={e}>{e}</li>)}</ul></Notice>}
            <details><summary>Xem tổng hợp {p.variants.length} SKU sản phẩm lẻ</summary>
              <Table head={[{ label: 'Mã' }, { label: 'Màu' }, { label: 'Size' }, { label: 'Số lượng', right: true }]}>{p.variants.slice(0, 500).map((v) => <tr key={`${v.sku}-${v.color}-${v.size}`}><Td>{v.sku}</Td><Td>{v.color}</Td><Td>{v.size}</Td><Td right>{fmtNum(v.qty)}</Td></tr>)}</Table>
            </details>
          </>
        )}
      </div>
    </Modal>
  )
}
