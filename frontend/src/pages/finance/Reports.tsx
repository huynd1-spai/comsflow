import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Eye, Lock, Plus, Trash2 } from 'lucide-react'
import { Fragment, useState } from 'react'
import { Badge, Button, Card, ChannelBadge, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { STATUS_LABEL, STATUS_TONE, type SnapshotDetail, type SnapshotRow } from '../../components/reports-types'
import { usePeriod } from '../../context/PeriodContext'
import { del, get, post } from '../../lib/api'
import { CHANNEL_LABEL, fmtDate, fmtNum, fmtPct, fmtVnd, profitClass } from '../../lib/format'

const fmtDateTime = (iso: string | null) => {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('vi-VN', { dateStyle: 'short', timeStyle: 'short' })
}
const isLocked = (s: SnapshotRow) => s.status === 'closed' || s.status === 'verified'

export default function Reports() {
  const qc = useQueryClient()
  const { from, to } = usePeriod()
  const list = useQuery({ queryKey: ['reports', 'list'], queryFn: () => get<SnapshotRow[]>('/reports') })
  const [creating, setCreating] = useState(false)
  const [channel, setChannel] = useState('all')
  const [title, setTitle] = useState('')
  const [detailId, setDetailId] = useState<string | null>(null)
  const [closing, setClosing] = useState<SnapshotRow | null>(null)
  const [ack, setAck] = useState(false)
  const [deleting, setDeleting] = useState<SnapshotRow | null>(null)

  const invalidate = () => { void qc.invalidateQueries({ queryKey: ['reports'] }) }
  const create = useMutation({
    mutationFn: () => post<SnapshotRow>('/reports', { channel, date_from: from, date_to: to, title: title.trim() }),
    onSuccess: () => { setCreating(false); setTitle(''); invalidate() },
  })
  const close = useMutation({
    mutationFn: (s: SnapshotRow) => post<SnapshotRow>(`/reports/${s.id}/close`, { acknowledge_provisional: ack }),
    onSuccess: () => { setClosing(null); setAck(false); invalidate() },
  })
  const remove = useMutation({
    mutationFn: (s: SnapshotRow) => del(`/reports/${s.id}`),
    onSuccess: () => { setDeleting(null); invalidate() },
  })

  const needAck = !!closing && closing.status === 'provisional' && (closing.channel === 'tiktok' || closing.channel === 'all')
  const rows = list.data ?? []

  return (
    <>
      <PageHeader title="Báo cáo đã lưu" subtitle="Bản chụp cố định của P&L tại thời điểm lưu. Nhập file hay sửa giả định về sau không làm thay đổi bản đã lưu."
        actions={<Button onClick={() => { setCreating(true); create.reset() }}><Plus className="h-4 w-4" />Lưu phiên bản mới</Button>} />
      <div className="space-y-4">
        <Notice tone="info">
          Mỗi lần lưu tạo một <b>phiên bản đóng băng</b> (số phiên bản tăng dần cho cùng kênh và kỳ). Bản <b>Tạm tính</b> được lưu khi dữ liệu còn thiếu. Bản <b>Đã khóa</b> không thể sửa hay xóa, kể cả khi can thiệp trực tiếp vào cơ sở dữ liệu (đã có chốt chặn ở tầng cơ sở dữ liệu).
        </Notice>
        {list.isLoading && <Spinner />}
        <ErrorBox error={list.error} onRetry={() => list.refetch()} />
        {list.data && rows.length === 0 && <Empty>Chưa có báo cáo nào được lưu. Chọn kỳ ở thanh trên rồi bấm “Lưu phiên bản mới”.</Empty>}
        {rows.length > 0 && (
          <Card padded={false}>
            <Table head={[{ label: 'Tiêu đề' }, { label: 'Kênh' }, { label: 'Kỳ' }, { label: 'Phiên bản', right: true }, { label: 'Trạng thái' }, { label: 'GMV', right: true }, { label: 'Lợi nhuận', right: true }, { label: 'Lưu lúc' }, { label: '' }]}>
              {rows.map((s) => (
                <tr key={s.id}>
                  <Td className="max-w-[16rem] break-words font-medium">{s.title}</Td>
                  <Td><ChannelBadge channel={s.channel} /></Td>
                  <Td className="whitespace-nowrap">{fmtDate(s.period_start)} → {fmtDate(s.period_end)}</Td>
                  <Td right>v{s.revision}</Td>
                  <Td><Badge tone={STATUS_TONE[s.status] ?? 'gray'}>{STATUS_LABEL[s.status] ?? s.status}</Badge>{s.closed_at && <div className="mt-0.5 text-[11px] text-ink-500">Khóa {fmtDateTime(s.closed_at)}</div>}</Td>
                  <Td right>{s.summary?.gmv == null ? '—' : fmtNum(s.summary.gmv)}</Td>
                  <Td right className={s.summary?.profit == null ? '' : profitClass(s.summary.profit)}>{s.summary?.profit == null ? '—' : fmtNum(s.summary.profit)}</Td>
                  <Td className="whitespace-nowrap">{fmtDateTime(s.created_at)}</Td>
                  <Td className="whitespace-nowrap">
                    <Button size="sm" variant="ghost" onClick={() => setDetailId(s.id)} aria-label={`Xem ${s.title}`}><Eye className="h-4 w-4" />Xem</Button>
                    {!isLocked(s) && <Button size="sm" variant="ghost" onClick={() => { setClosing(s); setAck(false); close.reset() }}><Lock className="h-4 w-4" />Khóa</Button>}
                    {!isLocked(s) && <Button size="sm" variant="ghost" onClick={() => { setDeleting(s); remove.reset() }} aria-label={`Xóa ${s.title}`}><Trash2 className="h-4 w-4 text-rose-600" /></Button>}
                  </Td>
                </tr>
              ))}
            </Table>
          </Card>
        )}
      </div>

      <Modal open={creating} onClose={() => setCreating(false)} title="Lưu phiên bản báo cáo mới"
        footer={<><Button variant="ghost" onClick={() => setCreating(false)}>Hủy</Button><Button loading={create.isPending} onClick={() => create.mutate()}>Lưu phiên bản</Button></>}>
        <div className="space-y-3 text-sm">
          <Field label="Kênh">
            <select value={channel} onChange={(e) => setChannel(e.target.value)}>
              <option value="all">Tất cả kênh</option><option value="tiktok">TikTok Shop</option><option value="shopee">Shopee</option><option value="retail">Bán lẻ</option>
            </select>
          </Field>
          <div>Kỳ: <b>{fmtDate(from)} → {fmtDate(to)}</b> <span className="text-ink-500">(đổi ở bộ chọn kỳ trên thanh đầu trang)</span></div>
          <Field label="Tiêu đề (không bắt buộc)"><input value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} placeholder={`Báo cáo ${channel} ${from} → ${to}`} /></Field>
          <Notice tone="info">Bản đã lưu được đóng băng: nhập file, sửa giá vốn hoặc đổi giả định sau đó <b>không</b> làm đổi bản này. Lưu lại cùng kênh và kỳ sẽ tạo phiên bản mới (số phiên bản tăng). Nếu dữ liệu chưa đủ, bản được đánh dấu “Tạm tính”.</Notice>
          <ErrorBox error={create.error} />
        </div>
      </Modal>

      <Modal open={!!closing} onClose={() => setClosing(null)} title="Khóa báo cáo"
        footer={<><Button variant="ghost" onClick={() => setClosing(null)}>Hủy</Button>
          <Button variant="danger" loading={close.isPending} disabled={needAck && !ack} onClick={() => closing && close.mutate(closing)}>Khóa báo cáo</Button></>}>
        {closing && (
          <div className="space-y-3 text-sm">
            <p>Khóa “<b>{closing.title}</b>” (v{closing.revision}). Sau khi khóa, báo cáo <b>không thể sửa hoặc xóa</b>, kể cả khi can thiệp trực tiếp vào cơ sở dữ liệu. Muốn thay đổi phải lưu phiên bản mới.</p>
            {closing.status === 'provisional' && (closing.channel === 'shopee' || closing.channel === 'retail') && (
              <Notice tone="danger">Báo cáo tạm tính của {CHANNEL_LABEL[closing.channel]} chưa đủ nguồn dữ liệu nên máy chủ sẽ từ chối khóa. Bổ sung dữ liệu rồi lưu phiên bản mới.</Notice>
            )}
            {needAck && (
              <Notice tone="warning">
                Báo cáo này đang ở trạng thái <b>Tạm tính</b> (thiếu điều kiện nguồn).
                <label className="mt-2 flex items-start gap-2 font-medium"><input type="checkbox" className="mt-1" checked={ack} onChange={(e) => setAck(e.target.checked)} />Tôi xác nhận vẫn khóa báo cáo tạm tính này</label>
              </Notice>
            )}
            <ErrorBox error={close.error} />
          </div>
        )}
      </Modal>

      <Modal open={!!deleting} onClose={() => setDeleting(null)} title="Xóa báo cáo"
        footer={<><Button variant="ghost" onClick={() => setDeleting(null)}>Hủy</Button><Button variant="danger" loading={remove.isPending} onClick={() => deleting && remove.mutate(deleting)}>Xóa báo cáo</Button></>}>
        {deleting && (
          <div className="space-y-2 text-sm">
            <p>Xóa “<b>{deleting.title}</b>” (v{deleting.revision}). Hành động này không hoàn tác được. Báo cáo đã khóa không thể xóa.</p>
            <ErrorBox error={remove.error} />
          </div>
        )}
      </Modal>

      {detailId && <DetailModal id={detailId} onClose={() => setDetailId(null)} />}
    </>
  )
}

