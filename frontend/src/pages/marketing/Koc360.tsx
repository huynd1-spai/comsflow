import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { BookingDetailModal } from '../../components/marketing-booking-detail'
import { AccountFormModal } from '../../components/marketing-forms'
import { KocProfileModal } from '../../components/marketing-koc-forms'
import type { Account } from '../../components/marketing-model'
import { CHANNEL_FIELDS, GMV_MODES, SOURCE_LABEL, SOURCE_TONE, actionLabel, batchLabel, historyDetail, numOr, sampleTone, vndOr, type Koc360 as Data } from '../../components/marketing-ref-model'
import { ConfirmModal, Flash, StatusTag, useCampaignList, useFlash, useInvalidateMk, useMkWrite } from '../../components/marketing-ui'
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td, Copyable, ActionMenu } from '../../components/ui'
import { del, get } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd, fmtStamp } from '../../lib/format'
import { useKept } from '../../lib/kept'

const TABS = [['overview', 'Tổng quan'], ['accounts', 'Tài khoản TikTok'], ['bookings', 'Booking'], ['samples', 'Hàng mẫu'], ['gmv', 'GMV TikTok'], ['content', 'Video / LIVE'], ['history', 'Lịch sử']] as const

function Rows({ items }: { items: [string, React.ReactNode][] }) {
  return <dl className="divide-y divide-ink-100 text-sm">{items.map(([k, v]) => <div key={k} className="flex justify-between gap-4 py-1.5"><dt className="text-ink-500">{k}</dt><dd className="num text-right font-medium">{v || '—'}</dd></div>)}</dl>
}

