// "03 Quản lý chất lượng": physical sources (waiting, blocked, legacy) and inspection lots.
import { useMutation, useQuery } from '@tanstack/react-query'
import { ClipboardCheck, FlaskConical, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { QcBatchModal } from '../../components/production-qc-batch'
import { ReceiptDialog, ReceiptsTab } from '../../components/production-qc-receipts'
import { PickFiles, Tabs, sendForm, useCapabilities, useRefresh } from '../../components/production-quality-parts'
import { BATCH_STATE, SOURCE_STATE, type BatchDetail, type BatchSummary, type Source, type SourceList } from '../../components/production-quality-model'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td, Copyable, toast } from '../../components/ui'
import { get, post } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'
import { useKept } from '../../lib/kept'

type Tab = 'receipts' | 'pending' | 'blocked' | 'legacy' | 'done' | 'lots'
const sourceKey = (s: Source) => s.id ?? (s.receipt_line_id !== null ? `line-${s.receipt_line_id}` : `unmatched-${s.unmatched_id}`)

export default function ProductionQc() {
  const can = useCapabilities()
  const refresh = useRefresh()
  const [params, setParams] = useSearchParams()
  const tab = (params.get('tab') as Tab) || 'receipts'
  const slipId = params.get('slip')
  const lotId = params.get('lot')
  const go = (patch: Record<string, string>) => setParams({ tab, ...patch }, { replace: true })
  const [supplier, setSupplier] = useKept('ProductionQc.supplier', '')
  const [picked, setPicked] = useState<string[]>([])
  const [baseline, setBaseline] = useState(false)
  const all = useQuery({ queryKey: ['production', 'sources', supplier], queryFn: () => get<SourceList>('/production/sources', { state: 'all', supplier }) })
  const lots = useQuery({ queryKey: ['production', 'qc-batches', supplier], queryFn: () => get<BatchSummary[]>('/production/qc-batches', { supplier }), enabled: tab === 'lots' })
  const rows = (all.data?.items ?? []).filter((s) => s.state === tab)
  const chosen = rows.filter((s) => picked.includes(sourceKey(s)))
  const create = useMutation({ meta: { success: 'Đã tạo lô QC.' },
    mutationFn: () => post<BatchDetail>('/production/qc-batches', { source_ids: chosen.map((s) => s.id) }),
    onSuccess: (b) => { setPicked([]); refresh(); setParams({ tab: 'lots', lot: b.id }, { replace: true }) },
  })
  const demo = useMutation({
    mutationFn: () => post<{ with_standard: { product: string; order: string; units: number }; without_standard: { product: string; order: string; units: number } }>('/production/qc-demo'),
    onSuccess: (r) => { refresh(); toast.success(`Đã tạo dữ liệu thử: ${r.with_standard.product} (${r.with_standard.units} sản phẩm, có mẫu chuẩn, nằm ở “Chờ QC”) và ${r.without_standard.product} (${r.without_standard.units} sản phẩm, chưa có mẫu chuẩn).`) },
  })
  const units = all.data?.units_by_state ?? {}
  const selectable = (tab === 'pending' && can('qc_record')) || ((tab === 'blocked' || tab === 'legacy') && can('qc_approve'))

  return (
    <>
      <PageHeader title="Kiểm soát chất lượng" subtitle="Hàng đã nhận chờ kiểm theo đúng mẫu chốt của từng nguồn. Chỉ số lượng đạt đã được duyệt mới tính là hàng đạt."
        actions={can('settings') ? <Button variant="secondary" loading={demo.isPending} onClick={() => demo.mutate()}><FlaskConical className="h-4 w-4" />Tạo dữ liệu mẫu để thử QC</Button> : undefined} />
      <div className="space-y-6">
        <Tabs value={tab} onChange={(t) => { setPicked([]); setParams({ tab: t }, { replace: true }) }}
          tabs={[['receipts', 'Phiếu nhận hàng'], ['pending', `Chờ QC (${fmtNum(units.pending ?? 0)})`], ['blocked', `Chưa có mẫu chuẩn (${fmtNum(units.blocked ?? 0)})`], ['legacy', `Hàng cũ chưa đánh giá (${fmtNum(units.legacy ?? 0)})`], ['done', 'Nguồn đã kiểm'], ['lots', 'Lô QC']]} />
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Nhà xưởng" className="min-w-[12rem]"><select value={supplier} onChange={(e) => { setSupplier(e.target.value); setPicked([]) }}><option value="">Tất cả</option>{all.data?.suppliers.map((s) => <option key={s}>{s}</option>)}</select></Field>
          {tab === 'pending' && can('qc_record') && <Button disabled={!chosen.length} loading={create.isPending} onClick={() => create.mutate()}><ClipboardCheck className="h-4 w-4" />Tạo lô QC ({chosen.length} nguồn)</Button>}
          {(tab === 'blocked' || tab === 'legacy') && can('qc_approve') && <Button disabled={!chosen.length} onClick={() => setBaseline(true)}><ShieldCheck className="h-4 w-4" />Duyệt chuẩn cho {chosen.length} nguồn</Button>}
        </div>
        <ErrorBox error={all.error ?? lots.error ?? create.error ?? demo.error} />
        {tab === 'blocked' && <Notice tone="warning"><b>“Treo” nghĩa là gì?</b> QC cần một <b>mẫu chuẩn</b> để so: các số đo và checklist của mẫu đã chốt cho mã hàng đó. Hàng này đã về nhưng mã chưa có mẫu nào được chốt, nên chưa thể kiểm và hệ thống giữ lại, không tự tính là đạt. Cách gỡ (người có quyền duyệt): chọn một bản mẫu đã chốt dùng cho đúng lô này, hoặc lập chuẩn ngoại lệ có tiêu chí và bằng chứng, bằng nút “Duyệt chuẩn” bên trên. Cách lâu dài: chốt mẫu của mã đó ở Hồ sơ mẫu.</Notice>}
        {tab === 'legacy' && <Notice tone="info">LEGACY_UNASSESSED: nhận trước khi có QC theo chuẩn. Không phải đạt, không phải lỗi, không nằm trong tỷ lệ nào. Biên nhận và ảnh cũ giữ nguyên.</Notice>}
        {(all.isLoading || lots.isLoading) && <Spinner />}
        {tab === 'receipts' && all.data && <ReceiptsTab sources={all.data.items} supplier={supplier} onOpenReceipt={(id) => setParams({ tab, slip: id }, { replace: true })} />}
        {tab !== 'lots' && tab !== 'receipts' && all.data && (
          <Card padded={false}>
            {!rows.length ? <div className="p-4"><Empty>Không có nguồn hàng ở mục này.</Empty></div> : (
              <Table head={[...(selectable ? [{ label: ' ' }] : []), { label: 'Nguồn nhận' }, { label: 'SKU' }, { label: 'Xưởng' }, { label: 'Chuẩn' }, { label: 'Nhận', right: true }, { label: 'Chờ kiểm', right: true }, { label: 'Đạt', right: true }, { label: 'Sửa', right: true }, { label: 'Tái QC', right: true }, { label: 'Loại', right: true }]}>
                {rows.map((s) => (
                  <tr key={sourceKey(s)}>
                    {selectable && <Td><input type="checkbox" aria-label={`Chọn nguồn ${s.receipt_number || 'chưa đối chiếu'} ${s.sku} ${s.size}`} checked={picked.includes(sourceKey(s))} onChange={(e) => setPicked(e.target.checked ? [...picked, sourceKey(s)] : picked.filter((x) => x !== sourceKey(s)))} /></Td>}
                    <Td>{s.receipt_id ? <button type="button" className="whitespace-nowrap font-bold text-brand-700 underline" onClick={() => setParams({ tab, slip: s.receipt_id! }, { replace: true })}>{s.receipt_number}</button> : <b className="whitespace-nowrap">{s.receipt_number || 'Chưa đối chiếu lệnh'}</b>}<div className="text-xs text-ink-500">{fmtDate(s.date)}{s.order_code && <> · <Link className="underline" to={`/production/orders?order=${s.order_id}`}>{s.order_code}</Link></>}{s.origin === 'replacement' && ' · giao bù'}</div></Td>
                    <Td className="min-w-32">{s.sku} · {s.color} · {s.size}</Td><Td>{s.supplier || '—'}</Td>
                    <Td>{s.standard ? <Badge tone="green">{s.standard.label}</Badge> : <Badge tone={SOURCE_STATE[s.state].tone}>{SOURCE_STATE[s.state].label}</Badge>}</Td>
                    <Td right>{fmtNum(s.qty)}</Td><Td right>{s.state === 'legacy' ? '—' : fmtNum(s.pending_first)}</Td><Td right>{s.state === 'legacy' || s.pending_first === s.qty ? 'Chưa kiểm' : fmtNum(s.accepted)}</Td><Td right>{fmtNum(s.rework_open)}</Td><Td right>{fmtNum(s.reqc)}</Td><Td right>{fmtNum(s.rejected)}</Td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>
        )}
        {tab === 'lots' && lots.data && (
          <Card padded={false}>
            {!lots.data.length ? <div className="p-4"><Empty>Chưa có lô QC.</Empty></div> : (
              <Table paginate unit="lô QC" head={[{ label: 'Lô' }, { label: 'SKU' }, { label: 'Xưởng' }, { label: 'Trạng thái' }, { label: 'Thực kiểm', right: true }, { label: 'Đạt', right: true }, { label: 'Sửa', right: true }, { label: 'Loại', right: true }, { label: 'Người ghi / duyệt' }]}>
                {lots.data.map((b) => <tr key={b.id}><Td><Copyable value={b.code} label="mã lô"><button type="button" className="whitespace-nowrap font-semibold text-brand-700 underline" onClick={() => go({ lot: b.id })}>{b.code}</button></Copyable>{b.round === 're_qc' && <div><Badge tone="blue">Tái QC</Badge></div>}</Td><Td className="min-w-32">{b.sku} · {b.color} · {b.size}</Td><Td>{b.supplier}</Td><Td><Badge tone={BATCH_STATE[b.state].tone}>{BATCH_STATE[b.state].label}</Badge></Td><Td right>{fmtNum(b.checked)}</Td><Td right>{b.accept === null ? '—' : fmtNum(b.accept)}</Td><Td right>{b.rework === null ? '—' : fmtNum(b.rework)}</Td><Td right>{b.reject === null ? '—' : fmtNum(b.reject)}</Td><Td className="text-xs">{b.created_by}{b.approved_by && ` / ${b.approved_by}`}</Td></tr>)}
              </Table>
            )}
          </Card>
        )}
      </div>
      {slipId && all.data && <ReceiptDialog id={slipId} sources={all.data.items} onClose={() => setParams({ tab }, { replace: true })} onOpenLot={(lot) => setParams({ tab: 'lots', lot }, { replace: true })} />}
      {lotId && <QcBatchModal id={lotId} onClose={() => go({})} />}
      {baseline && <BaselineModal sources={chosen} onClose={() => setBaseline(false)} onDone={() => { setBaseline(false); setPicked([]); refresh() }} />}
    </>
  )
}

function BaselineModal({ sources, onClose, onDone }: { sources: Source[]; onClose: () => void; onDone: () => void }) {
  const first = sources[0]
  const [kind, setKind] = useState<'sample_version' | 'exception'>('sample_version')
  const [version, setVersion] = useState('')
  const [reason, setReason] = useState('')
  const [criteria, setCriteria] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [map, setMap] = useState({ sku: '', color: '' })
  const target = { sku: map.sku || first.sku, color: map.color || first.color, size: first.size }
  const versions = useQuery({ queryKey: ['production', 'standards', target.sku, target.color, target.size], queryFn: () => get<{ version_id: string; label: string; effective: boolean }[]>('/production/standards', target) })
  const save = useMutation({ meta: { success: 'Đã lưu lô QC.' },
    mutationFn: () => {
      const form = new FormData()
      form.append('data', JSON.stringify({
        kind, reason, sources: sources.map((s) => (s.id ? { source_id: s.id } : s.receipt_line_id !== null ? { receipt_line_id: s.receipt_line_id } : { unmatched_id: s.unmatched_id })),
        sample_version_id: kind === 'sample_version' ? version : null, mapped: map.sku || map.color ? { sku: target.sku, color: target.color } : null,
        checklist: kind === 'exception' ? criteria.split('\n').map((x) => x.trim()).filter(Boolean).map((text, i) => ({ code: `NL${i + 1}`, text })) : [],
      }))
      files.forEach((f) => form.append('files', f))
      return sendForm('/production/baselines', form)
    },
    onSuccess: onDone,
  })
  return (
    <Modal open title="Duyệt chuẩn cho hàng chưa có chuẩn" onClose={onClose} footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button loading={save.isPending} disabled={reason.trim().length < 3 || (kind === 'sample_version' ? !version : !criteria.trim() || !files.length)} onClick={() => save.mutate()}>Duyệt áp chuẩn</Button></>}>
      <div className="space-y-3 text-sm">
        <Notice tone="warning">Phạm vi: {sources.length} nguồn, {fmtNum(sources.reduce((n, s) => n + s.qty, 0))} sản phẩm, {first.sku} · {first.color} · {first.size}. Chỉ một SKU mỗi lần. Duyệt chuẩn không phải là đạt QC.</Notice>
        <div className="flex flex-wrap gap-4"><label className="flex items-center gap-2"><input type="radio" checked={kind === 'sample_version'} onChange={() => setKind('sample_version')} />Mẫu chốt cho đúng lô này</label><label className="flex items-center gap-2"><input type="radio" checked={kind === 'exception'} onChange={() => setKind('exception')} />Chuẩn ngoại lệ có bằng chứng</label></div>
        <div className="grid gap-2 sm:grid-cols-2">
          <Field label="Ánh xạ mã (nếu phiếu ghi chưa rõ)"><input value={map.sku} placeholder={first.sku} onChange={(e) => { setMap({ ...map, sku: e.target.value }); setVersion('') }} /></Field>
          <Field label="Ánh xạ màu trong danh mục"><input value={map.color} placeholder={first.color} onChange={(e) => { setMap({ ...map, color: e.target.value }); setVersion('') }} /></Field>
        </div>
        {kind === 'sample_version' ? (
          <Field label="Phiên bản mẫu đã chốt bao gồm SKU này" hint="Không tự chọn bản mới nhất: bạn chọn và chịu trách nhiệm."><select value={version} onChange={(e) => setVersion(e.target.value)}><option value="">Chọn phiên bản</option>{versions.data?.map((v) => <option key={v.version_id} value={v.version_id}>{v.label}{v.effective ? ' (đang hiệu lực)' : ''}</option>)}</select></Field>
        ) : (
          <Field label="Tiêu chí kiểm (mỗi dòng một tiêu chí)"><textarea rows={4} value={criteria} onChange={(e) => setCriteria(e.target.value)} /></Field>
        )}
        <Field label="Lý do và phạm vi áp dụng (bắt buộc)"><textarea rows={2} maxLength={450} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <PickFiles label={files.length ? `${files.length} tệp bằng chứng đã chọn` : `Tệp bằng chứng${kind === 'exception' ? ' (bắt buộc)' : ''}`} accept="image/jpeg,image/png,image/webp,application/pdf" onPick={setFiles} />
        <ErrorBox error={versions.error ?? save.error} />
      </div>
    </Modal>
  )
}
