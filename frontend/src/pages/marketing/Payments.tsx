import { useMutation, useQuery } from '@tanstack/react-query'
import { Download, Plus } from 'lucide-react'
import { useState } from 'react'
import { downloadCsv, PAY_KIND_LABEL, PAY_LABEL, type PaymentList, type Payment, type Reconcile } from '../../components/marketing-model'
import { PaymentFormModal } from '../../components/marketing-money-forms'
import { PaymentTable } from '../../components/marketing-tables'
import { Flash, ReadOnlyNote, StatusTag, useBookingList, useCampaignList, useFlash, useInvalidateMk, useMkWrite, usePartnerList } from '../../components/marketing-ui'
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'
import { useKept } from '../../lib/kept'

function PaymentsTab({ canWrite }: { canWrite: boolean }) {
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const bookings = useBookingList({})
  const kocs = usePartnerList('koc')
  const [f, setF] = useKept('PaymentsTab.f', { status: '', kind: '', koc_id: '', overdue: false })
  const set = (k: keyof typeof f, v: string | boolean) => setF((s) => ({ ...s, [k]: v }))
  const list = useQuery({
    queryKey: ['marketing', 'payments', f],
    queryFn: () => get<PaymentList>('/marketing/payments', { status: f.status || undefined, kind: f.kind || undefined, koc_id: f.koc_id || undefined, overdue: f.overdue || undefined }),
  })
  const [form, setForm] = useState<{ item: Payment | null } | null>(null)
  const t = list.data?.totals
  const changed = (msg: string, warnings?: string[]) => { if (warnings?.length) flash.warn(`${msg} ${warnings.join(' ')}`); else if (msg) flash.ok(msg); invalidate() }
  return (
    <div className="space-y-4">
      <Flash items={flash.items} />
      <div className="grid gap-4 sm:grid-cols-3">
        <Stat label="Chờ trả (đã lên lịch)" value={fmtVnd(t?.pending ?? 0)} /><Stat label="Đã trả (net, theo bộ lọc)" value={fmtVnd(t?.paid ?? 0)} />
        <Stat label="Quá hạn" value={fmtVnd(t?.overdue ?? 0)} tone={t?.overdue_count ? 'bad' : undefined} sub={`${t?.overdue_count ?? 0} khoản`} />
      </div>
      <Card padded={false}
        actions={canWrite ? <Button size="sm" onClick={() => setForm({ item: null })}><Plus className="h-3.5 w-3.5" />Ghi nhận khoản thanh toán</Button> : undefined}>
        <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="field block"><span>KOC</span><select value={f.koc_id} onChange={(e) => set('koc_id', e.target.value)}><option value="">Tất cả</option>{(kocs.data ?? []).map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}</select></label>
          <label className="field block"><span>Trạng thái</span><select value={f.status} onChange={(e) => set('status', e.target.value)}><option value="">Tất cả</option>{Object.entries(PAY_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <label className="field block"><span>Loại khoản</span><select value={f.kind} onChange={(e) => set('kind', e.target.value)}><option value="">Tất cả</option>{Object.entries(PAY_KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <label className="flex items-center gap-2 pt-6 text-sm"><input type="checkbox" checked={f.overdue} onChange={(e) => set('overdue', e.target.checked)} />Chỉ khoản quá hạn</label>
        </div>
        {list.isLoading && <Spinner />}
        <div className="px-4 pb-3"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div>
        {list.data && <div className="p-2 pt-0"><PaymentTable items={list.data.items} canWrite={canWrite} showKoc onChanged={changed} onEdit={(p) => setForm({ item: p })} /></div>}
      </Card>
      <Notice tone="info">Khoản đã trả là bất biến. Nhập nhầm thì ghi nhận khoản <strong>hoàn lại</strong> (nút "Hoàn lại") để đảo; lịch sử luôn được giữ. Tiền thực chi ở trang này là số để ghi nhận chi phí Marketing trong Tài chính &gt; Chi phí.</Notice>
      {form && <PaymentFormModal payment={form.item} bookings={bookings.data ?? []} onClose={() => setForm(null)} onSaved={(p) => { setForm(null); changed('Đã lưu khoản thanh toán.', p.warnings) }} />}
    </div>
  )
}

function ReconcileTab() {
  const camps = useCampaignList()
  const [campaign, setCampaign] = useKept('ReconcileTab.campaign', '')
  const [issues, setIssues] = useKept('ReconcileTab.issues', false)
  const rec = useQuery({ queryKey: ['marketing', 'reconcile', campaign, issues], queryFn: () => get<Reconcile>('/marketing/reconcile', { campaign_id: campaign || undefined, only_issues: issues || undefined }) })
  const exp = useMutation({ mutationFn: () => downloadCsv('/marketing/reconcile/export', { campaign_id: campaign || undefined, only_issues: issues ? 'true' : undefined }, 'doi-soat-koc.csv') })
  const d = rec.data
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <Stat label="Tổng phải trả" value={fmtVnd(d?.totals.total_due ?? 0)} sub="Phí cố định + hoa hồng + thưởng" /><Stat label="Đã trả" value={fmtVnd(d?.totals.paid ?? 0)} />
        <Stat label="Còn lại" value={fmtVnd(d?.totals.outstanding ?? 0)} sub={`Chờ trả đã lên lịch ${fmtVnd(d?.totals.pending ?? 0)}`} />
        <Stat label="Trả thừa" value={fmtVnd(d?.totals.overpaid ?? 0)} tone={d?.totals.overpaid ? 'bad' : undefined} />
        <Stat label="Quá hạn" value={fmtVnd(d?.totals.overdue_amount ?? 0)} tone={d?.totals.overdue_count ? 'bad' : undefined} sub={`${d?.totals.overdue_count ?? 0} khoản`} />
      </div>
      <Card padded={false} actions={<Button size="sm" variant="secondary" loading={exp.isPending} onClick={() => exp.mutate()}><Download className="h-3.5 w-3.5" />Xuất CSV</Button>}>
        <div className="flex flex-wrap items-end gap-3 p-4">
          <label className="field block w-64"><span>Chiến dịch</span><select value={campaign} onChange={(e) => setCampaign(e.target.value)}><option value="">Tất cả</option>{(camps.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.code}</option>)}</select></label>
          <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={issues} onChange={(e) => setIssues(e.target.checked)} />Chỉ booking còn chênh lệch / có vấn đề</label>
        </div>
        <div className="px-4"><ErrorBox error={exp.error} /></div>
        {rec.isLoading && <Spinner />}
        <div className="px-4 pb-3"><ErrorBox error={rec.error} onRetry={() => rec.refetch()} /></div>
        {d && d.items.length === 0 && <div className="p-4"><Empty>Không có booking nào cần đối soát.</Empty></div>}
        {d && d.items.length > 0 && (
          <Table paginate unit="dòng" head={[{ label: 'KOC' }, { label: 'Chiến dịch' }, { label: 'Trạng thái' }, { label: 'Phải trả', right: true }, { label: 'Đã trả', right: true }, { label: 'Chờ trả', right: true }, { label: 'Chưa lên lịch', right: true }, { label: 'Còn lại', right: true }, { label: 'Quá hạn', right: true }, { label: 'Vấn đề' }]}>
            {d.items.map((i) => (
              <tr key={i.booking_id}>
                <Td><div className="font-medium">{i.koc_name}</div><div className="text-xs text-ink-500">{i.handle ? `@${i.handle}` : ''}{i.agency_name ? ` · ${i.agency_name}` : ''}</div></Td>
                <Td>{i.campaign_code}<div className="text-xs text-ink-500">Hạn giao {fmtDate(i.due_date)}</div></Td>
                <Td><StatusTag kind="booking" value={i.status} /></Td>
                <Td right>{fmtNum(i.total_due)}</Td><Td right>{fmtNum(i.paid)}</Td><Td right>{fmtNum(i.pending)}</Td><Td right>{fmtNum(i.unscheduled)}</Td>
                <Td right className={`font-semibold ${i.outstanding < 0 ? 'text-rose-600' : i.outstanding > 0 ? 'text-amber-700' : 'text-emerald-600'}`}>{fmtNum(i.outstanding)}</Td>
                <Td right className={i.overdue_count ? 'text-rose-600' : ''}>{i.overdue_count ? `${fmtNum(i.overdue_amount)} (${i.overdue_count})` : '—'}</Td>
                <Td><div className="flex flex-wrap gap-1">{i.issues.map((x) => <Badge key={x} tone="red">{x}</Badge>)}</div></Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      {d && d.kocs.length > 0 && (
        <Card title="Tổng hợp theo KOC" padded={false}>
          <Table paginate unit="KOC" pageParam="p94" head={[{ label: 'KOC' }, { label: 'Booking', right: true }, { label: 'Phải trả', right: true }, { label: 'Đã trả', right: true }, { label: 'Còn lại', right: true }, { label: 'Trả thừa', right: true }, { label: 'Quá hạn', right: true }]}>
            {d.kocs.map((k) => <tr key={k.koc_partner_id}><Td>{k.koc_name}</Td><Td right>{k.bookings}</Td><Td right>{fmtNum(k.total_due)}</Td><Td right>{fmtNum(k.paid)}</Td><Td right>{fmtNum(k.outstanding)}</Td><Td right>{fmtNum(k.overpaid)}</Td><Td right>{fmtNum(k.overdue_amount)}</Td></tr>)}
          </Table>
        </Card>
      )}
      {d && <ul className="list-disc space-y-0.5 pl-5 text-xs text-ink-500">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
    </div>
  )
}

export default function Payments() {
  const canWrite = useMkWrite()
  const [tab, setTab] = useKept<'pay' | 'rec'>('Payments.tab', 'pay')
  return (
    <>
      <PageHeader title="Đối soát & thanh toán" subtitle="Phải trả, đã trả và còn lại theo từng KOC / booking; ghi nhận thanh toán và phát hiện quá hạn, trả thừa." />
      <div className="space-y-6">
        {!canWrite && <ReadOnlyNote />}
        <div role="tablist" aria-label="Đối soát và thanh toán" className="flex overflow-x-auto border-b border-ink-100">
          {([['pay', 'Thanh toán'], ['rec', 'Đối soát công nợ']] as const).map(([k, label]) => (
            <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={`whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium ${tab === k ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}>{label}</button>
          ))}
        </div>
        {tab === 'pay' ? <PaymentsTab canWrite={canWrite} /> : <ReconcileTab />}
      </div>
    </>
  )
}
