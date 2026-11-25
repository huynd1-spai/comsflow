import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ScanLine } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Field, PageHeader, Spinner } from '../../components/ui'
import { InspectionEditor } from '../../components/returns-inspect'
import { AgeBadge, ReadOnlyNotice, useReturnsWrite } from '../../components/returns-parts'
import { beep, errText, type CasesPage, type ReturnCase } from '../../components/returns-model'
import { get } from '../../lib/api'

export default function ReturnsInspection() {
  const canWrite = useReturnsWrite()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const caseId = params.get('case') ?? ''
  const input = useRef<HTMLInputElement>(null)
  const [code, setCode] = useState('')
  const [lookupErr, setLookupErr] = useState('')

  const queue = useQuery({ queryKey: ['returns', 'queue'], queryFn: () => get<{ items: ReturnCase[] }>('/returns/inspection/queue') })
  const detail = useQuery({ queryKey: ['returns', 'case', caseId], queryFn: () => get<ReturnCase>(`/returns/cases/${caseId}`), enabled: !!caseId })

  useEffect(() => { input.current?.focus() }, [caseId])
  const open = (id: string) => setParams(id ? { case: id } : {})

  async function lookup() {
    const q = code.trim()
    if (!q) return
    setLookupErr('')
    try {
      const r = await get<CasesPage>('/returns/cases', { q, status: 'received,inspecting', limit: 5 })
      if (r.items.length === 1) { open(r.items[0].id); beep('ok'); setCode('') }
      else if (r.items.length > 1) { setLookupErr(`Có ${r.items.length} kiện khớp “${q}”, hãy chọn trong danh sách bên dưới.`); beep('warn') }
      else {
        const any = await get<CasesPage>('/returns/cases', { q, limit: 1 })
        setLookupErr(any.items.length ? `Mã ${q} thuộc hồ sơ ${any.items[0].number} đang ở trạng thái “${any.items[0].status_label}”, không nằm trong hàng chờ kiểm.` : `Không có kiện nào khớp mã ${q}. Hãy nhận kiện ở màn “Nhận kiện chưa kiểm” trước.`)
        beep('err')
      }
    } catch (e) { setLookupErr(errText(e)); beep('err') }
    input.current?.focus()
  }

  return (
    <>
      <PageHeader title="Trạm kiểm đếm" subtitle="Mở kiện đã nhận, ghi nhận số lượng thực tế (tốt / hỏng / thiếu) và tình trạng từng dòng hàng." />
      {!canWrite && <div className="mb-4"><ReadOnlyNotice /></div>}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[340px_1fr]">
        <div className="space-y-4">
          <Card>
            <form onSubmit={(e) => { e.preventDefault(); void lookup() }} className="space-y-2">
              <Field label="Quét mã vận đơn để mở phiếu kiểm"><input ref={input} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" aria-label="Mã vận đơn" className="!py-2.5 font-mono" /></Field>
              <Button type="submit" size="sm"><ScanLine className="h-4 w-4" />Mở phiếu</Button>
              {lookupErr && <div role="alert" className="text-sm text-rose-700">{lookupErr}</div>}
            </form>
          </Card>
          <Card title={`Hàng chờ kiểm (${queue.data?.items.length ?? 0})`} padded={false}>
            {queue.isLoading ? <Spinner /> : queue.error ? <div className="p-3"><ErrorBox error={queue.error} /></div> : !queue.data?.items.length ? <div className="p-4 text-sm text-ink-500">Không có kiện nào chờ kiểm.</div> : (
              <ul className="max-h-[60vh] divide-y divide-ink-100 overflow-y-auto">
                {queue.data.items.map((c) => (
                  <li key={c.id}>
                    <button onClick={() => open(c.id)} className={`flex w-full items-center justify-between gap-2 px-4 py-2.5 text-left hover:bg-ink-50 ${c.id === caseId ? 'bg-brand-50' : ''}`}>
                      <div className="min-w-0"><div className="truncate font-mono text-sm">{c.tracking_code || c.order_number}</div><div className="text-xs text-ink-500">{c.number} · {c.totals.expected} SP{c.status === 'inspecting' ? ' · đang kiểm' : ''}</div></div>
                      <div className="flex shrink-0 items-center gap-1">{c.unmatched && <Badge tone="red">Lạ</Badge>}<AgeBadge days={c.age_days} /></div>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
        <div>
          {!caseId ? <Empty>Chọn một kiện trong hàng chờ hoặc quét mã vận đơn để bắt đầu kiểm đếm.</Empty>
            : detail.isLoading ? <Spinner /> : detail.error ? <ErrorBox error={detail.error} onRetry={() => detail.refetch()} />
              : detail.data && <InspectionEditor c={detail.data} canWrite={canWrite} onChanged={() => { void detail.refetch(); void qc.invalidateQueries({ queryKey: ['returns'] }) }} />}
        </div>
      </div>
    </>
  )
}
