import { useQuery } from '@tanstack/react-query'
import { Download, Search } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { downloadFile, fmtDateTime, type AuditFacets, type AuditPage, type AuditRow } from '../../components/bi-model'
import { useAuth } from '../../context/AuthContext'
import { get } from '../../lib/api'
import { fmtNum } from '../../lib/format'

const PAGE = 50
interface Filters { user_id: string; action: string; entity: string; date_from: string; date_to: string; q: string }
const EMPTY: Filters = { user_id: '', action: '', entity: '', date_from: '', date_to: '', q: '' }

export default function BiAudit() {
  const { workspace } = useAuth()
  const allowed = !!workspace?.can.modules.bi.write
  const [draft, setDraft] = useState<Filters>(EMPTY)
  const [applied, setApplied] = useState<Filters>(EMPTY)
  const [offset, setOffset] = useState(0)
  const [detail, setDetail] = useState<AuditRow | null>(null)
  const [exportError, setExportError] = useState<unknown>(null)
  const [exporting, setExporting] = useState(false)

  const facets = useQuery({ queryKey: ['bi', 'audit-facets'], queryFn: () => get<AuditFacets>('/bi/audit/facets'), enabled: allowed })
  const q = useQuery({ queryKey: ['bi', 'audit', applied, offset], queryFn: () => get<AuditPage>('/bi/audit', { ...applied, limit: PAGE, offset }), enabled: allowed, placeholderData: (p) => p })

  if (!allowed) return (
    <>
      <PageHeader title="Audit log" />
      <Notice tone="warning">Audit log chỉ dành cho Owner và Admin của workspace.</Notice>
    </>
  )
  const apply = (e: React.FormEvent) => { e.preventDefault(); setOffset(0); setApplied(draft) }
  const reset = () => { setDraft(EMPTY); setApplied(EMPTY); setOffset(0) }
  const exportCsv = async () => {
    setExporting(true); setExportError(null)
    try { await downloadFile('/bi/audit/export', applied as unknown as Record<string, string>, 'audit-log.csv') } catch (e) { setExportError(e) } finally { setExporting(false) }
  }
  const total = q.data?.total ?? 0

  return (
    <>
      <PageHeader title="Audit log" subtitle="Nhật ký thao tác của người dùng trong ERP (chỉ đọc)." actions={<Button variant="secondary" loading={exporting} onClick={exportCsv}><Download className="h-4 w-4" />Xuất CSV theo bộ lọc</Button>} />
      <div className="space-y-5">
        <Notice tone="warning">{q.data?.notice ?? 'Nhật ký ở mức ứng dụng, không phải bằng chứng chống sửa đổi.'} Ngày lọc tính theo giờ Việt Nam (UTC+7).</Notice>

        <form onSubmit={apply} className="grid gap-3 rounded-xl border border-ink-100 bg-white p-4 shadow-sm sm:grid-cols-2 lg:grid-cols-4" aria-label="Bộ lọc audit log">
          <Field label="Người dùng">
            <select value={draft.user_id} onChange={(e) => setDraft({ ...draft, user_id: e.target.value })}>
              <option value="">Tất cả</option>
              {facets.data?.users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
            </select>
          </Field>
          <Field label="Hành động (bắt đầu bằng)" hint="vd: product. hoặc sales_order.status">
            <input list="bi-audit-actions" value={draft.action} onChange={(e) => setDraft({ ...draft, action: e.target.value })} />
            <datalist id="bi-audit-actions">{facets.data?.prefixes.map((p) => <option key={p} value={`${p}.`} />)}{facets.data?.actions.map((a) => <option key={a} value={a} />)}</datalist>
          </Field>
          <Field label="Đối tượng">
            <select value={draft.entity} onChange={(e) => setDraft({ ...draft, entity: e.target.value })}>
              <option value="">Tất cả</option>
              {facets.data?.entities.map((x) => <option key={x}>{x}</option>)}
            </select>
          </Field>
          <Field label="Tìm trong dữ liệu" hint="Mã, số đơn, tên… trong nội dung bản ghi"><input value={draft.q} onChange={(e) => setDraft({ ...draft, q: e.target.value })} /></Field>
          <Field label="Từ ngày"><input type="date" value={draft.date_from} max={draft.date_to || undefined} onChange={(e) => setDraft({ ...draft, date_from: e.target.value })} /></Field>
          <Field label="Đến ngày"><input type="date" value={draft.date_to} min={draft.date_from || undefined} onChange={(e) => setDraft({ ...draft, date_to: e.target.value })} /></Field>
          <div className="flex items-end gap-2 sm:col-span-2">
            <Button type="submit"><Search className="h-4 w-4" />Lọc</Button>
            <Button type="button" variant="secondary" onClick={reset}>Xóa bộ lọc</Button>
          </div>
        </form>

        <ErrorBox error={q.error ?? exportError} onRetry={() => q.refetch()} />
        {q.isLoading ? <Spinner /> : (
          <Card padded={false} title={`${fmtNum(total)} bản ghi`}>
            {(q.data?.items.length ?? 0) === 0 ? <div className="p-4"><Empty>Không có bản ghi phù hợp.</Empty></div> : (
              <Table head={[{ label: 'Thời gian' }, { label: 'Người dùng' }, { label: 'Hành động' }, { label: 'Đối tượng' }, { label: 'Mã' }, { label: '' }]}>
                {q.data!.items.map((r) => (
                  <tr key={r.id} className="hover:bg-ink-50">
                    <Td className="whitespace-nowrap">{fmtDateTime(r.at)}</Td>
                    <Td>{r.user_name ?? '—'}</Td>
                    <Td><Badge tone="gray">{r.action}</Badge></Td>
                    <Td>{r.entity || '—'}</Td>
                    <Td className="max-w-[14rem] truncate" >{r.entity_id || '—'}</Td>
                    <Td><Button size="sm" variant="ghost" onClick={() => setDetail(r)}>Chi tiết</Button></Td>
                  </tr>
                ))}
              </Table>
            )}
            <div className="flex items-center justify-between border-t border-ink-100 px-4 py-3 text-sm text-ink-500">
              <span>{total ? `${offset + 1}–${Math.min(offset + PAGE, total)} / ${fmtNum(total)}` : '0'}</span>
              <span className="flex gap-2">
                <Button size="sm" variant="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Trước</Button>
                <Button size="sm" variant="secondary" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>Sau</Button>
              </span>
            </div>
          </Card>
        )}
      </div>

      <Modal open={!!detail} title={`Bản ghi #${detail?.id ?? ''}`} onClose={() => setDetail(null)} wide>
        {detail && (
          <div className="space-y-3 text-sm">
            <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[10rem_1fr]">
              <dt className="text-ink-500">Thời gian</dt><dd>{fmtDateTime(detail.at)}</dd>
              <dt className="text-ink-500">Người dùng</dt><dd>{detail.user_name ?? '—'}{detail.user_id && <span className="ml-2 text-xs text-ink-500">{detail.user_id}</span>}</dd>
              <dt className="text-ink-500">Hành động</dt><dd>{detail.action}</dd>
              <dt className="text-ink-500">Đối tượng</dt><dd>{detail.entity || '—'} {detail.entity_id && <code className="rounded bg-ink-100 px-1">{detail.entity_id}</code>}</dd>
            </dl>
            <div>
              <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-500">Dữ liệu ghi kèm (JSON)</div>
              <pre className="max-h-96 overflow-auto rounded-lg bg-ink-900 p-3 text-xs text-ink-50" tabIndex={0}>{JSON.stringify(detail.data, null, 2)}</pre>
            </div>
          </div>
        )}
      </Modal>
    </>
  )
}
