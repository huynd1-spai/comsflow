// "01 Quản lý sản xuất mẫu": the list is the way into each technical file.
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { STANDARD_POINTS, SampleDetailModal } from '../../components/production-sample-detail'
import { useAuthImage } from '../../components/production-parts'
import { useCapabilities, useRefresh } from '../../components/production-quality-parts'
import { SAMPLE_STATUSES, SAMPLE_TONE, type Measurement, type SampleDetail, type SampleList, type SampleListItem } from '../../components/production-quality-model'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td, CopyButton, Pagination } from '../../components/ui'
import { get, post, put } from '../../lib/api'
import { fmtDate } from '../../lib/format'
import { useKept } from '../../lib/kept'
import { SIZES } from '../../components/production-model'
import { usePageSize } from '../../lib/prefs'

export default function ProductionSamples() {
  const can = useCapabilities()
  const [params, setParams] = useSearchParams()
  const [search, setSearch] = useKept('search', '')
  const [status, setStatus] = useKept('status', '')
  const [owner, setOwner] = useKept('owner', '')
  const [page, setPage] = useKept('page', 1)
  const [adding, setAdding] = useState(false)
  const [pageSize, setPageSize] = usePageSize()
  const openId = params.get('sample')
  const setOpen = (id: string | null) => setParams(id ? { sample: id } : {}, { replace: true })
  const q = useQuery({ queryKey: ['production', 'samples', search, status, owner, page, pageSize], queryFn: () => get<SampleList>('/production/samples', { q: search, status, owner, page, page_size: pageSize }), placeholderData: keepPreviousData })
  const d = q.data
  useEffect(() => { if (d && page > 1 && !d.items.length) setPage(1) }, [d, page, setPage])

  return (
    <>
      <PageHeader title="Hồ sơ sản xuất mẫu" subtitle="Thông số, ảnh chuẩn, vòng nghiệm thu và phiên bản chốt dùng làm chuẩn QC."
        actions={can('sample_edit') ? <Button onClick={() => setAdding(true)}><Plus className="h-4 w-4" />Mẫu mới</Button> : undefined} />
      <div className="space-y-6">
        {d && (
          <div className="flex flex-wrap gap-2" aria-label="Số mẫu theo trạng thái">
            {SAMPLE_STATUSES.map((s) => <button type="button" key={s} aria-pressed={status === s} onClick={() => { setStatus(status === s ? '' : s); setPage(1) }}
              className={`rounded-full border px-3 py-1 text-xs font-semibold ${status === s ? 'border-brand-500 bg-brand-50' : 'border-ink-100 bg-white'}`}>{s}: {d.counts[s] ?? 0}</button>)}
          </div>
        )}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {d && (
          <Card padded={false}>
            <div className="flex flex-wrap items-end gap-3 p-4 pb-2">
              <Field label="Tìm mã mẫu, mã SP, tên, mùa, người phụ trách, xưởng" className="min-w-[14rem] flex-1"><input type="search" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1) }} /></Field>
              <Field label="Người phụ trách"><select value={owner} onChange={(e) => { setOwner(e.target.value); setPage(1) }}><option value="">Tất cả</option>{d.owners.map((o) => <option key={o}>{o}</option>)}</select></Field>
            </div>
            {!d.items.length ? <div className="p-4"><Empty>Chưa có mẫu phù hợp. Một ý tưởng chỉ cần tên, chưa cần SKU chính thức.</Empty></div> : (
              <Table head={[{ label: 'Ảnh' }, { label: 'Mã mẫu / mã SP' }, { label: 'Phiên bản làm việc' }, { label: 'Trạng thái' }, { label: 'Chuẩn đang hiệu lực' }, { label: 'Phụ trách · xưởng' }, { label: 'Hạn' }, { label: 'Vòng sửa', right: true }, { label: 'Lệnh đang dùng' }]}>
                {d.items.map((s) => <Row key={s.id} s={s} onOpen={() => setOpen(s.id)} />)}
              </Table>
            )}
            {d.total > 0 && <Pagination page={d.page} pageSize={pageSize} total={d.total} unit="mẫu" busy={q.isFetching} onPage={setPage} onPageSize={(n) => { setPageSize(n); setPage(1) }} />}
          </Card>
        )}
        <Notice tone="info">Chỉ phiên bản đã chốt mới dùng làm chuẩn. Sửa sau khi chốt sẽ tạo phiên bản mới; lệnh cũ vẫn theo phiên bản đã gắn.</Notice>
      </div>
      {adding && <NewSampleModal onClose={() => setAdding(false)} onSaved={(s) => { setAdding(false); setOpen(s.id) }} />}
      {openId && <SampleDetailModal id={openId} onClose={() => setOpen(null)} />}
    </>
  )
}

