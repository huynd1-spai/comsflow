import { FlowHeader } from '../../components/returns-flow'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ScanLine } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Button, Card, ErrorBox, Notice, Spinner } from '../../components/ui'
import { DispositionPanel, InspectionEditor } from '../../components/returns-inspect'
import { EvidenceList } from '../../components/returns-evidence'
import { CaseTable, InspectionBadge, ReadOnlyNotice, StateBadge, useReturnsAccess } from '../../components/returns-parts'
import { MethodSwitch, playSound, prepareSound, useBarcodeInput } from '../../components/wms-scanner'
import { channelLabel, errText, fmtDateTime, type CaseBrief, type CasesPage, type ReturnCase } from '../../components/returns-model'
import { get } from '../../lib/api'
import { fmtNum } from '../../lib/format'

export default function ReturnsInspection() {
  const { canWrite, isOffice } = useReturnsAccess()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const caseId = params.get('case') ?? ''
  const input = useRef<HTMLInputElement>(null)
  const [code, setCode] = useState('')
  const [method, setMethod] = useState<'manual' | 'hid'>('hid')
  const [lookupError, setLookupError] = useState('')
  const [matches, setMatches] = useState<CaseBrief[]>([])

  const queue = useQuery({ queryKey: ['returns', 'pending'], queryFn: () => get<{ total: number; items: CaseBrief[] }>('/returns/receiving/pending') })
  const detail = useQuery({ queryKey: ['returns', 'case', caseId], queryFn: () => get<ReturnCase>(`/returns/cases/${caseId}`), enabled: !!caseId })
  const c = detail.data

  useEffect(() => { if (!caseId) input.current?.focus() }, [caseId, method])
  const open = (id: string) => { setMatches([]); setLookupError(''); setParams(id ? { case: id } : {}) }
  const saved = (next: ReturnCase) => {
    qc.setQueryData(['returns', 'case', next.id], next)
    void qc.invalidateQueries({ queryKey: ['returns', 'pending'] })
  }
  const reload = () => { void detail.refetch() }

  async function lookup(value: string) {
    setLookupError(''); setMatches([])
    try {
      const r = await get<CasesPage>('/returns/cases', { q: value.trim(), limit: 20 })
      if (r.items.length === 1) { open(r.items[0].id); playSound('success'); setCode('') }
      else if (r.items.length > 1) { setMatches(r.items); setLookupError(`Có ${r.items.length} hồ sơ khớp “${value}”, hãy chọn đúng hồ sơ bên dưới.`); playSound('duplicate') }
      else { setLookupError(`Không thấy hồ sơ nào khớp “${value}”${isOffice ? '' : ' trong các hồ sơ của bạn'}.`); playSound('error') }
    } catch (e) { setLookupError(errText(e)); playSound('error') }
  }
  const barcode = useBarcodeInput({ value: code, setValue: setCode, method, onSubmit: (v) => { prepareSound(); void lookup(v) }, onReject: (m) => { setLookupError(m); playSound('error') } })

  if (caseId) {
    return (
      <>
        <FlowHeader title="Quét mã. Mở kiện. Kiểm từng áo." step="inspect" subtitle="Đếm từng SKU và ghi tình trạng. Kiểm lại luôn được phép; mỗi lần kiểm đều được lưu." />
        <Button variant="ghost" className="mb-3" onClick={() => open('')}><ArrowLeft className="h-4 w-4" />Danh sách chờ kiểm</Button>
        {!canWrite && <div className="mb-4"><ReadOnlyNotice /></div>}
        {detail.isLoading && <Spinner />}
        <ErrorBox error={detail.error} onRetry={reload} />
        {c && (
          <div className="space-y-6">
            <Card title={<span>{c.number} <StateBadge c={c} /> <InspectionBadge c={c} /></span>}
              actions={<Link className="text-sm font-medium text-brand-700 hover:underline" to={`/returns/cases?case=${c.id}`}>Xem toàn bộ hồ sơ →</Link>}>
              <p className="text-sm">{channelLabel(c.order_channel)} {c.shop} · đơn <b>{c.order_number || '—'}</b> · yêu cầu {c.external_id} · lý do: {c.reason_label || '—'}</p>
              <ul className="mt-1 text-sm text-ink-500">
                {c.parcels.filter((p) => p.active).map((p) => <li key={p.id}><span className="font-mono">{p.tracking_code}</span> · {p.carrier_name || 'chưa rõ hãng'} · {p.received_at ? `nhận ${fmtDateTime(p.received_at)} bởi ${p.received_by_name}` : 'chưa nhận'}</li>)}
              </ul>
              {c.inspection_stale && <div className="mt-2"><Notice tone="warning">File nguồn đã đổi dòng hàng hoặc mã vận đơn sau lần kiểm trước: cần kiểm lại.</Notice></div>}
            </Card>
            {canWrite && <Card title="Kiểm đếm"><InspectionEditor key={c.id} c={c} onSaved={saved} onConflict={reload} /></Card>}
            <Card title="Hướng xử lý và nhập lại kho"><DispositionPanel c={c} canWrite={canWrite} onSaved={saved} onConflict={reload} /></Card>
            <Card title="Bằng chứng"><EvidenceList media={c.media} owner={{ case_id: c.id }} canUpload={canWrite} onUploaded={reload} /></Card>
          </div>
        )}
      </>
    )
  }

  return (
    <>
      <FlowHeader title="Quét mã. Mở kiện. Kiểm từng áo." step="inspect" subtitle={isOffice ? 'Quét hoặc tìm kiện đã nhận để kiểm.' : 'Bạn thấy hồ sơ được phân công cho bạn hoặc kiện do bạn nhận.'} />
      <div className="space-y-6">
        <Card title="Trạm kiểm đếm · Quét thông tin kiện" description="Quét xong tự mở thông tin. Dữ liệu được làm mới trước khi sửa kết quả kiểm.">
          <div className="space-y-3">
            <MethodSwitch value={method} onChange={(v) => { setMethod(v); barcode.reset(); setCode('') }} />
            <form onSubmit={(e) => { e.preventDefault(); barcode.submit() }} className="flex flex-col gap-2 sm:flex-row">
              <input {...barcode.inputProps} key={method} ref={input} value={code} aria-label="Tìm hồ sơ" className="!py-3 !font-mono !text-lg"
                placeholder="Mã vận đơn, mã đơn, mã yêu cầu hoặc mã sản phẩm…" />
              <Button type="submit" disabled={!code.trim()}><ScanLine className="h-4 w-4" />Tra cứu</Button>
            </form>
            {lookupError && <Notice tone="warning">{lookupError}</Notice>}
          </div>
        </Card>
        {matches.length > 0 && <Card title="Hồ sơ khớp" padded={false}><CaseTable rows={matches} onOpen={open} /></Card>}
        <Card title={`Chờ kiểm (${fmtNum(queue.data?.total ?? 0)})`} padded={false}>
          {queue.isLoading ? <Spinner /> : queue.error ? <div className="p-4"><ErrorBox error={queue.error} /></div>
            : <CaseTable rows={queue.data?.items ?? []} onOpen={open} empty="Không còn hồ sơ nào chờ kiểm." />}
        </Card>
      </div>
    </>
  )
}
