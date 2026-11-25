import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, ScanLine, TriangleAlert, XCircle } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Button, Card, ErrorBox, Field, PageHeader, Spinner, Stat } from '../../components/ui'
import { AgeBadge, CaseTable, ReadOnlyNotice, useReturnsWrite } from '../../components/returns-parts'
import { beep, errText, fmtDateTime, type ReturnCase } from '../../components/returns-model'
import { get, post } from '../../lib/api'
import { fmtNum } from '../../lib/format'

interface ScanResult { result: 'matched' | 'duplicate' | 'unmatched'; message: string; case: ReturnCase }
interface Pending { items: ReturnCase[]; expected_waiting: number; ageing: { bucket: string; count: number }[] }
interface Recent { at: string; result: string; code: string; message: string; case_id: string; number: string }
interface Wh { id: number; code: string; name: string }

const RESULT_UI = {
  matched: { cls: 'border-emerald-300 bg-emerald-50 text-emerald-900', Icon: CheckCircle2, title: 'ĐÃ NHẬN – KHỚP HỒ SƠ', beep: 'ok' as const },
  duplicate: { cls: 'border-amber-300 bg-amber-50 text-amber-900', Icon: TriangleAlert, title: 'ĐÃ QUÉT TRƯỚC ĐÓ', beep: 'warn' as const },
  unmatched: { cls: 'border-sky-300 bg-sky-50 text-sky-900', Icon: TriangleAlert, title: 'KIỆN NGOÀI DỰ KIẾN – ĐÃ GHI NHẬN', beep: 'warn' as const },
}

export default function ReturnsReceiving() {
  const canWrite = useReturnsWrite()
  const qc = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const [code, setCode] = useState('')
  const [warehouse, setWarehouse] = useState('')
  const [last, setLast] = useState<ScanResult | null>(null)
  const [fail, setFail] = useState('')

  const pending = useQuery({ queryKey: ['returns', 'pending'], queryFn: () => get<Pending>('/returns/receiving/pending') })
  const recent = useQuery({ queryKey: ['returns', 'recent'], queryFn: () => get<Recent[]>('/returns/receiving/recent', { limit: 15 }) })
  const whs = useQuery({ queryKey: ['returns', 'warehouses'], queryFn: () => get<Wh[]>('/master/warehouses'), retry: false })

  useEffect(() => { input.current?.focus() }, [])

  const scan = useMutation({
    mutationFn: (c: string) => post<ScanResult>('/returns/receiving/scan', { code: c, warehouse_id: warehouse ? Number(warehouse) : null }),
    onSuccess: (r) => {
      setLast(r); setFail(''); beep(RESULT_UI[r.result].beep)
      void qc.invalidateQueries({ queryKey: ['returns'] })
    },
    onError: (e) => { setLast(null); setFail(errText(e)); beep('err') },
    onSettled: () => { setCode(''); input.current?.focus() },
  })

  const submit = () => { const c = code.trim(); if (c && !scan.isPending) scan.mutate(c) }
  const ui = last ? RESULT_UI[last.result] : null

  return (
    <>
      <PageHeader title="Nhận kiện chưa kiểm" subtitle="Quét mã vận đơn của kiện hoàn về kho. Kiện khớp hồ sơ dự kiến được nhận ngay; kiện lạ vẫn được ghi nhận để không thất lạc." />
      {!canWrite && <div className="mb-4"><ReadOnlyNotice /></div>}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          {canWrite && (
            <Card>
              <form onSubmit={(e) => { e.preventDefault(); submit() }} className="space-y-3">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_220px]">
                  <Field label="Quét hoặc nhập mã vận đơn / mã đơn hàng rồi nhấn Enter">
                    <input ref={input} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" inputMode="text" aria-label="Mã vận đơn"
                      className="!py-3 !text-lg font-mono" placeholder="VD: SPXVN0123456789" />
                  </Field>
                  <Field label="Kho nhận (tùy chọn)">
                    <select value={warehouse} onChange={(e) => setWarehouse(e.target.value)} aria-label="Kho nhận">
                      <option value="">— Không chọn —</option>
                      {whs.data?.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                    </select>
                  </Field>
                </div>
                <Button type="submit" loading={scan.isPending} disabled={!code.trim()}><ScanLine className="h-4 w-4" />Nhận kiện</Button>
              </form>
              <div className="mt-4" aria-live="assertive">
                {fail && <div className="flex items-start gap-3 rounded-xl border-2 border-rose-300 bg-rose-50 p-4 text-rose-900"><XCircle className="h-8 w-8 shrink-0" /><div><div className="text-lg font-bold">LỖI</div><div>{fail}</div></div></div>}
                {last && ui && (
                  <div className={`flex items-start gap-3 rounded-xl border-2 p-4 ${ui.cls}`}>
                    <ui.Icon className="h-8 w-8 shrink-0" />
                    <div className="min-w-0 flex-1">
                      <div className="text-lg font-bold">{ui.title}</div>
                      <div>{last.message}</div>
                      <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
                        <Badge tone="gray">{last.case.number}</Badge>
                        <span>{last.case.items.map((i) => `${i.product_code} × ${i.qty_expected}`).join(', ') || 'Chưa có dòng hàng'}</span>
                        {last.case.status === 'received' && <Link className="font-medium underline" to={`/returns/inspection?case=${last.case.id}`}>Kiểm đếm ngay →</Link>}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </Card>
          )}

          <Card title={`Đã nhận, chưa kiểm xong (${pending.data?.items.length ?? 0})`} padded={false}>
            {pending.isLoading ? <Spinner /> : pending.error ? <div className="p-4"><ErrorBox error={pending.error} /></div>
              : <CaseTable rows={pending.data?.items ?? []} to="inspection" empty="Không còn kiện nào chờ kiểm." />}
          </Card>
        </div>

        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <Stat label="Chờ kiểm" value={fmtNum(pending.data?.items.length ?? 0)} />
            <Stat label="Còn dự kiến về" value={fmtNum(pending.data?.expected_waiting ?? 0)} sub="Chưa quét nhận" />
          </div>
          <Card title="Tuổi kiện chưa kiểm">
            <ul className="space-y-1 text-sm">
              {pending.data?.ageing.map((b) => <li key={b.bucket} className="flex justify-between"><span>{b.bucket} ngày</span><span className="num font-medium">{b.count}</span></li>)}
            </ul>
          </Card>
          <Card title="Vừa quét gần đây">
            {recent.isLoading ? <Spinner /> : !recent.data?.length ? <div className="text-sm text-ink-500">Chưa có lượt quét nào.</div> : (
              <ul className="space-y-2 text-sm">
                {recent.data.map((r, i) => (
                  <li key={`${r.at}-${i}`} className="flex items-start justify-between gap-2">
                    <div className="min-w-0"><div className="truncate font-mono">{r.code}</div><div className="text-xs text-ink-500">{fmtDateTime(r.at)} · {r.number}</div></div>
                    <Badge tone={r.result === 'matched' ? 'green' : r.result === 'unmatched' ? 'blue' : 'amber'}>{r.result === 'matched' ? 'Khớp' : r.result === 'unmatched' ? 'Ngoài dự kiến' : r.result === 'manual' ? 'Thủ công' : r.result}</Badge>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          {pending.data && pending.data.items[0] && <div className="text-xs text-ink-500">Kiện chờ lâu nhất: <AgeBadge days={pending.data.items[0].age_days} /></div>}
        </div>
      </div>
    </>
  )
}
