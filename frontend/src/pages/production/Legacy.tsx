// "Tra cứu hàng về cũ": read-only access to bag-matrix and JSON slips, earlier receipts and their photos.
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ImageViewer } from '../../components/production-images'
import type { DraftDetail, DraftSummary, Receipt } from '../../components/production-model'
import { Badge, Button, Card, Empty, ErrorBox, Modal, Notice, PageHeader, Spinner, Table, Td, Copyable } from '../../components/ui'
import { get } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

type Photo = { id: string; name: string }
interface Lookup { note: string; slips: (DraftSummary & { kind: 'bag' | 'json'; document_id: string; images: Photo[] })[]; receipts: (Receipt & { images: Photo[] })[] }

export default function ProductionLegacy() {
  const q = useQuery({ queryKey: ['production', 'legacy'], queryFn: () => get<Lookup>('/production/legacy-lookup') })
  const [slip, setSlip] = useState<string | null>(null)
  const [photo, setPhoto] = useState<Photo | null>(null)
  const photos = (list: Photo[]) => (list.length ? <div className="flex flex-wrap gap-1">{list.map((i) => <Button key={i.id} size="sm" variant="secondary" onClick={() => setPhoto(i)}>{i.name}</Button>)}</div> : <span className="text-ink-500">—</span>)
  const d = q.data
  return (
    <>
      <PageHeader title="Tra cứu hàng về cũ (chỉ xem)" subtitle="Phiếu theo bao, phiếu JSON, biên nhận trước khi có QC theo chuẩn và ảnh chứng từ gốc." />
      <div className="space-y-6">
        {d && <Notice tone="info">{d.note} Nhận hàng mới dùng <Link className="underline" to="/production/receiving">Hàng về (cộng dồn)</Link>.</Notice>}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {d && <>
          <Card title={`Phiếu theo bao / JSON (${d.slips.length})`} padded={false}>
            {!d.slips.length ? <div className="p-4"><Empty>Không có phiếu cũ.</Empty></div> : (
              <Table paginate unit="phiếu" pageParam="p30" head={[{ label: 'Phiếu' }, { label: 'Ngày nhận' }, { label: 'Xưởng' }, { label: 'Đã nhận', right: true }, { label: 'Trạng thái' }, { label: 'Ảnh' }]}>
                {d.slips.map((s) => <tr key={s.id}><Td><button type="button" className="font-semibold text-brand-700 underline" onClick={() => setSlip(s.id)}>{s.kind === 'json' ? s.document_id : `Phiếu bao ${s.id.slice(0, 8)}`}</button></Td><Td>{fmtDate(s.date)}</Td><Td>{s.supplier || '—'}</Td><Td right>{fmtNum(s.received)}</Td><Td><Badge tone={s.state === 'confirmed' ? 'green' : 'gray'}>{s.state === 'confirmed' ? 'Đã ghi nhận' : 'Nháp cũ (không ghi nhận)'}</Badge></Td><Td>{photos(s.images)}</Td></tr>)}
              </Table>
            )}
          </Card>
          <Card title={`Biên nhận cũ, chưa đánh giá QC (${d.receipts.length})`} padded={false}>
            {!d.receipts.length ? <div className="p-4"><Empty>Không có biên nhận cũ.</Empty></div> : (
              <Table paginate unit="phiếu" pageParam="p37" head={[{ label: 'Phiếu' }, { label: 'Ngày' }, { label: 'Lệnh' }, { label: 'Xưởng' }, { label: 'SL', right: true }, { label: 'QC' }, { label: 'Ảnh' }]}>
                {d.receipts.map((r) => <tr key={r.id}><Td><Copyable value={r.number} label="số phiếu"><b>{r.number}</b></Copyable>{r.void && <Badge tone="red">Đã đảo</Badge>}</Td><Td>{fmtDate(r.date)}</Td><Td><Link className="whitespace-nowrap underline" to={`/production/orders?order=${r.order_id}`}>{r.order_code}</Link></Td><Td>{r.supplier}</Td><Td right>{fmtNum(r.total)}</Td><Td><Badge>LEGACY_UNASSESSED</Badge></Td><Td>{photos(r.images)}</Td></tr>)}
              </Table>
            )}
            <p className="px-4 py-2 text-xs text-ink-500">Muốn QC hàng cũ: vào <Link className="underline" to="/production/qc?tab=legacy">QC › Hàng cũ</Link> và duyệt chuẩn cho đúng lô.</p>
          </Card>
        </>}
      </div>
      {slip && <SlipView id={slip} onClose={() => setSlip(null)} />}
      {photo && <ImageViewer id={photo.id} name={photo.name} onClose={() => setPhoto(null)} />}
    </>
  )
}

function SlipView({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ['production', 'legacy-slip', id], queryFn: () => get<DraftDetail & { json: unknown }>(`/production/legacy-lookup/slips/${id}`) })
  const [error, setError] = useState<unknown>(null)
  const d = q.data
  const downloadJson = () => {
    try {
      const url = URL.createObjectURL(new Blob([JSON.stringify(d!.json, null, 2)], { type: 'application/json' }))
      const a = document.createElement('a'); a.href = url; a.download = 'phieu-goc.json'; document.body.appendChild(a); a.click(); a.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (e) { setError(e) }
  }
  return (
    <Modal open wide title="Phiếu hàng về cũ" onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error ?? error} />
      {d && (
        <div className="space-y-3 text-sm">
          <p>{fmtDate(d.date)} · {d.supplier || '—'} · {d.by}{d.form.note && ` · ${d.form.note}`}</p>
          <Table head={[{ label: 'Bao' }, { label: 'Mã' }, { label: 'Màu' }, { label: 'Size' }, { label: 'SL', right: true }]}>{d.form.rows.filter((r) => r.qty).map((r) => <tr key={r.id}><Td>{r.bag || '—'}</Td><Td>{r.sku}</Td><Td>{r.color}</Td><Td>{r.size}</Td><Td right>{fmtNum(r.qty)}</Td></tr>)}</Table>
          {d.result && <p>Đã ghi nhận {fmtNum(d.result.received)} · vào lệnh {fmtNum(d.result.matched_received)} · chưa đối chiếu {fmtNum(d.result.unmatched_received)}. {d.result.receipts.map((r) => <Link key={r.order_id} className="mr-2 underline" to={`/production/orders?order=${r.order_id}`}>{r.code} · {r.number}</Link>)}</p>}
          {d.json != null && <Button size="sm" variant="secondary" onClick={downloadJson}>Tải JSON nguồn</Button>}
        </div>
      )}
    </Modal>
  )
}
