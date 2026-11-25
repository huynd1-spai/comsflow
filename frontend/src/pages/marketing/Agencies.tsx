import { useQuery } from '@tanstack/react-query'
import { ChevronDown, ChevronRight, Pencil, Plus, Search } from 'lucide-react'
import { Fragment, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { BookingDetailModal } from '../../components/marketing-booking-detail'
import { fmtRoi, type AgencyRow, type Booking } from '../../components/marketing-model'
import { DataNote, Flash, ReadOnlyNote, StatusTag, useBookingList, useCampaignList, useFlash, useInvalidateMk, useMkWrite } from '../../components/marketing-ui'
import type { PartnerDto } from '../../components/master-model'
import { PartnerFormModal } from '../../components/master-partner-form'
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { useAuth } from '../../context/AuthContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

function AgencyBookings({ id, onOpen }: { id: string; onOpen: (b: Booking) => void }) {
  const q = useBookingList({ agency_id: id })
  if (q.isLoading) return <Spinner />
  if (q.error) return <ErrorBox error={q.error} />
  const rows = (q.data ?? []).filter((b) => b.status !== 'cancelled')
  if (!rows.length) return <p className="p-3 text-sm text-ink-500">Agency này chưa có booking nào.</p>
  return (
    <Table head={[{ label: 'Chiến dịch' }, { label: 'KOC' }, { label: 'Trạng thái' }, { label: 'Hạn giao' }, { label: 'Phí cố định', right: true }, { label: 'Phải trả', right: true }, { label: 'Đã trả', right: true }, { label: 'Còn lại', right: true }, { label: '' }]}>
      {rows.map((b) => (
        <tr key={b.id}><Td>{b.campaign_code}</Td><Td>{b.koc_name}</Td><Td><StatusTag kind="booking" value={b.status} /></Td><Td>{fmtDate(b.due_date)}</Td>
          <Td right>{fmtNum(b.fixed_fee)}</Td><Td right>{fmtNum(b.money.total_due)}</Td><Td right>{fmtNum(b.money.paid)}</Td><Td right>{fmtNum(b.money.outstanding)}</Td>
          <Td right><Button size="sm" variant="secondary" onClick={() => onOpen(b)}>Chi tiết</Button></Td></tr>
      ))}
    </Table>
  )
}

export default function Agencies() {
  const canWrite = useMkWrite()
  const canMaster = !!useAuth().workspace?.can.master_write
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const [search, setSearch] = useState('')
  const [q, setQ] = useState('')
  useEffect(() => { const t = window.setTimeout(() => setQ(search.trim()), 300); return () => window.clearTimeout(t) }, [search])
  const list = useQuery({ queryKey: ['marketing', 'agencies', q], queryFn: () => get<{ items: AgencyRow[]; note: string }>('/marketing/agencies', { q: q || undefined }) })
  const rows = list.data?.items ?? []
  const camps = useCampaignList()
  const [open, setOpen] = useState<string | null>(null)
  const [detail, setDetail] = useState<string | null>(null)
  const [form, setForm] = useState<{ p: PartnerDto | null } | null>(null)
  const tot = rows.reduce((a, r) => ({ due: a.due + r.total_due, paid: a.paid + r.paid, out: a.out + r.outstanding }), { due: 0, paid: 0, out: 0 })

  function edit(a: AgencyRow) {
    void get<PartnerDto[]>('/master/partners', { type: 'agency', q: a.code }).then((ps) => { const p = ps.find((x) => x.id === a.id); if (p) setForm({ p }) })
  }

  return (
    <>
      <PageHeader title="Agency" subtitle="Agency là đối tác loại Agency trong Dữ liệu gốc. Theo dõi booking, phí và công nợ qua từng agency."
        actions={canMaster ? <Button onClick={() => setForm({ p: null })}><Plus className="h-4 w-4" />Thêm agency</Button> : undefined} />
      <div className="space-y-4">
        {!canWrite && <ReadOnlyNote />}
        <Notice tone="info">Gắn agency vào từng booking ở <Link to="/marketing/campaigns" className="font-medium underline">Booking &amp; chiến dịch</Link>. Công nợ tính trên mọi booking đã chốt của agency (không tính booking Nháp hoặc đã hủy).</Notice>
        <Flash items={flash.items} />
        <Card padded={false}>
          <div className="flex flex-wrap items-end justify-between gap-3 p-4">
            <label className="field block min-w-[14rem] flex-1"><span>Tìm theo mã hoặc tên agency</span>
              <div className="relative"><Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-300" aria-hidden /><input type="search" className="!pl-8" value={search} onChange={(e) => setSearch(e.target.value)} /></div>
            </label>
            <div className="text-sm text-ink-500">Tổng phải trả <strong className="num text-ink-800">{fmtNum(tot.due)}</strong> · đã trả <strong className="num text-ink-800">{fmtNum(tot.paid)}</strong> · còn lại <strong className="num text-ink-800">{fmtNum(tot.out)}</strong></div>
          </div>
          {list.isLoading && <Spinner />}
          <div className="px-4 pb-3"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div>
          {!list.isLoading && rows.length === 0 && <div className="p-4"><Empty>{q ? 'Không có agency khớp từ khóa.' : 'Chưa có agency. Thêm đối tác loại Agency để gắn vào booking.'}</Empty></div>}
          {rows.length > 0 && (
            <Table head={[{ label: 'Mở' }, { label: 'Agency' }, { label: 'KOC', right: true }, { label: 'Booking', right: true }, { label: 'Phí cố định', right: true }, { label: 'Phải trả', right: true }, { label: 'Đã trả', right: true }, { label: 'Còn lại', right: true }, { label: 'GMV (nhập)', right: true }, { label: 'ROI', right: true }, { label: 'Sửa' }]}>
              {rows.map((a) => (
                <Fragment key={a.id}>
                  <tr>
                    <Td><button aria-label={open === a.id ? 'Thu gọn' : 'Xem booking'} aria-expanded={open === a.id} className="rounded p-1 hover:bg-ink-100" onClick={() => setOpen(open === a.id ? null : a.id)}>{open === a.id ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}</button></Td>
                    <Td><div className="font-medium">{a.name}</div><div className="text-xs text-ink-500">{a.code}{a.phone ? ` · ${a.phone}` : ''}</div>{a.status === 'inactive' && <Badge tone="gray">Ngừng dùng</Badge>}</Td>
                    <Td right>{a.kocs}</Td><Td right>{a.bookings}</Td><Td right>{fmtNum(a.committed)}</Td><Td right>{fmtNum(a.total_due)}</Td><Td right>{fmtNum(a.paid)}</Td>
                    <Td right className={a.outstanding > 0 ? 'text-amber-700' : a.outstanding < 0 ? 'text-rose-600' : ''}>{fmtNum(a.outstanding)}</Td><Td right>{fmtNum(a.gmv)}</Td><Td right>{fmtRoi(a.roi)}</Td>
                    <Td right>{canMaster && <Button size="sm" variant="ghost" aria-label={`Sửa agency ${a.name}`} onClick={() => edit(a)}><Pencil className="h-3.5 w-3.5" /></Button>}</Td>
                  </tr>
                  {open === a.id && <tr><td colSpan={11} className="bg-ink-50/60 p-3"><AgencyBookings id={a.id} onOpen={(b) => setDetail(b.id)} /></td></tr>}
                </Fragment>
              ))}
            </Table>
          )}
        </Card>
        <DataNote>GMV / ROI từ dữ liệu nhập hoặc nhập tay. Phí cố định = cam kết; công nợ gồm hoa hồng tính trên nội dung đã xác minh.</DataNote>
      </div>
      {form && <PartnerFormModal partner={form.p} defaultType="agency" onClose={() => setForm(null)} onSaved={(p) => { setForm(null); flash.ok(`Đã lưu agency ${p.name}.`); invalidate() }} />}
      {detail && <BookingDetailModal id={detail} canWrite={canWrite} campaigns={camps.data ?? []} onClose={() => setDetail(null)} />}
    </>
  )
}
