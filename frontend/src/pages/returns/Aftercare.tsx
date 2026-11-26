import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Button, Card, ErrorBox, Field, PageHeader, Spinner } from '../../components/ui'
import { CaseDetail } from '../../components/returns-aftercare'
import { CaseTable, useReturnsAccess, useReturnsConfig } from '../../components/returns-parts'
import { type CasesPage } from '../../components/returns-model'
import { get } from '../../lib/api'
import { fmtNum } from '../../lib/format'

const PAGE = 50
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
  const [processing, setProcessing] = useState('')
  const [search, setSearch] = useState(params.get('q') ?? '')
  const [q, setQ] = useState(search)
  const [offset, setOffset] = useState(0)
  useEffect(() => { const t = window.setTimeout(() => { setQ(search.trim()); setOffset(0) }, 300); return () => window.clearTimeout(t) }, [search])

  const filters = { q, state, processing_status: processing }
  const list = useQuery({
    queryKey: ['returns', 'cases', filters, offset],
    queryFn: () => get<CasesPage>('/returns/cases', { ...filters, limit: PAGE, offset, order: state === 'overdue' ? 'overdue' : 'recent' }),
    placeholderData: keepPreviousData, enabled: !caseId,
  })
  const setState = (v: string) => { setOffset(0); setParams(v ? { state: v } : {}) }

  return (
    <>
      <PageHeader title="Xử lý hậu mãi" subtitle={isOffice ? 'Hồ sơ hoàn: nguồn, kiện, hàng, trạng thái xử lý nội bộ, khiếu nại và bằng chứng.' : 'Hồ sơ được phân công cho bạn hoặc kiện do bạn nhận.'} />
      {caseId ? <CaseDetail id={caseId} onBack={() => setParams(state ? { state } : {})} /> : (
        <div className="space-y-4">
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
                  <select value={processing} onChange={(e) => { setProcessing(e.target.value); setOffset(0) }}><option value="">Tất cả</option>{(cfg.data?.processing ?? []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
                </Field>
              </div>
            </div>
          </Card>
          <Card title={`${fmtNum(list.data?.total ?? 0)} hồ sơ`} padded={false}>
            {list.isLoading ? <Spinner /> : list.error ? <div className="p-4"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div>
              : <CaseTable rows={list.data?.items ?? []} onOpen={(id) => setParams(state ? { state, case: id } : { case: id })} empty="Không có hồ sơ khớp bộ lọc." />}
            {(list.data?.total ?? 0) > PAGE && (
              <div className="flex items-center justify-between border-t border-ink-100 px-4 py-3 text-sm">
                <span className="num text-ink-500">{fmtNum(offset + 1)}–{fmtNum(Math.min(offset + PAGE, list.data!.total))} / {fmtNum(list.data!.total)}</span>
                <div className="flex gap-2">
                  <Button size="sm" variant="secondary" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Trước</Button>
                  <Button size="sm" variant="secondary" disabled={offset + PAGE >= list.data!.total} onClick={() => setOffset(offset + PAGE)}>Sau</Button>
                </div>
              </div>
            )}
          </Card>
        </div>
      )}
    </>
  )
}
