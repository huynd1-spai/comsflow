import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Card, ErrorBox, Field, PageHeader, Spinner, Pagination } from '../../components/ui'
import { CaseDetail } from '../../components/returns-aftercare'
import { CaseTable, useReturnsAccess, useReturnsConfig } from '../../components/returns-parts'
import { type CasesPage } from '../../components/returns-model'
import { get } from '../../lib/api'
import { fmtNum } from '../../lib/format'
import { useUrlPage } from '../../lib/listState'
import { usePageSize } from '../../lib/prefs'
import { useKept } from '../../lib/kept'

const QUICK = [
  ['', 'Tất cả'], ['needs_check', 'Chưa nhận – cần kiểm tra'], ['overdue', 'Quá hạn'], ['waiting_inspection', 'Chờ kiểm'], ['goods_problem', 'Hàng có vấn đề'],
  ['claims', 'Đang khiếu nại'], ['refund_missing', 'Đã hoàn tiền, chưa thấy hàng'], ['primary:verify', 'Cần xác minh'],
] as const

export default function ReturnsAftercare() {
  const { isOffice } = useReturnsAccess()
  const cfg = useReturnsConfig()
  const [params, setParams] = useSearchParams()
  const caseId = params.get('case') ?? ''
  const state = params.get('state') ?? ''
  const [processing, setProcessing] = useKept('ReturnsAftercare.processing', '')
  const [search, setSearch] = useKept('ReturnsAftercare.search', '', params.get('q'))
  const [q, setQ] = useState(search)
  const [pageSize, setPageSize] = usePageSize()
  useEffect(() => { const t = window.setTimeout(() => setQ(search.trim()), 300); return () => window.clearTimeout(t) }, [search])

  const filters = { q, state, processing_status: processing }
  const [page, setPage] = useUrlPage(`${JSON.stringify(filters)}|${pageSize}`)
  const offset = (page - 1) * pageSize
  const list = useQuery({
    queryKey: ['returns', 'cases', filters, offset, pageSize],
    queryFn: () => get<CasesPage>('/returns/cases', { ...filters, limit: pageSize, offset, order: state === 'overdue' ? 'overdue' : 'recent' }),
    placeholderData: keepPreviousData, enabled: !caseId,
  })
  const setState = (v: string) => { setParams(v ? { state: v } : {}) }

  return (
    <>
      <PageHeader title="Xử lý hậu mãi" subtitle={isOffice ? 'Hồ sơ hoàn: nguồn, kiện, hàng, trạng thái xử lý nội bộ, khiếu nại và bằng chứng.' : 'Hồ sơ được phân công cho bạn hoặc kiện do bạn nhận.'} />
      {caseId ? <CaseDetail id={caseId} onBack={() => setParams(state ? { state } : {})} /> : (
        <div className="space-y-6">
          <Card>
            <div className="space-y-3">
              <div role="group" aria-label="Lọc nhanh" className="flex flex-wrap gap-2">
                {QUICK.map(([id, name]) => (
                  <button key={id} type="button" aria-pressed={state === id} onClick={() => setState(id)}
                    className={`rounded-full border px-3 py-1 text-sm ${state === id ? 'border-brand-500 bg-brand-50 font-medium text-brand-700' : 'border-ink-100 bg-white text-ink-700 hover:bg-ink-50'}`}>{name}</button>
                ))}
              </div>
              <div className="flex flex-wrap items-end gap-3">
                <Field label="Tìm mã hồ sơ, yêu cầu, đơn, vận đơn, SKU" className="min-w-[16rem] flex-1"><input type="search" value={search} onChange={(e) => setSearch(e.target.value)} /></Field>
                <Field label="Trạng thái xử lý" className="w-full sm:w-56">
                  <select value={processing} onChange={(e) => { setProcessing(e.target.value); }}><option value="">Tất cả</option>{(cfg.data?.processing ?? []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
                </Field>
              </div>
            </div>
          </Card>
          <Card title={`${fmtNum(list.data?.total ?? 0)} hồ sơ`} padded={false}>
            {list.isLoading ? <Spinner /> : list.error ? <div className="p-4"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div>
              : <CaseTable rows={list.data?.items ?? []} onOpen={(id) => setParams(state ? { state, case: id } : { case: id })} empty="Không có hồ sơ khớp bộ lọc." />}
            {(list.data?.total ?? 0) > 0 && <Pagination page={page} pageSize={pageSize} total={list.data!.total} unit="hồ sơ" busy={list.isFetching} onPage={setPage} onPageSize={setPageSize} />}
          </Card>
        </div>
      )}
    </>
  )
}
