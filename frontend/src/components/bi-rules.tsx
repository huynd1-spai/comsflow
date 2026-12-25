import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2, Power } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Empty, ErrorBox, Field, Modal, Notice, Table, Td, ActionMenu } from './ui'
import { fmtKpi, type CatalogKpi, type Rule, type RuleResult } from './bi-model'
import { currentMonth } from './bi-model'
import { del, get, post, put } from '../lib/api'

interface Form { id?: string; version?: number; name: string; kpi_key: string; mode: 'change_pct' | 'absolute'; operator: 'lt' | 'gt'; warn: string; danger: string; enabled: boolean; note: string }
const blank = (): Form => ({ name: '', kpi_key: '', mode: 'change_pct', operator: 'lt', warn: '', danger: '', enabled: true, note: '' })

const STATE: Record<RuleResult['state'], { label: string; tone: 'green' | 'amber' | 'red' | 'gray' }> = {
  ok: { label: 'Bình thường', tone: 'green' }, warn: { label: 'Cảnh báo', tone: 'amber' }, danger: { label: 'Nghiêm trọng', tone: 'red' },
  skipped: { label: 'Chưa đánh giá được', tone: 'gray' }, disabled: { label: 'Đang tắt', tone: 'gray' },
}

function describe(r: Rule): string {
  const op = r.operator === 'lt' ? 'thấp hơn' : 'cao hơn'
  const unit = r.mode === 'change_pct' ? '%' : ''
  const what = r.mode === 'change_pct' ? 'thay đổi so với kỳ trước' : 'giá trị'
  const parts = [r.warn_threshold != null ? `cảnh báo khi ${what} ${op} ${r.warn_threshold}${unit}` : '', r.danger_threshold != null ? `nghiêm trọng khi ${op} ${r.danger_threshold}${unit}` : ''].filter(Boolean)
  return parts.join('; ')
}

