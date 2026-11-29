// "Kho ảnh phiếu kiểm": search, view and re-classify the inspection-slip photos.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { CATEGORIES, ImageViewer, type Archive, type ArchiveImage } from '../../components/production-images'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { get, put } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

const SOURCE = { manual: 'Phiếu nhập tay', json: 'Phiếu JSON', direct: 'Biên nhận trực tiếp' }

export default function ProductionArchive() {
  const [f, setF] = useState({ q: '', category: '', source: '', date_from: '', date_to: '' })
  const [page, setPage] = useState(1)
  const [view, setView] = useState<ArchiveImage | null>(null)
  const [classify, setClassify] = useState<ArchiveImage | null>(null)
  const q = useQuery({ queryKey: ['production', 'images', 'archive', f, page], queryFn: () => get<Archive>('/production/images', { ...f, page }), placeholderData: keepPreviousData })
  const d = q.data
  const change = (patch: Partial<typeof f>) => { setF({ ...f, ...patch }); setPage(1) }
  const month = (m: string) => { const [y, mo] = m.split('-').map(Number); change({ date_from: `${m}-01`, date_to: `${m}-${String(new Date(y, mo, 0).getDate()).padStart(2, '0')}` }) }
  return (
    <>
      <PageHeader title="Chứng từ & ảnh hàng về" subtitle="Ảnh phiếu kiểm, phiếu giao, lưu trong cơ sở dữ liệu ERP. Ảnh gốc không sửa, không xóa; chỉ phân loại lại được. Tài liệu mẫu, QC và hàng lỗi xem ngay trong hồ sơ tương ứng." />
      <div className="space-y-4">
        <Card>
          <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
            <Field label="Tìm tên ảnh, phiếu, lệnh, mã, màu, xưởng"><input type="search" value={f.q} onChange={(e) => change({ q: e.target.value })} /></Field>
            <Field label="Loại chứng từ"><select value={f.category} onChange={(e) => change({ category: e.target.value })}><option value="">Tất cả</option>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select></Field>
            <Field label="Nguồn"><select value={f.source} onChange={(e) => change({ source: e.target.value })}><option value="">Tất cả</option>{Object.entries(SOURCE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
            <Field label="Ngày kiểm từ"><input type="date" value={f.date_from} onChange={(e) => change({ date_from: e.target.value })} /></Field>
            <Field label="Đến ngày"><input type="date" value={f.date_to} onChange={(e) => change({ date_to: e.target.value })} /></Field>
          </div>
          {!!d?.months.length && <div className="mt-2 flex flex-wrap gap-1">{d.months.map((m) => <Button key={m.month} size="sm" variant="ghost" onClick={() => month(m.month)}>{m.month.slice(5)}/{m.month.slice(0, 4)} ({m.count})</Button>)}<Button size="sm" variant="ghost" onClick={() => change({ date_from: '', date_to: '' })}>Tất cả thời gian</Button></div>}
        </Card>
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {d && (
          <Card title={`${fmtNum(d.total)} ảnh · ${fmtNum(d.slips)} phiếu · ${(d.bytes / 1048576).toFixed(1).replace('.', ',')} MB`} padded={false}>
            {d.images.length === 0 ? <div className="p-4"><Empty>Chưa có ảnh phù hợp.</Empty></div> : (
              <Table head={[{ label: 'Ảnh' }, { label: 'Ngày kiểm' }, { label: 'Loại' }, { label: 'Phiếu / nguồn' }, { label: 'Xưởng · mã' }, { label: 'Lệnh liên quan' }, { label: '', right: true }]}>
                {d.images.map((i) => <tr key={i.id}>
                  <Td><button type="button" className="font-semibold text-brand-700 hover:underline" onClick={() => setView(i)}>{i.name}</button><div className="text-xs text-ink-500">{i.uploader}</div></Td>
                  <Td>{fmtDate(i.inspection_date)}{i.date_source !== 'classified' && <div className="text-[11px] text-ink-500">{i.date_source === 'json' ? 'theo JSON' : 'theo ngày nhận'}</div>}</Td>
                  <Td>{i.category}{i.note && <div className="text-xs text-ink-500">{i.note}</div>}</Td>
                  <Td>{i.code}<div><Badge tone={i.state === 'confirmed' ? 'green' : 'amber'}>{SOURCE[i.source]}{i.state !== 'confirmed' && ' · nháp'}</Badge></div>{i.target.kind === 'draft' && <Link className="text-xs underline" to="/production/legacy">Tra cứu phiếu</Link>}</Td>
                  <Td>{i.supplier || '—'}<div className="max-w-52 truncate text-xs text-ink-500">{i.products.join(', ')}</div></Td>
                  <Td>{i.orders.map((o) => <div key={o.id}><Link className="underline" to={`/production/history?order=${o.id}`}>{o.code}</Link></div>)}</Td>
                  <Td right>{i.can_write && <Button size="sm" variant="ghost" onClick={() => setClassify(i)}>Phân loại ảnh</Button>}</Td>
                </tr>)}
              </Table>
            )}
            {d.total > d.page_size && <div className="flex items-center justify-between gap-2 px-4 py-2 text-sm"><Button size="sm" variant="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>Trang trước</Button><span>Trang {page} / {Math.ceil(d.total / d.page_size)}</span><Button size="sm" variant="secondary" disabled={page * d.page_size >= d.total} onClick={() => setPage(page + 1)}>Trang sau</Button></div>}
          </Card>
        )}
      </div>
      {view && <ImageViewer id={view.id} name={view.name} onClose={() => setView(null)} />}
      {classify && <ClassifyModal image={classify} onClose={() => setClassify(null)} />}
    </>
  )
}

function ClassifyModal({ image, onClose }: { image: ArchiveImage; onClose: () => void }) {
  const qc = useQueryClient()
  const [f, setF] = useState({ inspection_date: image.inspection_date, category: image.category, note: image.note })
  const save = useMutation({ mutationFn: () => put(`/production/images/${image.id}`, { version: image.version, ...f }), onSuccess: () => { void qc.invalidateQueries({ queryKey: ['production'] }); onClose() } })
  return (
    <Modal open title={`Phân loại ${image.name}`} onClose={onClose} footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button loading={save.isPending} onClick={() => save.mutate()}>Lưu phân loại</Button></>}>
      <div className="space-y-3">
        <Field label="Ngày kiểm"><input type="date" value={f.inspection_date} onChange={(e) => setF({ ...f, inspection_date: e.target.value })} /></Field>
        <Field label="Loại chứng từ"><select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select></Field>
        <Field label="Ghi chú"><input value={f.note} maxLength={1000} onChange={(e) => setF({ ...f, note: e.target.value })} /></Field>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}
