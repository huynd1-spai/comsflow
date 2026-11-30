import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Trash2, UserPlus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Badge, Button, Card, ErrorBox, Field, Notice, PageHeader, Spinner, Table, Td, toastResult, useConfirm } from '../../components/ui'
import { ROLE_LABEL, type MemberDto, type MembersResponse, type Role } from '../../components/master-model'
import { ConfirmDialog } from '../../components/master-ui'
import { useAuth } from '../../context/AuthContext'
import { del, get, post, put } from '../../lib/api'

const ROLE_ORDER: Role[] = ['owner', 'admin', 'manager', 'accountant', 'viewer']

function Caps({ m }: { m: MemberDto }) {
  const c = m.can
  return (
    <div className="flex flex-wrap gap-1 whitespace-nowrap">
      {c.finance ? <Badge tone="green">Tài chính</Badge> : <Badge tone="gray">Không có Tài chính</Badge>}
      {c.master_write ? <Badge tone="blue">Sửa Master Data</Badge> : <Badge tone="gray">Xem Master Data</Badge>}
      {c.orders_write ? <Badge tone="brand">Đơn hàng: sửa</Badge> : c.orders_read ? <Badge tone="amber">Đơn hàng: xem</Badge> : <Badge tone="gray">Không có Đơn hàng</Badge>}
    </div>
  )
}

