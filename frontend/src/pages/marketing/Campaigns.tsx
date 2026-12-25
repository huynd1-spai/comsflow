import { useMutation, useQuery } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { BookingDetailModal } from '../../components/marketing-booking-detail'
import { BookingFormModal, CampaignFormModal } from '../../components/marketing-forms'
import { type Booking, type Campaign, type CampaignStatus, BOOKING_LABEL, BOOKING_STATUS_LIST, CAMPAIGN_NEXT, fmtRoi } from '../../components/marketing-model'
import {
  BudgetBar, ConfirmModal, Flash, ReadOnlyNote, StatusTag, campaignText, useCampaignList, useFlash, useInvalidateMk, useMkWrite,
} from '../../components/marketing-ui'
import { Badge, Button, Card, Empty, ErrorBox, PageHeader, Spinner, Table, Td, Copyable, ActionMenu } from '../../components/ui'
import { ApiError, del, get, post } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'
import { useKept } from '../../lib/kept'

const STATUS_COPY: Record<string, string[]> = {
  active: ['Kích hoạt chiến dịch để theo dõi ngân sách. Trạng thái chiến dịch không chặn việc đổi trạng thái booking.'],
  closed: ['Đóng chiến dịch: chỉ được khi mọi booking đã tất toán hoặc đã hủy. Chiến dịch đã đóng không sửa được và không thêm booking mới; số liệu vẫn xem được.'],
}

/** Every booking (a campaign is optional): the main booking list of the reference flow. */
function BookingList({ canWrite, campaigns, onOpen, onCreate }: { canWrite: boolean; campaigns: Campaign[]; onOpen: (id: string) => void; onCreate: () => void }) {
  const [q, setQ] = useKept('BookingList.q', '')
  const [status, setStatus] = useKept('BookingList.status', '')
  const [type, setType] = useKept('BookingList.type', '')
  const list = useQuery({ queryKey: ['marketing', 'bookings', { status }], queryFn: () => get<Booking[]>('/marketing/bookings', { status }) })
  const needle = q.trim().toLowerCase()
  const rows = (list.data ?? []).filter((b) => (!type || b.booking_type === type) && (!needle || `${b.koc_name} ${b.handle ?? ''} ${campaignText(b)} ${b.agency_name ?? ''} ${b.owner_name}`.toLowerCase().includes(needle)))
  const live = rows.filter((b) => b.status !== 'cancelled')
  return (
    <Card padded={false} title="Booking" actions={canWrite ? <Button size="sm" onClick={onCreate}><Plus className="h-3.5 w-3.5" />Thêm booking</Button> : undefined}>
      <div className="grid gap-3 p-4 sm:grid-cols-3">
        <label className="field block"><span>Tìm KOC, chiến dịch, agency, phụ trách</span><input type="search" value={q} onChange={(e) => setQ(e.target.value)} /></label>
        <label className="field block"><span>Loại booking</span><select value={type} onChange={(e) => setType(e.target.value)}><option value="">Tất cả</option><option value="SHOP">Shop booking</option><option value="AGENCY">Agency booking</option></select></label>
        <label className="field block"><span>Trạng thái</span><select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Tất cả</option>{BOOKING_STATUS_LIST.map((s) => <option key={s} value={s}>{BOOKING_LABEL[s]}</option>)}</select></label>
      </div>
      <p className="px-4 pb-2 text-sm text-ink-500">{rows.length} booking · chi phí ghi nhận <strong className="num text-ink-800">{fmtVnd(live.reduce((a, b) => a + b.recorded_cost, 0))}</strong> · đã trả <strong className="num text-ink-800">{fmtVnd(rows.reduce((a, b) => a + b.money.paid, 0))}</strong></p>
      {list.isLoading && <Spinner />}
      <div className="px-4"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div>
      {!list.isLoading && rows.length === 0 ? <div className="p-4"><Empty>Chưa có booking{campaigns.length ? '' : ' (không cần tạo chiến dịch trước)'}.</Empty></div> : (
        <Table paginate unit="booking" pageParam="bpage" head={[{ label: 'KOC' }, { label: 'Chiến dịch' }, { label: 'Loại' }, { label: 'Phụ trách' }, { label: 'Thời gian' }, { label: 'Trạng thái' }, { label: 'Booking fee', right: true }, { label: 'Phí Agency', right: true }, { label: 'Đơn mẫu', right: true }, { label: 'Chi phí ghi nhận', right: true }, { label: 'Đã trả', right: true }, { label: '' }]}>
          {rows.map((b) => (
            <tr key={b.id}>
              <Td><div className="font-medium">{b.koc_name}</div><div className="text-xs text-ink-500">{b.handle ? `@${b.handle}` : b.koc_code}</div></Td>
              <Td>{campaignText(b)}</Td>
              <Td>{b.booking_type === 'AGENCY' ? 'Agency' : 'Shop'}{b.agency_name && <div className="text-xs text-ink-500">{b.agency_name}</div>}</Td>
              <Td>{b.owner_name || '—'}</Td>
              <Td><span className="whitespace-nowrap text-xs">{fmtDate(b.start_date)} – {fmtDate(b.end_date)}</span></Td>
              <Td><div className="flex flex-wrap items-center gap-1"><StatusTag kind="booking" value={b.status} />{b.past_due && <Badge tone="red">Quá hạn</Badge>}</div></Td>
              <Td right>{fmtNum(b.fixed_fee)}</Td><Td right>{fmtNum(b.agency_fee)}</Td><Td right>{b.samples}</Td><Td right className="font-semibold">{fmtNum(b.recorded_cost)}</Td><Td right>{fmtNum(b.money.paid)}</Td>
              <Td right><Button size="sm" variant="secondary" onClick={() => onOpen(b.id)}>Chi tiết</Button></Td>
            </tr>
          ))}
        </Table>
      )}
    </Card>
  )
}

