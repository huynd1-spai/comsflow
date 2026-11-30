import { useMutation, useQuery } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useEffect, useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { del, get, post, put } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { KocPicker } from './marketing-koc-forms'
import { isoToday, onlyDigits } from './marketing-model'
import { TASK_TYPE_LABEL, type Task, type TaskList } from './marketing-ref-model'
import { ConfirmModal, Flash, ReadOnlyNote, campaignText, useBookingList, useFlash, useInvalidateMk, useMkWrite } from './marketing-ui'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Spinner, Stat, Table, Td, ActionMenu } from './ui'
import { useKept } from '../lib/kept'

const STATUSES = ['Chưa thực hiện', 'Đang thực hiện', 'Đã đăng', 'Hoàn thành', 'Quá hạn']

function TaskFormModal({ task, onClose, onSaved }: { task: Task | null; onClose: () => void; onSaved: () => void }) {
  const id = useId()
  const [f, setF] = useState({
    koc: task?.koc_partner_id ?? '', booking: task?.booking_id ?? '', type: task?.type ?? 'video', title: task?.title ?? '', deadline: task?.deadline ?? '', posted: task?.posted_date ?? '',
    url: task?.url ?? '', status: task?.status ?? 'Chưa thực hiện', owner: task?.owner_name ?? '', views: task?.views == null ? '' : String(task.views), notes: task?.notes ?? '',
  })
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }))
  const bookings = useBookingList({ koc_id: f.koc || undefined })
  const mine = f.koc ? (bookings.data ?? []).filter((b) => b.koc_partner_id === f.koc) : []
  const save = useMutation({ meta: { success: 'Đã lưu công việc.' },
    mutationFn: () => {
      const body = { koc_partner_id: f.koc || null, booking_id: f.booking || null, type: f.type, title: f.title, deadline: f.deadline || null, posted_date: f.posted || null, url: f.url.trim(), status: f.status, owner_name: f.owner, views: f.views === '' ? null : Number(f.views), notes: f.notes, version: task?.version }
      return task ? put(`/marketing/tasks/${task.id}`, body) : post('/marketing/tasks', body)
    },
    onSuccess: onSaved,
  })
  return (
    <Modal open wide title={task ? 'Sửa công việc' : 'Thêm công việc Video / LIVE / Follow-up'} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending}>Lưu</Button></>)}>
      <form id={id} onSubmit={(e) => { e.preventDefault(); save.mutate() }} className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Nội dung / tiêu đề" hint="Cần tiêu đề hoặc KOC."><input value={f.title} onChange={(e) => set('title', e.target.value)} maxLength={300} autoFocus /></Field>
          <Field label="Hình thức"><select value={f.type} onChange={(e) => set('type', e.target.value)}>{Object.entries(TASK_TYPE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
          <KocPicker label="KOC" value={f.koc} onChange={(v) => setF((s) => ({ ...s, koc: v, booking: '' }))} />
          <Field label="Booking (không bắt buộc)"><select value={f.booking} onChange={(e) => set('booking', e.target.value)} disabled={!f.koc}><option value="">— Không gắn —</option>{mine.map((b) => <option key={b.id} value={b.id}>{campaignText(b)} · {fmtDate(b.booked_at)} · {b.status_label}</option>)}</select></Field>
          <Field label="Deadline"><input type="date" value={f.deadline} onChange={(e) => set('deadline', e.target.value)} /></Field>
          <Field label="Người phụ trách"><input value={f.owner} onChange={(e) => set('owner', e.target.value)} maxLength={120} /></Field>
          <Field label="Trạng thái"><select value={f.status} onChange={(e) => setF((s) => ({ ...s, status: e.target.value, posted: e.target.value === 'Đã đăng' && !s.posted ? isoToday() : s.posted }))}>{STATUSES.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Ngày đăng"><input type="date" value={f.posted} onChange={(e) => set('posted', e.target.value)} /></Field>
          <Field label="Link bài / video"><input value={f.url} onChange={(e) => set('url', e.target.value)} placeholder="https://..." /></Field>
          <Field label="Lượt xem (nếu có)"><input inputMode="numeric" value={f.views} onChange={(e) => set('views', onlyDigits(e.target.value))} /></Field>
        </div>
        <Field label="Ghi chú"><textarea rows={2} value={f.notes} onChange={(e) => set('notes', e.target.value)} /></Field>
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

export function MarketingTasks() {
  const canWrite = useMkWrite()
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const [f, setF] = useKept('MarketingTasks.f', { type: '', status: '', owner: '', overdue: false })
  const [search, setSearch] = useKept('MarketingTasks.search', '')
  const [q, setQ] = useState(() => search.trim())
  useEffect(() => { const t = window.setTimeout(() => setQ(search.trim()), 300); return () => window.clearTimeout(t) }, [search])
  const list = useQuery({ queryKey: ['marketing', 'tasks', f, q], queryFn: () => get<TaskList>('/marketing/tasks', { ...f, overdue: f.overdue || undefined, q }) })
  const [form, setForm] = useState<{ task: Task | null } | null>(null)
  const [archive, setArchive] = useState<Task | null>(null)
  const remove = useMutation({ mutationFn: (t: Task) => del(`/marketing/tasks/${t.id}`), onSuccess: () => { setArchive(null); flash.ok('Đã lưu trữ công việc.'); invalidate() } })
  const d = list.data
  return (
    <div className="space-y-4">
      {!canWrite && <ReadOnlyNote />}
      <Flash items={flash.items} />
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Công việc" value={fmtNum(d?.total ?? 0)} />
        <Stat label="Quá hạn" value={fmtNum(d?.overdue ?? 0)} tone={d?.overdue ? 'bad' : 'good'} sub='Chọn "Quá hạn" hoặc qua deadline mà chưa đăng' />
        <Stat label="Đang thực hiện" value={fmtNum(d?.counts['Đang thực hiện'] ?? 0)} />
        <Stat label="Đã đăng / Hoàn thành" value={fmtNum((d?.counts['Đã đăng'] ?? 0) + (d?.counts['Hoàn thành'] ?? 0))} />
      </div>
      <Card padded={false} actions={canWrite ? <Button size="sm" onClick={() => setForm({ task: null })}><Plus className="h-3.5 w-3.5" />Thêm công việc</Button> : undefined} title="Danh sách công việc">
        <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="field block"><span>Tìm nội dung, KOC, link, phụ trách</span><input type="search" value={search} onChange={(e) => setSearch(e.target.value)} /></label>
          <label className="field block"><span>Hình thức</span><select value={f.type} onChange={(e) => setF((s) => ({ ...s, type: e.target.value }))}><option value="">Tất cả</option>{Object.entries(TASK_TYPE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <label className="field block"><span>Trạng thái</span><select value={f.status} onChange={(e) => setF((s) => ({ ...s, status: e.target.value }))}><option value="">Tất cả</option>{STATUSES.map((s) => <option key={s}>{s}</option>)}</select></label>
          <label className="field block"><span>Người phụ trách</span><select value={f.owner} onChange={(e) => setF((s) => ({ ...s, owner: e.target.value }))}><option value="">Tất cả</option>{(d?.owners ?? []).map((o) => <option key={o}>{o}</option>)}</select></label>
        </div>
        <label className="flex items-center gap-2 px-4 pb-3 text-sm"><input type="checkbox" checked={f.overdue} onChange={(e) => setF((s) => ({ ...s, overdue: e.target.checked }))} />Chỉ việc quá hạn</label>
        {list.isLoading && <Spinner />}
        <div className="px-4"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div>
        {d && d.items.length === 0 ? <div className="p-4"><Empty>Chưa có công việc phù hợp.</Empty></div> : d && (
          <Table paginate unit="công việc" head={[{ label: 'KOC' }, { label: 'Nội dung' }, { label: 'Hình thức' }, { label: 'Deadline' }, { label: 'Phụ trách' }, { label: 'Trạng thái' }, { label: 'Link' }, { label: 'Lượt xem', right: true }, { label: 'Thao tác', right: true }]}>
            {d.items.map((t) => (
              <tr key={t.id}>
                <Td>{t.koc_partner_id ? <Link to={`/marketing/kocs/${t.koc_partner_id}`} className="text-brand-700 hover:underline">{t.koc_name}</Link> : '—'}</Td>
                <Td><div className="font-medium">{t.title || '—'}</div>{t.booking_label && <div className="text-xs text-ink-500">{t.booking_label}</div>}</Td>
                <Td>{t.type_label}</Td><Td>{fmtDate(t.deadline)} {t.overdue && <Badge tone="red">Quá hạn</Badge>}</Td><Td>{t.owner_name || '—'}</Td><Td>{t.status}</Td>
                <Td>{t.url ? <a href={t.url} target="_blank" rel="noopener noreferrer" className="text-brand-700 underline">Mở</a> : '—'}</Td><Td right>{t.views == null ? '—' : fmtNum(t.views)}</Td>
                <Td right>{canWrite && <ActionMenu label="Thao tác với công việc" actions={[
                  { label: 'Sửa công việc', icon: Pencil, onSelect: () => setForm({ task: t }) },
                  { label: 'Lưu trữ', icon: Trash2, danger: true, onSelect: () => { remove.reset(); setArchive(t) } },
                ]} />}</Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      {form && <TaskFormModal task={form.task} onClose={() => setForm(null)} onSaved={() => { setForm(null); flash.ok('Đã lưu công việc.'); invalidate() }} />}
      {archive && <ConfirmModal title="Lưu trữ công việc" confirmLabel="Lưu trữ" variant="danger" loading={remove.isPending} error={remove.error} onClose={() => setArchive(null)} onConfirm={() => remove.mutate(archive)}>Công việc sẽ ẩn khỏi danh sách; lịch sử vẫn được giữ.</ConfirmModal>}
    </div>
  )
}
