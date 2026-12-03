// "04 Quản lý hàng lỗi/hỏng": the unresolved balances by case, source and standard.
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { CaseDetailModal } from '../../components/production-case-detail'
import { HandoverCard } from '../../components/production-defect-handover'
import { ExportButtons } from '../../components/production-parts'
import { CASE_STATUS, type CaseList, type Criteria } from '../../components/production-quality-model'
import { Badge, Button, Card, Empty, ErrorBox, Field, Notice, PageHeader, Spinner, Table, Td, Copyable } from '../../components/ui'
import { get } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

const KEYS = ['q', 'supplier', 'order', 'standard', 'sku', 'defect_code', 'severity', 'assignee', 'status', 'min_age', 'overdue'] as const

export default function ProductionDefects() {
  const [params, setParams] = useSearchParams()
  const filters = Object.fromEntries(KEYS.map((k) => [k, params.get(k) ?? ''])) as Record<(typeof KEYS)[number], string>
  const set = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) { if (v) next.set(k, v); else next.delete(k) }
    setParams(next, { replace: true })
  }
  const caseId = params.get('case')
  const q = useQuery({ queryKey: ['production', 'cases', filters], queryFn: () => get<CaseList>('/production/defect-cases', filters), placeholderData: keepPreviousData })
  const criteria = useQuery({ queryKey: ['production', 'qc-criteria'], queryFn: () => get<Criteria>('/production/qc-criteria') })
  const d = q.data
  const names = new Map((criteria.data?.defect_codes ?? []).map((x) => [x.code, x.name]))
  const select = (k: keyof typeof filters, label: string, options: string[]) => <Field label={label}><select value={filters[k]} onChange={(e) => set({ [k]: e.target.value })}><option value="">Tất cả</option>{options.map((o) => <option key={o}>{o}</option>)}</select></Field>

  return (
    <>
      <PageHeader title="Hàng lỗi / hỏng" subtitle="Nợ xử lý theo case: số còn mở, đang ở đâu, ai xử lý, hạn nào. Sửa về không làm tăng số nhận mới." />
      <div className="space-y-6">
        <Card>
          <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
            <Field label="Tìm case, lệnh, SKU, phiếu"><input type="search" value={filters.q} onChange={(e) => set({ q: e.target.value })} /></Field>
            {select('supplier', 'Xưởng', d?.options.supplier ?? [])}
            <Field label="Lệnh"><input value={filters.order} onChange={(e) => set({ order: e.target.value })} /></Field>
            {select('standard', 'Mẫu chốt', d?.options.standard ?? [])}
            {select('sku', 'Mã SP', d?.options.sku ?? [])}
            <Field label="Loại lỗi"><select value={filters.defect_code} onChange={(e) => set({ defect_code: e.target.value })}><option value="">Tất cả</option>{criteria.data?.defect_codes.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}</select></Field>
            {select('severity', 'Mức độ', d?.options.severity ?? [])}
            {select('assignee', 'Người xử lý', d?.options.assignee ?? [])}
            <Field label="Trạng thái"><select value={filters.status} onChange={(e) => set({ status: e.target.value })}><option value="">Tất cả</option><option value="unresolved">Còn lượng chưa giải quyết</option>{Object.entries(CASE_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</select></Field>
            <Field label="Tuổi nợ từ (ngày)"><input inputMode="numeric" value={filters.min_age} onChange={(e) => set({ min_age: e.target.value.replace(/\D/g, '') })} /></Field>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={filters.overdue === 'true'} onChange={(e) => set({ overdue: e.target.checked ? 'true' : '' })} />Chỉ case quá hạn</label>
            <ExportButtons kind="defects" query={filters} />
            <Button size="sm" variant="ghost" onClick={() => setParams({}, { replace: true })}>Xóa bộ lọc</Button>
          </div>
        </Card>
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {d && (
          <Card title={`${fmtNum(d.items.length)} case · còn mở ${fmtNum(d.open_units)} sản phẩm`} padded={false}>
            {!d.items.length ? <div className="p-4"><Empty>Không có case trong phạm vi này. Case được mở khi duyệt QC có hàng cần sửa hoặc loại.</Empty></div> : (
              <Table paginate unit="case" pageParam="p55" head={[{ label: 'Case / nguồn' }, { label: 'SKU / chuẩn' }, { label: 'Xưởng · lệnh' }, { label: 'Lỗi' }, { label: 'SL đầu', right: true }, { label: 'SL còn mở', right: true }, { label: 'Đang ở đâu' }, { label: 'Phương án · chủ việc' }, { label: 'Hạn / trạng thái' }, { label: 'Tuổi (ngày)', right: true }]}>
                {d.items.map((c) => (
                  <tr key={c.id}>
                    <Td><Copyable value={c.code} label="mã case"><button type="button" className="whitespace-nowrap font-semibold text-brand-700 underline" onClick={() => set({ case: c.id })}>{c.code}</button></Copyable><div className="text-xs text-ink-500">{c.receipt_number}{c.parent && ` · tách từ ${c.parent}`}</div></Td>
                    <Td className="min-w-40">{c.sku} · {c.color} · {c.size}<div className="text-xs text-ink-500">{c.standard}</div></Td>
                    <Td>{c.supplier}<div className="text-xs text-ink-500">{c.order_code}</div></Td>
                    <Td className="text-xs">{c.defect_codes.map((x) => names.get(x) ?? x).join(', ')}{c.severity && <div className="text-ink-500">{c.severity}</div>}</Td>
                    <Td right>{fmtNum(c.initial)}</Td><Td right className="font-bold">{fmtNum(c.open)}</Td>
                    <Td className="min-w-32 text-xs">{[c.held && `kho chờ ${c.held}`, c.workshop && `xưởng ${c.workshop}`, c.reqc && `chờ tái QC ${c.reqc}`, c.rejected_pending && `loại chờ quyết ${c.rejected_pending}`].filter(Boolean).join(' · ') || '—'}{c.location && <div className="text-ink-500">{c.location}</div>}</Td>
                    <Td className="text-xs">{c.plan_label}<div className="text-ink-500">{c.assignee}</div></Td>
                    <Td><div className="whitespace-nowrap">{c.due_date ? fmtDate(c.due_date) : 'Không hạn'}{c.overdue && <Badge tone="red">Quá hạn</Badge>}</div><Badge tone={CASE_STATUS[c.status].tone}>{CASE_STATUS[c.status].label}</Badge></Td>
                    <Td right>{c.age_days}</Td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>
        )}
        <HandoverCard suppliers={d?.options.supplier ?? []} />
        <Notice tone="info">Một sản phẩm có nhiều lỗi vẫn là một sản phẩm. MVP không tự tạo bút toán bồi thường tài chính.</Notice>
      </div>
      {caseId && <CaseDetailModal key={caseId} id={caseId} onClose={() => set({ case: '' })} />}
    </>
  )
}