export function RulesPanel({ rules: results, canWrite }: { rules: RuleResult[]; canWrite: boolean }) {
  const qc = useQueryClient()
  const rules = useQuery({ queryKey: ['bi', 'rules'], queryFn: () => get<Rule[]>('/bi/alerts/rules') })
  const catalog = useQuery({ queryKey: ['bi', 'catalog', currentMonth()], queryFn: () => get<{ kpis: CatalogKpi[] }>('/bi/kpi/catalog', { month: currentMonth() }), enabled: canWrite })
  const [form, setForm] = useState<Form | null>(null)
  const [deleting, setDeleting] = useState<Rule | null>(null)
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['bi'] }) }
  const num = (s: string) => (s.trim() === '' ? null : Number(s))
  const save = useMutation({ meta: { success: 'Đã lưu quy tắc cảnh báo.' },
    mutationFn: (f: Form) => {
      const body = { name: f.name, kpi_key: f.kpi_key.trim(), mode: f.mode, operator: f.operator, warn_threshold: num(f.warn), danger_threshold: num(f.danger), enabled: f.enabled, note: f.note, version: f.version }
      return f.id ? put<Rule>(`/bi/alerts/rules/${f.id}`, body) : post<Rule>('/bi/alerts/rules', body)
    },
    onSuccess: () => { setForm(null); refresh() },
  })
  const toggle = useMutation({ meta: { success: 'Đã đổi trạng thái quy tắc.' },
    mutationFn: (r: Rule) => put<Rule>(`/bi/alerts/rules/${r.id}`, { name: r.name, kpi_key: r.kpi_key, mode: r.mode, operator: r.operator, warn_threshold: r.warn_threshold, danger_threshold: r.danger_threshold, enabled: !r.enabled, note: r.note, version: r.version }),
    onSuccess: refresh,
  })
  const remove = useMutation({ meta: { success: 'Đã xóa quy tắc cảnh báo.' }, mutationFn: (id: string) => del(`/bi/alerts/rules/${id}`), onSuccess: () => { setDeleting(null); refresh() } })
  const result = (id: string) => results.find((x) => x.rule_id === id)
  const kpis = catalog.data?.kpis ?? []

  const f = form
  const valid = !!f && f.name.trim() && f.kpi_key.trim() && (f.warn.trim() !== '' || f.danger.trim() !== '')

  return (
    <div className="space-y-4">
      <Notice tone="info">
        Quy tắc so sánh một chỉ số với kỳ trước (cùng độ dài) hoặc với ngưỡng cố định và tự tạo cảnh báo khi vi phạm. Quy tắc được đánh giá mỗi lần mở trang, không chạy ngầm và không gửi thông báo ra ngoài.
      </Notice>
      {canWrite && <div><Button onClick={() => setForm(blank())}><Plus className="h-4 w-4" />Thêm quy tắc</Button></div>}
      <ErrorBox error={toggle.error ?? remove.error} />
      {rules.isLoading ? null : (rules.data?.length ?? 0) === 0 ? <Empty>Chưa có quy tắc nào.</Empty> : (
        <Table head={[{ label: 'Quy tắc' }, { label: 'Chỉ số' }, { label: 'Điều kiện' }, { label: 'Hiện tại' }, { label: 'Trạng thái' }, { label: '' }]}>
          {rules.data!.map((r) => {
            const res = result(r.id)
            const k = kpis.find((x) => x.key === r.kpi_key)
            const st = STATE[res?.state ?? (r.enabled ? 'skipped' : 'disabled')]
            return (
              <tr key={r.id}>
                <Td><div className="font-medium">{r.name}</div>{r.note && <div className="text-xs text-ink-500">{r.note}</div>}</Td>
                <Td>{k?.label ?? r.kpi_key}</Td>
                <Td className="text-xs">{describe(r)}</Td>
                <Td className="text-xs">
                  {res && res.value != null ? <>Giá trị {fmtKpi(res.value, res.unit ?? '')}{res.x != null && r.mode === 'change_pct' && <> · {res.x.toLocaleString('vi-VN', { maximumFractionDigits: 1 })}% so với kỳ trước</>}</> : <span className="text-ink-500">{res?.reason ?? '—'}</span>}
                </Td>
                <Td><Badge tone={st.tone}>{st.label}</Badge>{res?.state === 'skipped' && res.reason && res.value != null && <div className="mt-0.5 text-xs text-ink-500">{res.reason}</div>}</Td>
                <Td className="whitespace-nowrap text-right">
                  {canWrite && (
                    <>
                      <ActionMenu label={`Thao tác với quy tắc ${r.name}`} actions={[
                        { label: r.enabled ? 'Tắt quy tắc' : 'Bật quy tắc', icon: Power, disabled: toggle.isPending, onSelect: () => toggle.mutate(r) },
                        { label: 'Sửa', icon: Pencil, onSelect: () => setForm({ id: r.id, version: r.version, name: r.name, kpi_key: r.kpi_key, mode: r.mode, operator: r.operator, warn: r.warn_threshold == null ? '' : String(r.warn_threshold), danger: r.danger_threshold == null ? '' : String(r.danger_threshold), enabled: r.enabled, note: r.note }) },
                        { label: 'Xóa quy tắc', icon: Trash2, danger: true, onSelect: () => setDeleting(r) },
                      ]} />
                    </>
                  )}
                </Td>
              </tr>
            )
          })}
        </Table>
      )}

      <Modal open={!!f} title={f?.id ? 'Sửa quy tắc cảnh báo' : 'Thêm quy tắc cảnh báo'} onClose={() => { setForm(null); save.reset() }}
        footer={<><Button variant="secondary" onClick={() => { setForm(null); save.reset() }}>Hủy</Button><Button disabled={!valid} loading={save.isPending} onClick={() => f && save.mutate(f)}>Lưu quy tắc</Button></>}>
        {f && (
          <div className="space-y-3">
            <Field label="Tên quy tắc"><input value={f.name} maxLength={150} onChange={(e) => setForm({ ...f, name: e.target.value })} placeholder="vd: Doanh thu giảm mạnh" /></Field>
            <Field label="Chỉ số" hint="Chọn từ danh sách hoặc nhập mã chỉ số.">
              <input list="bi-rule-kpis" value={f.kpi_key} onChange={(e) => setForm({ ...f, kpi_key: e.target.value })} />
              <datalist id="bi-rule-kpis">{kpis.map((k) => <option key={`${k.department}-${k.key}`} value={k.key}>{k.label} ({k.department})</option>)}</datalist>
            </Field>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="So sánh">
                <select value={f.mode} onChange={(e) => setForm({ ...f, mode: e.target.value as Form['mode'] })}>
                  <option value="change_pct">% thay đổi so với kỳ trước</option><option value="absolute">Giá trị tuyệt đối</option>
                </select>
              </Field>
              <Field label="Cảnh báo khi">
                <select value={f.operator} onChange={(e) => setForm({ ...f, operator: e.target.value as Form['operator'] })}>
                  <option value="lt">Nhỏ hơn ngưỡng</option><option value="gt">Lớn hơn ngưỡng</option>
                </select>
              </Field>
              <Field label={`Ngưỡng cảnh báo${f.mode === 'change_pct' ? ' (%)' : ''}`} hint={f.mode === 'change_pct' ? 'Giảm 15% nhập -15.' : undefined}>
                <input type="number" step="any" value={f.warn} onChange={(e) => setForm({ ...f, warn: e.target.value })} />
              </Field>
              <Field label={`Ngưỡng nghiêm trọng${f.mode === 'change_pct' ? ' (%)' : ''}`} hint={`Phải ${f.operator === 'lt' ? 'nhỏ hơn hoặc bằng' : 'lớn hơn hoặc bằng'} ngưỡng cảnh báo.`}>
                <input type="number" step="any" value={f.danger} onChange={(e) => setForm({ ...f, danger: e.target.value })} />
              </Field>
            </div>
            <Field label="Ghi chú"><input value={f.note} maxLength={300} onChange={(e) => setForm({ ...f, note: e.target.value })} /></Field>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.enabled} onChange={(e) => setForm({ ...f, enabled: e.target.checked })} />Đang bật</label>
            <ErrorBox error={save.error} />
          </div>
        )}
      </Modal>

      <Modal open={!!deleting} title="Xóa quy tắc?" onClose={() => setDeleting(null)}
        footer={<><Button variant="secondary" onClick={() => setDeleting(null)}>Giữ lại</Button><Button variant="danger" loading={remove.isPending} onClick={() => deleting && remove.mutate(deleting.id)}>Xóa quy tắc</Button></>}>
        <p className="text-sm">Xóa quy tắc “{deleting?.name}”. Cảnh báo do quy tắc này tạo sẽ không còn xuất hiện; lịch sử xác nhận cảnh báo vẫn được giữ. Bạn có thể tắt quy tắc thay vì xóa.</p>
      </Modal>
    </div>
  )
}
