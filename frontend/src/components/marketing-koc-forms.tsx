import { useMutation, useQuery } from '@tanstack/react-query'
import { Download, FileUp } from 'lucide-react'
import { useId, useState } from 'react'
import { get, post, put, upload } from '../lib/api'
import { fmtNum } from '../lib/format'
import { onlyDigits } from './marketing-model'
import { CHANNEL_FIELDS, CRM_STATUSES, SOURCE_LABEL, downloadFile, type ChannelKey, type KocProfile } from './marketing-ref-model'
import { usePartnerList } from './marketing-ui'
import { Badge, Button, ErrorBox, Field, Modal, Notice, Table, Td } from './ui'

/** '' means "not entered" (sent as null), which is different from 0. */
const numOrNull = (s: string): number | null => (s.trim() === '' ? null : Number(onlyDigits(s)))
const str = (n: number | null | undefined) => (n == null ? '' : String(n))

function OptionalNumber({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label className="field block"><span>{label}</span>
      <input inputMode="numeric" value={value} maxLength={16} onChange={(e) => onChange(onlyDigits(e.target.value))} aria-label={label} />
      <small className="mt-1 block text-xs text-ink-500 num">{value === '' ? 'Chưa nhập' : fmtNum(Number(value))}</small>
    </label>
  )
}

