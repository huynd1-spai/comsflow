import { useMutation } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { post, put } from '../lib/api'
import { Button, ErrorBox, Field, Modal, problemOf } from './ui'
import { CODE_HINT, CODE_RE, PARTNER_TYPES, normCode, type MasterStatus, type PartnerDto, type PartnerType } from './master-model'
import { StatusSelect } from './master-ui'

/** Type-specific fields stored in `extra`. */
export const EXTRA_FIELDS: Record<PartnerType, { key: string; label: string; kind: 'text' | 'percent'; hint?: string }[]> = {
  koc: [
    { key: 'tiktok_handle', label: 'Kênh TikTok (handle)', kind: 'text', hint: 'VD: @linhbeauty' },
    { key: 'commission_percent', label: 'Hoa hồng (%)', kind: 'percent', hint: 'Từ 0 đến 100' },
  ],
  agency: [{ key: 'contract_note', label: 'Ghi chú hợp đồng', kind: 'text' }],
  supplier: [{ key: 'payment_terms', label: 'Điều khoản thanh toán', kind: 'text', hint: 'VD: Công nợ 30 ngày' }],
  carrier: [{ key: 'service_note', label: 'Ghi chú dịch vụ', kind: 'text', hint: 'VD: Giao nhanh nội thành, COD' }],
  customer: [],
}

interface FormState {
  type: PartnerType; code: string; name: string; phone: string; email: string; tax_code: string; address: string
  status: MasterStatus; note: string; extra: Record<string, string>
}

function fromPartner(p: PartnerDto | null, type: PartnerType): FormState {
  if (!p) return { type, code: '', name: '', phone: '', email: '', tax_code: '', address: '', status: 'active', note: '', extra: {} }
  const extra: Record<string, string> = {}
  for (const f of EXTRA_FIELDS[p.type]) { const v = p.extra?.[f.key]; if (v != null) extra[f.key] = String(v) }
  return { type: p.type, code: p.code, name: p.name, phone: p.phone, email: p.email, tax_code: p.tax_code, address: p.address, status: p.status, note: p.note, extra }
}

function buildExtra(f: FormState, original: PartnerDto | null): Record<string, string | number> {
  // keep unknown keys that other tools may have stored; only manage the fields shown for this type
  const out: Record<string, string | number> = { ...(original && original.type === f.type ? original.extra : {}) }
  for (const d of EXTRA_FIELDS[f.type]) {
    const raw = (f.extra[d.key] ?? '').trim()
    if (raw === '') delete out[d.key]
    else out[d.key] = d.kind === 'percent' ? Number(raw.replace(',', '.')) : raw
  }
  return out
}

export function PartnerFormModal({ partner, defaultType, onClose, onSaved }:
  { partner: PartnerDto | null; defaultType: PartnerType; onClose: () => void; onSaved: (p: PartnerDto) => void }) {
  const [f, setF] = useState<FormState>(() => fromPartner(partner, defaultType))
  const [problems, setProblems] = useState<string[]>([])
  const formId = useId()
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setF((s) => ({ ...s, [k]: v }))
  const typeLabel = PARTNER_TYPES.find((t) => t.value === f.type)?.short ?? f.type

  const save = useMutation({
    mutationFn: () => {
      const body = {
        type: f.type, code: f.code.trim(), name: f.name.trim(), phone: f.phone.trim(), email: f.email.trim(), tax_code: f.tax_code.trim(),
        address: f.address.trim(), status: f.status, note: f.note.trim(), extra: buildExtra(f, partner),
      }
      return partner ? put<PartnerDto>(`/master/partners/${partner.id}`, body) : post<PartnerDto>('/master/partners', body)
    },
    onSuccess: onSaved,
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    const errs: string[] = []
    if (!CODE_RE.test(f.code.trim())) errs.push('Mã đối tác không hợp lệ. ' + CODE_HINT)
    if (!f.name.trim()) errs.push('Tên đối tác là bắt buộc.')
    if (f.email.trim() && !/^\S+@\S+\.\S+$/.test(f.email.trim())) errs.push('Email không hợp lệ.')
    for (const d of EXTRA_FIELDS[f.type]) {
      const raw = (f.extra[d.key] ?? '').trim()
      if (d.kind === 'percent' && raw !== '') {
        const n = Number(raw.replace(',', '.'))
        if (Number.isNaN(n) || n < 0 || n > 100) errs.push(`${d.label} phải là số từ 0 đến 100.`)
      }
    }
    setProblems(errs)
    if (!errs.length) save.mutate()
  }

  return (
    <Modal
      open wide title={partner ? `Sửa đối tác: ${partner.code}` : `Thêm đối tác (${typeLabel})`} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={formId} loading={save.isPending}>{partner ? 'Lưu thay đổi' : 'Tạo đối tác'}</Button></>)}
    >
      <form id={formId} onSubmit={submit} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Loại đối tác" hint={partner ? 'Không đổi loại khi sửa; hãy tạo đối tác mới nếu cần.' : undefined}>
            <select value={f.type} disabled={!!partner} onChange={(e) => setF((s) => ({ ...s, type: e.target.value as PartnerType, extra: {} }))}>
              {PARTNER_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
          </Field>
          <StatusSelect value={f.status} onChange={(v) => set('status', v)} />
          <Field error={problemOf(problems, 'Mã đối tác không hợp lệ')} label="Mã đối tác *" hint={CODE_HINT}><input value={f.code} onChange={(e) => set('code', normCode(e.target.value))} maxLength={60} required autoFocus autoComplete="off" /></Field>
          <Field error={problemOf(problems, 'Tên đối tác')} label="Tên đối tác *"><input value={f.name} onChange={(e) => set('name', e.target.value)} maxLength={200} required /></Field>
          <Field label="Số điện thoại" hint="Giữ nguyên số 0 đầu."><input type="tel" inputMode="tel" value={f.phone} onChange={(e) => set('phone', e.target.value)} maxLength={40} autoComplete="off" /></Field>
          <Field error={problemOf(problems, 'Email không hợp lệ')} label="Email"><input type="email" value={f.email} onChange={(e) => set('email', e.target.value)} maxLength={255} autoComplete="off" /></Field>
          <Field label="Mã số thuế"><input value={f.tax_code} onChange={(e) => set('tax_code', e.target.value)} maxLength={40} /></Field>
          <Field label="Địa chỉ"><input value={f.address} onChange={(e) => set('address', e.target.value)} maxLength={400} /></Field>
        </div>

        {EXTRA_FIELDS[f.type].length > 0 && (
          <fieldset className="rounded-lg border border-ink-100 p-3">
            <legend className="px-1 text-xs font-medium text-ink-500">Thông tin riêng cho {typeLabel}</legend>
            <div className="grid gap-3 sm:grid-cols-2">
              {EXTRA_FIELDS[f.type].map((d) => (
                <Field error={problemOf(problems, `${d.label} phải`)} key={d.key} label={d.label} hint={d.hint}>
                  <input
                    inputMode={d.kind === 'percent' ? 'decimal' : undefined}
                    value={f.extra[d.key] ?? ''}
                    onChange={(e) => setF((s) => ({ ...s, extra: { ...s.extra, [d.key]: e.target.value } }))}
                  />
                </Field>
              ))}
            </div>
          </fieldset>
        )}

        <Field label="Ghi chú"><textarea rows={2} value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
        {problems.length > 0 && <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" role="alert"><ul className="list-disc pl-5">{problems.map((p) => <li key={p}>{p}</li>)}</ul></div>}
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}
