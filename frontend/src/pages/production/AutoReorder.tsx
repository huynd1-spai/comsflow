// "Nhập hàng tự động": paste the warehouse-slip JSON produced outside the app, review the mapping, create a draft slip.
// (File name kept for the existing route; the old "auto reorder" feature was removed.)
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { SlipEditor } from '../../components/production-slip'
import { SIZES, matches, type DraftSummary, type Size } from '../../components/production-model'
import { ReadOnlyNotice, usePermissions } from '../../components/production-parts'
import { Badge, Button, Card, Empty, ErrorBox, Field, Notice, PageHeader, Table, Td } from '../../components/ui'
import { get, post } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

interface JsonLine { key: string; source_row: number; bag: string; sku: string; color: string; quantities: Record<Size, number>; needs_review: boolean; review_notes: string[]; suggested_sku: string; suggested_color: string; match_source: string; known_sku: boolean }
interface JsonPreview {
  id: string; total: number; ignored_zero: number; lines: JsonLine[]; variants: { id: number; sku: string; color: string; size: Size }[]; suppliers: string[]
  source: { document: { document_id: string; receipt_date: string; supplier: string; supplier_review_required: boolean; checker: string }; notes: string[] }
}
interface Mapping { key: string; sku: string; color: string; keep_unmatched: boolean; reviewed: boolean }
type StateKind = 'ready' | 'missing' | 'review' | 'unmatched'

/** Same rule as the server: anything not an exact / remembered match, or flagged by the source, must be ticked. */
function stateOf(line: JsonLine, m: Mapping, variants: JsonPreview['variants']): { kind: StateKind; label: string; tone: 'green' | 'red' | 'amber' | 'blue'; needsAction: boolean } {
  if (m.keep_unmatched) return { kind: 'unmatched', label: m.reviewed ? '◆ Giữ chưa đối chiếu (đã kiểm tra)' : '! Chưa đối chiếu — cần xác nhận', tone: m.reviewed ? 'blue' : 'amber', needsAction: !m.reviewed }
  const known = variants.some((v) => v.sku === m.sku.toUpperCase() && v.color.trim().toLowerCase() === m.color.trim().toLowerCase())
  if (!known) return { kind: 'missing', label: '✕ Cần chọn mã / màu', tone: 'red', needsAction: true }
  const exact = m.sku.toUpperCase() === line.suggested_sku.toUpperCase() && m.color === line.suggested_color && ['Khớp danh mục', 'Quy ước đã lưu'].includes(line.match_source)
  const needs = line.needs_review || !exact
  if (needs && !m.reviewed) return { kind: 'review', label: `! Cần kiểm tra · ${m.color === line.suggested_color ? line.match_source : 'đã chọn lại'}`, tone: 'amber', needsAction: true }
  return { kind: 'ready', label: needs ? '✓ Đã kiểm tra ánh xạ' : `✓ ${line.match_source}`, tone: 'green', needsAction: false }
}

