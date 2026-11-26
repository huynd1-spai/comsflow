// "Dự kiến sản xuất": one row per code · colour · size. Lifecycle is chosen by people; only "Tăng trưởng" is computed.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ClipboardCheck, ClipboardPlus, Pencil, Plus, SlidersHorizontal, Trash2, Upload } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { InboundModal, PlannerImportModal, StockImportModal } from '../../components/production-supply'
import { SIZES, STAGES, fmtDec, matches, type ForecastItem, type ForecastTable, type Policy, type QuickLine, type Variant } from '../../components/production-model'
import { ExportButtons, FlagBadge, ProductThumb, ReadOnlyNotice, usePermissions } from '../../components/production-parts'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { ApiError, api, del, get, post, put } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

const PAGE = 100
type Dialog = 'policy' | 'add' | 'inbound' | 'stock' | 'planner' | null

export default function ProductionForecast() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const perms = usePermissions()
  const [query, setQuery] = useState('')
  const [stage, setStage] = useState('')
  const [onlyNeed, setOnlyNeed] = useState(false)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [dialog, setDialog] = useState<Dialog>(null)
  const [editing, setEditing] = useState<ForecastItem | null>(null)
  const [removing, setRemoving] = useState<ForecastItem | null>(null)
  const [bulkCode, setBulkCode] = useState('')
  const [bulkStage, setBulkStage] = useState<string>(STAGES[1])
  const [confirmBulk, setConfirmBulk] = useState(false)
  const [flash, setFlash] = useState('')
  const [shown, setShown] = useState(PAGE)

  const q = useQuery({ queryKey: ['production', 'forecast'], queryFn: () => get<ForecastTable>('/production/forecast') })
  const items = useMemo(() => q.data?.items ?? [], [q.data])
  const rows = useMemo(() => items.filter((s) => (!query || matches(`${s.product_code} ${s.name} ${s.color} ${s.size}`, query)) && (!stage || s.health === stage) && (!onlyNeed || s.forecast.need > 0)), [items, query, stage, onlyNeed])
  const chosen = selected.size ? rows.filter((s) => selected.has(s.id)) : rows
  const ordering = chosen.filter((s) => s.forecast.need > 0)
  const selectedNeed = items.filter((s) => selected.has(s.id)).reduce((n, s) => n + s.forecast.need, 0)
  const codes = [...new Set(items.map((s) => s.product_code))]

  const patch = useMutation({
    mutationFn: ({ item, change }: { item: ForecastItem; change: Partial<Variant> }) => put<Variant>(`/production/variants/${item.id}`, { version: item.version, ...change }),
    onSettled: () => qc.invalidateQueries({ queryKey: ['production'] }),
  })
  const save = (item: ForecastItem, change: Partial<Variant>) => patch.mutate({ item, change })
  const bulk = useMutation({
    mutationFn: () => post<{ changed: number }>('/production/variants/bulk-stage', { product_code: bulkCode, health: bulkStage }),
    onSuccess: (r) => { setConfirmBulk(false); setFlash(`Đã đổi vòng đời ${r.changed} SKU của ${bulkCode}.`); void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  const remove = useMutation({
    mutationFn: (s: ForecastItem) => del(`/production/variants/${s.id}`, { version: s.version }),
    onSuccess: () => { setRemoving(null); void qc.invalidateQueries({ queryKey: ['production'] }) },
  })

  function quickOrder(list: ForecastItem[]) {
    const quick: QuickLine[] = list.filter((s) => s.forecast.need > 0).map((s) => ({ variant_id: s.id, sku: s.product_code, color: s.color, size: s.size, qty: s.forecast.need, priority: s.priority, goods_type: s.goods_type }))
    navigate('/production/orders', { state: { quick } })
  }
  const toggle = (id: number) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  const done = (message: string) => { setDialog(null); setFlash(message) }
  const policy = q.data?.policy

  return (
    <>
      <PageHeader title="Dự kiến sản xuất" subtitle="Từng mã · từng màu · từng size. Gối hàng dựa trên vòng đời do bạn quyết định."
        actions={<>
          <Button variant="secondary" onClick={() => setDialog('policy')}><SlidersHorizontal className="h-4 w-4" />Chính sách tồn</Button>
          {perms.plan && <Button variant="secondary" onClick={() => setDialog('planner')}><Upload className="h-4 w-4" />Nhập file kế hoạch</Button>}
          {perms.plan && <Button onClick={() => setDialog('add')}><Plus className="h-4 w-4" />Thêm SKU / nhiều size</Button>}
        </>} />
      <div className="space-y-4">
        <ReadOnlyNotice need="plan" />
        {flash && <Notice tone="success">{flash}</Notice>}
        {policy && (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Badge tone="brand">CHUẨN {policy.target_days} NGÀY</Badge>
            <span>{policy.include_lead ? `Cộng ${policy.lead_days} ngày chờ xưởng` : 'Không cộng thời gian chờ'} · An toàn {policy.safe_days} ngày · Bội số {policy.round_to}</span>
            <b>Chỉ tự tính khi TĂNG TRƯỞNG</b>
          </div>
        )}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        <ErrorBox error={patch.error} />
        {q.isLoading && <Spinner />}
        {q.data && (
          <Card padded={false}>
            <div className="flex flex-wrap items-end gap-3 p-4 pb-2">
              <Field label="Tìm mã, màu, size (không cần dấu)" className="min-w-[14rem] flex-1"><input type="search" value={query} onChange={(e) => { setQuery(e.target.value); setShown(PAGE) }} /></Field>
              <Field label="Vòng đời"><select value={stage} onChange={(e) => setStage(e.target.value)}><option value="">Tất cả</option>{STAGES.map((s) => <option key={s}>{s}</option>)}</select></Field>
              <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={onlyNeed} onChange={(e) => setOnlyNeed(e.target.checked)} />Chỉ SKU cần đặt</label>
              <ExportButtons kind="skus" />
            </div>
            {perms.plan && (
              <div className="space-y-2 border-y border-ink-100 bg-ink-50 px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Button size="sm" variant="secondary" disabled={!chosen.length || chosen.length > 2000} onClick={() => setDialog('stock')}><Upload className="h-4 w-4" />Cập nhật tồn từ file</Button>
                  <Button size="sm" variant="secondary" disabled={!chosen.length || chosen.length > 2000} onClick={() => setDialog('inbound')}><ClipboardCheck className="h-4 w-4" />Đối soát hàng đang về</Button>
                  {perms.order && <Button size="sm" disabled={!ordering.length} onClick={() => quickOrder(ordering)}><ClipboardPlus className="h-4 w-4" />Lên lệnh nhanh ({ordering.length})</Button>}
                  <span className="text-xs text-ink-500">Áp dụng cho {chosen.length} SKU {selected.size ? 'đã chọn' : 'đang xem'}. Cập nhật tồn và đối soát đang về trước khi lên lệnh. Lệnh chỉ được tạo khi bạn bấm lưu.</span>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <b>Đổi vòng đời theo mã</b>
                  <select className="!w-36" aria-label="Mã đổi hàng loạt" value={bulkCode} onChange={(e) => setBulkCode(e.target.value)}><option value="">Chọn mã</option>{codes.map((c) => <option key={c}>{c}</option>)}</select>
                  <select className="!w-36" aria-label="Vòng đời hàng loạt" value={bulkStage} onChange={(e) => setBulkStage(e.target.value)}>{STAGES.map((s) => <option key={s}>{s}</option>)}</select>
                  <Button size="sm" variant="secondary" disabled={!bulkCode} onClick={() => { bulk.reset(); setConfirmBulk(true) }}>Áp dụng</Button>
                  <span className="text-xs text-ink-500">Hệ thống không tự đổi vòng đời theo tín hiệu bán.</span>
                </div>
              </div>
            )}
            {rows.length === 0 ? <div className="p-4"><Empty>Chưa có SKU phù hợp. Thêm SKU, nhập file kế hoạch hoặc chuyển số bán từ trang Phân tích bán hàng.</Empty></div> : (
              <Table head={[{ label: ' ' }, { label: 'Ảnh' }, { label: 'Mã · màu' }, { label: 'Size' }, { label: 'Bán ngày 1', right: true }, { label: 'Bán ngày 2', right: true }, { label: 'Ngày bất thường' }, { label: 'TB/ngày', right: true }, { label: 'Tồn thực tế', right: true }, { label: 'Đang về', right: true }, { label: 'Tồn mục tiêu', right: true }, { label: 'Cần đặt', right: true }, { label: 'Ngày đủ hàng', right: true }, { label: 'Vòng đời' }, { label: 'SL test', right: true }, { label: 'Cảnh báo' }, { label: '', right: true }]}>
                {rows.slice(0, shown).map((s) => (
                  <tr key={`${s.id}-${s.version}`}>
                    <Td><input type="checkbox" aria-label={`Chọn ${s.product_code} ${s.color} ${s.size}`} checked={selected.has(s.id)} onChange={() => toggle(s.id)} /></Td>
                    <Td><ProductThumb url={s.photo_url} source={s.photo_source} label={`${s.product_code} ${s.color}`} /></Td>
                    <Td><b>{s.product_code}</b><div className="min-w-32 text-xs">{s.color}</div><div className="text-[11px] text-ink-500">{s.goods_type ?? 'Chưa đặt loại'}</div></Td>
                    <Td><Badge>{s.size}</Badge></Td>
                    <Td right><NumberCell label={`Bán ngày 1 ${s.id}`} value={s.day1} disabled={!perms.plan} onSave={(v) => save(s, { day1: v ?? 0 })} /></Td>
                    <Td right><NumberCell label={`Bán ngày 2 ${s.id}`} value={s.day2} disabled={!perms.plan} onSave={(v) => save(s, { day2: v ?? 0 })} /></Td>
                    <Td><label className="flex items-center gap-1 whitespace-nowrap text-xs"><input type="checkbox" disabled={!perms.plan} checked={s.abnormal} onChange={(e) => save(s, { abnormal: e.target.checked })} />Dùng TB tay</label>
                      {s.abnormal && <NumberCell label={`TB chuẩn nhập tay ${s.id}`} value={s.manual_rate} disabled={!perms.plan} onSave={(v) => save(s, { manual_rate: v ?? 0 })} />}</Td>
                    <Td right>{fmtDec(s.forecast.sale, 2)}</Td>
                    <Td right><NumberCell label={`Tồn ${s.id}`} value={s.stock} nullable integer disabled={!perms.plan} onSave={(v) => save(s, { stock: v })} />
                      <div className="max-w-36 truncate text-[11px] text-ink-500" title={s.inventory_source}>{s.stock == null ? 'CHƯA NHẬP TỒN' : `${fmtDate(s.inventory_date)} · ${s.inventory_source}`}</div></Td>
                    <Td right><NumberCell label={`Đang về ${s.id}`} value={s.inbound} integer disabled={!perms.plan} onSave={(v) => save(s, { inbound: v ?? 0 })} /></Td>
                    <Td right>{s.forecast.target || '—'}</Td>
                    <Td right><b className="text-base">{fmtNum(s.forecast.need)}</b><div className="min-w-32 text-[11px] text-ink-500">{s.forecast.basis}</div></Td>
                    <Td right>{s.forecast.cover == null ? '—' : fmtDec(s.forecast.cover)}</Td>
                    <Td><select className="!w-32" aria-label={`Vòng đời ${s.id}`} disabled={!perms.plan} value={s.health} onChange={(e) => save(s, { health: e.target.value })}>{STAGES.map((v) => <option key={v}>{v}</option>)}</select></Td>
                    <Td right>{s.health === 'Mở bán' ? <NumberCell label={`SL test ${s.id}`} value={s.pilot_qty} integer disabled={!perms.plan} onSave={(v) => save(s, { pilot_qty: v ?? 0 })} /> : '—'}</Td>
                    <Td><FlagBadge forecast={s.forecast} /></Td>
                    <Td right><span className="inline-flex gap-1">
                      {perms.order && <Button size="sm" variant="ghost" disabled={s.forecast.need <= 0} aria-label={`Lên lệnh nhanh ${s.product_code} ${s.color} ${s.size}`} onClick={() => quickOrder([s])}><ClipboardPlus className="h-4 w-4" /></Button>}
                      {perms.plan && <Button size="sm" variant="ghost" aria-label={`Sửa SKU ${s.product_code} ${s.color} ${s.size}`} onClick={() => setEditing(s)}><Pencil className="h-4 w-4" /></Button>}
                      {perms.plan && <Button size="sm" variant="ghost" aria-label={`Xóa SKU ${s.product_code} ${s.color} ${s.size}`} onClick={() => { remove.reset(); setRemoving(s) }}><Trash2 className="h-4 w-4 text-rose-600" /></Button>}
                    </span></Td>
                  </tr>
                ))}
              </Table>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-ink-100 px-4 py-3 text-sm">
              <span>{rows.length} / {items.length} SKU · Đã chọn {selected.size} · Đề xuất của SKU đã chọn: <b>{fmtNum(selectedNeed)}</b></span>
              <span className="flex gap-2">
                {rows.length > shown && <Button size="sm" variant="secondary" onClick={() => setShown(shown + PAGE)}>Xem thêm</Button>}
                <Button size="sm" variant="ghost" onClick={() => setSelected(new Set(rows.map((r) => r.id)))}>Chọn tất cả đang xem</Button>
                {selected.size > 0 && <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>Bỏ chọn</Button>}
              </span>
            </div>
          </Card>
        )}
        <Notice tone="info">Nhận hàng từ xưởng không tự tăng tồn và không tự giảm "đang về": hãy đối soát hàng đang về sau mỗi lần nhận, và cập nhật tồn từ file kiểm kho. {q.data?.source_note}</Notice>
      </div>

      {dialog === 'policy' && q.data && <PolicyModal table={q.data} canWrite={perms.plan} onClose={() => setDialog(null)} onSaved={() => done('Đã lưu chính sách tồn.')} />}
      {dialog === 'add' && <AddSkuModal onClose={() => setDialog(null)} onSaved={done} />}
      {dialog === 'inbound' && <InboundModal ids={chosen.map((s) => s.id)} onClose={() => setDialog(null)} onDone={done} />}
      {dialog === 'stock' && <StockImportModal ids={chosen.map((s) => s.id)} onClose={() => setDialog(null)} onDone={done} />}
      {dialog === 'planner' && <PlannerImportModal onClose={() => setDialog(null)} onDone={done} />}
      {editing && <EditSkuModal item={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); setFlash('Đã lưu SKU.') }} />}
      <Modal open={!!removing} title="Xóa SKU" onClose={() => setRemoving(null)} footer={<><Button variant="secondary" onClick={() => setRemoving(null)}>Không xóa</Button><Button variant="danger" loading={remove.isPending} onClick={() => removing && remove.mutate(removing)}>Xóa SKU</Button></>}>
        <p className="text-sm">Xóa <b>{removing?.product_code} · {removing?.color} · {removing?.size}</b>? Chỉ SKU chưa dùng trong lệnh nào mới xóa được; mã sản phẩm ở Dữ liệu gốc được giữ lại.</p>
        <ErrorBox error={remove.error} />
      </Modal>
      <Modal open={confirmBulk} title="Đổi vòng đời theo mã" onClose={() => setConfirmBulk(false)} footer={<><Button variant="secondary" onClick={() => setConfirmBulk(false)}>Đóng</Button><Button loading={bulk.isPending} onClick={() => bulk.mutate()}>Đổi toàn bộ</Button></>}>
        <p className="text-sm">Đổi toàn bộ màu / size của <b>{bulkCode}</b> sang <b>{bulkStage}</b>? Số tồn, đang về và số bán giữ nguyên.</p>
        <ErrorBox error={bulk.error} />
      </Modal>
    </>
  )
}

/** Inline number: saves on blur / Enter, restores the saved value when the input is invalid. */
function NumberCell({ value, onSave, label, disabled, nullable, integer }: { value: number | null; onSave: (v: number | null) => void; label: string; disabled: boolean; nullable?: boolean; integer?: boolean }) {
  const [draft, setDraft] = useState(value == null ? '' : String(value))
  const [error, setError] = useState('')
  useEffect(() => { setDraft(value == null ? '' : String(value)); setError('') }, [value])
  function commit() {
    const text = draft.trim().replace(',', '.')
    const v = text === '' ? (nullable ? null : 0) : Number(text)
    if (v !== null && (!Number.isFinite(v) || v < 0 || (integer && !Number.isInteger(v)))) {
      setError(`Nhập ${integer ? 'số nguyên' : 'số'} không âm.`); setDraft(value == null ? '' : String(value)); return
    }
    setError('')
    if (v !== value) onSave(v)
  }
  return (
    <>
      <input className="num !w-20 !px-2 !py-1 text-right" inputMode="decimal" aria-label={label} disabled={disabled} value={draft} placeholder={nullable ? 'Nhập tồn' : '0'}
        onChange={(e) => setDraft(e.target.value)} onBlur={commit} onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }} />
      {error && <div role="alert" className="text-[11px] text-rose-700">{error}</div>}
    </>
  )
}

