import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Badge, Button, Empty, ErrorBox, Field, Modal, Notice, Spinner, Table, Td, ActionMenu } from './ui'
import { DEPARTMENTS, DIRECTION_LABEL, fmtKpi, prevMonth, type CatalogKpi, type Target, type Thresholds } from './bi-model'
import { del, get, post, put } from '../lib/api'

interface Members { members: { user_id: string; email: string; full_name: string }[] }
interface FormState { id?: string; version?: number; department: string; kpi_key: string; direction: 'up' | 'down' | 'range'; target: string; target_max: string; weight: string; owner_user_id: string; note: string }
const blank = (): FormState => ({ department: 'Kinh doanh', kpi_key: '', direction: 'up', target: '', target_max: '', weight: '1', owner_user_id: '', note: '' })

export function TargetsEditor({ open, month, onClose }: { open: boolean; month: string; onClose: () => void }) {
  const qc = useQueryClient()
  const targets = useQuery({ queryKey: ['bi', 'targets', month], queryFn: () => get<Target[]>('/bi/kpi/targets', { month }), enabled: open })
  const catalog = useQuery({ queryKey: ['bi', 'catalog', month], queryFn: () => get<{ kpis: CatalogKpi[] }>('/bi/kpi/catalog', { month }), enabled: open })
  const members = useQuery({ queryKey: ['master', 'members'], queryFn: () => get<Members>('/master/members'), enabled: open })
  const [form, setForm] = useState<FormState>(blank())
  const [deleting, setDeleting] = useState<Target | null>(null)
  useEffect(() => { if (open) setForm(blank()) }, [open, month])

  const kpis = catalog.data?.kpis ?? []
  const picked = kpis.find((k) => k.key === form.kpi_key && k.department === form.department)
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['bi', 'targets'] }); void qc.invalidateQueries({ queryKey: ['bi', 'scorecard'] }) }
  const save = useMutation({ meta: { success: 'Đã lưu mục tiêu KPI.' },
    mutationFn: () => {
      const body = { department: form.department, kpi_key: form.kpi_key.trim(), month, direction: form.direction, target: Number(form.target), weight: Number(form.weight || 1),
        target_max: form.direction === 'range' ? Number(form.target_max) : null, owner_user_id: form.owner_user_id || null, note: form.note, version: form.version }
      return form.id ? put<Target>(`/bi/kpi/targets/${form.id}`, body) : post<Target>('/bi/kpi/targets', body)
    },
    onSuccess: () => { setForm(blank()); refresh() },
  })
  const remove = useMutation({ meta: { success: 'Đã xóa mục tiêu KPI.' }, mutationFn: (id: string) => del(`/bi/kpi/targets/${id}`), onSuccess: () => { setDeleting(null); refresh() } })
  const copy = useMutation({ mutationFn: () => post<{ created: number; skipped_existing: number }>('/bi/kpi/targets/copy', { from_month: prevMonth(month), to_month: month }), onSuccess: refresh })

  const pickKpi = (key: string) => {
    const k = kpis.find((x) => x.key === key && x.department === form.department) ?? kpis.find((x) => x.key === key)
    setForm((f) => ({ ...f, kpi_key: key, department: k?.department ?? f.department, direction: k ? (k.good_direction === 'down' ? 'down' : 'up') : f.direction }))
  }
  const valid = form.kpi_key.trim() && form.target !== '' && Number.isFinite(Number(form.target)) && (form.direction !== 'range' || form.target_max !== '')

  return (
    <Modal open={open} title={`Mục tiêu KPI tháng ${month}`} onClose={onClose} wide>
      <div className="space-y-4">
        <Notice tone="info">
          Mỗi phòng ban có tối đa một mục tiêu cho mỗi chỉ số trong tháng. Với chỉ số theo %, nhập số phần trăm (ví dụ 12,5 nghĩa là 12,5%). Trọng số quyết định mức ảnh hưởng của chỉ số tới điểm phòng ban.
        </Notice>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold">Mục tiêu đã đặt</h3>
          <Button size="sm" variant="secondary" loading={copy.isPending} onClick={() => copy.mutate()}>Sao chép từ tháng {prevMonth(month)}</Button>
        </div>
        {copy.data && <Notice tone="success">Đã sao chép {copy.data.created} mục tiêu{copy.data.skipped_existing ? `, bỏ qua ${copy.data.skipped_existing} mục đã có` : ''}.</Notice>}
        <ErrorBox error={copy.error ?? remove.error} />
        {targets.isLoading ? <Spinner /> : (targets.data?.length ?? 0) === 0 ? <Empty>Chưa có mục tiêu nào cho tháng này.</Empty> : (
          <Table head={[{ label: 'Phòng ban' }, { label: 'Chỉ số' }, { label: 'Kiểu' }, { label: 'Mục tiêu', right: true }, { label: 'Trọng số', right: true }, { label: 'Phụ trách' }, { label: '' }]}>
            {targets.data!.map((t) => {
              const k = kpis.find((x) => x.key === t.kpi_key)
              const unit = k?.unit ?? 'count'
              return (
                <tr key={t.id}>
                  <Td>{t.department}</Td>
                  <Td>{k?.label ?? t.kpi_key}{!k && <span className="ml-1 text-xs text-ink-500">(chưa có số liệu)</span>}</Td>
                  <Td><Badge tone="gray">{DIRECTION_LABEL[t.direction]}</Badge></Td>
                  <Td right>{t.direction === 'range' ? `${fmtKpi(t.target, unit)} – ${fmtKpi(t.target_max, unit)}` : fmtKpi(t.target, unit)}</Td>
                  <Td right>{t.weight}</Td>
                  <Td>{t.owner_name ?? '—'}</Td>
                  <Td className="whitespace-nowrap text-right">
                    <ActionMenu label={`Thao tác với mục tiêu ${t.kpi_key}`} actions={[
                      { label: 'Sửa', icon: Pencil, onSelect: () => setForm({ id: t.id, version: t.version, department: t.department, kpi_key: t.kpi_key, direction: t.direction, target: String(t.target), target_max: t.target_max == null ? '' : String(t.target_max), weight: String(t.weight), owner_user_id: t.owner_user_id ?? '', note: t.note }) },
                      { label: 'Xóa mục tiêu', icon: Trash2, danger: true, onSelect: () => setDeleting(t) },
                    ]} />
                  </Td>
                </tr>
              )
            })}
          </Table>
        )}

        <form className="space-y-3 rounded-lg border border-ink-100 bg-ink-50 p-4" onSubmit={(e) => { e.preventDefault(); if (valid) save.mutate() }} aria-label="Biểu mẫu mục tiêu KPI">
          <h3 className="flex items-center gap-2 text-sm font-semibold"><Plus className="h-4 w-4" />{form.id ? 'Sửa mục tiêu' : 'Thêm mục tiêu'}</h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Phòng ban">
              <select value={form.department} onChange={(e) => setForm({ ...form, department: e.target.value })}>
                {DEPARTMENTS.map((d) => <option key={d}>{d}</option>)}
              </select>
            </Field>
            <Field label="Chỉ số" hint={picked ? `Đơn vị: ${picked.unit} · tốt khi ${picked.good_direction === 'down' ? 'thấp' : 'cao'}` : 'Chọn từ danh sách các chỉ số đang có hoặc nhập mã chỉ số.'}>
              <input list="bi-kpi-list" value={form.kpi_key} onChange={(e) => pickKpi(e.target.value)} placeholder="vd: net_revenue" required />
              <datalist id="bi-kpi-list">{kpis.map((k) => <option key={`${k.department}-${k.key}`} value={k.key}>{k.label} ({k.department})</option>)}</datalist>
            </Field>
            <Field label="Kiểu mục tiêu">
              <select value={form.direction} onChange={(e) => setForm({ ...form, direction: e.target.value as FormState['direction'] })}>
                {Object.entries(DIRECTION_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </Field>
            <Field label={form.direction === 'range' ? 'Giá trị tối thiểu' : form.direction === 'down' ? 'Mức trần' : 'Mục tiêu'}>
              <input type="number" step="any" value={form.target} onChange={(e) => setForm({ ...form, target: e.target.value })} required />
            </Field>
            {form.direction === 'range' && (
              <Field label="Giá trị tối đa"><input type="number" step="any" value={form.target_max} onChange={(e) => setForm({ ...form, target_max: e.target.value })} required /></Field>
            )}
            <Field label="Trọng số" hint="Từ 0,01 đến 100"><input type="number" step="any" min="0.01" max="100" value={form.weight} onChange={(e) => setForm({ ...form, weight: e.target.value })} /></Field>
            <Field label="Người phụ trách (không bắt buộc)">
              <select value={form.owner_user_id} onChange={(e) => setForm({ ...form, owner_user_id: e.target.value })}>
                <option value="">— Chưa gán —</option>
                {members.data?.members.map((m) => <option key={m.user_id} value={m.user_id}>{m.full_name || m.email}</option>)}
              </select>
            </Field>
            <Field label="Ghi chú"><input value={form.note} maxLength={300} onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field>
          </div>
          <ErrorBox error={save.error} />
          <div className="flex gap-2">
            <Button type="submit" disabled={!valid} loading={save.isPending}>{form.id ? 'Lưu thay đổi' : 'Thêm mục tiêu'}</Button>
            {form.id && <Button type="button" variant="secondary" onClick={() => { setForm(blank()); save.reset() }}>Hủy sửa</Button>}
          </div>
        </form>
      </div>

      <Modal open={!!deleting} title="Xóa mục tiêu KPI?" onClose={() => setDeleting(null)}
        footer={<><Button variant="secondary" onClick={() => setDeleting(null)}>Giữ lại</Button><Button variant="danger" loading={remove.isPending} onClick={() => deleting && remove.mutate(deleting.id)}>Xóa mục tiêu</Button></>}>
        <p className="text-sm">Xóa mục tiêu <strong>{deleting?.kpi_key}</strong> của {deleting?.department} tháng {deleting?.month}. Chỉ mục tiêu bị xóa; số liệu thực tế của chỉ số không bị ảnh hưởng. Thao tác được ghi vào Audit log.</p>
      </Modal>
    </Modal>
  )
}

export function ThresholdsModal({ open, onClose, current }: { open: boolean; onClose: () => void; current: Thresholds }) {
  const qc = useQueryClient()
  const [v, setV] = useState({ green_min: String(current.green_min), amber_min: String(current.amber_min), cap: String(current.cap) })
  useEffect(() => { if (open) setV({ green_min: String(current.green_min), amber_min: String(current.amber_min), cap: String(current.cap) }) }, [open, current])
  const save = useMutation({ meta: { success: 'Đã lưu ngưỡng đánh giá KPI.' },
    mutationFn: () => put('/bi/kpi/settings', { green_min: Number(v.green_min), amber_min: Number(v.amber_min), cap: Number(v.cap) }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['bi'] }); onClose() },
  })
  return (
    <Modal open={open} title="Ngưỡng màu và cách tính điểm" onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button loading={save.isPending} onClick={() => save.mutate()}>Lưu ngưỡng</Button></>}>
      <div className="space-y-3">
        <Field label="Xanh (Đạt) từ … %" hint="% đạt mục tiêu tối thiểu để được màu xanh. Mặc định 100."><input type="number" value={v.green_min} onChange={(e) => setV({ ...v, green_min: e.target.value })} /></Field>
        <Field label="Vàng (Gần đạt) từ … %" hint="Dưới ngưỡng này là Đỏ. Mặc định 80."><input type="number" value={v.amber_min} onChange={(e) => setV({ ...v, amber_min: e.target.value })} /></Field>
        <Field label="Mức tối đa khi tính điểm phòng ban (%)" hint="Một chỉ số vượt mục tiêu chỉ được tính tối đa mức này để không bù cho chỉ số yếu. Mặc định 120."><input type="number" value={v.cap} onChange={(e) => setV({ ...v, cap: e.target.value })} /></Field>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}