export default function Campaigns() {
  const canWrite = useMkWrite()
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const [tab, setTab] = useKept<'bookings' | 'campaigns'>('Campaigns.tab', 'bookings')
  const [newBooking, setNewBooking] = useState(false)
  const [filter, setFilter] = useKept<'' | CampaignStatus>('Campaigns.filter', '')
  const camps = useCampaignList()
  const all = camps.data ?? []
  const rows = filter ? all.filter((c) => c.status === filter) : all
  const [selectedId, setSelected] = useState<string | null>(null)
  const selected = all.find((c) => c.id === selectedId) ?? all.find((c) => c.status === 'active') ?? all[0] ?? null
  const [form, setForm] = useState<{ c: Campaign | null } | null>(null)
  const [bookingForm, setBookingForm] = useState<boolean>(false)
  const [detailId, setDetailId] = useState<string | null>(null)
  const [statusTarget, setStatusTarget] = useState<{ c: Campaign; to: CampaignStatus } | null>(null)
  const [delTarget, setDelTarget] = useState<Campaign | null>(null)

  const bookings = useQuery({ queryKey: ['marketing', 'bookings', { campaign_id: selected?.id }], queryFn: () => get<Booking[]>('/marketing/bookings', { campaign_id: selected!.id }), enabled: !!selected })
  const changeStatus = useMutation({
    mutationFn: ({ c, to }: { c: Campaign; to: CampaignStatus }) => post<Campaign>(`/marketing/campaigns/${c.id}/status`, { status: to, version: c.version }),
    onSuccess: (c) => { setStatusTarget(null); flash.ok(`Chiến dịch ${c.code} chuyển sang "${c.status_label}".`); invalidate() },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) invalidate() },
  })
  const remove = useMutation({ mutationFn: (c: Campaign) => del(`/marketing/campaigns/${c.id}`), onSuccess: () => { setDelTarget(null); flash.ok('Đã xóa chiến dịch nháp.'); invalidate() } })

  return (
    <>
      <PageHeader title="Booking & chiến dịch" subtitle="Mỗi lần hợp tác là một booking (Shop hoặc Agency). Chiến dịch có ngân sách là tùy chọn."
        actions={canWrite ? (tab === 'bookings' ? <Button onClick={() => setNewBooking(true)}><Plus className="h-4 w-4" />Thêm booking</Button> : <Button onClick={() => setForm({ c: null })}><Plus className="h-4 w-4" />Tạo chiến dịch</Button>) : undefined} />
      <div className="space-y-6">
        {!canWrite && <ReadOnlyNote />}
        <Flash items={flash.items} />
        <div className="flex gap-2" role="tablist" aria-label="Chế độ xem">
          <Button size="sm" role="tab" aria-selected={tab === 'bookings'} variant={tab === 'bookings' ? 'primary' : 'secondary'} onClick={() => setTab('bookings')}>Booking</Button>
          <Button size="sm" role="tab" aria-selected={tab === 'campaigns'} variant={tab === 'campaigns' ? 'primary' : 'secondary'} onClick={() => setTab('campaigns')}>Chiến dịch & ngân sách (tùy chọn)</Button>
        </div>
        {tab === 'bookings' && <BookingList canWrite={canWrite} campaigns={all} onOpen={setDetailId} onCreate={() => setNewBooking(true)} />}
        {tab === 'campaigns' && <>
        <Card padded={false}>
          <div role="tablist" aria-label="Lọc theo trạng thái" className="flex overflow-x-auto border-b border-ink-100 px-2">
            {([['', 'Tất cả'], ['draft', 'Nháp'], ['active', 'Đang chạy'], ['closed', 'Đã đóng']] as const).map(([k, label]) => (
              <button key={k} role="tab" aria-selected={filter === k} onClick={() => setFilter(k)}
                className={`whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${filter === k ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}>{label}</button>
            ))}
          </div>
          {camps.isLoading && <Spinner />}
          <div className="p-3"><ErrorBox error={camps.error} onRetry={() => camps.refetch()} /></div>
          {!camps.isLoading && rows.length === 0 && <div className="p-4"><Empty>Chưa có chiến dịch{filter ? ' ở trạng thái này' : ''}.{canWrite ? ' Bấm "Tạo chiến dịch" để bắt đầu.' : ''}</Empty></div>}
          {rows.length > 0 && (
            <Table paginate unit="chiến dịch" pageParam="cpage" head={[{ label: 'Chiến dịch' }, { label: 'Thời gian' }, { label: 'Trạng thái' }, { label: 'Ngân sách' }, { label: 'Chi phí ghi nhận', right: true }, { label: 'Đã trả', right: true }, { label: 'GMV (nhập)', right: true }, { label: 'ROI', right: true }, { label: 'Booking', right: true }, { label: 'Thao tác', right: true }]}>
              {rows.map((c) => (
                <tr key={c.id} className={selected?.id === c.id ? 'bg-brand-50/50' : ''}>
                  <Td><Copyable value={c.code} label="mã chiến dịch"><button className="text-left font-medium text-brand-700 hover:underline" onClick={() => setSelected(c.id)} aria-label={`Chọn chiến dịch ${c.code}`}>{c.code}</button></Copyable><div className="max-w-[16rem] truncate text-xs text-ink-500">{c.name}</div></Td>
                  <Td>{fmtDate(c.start_date)} – {fmtDate(c.end_date)}</Td>
                  <Td><StatusTag kind="campaign" value={c.status} /></Td>
                  <Td>
                    {c.has_budget ? (<div className="min-w-[8rem]"><div className="num text-xs">{fmtNum(c.budget)}</div><BudgetBar used={c.used_pct} over={c.over_budget} />{c.over_budget && <Badge tone="red">Vượt ngân sách</Badge>}</div>) : <span className="text-xs text-ink-500">Chưa đặt</span>}
                  </Td>
                  <Td right className="font-semibold">{fmtNum(c.recorded_cost)}</Td><Td right>{fmtNum(c.spent)}</Td><Td right>{fmtNum(c.gmv)}</Td><Td right>{fmtRoi(c.roi)}</Td><Td right>{c.bookings_count}</Td>
                  <Td right>
                    {canWrite && (
                      <div className="flex flex-wrap justify-end gap-1">
                          {CAMPAIGN_NEXT[c.status].map((to) => <Button key={to} size="sm" variant="secondary" onClick={() => { changeStatus.reset(); setStatusTarget({ c, to }) }}>{to === 'active' ? 'Kích hoạt' : 'Đóng'}</Button>)}
                          <ActionMenu label={`Thao tác khác với chiến dịch ${c.code}`} actions={[
                            c.status !== 'closed' && { label: 'Sửa chiến dịch', icon: Pencil, onSelect: () => setForm({ c }) },
                            c.status === 'draft' && c.bookings_count + c.cancelled_bookings === 0 && { label: 'Xóa chiến dịch', icon: Trash2, danger: true, onSelect: () => { remove.reset(); setDelTarget(c) } },
                          ]} />
                      </div>
                    )}
                  </Td>
                </tr>
              ))}
            </Table>
          )}
        </Card>

        {selected && (
          <Card title={`Booking trong ${selected.code}`} padded={false}
            actions={canWrite && selected.status !== 'closed' ? <Button size="sm" onClick={() => setBookingForm(true)}><Plus className="h-3.5 w-3.5" />Thêm booking</Button> : undefined}>
            <div className="space-y-3 p-4">
              {selected.over_budget && <p className="rounded-lg border border-rose-200 bg-rose-50 p-2.5 text-sm text-rose-800">Cảnh báo: chi phí ghi nhận {fmtVnd(selected.recorded_cost)} / đã trả {fmtVnd(selected.spent)} vượt ngân sách {fmtVnd(selected.budget)}.</p>}
              {selected.goal && <p className="text-sm text-ink-500">Mục tiêu: {selected.goal}{selected.product_codes.length ? ` · Sản phẩm: ${selected.product_codes.join(', ')}` : ''}</p>}
              <ErrorBox error={bookings.error} />
              {bookings.isLoading ? <Spinner /> : (bookings.data ?? []).length === 0 ? <Empty>Chưa có booking trong chiến dịch này.</Empty> : (
                <Table head={[{ label: 'KOC' }, { label: 'Agency' }, { label: 'Trạng thái' }, { label: 'Hạn giao' }, { label: 'Cam kết (V/L/F)' }, { label: 'Đã đăng (V/L/F)' }, { label: 'Phí cố định', right: true }, { label: 'Phải trả', right: true }, { label: 'Đã trả', right: true }, { label: 'Còn lại', right: true }, { label: '' }]}>
                  {(bookings.data ?? []).map((b) => (
                    <tr key={b.id}>
                      <Td><div className="font-medium">{b.koc_name}</div><div className="text-xs text-ink-500">{b.handle ? `@${b.handle}` : b.koc_code}</div></Td>
                      <Td>{b.agency_name ?? '—'}</Td>
                      <Td><div className="flex flex-wrap items-center gap-1"><StatusTag kind="booking" value={b.status} />{b.past_due && <Badge tone="red">Quá hạn</Badge>}</div></Td>
                      <Td>{fmtDate(b.due_date)}</Td>
                      <Td>{b.deliverables.videos}/{b.deliverables.lives}/{b.deliverables.followups}</Td>
                      <Td>{b.delivered.videos}/{b.delivered.lives}/{b.delivered.followups}</Td>
                      <Td right>{fmtNum(b.fixed_fee)}</Td><Td right>{fmtNum(b.money.total_due)}</Td><Td right>{fmtNum(b.money.paid)}</Td>
                      <Td right className={b.money.outstanding < 0 ? 'text-rose-600' : ''}>{fmtNum(b.money.outstanding)}</Td>
                      <Td right><Button size="sm" variant="secondary" onClick={() => setDetailId(b.id)}>Chi tiết</Button></Td>
                    </tr>
                  ))}
                </Table>
              )}
            </div>
          </Card>
        )}
        </>}
      </div>

      {newBooking && <BookingFormModal booking={null} campaigns={all} onClose={() => setNewBooking(false)} onSaved={() => { setNewBooking(false); flash.ok('Đã tạo booking.'); invalidate() }} />}
      {form && <CampaignFormModal campaign={form.c} onClose={() => setForm(null)} onSaved={(c) => { setForm(null); setSelected(c.id); flash.ok(`Đã lưu chiến dịch ${c.code}.`); invalidate() }} />}
      {bookingForm && selected && <BookingFormModal booking={null} campaign={selected} campaigns={all} onClose={() => setBookingForm(false)} onSaved={(b) => { setBookingForm(false); setDetailId(b.id); flash.ok('Đã tạo booking.'); invalidate() }} />}
      {detailId && <BookingDetailModal id={detailId} canWrite={canWrite} campaigns={all} onClose={() => setDetailId(null)} />}
      {statusTarget && (
        <ConfirmModal title={statusTarget.to === 'active' ? 'Kích hoạt chiến dịch' : 'Đóng chiến dịch'} confirmLabel={statusTarget.to === 'active' ? 'Kích hoạt' : 'Đóng chiến dịch'} loading={changeStatus.isPending} error={changeStatus.error}
          onClose={() => { setStatusTarget(null); changeStatus.reset() }} onConfirm={() => changeStatus.mutate(statusTarget)}>
          {STATUS_COPY[statusTarget.to].map((t) => <p key={t}>{t}</p>)}
        </ConfirmModal>
      )}
      {delTarget && <ConfirmModal title="Xóa chiến dịch nháp" confirmLabel="Xóa" variant="danger" loading={remove.isPending} error={remove.error} onClose={() => setDelTarget(null)} onConfirm={() => remove.mutate(delTarget)}>Chiến dịch Nháp <strong>{delTarget.code}</strong> chưa có booking sẽ bị xóa hẳn. Chiến dịch khác chỉ Đóng được, không xóa, để giữ lịch sử.</ConfirmModal>}
    </>
  )
}