function DetailModal({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ['reports', 'detail', id], queryFn: () => get<SnapshotDetail>(`/reports/${id}`) })
  const s = q.data
  const d = s?.data
  return (
    <Modal open wide onClose={onClose} title={s ? `${s.title} (v${s.revision})` : 'Chi tiết báo cáo'} footer={<Button variant="ghost" onClick={onClose}>Đóng</Button>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {s && d && (
        <div className="space-y-4 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <ChannelBadge channel={s.channel} /><Badge tone={STATUS_TONE[s.status] ?? 'gray'}>{STATUS_LABEL[s.status] ?? s.status}</Badge>
            <span>{fmtDate(s.period_start)} → {fmtDate(s.period_end)}</span>
            {d.taken_at && <span className="text-ink-500">· chụp lúc {fmtDateTime(d.taken_at)}</span>}
          </div>
          <Notice tone={isLocked(s) ? 'success' : 'info'}>
            {isLocked(s) ? 'Báo cáo đã khóa: không thể sửa hoặc xóa, kể cả trực tiếp trong cơ sở dữ liệu.' : 'Đây là bản chụp cố định; số liệu không đổi dù dữ liệu nguồn thay đổi sau đó.'}
            {s.status === 'provisional' && ' Bản này lưu khi dữ liệu còn thiếu nên chỉ là số tạm tính.'}
          </Notice>
          <div className="rounded-lg border border-ink-100">
            <Table head={[{ label: 'Kênh' }, { label: 'GMV', right: true }, { label: 'Giá vốn', right: true }, { label: 'ADS', right: true }, { label: 'Phí và vận hành', right: true }, { label: 'LN gốc', right: true }, { label: 'Chi phí bổ sung', right: true }, { label: 'LN điều chỉnh', right: true }, { label: 'Dữ liệu' }]}>
              {d.channels.map((c) => (
                <tr key={c.channel}>
                  <Td><ChannelBadge channel={c.channel} /></Td><Td right>{fmtNum(c.gmv)}</Td><Td right>{fmtNum(c.cogs)}</Td><Td right>{fmtNum(c.ads)}</Td><Td right>{fmtNum(c.fees + c.other_direct)}</Td>
                  <Td right>{fmtNum(c.profit_base)}</Td><Td right>{fmtNum(c.additional_expense)}</Td><Td right className={`font-semibold ${profitClass(c.profit)}`}>{fmtNum(c.profit)}</Td>
                  <Td>{c.ready ? <Badge tone="green">Đủ</Badge> : <Badge tone="amber">Thiếu</Badge>}</Td>
                </tr>
              ))}
              <tr className="bg-ink-50 font-semibold"><Td>Tổng</Td><Td right>{fmtNum(d.total.gmv)}</Td><Td right>{fmtNum(d.total.cogs)}</Td><Td right>{fmtNum(d.total.ads)}</Td><Td right>{fmtNum((d.total.fees ?? 0) + (d.total.other_direct ?? 0))}</Td>
                <Td right>{fmtNum(d.total.profit_base)}</Td><Td right>{fmtNum(d.total.additional_expense)}</Td><Td right className={profitClass(d.total.profit)}>{fmtNum(d.total.profit)}</Td><Td /></tr>
            </Table>
          </div>
          {d.total.gmv > 0 && <div className="text-xs text-ink-500">Biên lợi nhuận điều chỉnh: {fmtPct(d.total.profit / d.total.gmv)} GMV</div>}

          {d.channels.some((c) => c.warnings.length > 0) && (
            <div>
              <div className="mb-1 font-medium">Cảnh báo tại thời điểm lưu</div>
              <ul className="space-y-1">{d.channels.flatMap((c) => c.warnings.map((w) => ({ c: c.channel, w }))).map((x, i) => <li key={i} className="flex gap-2"><ChannelBadge channel={x.c} /><span>{x.w}</span></li>)}</ul>
            </div>
          )}

          <div>
            <div className="mb-1 font-medium">Phân bổ chi phí bổ sung đã dùng ({fmtVnd(d.expense_allocation.total)})</div>
            {d.expense_allocation.lines.length === 0 ? <div className="text-ink-500">Không có chi phí được phân bổ.</div> : (
              <div className="rounded-lg border border-ink-100">
                <Table head={[{ label: 'Khoản chi' }, { label: 'Loại' }, { label: 'Kênh' }, { label: 'Số tiền', right: true }]}>
                  {d.expense_allocation.lines.map((l, i) => <tr key={i}><Td>{l.name}</Td><Td>{l.kind}</Td><Td><ChannelBadge channel={l.channel} /></Td><Td right>{fmtNum(l.amount)}</Td></tr>)}
                </Table>
              </div>
            )}
            {d.expense_allocation.unmatched.length > 0 && <ul className="mt-2 list-disc pl-5 text-amber-800">{d.expense_allocation.unmatched.map((u, i) => <li key={i}>{u.name}: {u.reason ?? 'thiếu căn cứ phân bổ'}</li>)}</ul>}
          </div>

          <div>
            <div className="mb-1 font-medium">Giả định đã dùng khi lưu</div>
            <div className="grid gap-3 sm:grid-cols-3">
              {Object.entries(d.settings).map(([grp, vals]) => (
                <div key={grp} className="rounded-lg bg-ink-50 p-3">
                  <div className="mb-1 text-xs font-semibold uppercase text-ink-500">{grp === 'tiktok' ? 'TikTok' : grp === 'shopee' ? 'Shopee' : 'Dùng chung'}</div>
                  <dl className="grid grid-cols-[1fr_auto] gap-x-2 text-xs">{Object.entries(vals).map(([k, v]) => <Fragment key={k}><dt className="text-ink-500">{k}</dt><dd className="num text-right">{String(v)}</dd></Fragment>)}</dl>
                </div>
              ))}
            </div>
            {d.calculation && <div className="mt-1 text-xs text-ink-500">Phiên bản công thức: {d.calculation}</div>}
          </div>
        </div>
      )}
    </Modal>
  )
}