function Row({ s, onOpen }: { s: SampleListItem; onOpen: () => void }) {
  const src = useAuthImage(s.photo_url)
  return (
    <tr>
      <Td>{src ? <img src={src} alt={s.name} className="h-10 w-10 rounded-lg object-cover" /> : <span className="block h-10 w-10 rounded-lg bg-ink-50" aria-label="Chưa có ảnh" />}</Td>
      <Td><button type="button" className="whitespace-nowrap font-semibold text-brand-700 underline" onClick={onOpen}>{s.code}</button><CopyButton value={s.code} label="mã mẫu" /> <span className="text-xs">/ {s.product_code || s.temp_code || 'chưa có mã'}</span><div className="min-w-40 text-xs text-ink-500">{s.name}{s.season && ` · ${s.season}`}</div></Td>
      <Td>{s.working_seq ? `v${s.working_seq} nháp` : s.effective_seq ? `v${s.effective_seq}` : '—'}</Td>
      <Td><Badge tone={SAMPLE_TONE[s.status]}>{s.status}</Badge><div className="text-[11px] text-ink-500">{s.status_age_days} ngày ở trạng thái này</div></Td>
      <Td>{s.effective_seq ? <b>v{s.effective_seq} đã chốt</b> : <span className="text-ink-500">Chưa có</span>}</Td>
      <Td className="text-xs">{s.owner_name}<div className="text-ink-500">{s.workshop}</div></Td>
      <Td className="whitespace-nowrap">{s.due_date ? fmtDate(s.due_date) : '—'}</Td>
      <Td right>{s.revision_rounds}</Td>
      <Td className="text-xs">{s.orders.length ? s.orders.map((o) => <div key={o.id}><Link className="underline" to={`/production/orders?order=${o.id}`}>{o.code}</Link></div>) : '—'}</Td>
    </tr>
  )
}