function PolicyModal({ table, canWrite, onClose, onSaved }: { table: ForecastTable; canWrite: boolean; onClose: () => void; onSaved: () => void }) {
  const qc = useQueryClient()
  const [p, setP] = useState<Policy>(table.policy)
  const save = useMutation({
    mutationFn: () => api<Policy>('PUT', '/production/policy', { body: p }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['production'] }); onSaved() },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  const fields: [keyof Policy & ('target_days' | 'lead_days' | 'safe_days' | 'round_to'), string, number, number][] = [['target_days', 'Ngày tồn mục tiêu', 1, 45], ['lead_days', 'Ngày chờ xưởng', 0, 30], ['safe_days', 'Ngày tồn an toàn', 0, 20], ['round_to', 'Bội số đặt hàng', 1, 1000]]
  return (
    <Modal open title="Chính sách tồn kho (dùng chung)" onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button>{canWrite && <><Button variant="ghost" onClick={() => setP({ ...p, ...table.defaults })}>Khôi phục mặc định</Button><Button loading={save.isPending} onClick={() => save.mutate()}>Lưu chính sách</Button></>}</>}>
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">{fields.map(([k, label, min, max]) => <Field key={k} label={`${label} (${min}–${max})`}><input type="number" min={min} max={max} disabled={!canWrite} value={p[k]} onChange={(e) => setP({ ...p, [k]: Number(e.target.value) })} /></Field>)}</div>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={!canWrite} checked={p.include_lead} onChange={(e) => setP({ ...p, include_lead: e.target.checked })} />Chủ động cộng thời gian chờ xưởng</label>
        <Notice tone="info">Mặc định: 5 ngày, chờ 3, an toàn 0, bội số 1, không cộng chờ. Công thức khi "Tăng trưởng": TB/ngày × (mục tiêu + an toàn [+ chờ]) − tồn − đang về, làm tròn lên theo bội số. "Mở bán" dùng SL test; "Giảm sút" và "Xả kho" không gối.</Notice>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}

