import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td, Copyable, ActionMenu } from '../../components/ui'
import { ScheduleGrid } from '../../components/wms-schedule'
import { MutationError, OfficeOnly, useWmsAccess } from '../../components/wms-ui'
import type { Member, Shift, Staff } from '../../components/wms-model'
import { ApiError, del, get, post, put } from '../../lib/api'
import { useKept } from '../../lib/kept'

type Tab = 'schedule' | 'staff' | 'shifts'

export default function WmsStaff() {
  return <OfficeOnly><StaffPage /></OfficeOnly>
}

function StaffPage() {
  const { canManage } = useWmsAccess()
  const [tab, setTab] = useKept<Tab>('StaffPage.tab', 'schedule')
  const staff = useQuery({ queryKey: ['wms', 'staff'], queryFn: () => get<Staff[]>('/wms/staff') })
  const shifts = useQuery({ queryKey: ['wms', 'shifts'], queryFn: () => get<Shift[]>('/wms/shifts') })
  const tabBtn = (id: Tab, label: string) => (
    <button role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
      className={`whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${tab === id ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}>{label}</button>
  )
  return (
    <>
      <PageHeader title="Nhân viên & ca làm việc" subtitle="Hồ sơ nhân viên kho, ca làm việc và lịch ca theo tuần. Quét vận đơn được ghi theo nhân viên và ca của ngày." />
      {!canManage && <div className="mb-4"><Notice tone="info">Bạn chỉ có quyền xem. Chỉ Owner, Admin và Quản lý được thêm, sửa nhân viên, ca và lịch.</Notice></div>}
      <div role="tablist" aria-label="Nhân viên và ca" className="mb-4 flex gap-1 overflow-x-auto border-b border-ink-100">
        {tabBtn('schedule', 'Lịch ca tuần')}{tabBtn('staff', 'Nhân viên')}{tabBtn('shifts', 'Ca làm việc')}
      </div>
      {(staff.isLoading || shifts.isLoading) && <Spinner />}
      <ErrorBox error={staff.error ?? shifts.error} />
      {staff.data && shifts.data && (
        <>
          {tab === 'schedule' && <ScheduleGrid staff={staff.data} shifts={shifts.data} canManage={canManage} />}
          {tab === 'staff' && <StaffTab rows={staff.data} canManage={canManage} />}
          {tab === 'shifts' && <ShiftsTab rows={shifts.data} canManage={canManage} />}
        </>
      )}
    </>
  )
}

function StatusBadge({ s }: { s: 'active' | 'inactive' }) {
  return <Badge tone={s === 'active' ? 'green' : 'gray'}>{s === 'active' ? 'Đang làm' : 'Ngừng'}</Badge>
}

// ---------------------------------------------------------------- staff

function StaffTab({ rows, canManage }: { rows: Staff[]; canManage: boolean }) {
  const qc = useQueryClient()
  const [form, setForm] = useState<{ row: Staff | null } | null>(null)
  const [removing, setRemoving] = useState<Staff | null>(null)
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['wms'] }) }
  const remove = useMutation({ meta: { success: 'Đã xóa nhân viên.' },
    mutationFn: (s: Staff) => del(`/wms/staff/${s.id}`),
    onSuccess: () => { setRemoving(null); refresh() },
  })
  return (
    <Card title="Nhân viên kho" actions={canManage ? <Button size="sm" onClick={() => setForm({ row: null })}><Plus className="h-4 w-4" />Thêm nhân viên</Button> : undefined} padded={false}>
      <div className="p-4">
        {rows.length === 0 ? <Empty>Chưa có nhân viên. {canManage ? 'Thêm nhân viên và gắn tài khoản đăng nhập để ghi nhận người quét.' : ''}</Empty> : (
          <Table paginate unit="nhân viên" head={[{ label: 'Mã' }, { label: 'Họ tên' }, { label: 'Điện thoại' }, { label: 'Tài khoản đăng nhập' }, { label: 'Trạng thái' }, ...(canManage ? [{ label: '' }] : [])]}>
            {rows.map((s) => (
              <tr key={s.id}>
                <Td className="font-mono"><Copyable value={s.code} label="mã nhân viên">{s.code}</Copyable></Td>
                <Td className="font-medium">{s.name}</Td>
                <Td>{s.phone || '—'}</Td>
                <Td>{s.user_email ?? <span className="text-ink-500">Chưa gắn</span>}</Td>
                <Td><StatusBadge s={s.status} /></Td>
                {canManage && (
                  <Td className="whitespace-nowrap text-right">
                    <ActionMenu label={`Thao tác với ${s.name}`} actions={[
                      { label: 'Sửa', icon: Pencil, onSelect: () => setForm({ row: s }) },
                      { label: 'Xóa nhân viên', icon: Trash2, danger: true, onSelect: () => { remove.reset(); setRemoving(s) } },
                    ]} />
                  </Td>
                )}
              </tr>
            ))}
          </Table>
        )}
      </div>
      {form && <StaffForm row={form.row} onClose={() => setForm(null)} onSaved={() => { setForm(null); refresh() }} />}
      <Modal open={!!removing} title="Xóa nhân viên" onClose={() => setRemoving(null)}
        footer={<><Button variant="secondary" onClick={() => setRemoving(null)}>Giữ lại</Button><Button variant="danger" loading={remove.isPending} onClick={() => removing && remove.mutate(removing)}>Xóa nhân viên</Button></>}>
        <div className="space-y-3 text-sm">
          <p>Xóa hồ sơ <b>{removing?.name}</b>. Chỉ xóa được khi nhân viên chưa có lịch ca hoặc lịch sử quét; nếu đã có, hãy đổi trạng thái sang "Ngừng" để giữ lịch sử.</p>
          <MutationError error={remove.error} />
        </div>
      </Modal>
    </Card>
  )
}

function StaffForm({ row, onClose, onSaved }: { row: Staff | null; onClose: () => void; onSaved: () => void }) {
  const [code, setCode] = useState(row?.code ?? '')
  const [name, setName] = useState(row?.name ?? '')
  const [phone, setPhone] = useState(row?.phone ?? '')
  const [userId, setUserId] = useState(row?.user_id ?? '')
  const [status, setStatus] = useState<'active' | 'inactive'>(row?.status ?? 'active')
  const members = useQuery({ queryKey: ['wms', 'members'], queryFn: () => get<Member[]>('/wms/members') })
  const save = useMutation({
    mutationFn: () => {
      const body = { code, name, phone, user_id: userId || null, status, version: row?.version }
      return row ? put(`/wms/staff/${row.id}`, body) : post('/wms/staff', body)
    },
    onSuccess: onSaved,
    onError: (e) => { if (e instanceof ApiError && e.status === 409 && row) onSaved() },
  })
  const submit = (e: FormEvent) => { e.preventDefault(); save.mutate() }
  return (
    <Modal open title={row ? 'Sửa nhân viên' : 'Thêm nhân viên'} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button type="submit" form="wms-staff-form" loading={save.isPending} disabled={!code.trim() || !name.trim()}>Lưu</Button></>}>
      <form id="wms-staff-form" onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <Field label="Mã nhân viên *"><input autoFocus value={code} onChange={(e) => setCode(e.target.value)} placeholder="NV01" /></Field>
        <Field label="Họ tên *"><input value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Điện thoại"><input value={phone} onChange={(e) => setPhone(e.target.value)} /></Field>
        <Field label="Trạng thái">
          <select value={status} onChange={(e) => setStatus(e.target.value as 'active' | 'inactive')}><option value="active">Đang làm</option><option value="inactive">Ngừng</option></select>
        </Field>
        <Field label="Tài khoản đăng nhập" className="sm:col-span-2" hint="Gắn tài khoản để mọi vận đơn người đó quét được ghi đúng tên nhân viên và ca.">
          <select value={userId} onChange={(e) => setUserId(e.target.value)}>
            <option value="">— Chưa gắn —</option>
            {(members.data ?? []).map((m) => <option key={m.id} value={m.id}>{m.name ? `${m.name} · ` : ''}{m.email} ({m.role})</option>)}
          </select>
        </Field>
        <div className="sm:col-span-2"><MutationError error={save.error} /></div>
      </form>
    </Modal>
  )
}

// ---------------------------------------------------------------- shifts

function ShiftsTab({ rows, canManage }: { rows: Shift[]; canManage: boolean }) {
  const qc = useQueryClient()
  const [form, setForm] = useState<{ row: Shift | null } | null>(null)
  const [removing, setRemoving] = useState<Shift | null>(null)
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['wms'] }) }
  const remove = useMutation({ meta: { success: 'Đã xóa ca làm việc.' }, mutationFn: (s: Shift) => del(`/wms/shifts/${s.id}`), onSuccess: () => { setRemoving(null); refresh() } })
  return (
    <Card title="Ca làm việc" actions={canManage ? <Button size="sm" onClick={() => setForm({ row: null })}><Plus className="h-4 w-4" />Thêm ca</Button> : undefined} padded={false}>
      <div className="p-4">
        {rows.length === 0 ? <Empty>Chưa có ca làm việc.</Empty> : (
          <Table head={[{ label: 'Tên ca' }, { label: 'Giờ bắt đầu' }, { label: 'Giờ kết thúc' }, { label: 'Trạng thái' }, ...(canManage ? [{ label: '' }] : [])]}>
            {rows.map((s) => (
              <tr key={s.id}>
                <Td className="font-medium">{s.name}</Td>
                <Td className="num">{s.start_time}</Td>
                <Td className="num">{s.end_time}{s.overnight && <span className="ml-1 text-xs text-ink-500">(qua đêm)</span>}</Td>
                <Td><StatusBadge s={s.status} /></Td>
                {canManage && (
                  <Td className="whitespace-nowrap text-right">
                    <ActionMenu label={`Thao tác với ${s.name}`} actions={[
                      { label: 'Sửa', icon: Pencil, onSelect: () => setForm({ row: s }) },
                      { label: 'Xóa ca', icon: Trash2, danger: true, onSelect: () => { remove.reset(); setRemoving(s) } },
                    ]} />
                  </Td>
                )}
              </tr>
            ))}
          </Table>
        )}
      </div>
      {form && <ShiftForm row={form.row} onClose={() => setForm(null)} onSaved={() => { setForm(null); refresh() }} />}
      <Modal open={!!removing} title="Xóa ca làm việc" onClose={() => setRemoving(null)}
        footer={<><Button variant="secondary" onClick={() => setRemoving(null)}>Giữ lại</Button><Button variant="danger" loading={remove.isPending} onClick={() => removing && remove.mutate(removing)}>Xóa ca</Button></>}>
        <div className="space-y-3 text-sm">
          <p>Xóa ca <b>{removing?.name}</b>. Chỉ xóa được khi ca chưa có lịch phân công hoặc lịch sử quét; nếu đã có, hãy chuyển sang "Ngừng".</p>
          <MutationError error={remove.error} />
        </div>
      </Modal>
    </Card>
  )
}

function ShiftForm({ row, onClose, onSaved }: { row: Shift | null; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(row?.name ?? '')
  const [start, setStart] = useState(row?.start_time ?? '07:00')
  const [end, setEnd] = useState(row?.end_time ?? '15:00')
  const [status, setStatus] = useState<'active' | 'inactive'>(row?.status ?? 'active')
  const save = useMutation({
    mutationFn: () => {
      const body = { name, start_time: start, end_time: end, status, version: row?.version }
      return row ? put(`/wms/shifts/${row.id}`, body) : post('/wms/shifts', body)
    },
    onSuccess: onSaved,
    onError: (e) => { if (e instanceof ApiError && e.status === 409 && row) onSaved() },
  })
  const submit = (e: FormEvent) => { e.preventDefault(); save.mutate() }
  return (
    <Modal open title={row ? 'Sửa ca làm việc' : 'Thêm ca làm việc'} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button type="submit" form="wms-shift-form" loading={save.isPending} disabled={!name.trim()}>Lưu</Button></>}>
      <form id="wms-shift-form" onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <Field label="Tên ca *" className="sm:col-span-2"><input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Ca sáng" /></Field>
        <Field label="Giờ bắt đầu"><input type="time" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label="Giờ kết thúc" hint="Nhỏ hơn giờ bắt đầu = ca qua đêm."><input type="time" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
        <Field label="Trạng thái">
          <select value={status} onChange={(e) => setStatus(e.target.value as 'active' | 'inactive')}><option value="active">Đang dùng</option><option value="inactive">Ngừng</option></select>
        </Field>
        <div className="sm:col-span-2"><MutationError error={save.error} /></div>
      </form>
    </Modal>
  )
}
