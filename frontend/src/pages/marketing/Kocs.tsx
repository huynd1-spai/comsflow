import { useQuery } from '@tanstack/react-query'
import { Download, Pencil, Plus, Search, Upload } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { BulkEditModal, KocImportModal, KocProfileModal } from '../../components/marketing-koc-forms'
import { GMV_MODES, SOURCE_LABEL, SOURCE_TONE, batchLabel, downloadFile, numOr, ratioX, vndOr, type HubPage, type KocProfile } from '../../components/marketing-ref-model'
import { Flash, ReadOnlyNote, useFlash, useInvalidateMk, useMkWrite } from '../../components/marketing-ui'
import { Badge, Button, Card, Empty, ErrorBox, PageHeader, Spinner, Table, Td, Pagination } from '../../components/ui'
import { get } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'
import { useListState, useUrlPage } from '../../lib/listState'
import { usePageSize } from '../../lib/prefs'

const EMPTY = { source: '', agency: '', owner: '', crm_status: '', gmv: '', status: 'active', batch_id: '', mode: 'historical' }

export default function Kocs() {
  const canWrite = useMkWrite()
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const [kept, keep] = useListState({ ...EMPTY, sort: 'gmv', q: '' })
  const { q, sort, ...f } = kept
  const [search, setSearch] = useState(q)
  const setSort = (v: string) => keep({ sort: v })
  const [pageSize, setPageSize] = usePageSize()
  const [page, setPage] = useUrlPage(`${JSON.stringify(kept)}|${pageSize}`)
  const [selected, setSelected] = useState<Map<string, number>>(new Map())
  const [form, setForm] = useState<{ koc: KocProfile | null } | null>(null)
  const [importing, setImporting] = useState(false)
  const [bulk, setBulk] = useState(false)
  const [exportError, setExportError] = useState<unknown>(null)
  useEffect(() => { const t = window.setTimeout(() => { if (search.trim() !== q) keep({ q: search.trim() }) }, 300); return () => window.clearTimeout(t) }, [search, q, keep])
  const params = { q, ...f, sort }
  const list = useQuery({ queryKey: ['marketing', 'koc-hub', params, page, pageSize], queryFn: () => get<HubPage>('/marketing/koc-hub', { ...params, page, page_size: pageSize }) })
  const batches = useQuery({ queryKey: ['marketing', 'affiliate-batches'], queryFn: () => get<HubPage['batch'][]>('/marketing/affiliate/batches') })
  const d = list.data
  const rows = d?.items ?? []
  const set = (k: keyof typeof EMPTY, v: string) => keep({ [k]: v })
  const toggle = (id: string, version: number) => setSelected((s) => { const n = new Map(s); if (n.has(id)) n.delete(id); else n.set(id, version); return n })
  const pageAll = rows.length > 0 && rows.every((r) => selected.has(r.id))
  const togglePage = () => setSelected((s) => { const n = new Map(s); for (const r of rows) { if (pageAll) n.delete(r.id); else n.set(r.id, r.version) } return n })
  const selectAll = () => setSelected(new Map((d?.selection ?? []).map((x) => [x.id, x.version])))
  const done = (msg: string) => { flash.ok(msg); setSelected(new Map()); invalidate() }

  const select = (key: keyof typeof EMPTY, label: string, options: [string, string][]) => (
    <label className="field block"><span>{label}</span><select value={f[key]} onChange={(e) => set(key, e.target.value)}>{options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
  )

  return (
    <>
      <PageHeader title="Danh sách KOC" subtitle="Hồ sơ KOC 360°. GMV Affiliate lấy từ báo cáo Creator List của kỳ đang chọn; chi phí là chi phí ghi nhận cùng kỳ."
        actions={<>
          <Button variant="secondary" onClick={() => { setExportError(null); downloadFile('/marketing/koc-hub/export', params, 'danh-sach-koc.xlsx').catch(setExportError) }}><Download className="h-4 w-4" />Xuất Excel</Button>
          {canWrite && <Button variant="secondary" onClick={() => setImporting(true)}><Upload className="h-4 w-4" />Nhập từ Excel</Button>}
          {canWrite && <Button onClick={() => setForm({ koc: null })}><Plus className="h-4 w-4" />Thêm KOC</Button>}
        </>} />
      <div className="space-y-6">
        {!canWrite && <ReadOnlyNote />}
        <Flash items={flash.items} />
        <ErrorBox error={exportError} />
        <Card padded={false}>
          <div role="tablist" aria-label="Nguồn booking" className="flex overflow-x-auto border-b border-ink-100 px-2">
            {([['', 'Tất cả', 'ALL'], ['SHOP', 'Shop', 'SHOP'], ['AGENCY', 'Agency', 'AGENCY'], ['ORGANIC', 'Organic', 'ORGANIC']] as const).map(([v, label, key]) => (
              <button key={key} role="tab" aria-selected={f.source === v} onClick={() => set('source', v)}
                className={`whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${f.source === v ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}>{label} <span className="num text-xs">({d?.counts[key] ?? 0})</span></button>
            ))}
          </div>
          <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
            <label className="field block sm:col-span-2"><span>Tìm tên, @username, agency, phụ trách, SĐT, email (không cần dấu)</span>
              <div className="relative"><Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-300" aria-hidden /><input type="search" className="!pl-8" value={search} onChange={(e) => setSearch(e.target.value)} /></div>
            </label>
            <label className="field block"><span>Sắp xếp</span><select value={sort} onChange={(e) => { setSort(e.target.value) }}><option value="gmv">Theo GMV Affiliate</option><option value="cost">Theo chi phí</option><option value="name">Theo tên</option></select></label>
            {select('status', 'Hồ sơ', [['active', 'Đang dùng'], ['inactive', 'Lưu trữ'], ['all', 'Tất cả']])}
            {select('agency', 'Agency', [['', 'Tất cả'], ['__none__', 'Chưa gán'], ...(d?.agencies ?? []).map((a): [string, string] => [a.id, a.name])])}
            {select('owner', 'Phụ trách', [['', 'Tất cả'], ['__none__', 'Chưa phân công'], ...(d?.owners ?? []).map((o): [string, string] => [o, o])])}
            {select('crm_status', 'Trạng thái KOC', [['', 'Tất cả'], ['__none__', 'Chưa có'], ...(d?.crm_statuses ?? []).map((o): [string, string] => [o, o])])}
            {select('gmv', 'GMV trong kỳ', [['', 'Tất cả'], ['positive', 'Có GMV > 0'], ['none', 'Chưa có GMV']])}
            {select('batch_id', 'Báo cáo Affiliate', [['', 'Kỳ mới nhất'], ...(batches.data ?? []).filter((b) => b?.status === 'active').map((b): [string, string] => [b!.id, batchLabel(b!)])])}
            {select('mode', 'Cách phân loại GMV', GMV_MODES.map((m): [string, string] => [m.key, m.label]))}
          </div>
          <div className="flex flex-wrap items-center gap-2 border-y border-ink-100 bg-ink-50/60 px-4 py-2 text-sm">
            <span><strong>{fmtNum(d?.matching ?? 0)}</strong> / {fmtNum(d?.total ?? 0)} KOC · {d?.batch ? `GMV kỳ ${batchLabel(d.batch)}` : 'chưa có báo cáo Affiliate (chi phí tính toàn thời gian)'}</span>
            <Button size="sm" variant="ghost" onClick={() => { setSearch(''); keep({ ...EMPTY, sort: 'gmv', q: '' }) }}>Đặt lại bộ lọc</Button>
            {canWrite && <span className="ml-auto flex flex-wrap items-center gap-2">
              <span>Đã chọn <strong>{selected.size}</strong></span>
              <Button size="sm" variant="secondary" disabled={!d?.matching} onClick={selectAll}>Chọn tất cả {Math.min(d?.matching ?? 0, d?.bulk_limit ?? 500)} kết quả</Button>
              <Button size="sm" variant="ghost" disabled={!selected.size} onClick={() => setSelected(new Map())}>Bỏ chọn</Button>
              <Button size="sm" disabled={!selected.size || selected.size > (d?.bulk_limit ?? 500)} onClick={() => setBulk(true)}><Pencil className="h-3.5 w-3.5" />Sửa hàng loạt</Button>
            </span>}
          </div>
          {list.isLoading && <Spinner />}
          <div className="px-4 py-2"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div>
          {!list.isLoading && rows.length === 0 && <div className="p-4"><Empty>{d?.total ? 'Không có KOC khớp bộ lọc.' : 'Chưa có KOC. Bấm "Thêm KOC" hoặc "Nhập từ Excel".'}</Empty></div>}
          {rows.length > 0 && (
            <Table head={[...(canWrite ? [{ label: ' ' }] : []), { label: 'KOC' }, { label: 'Nguồn / Agency' }, { label: 'Phụ trách' }, { label: 'Followers', right: true }, { label: 'GMV toàn kênh 30 ngày (nhập tay)', right: true }, { label: 'GMV Affiliate (kỳ)', right: true }, { label: 'Đơn Affiliate', right: true }, { label: 'Chi phí cùng kỳ', right: true }, { label: 'GMV / chi phí', right: true }, { label: 'Trạng thái' }]}>
              {rows.map((k) => (
                <tr key={k.id} className="align-top">
                  {canWrite && <Td><input type="checkbox" aria-label={`Chọn ${k.name}`} checked={selected.has(k.id)} onChange={() => toggle(k.id, k.version)} /></Td>}
                  <Td><Link to={`/marketing/kocs/${k.id}`} className="font-medium text-brand-700 hover:underline">{k.name}</Link><div className="text-xs text-ink-500">{k.username ? `@${k.username}` : 'Chưa có username'}{k.accounts.length > 1 ? ` · +${k.accounts.length - 1} tài khoản` : ''}</div></Td>
                  <Td><Badge tone={SOURCE_TONE[k.source_type]}>{SOURCE_LABEL[k.source_type]}</Badge>{k.agency_name && <div className="text-xs text-ink-500">{k.agency_name}</div>}</Td>
                  <Td>{k.owner_name || '—'}</Td>
                  <Td right>{numOr(k.followers, '—')}</Td>
                  <Td right>{vndOr(k.channel_gmv_30d, 'Chưa nhập')}{k.channel_metrics_as_of && <div className="text-xs text-ink-500">đến {fmtDate(k.channel_metrics_as_of)}</div>}</Td>
                  <Td right>{vndOr(k.affiliate_gmv)}</Td><Td right>{numOr(k.affiliate_orders, '—')}</Td><Td right>{fmtNum(k.period_cost)}</Td><Td right>{ratioX(k.gmv_per_cost)}</Td>
                  <Td>{k.crm_status || '—'}{k.status === 'inactive' && <div><Badge tone="gray">Lưu trữ</Badge></div>}</Td>
                </tr>
              ))}
            </Table>
          )}
          {d && d.matching > 0 && (
            <>
              {canWrite && <label className="flex min-h-10 items-center gap-2 border-t border-ink-100 px-5 py-2 text-sm"><input type="checkbox" checked={pageAll} onChange={togglePage} />Chọn cả trang này</label>}
              <Pagination page={d.page} pageSize={pageSize} total={d.matching} unit="KOC" busy={list.isFetching} onPage={setPage} onPageSize={setPageSize} />
            </>
          )}
        </Card>
        <p className="text-xs text-ink-500">Hai loại GMV không cộng với nhau: GMV toàn kênh là số nhập tay của cả kênh KOC; GMV Affiliate là doanh số bán cho shop trong kỳ báo cáo. GMV / chi phí không phải lợi nhuận.</p>
      </div>
      {form && <KocProfileModal koc={form.koc} onClose={() => setForm(null)} onSaved={(k) => { setForm(null); done(`Đã lưu hồ sơ ${k.name}.`) }} />}
      {importing && <KocImportModal onClose={() => setImporting(false)} onDone={(m) => { setImporting(false); done(m) }} />}
      {bulk && <BulkEditModal targets={[...selected].map(([id, version]) => ({ id, version }))} onClose={() => setBulk(false)} onDone={(n) => { setBulk(false); done(`Đã cập nhật và ghi lịch sử ${n} KOC.`) }} />}
    </>
  )
}
