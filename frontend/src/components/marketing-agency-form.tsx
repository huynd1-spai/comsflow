import { useMutation } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { put } from '../lib/api'
import { onlyDigits, type AgencyRow } from './marketing-model'
import { AGENCY_STATUSES } from './marketing-ref-model'
import { Button, ErrorBox, Field, Modal } from './ui'

export function AgencyProfileModal({ agency, onClose, onSaved }: { agency: AgencyRow; onClose: () => void; onSaved: () => void }) {
  const id = useId()
  const [f, setF] = useState({ contact_name: agency.contact_name, owner_name: agency.owner_name, coop_status: agency.coop_status || 'Đang hợp tác', fee: agency.reference_fee == null ? '' : String(agency.reference_fee), contract: agency.contract })
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }))
  const save = useMutation({ meta: { success: 'Đã lưu hồ sơ agency.' },
    mutationFn: () => put(`/marketing/agencies/${agency.id}/profile`, { contact_name: f.contact_name, owner_name: f.owner_name, coop_status: f.coop_status, reference_fee: f.fee === '' ? null : Number(f.fee), contract: f.contract, version: agency.profile_version }),
    onSuccess: onSaved,
  })
  return (
    <Modal open title={`Hợp tác với ${agency.name}`} onClose={onClose} footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending}>Lưu</Button></>)}>
      <form id={id} onSubmit={(e) => { e.preventDefault(); save.mutate() }} className="space-y-3">
        <Field label="Người liên hệ"><input value={f.contact_name} onChange={(e) => set('contact_name', e.target.value)} maxLength={180} /></Field>
        <Field label="Nhân viên phụ trách phía mình"><input value={f.owner_name} onChange={(e) => set('owner_name', e.target.value)} maxLength={120} /></Field>
        <Field label="Trạng thái"><select value={f.coop_status} onChange={(e) => set('coop_status', e.target.value)}>{AGENCY_STATUSES.map((s) => <option key={s}>{s}</option>)}</select></Field>
        <Field label="Phí dịch vụ tham chiếu (₫)" hint="Chỉ để tham khảo, không tính vào chi phí."><input inputMode="numeric" value={f.fee} onChange={(e) => set('fee', onlyDigits(e.target.value))} /></Field>
        <Field label="Hợp đồng / chiến dịch"><input value={f.contract} onChange={(e) => set('contract', e.target.value)} maxLength={500} /></Field>
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}
