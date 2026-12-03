// Report in the units of the team's V25 app: SKU lines, request cases and order codes, with the return ratio taken from the
// number of orders the owner types in by hand for exactly this period (the denominator), not from ERP sales.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { del, get, post, put } from '../lib/api'
import { fmtNum } from '../lib/format'
import { channelLabel } from './returns-model'
import { useReturnsAccess } from './returns-parts'
import { Badge, Button, Card, ErrorBox, Field, Notice, Spinner, Table, Td } from './ui'

interface Unit { sku_lines: number; cases: number; orders: number }
interface Report {
  from: string; to: string; channel: string; unfiltered: boolean; date_rules: string[]
  counts: Record<string, Unit | number>
  by_channel: { channel: string; returns: Unit; failed: Unit; redelivered: Unit; affected_orders: number }[]
  date_fallback: { cases: number; orders: number }
  denominator: { exists: boolean; id: string | null; total_orders: number | null; revision: number; note: string; reason: string; message: string }
  ratios: { return_order_rate: number | null; failed_order_rate: number | null; denominator_missing: boolean; shown: boolean }
  notes: string[]
}
const ROWS: [string, string][] = [
  ['all', 'Tất cả hồ sơ hoàn và đơn hủy/bom'], ['returns', 'Trả hàng / hoàn tiền'], ['return_with_goods', '  · trả hàng có hàng về'], ['refund_only', '  · chỉ hoàn tiền'],
  ['regular_refund', '    – chỉ hoàn tiền thường'], ['sample_refund', '    – hàng mẫu đủ điều kiện hoàn tiền'], ['failed', 'Đơn hủy / giao thất bại'], ['redelivered', '  · đã phát lại thành công cho khách'],
]
const pct = (v: number | null) => (v == null ? '—' : `${v.toLocaleString('vi-VN', { maximumFractionDigits: 2 })}%`)

export function V25Report({ from, to }: { from: string; to: string }) {
  const qc = useQueryClient()
  const { canManage } = useReturnsAccess()
  const [channel, setChannel] = useState('all')
  const [total, setTotal] = useState('')
  const [note, setNote] = useState('')
  const q = useQuery({ queryKey: ['returns', 'v25-report', from, to, channel], queryFn: () => get<Report>('/returns/v25/report', { from, to, channel }) })
  const d = q.data
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['returns'] }) }
  const save = useMutation({ meta: { success: 'Đã lưu mẫu số.' },
    mutationFn: () => (d?.denominator.exists
      ? put(`/returns/v25/denominators/${d.denominator.id}`, { revision: d.denominator.revision, total_orders: Number(total), note })
      : post('/returns/v25/denominators', { from, to, channel, total_orders: Number(total), note, revision: 0 })),
    onSuccess: () => { setTotal(''); refresh() } })
  const remove = useMutation({ meta: { success: 'Đã xóa mẫu số.' }, mutationFn: () => del(`/returns/v25/denominators/${d!.denominator.id}`, { revision: d!.denominator.revision }), onSuccess: refresh })
  return (
    <Card title="Báo cáo theo cách đếm của app V25" description="Ngày hoàn theo ngày khách yêu cầu; ngày hủy/bom theo ngày hủy. Không dùng giờ nhập file hay giờ nhận kho."
      actions={<select aria-label="Kênh" value={channel} onChange={(e) => setChannel(e.target.value)} className="!w-40"><option value="all">Mọi kênh</option><option value="tiktok">TikTok</option><option value="shopee">Shopee</option></select>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} />
      {d && (
        <div className="space-y-4">
          <Table head={[{ label: 'Nhóm' }, { label: 'Dòng SKU', right: true }, { label: 'Hồ sơ yêu cầu', right: true }, { label: 'Mã đơn', right: true }]}>
            {ROWS.map(([k, label]) => { const u = d.counts[k] as Unit; return <tr key={k}><Td className="whitespace-pre">{label}</Td><Td right>{fmtNum(u.sku_lines)}</Td><Td right>{fmtNum(u.cases)}</Td><Td right>{fmtNum(u.orders)}</Td></tr> })}
          </Table>
          {d.by_channel.length > 0 && <p className="text-sm text-ink-500">{d.by_channel.map((c) => `${channelLabel(c.channel)}: ${fmtNum(c.returns.orders)} đơn hoàn, ${fmtNum(c.failed.orders)} đơn hủy/bom`).join(' · ')}</p>}
          {d.date_fallback.cases > 0 && <Notice tone="info">{fmtNum(d.date_fallback.cases)} hồ sơ ({fmtNum(d.date_fallback.orders)} đơn) thiếu ngày hủy nên dùng ngày tạo đơn làm ngày báo cáo (đánh dấu dự phòng).</Notice>}

          <div className="rounded-lg border border-ink-100 p-3">
            <div className="flex flex-wrap items-center gap-2">
              <b>Mẫu số tỷ lệ hoàn</b>
              {d.denominator.exists ? <Badge tone="green">Đã nhập: {fmtNum(d.denominator.total_orders ?? 0)} đơn</Badge> : <Badge tone="amber">Chưa nhập</Badge>}
            </div>
            <p className="mt-1 text-sm text-ink-500">{d.denominator.message}</p>
            <div className="mt-2 grid gap-3 sm:grid-cols-3">
              <div className="rounded-lg bg-ink-50 p-2"><div className="text-xs text-ink-500">Tỷ lệ đơn hoàn</div><div className="num text-lg font-bold">{d.ratios.shown ? pct(d.ratios.return_order_rate) : '—'}</div></div>
              <div className="rounded-lg bg-ink-50 p-2"><div className="text-xs text-ink-500">Tỷ lệ hủy / bom</div><div className="num text-lg font-bold">{d.ratios.shown ? pct(d.ratios.failed_order_rate) : '—'}</div></div>
            </div>
            {canManage && (
              <div className="mt-3 flex flex-wrap items-end gap-2">
                <Field label={`Tổng đơn bán ${from} → ${to}${channel === 'all' ? '' : ` (${channelLabel(channel)})`}`}><input inputMode="numeric" className="num !w-40 text-right" value={total} onChange={(e) => setTotal(e.target.value.replace(/\D/g, ''))} /></Field>
                <Field label="Ghi chú" className="min-w-[10rem] flex-1"><input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
                <Button type="button" size="sm" disabled={!total} loading={save.isPending} onClick={() => save.mutate()}>{d.denominator.exists ? 'Cập nhật mẫu số' : 'Lưu mẫu số'}</Button>
                {d.denominator.exists && <Button type="button" size="sm" variant="ghost" loading={remove.isPending} onClick={() => remove.mutate()}>Xóa</Button>}
              </div>
            )}
            <ErrorBox error={save.error ?? remove.error} />
          </div>
          <p className="text-xs text-ink-500">{d.notes.join(' ')}</p>
        </div>
      )}
    </Card>
  )
}
