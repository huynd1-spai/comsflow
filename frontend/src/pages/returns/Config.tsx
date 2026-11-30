import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Card, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { useReturnsAccess, useReturnsConfig } from '../../components/returns-parts'
import { SIDE_NAME, labelOf, type Condition, type Disposition, type Reason } from '../../components/returns-model'
import { post, put } from '../../lib/api'

const slug = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 40)
const EMPTY_R: Omit<Reason, 'id' | 'version'> = { code: '', label: '', side: 'customer', active: true, sort_order: 0 }

export default function ReturnsConfig() {
  const { canManage } = useReturnsAccess()
  const qc = useQueryClient()
  const cfg = useReturnsConfig()
  const [cond, setCond] = useState<Condition | null>(null)
  const [reason, setReason] = useState<(Partial<Reason> & typeof EMPTY_R) | null>(null)
  const done = () => { setCond(null); setReason(null); void qc.invalidateQueries({ queryKey: ['returns'] }) }
  const saveCond = useMutation({ meta: { success: 'Đã lưu tình trạng.' }, mutationFn: (c: Condition) => put(`/returns/config/conditions/${c.id}`, c), onSuccess: done })
  const saveReason = useMutation({ meta: { success: 'Đã lưu lý do hoàn.' },
    mutationFn: (r: Partial<Reason> & typeof EMPTY_R) => (r.id ? put(`/returns/config/reasons/${r.id}`, r) : post('/returns/config/reasons', r)), onSuccess: done,
  })
  const d = cfg.data
  return (
    <>
      <PageHeader title="Cấu hình tình trạng" subtitle="Tình trạng kiểm hàng (danh mục cố định theo quy trình kho) và lý do hoàn / hủy." />
      {!canManage && <div className="mb-4"><Notice tone="info">Bạn chỉ có quyền xem. Chỉ Quản lý trở lên được chỉnh cấu hình này.</Notice></div>}
      {cfg.isLoading ? <Spinner /> : cfg.error ? <ErrorBox error={cfg.error} onRetry={() => cfg.refetch()} /> : d && (
        <div className="space-y-6">
          <Card title="Tình trạng kiểm hàng" padded={false}>
            <Table head={[{ label: 'Tên' }, { label: 'Mã' }, { label: 'Nhập lại kho' }, { label: 'Hướng xử lý mặc định' }, { label: '' }]}>
              {d.conditions.map((c) => (
                <tr key={c.id}>
                  <Td className="font-medium">{c.label}</Td><Td className="font-mono text-xs">{c.code}</Td>
                  <Td>{c.restockable ? <Badge tone="green">Được nhập kho</Badge> : <Badge tone="gray">Không</Badge>}</Td>
                  <Td>{labelOf(d.dispositions, c.default_disposition)}</Td>
                  <Td right>{canManage && <Button size="sm" variant="ghost" aria-label={`Sửa ${c.label}`} onClick={() => { saveCond.reset(); setCond(c) }}><Pencil className="h-4 w-4" /></Button>}</Td>
                </tr>
              ))}
            </Table>
          </Card>
          <Card title="Lý do hoàn / hủy" padded={false} actions={canManage && <Button size="sm" onClick={() => setReason({ ...EMPTY_R, sort_order: d.reasons.length + 1 })}><Plus className="h-4 w-4" />Thêm lý do</Button>}>
            <Table head={[{ label: 'Tên' }, { label: 'Mã' }, { label: 'Bên chịu trách nhiệm' }, { label: 'Thứ tự', right: true }, { label: 'Trạng thái' }, { label: '' }]}>
              {d.reasons.map((r) => (
                <tr key={r.id} className={r.active ? '' : 'text-ink-500'}>
                  <Td className="font-medium">{r.label}</Td><Td className="font-mono text-xs">{r.code}</Td><Td><Badge tone={r.side === 'carrier' ? 'amber' : r.side === 'seller' ? 'blue' : 'gray'}>{SIDE_NAME[r.side]}</Badge></Td>
                  <Td right>{r.sort_order}</Td><Td>{r.active ? <Badge tone="green">Đang dùng</Badge> : <Badge tone="gray">Ngừng dùng</Badge>}</Td>
                  <Td right>{canManage && <Button size="sm" variant="ghost" aria-label={`Sửa ${r.label}`} onClick={() => setReason(r)}><Pencil className="h-4 w-4" /></Button>}</Td>
                </tr>
              ))}
            </Table>
          </Card>
          <Notice tone="info">Không có thao tác xóa: lý do đã dùng trong hồ sơ cũ chỉ được “ngừng dùng”. Đổi cấu hình “được nhập lại kho” chỉ ảnh hưởng thao tác từ nay về sau.</Notice>
        </div>
      )}

      <Modal open={!!cond} title="Sửa tình trạng" onClose={() => setCond(null)}
        footer={<><Button variant="secondary" onClick={() => setCond(null)}>Hủy</Button><Button loading={saveCond.isPending} disabled={!cond?.label.trim()} onClick={() => cond && saveCond.mutate(cond)}>Lưu</Button></>}>
        {cond && (
          <div className="space-y-3">
            <Field label="Tên hiển thị"><input autoFocus value={cond.label} onChange={(e) => setCond({ ...cond, label: e.target.value })} /></Field>
            <Field label="Hướng xử lý mặc định">
              <select value={cond.default_disposition} onChange={(e) => setCond({ ...cond, default_disposition: e.target.value as Disposition })}>
                {(d?.dispositions ?? []).map((o) => <option key={o.value} value={o.value} disabled={o.value === 'restock' && !cond.restockable}>{o.label}</option>)}
              </select>
            </Field>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={cond.restockable} onChange={(e) => setCond({ ...cond, restockable: e.target.checked, default_disposition: !e.target.checked && cond.default_disposition === 'restock' ? 'pending' : cond.default_disposition })} />Hàng ở tình trạng này được nhập lại kho bán</label>
            <ErrorBox error={saveCond.error} />
          </div>
        )}
      </Modal>

      <Modal open={!!reason} title={reason?.id ? 'Sửa lý do' : 'Thêm lý do'} onClose={() => { setReason(null); saveReason.reset() }}
        footer={<><Button variant="secondary" onClick={() => setReason(null)}>Hủy</Button><Button loading={saveReason.isPending} disabled={!reason?.label.trim() || !reason?.code.trim()} onClick={() => reason && saveReason.mutate(reason)}>Lưu</Button></>}>
        {reason && (
          <div className="space-y-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="Tên hiển thị"><input autoFocus value={reason.label} onChange={(e) => setReason({ ...reason, label: e.target.value, code: reason.id ? reason.code : slug(e.target.value) })} /></Field>
              <Field label="Mã"><input value={reason.code} onChange={(e) => setReason({ ...reason, code: e.target.value })} /></Field>
              <Field label="Bên chịu trách nhiệm"><select value={reason.side} onChange={(e) => setReason({ ...reason, side: e.target.value as Reason['side'] })}>{Object.entries(SIDE_NAME).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
              <Field label="Thứ tự"><input type="number" value={reason.sort_order} onChange={(e) => setReason({ ...reason, sort_order: Number(e.target.value) || 0 })} /></Field>
            </div>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={reason.active} onChange={(e) => setReason({ ...reason, active: e.target.checked })} />Đang sử dụng</label>
            <ErrorBox error={saveReason.error} />
          </div>
        )}
      </Modal>
    </>
  )
}