function AddSkuModal({ onClose, onSaved }: { onClose: () => void; onSaved: (m: string) => void }) {
  const qc = useQueryClient()
  const [mode, setMode] = useState<'new' | 'append'>('new')
  const [code, setCode] = useState('')
  const [name, setName] = useState('')
  const [colors, setColors] = useState('')
  const [sizes, setSizes] = useState<string[]>(['S', 'M', 'L'])
  const [goods, setGoods] = useState('')
  const list = colors.split('\n').map((c) => c.trim()).filter(Boolean)
  const save = useMutation({
    mutationFn: () => post<{ created: number; skipped: number }>('/production/catalogue', { mode, product_code: code, name, colors: list, sizes, goods_type: mode === 'new' ? goods || null : null }),
    onSuccess: (r) => { void qc.invalidateQueries({ queryKey: ['production'] }); onSaved(`Đã tạo ${r.created} SKU${r.skipped ? `, giữ nguyên ${r.skipped} SKU đã có` : ''}.`) },
  })
  return (
    <Modal open title="Thêm mã, màu và nhiều size" onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button disabled={!code.trim() || !list.length || !sizes.length} loading={save.isPending} onClick={() => save.mutate()}>Tạo {list.length * sizes.length} SKU</Button></>}>
      <div className="space-y-3">
        <div className="flex gap-4 text-sm"><label className="flex items-center gap-2"><input type="radio" checked={mode === 'new'} onChange={() => setMode('new')} />Mã mới</label><label className="flex items-center gap-2"><input type="radio" checked={mode === 'append'} onChange={() => setMode('append')} />Thêm SKU con cho mã đã có</label></div>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Mã sản phẩm"><input value={code} onChange={(e) => setCode(e.target.value)} placeholder="MIU66" maxLength={90} /></Field>
          {mode === 'new' && <Field label="Tên sản phẩm (nếu có)"><input value={name} onChange={(e) => setName(e.target.value)} maxLength={300} /></Field>}
        </div>
        <Field label="Màu / phối màu — mỗi màu một dòng"><textarea rows={3} value={colors} onChange={(e) => setColors(e.target.value)} /></Field>
        <div className="flex gap-4 text-sm">{SIZES.map((s) => <label key={s} className="flex items-center gap-1"><input type="checkbox" checked={sizes.includes(s)} onChange={(e) => setSizes(e.target.checked ? [...sizes, s] : sizes.filter((x) => x !== s))} />{s}</label>)}</div>
        {mode === 'new' && <Field label="Loại hàng mặc định"><select value={goods} onChange={(e) => setGoods(e.target.value)}><option value="">Chưa xác định</option><option>In</option><option>Trơn</option></select></Field>}
        <Notice tone="info">SKU mới: "Mở bán", chưa nhập tồn. Hãy nhập tồn và tự chọn vòng đời trước khi dự báo.</Notice>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}

