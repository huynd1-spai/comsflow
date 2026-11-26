// "Nhập liệu hàng về": look at the slip photo, type quantities per bag, let the system spread them over open orders.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Camera, Plus } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ReceivingReport } from '../../components/production-receiving-report'
import { SlipEditor } from '../../components/production-slip'
import { fmtDateTime, type DraftDetail, type DraftSummary } from '../../components/production-model'
import { ReadOnlyNotice, usePermissions } from '../../components/production-parts'
import { Badge, Button, Card, Empty, ErrorBox, Field, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { get, upload } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

export default function ProductionReceipts() {
  const qc = useQueryClient()
  const perms = usePermissions()
  const [params, setParams] = useSearchParams()
  const slip = params.get('slip')
  const [tab, setTab] = useState<'slips' | 'report'>('slips')
  const [files, setFiles] = useState<File[]>([])
  const [inputKey, setInputKey] = useState(0)
  const open = (id: string | null) => setParams(id ? { slip: id } : {})
  const list = useQuery({ queryKey: ['production', 'slips'], queryFn: () => get<DraftSummary[]>('/production/incoming'), enabled: perms.receive })
  const create = useMutation({
    mutationFn: (withImages: boolean) => { const form = new FormData(); if (withImages) files.forEach((f) => form.append('images', f)); return upload<DraftDetail>('/production/incoming', form) },
    onSuccess: (d) => { setFiles([]); setInputKey((k) => k + 1); void qc.invalidateQueries({ queryKey: ['production', 'slips'] }); open(d.id) },
  })

  return (
    <>
      <PageHeader title="Nhập liệu hàng về" subtitle="Xem ảnh phiếu kiểm, nhập tay theo bao → mã/màu → S M L XL, xem phân bổ rồi xác nhận. Không dùng OCR hay dịch vụ AI." />
      <div className="space-y-4">
        {slip && perms.receive ? <SlipEditor id={slip} onBack={() => open(null)} /> : (
          <>
            <ReadOnlyNotice need="receive" />
            <div role="tablist" className="flex gap-1">
              <Button role="tab" aria-selected={tab === 'slips'} size="sm" variant={tab === 'slips' ? 'primary' : 'secondary'} onClick={() => setTab('slips')}>Phiếu nhập</Button>
              <Button role="tab" aria-selected={tab === 'report'} size="sm" variant={tab === 'report' ? 'primary' : 'secondary'} onClick={() => setTab('report')}>Báo cáo hàng về</Button>
            </div>
            {tab === 'report' && <ReceivingReport />}
            {tab === 'slips' && perms.receive && (
              <>
                <Card title="Tạo phiếu mới">
                  <div className="flex flex-wrap items-end gap-3">
                    <Field label="Ảnh phiếu kiểm (1–4 ảnh JPEG/PNG/WebP, tối đa 8 MB)" className="min-w-[16rem] flex-1"><input key={inputKey} type="file" multiple accept="image/jpeg,image/png,image/webp" onChange={(e) => setFiles([...(e.target.files ?? [])])} /></Field>
                    <Button disabled={!files.length || files.length > 4} loading={create.isPending} onClick={() => create.mutate(true)}><Camera className="h-4 w-4" />Tạo phiếu từ ảnh</Button>
                    <Button variant="secondary" loading={create.isPending} onClick={() => create.mutate(false)}><Plus className="h-4 w-4" />Nhập không kèm ảnh</Button>
                  </div>
                  <ErrorBox error={create.error} />
                </Card>
                <Card title="Phiếu của tôi — 100 phiếu gần nhất" padded={false}>
                  <ErrorBox error={list.error} />
                  {list.isLoading && <Spinner />}
                  {list.data && (list.data.length === 0 ? <div className="p-4"><Empty>Bạn chưa lập phiếu nào.</Empty></div> : (
                    <Table head={[{ label: 'Cập nhật' }, { label: 'Ngày nhận' }, { label: 'Xưởng' }, { label: 'Số ô', right: true }, { label: 'Trạng thái' }, { label: '', right: true }]}>
                      {list.data.map((d) => <tr key={d.id}><Td>{fmtDateTime(d.updated_at)}</Td><Td>{fmtDate(d.date)}</Td><Td>{d.supplier || '—'}</Td><Td right>{d.rows}</Td>
                        <Td>{d.state === 'confirmed' ? <Badge tone="green">Đã ghi nhận {fmtNum(d.received)} sp</Badge> : <Badge tone="amber">Nháp</Badge>}</Td>
                        <Td right><Button size="sm" variant="secondary" onClick={() => open(d.id)}>Mở</Button></Td></tr>)}
                    </Table>
                  ))}
                </Card>
              </>
            )}
            {tab === 'slips' && !perms.receive && <Empty>Cần quyền ghi nhận hàng để lập phiếu. Bạn vẫn xem được "Báo cáo hàng về".</Empty>}
          </>
        )}
      </div>
    </>
  )
}
