import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { BellOff, Check, RotateCcw } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Stat, Table, Td, Pagination } from '../../components/ui'
import { RulesPanel } from '../../components/bi-rules'
import { SeverityBadge, moduleName } from '../../components/bi-parts'
import { fmtDateTime, type AckInfo, type AlertItem, type AlertsResponse, type Severity } from '../../components/bi-model'
import { useAuth } from '../../context/AuthContext'
import { usePeriod } from '../../context/PeriodContext'
import { del, get, post } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'
import { useKept } from '../../lib/kept'
import { usePageSize } from '../../lib/prefs'

type Tab = 'alerts' | 'rules' | 'history'
const SNOOZE = [['', 'Không hẹn lại (ẩn cho tới khi điều kiện thay đổi)'], ['1', 'Hoãn 1 ngày'], ['3', 'Hoãn 3 ngày'], ['7', 'Hoãn 7 ngày'], ['30', 'Hoãn 30 ngày']] as const

function AckModal({ alert, from, to, onClose }: { alert: AlertItem | null; from: string; to: string; onClose: () => void }) {
  const qc = useQueryClient()
  const [note, setNote] = useState('')
  const [snooze, setSnooze] = useState('')
  const save = useMutation({ meta: { success: 'Đã xác nhận cảnh báo.' },
    mutationFn: () => post('/bi/alerts/ack', { module: alert!.module, code: alert!.code, fingerprint: alert!.fingerprint, date_from: from, date_to: to, note, snooze_days: snooze ? Number(snooze) : null }),
    onSuccess: () => { setNote(''); setSnooze(''); void qc.invalidateQueries({ queryKey: ['bi'] }); onClose() },
  })
  return (
    <Modal open={!!alert} title="Xác nhận đã xử lý / theo dõi cảnh báo" onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Hủy</Button><Button loading={save.isPending} onClick={() => save.mutate()}><Check className="h-4 w-4" />Xác nhận</Button></>}>
      {alert && (
        <div className="space-y-3">
          <p className="text-sm"><SeverityBadge severity={alert.severity} /> <span className="ml-1">{alert.message}</span></p>
          <Notice tone="info">Cảnh báo bị ẩn khỏi danh sách và dashboard cho tới khi điều kiện thay đổi (mức độ hoặc số liệu trong nội dung khác đi) hoặc hết thời gian hoãn. Việc xác nhận được ghi vào lịch sử và Audit log, có thể hoàn tác.</Notice>
          <Field label="Hoãn"><select value={snooze} onChange={(e) => setSnooze(e.target.value)}>{SNOOZE.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
          <Field label="Ghi chú (đã làm gì / ai phụ trách)"><textarea rows={3} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} /></Field>
          <ErrorBox error={save.error} />
        </div>
      )}
    </Modal>
  )
}

function AckHistory() {
  const qc = useQueryClient()
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = usePageSize()
  const q = useQuery({ queryKey: ['bi', 'acks', page, pageSize], queryFn: () => get<{ total: number; items: AckInfo[] }>('/bi/alerts/acks', { limit: pageSize, offset: (page - 1) * pageSize }) })
  const undo = useMutation({ meta: { success: 'Đã hoàn tác xác nhận cảnh báo.' }, mutationFn: (id: number) => del(`/bi/alerts/ack/${id}`), onSuccess: () => { void qc.invalidateQueries({ queryKey: ['bi'] }) } })
  const { workspace } = useAuth()
  const canAck = !!workspace?.can.master_write
  if (q.isLoading) return <Spinner />
  return (
    <div className="space-y-3">
      <ErrorBox error={q.error ?? undo.error} />
      {(q.data?.items.length ?? 0) === 0 ? <Empty>Chưa có cảnh báo nào được xác nhận.</Empty> : (
        <>
          <Table head={[{ label: 'Lúc' }, { label: 'Người xác nhận' }, { label: 'Cảnh báo' }, { label: 'Ghi chú' }, { label: 'Trạng thái' }, { label: '' }]}>
            {q.data!.items.map((a) => (
              <tr key={a.id}>
                <Td className="whitespace-nowrap">{fmtDateTime(a.acknowledged_at)}</Td>
                <Td>{a.acknowledged_by_name ?? '—'}</Td>
                <Td><SeverityBadge severity={a.severity} /> <span className="ml-1">{a.message}</span></Td>
                <Td>{a.note || '—'}</Td>
                <Td>
                  {a.revoked_at ? <Badge tone="gray">Đã hoàn tác</Badge> : a.snooze_until ? (a.expired ? <Badge tone="amber">Hết hạn hoãn</Badge> : <Badge tone="blue">Hoãn tới {fmtDate(a.snooze_until)}</Badge>) : <Badge tone="green">Đã xác nhận</Badge>}
                </Td>
                <Td>{canAck && a.active && <Button size="sm" variant="ghost" loading={undo.isPending} onClick={() => undo.mutate(a.id)}><RotateCcw className="h-3.5 w-3.5" />Hoàn tác</Button>}</Td>
              </tr>
            ))}
          </Table>
          <Pagination page={page} pageSize={pageSize} total={q.data!.total} unit="bản ghi" busy={q.isFetching} onPage={setPage} onPageSize={(n) => { setPageSize(n); setPage(1) }} />
        </>
      )}
    </div>
  )
}

