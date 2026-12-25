// "Phân quyền Sản xuất": several capabilities per person, checked by the server on every write.
import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useRefresh } from '../../components/production-quality-parts'
import type { PermissionsPage } from '../../components/production-quality-model'
import { Badge, Button, Card, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { get, put } from '../../lib/api'

type Member = PermissionsPage['members'][number]

export default function ProductionPermissions() {
  const q = useQuery({ queryKey: ['production', 'permissions'], queryFn: () => get<PermissionsPage>('/production/permissions') })
  const [editing, setEditing] = useState<Member | null>(null)
  const d = q.data
  return (
    <>
      <PageHeader title="Phân quyền Sản xuất" subtitle="Một người có thể kiêm nhiều quyền. Người mới nhận mặc định theo vai trò workspace; quyền QC phải được cấp riêng." />
      <div className="space-y-6">
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {d && (
          <Card padded={false}>
            <Table head={[{ label: 'Người dùng' }, { label: 'Vai trò' }, { label: 'Quyền đang có' }, { label: '', right: true }]}>
              {d.members.map((m) => (
                <tr key={m.user_id}>
                  <Td><b>{m.name}</b><div className="break-all text-xs text-ink-500">{m.email}</div></Td>
                  <Td>{m.role}{m.custom && <div><Badge tone="brand">Tùy chỉnh</Badge></div>}</Td>
                  <Td className="min-w-48"><div className="flex flex-wrap gap-1">{m.can_read ? m.capabilities.map((c) => <Badge key={c}>{d.capabilities[c]?.split(':')[0]}</Badge>) : <span className="text-xs text-ink-500">Vai trò này không vào được phân hệ</span>}{m.can_read && !m.capabilities.length && <span className="text-xs text-ink-500">Chỉ xem</span>}</div></Td>
                  <Td right>{d.can_edit && m.role !== 'owner' && m.can_read && <Button size="sm" variant="secondary" onClick={() => setEditing(m)}>Chỉnh quyền</Button>}</Td>
                </tr>
              ))}
            </Table>
          </Card>
        )}
        <Notice tone="info">Chỉ Owner / Admin phân quyền; mỗi thay đổi lưu trước – sau và lý do. Một người vừa ghi vừa duyệt được cho phép (công ty nhỏ) và được đánh dấu "tự duyệt" trong nhật ký. Thêm thành viên và đổi vai trò ở Master Data › Tài khoản & phân quyền.</Notice>
      </div>
      {editing && d && <EditModal member={editing} labels={d.capabilities} onClose={() => setEditing(null)} />}
    </>
  )
}

function EditModal({ member, labels, onClose }: { member: Member; labels: Record<string, string>; onClose: () => void }) {
  const refresh = useRefresh()
  const [caps, setCaps] = useState(member.capabilities)
  const [reason, setReason] = useState('')
  const save = useMutation({ meta: { success: 'Đã lưu phân quyền sản xuất.' }, mutationFn: (value: string[] | null) => put(`/production/permissions/${member.user_id}`, { version: member.version, capabilities: value, reason }), onSuccess: () => { refresh(); onClose() } })
  const list = Object.entries(labels).filter(([k]) => k !== 'admin' || member.role === 'admin')
  return (
    <Modal open title={`Quyền của ${member.name}`} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button variant="ghost" disabled={reason.trim().length < 3} onClick={() => save.mutate(null)}>Về mặc định theo vai trò</Button><Button disabled={reason.trim().length < 3} loading={save.isPending} onClick={() => save.mutate(caps)}>Lưu quyền</Button></>}>
      <div className="space-y-2 text-sm">
        {list.map(([k, label]) => <label key={k} className="flex items-start gap-2"><input type="checkbox" className="mt-1" disabled={k === 'admin'} checked={caps.includes(k)} onChange={(e) => setCaps(e.target.checked ? [...caps, k] : caps.filter((x) => x !== k))} /><span>{label}{member.defaults.includes(k) && <span className="text-ink-500"> (mặc định)</span>}</span></label>)}
        <Field label="Lý do thay đổi (bắt buộc)"><input value={reason} maxLength={450} onChange={(e) => setReason(e.target.value)} /></Field>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}
