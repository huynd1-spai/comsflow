import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw, SlidersHorizontal } from 'lucide-react'
import { useMemo, useState } from 'react'
import { ReadOnlyNotice, today, toInt, useCanWrite, useLookups } from '../../components/production-parts'
import { REASON_LABEL, fmtDateTime, type StockLevel, type StockMovement } from '../../components/production-model'
import { Badge, Button, Card, Empty, ErrorBox, Modal, Notice, PageHeader, Spinner, Table, Td, Toast } from '../../components/ui'
import { StockInSettingCard } from '../../components/production-stock-in-setting'
import { usePeriod } from '../../context/PeriodContext'
import { get, post } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'
import { useKept } from '../../lib/kept'

export default function ProductionStock() {
  const qc = useQueryClient()
  const canWrite = useCanWrite()
  const lk = useLookups()
  const { from, to } = usePeriod()
  const [wh, setWh] = useKept('ProductionStock.wh', '')
  const [search, setSearch] = useKept('ProductionStock.search', '')
  const [onlyIssues, setOnlyIssues] = useKept('ProductionStock.onlyIssues', false)
  const [mvCode, setMvCode] = useState('')
  const [mvReason, setMvReason] = useState('')
  const [mvFrom, setMvFrom] = useState('')
  const [mvTo, setMvTo] = useState('')
  const [adjust, setAdjust] = useState<{ code: string } | null>(null)
  const [syncOpen, setSyncOpen] = useState(false)
  const [flash, setFlash] = useState<string | null>(null)

  const levels = useQuery({ queryKey: ['production', 'levels', wh], queryFn: () => get<StockLevel[]>('/inventory/levels', { warehouse_id: wh || undefined }) })
  const moves = useQuery({
    queryKey: ['production', 'movements', mvCode, mvReason, mvFrom, mvTo],
    queryFn: () => get<StockMovement[]>('/inventory/movements', { product_code: mvCode.trim() || undefined, reason: mvReason || undefined, date_from: mvFrom || undefined, date_to: mvTo || undefined, limit: 200 }),
  })
  const whName = new Map((lk.data?.warehouses ?? []).map((w) => [w.id, w.name]))
  const rows = useMemo(() => {
    const n = search.trim().toLowerCase()
    return (levels.data ?? []).filter((r) => (!n || r.product_code.toLowerCase().includes(n) || r.name.toLowerCase().includes(n)) && (!onlyIssues || r.on_hand <= 0 || !r.in_master))
  }, [levels.data, search, onlyIssues])
  const syncTo = to > today() ? today() : to

  const sync = useMutation({
    mutationFn: () => post<{ movements: number; units: number }>('/inventory/sync-sales', { date_from: from, date_to: syncTo }),
    onSuccess: (r) => { setSyncOpen(false); setFlash(`Đã đồng bộ ${fmtNum(r.units)} đơn vị bán thành ${fmtNum(r.movements)} dòng xuất kho cho ${fmtDate(from)} – ${fmtDate(syncTo)}.`); void qc.invalidateQueries({ queryKey: ['production'] }) },
  })

  return (
    <>
      <PageHeader title="Sổ kho ERP" subtitle="Sổ kho dùng chung với Kho vận / Hàng hoàn: tồn = tổng các dòng nhập/xuất theo mã sản phẩm. Dự kiến sản xuất KHÔNG dùng sổ này."
        actions={canWrite ? <><Button variant="secondary" onClick={() => { sync.reset(); setSyncOpen(true) }}><RefreshCw className="h-4 w-4" />Đồng bộ xuất bán từ đơn hàng</Button>
          <Button onClick={() => setAdjust({ code: '' })}><SlidersHorizontal className="h-4 w-4" />Điều chỉnh tồn</Button></> : undefined} />
      <div className="space-y-6">
        <ReadOnlyNotice />
        <Toast message={flash} />
        <Notice tone="info">Nhận hàng theo lệnh sản xuất không ghi vào sổ này. Hàng chỉ vào sổ khi duyệt QC và đã bật thiết lập “Nhập kho khi duyệt QC” bên dưới. Tồn dùng để dự kiến sản xuất là tồn khai báo theo mã · màu · size ở trang Dự kiến sản xuất. Cần nhập kho vào sổ thì dùng "Điều chỉnh tồn" (loại "Nhập kho tay").</Notice>
        <Notice tone="warning">Tồn kho chỉ giảm theo doanh số khi bạn bấm "Đồng bộ xuất bán từ đơn hàng". Đơn TikTok/Shopee lấy từ file đã nhập (chưa có kết nối API), nên chưa nhập file thì chưa trừ tồn. Số âm nghĩa là đã bán nhiều hơn tồn ghi sổ.</Notice>

        <StockInSettingCard />

        <Card title="Tồn hiện tại" padded={false}>
          <div className="flex flex-wrap items-end gap-3 p-4 pb-2">
            <label className="field block min-w-[12rem] flex-1"><span>Tìm mã / tên sản phẩm</span><input type="search" value={search} onChange={(e) => setSearch(e.target.value)} /></label>
            <label className="field block min-w-[10rem]"><span>Kho</span>
              <select value={wh} onChange={(e) => setWh(e.target.value)}><option value="">Tất cả kho</option>{lk.data?.warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></label>
            <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={onlyIssues} onChange={(e) => setOnlyIssues(e.target.checked)} />Chỉ tồn ≤ 0 hoặc chưa có trong Dữ liệu gốc</label>
          </div>
          <ErrorBox error={levels.error} />
          {levels.isLoading && <Spinner />}
          {levels.data && (rows.length === 0 ? <div className="p-4"><Empty>Không có sản phẩm nào.</Empty></div> : (
            <Table paginate unit="sản phẩm" head={[{ label: 'Sản phẩm' }, { label: 'Tồn', right: true }, { label: 'Ghi chú' }, { label: '', right: true }]}>
              {rows.map((r) => (
                <tr key={r.product_code}><Td><b>{r.product_code}</b><div className="text-xs text-ink-500">{r.name}</div></Td>
                  <Td right className={r.on_hand < 0 ? 'font-semibold text-rose-600' : r.on_hand === 0 ? 'text-ink-500' : ''}>{fmtNum(r.on_hand)}</Td>
                  <Td>{!r.in_master && <Badge tone="amber">Chưa có trong Dữ liệu gốc</Badge>} {r.on_hand < 0 && <Badge tone="red">Âm</Badge>}</Td>
                  <Td right>{canWrite && <Button size="sm" variant="ghost" onClick={() => setAdjust({ code: r.product_code })}>Điều chỉnh</Button>}</Td></tr>
              ))}
            </Table>
          ))}
        </Card>

        <Card title="Sổ kho (200 dòng gần nhất)" padded={false}>
          <div className="flex flex-wrap items-end gap-3 p-4 pb-2">
            <label className="field block min-w-[9rem]"><span>Mã sản phẩm</span><input value={mvCode} onChange={(e) => setMvCode(e.target.value)} /></label>
            <label className="field block min-w-[10rem]"><span>Lý do</span>
              <select value={mvReason} onChange={(e) => setMvReason(e.target.value)}><option value="">Tất cả</option>{Object.entries(REASON_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            <label className="field block"><span>Từ ngày</span><input type="date" value={mvFrom} max={mvTo || undefined} onChange={(e) => setMvFrom(e.target.value)} /></label>
            <label className="field block"><span>Đến ngày</span><input type="date" value={mvTo} min={mvFrom || undefined} onChange={(e) => setMvTo(e.target.value)} /></label>
          </div>
          <ErrorBox error={moves.error} />
          {moves.isLoading && <Spinner />}
          {moves.data && (moves.data.length === 0 ? <div className="p-4"><Empty>Chưa có dòng sổ kho phù hợp.</Empty></div> : (
            <Table paginate unit="dòng" pageParam="p88" head={[{ label: 'Thời điểm' }, { label: 'Sản phẩm' }, { label: 'Lý do' }, { label: 'Số lượng', right: true }, { label: 'Đơn giá', right: true }, { label: 'Kho' }, { label: 'Tham chiếu / ghi chú' }]}>
              {moves.data.map((m) => (
                <tr key={m.id}><Td className="whitespace-nowrap">{fmtDateTime(m.at)}</Td><Td>{m.product_code}</Td><Td>{REASON_LABEL[m.reason] ?? m.reason}</Td>
                  <Td right className={m.qty < 0 ? 'text-rose-600' : 'text-emerald-600'}>{m.qty > 0 ? '+' : ''}{fmtNum(m.qty)}</Td><Td right>{m.unit_cost ? fmtVnd(m.unit_cost) : '—'}</Td>
                  <Td>{m.warehouse_id ? whName.get(m.warehouse_id) ?? m.warehouse_id : '—'}</Td><Td className="max-w-xs text-xs text-ink-500">{m.ref_id && <b>{m.ref_id} · </b>}{m.note}</Td></tr>
              ))}
            </Table>
          ))}
        </Card>
      </div>

      {adjust && <AdjustModal code={adjust.code} onClose={() => setAdjust(null)} onDone={(t) => { setAdjust(null); setFlash(t); void qc.invalidateQueries({ queryKey: ['production'] }) }} />}

      <Modal open={syncOpen} title="Đồng bộ xuất bán từ đơn hàng" onClose={() => setSyncOpen(false)}
        footer={<><Button variant="secondary" onClick={() => setSyncOpen(false)}>Đóng</Button><Button loading={sync.isPending} onClick={() => sync.mutate()}>Đồng bộ {fmtDate(from)} – {fmtDate(syncTo)}</Button></>}>
        <div className="space-y-3 text-sm">
          <p>Ghi các đơn vị đã bán (TikTok, Shopee từ file đã nhập, bán lẻ hoàn thành, sỉ/nội bộ đã xác nhận) thành dòng <b>xuất kho</b> theo từng ngày và sản phẩm, cho kỳ đang chọn trên thanh trên cùng: <b>{fmtDate(from)} – {fmtDate(syncTo)}</b>.</p>
          <p><b>An toàn khi chạy lại:</b> hệ thống thay thế toàn bộ dòng đồng bộ của từng ngày trong kỳ bằng số liệu mới nhất, nên bấm nhiều lần không bị trừ đôi. Nếu đơn của ngày đó đã đổi (hủy, hoàn, nhập thêm file) thì số xuất của ngày đó được cập nhật theo.</p>
          <p className="text-ink-500">Dòng nhập kho, điều chỉnh tay và các ngày ngoài kỳ không bị đụng tới.</p>
          <ErrorBox error={sync.error} />
        </div>
      </Modal>
    </>
  )
}

function AdjustModal({ code, onClose, onDone }: { code: string; onClose: () => void; onDone: (msg: string) => void }) {
  const lk = useLookups()
  const [c, setC] = useState(code)
  const [qty, setQty] = useState('')
  const [wh, setWh] = useState('')
  const [reason, setReason] = useState<'adjust' | 'scrap' | 'receipt'>('adjust')
  const [note, setNote] = useState('')
  const [err, setErr] = useState('')
  const save = useMutation({
    mutationFn: () => post('/inventory/adjust', { product_code: c.trim().toUpperCase(), qty: toInt(qty), warehouse_id: wh ? Number(wh) : null, reason, note: note.trim() }),
    onSuccess: () => onDone(`Đã ghi dòng điều chỉnh ${toInt(qty) > 0 ? '+' : ''}${fmtNum(toInt(qty))} cho ${c.trim().toUpperCase()}.`),
  })
  function submit(e: React.FormEvent) {
    e.preventDefault()
    const n = toInt(qty)
    if (!c.trim()) return setErr('Nhập mã sản phẩm.')
    if (!Number.isFinite(n) || n === 0) return setErr('Số lượng phải là số nguyên khác 0 (dương để cộng, âm để trừ).')
    if (note.trim().length < 3) return setErr('Cần ghi lý do điều chỉnh (ít nhất 3 ký tự).')
    setErr(''); save.mutate()
  }
  return (
    <Modal open title="Điều chỉnh tồn kho" onClose={onClose} footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button type="submit" form="adj-form" loading={save.isPending}>Ghi điều chỉnh</Button></>}>
      <form id="adj-form" onSubmit={submit} className="space-y-3">
        <Notice tone="warning">Điều chỉnh tạo một dòng mới trong sổ kho (không sửa dòng cũ) và được ghi nhật ký. Dùng cho kiểm kê, hàng hỏng, nhập đầu kỳ.</Notice>
        <datalist id="adj-products">{lk.data?.products.map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}</datalist>
        <label className="field block"><span>Mã sản phẩm</span><input list="adj-products" autoFocus={!code} value={c} onChange={(e) => setC(e.target.value)} /></label>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="field block"><span>Số lượng (+ cộng / − trừ)</span><input inputMode="numeric" className="num text-right" autoFocus={!!code} value={qty} onChange={(e) => setQty(e.target.value)} placeholder="VD: -5" /></label>
          <label className="field block"><span>Loại</span><select value={reason} onChange={(e) => setReason(e.target.value as 'adjust')}><option value="adjust">Điều chỉnh kiểm kê</option><option value="scrap">Hủy hàng</option><option value="receipt">Nhập kho tay</option></select></label>
        </div>
        <label className="field block"><span>Kho</span><select value={wh} onChange={(e) => setWh(e.target.value)}><option value="">Không chỉ định</option>{lk.data?.warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></label>
        <label className="field block"><span>Lý do (bắt buộc)</span><input value={note} onChange={(e) => setNote(e.target.value)} placeholder="VD: Kiểm kê ngày 25/11, thiếu 5 cái" /></label>
        {err && <div role="alert" className="text-sm text-rose-700">{err}</div>}
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}
