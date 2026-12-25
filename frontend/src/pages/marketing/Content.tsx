import { useQuery } from '@tanstack/react-query'
import { Plus, Search } from 'lucide-react'
import { useEffect, useState } from 'react'
import { CONTENT_LABEL, CONTENT_TYPE_LABEL, type ContentItem, type ContentList } from '../../components/marketing-model'
import { ContentFormModal } from '../../components/marketing-money-forms'
import { ContentTable } from '../../components/marketing-tables'
import { DataNote, Flash, ReadOnlyNote, useBookingList, useCampaignList, useFlash, useInvalidateMk, useMkWrite } from '../../components/marketing-ui'
import { MarketingTasks } from '../../components/marketing-tasks'
import { Card, ErrorBox, Button, PageHeader, PeriodPicker, Spinner, Stat } from '../../components/ui'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtNum, fmtVnd } from '../../lib/format'
import { useKept } from '../../lib/kept'

/** Optional extra: per-video numbers (manual or file) with verification, used only by the optional commission. */
export function VideoMetrics() {
  const canWrite = useMkWrite()
  const { from, to } = usePeriod()
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const camps = useCampaignList()
  const bookings = useBookingList({})
  const [f, setF] = useKept('VideoMetrics.f', { type: '', status: '', campaign_id: '', source: '', inPeriod: false })
  const [search, setSearch] = useKept('VideoMetrics.search', '')
  const [q, setQ] = useState(() => search.trim())
  useEffect(() => { const t = window.setTimeout(() => setQ(search.trim()), 300); return () => window.clearTimeout(t) }, [search])
  const list = useQuery({
    queryKey: ['marketing', 'content', f, q, f.inPeriod ? from : '', f.inPeriod ? to : ''],
    queryFn: () => get<ContentList>('/marketing/content', {
      type: f.type || undefined, status: f.status || undefined, campaign_id: f.campaign_id || undefined, source: f.source || undefined, q: q || undefined,
      date_from: f.inPeriod ? from : undefined, date_to: f.inPeriod ? to : undefined,
    }),
  })
  const [form, setForm] = useState<{ item: ContentItem | null } | null>(null)
  const d = list.data
  const set = (k: keyof typeof f, v: string | boolean) => setF((s) => ({ ...s, [k]: v }))

  return (
    <>
      {canWrite && <div className="flex justify-end"><Button onClick={() => setForm({ item: null })}><Plus className="h-4 w-4" />Thêm số liệu video</Button></div>}
      <div className="space-y-4">
        {!canWrite && <ReadOnlyNote />}
        <Flash items={flash.items} />
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Stat label="Dự kiến / Đã đăng / Đã xác minh" value={`${d?.counts.planned ?? 0} / ${d?.counts.posted ?? 0} / ${d?.counts.verified ?? 0}`} />
          <Stat label="Lượt xem (đã đăng + xác minh)" value={fmtNum(d?.totals.views ?? 0)} sub="Từ dữ liệu nhập / nhập tay" />
          <Stat label="Đơn hàng" value={fmtNum(d?.totals.orders ?? 0)} />
          <Stat label="GMV" value={fmtVnd(d?.totals.gmv ?? 0)} sub="Hoa hồng (tùy chọn) chỉ tính trên video đã xác minh" />
        </div>
        <Card padded={false}>
          <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-5">
            <label className="field block sm:col-span-2 lg:col-span-1"><span>Tìm ID, tiêu đề, URL</span><div className="relative"><Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-300" aria-hidden /><input type="search" className="!pl-8" value={search} onChange={(e) => setSearch(e.target.value)} /></div></label>
            <label className="field block"><span>Loại</span><select value={f.type} onChange={(e) => set('type', e.target.value)}><option value="">Tất cả</option>{Object.entries(CONTENT_TYPE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            <label className="field block"><span>Trạng thái</span><select value={f.status} onChange={(e) => set('status', e.target.value)}><option value="">Tất cả</option>{Object.entries(CONTENT_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            <label className="field block"><span>Chiến dịch</span><select value={f.campaign_id} onChange={(e) => set('campaign_id', e.target.value)}><option value="">Tất cả</option>{(camps.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.code}</option>)}</select></label>
            <label className="field block"><span>Nguồn số liệu</span><select value={f.source} onChange={(e) => set('source', e.target.value)}><option value="">Tất cả</option><option value="manual">Nhập tay</option><option value="import">Từ file đã nhập</option></select></label>
          </div>
          {f.inPeriod && <div className="px-4 pb-2"><PeriodPicker /></div>}
          <label className="flex items-center gap-2 px-4 pb-3 text-sm"><input type="checkbox" checked={f.inPeriod} onChange={(e) => set('inPeriod', e.target.checked)} />Chỉ nội dung đăng trong kỳ đang chọn (nội dung Dự kiến chưa có ngày đăng sẽ bị ẩn)</label>
          {list.isLoading && <Spinner />}
          <div className="px-4 pb-3"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div>
          {d && <div className="p-2 pt-0"><ContentTable items={d.items} canWrite={canWrite} showBooking onChanged={(m) => { if (m) flash.ok(m); invalidate() }} onEdit={(c) => setForm({ item: c })} /></div>}
        </Card>
        <DataNote>{d?.note}</DataNote>
      </div>
      {form && <ContentFormModal item={form.item} bookings={bookings.data ?? []} onClose={() => setForm(null)} onSaved={() => { setForm(null); flash.ok('Đã lưu nội dung.'); invalidate() }} />}
    </>
  )
}

export default function Content() {
  const [tab, setTab] = useKept<'tasks' | 'videos'>('Content.tab', 'tasks')
  return (
    <>
      <PageHeader title="Video / LIVE / Follow-up" subtitle="Việc cần làm với KOC: hạn, người phụ trách, trạng thái và link bài đăng. Không bắt buộc có booking hay số liệu." />
      <div className="space-y-6">
        <div className="flex flex-wrap gap-2" role="tablist" aria-label="Chế độ xem">
          <Button size="sm" role="tab" aria-selected={tab === 'tasks'} variant={tab === 'tasks' ? 'primary' : 'secondary'} onClick={() => setTab('tasks')}>Công việc</Button>
          <Button size="sm" role="tab" aria-selected={tab === 'videos'} variant={tab === 'videos' ? 'primary' : 'secondary'} onClick={() => setTab('videos')}>Số liệu theo video (tùy chọn)</Button>
        </div>
        {tab === 'tasks' ? <MarketingTasks /> : <VideoMetrics />}
      </div>
    </>
  )
}