function EditSkuModal({ item, onClose, onSaved }: { item: ForecastItem; onClose: () => void; onSaved: () => void }) {
  const qc = useQueryClient()
  const [f, setF] = useState({ product_code: item.product_code, name: item.name, color: item.color, size: item.size as string, inventory_source: item.inventory_source })
  const save = useMutation({
    mutationFn: () => put(`/production/variants/${item.id}`, { version: item.version, ...f }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['production'] }); onSaved() },
  })
  return (
    <Modal open title="Chỉnh sửa thông tin SKU" onClose={onClose} footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button loading={save.isPending} onClick={() => save.mutate()}>Lưu</Button></>}>
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Mã sản phẩm"><input value={f.product_code} onChange={(e) => setF({ ...f, product_code: e.target.value })} /></Field>
          <Field label="Tên sản phẩm"><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Màu / phối màu"><input value={f.color} onChange={(e) => setF({ ...f, color: e.target.value })} /></Field>
          <Field label="Size"><select value={f.size} onChange={(e) => setF({ ...f, size: e.target.value })}>{SIZES.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Nguồn dữ liệu tồn kho" className="sm:col-span-2"><input value={f.inventory_source} onChange={(e) => setF({ ...f, inventory_source: e.target.value })} /></Field>
        </div>
        <p className="text-sm text-ink-500">Doanh số: {item.sales_source}. SKU đã dùng trong lệnh không đổi được mã, màu, size — hãy tạo SKU mới.</p>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}
