import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Button, Card, Empty, ErrorBox, PageHeader, Spinner, Stat } from '../../components/ui'
import { AftercareDetail } from '../../components/returns-aftercare'
import { CaseTable, ReadOnlyNotice, useReturnsWrite } from '../../components/returns-parts'
import type { CasesPage, ReturnCase, Summary } from '../../components/returns-model'
import { get } from '../../lib/api'
import { fmtNum, fmtVnd } from '../../lib/format'

const TABS = [
  { id: 'pending', label: 'Chờ xử lý', params: { status: 'inspected' } },
  { id: 'claims', label: 'Đang khiếu nại', params: { claim_status: 'filed' } },
  { id: 'approved', label: 'Chờ bồi thường', params: { claim_status: 'approved' } },
  { id: 'resolved', label: 'Đã xử lý', params: { status: 'resolved' } },
  { id: 'closed', label: 'Đã đóng', params: { status: 'closed' } },
] as const

export default function ReturnsAftercare() {
  const canWrite = useReturnsWrite()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const caseId = params.get('case') ?? ''
  const [tab, setTab] = useState<(typeof TABS)[number]['id']>('pending')
  const t = TABS.find((x) => x.id === tab) ?? TABS[0]
  const list = useQuery({ queryKey: ['returns', 'aftercare', tab], queryFn: () => get<CasesPage>('/returns/cases', { ...t.params, limit: 200, order: 'oldest' }) })
  const summary = useQuery({ queryKey: ['returns', 'summary'], queryFn: () => get<Summary>('/returns/summary') })
  const detail = useQuery({ queryKey: ['returns', 'case', caseId], queryFn: () => get<ReturnCase>(`/returns/cases/${caseId}`), enabled: !!caseId })

  return (
    <>
      <PageHeader title="Xử lý hậu mãi" subtitle="Quyết định hướng xử lý hàng hoàn, nhập lại kho hàng tốt, khiếu nại đơn vị vận chuyển và đóng hồ sơ." />
      {!canWrite && <div className="mb-4"><ReadOnlyNotice /></div>}
      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Chờ quyết định" value={fmtNum(summary.data?.awaiting_decision)} />
        <Stat label="Chờ kiểm đếm" value={fmtNum(summary.data?.uninspected)} />
        <Stat label="Hồ sơ đang mở" value={fmtNum(summary.data?.open)} />
        <Stat label="Khiếu nại ĐVVC đang mở" value={fmtVnd(summary.data?.open_claims_value)} sub="Chờ duyệt + chờ bồi thường" />
      </div>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[480px_1fr]">
        <Card padded={false}>
          <div className="flex flex-wrap gap-1 border-b border-ink-100 p-2" role="tablist">
            {TABS.map((x) => <Button key={x.id} role="tab" aria-selected={x.id === tab} size="sm" variant={x.id === tab ? 'primary' : 'ghost'} onClick={() => setTab(x.id)}>{x.label}</Button>)}
          </div>
          {list.isLoading ? <Spinner /> : list.error ? <div className="p-3"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div> : <CaseTable rows={list.data?.items ?? []} to="aftercare" showAge={false} empty="Không có hồ sơ trong nhóm này." />}
        </Card>
        <div>
          {!caseId ? <Empty>Chọn một hồ sơ để xử lý.</Empty> : detail.isLoading ? <Spinner /> : detail.error ? <ErrorBox error={detail.error} onRetry={() => detail.refetch()} />
            : detail.data && <AftercareDetail key={detail.data.id} c={detail.data} canWrite={canWrite} onChanged={() => { void detail.refetch(); void qc.invalidateQueries({ queryKey: ['returns'] }); setParams({ case: caseId }) }} />}
        </div>
      </div>
    </>
  )
}