export default function ProductionJsonImport() {
  const qc = useQueryClient()
  const perms = usePermissions()
  const [params, setParams] = useSearchParams()
  const slip = params.get('slip')
  const [text, setText] = useState('')
  const [mappings, setMappings] = useState<Mapping[]>([])
  const [meta, setMeta] = useState({ date: '', supplier: '', note: '', reviewed: false })
  const [filter, setFilter] = useState<'' | StateKind>('')
  const [search, setSearch] = useState('')
  const history = useQuery({ queryKey: ['production', 'slips', 'json'], queryFn: () => get<(DraftSummary & { document_id: string; original_total: number })[]>('/production/incoming-json'), enabled: perms.receive })
  const preview = useMutation({
    mutationFn: () => post<JsonPreview>('/production/incoming-json/preview', { text }),
    onSuccess: (p) => {
      setMappings(p.lines.map((l) => ({ key: l.key, sku: l.suggested_sku, color: l.suggested_color, keep_unmatched: false, reviewed: false })))
      setMeta({ date: p.source.document.receipt_date, supplier: p.source.document.supplier, note: '', reviewed: false })
      setFilter(''); setSearch('')
    },
  })
  const create = useMutation({
    mutationFn: (p: JsonPreview) => post<{ id: string }>(`/production/incoming-json/${p.id}/create`, {
      date: meta.date, supplier: meta.supplier, note: meta.note, metadata_reviewed: meta.reviewed,
      mappings: mappings.map((m) => (m.keep_unmatched ? { ...m, color: m.color || p.lines.find((l) => l.key === m.key)!.color } : m)),
    }),
    onSuccess: (r) => { preview.reset(); setText(''); void qc.invalidateQueries({ queryKey: ['production'] }); setParams({ slip: r.id }) },
  })
  const p = preview.data
  const states = p ? p.lines.map((l) => ({ line: l, m: mappings.find((x) => x.key === l.key)!, })).filter((x) => x.m).map((x) => ({ ...x, s: stateOf(x.line, x.m, p.variants) })) : []
  const visible = states.filter((x) => (!filter || x.s.kind === filter) && (!search || matches(`${x.m.sku} ${x.m.color} ${x.line.color} ${x.line.bag} ${x.line.source_row}`, search)))
  const open = states.filter((x) => x.s.needsAction).length
  const set = (key: string, change: Partial<Mapping>) => setMappings((ms) => ms.map((m) => (m.key === key ? { ...m, reviewed: false, ...change } : m)))
  const count = (k: StateKind) => states.filter((x) => x.s.kind === k).length

  return (
    <>
      <PageHeader title="Nhập hàng tự động" subtitle="Nhập JSON phiếu kiểm hàng đã xử lý bên ngoài ứng dụng. Chỉ tạo phiếu nháp; hàng chỉ được ghi nhận sau khi bạn xem phân bổ và xác nhận." />
      <div className="space-y-4">
        <ReadOnlyNotice need="receive" />
        {slip && perms.receive && <SlipEditor id={slip} onBack={() => setParams({})} />}
        {!slip && perms.receive && (
          <>
            <Card title="1. Dán JSON đầu vào">
              <div className="space-y-2">
                <Field label="JSON (schema comsflow.production.import.v1, loại WAREHOUSE_RECEIPT)"><textarea rows={8} className="font-mono !text-xs" value={text} maxLength={1_000_000} onChange={(e) => { setText(e.target.value); preview.reset() }} /></Field>
                <div className="flex flex-wrap items-center gap-2">
                  <input type="file" className="!w-auto" accept=".json,.txt" aria-label="Chọn file JSON" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) void f.text().then((t) => { setText(t); preview.reset() }) }} />
                  <Button disabled={text.trim().length < 2} loading={preview.isPending} onClick={() => preview.mutate()}>Đọc JSON và xem ánh xạ</Button>
                </div>
                <ErrorBox error={preview.error} />
              </div>
            </Card>
            {p && (
              <Card title="2. Kiểm tra chứng từ và ánh xạ" padded={false}>
                <div className="space-y-3 p-4">
                  <p className="text-sm">Chứng từ <b>{p.source.document.document_id}</b> · tổng <b>{fmtNum(p.total)}</b> sp · {p.lines.length} dòng mã–màu · người kiểm: {p.source.document.checker || '—'}{p.ignored_zero > 0 && ` · bỏ ${p.ignored_zero} ô số 0`}</p>
                  {p.source.document.supplier_review_required && <Notice tone="warning">Nguồn yêu cầu kiểm tra lại tên xưởng.</Notice>}
                  {p.source.notes.map((n) => <Notice key={n} tone="info">{n}</Notice>)}
                  <div className="grid gap-3 sm:grid-cols-3">
                    <Field label="Ngày thực nhận"><input type="date" value={meta.date} onChange={(e) => setMeta({ ...meta, date: e.target.value, reviewed: false })} /></Field>
                    <Field label="Nhà xưởng"><input list="json-suppliers" value={meta.supplier} onChange={(e) => setMeta({ ...meta, supplier: e.target.value, reviewed: false })} /></Field>
                    <Field label="Ghi chú thêm"><input value={meta.note} maxLength={500} onChange={(e) => setMeta({ ...meta, note: e.target.value })} /></Field>
                  </div>
                  <datalist id="json-suppliers">{p.suppliers.map((s) => <option key={s} value={s} />)}</datalist>
                  <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={meta.reviewed} onChange={(e) => setMeta({ ...meta, reviewed: e.target.checked })} />Tôi đã kiểm tra mã chứng từ, ngày nhận và tên xưởng</label>
                  <div className="flex flex-wrap items-center gap-1">
                    {([['', 'Tất cả', states.length], ['ready', 'Đã sẵn sàng', count('ready')], ['missing', 'Cần chọn mã/màu', count('missing')], ['review', 'Cần kiểm tra', count('review')], ['unmatched', 'Chưa đối chiếu', count('unmatched')]] as [StateKind | '', string, number][]).map(([k, label, n]) =>
                      <Button key={k} size="sm" variant={filter === k ? 'primary' : 'secondary'} aria-pressed={filter === k} onClick={() => setFilter(k)}>{label} ({n})</Button>)}
                    <input type="search" className="!w-56" placeholder="Tìm mã, màu, bao…" aria-label="Tìm dòng" value={search} onChange={(e) => setSearch(e.target.value)} />
                    <Button size="sm" variant="ghost" onClick={() => setMappings((ms) => ms.map((m) => { const x = visible.find((v) => v.line.key === m.key); return x && x.s.kind === 'review' && !x.line.needs_review ? { ...m, reviewed: true } : m }))}>Đã kiểm tra các gợi ý màu đang hiển thị</Button>
                  </div>
                </div>
                <Table head={[{ label: 'Dòng / bao' }, { label: 'Trong nguồn' }, { label: 'Mã trên app' }, { label: 'Màu trên app' }, ...SIZES.map((s) => ({ label: s, right: true })), { label: 'Trạng thái' }, { label: 'Xử lý' }]}>
                  {visible.map(({ line, m, s }) => {
                    const colors = [...new Set(p.variants.filter((v) => v.sku === m.sku.toUpperCase()).map((v) => v.color))]
                    return (
                      <tr key={line.key} className={s.tone === 'red' ? 'bg-rose-50' : s.tone === 'amber' ? 'bg-amber-50' : undefined}>
                        <Td>#{line.source_row} · {line.bag || '—'}</Td>
                        <Td><b>{line.sku}</b> · {line.color}{line.review_notes.map((n) => <div key={n} className="text-[11px] text-amber-700">{n}</div>)}</Td>
                        <Td><select className="!w-32" aria-label={`Mã cho dòng ${line.key}`} disabled={m.keep_unmatched} value={m.sku} onChange={(e) => set(line.key, { sku: e.target.value, color: '' })}>{![...new Set(p.variants.map((v) => v.sku))].includes(m.sku) && <option value={m.sku}>{m.sku} (chưa có)</option>}{[...new Set(p.variants.map((v) => v.sku))].map((c) => <option key={c}>{c}</option>)}</select></Td>
                        <Td>{m.keep_unmatched ? line.color : <select className="!w-52" aria-label={`Màu cho dòng ${line.key}`} value={m.color} onChange={(e) => set(line.key, { color: e.target.value })}><option value="">— Chọn màu —</option>{colors.map((c) => <option key={c}>{c}</option>)}</select>}</Td>
                        {SIZES.map((z) => <Td key={z} right>{line.quantities[z] || ''}</Td>)}
                        <Td><Badge tone={s.tone}>{s.label}</Badge></Td>
                        <Td><label className="flex items-center gap-1 whitespace-nowrap text-xs"><input type="checkbox" checked={m.keep_unmatched} onChange={(e) => set(line.key, e.target.checked ? { keep_unmatched: true, sku: line.sku, color: line.color } : { keep_unmatched: false, sku: line.suggested_sku, color: line.suggested_color })} />Giữ chưa đối chiếu</label>
                          <label className="flex items-center gap-1 whitespace-nowrap text-xs"><input type="checkbox" disabled={s.kind === 'missing'} checked={m.reviewed} onChange={(e) => set(line.key, { reviewed: e.target.checked })} />Đã kiểm tra</label></Td>
                      </tr>
                    )
                  })}
                </Table>
                <div className="space-y-2 p-4">
                  {open > 0 && <p className="text-sm text-amber-700">Còn {open} dòng cần xử lý (kể cả dòng đang bị bộ lọc ẩn).</p>}
                  <Button disabled={!meta.reviewed || open > 0} loading={create.isPending} onClick={() => create.mutate(p)}>Tạo phiếu JSON để đối soát lệnh</Button>
                  <ErrorBox error={create.error} />
                </div>
              </Card>
            )}
            <Card title="Phiếu JSON của tôi" padded={false}>
              {!history.data?.length ? <div className="p-4"><Empty>Chưa có phiếu JSON nào.</Empty></div> : (
                <Table head={[{ label: 'Mã chứng từ' }, { label: 'Ngày nhận' }, { label: 'Xưởng' }, { label: 'Tổng nguồn', right: true }, { label: 'Trạng thái' }, { label: '', right: true }]}>
                  {history.data.map((d) => <tr key={d.id}><Td><b>{d.document_id}</b></Td><Td>{fmtDate(d.date)}</Td><Td>{d.supplier}</Td><Td right>{fmtNum(d.original_total)}</Td>
                    <Td>{d.state === 'confirmed' ? <Badge tone="green">Đã ghi nhận {fmtNum(d.received)}</Badge> : <Badge tone="amber">Nháp</Badge>}</Td><Td right><Button size="sm" variant="secondary" onClick={() => setParams({ slip: d.id })}>Mở</Button></Td></tr>)}
                </Table>
              )}
            </Card>
          </>
        )}
      </div>
    </>
  )
}