export default function Koc360() {
  const { kocId = '' } = useParams()
  const canWrite = useMkWrite()
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const camps = useCampaignList()
  const [tab, setTab] = useKept<(typeof TABS)[number][0]>('Koc360.tab', 'overview')
  const [batch, setBatch] = useKept('Koc360.batch', '')
  const [mode, setMode] = useKept('Koc360.mode', 'historical')
  const [edit, setEdit] = useState(false)
  const [account, setAccount] = useState<{ a: Account | null } | null>(null)
  const [delAcc, setDelAcc] = useState<Account | null>(null)
  const [booking, setBooking] = useState<string | null>(null)
  const q = useQuery({ queryKey: ['marketing', 'koc360', kocId, batch, mode], queryFn: () => get<Data>(`/marketing/koc-profiles/${kocId}/360`, { batch_id: batch, mode }) })
  const remove = useMutation({ mutationFn: (a: Account) => del(`/marketing/accounts/${a.id}`), onSuccess: () => { setDelAcc(null); flash.ok('Đã xóa tài khoản.'); invalidate() } })
  const d = q.data
  const p = d?.profile
  const m = d?.affiliate.metric
  const b = d?.affiliate.batch

  return (
    <>
      <Link to="/marketing/kocs" className="mb-2 inline-flex items-center gap-1 text-sm text-brand-700 hover:underline"><ArrowLeft className="h-4 w-4" />Danh sách KOC</Link>
      <PageHeader title={p ? p.name : 'Hồ sơ KOC 360°'} subtitle={p ? `${p.username ? `@${p.username}` : 'Chưa có username'} · ${p.code} · ${p.owner_name || 'Chưa phân công'}` : undefined}
        actions={canWrite && p ? <Button onClick={() => setEdit(true)}><Pencil className="h-4 w-4" />Chỉnh sửa hồ sơ</Button> : undefined} />
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && p && (
        <div className="space-y-6">
          <Flash items={flash.items} />
          <div className="flex flex-wrap gap-2"><Badge tone={SOURCE_TONE[p.source_type]}>{SOURCE_LABEL[p.source_type]}</Badge>{p.crm_status && <Badge tone="blue">{p.crm_status}</Badge>}{p.status === 'inactive' && <Badge tone="gray">Lưu trữ</Badge>}</div>
          {!p.has_profile && <Notice tone="info">KOC này tạo từ Dữ liệu gốc và chưa có hồ sơ KOC. Bấm "Chỉnh sửa hồ sơ" để bổ sung.</Notice>}
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
            <Stat label="Đơn mẫu" value={fmtNum(d.cards.sample_orders)} sub="Không tính đơn đã hủy" />
            <Stat label="Sản phẩm mẫu" value={fmtNum(d.cards.units)} />
            <Stat label="Chi phí hợp tác (ghi nhận)" value={fmtVnd(d.cards.coop_cost)} sub={`Đã trả ${fmtVnd(d.cards.paid)} · toàn thời gian`} />
            <Stat label="GMV toàn kênh 30 ngày" value={vndOr(d.cards.channel_gmv_30d, 'Chưa nhập')} sub="Nhập tay · cả kênh KOC" />
            <Stat label="GMV Affiliate / kỳ báo cáo" value={vndOr(d.cards.affiliate_gmv)} sub={b ? batchLabel(b) : 'Chưa có báo cáo'} />
          </div>
          <Card padded={false}>
            <div role="tablist" className="flex overflow-x-auto border-b border-ink-100 px-2">
              {TABS.map(([k, label]) => <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={`whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${tab === k ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}>{label}</button>)}
            </div>
            <div className="p-4">
              {tab === 'overview' && <Rows items={[['Nguồn booking', p.source_label], ['Agency', p.agency_name], ['Nhân viên phụ trách', p.owner_name], ['Trạng thái KOC', p.crm_status], ['Followers', numOr(p.followers, '—')], ['Số điện thoại', p.phone], ['Email', p.email], ['Người liên hệ', p.contact_name], ['Tỉnh / Thành', p.city],
                ['Link TikTok', p.tiktok_url ? <a href={p.tiktok_url} target="_blank" rel="noopener noreferrer" className="text-brand-700 underline">Mở kênh</a> : ''], ['Ghi chú', p.notes]]} />}
              {tab === 'accounts' && (
                <div className="space-y-3">
                  {p.accounts.length === 0 ? <Empty>Chưa có tài khoản TikTok.</Empty> : (
                    <Table head={[{ label: 'Handle' }, { label: 'Vai trò' }, { label: 'Followers', right: true }, { label: 'Ghi chú' }, { label: 'Thao tác', right: true }]}>
                      {p.accounts.map((a) => <tr key={a.id}><Td>@{a.handle}</Td><Td>{a.handle === p.username ? <Badge tone="brand">Username chính</Badge> : 'Tài khoản phụ / alias'}{a.status === 'inactive' && <Badge tone="gray">Ngừng dùng</Badge>}</Td><Td right>{fmtNum(a.followers)}</Td><Td>{a.note || '—'}</Td>
                        <Td right>{canWrite && <ActionMenu label={`Thao tác với @${a.handle}`} actions={[
                          { label: 'Sửa tài khoản', icon: Pencil, onSelect: () => setAccount({ a }) },
                          a.handle !== p.username && { label: 'Xóa tài khoản', icon: Trash2, danger: true, onSelect: () => { remove.reset(); setDelAcc(a) } },
                        ]} />}</Td></tr>)}
                    </Table>
                  )}
                  {canWrite && <Button size="sm" variant="secondary" onClick={() => setAccount({ a: null })}><Plus className="h-3.5 w-3.5" />Gắn tài khoản TikTok</Button>}
                  <p className="text-xs text-ink-500">GMV Affiliate của mọi tài khoản được cộng gộp cho KOC. Mỗi username chỉ thuộc một KOC.</p>
                </div>
              )}
              {tab === 'bookings' && (d.bookings.length === 0 ? <Empty>Chưa có booking.</Empty> : (
                <Table paginate unit="booking" pageParam="p81" head={[{ label: 'Chiến dịch' }, { label: 'Loại' }, { label: 'Thời gian' }, { label: 'Trạng thái' }, { label: 'Booking fee', right: true }, { label: 'Agency fee', right: true }, { label: 'Đã trả', right: true }, { label: '' }]}>
                  {d.bookings.map((x) => <tr key={x.id}><Td>{x.campaign_code ?? x.campaign_name ?? '—'}</Td><Td>{SOURCE_LABEL[x.booking_type]}</Td><Td>{fmtDate(x.start_date)} – {fmtDate(x.end_date)}</Td><Td><StatusTag kind="booking" value={x.status} /></Td><Td right>{fmtNum(x.fixed_fee)}</Td><Td right>{fmtNum(x.agency_fee)}</Td><Td right>{fmtNum(x.money.paid)}</Td><Td right><Button size="sm" variant="secondary" onClick={() => setBooking(x.id)}>Chi tiết</Button></Td></tr>)}
                </Table>
              ))}
              {tab === 'samples' && (d.samples.length === 0 ? <Empty>Chưa có đơn mẫu. <Link to="/marketing/samples" className="text-brand-700 underline">Tạo đơn mẫu</Link></Empty> : (
                <Table paginate unit="đơn" pageParam="p86" head={[{ label: 'Mã đơn' }, { label: 'Ngày tạo' }, { label: 'Sản phẩm' }, { label: 'Vận đơn' }, { label: 'Tổng chi phí', right: true }, { label: 'Trạng thái' }]}>
                  {d.samples.map((s) => <tr key={s.id}><Td><Copyable value={s.code} label="mã đơn mẫu">{s.code}</Copyable></Td><Td>{fmtDate(s.created_date)}</Td><Td><span className="text-xs">{s.items.map((i) => `${i.sku_code || i.product_code} × ${i.qty}`).join(', ')}</span></Td><Td>{s.tracking || '—'}</Td><Td right>{fmtNum(s.total_cost)}</Td><Td><Badge tone={sampleTone(s.status)}>{s.status}</Badge></Td></tr>)}
                </Table>
              ))}
              {tab === 'gmv' && (
                <div className="grid gap-4 lg:grid-cols-2">
                  <section className="rounded-lg border border-amber-200 p-3">
                    <h3 className="mb-1 flex flex-wrap items-center gap-2 text-sm font-semibold">Toàn kênh KOC · 30 ngày <Badge tone="amber">NHẬP TAY</Badge></h3>
                    <p className="mb-2 text-xs text-ink-500">Cả kênh của KOC, mọi shop. Kỳ: {p.channel_period ? `${fmtDate(p.channel_period.from)} – ${fmtDate(p.channel_period.to)}` : 'chưa có ngày chốt'}.</p>
                    <Rows items={[...CHANNEL_FIELDS.map(([k, label]): [string, string] => [label, k === 'channel_orders_30d' ? numOr(p[k], 'Chưa nhập') : vndOr(p[k], 'Chưa nhập')]), ['Ngày chốt số liệu', p.channel_metrics_as_of ? fmtDate(p.channel_metrics_as_of) : 'Chưa có']]} />
                    {p.channel_metrics_source_url && <a href={p.channel_metrics_source_url} target="_blank" rel="noopener noreferrer" className="mt-2 inline-block text-sm text-brand-700 underline">Xem minh chứng</a>}
                  </section>
                  <section className="rounded-lg border border-sky-200 p-3">
                    <h3 className="mb-1 flex flex-wrap items-center gap-2 text-sm font-semibold">Doanh số bán cho shop{b ? ` ${b.shop_name}` : ''} <Badge tone="blue">BÁO CÁO CREATOR LIST</Badge></h3>
                    <div className="mb-2 grid gap-2 sm:grid-cols-2">
                      <label className="field block"><span>Kỳ báo cáo</span><select value={batch} onChange={(e) => setBatch(e.target.value)}><option value="">Kỳ mới nhất</option>{d.affiliate.batches.map((x) => <option key={x.id} value={x.id}>{batchLabel(x)}</option>)}</select></label>
                      <label className="field block"><span>Cách phân loại</span><select value={mode} onChange={(e) => setMode(e.target.value)}>{GMV_MODES.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}</select></label>
                    </div>
                    {m && b ? <Rows items={[['GMV Affiliate', fmtVnd(m.gmv)], ['GMV LIVE', fmtVnd(m.live_gmv)], ['GMV Video', fmtVnd(m.video_gmv)], ['GMV thẻ sản phẩm', fmtVnd(m.card_gmv)], ['Đơn Affiliate', fmtNum(m.orders)], ['Hoa hồng ước tính (không phải chi phí)', fmtVnd(m.commission)], ['Hoàn tiền', fmtVnd(m.refund)], ['Phân vào nhóm', SOURCE_LABEL[m.group]], ['Username khớp', m.usernames.map((u) => `@${u}`).join(', ')], ['File', b.filename]]} />
                      : <Empty>{b ? 'Không có dòng nào của KOC này trong báo cáo đã chọn.' : 'Chưa nhập báo cáo Creator List.'}</Empty>}
                    <p className="mt-2 text-xs text-ink-500">{d.affiliate.note}</p>
                  </section>
                </div>
              )}
              {tab === 'content' && (
                <div className="space-y-4">
                  {d.tasks.length === 0 ? <Empty>Chưa có công việc Video / LIVE / Follow-up. <Link to="/marketing/content" className="text-brand-700 underline">Thêm công việc</Link></Empty> : (
                    <Table paginate unit="công việc" pageParam="p113" head={[{ label: 'Nội dung' }, { label: 'Hình thức' }, { label: 'Hạn' }, { label: 'Phụ trách' }, { label: 'Trạng thái' }, { label: 'Link' }]}>
                      {d.tasks.map((t) => <tr key={t.id}><Td>{t.title || '—'}</Td><Td>{t.type_label}</Td><Td>{fmtDate(t.deadline)} {t.overdue && <Badge tone="red">Quá hạn</Badge>}</Td><Td>{t.owner_name || '—'}</Td><Td>{t.status}</Td><Td>{t.url ? <a href={t.url} target="_blank" rel="noopener noreferrer" className="text-brand-700 underline">Mở</a> : '—'}</Td></tr>)}
                    </Table>
                  )}
                  {d.videos.length > 0 && <p className="text-sm text-ink-500">Có {d.videos.length} dòng số liệu theo video (phần tùy chọn, xem ở trang Video / LIVE / Follow-up).</p>}
                </div>
              )}
              {tab === 'history' && (d.history.length === 0 ? <Empty>Chưa có thay đổi nào được ghi.</Empty> : (
                <Table paginate unit="thao tác" pageParam="p121" head={[{ label: 'Thời gian' }, { label: 'Người thực hiện' }, { label: 'Thao tác' }, { label: 'Chi tiết' }]}>
                  {d.history.map((h) => <tr key={h.id}><Td>{fmtStamp(h.at)}</Td><Td>{h.actor || '—'}</Td><Td>{actionLabel(h.action)}</Td><Td><span className="text-xs">{historyDetail(h) || '—'}</span></Td></tr>)}
                </Table>
              ))}
            </div>
          </Card>
        </div>
      )}
      {edit && p && <KocProfileModal koc={p} onClose={() => setEdit(false)} onSaved={() => { setEdit(false); flash.ok('Đã lưu hồ sơ.'); invalidate() }} />}
      {account && p && <AccountFormModal account={account.a} partner={{ id: p.id, name: p.name }} onClose={() => setAccount(null)} onSaved={() => { setAccount(null); flash.ok('Đã lưu tài khoản TikTok.'); invalidate() }} />}
      {delAcc && <ConfirmModal title="Xóa tài khoản TikTok" confirmLabel="Xóa tài khoản" variant="danger" loading={remove.isPending} error={remove.error} onClose={() => setDelAcc(null)} onConfirm={() => remove.mutate(delAcc)}>Xóa tài khoản <strong>@{delAcc.handle}</strong>. GMV của username này trong báo cáo sẽ không còn tính cho KOC.</ConfirmModal>}
      {booking && <BookingDetailModal id={booking} canWrite={canWrite} campaigns={camps.data ?? []} onClose={() => setBooking(null)} />}
    </>
  )
}