function NewSampleModal({ onClose, onSaved }: { onClose: () => void; onSaved: (s: SampleDetail) => void }) {
  const refresh = useRefresh()
  const [f, setF] = useState({ name: '', temp_code: '', product_code: '', category: '', goods_type: '', season: '', workshop: '', owner_name: '', due_date: '' })
  const save = useMutation({
    mutationFn: async () => {
      // after a failed specification save, a retry must not create the sample a second time
      const created = made.current ?? await post<SampleDetail>('/production/samples', { ...f, goods_type: f.goods_type || null, due_date: f.due_date || null })
      made.current = created
      const rows = points.filter((p) => p.name.trim())
      if (!rows.length) return created
      // the specification goes into the first (draft) version right away, so the sample is born with its measurement table
      const draft = created.versions.find((v) => v.state === 'draft') ?? created.versions[created.versions.length - 1]
      const measurements: Measurement[] = rows.map((p, i) => ({
        code: String.fromCharCode(65 + (i % 26)), name: p.name.trim(), method: p.method.trim(), unit: 'cm', mode: 'phẳng', colors: [], guide_file_id: null, required: true,
        sizes: Object.fromEntries(sizes.filter((s) => p.values[s]?.trim()).map((s) => [s, { nominal: p.values[s].trim().replace(',', '.'), minus: p.tol.trim().replace(',', '.') || null, plus: p.tol.trim().replace(',', '.') || null }])),
      }))
      try {
        await put(`/production/sample-versions/${draft.id}`, { version: draft.version, content: { sizes, measurements } })
      } catch (e) {
        throw new Error(`Đã tạo mẫu ${created.code} nhưng chưa lưu được thông số, hãy mở mẫu và nhập lại ở tab Thông số. ${e instanceof Error ? e.message : ''}`)
      }
      return created
    },
    onSuccess: (s) => { refresh(); onSaved(s) },
  })
  const made = useRef<SampleDetail | null>(null)
  const [sizes, setSizes] = useState<string[]>(['S', 'M', 'L'])
  const [points, setPoints] = useState<Point[]>(() => STANDARD_POINTS.slice(0, 3).map((p) => ({ name: p.name, method: p.method, tol: '1', values: {} })))
  const setPoint = (i: number, patch: Partial<Point>) => setPoints((ps) => ps.map((p, n) => (n === i ? { ...p, ...patch } : p)))
  const unused = STANDARD_POINTS.filter((p) => !points.some((x) => x.name === p.name))
  const text = (k: keyof typeof f, label: string, hint?: string) => <Field label={label} hint={hint}><input value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>
  return (
    <Modal open wide title="Mẫu mới (ý tưởng)" onClose={onClose} footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button disabled={!f.name.trim()} loading={save.isPending} onClick={() => save.mutate()}>Lưu ý tưởng</Button></>}>
      <div className="space-y-3">
        <div className="grid gap-4 sm:grid-cols-2">
          {text('name', 'Tên mẫu (bắt buộc)')}{text('temp_code', 'Mã tạm')}{text('product_code', 'Mã sản phẩm', 'Có thể bổ sung sau; bắt buộc khi chốt.')}{text('category', 'Nhóm hàng')}
          <Field label="Loại hàng"><select value={f.goods_type} onChange={(e) => setF({ ...f, goods_type: e.target.value })}><option value="">Chưa chọn</option><option>In</option><option>Trơn</option></select></Field>
          {text('season', 'Mùa / bộ sưu tập')}{text('workshop', 'Xưởng làm mẫu')}{text('owner_name', 'Người phụ trách', 'Để trống: là bạn.')}
          <Field label="Hạn hoàn tất"><input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></Field>
        </div>
        <section className="space-y-2 rounded-lg border border-ink-100 p-3">
          <h4 className="font-semibold">Thông số kích thước (cm)</h4>
          <p className="text-[13px] text-ink-500">Nhập số đo chuẩn theo từng size và dung sai ± cho mỗi điểm đo. Để trống nếu chưa có, bổ sung sau ở tab Thông số. Cần Dài áo, Rộng ngực, Dài tay trước khi gửi nghiệm thu. Ảnh minh họa cách đo thêm ở tab Ảnh & tài liệu sau khi lưu.</p>
          <div className="flex flex-wrap gap-4 text-sm"><span className="font-medium">Size:</span>{SIZES.map((s) => <label key={s} className="flex items-center gap-1"><input type="checkbox" checked={sizes.includes(s)} onChange={(e) => setSizes(e.target.checked ? SIZES.filter((x) => x === s || sizes.includes(x)) : sizes.filter((x) => x !== s))} />{s}</label>)}</div>
          <div className="scroll-thin overflow-x-auto">
            <table className="w-full min-w-[520px] border-collapse text-sm">
              <thead><tr className="text-left text-[13px] text-ink-500"><th className="py-1 pr-2 font-medium">Điểm đo</th>{sizes.map((s) => <th key={s} className="px-1 py-1 font-medium">{s}</th>)}<th className="px-1 py-1 font-medium">Dung sai ±</th><th /></tr></thead>
              <tbody>
                {points.map((p, i) => (
                  <tr key={i} className="align-top">
                    <td className="py-1 pr-2"><input aria-label={`Tên điểm đo ${i + 1}`} value={p.name} maxLength={80} onChange={(e) => setPoint(i, { name: e.target.value })} /></td>
                    {sizes.map((s) => <td key={s} className="px-1 py-1"><input aria-label={`${p.name || 'Điểm đo'} size ${s}`} inputMode="decimal" className="num !w-20 text-right" value={p.values[s] ?? ''} onChange={(e) => setPoint(i, { values: { ...p.values, [s]: e.target.value } })} /></td>)}
                    <td className="px-1 py-1"><input aria-label={`Dung sai ${p.name || 'điểm đo'}`} inputMode="decimal" className="num !w-20 text-right" value={p.tol} onChange={(e) => setPoint(i, { tol: e.target.value })} /></td>
                    <td className="py-1"><Button type="button" size="sm" variant="ghost" aria-label={`Bỏ điểm đo ${p.name}`} onClick={() => setPoints((ps) => ps.filter((_, n) => n !== i))}><Trash2 className="h-4 w-4 text-rose-600" /></Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap gap-2">
            {unused.map((u) => <Button key={u.name} type="button" size="sm" variant="secondary" onClick={() => setPoints((ps) => [...ps, { name: u.name, method: u.method, tol: '1', values: {} }])}><Plus className="h-4 w-4" />{u.name}</Button>)}
            <Button type="button" size="sm" variant="ghost" onClick={() => setPoints((ps) => [...ps, { name: '', method: '', tol: '1', values: {} }])}><Plus className="h-4 w-4" />Điểm đo khác</Button>
          </div>
        </section>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}

interface Point { name: string; method: string; tol: string; values: Record<string, string> }