export default function BiAlerts() {
  const { from, to } = usePeriod()
  const { workspace } = useAuth()
  const can = workspace?.can
  const [tab, setTab] = useKept<Tab>('tab', 'alerts')
  const [showAll, setShowAll] = useKept('showAll', false)
  const [sev, setSev] = useKept<Severity | ''>('BiAlerts.sev', '')
  const [acking, setAcking] = useState<AlertItem | null>(null)
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['bi', 'alerts', from, to, showAll], queryFn: () => get<AlertsResponse>('/bi/alerts', { date_from: from, date_to: to, show: showAll ? 'all' : 'active' }) })
  const undo = useMutation({ meta: { success: 'Đã hoàn tác xác nhận cảnh báo.' }, mutationFn: (id: number) => del(`/bi/alerts/ack/${id}`), onSuccess: () => { void qc.invalidateQueries({ queryKey: ['bi'] }) } })
  const d = q.data
  const items = (d?.alerts ?? []).filter((a) => !sev || a.severity === sev)

  return (
    <>
      <PageHeader title="Cảnh báo bất thường" subtitle={`Kỳ ${fmtDate(from)} – ${fmtDate(to)}. Gộp cảnh báo của các phân hệ với quy tắc bất thường do bạn đặt.`} />
      <div className="space-y-6">
        <div role="tablist" aria-label="Mục cảnh báo" className="flex gap-1 border-b border-ink-100">
          {([['alerts', 'Cảnh báo'], ['rules', 'Quy tắc bất thường'], ['history', 'Lịch sử xác nhận']] as [Tab, string][]).map(([k, label]) => (
            <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
              className={clsx('-mb-px border-b-2 px-4 py-2 text-sm font-medium', tab === k ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800')}>{label}</button>
          ))}
        </div>

        {tab === 'alerts' && (
          <>
            {q.isLoading && <Spinner />}
            <ErrorBox error={q.error ?? undo.error} onRetry={() => q.refetch()} />
            {d && (
              <>
                <section className="grid grid-cols-3 gap-3" aria-label="Số cảnh báo theo mức độ">
                  <Stat label="Nghiêm trọng" value={fmtNum(d.counts.danger)} tone={d.counts.danger ? 'bad' : 'good'} />
                  <Stat label="Cảnh báo" value={fmtNum(d.counts.warning)} />
                  <Stat label="Lưu ý" value={fmtNum(d.counts.info)} />
                </section>
                {d.modules.filter((m) => m.status === 'failed').map((m) => <Notice key={m.module} tone="danger">{moduleName(m.module)} không trả được cảnh báo: {m.error}</Notice>)}
                <div className="flex flex-wrap items-center gap-3">
                  <label className="flex items-center gap-2 text-sm">Mức độ
                    <select className="!w-auto" value={sev} onChange={(e) => setSev(e.target.value as Severity | '')}>
                      <option value="">Tất cả</option><option value="danger">Nghiêm trọng</option><option value="warning">Cảnh báo</option><option value="info">Lưu ý</option>
                    </select>
                  </label>
                  <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />Hiện cả cảnh báo đã xác nhận / hoãn{!showAll && d.hidden_count > 0 && ` (${d.hidden_count} đang ẩn)`}</label>
                </div>
                {items.length === 0 ? <Empty>Không có cảnh báo nào cần xử lý trong kỳ này.</Empty> : (
                  <ul className="space-y-2">
                    {items.map((a) => {
                      const acked = a.status !== 'active'
                      return (
                        <li key={`${a.module}-${a.code}-${a.fingerprint}`} className={clsx('rounded-xl border bg-white p-3.5 shadow-sm', acked ? 'border-ink-100 opacity-60' : a.severity === 'danger' ? 'border-rose-200' : 'border-ink-100')}>
                          <div className="flex flex-wrap items-start gap-2">
                            <SeverityBadge severity={a.severity} />
                            <div className="min-w-0 flex-1">
                              <p className="text-sm">{a.message}</p>
                              <p className="mt-0.5 text-xs text-ink-500">{moduleName(a.module)}{a.source === 'rule' && ' · quy tắc bất thường'}{a.department ? ` · ${a.department}` : ''}</p>
                              {acked && a.ack && (
                                <p className="mt-1 text-xs text-ink-700">
                                  <BellOff className="mr-1 inline h-3.5 w-3.5" />{a.status === 'snoozed' ? `Hoãn tới ${fmtDate(a.ack.snooze_until)}` : 'Đã xác nhận'} bởi {a.ack.acknowledged_by_name ?? '—'} lúc {fmtDateTime(a.ack.acknowledged_at)}{a.ack.note && ` — “${a.ack.note}”`}
                                </p>
                              )}
                            </div>
                            <div className="flex items-center gap-2">
                              {a.link && <Link className="text-xs font-medium text-brand-600 hover:underline" to={a.link}>Mở</Link>}
                              {can?.master_write && !acked && <Button size="sm" variant="secondary" onClick={() => setAcking(a)}><Check className="h-3.5 w-3.5" />Xác nhận</Button>}
                              {can?.master_write && acked && a.ack && <Button size="sm" variant="ghost" loading={undo.isPending && undo.variables === a.ack.id} disabled={undo.isPending} onClick={() => undo.mutate(a.ack!.id)}><RotateCcw className="h-3.5 w-3.5" />Hoàn tác</Button>}
                            </div>
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                )}
                {!can?.master_write && <Notice tone="info">Bạn chỉ có quyền xem. Owner, Admin và Quản lý mới được xác nhận cảnh báo.</Notice>}
              </>
            )}
          </>
        )}

        {tab === 'rules' && <Card title="Quy tắc bất thường"><RulesPanel rules={d?.rules ?? []} canWrite={!!can?.modules.bi.write} /></Card>}
        {tab === 'history' && <Card title="Lịch sử xác nhận cảnh báo"><AckHistory /></Card>}
        <AckModal alert={acking} from={from} to={to} onClose={() => setAcking(null)} />
      </div>
    </>
  )
}