// ---------------------------------------------------------------- profile form
export function KocProfileModal({ koc, onClose, onSaved }: { koc: KocProfile | null; onClose: () => void; onSaved: (k: KocProfile) => void }) {
  const id = useId()
  const agencies = usePartnerList('agency')
  const [f, setF] = useState({
    name: koc?.name ?? '', username: koc?.username ?? '', source_type: koc?.source_type ?? 'SHOP', agency: koc?.agency_partner_id ?? '', owner_name: koc?.owner_name ?? '',
    crm_status: koc?.crm_status || 'Mới', followers: str(koc?.followers), phone: koc?.phone ?? '', email: koc?.email ?? '', city: koc?.city ?? '', contact_name: koc?.contact_name ?? '',
    tiktok_url: koc?.tiktok_url ?? '', notes: koc?.notes ?? '', status: koc?.status ?? 'active', as_of: koc?.channel_metrics_as_of ?? '', source_url: koc?.channel_metrics_source_url ?? '',
  })
  const [channel, setChannel] = useState<Record<ChannelKey, string>>(() => Object.fromEntries(CHANNEL_FIELDS.map(([k]) => [k, str(koc?.[k])])) as Record<ChannelKey, string>)
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }))
  const save = useMutation({ meta: { success: 'Đã lưu hồ sơ KOC.' },
    mutationFn: () => {
      const body = {
        name: f.name, username: f.username, source_type: f.source_type, agency_partner_id: f.source_type === 'AGENCY' ? f.agency || null : null, owner_name: f.owner_name,
        crm_status: f.crm_status, followers: numOrNull(f.followers), phone: f.phone, email: f.email, city: f.city, contact_name: f.contact_name, tiktok_url: f.tiktok_url.trim(),
        notes: f.notes, status: f.status, channel_metrics_as_of: f.as_of || null, channel_metrics_source_url: f.source_url.trim(), version: koc?.version ?? 0,
        ...Object.fromEntries(CHANNEL_FIELDS.map(([k]) => [k, numOrNull(channel[k])])),
      }
      return koc ? put<KocProfile>(`/marketing/koc-profiles/${koc.id}`, body) : post<KocProfile>('/marketing/koc-profiles', body)
    },
    onSuccess: onSaved,
  })
  return (
    <Modal open wide title={koc ? `Sửa hồ sơ ${koc.name}` : 'Thêm KOC'} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending}>Lưu hồ sơ</Button></>)}>
      <form id={id} onSubmit={(e) => { e.preventDefault(); save.mutate() }} className="space-y-5">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Tên KOC *"><input value={f.name} onChange={(e) => set('name', e.target.value)} required maxLength={200} autoFocus /></Field>
          <Field label="TikTok username *" hint="Có thể dán @ten hoặc link kênh; duy nhất trong toàn bộ KOC, kể cả tài khoản phụ."><input value={f.username} onChange={(e) => set('username', e.target.value)} required autoComplete="off" /></Field>
          <Field label="Nguồn booking"><select value={f.source_type} onChange={(e) => set('source_type', e.target.value)}>{(['SHOP', 'AGENCY', 'ORGANIC'] as const).map((s) => <option key={s} value={s}>{SOURCE_LABEL[s]}</option>)}</select></Field>
          <Field label={f.source_type === 'AGENCY' ? 'Agency *' : 'Agency'}>
            <select value={f.source_type === 'AGENCY' ? f.agency : ''} onChange={(e) => set('agency', e.target.value)} disabled={f.source_type !== 'AGENCY'} required={f.source_type === 'AGENCY'}>
              <option value="">— Chọn agency —</option>{(agencies.data ?? []).filter((a) => a.status === 'active' || a.id === f.agency).map((a) => <option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
            </select>
          </Field>
          <Field label="Nhân viên phụ trách"><input value={f.owner_name} onChange={(e) => set('owner_name', e.target.value)} maxLength={120} /></Field>
          <Field label="Trạng thái KOC"><select value={f.crm_status} onChange={(e) => set('crm_status', e.target.value)}>{CRM_STATUSES.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <OptionalNumber label="Followers" value={f.followers} onChange={(v) => set('followers', v)} />
          <Field label="Số điện thoại"><input value={f.phone} onChange={(e) => set('phone', e.target.value)} maxLength={40} /></Field>
          <Field label="Email"><input type="email" value={f.email} onChange={(e) => set('email', e.target.value)} /></Field>
          <Field label="Tỉnh / Thành"><input value={f.city} onChange={(e) => set('city', e.target.value)} maxLength={100} /></Field>
          <Field label="Người liên hệ"><input value={f.contact_name} onChange={(e) => set('contact_name', e.target.value)} maxLength={180} /></Field>
          <Field label="Link TikTok"><input value={f.tiktok_url} onChange={(e) => set('tiktok_url', e.target.value)} placeholder="https://www.tiktok.com/@..." /></Field>
          {koc && <Field label="Hồ sơ"><select value={f.status} onChange={(e) => set('status', e.target.value)}><option value="active">Đang dùng</option><option value="inactive">Lưu trữ (ngừng dùng)</option></select></Field>}
        </div>
        <Field label="Ghi chú"><textarea rows={2} value={f.notes} onChange={(e) => set('notes', e.target.value)} /></Field>
        <fieldset className="space-y-3 rounded-lg border border-amber-200 bg-amber-50/40 p-3">
          <legend className="px-1 text-sm font-semibold text-ink-800">Doanh số toàn kênh 30 ngày · NHẬP TAY</legend>
          <p className="text-xs text-ink-500">Số của <strong>toàn bộ kênh KOC</strong> (mọi shop), không phải GMV bán cho shop mình. GMV bán cho shop lấy riêng từ báo cáo Creator List. Để trống chỉ số chưa có.</p>
          <div className="grid gap-3 sm:grid-cols-3">
            {CHANNEL_FIELDS.map(([k, label]) => <OptionalNumber key={k} label={label} value={channel[k]} onChange={(v) => setChannel((s) => ({ ...s, [k]: v }))} />)}
            <Field label="Ngày chốt số liệu" hint="Bắt buộc khi có số. Kỳ = 30 ngày tính đến ngày này."><input type="date" value={f.as_of} onChange={(e) => set('as_of', e.target.value)} /></Field>
          </div>
          <Field label="Link minh chứng (https://)"><input value={f.source_url} onChange={(e) => set('source_url', e.target.value)} placeholder="https://..." /></Field>
        </fieldset>
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

// ---------------------------------------------------------------- bulk edit
export function BulkEditModal({ targets, onClose, onDone }: { targets: { id: string; version: number }[]; onClose: () => void; onDone: (n: number) => void }) {
  const agencies = usePartnerList('agency')
  const [use, setUse] = useState({ source_type: false, agency_partner_id: false, owner_name: false, crm_status: false })
  const [v, setV] = useState({ source_type: 'SHOP', agency_partner_id: '', owner_name: '', crm_status: 'Đang hợp tác' })
  const save = useMutation({
    mutationFn: () => {
      const patch: Record<string, string | null> = {}
      for (const k of Object.keys(use) as (keyof typeof use)[]) if (use[k]) patch[k] = k === 'agency_partner_id' ? v[k] || null : v[k]
      return post<{ updated: number }>('/marketing/koc-hub/bulk', { targets, patch })
    },
    onSuccess: (r) => onDone(r.updated),
  })
  const row = (key: keyof typeof use, label: string, control: (disabled: boolean) => React.ReactNode) => (
    <div className="grid items-center gap-2 sm:grid-cols-[14rem_1fr]">
      <label className="flex items-center gap-2 text-sm font-medium"><input type="checkbox" checked={use[key]} onChange={(e) => setUse((s) => ({ ...s, [key]: e.target.checked }))} />{label}</label>
      <div className="field">{control(!use[key])}</div>
    </div>
  )
  return (
    <Modal open wide title={`Sửa hàng loạt ${targets.length} KOC`} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button loading={save.isPending} disabled={!Object.values(use).some(Boolean)} onClick={() => save.mutate()}>Cập nhật {targets.length} KOC</Button></>)}>
      <div className="space-y-3">
        <p className="text-sm text-ink-500">Chỉ trường được tích mới thay đổi. Cập nhật tất cả hoặc không cập nhật gì. Booking, đơn mẫu và dữ liệu GMV không bị sửa.</p>
        {row('source_type', 'Nguồn booking', (d) => <select value={v.source_type} disabled={d} onChange={(e) => setV((s) => ({ ...s, source_type: e.target.value }))}>{(['SHOP', 'AGENCY', 'ORGANIC'] as const).map((x) => <option key={x} value={x}>{SOURCE_LABEL[x]}</option>)}</select>)}
        {row('agency_partner_id', 'Agency', (d) => <select value={v.agency_partner_id} disabled={d} onChange={(e) => setV((s) => ({ ...s, agency_partner_id: e.target.value }))}><option value="">Xóa gán Agency</option>{(agencies.data ?? []).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select>)}
        {row('owner_name', 'Nhân viên phụ trách', (d) => <input value={v.owner_name} disabled={d} maxLength={120} placeholder="Để trống = bỏ phân công" onChange={(e) => setV((s) => ({ ...s, owner_name: e.target.value }))} />)}
        {row('crm_status', 'Trạng thái', (d) => <select value={v.crm_status} disabled={d} onChange={(e) => setV((s) => ({ ...s, crm_status: e.target.value }))}>{CRM_STATUSES.map((s) => <option key={s}>{s}</option>)}</select>)}
        <Notice tone="info">Chuyển sang Shop hoặc Organic sẽ tự xóa Agency. Chuyển sang Agency booking cần chọn Agency cùng lúc (nếu KOC chưa có).</Notice>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}

// ---------------------------------------------------------------- Excel import
interface ImportItem { row: number; name: string; username: string; status: 'ready' | 'skip' | 'error'; reason: string }
interface KocPlan { filename: string; total: number; ready: number; skip: number; error: number; items: ImportItem[]; can_commit: boolean }
const RESULT = { ready: ['Sẵn sàng', 'green'], skip: ['Bỏ qua', 'amber'], error: ['Lỗi', 'red'] } as const

function downloadIssues(items: ImportItem[]) {
  const cell = (v: unknown) => { const s = String(v ?? ''); return `"${(/^[=+\-@\t\r]/.test(s) ? `'${s}` : s).replace(/"/g, '""')}"` }
  const rows = [['Dòng', 'Tên KOC', 'TikTok username', 'Kết quả', 'Lý do'], ...items.filter((i) => i.status !== 'ready').map((i) => [i.row, i.name, i.username, RESULT[i.status][0], i.reason])]
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob(['﻿' + rows.map((r) => r.map(cell).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }))
  a.download = 'loi-nhap-koc.csv'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}

export function KocImportModal({ onClose, onDone }: { onClose: () => void; onDone: (msg: string) => void }) {
  const [file, setFile] = useState<File | null>(null)
  const form = () => { const fd = new FormData(); fd.append('file', file!); return fd }
  const preview = useMutation({ mutationFn: () => upload<KocPlan>('/marketing/koc-hub/import/preview', form()) })
  const commit = useMutation({ mutationFn: () => upload<{ created: number; skipped: number }>('/marketing/koc-hub/import/commit', form()), onSuccess: (r) => onDone(`Đã tạo ${r.created} KOC, bỏ qua ${r.skipped} dòng trùng.`) })
  const download = useQuery({ queryKey: ['marketing', 'koc-template'], queryFn: async () => { await downloadFile('/marketing/koc-hub/template', {}, 'mau-nhap-koc.xlsx'); return true }, enabled: false })
  const p = preview.data
  const shown = p ? [...p.items.filter((i) => i.status !== 'ready'), ...p.items.filter((i) => i.status === 'ready')].slice(0, 50) : []
  return (
    <Modal open wide title="Nhập KOC từ Excel" onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Đóng</Button><Button loading={commit.isPending} disabled={!p?.can_commit} onClick={() => commit.mutate()}>Tạo {p?.ready ?? 0} KOC</Button></>)}>
      <div className="space-y-4">
        <ol className="list-decimal space-y-1 pl-5 text-sm text-ink-500">
          <li>Tải file mẫu, điền mỗi KOC một dòng, giữ nguyên tên cột (dùng được file mẫu 20 cột cũ).</li>
          <li>Chọn file (.xlsx / .csv, tối đa 500 KOC, 6 MB) rồi xem trước. Chỉ tạo mới: username đã có sẽ bị bỏ qua.</li>
          <li>Còn một dòng lỗi thì không ghi dòng nào.</li>
        </ol>
        <Button size="sm" variant="secondary" loading={download.isFetching} onClick={() => void download.refetch()}><Download className="h-3.5 w-3.5" />Tải file mẫu</Button>
        <ErrorBox error={download.error} />
        <Field label="File đã điền"><input type="file" accept=".xlsx,.csv" onChange={(e) => { setFile(e.target.files?.[0] ?? null); preview.reset(); commit.reset() }} /></Field>
        <Button onClick={() => preview.mutate()} loading={preview.isPending} disabled={!file}><FileUp className="h-4 w-4" />Xem trước</Button>
        <ErrorBox error={preview.error ?? commit.error} />
        {p && (
          <>
            <div className="flex flex-wrap gap-2 text-sm"><Badge tone="gray">{p.total} dòng</Badge><Badge tone="green">{p.ready} tạo được</Badge><Badge tone="amber">{p.skip} bỏ qua</Badge><Badge tone="red">{p.error} lỗi</Badge>
              {p.skip + p.error > 0 && <Button size="sm" variant="ghost" onClick={() => downloadIssues(p.items)}>Tải danh sách lỗi / trùng (CSV)</Button>}</div>
            {p.error > 0 && <Notice tone="danger">Còn {p.error} dòng lỗi: sửa file rồi tải lại. Chưa có KOC nào được ghi.</Notice>}
            <div className="max-h-72 overflow-auto">
              <Table head={[{ label: 'Dòng' }, { label: 'KOC' }, { label: 'Username' }, { label: 'Kết quả' }]}>
                {shown.map((i) => <tr key={i.row}><Td>{i.row}</Td><Td>{i.name}</Td><Td>{i.username}</Td><Td><Badge tone={RESULT[i.status][1]}>{RESULT[i.status][0]}</Badge>{i.reason && <div className="text-xs text-ink-500">{i.reason}</div>}</Td></tr>)}
              </Table>
            </div>
            {p.items.length > shown.length && <p className="text-xs text-ink-500">Hiện {shown.length}/{p.items.length} dòng (lỗi và trùng hiện trước).</p>}
          </>
        )}
      </div>
    </Modal>
  )
}

// ---------------------------------------------------------------- pick a KOC (type to search)
export function KocPicker({ value, onChange, label = 'KOC *', required, disabled }: { value: string; onChange: (id: string) => void; label?: string; required?: boolean; disabled?: boolean }) {
  const [q, setQ] = useState('')
  const list = useQuery({ queryKey: ['marketing', 'koc-picker'], queryFn: () => get<{ items: { id: string; name: string; code: string; status: string; accounts: { handle: string }[]; tiktok_handle_in_master: string | null }[] }>('/marketing/kocs'), staleTime: 30_000 })
  const needle = q.trim().toLowerCase().replace(/^@/, '')
  const options = (list.data?.items ?? []).filter((k) => k.id === value || (k.status === 'active' && (!needle || `${k.code} ${k.name} ${k.accounts.map((a) => a.handle).join(' ')}`.toLowerCase().includes(needle))))
  return (
    <div className="field block">
      <span>{label}</span>
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Gõ tên, mã hoặc @username để lọc" aria-label={`Tìm ${label}`} disabled={disabled} className="mb-1" />
      <select value={value} onChange={(e) => onChange(e.target.value)} required={required} disabled={disabled} aria-label={label}>
        <option value="">— Chọn KOC —</option>
        {options.slice(0, 300).map((k) => <option key={k.id} value={k.id}>{k.name} ({k.accounts[0] ? `@${k.accounts[0].handle}` : k.code})</option>)}
      </select>
    </div>
  )
}
