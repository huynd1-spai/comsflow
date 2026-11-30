import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2, Power } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, Spinner, Table, Td, ActionMenu } from './ui'
import { del, get, put } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import type { ManualDay } from './tiktok-types'

interface Form {
  date: string; enabled: boolean; source_note: string
  gmv: string; settle: string; cogs: string; ads: string; shirts: string; orders: string; fee_base: string
  inFile: boolean; ads_in_file_total: string
}

const blank = (date: string): Form => ({ date, enabled: true, source_note: '', gmv: '', settle: '', cogs: '', ads: '', shirts: '', orders: '', fee_base: '', inFile: false, ads_in_file_total: '' })
const fromDay = (d: ManualDay): Form => ({
  date: d.date, enabled: d.enabled, source_note: d.source_note, gmv: String(d.gmv), settle: String(d.settle), cogs: String(d.cogs), ads: String(d.ads),
  shirts: String(d.shirts), orders: String(d.orders), fee_base: String(d.fee_base), inFile: d.ads_in_file_total > 0, ads_in_file_total: d.ads_in_file_total > 0 ? String(d.ads_in_file_total) : '',
})
const n = (s: string) => (s.trim() === '' ? 0 : Number(s))
const payload = (f: Form, version?: number) => ({
  date: f.date, enabled: f.enabled, source_note: f.source_note.trim(), gmv: n(f.gmv), settle: n(f.settle), cogs: n(f.cogs), ads: n(f.ads),
  shirts: Math.round(n(f.shirts)), orders: Math.round(n(f.orders)), fee_base: n(f.fee_base), ads_in_file_total: f.inFile ? n(f.ads_in_file_total) : 0,
  version,
})

function validate(f: Form): string[] {
  const e: string[] = []
  if (!/^\d{4}-\d{2}-\d{2}$/.test(f.date)) e.push('Chọn ngày.')
  if (f.source_note.trim().length < 3) e.push('Ghi nguồn số liệu (ít nhất 3 ký tự).')
  for (const [k, label] of [['gmv', 'GMV'], ['cogs', 'Tổng giá vốn'], ['ads', 'ADS'], ['shirts', 'Số áo'], ['orders', 'Số đơn'], ['fee_base', 'Cơ sở phí']] as const) {
    if (f[k].trim() !== '' && (Number.isNaN(Number(f[k])) || Number(f[k]) < 0)) e.push(`${label} phải là số không âm.`)
  }
  if (f.settle.trim() !== '' && Number.isNaN(Number(f.settle))) e.push('Số sẽ quyết toán phải là số.')
  if (f.inFile) {
    if (f.ads_in_file_total.trim() === '' || Number.isNaN(Number(f.ads_in_file_total)) || Number(f.ads_in_file_total) < 0) e.push('Nhập phần ADS đã nằm trong tổng nguồn.')
    else if (Number(f.ads_in_file_total) > n(f.ads)) e.push('Phần ADS đã nằm trong tổng nguồn không được lớn hơn ADS của ngày.')
  }
  return e
}

function NumField({ label, hint, value, onChange, step = 'any', required }: { label: string; hint?: string; value: string; onChange: (v: string) => void; step?: string; required?: boolean }) {
  return <Field label={label} hint={hint}><input type="number" inputMode="decimal" step={step} value={value} required={required} onChange={(e) => onChange(e.target.value)} /></Field>
}