export default function Accounts() {
  const [ask, askDialog] = useConfirm()
  const { workspace, me } = useAuth()
  const qc = useQueryClient()
  const isOwner = workspace?.role === 'owner'
  const canManage = workspace?.role === 'owner' || workspace?.role === 'admin'
  const [confirmDel, setConfirmDel] = useState<MemberDto | null>(null)
  const setFlash = toastResult
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<Role>('viewer')
  const [emailErr, setEmailErr] = useState('')

  const list = useQuery({ queryKey: ['master', 'members'], queryFn: () => get<MembersResponse>('/master/members') })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['master', 'members'] }) }

  const setRoleM = useMutation({
    mutationFn: ({ m, role }: { m: MemberDto; role: Role }) => put<{ members: MemberDto[] }>(`/master/members/${m.user_id}`, { role }),
    onSuccess: (_r, v) => { setFlash(`Đã đổi vai trò của ${v.m.email} thành ${ROLE_LABEL[v.role]}.`); refresh() },
    onError: () => refresh(), // select snaps back to the server value
  })
  const remove = useMutation({
    mutationFn: (m: MemberDto) => del(`/master/members/${m.user_id}`),
    onSuccess: (_r, m) => { setConfirmDel(null); setFlash(`Đã gỡ ${m.email} khỏi workspace.`); refresh() },
  })
  const add = useMutation({
    mutationFn: () => post(`/auth/workspaces/${workspace?.id}/members`, { email: email.trim(), role }),
    onSuccess: () => { setFlash(`Đã cấp quyền ${ROLE_LABEL[role]} cho ${email.trim()}.`); setEmail(''); refresh() },
  })

  function submitAdd(e: FormEvent) {
    e.preventDefault()
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) { setEmailErr('Nhập email hợp lệ.'); return }
    setEmailErr('')
    setFlash('')
    add.mutate()
  }

  const members = list.data?.members ?? []
  const roles = list.data ? ROLE_ORDER.filter((r) => list.data.roles.includes(r)) : ROLE_ORDER
  const existing = members.find((m) => m.email.toLowerCase() === email.trim().toLowerCase())

  return (
    <>
      <PageHeader title="Tài khoản & phân quyền" subtitle="Thành viên của workspace và vai trò của họ. Máy chủ luôn kiểm tra lại quyền ở mỗi thao tác." />
      <div className="space-y-6">
        {!canManage && <Notice tone="info">Bạn chỉ có quyền xem. Chỉ Owner/Admin mới thêm, đổi vai trò hoặc gỡ thành viên.</Notice>}

        <Card title={`Thành viên${list.data ? ` (${members.length})` : ''}`} padded={false}>
          <div className="space-y-3 p-4">
            {list.isLoading && <Spinner />}
            <ErrorBox error={list.error} onRetry={() => list.refetch()} />
            <ErrorBox error={setRoleM.error} />
            {members.length > 0 && (
              <Table head={[{ label: 'Thành viên' }, { label: 'Vai trò' }, { label: 'Quyền' }, ...(canManage ? [{ label: 'Thao tác', right: true }] : [])]}>
                {members.map((m) => {
                  const self = m.user_id === me?.id
                  const locked = !canManage || (m.role === 'owner' && !isOwner)
                  return (
                    <tr key={m.user_id}>
                      <Td>
                        <div className="font-medium">{m.full_name || m.email}{self && <span className="ml-2 text-xs font-normal text-ink-500">(bạn)</span>}</div>
                        <div className="text-xs text-ink-500">{m.full_name ? m.email : ''}{!m.is_active && <span className="ml-1 text-rose-600">· đã khóa</span>}</div>
                      </Td>
                      <Td>
                        {canManage ? (
                          <select
                            className="!w-auto" aria-label={`Vai trò của ${m.email}`} value={m.role} disabled={locked || (setRoleM.isPending && setRoleM.variables?.m.user_id === m.user_id)}
                            onChange={(e) => { const role = e.target.value as Role; ask({ title: 'Đổi vai trò?', confirmLabel: 'Đổi vai trò', body: <><b>{m.email}</b> sẽ chuyển từ <b>{ROLE_LABEL[m.role]}</b> sang <b>{ROLE_LABEL[role]}</b>. Quyền truy cập đổi ngay.</>, onConfirm: () => { setFlash(''); setRoleM.mutate({ m, role }) } }) }}
                          >
                            {roles.map((r) => <option key={r} value={r} disabled={r === 'owner' && !isOwner}>{ROLE_LABEL[r]}</option>)}
                          </select>
                        ) : <Badge tone={m.role === 'owner' || m.role === 'admin' ? 'brand' : 'gray'}>{ROLE_LABEL[m.role] ?? m.role}</Badge>}
                      </Td>
                      <Td><Caps m={m} /></Td>
                      {canManage && (
                        <Td right>
                          <Button size="sm" variant="ghost" aria-label={`Gỡ ${m.email}`} disabled={locked || self || m.role === 'owner'} title={self ? 'Không thể tự gỡ chính mình' : m.role === 'owner' ? 'Hãy chuyển vai trò Owner trước khi gỡ' : undefined}
                            onClick={() => { remove.reset(); setConfirmDel(m) }}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
                        </Td>
                      )}
                    </tr>
                  )
                })}
              </Table>
            )}
          </div>
        </Card>

        {canManage && (
          <Card title="Thêm thành viên">
            <form onSubmit={submitAdd} className="space-y-3">
              <Notice tone="info">
                Người được thêm <strong>phải có tài khoản sẵn</strong> (đăng ký trước bằng email đó). Nếu email đã là thành viên, vai trò của họ sẽ được cập nhật. Chỉ <strong>Owner/Admin</strong> được dùng module Tài chính.
              </Notice>
              <div className="grid gap-3 sm:grid-cols-[2fr_1.2fr_auto] sm:items-start">
                <Field label="Email *" hint={emailErr ? <span className="text-rose-600">{emailErr}</span> : existing ? `Đã là thành viên (${ROLE_LABEL[existing.role]}); sẽ đổi vai trò.` : undefined}>
                  <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="off" required aria-invalid={!!emailErr} placeholder="ten@congty.vn" />
                </Field>
                <Field label="Vai trò *">
                  <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
                    {roles.map((r) => <option key={r} value={r} disabled={r === 'owner' && !isOwner}>{ROLE_LABEL[r]}</option>)}
                  </select>
                </Field>
                <div className="sm:pt-5"><Button type="submit" loading={add.isPending}><UserPlus className="h-4 w-4" />Thêm</Button></div>
              </div>
              <ErrorBox error={add.error} />
            </form>
          </Card>
        )}

        <Card title="Ma trận vai trò" padded={false}>
          <div className="p-4">
            <Table head={[{ label: 'Vai trò' }, { label: 'Quyền hạn' }, { label: 'Tài chính' }, { label: 'Sửa Master Data' }, { label: 'Đơn hàng' }]}>
              {roles.map((r) => (
                <tr key={r}>
                  <Td className="font-medium">{ROLE_LABEL[r]}</Td>
                  <Td className="text-ink-700">{list.data?.matrix[r] ?? '—'}</Td>
                  <Td>{r === 'owner' || r === 'admin' ? <Badge tone="green">Có</Badge> : <Badge tone="gray">Không</Badge>}</Td>
                  <Td>{r === 'owner' || r === 'admin' || r === 'manager' ? <Badge tone="blue">Sửa</Badge> : <Badge tone="gray">Chỉ xem</Badge>}</Td>
                  <Td>{r === 'owner' || r === 'admin' || r === 'manager' ? <Badge tone="brand">Xem & sửa</Badge> : r === 'accountant' ? <Badge tone="amber">Chỉ xem</Badge> : <Badge tone="gray">Không</Badge>}</Td>
                </tr>
              ))}
            </Table>
            <p className="mt-3 text-xs text-ink-500">Mọi thành viên đều xem được Master Data. Chỉ Owner mới đổi vai trò Owner, và workspace luôn phải còn ít nhất một Owner.</p>
          </div>
        </Card>
      </div>

      {confirmDel && (
        <ConfirmDialog title="Gỡ thành viên?" confirmLabel="Gỡ khỏi workspace" loading={remove.isPending} error={remove.error} onClose={() => setConfirmDel(null)} onConfirm={() => remove.mutate(confirmDel)}>
          Gỡ <strong>{confirmDel.email}</strong> ({ROLE_LABEL[confirmDel.role]}) khỏi workspace? Họ sẽ mất quyền truy cập ngay; tài khoản của họ vẫn được giữ.
        </ConfirmDialog>
      )}
      {askDialog}
    </>
  )
}
