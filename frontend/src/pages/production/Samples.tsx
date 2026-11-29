// "01 Quản lý sản xuất mẫu": the list is the way into each technical file.
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { SampleDetailModal } from '../../components/production-sample-detail'
import { useAuthImage } from '../../components/production-parts'
import { useCapabilities, useRefresh } from '../../components/production-quality-parts'
import { SAMPLE_STATUSES, SAMPLE_TONE, type SampleDetail, type SampleList, type SampleListItem } from '../../components/production-quality-model'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { get, post } from '../../lib/api'
import { fmtDate } from '../../lib/format'

export default function ProductionSamples() {
  const can = useCapabilities()
  const [params, setParams] = useSearchParams()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [owner, setOwner] = useState('')
  const [page, setPage] = useState(1)
  const [adding, setAdding] = useState(false)
  const openId = params.get('sample')
  const setOpen = (id: string | null) => setParams(id ? { sample: id } : {}, { replace: true })
  const q = useQuery({ queryKey: ['production', 'samples', search, status, owner, page], queryFn: () => get<SampleList>('/production/samples', { q: search, status, owner, page, page_size: 20 }), placeholderData: keepPreviousData })
  const d = q.data
  const pages = d ? Math.max(1, Math.ceil(d.total / d.page_size)) : 1

  return (
    <>
      <PageHeader title="Hồ sơ sản xuất mẫu" subtitle="Thông số, ảnh chuẩn, vòng nghiệm thu và phiên bản chốt dùng làm chuẩn QC."
        actions={can('sample_edit') ? <Button onClick={() => setAdding(true)}><Plus className="h-4 w-4" />Mẫu mới</Button> : undefined} />
      <div className="space-y-4">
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
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-ink-100 px-4 py-3 text-sm">
              <span>{d.total} mẫu · trang {d.page}/{pages}</span>
              <span className="flex gap-2"><Button size="sm" variant="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>Trang trước</Button><Button size="sm" variant="secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>Trang sau</Button></span>
            </div>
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
      <Td><button type="button" className="whitespace-nowrap font-semibold text-brand-700 underline" onClick={onOpen}>{s.code}</button> <span className="text-xs">/ {s.product_code || s.temp_code || 'chưa có mã'}</span><div className="min-w-40 text-xs text-ink-500">{s.name}{s.season && ` · ${s.season}`}</div></Td>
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
    mutationFn: () => post<SampleDetail>('/production/samples', { ...f, goods_type: f.goods_type || null, due_date: f.due_date || null }),
    onSuccess: (s) => { refresh(); onSaved(s) },
  })
  const text = (k: keyof typeof f, label: string, hint?: string) => <Field label={label} hint={hint}><input value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>
  return (
    <Modal open title="Mẫu mới (ý tưởng)" onClose={onClose} footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button disabled={!f.name.trim()} loading={save.isPending} onClick={() => save.mutate()}>Lưu ý tưởng</Button></>}>
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          {text('name', 'Tên mẫu (bắt buộc)')}{text('temp_code', 'Mã tạm')}{text('product_code', 'Mã sản phẩm', 'Có thể bổ sung sau; bắt buộc khi chốt.')}{text('category', 'Nhóm hàng')}
          <Field label="Loại hàng"><select value={f.goods_type} onChange={(e) => setF({ ...f, goods_type: e.target.value })}><option value="">Chưa chọn</option><option>In</option><option>Trơn</option></select></Field>
          {text('season', 'Mùa / bộ sưu tập')}{text('workshop', 'Xưởng làm mẫu')}{text('owner_name', 'Người phụ trách', 'Để trống: là bạn.')}
          <Field label="Hạn hoàn tất"><input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></Field>
        </div>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}