export default function ManualDaysSection({ missing }: { missing: string[] }) {
  const qc = useQueryClient()
  const list = useQuery({ queryKey: ['tiktok', 'manual-days'], queryFn: () => get<ManualDay[]>('/pnl/manual-days') })
  const [form, setForm] = useState<Form | null>(null)
  const [delDay, setDelDay] = useState<ManualDay | null>(null)
  const [touched, setTouched] = useState(false)
  const days = list.data ?? []
  const existing = form ? days.find((d) => d.date === form.date) : undefined
  const refresh = () => { for (const k of ['tiktok', 'overview', 'imports', 'alerts']) void qc.invalidateQueries({ queryKey: [k] }) }

  const save = useMutation({ meta: { success: 'Đã lưu số liệu nhập tay.' },
    mutationFn: (v: { f: Form; version?: number }) => put<ManualDay>('/pnl/manual-days', payload(v.f, v.version)),
    onSuccess: () => { setForm(null); refresh() },
  })
  const toggle = useMutation({ meta: { success: 'Đã cập nhật ngày nhập tay.' },
    mutationFn: (d: ManualDay) => put<ManualDay>('/pnl/manual-days', { ...d, enabled: !d.enabled }),
    onSuccess: refresh,
  })
  const remove = useMutation({ meta: { success: 'Đã xóa số liệu nhập tay của ngày.' },
    mutationFn: (d: ManualDay) => del(`/pnl/manual-days/${d.date}`),
    onSuccess: () => { setDelDay(null); refresh() },
  })

  const open = (f: Form) => { setForm(f); setTouched(false); save.reset() }
  const errors = form ? validate(form) : []
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((p) => (p ? { ...p, [k]: v } : p))

  return (
    <>
      <Card title="Bù ngày thiếu (nhập tay)" actions={<Button size="sm" onClick={() => open(blank(missing[0] ?? ''))}><Plus className="h-4 w-4" />Thêm ngày</Button>}>
        <div className="space-y-4">
          <Notice tone="warning">
            Bản nhập tay đang bật <b>thay toàn bộ dữ liệu tự động của chính ngày đó</b>; file gốc vẫn được giữ và dữ liệu tự động trở lại khi bạn tắt hoặc xóa bản nhập tay. Mỗi ngày chỉ có một bản nhập tay.
          </Notice>
          <div>
            <div className="mb-1 text-sm font-medium">Ngày thiếu dữ liệu trong kỳ đang chọn</div>
            {missing.length === 0 ? <div className="text-sm text-ink-500">Không có ngày nào thiếu.</div> : (
              <ul className="flex flex-wrap gap-2" aria-label="Ngày thiếu">
                {missing.map((d) => (
                  <li key={d}><button type="button" onClick={() => open(blank(d))} className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2 py-1 text-xs font-medium text-amber-900 hover:bg-amber-100" aria-label={`Bù ngày ${fmtDate(d)}`}>
                    {fmtDate(d)} <Plus className="h-3 w-3" /></button></li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <div className="mb-1 text-sm font-medium">Các ngày đã nhập tay</div>
            {list.isLoading && <Spinner />}
            <ErrorBox error={list.error} onRetry={() => list.refetch()} />
            <ErrorBox error={toggle.error} />
            {list.data && days.length === 0 && <Empty>Chưa có ngày nhập tay nào.</Empty>}
            {days.length > 0 && (
              <div className="rounded-lg border border-ink-100">
                <Table head={[{ label: 'Ngày' }, { label: 'Trạng thái' }, { label: 'GMV', right: true }, { label: 'Quyết toán', right: true }, { label: 'Giá vốn (tổng)', right: true }, { label: 'ADS', right: true }, { label: 'Nguồn' }, { label: '' }]}>
                  {days.map((d) => (
                    <tr key={d.date} className={d.enabled ? '' : 'text-ink-500'}>
                      <Td className="whitespace-nowrap font-medium">{fmtDate(d.date)}</Td>
                      <Td>{d.enabled ? <Badge tone="amber">Đang bật</Badge> : <Badge tone="gray">Đã tắt</Badge>}</Td>
                      <Td right>{fmtNum(d.gmv)}</Td><Td right>{fmtNum(d.settle)}</Td><Td right>{fmtNum(d.cogs)}</Td><Td right>{fmtNum(d.ads)}</Td>
                      <Td className="max-w-[14rem] break-words">{d.source_note}</Td>
                      <Td className="whitespace-nowrap">
                        <ActionMenu label={`Thao tác với ngày ${fmtDate(d.date)}`} actions={[
                          { label: 'Sửa', icon: Pencil, onSelect: () => open(fromDay(d)) },
                          { label: d.enabled ? 'Tắt, không tính vào P&L' : 'Bật, tính vào P&L', icon: Power, disabled: toggle.isPending, onSelect: () => toggle.mutate(d) },
                          { label: 'Xóa số liệu', icon: Trash2, danger: true, onSelect: () => { setDelDay(d); remove.reset() } },
                        ]} />
                      </Td>
                    </tr>
                  ))}
                </Table>
              </div>
            )}
          </div>
        </div>
      </Card>

      <Modal open={!!form} wide onClose={() => setForm(null)} title={existing ? `Sửa ngày nhập tay ${fmtDate(form?.date)}` : 'Nhập tay ngày thiếu'}
        footer={<><Button variant="ghost" onClick={() => setForm(null)}>Hủy</Button>
          <Button loading={save.isPending} onClick={() => { setTouched(true); if (form && errors.length === 0) save.mutate({ f: form, version: existing?.version }) }}>Lưu</Button></>}>
        {form && (
          <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); setTouched(true); if (errors.length === 0) save.mutate({ f: form, version: existing?.version }) }}>
            <Notice tone="warning">Bản nhập tay đang bật thay toàn bộ dữ liệu tự động của chính ngày đó; file gốc vẫn được giữ.</Notice>
            {existing && <Notice tone="info">Ngày này đã có bản nhập tay (phiên bản {existing.version}); lưu sẽ cập nhật bản đó.</Notice>}
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Ngày"><input type="date" value={form.date} required onChange={(e) => set('date', e.target.value)} /></Field>
              <label className="flex items-center gap-2 self-end pb-2 text-sm"><input type="checkbox" checked={form.enabled} onChange={(e) => set('enabled', e.target.checked)} />Bật (thay dữ liệu tự động của ngày này)</label>
            </div>
            <Field label="Nguồn số liệu (bắt buộc)" hint="Ví dụ: Báo cáo Seller Center xuất ngày 12/10, ảnh chụp màn hình…">
              <input value={form.source_note} required minLength={3} onChange={(e) => set('source_note', e.target.value)} />
            </Field>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <NumField label="GMV (₫)" value={form.gmv} onChange={(v) => set('gmv', v)} />
              <NumField label="Sẽ quyết toán (₫)" value={form.settle} onChange={(v) => set('settle', v)} />
              <NumField label="Giá vốn (₫)" value={form.cogs} onChange={(v) => set('cogs', v)} hint="TỔNG giá vốn của ngày, không phải đơn giá một áo." />
              <NumField label="ADS của ngày (₫)" value={form.ads} onChange={(v) => set('ads', v)} />
              <NumField label="Số áo" value={form.shirts} onChange={(v) => set('shirts', v)} step="1" />
              <NumField label="Số đơn" value={form.orders} onChange={(v) => set('orders', v)} step="1" />
              <NumField label="Cơ sở phí tính TNDN (₫)" value={form.fee_base} onChange={(v) => set('fee_base', v)} hint="Tổng phí sàn/giao dịch/vận chuyển của ngày." />
            </div>
            <div className="rounded-lg border border-ink-100 bg-ink-50 p-3">
              <label className="flex items-start gap-2 text-sm font-medium"><input type="checkbox" className="mt-1" checked={form.inFile} onChange={(e) => { set('inFile', e.target.checked); if (e.target.checked && !form.ads_in_file_total) set('ads_in_file_total', form.ads) }} />ADS nhập tay đã nằm trong tổng nguồn</label>
              <p className="mt-1 text-xs text-ink-500">Bật khi số ADS của ngày này đã được tính trong báo cáo ADS đã nhập (tổng ADS của kỳ). Hệ thống sẽ trừ phần này khỏi quỹ ADS chia cho các ngày tự động để không bị trừ ADS hai lần. Không bật nếu ADS của ngày là khoản riêng ngoài báo cáo ADS.</p>
              {form.inFile && <div className="mt-2 max-w-xs"><NumField label="Phần ADS đã nằm trong tổng nguồn (₫)" value={form.ads_in_file_total} onChange={(v) => set('ads_in_file_total', v)} /></div>}
            </div>
            {touched && errors.length > 0 && <Notice tone="danger"><ul className="list-disc pl-4">{errors.map((x) => <li key={x}>{x}</li>)}</ul></Notice>}
            <ErrorBox error={save.error} />
            <button type="submit" className="hidden" aria-hidden tabIndex={-1} />
          </form>
        )}
      </Modal>

      <Modal open={!!delDay} onClose={() => setDelDay(null)} title="Xóa ngày nhập tay"
        footer={<><Button variant="ghost" onClick={() => setDelDay(null)}>Hủy</Button><Button variant="danger" loading={remove.isPending} onClick={() => delDay && remove.mutate(delDay)}>Xóa</Button></>}>
        {delDay && (
          <div className="space-y-2 text-sm">
            <p>Xóa bản nhập tay ngày <b>{fmtDate(delDay.date)}</b>? Nếu ngày này có dữ liệu tự động từ file, số liệu tự động sẽ được dùng lại; nếu không, ngày sẽ trở thành ngày thiếu.</p>
            <ErrorBox error={remove.error} />
          </div>
        )}
      </Modal>
    </>
  )
}
