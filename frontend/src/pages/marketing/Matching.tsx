import { useMutation, useQuery } from '@tanstack/react-query'
import { Link2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { KocPicker } from '../../components/marketing-koc-forms'
import { batchLabel, type Batch } from '../../components/marketing-ref-model'
import { ConfirmModal, Flash, ReadOnlyNote, useFlash, useInvalidateMk, useMkWrite } from '../../components/marketing-ui'
import { Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td, Pagination, Copyable } from '../../components/ui'
import { del, get, post } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'
import { useKept } from '../../lib/kept'
import { usePageSize } from '../../lib/prefs'

interface Unmatched { total: number; offset: number; items: { username: string; username_norm: string; gmv: number; orders: number; live_gmv: number; video_gmv: number }[]; batch: Batch | null; batches: Batch[] }
interface Decision { id: string; username: string; shop_key: string; koc_id: string | null; koc_name: string | null; note: string; verified_at: string }

export default function Matching() {
  const canWrite = useMkWrite()
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const [batch, setBatch] = useKept('batch', '')
  const [search, setSearch] = useKept('search', '')
  const [q, setQ] = useState(() => search.trim())
  const [pageSize, setPageSize] = usePageSize()
  const [page, setPage] = useKept('page', 1)
  useEffect(() => { const t = window.setTimeout(() => { if (search.trim() !== q) { setQ(search.trim()); setPage(1) } }, 300); return () => window.clearTimeout(t) }, [search, q, setPage])
  const list = useQuery({ queryKey: ['marketing', 'unmatched', batch, q, page, pageSize], queryFn: () => get<Unmatched>('/marketing/affiliate/unmatched', { batch_id: batch, q, offset: (page - 1) * pageSize, limit: pageSize }) })
  const decisions = useQuery({ queryKey: ['marketing', 'decisions'], queryFn: () => get<Decision[]>('/marketing/affiliate/decisions') })
  const [link, setLink] = useState<string | null>(null)
  const [koc, setKoc] = useState('')
  const [note, setNote] = useState('')
  const [thisShop, setThisShop] = useState(false)
  const [drop, setDrop] = useState<Decision | null>(null)
  const save = useMutation({
    mutationFn: (v: { username: string; koc_id: string | null }) => post('/marketing/affiliate/decisions', { ...v, note, shop_key: thisShop && list.data?.batch ? list.data.batch.shop_key : '*' }),
    onSuccess: (_r, v) => { setLink(null); flash.ok(v.koc_id ? `Đã liên kết @${v.username}.` : `Đã đánh dấu @${v.username} không phải KOC của mình.`); invalidate() },
  })
  const remove = useMutation({ mutationFn: (d: Decision) => del(`/marketing/affiliate/decisions/${d.id}`), onSuccess: () => { setDrop(null); flash.ok('Đã bỏ quyết định; username quay về khớp tự động.'); invalidate() } })
  const d = list.data
  return (
    <>
      <PageHeader title="Đối soát tài khoản TikTok" subtitle="Liên kết tài khoản trong báo cáo Affiliate với hồ sơ KOC. Không tự coi mọi creator là KOC của mình." />
      <div className="space-y-6">
        {!canWrite && <ReadOnlyNote />}
        <Notice tone="info">Hệ thống chỉ tự khớp khi username trùng chính xác một KOC (hồ sơ hoặc tài khoản phụ). Quyết định tay được ưu tiên.</Notice>
        <Flash items={flash.items} />
        <Card title={`Chưa đối soát (${fmtNum(d?.total ?? 0)}) · xếp theo GMV`} padded={false}>
          <div className="grid gap-3 p-4 sm:grid-cols-2">
            <label className="field block"><span>Báo cáo</span><select value={batch} onChange={(e) => { setBatch(e.target.value); setPage(1) }}><option value="">Kỳ mới nhất</option>{(d?.batches ?? []).map((b) => <option key={b.id} value={b.id}>{batchLabel(b)}</option>)}</select></label>
            <label className="field block"><span>Tìm username</span><input type="search" value={search} onChange={(e) => setSearch(e.target.value)} /></label>
          </div>
          {list.isLoading && <Spinner />}
          <div className="px-4"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div>
          {d && !d.batch ? <div className="p-4"><Empty>Chưa có báo cáo Creator List. <Link to="/marketing/datacenter" className="text-brand-700 underline">Nhập ở TikTok Data Center</Link></Empty></div> : d && d.items.length === 0 ? <div className="p-4"><Empty>Không có tài khoản chưa đối soát.</Empty></div> : d && (
            <>
              <Table head={[{ label: 'Username TikTok' }, { label: 'GMV', right: true }, { label: 'Đơn', right: true }, { label: 'GMV LIVE', right: true }, { label: 'GMV Video', right: true }, { label: 'Đối soát', right: true }]}>
                {d.items.map((r) => (
                  <tr key={r.username_norm}><Td><Copyable value={r.username_norm} label="username">@{r.username_norm}</Copyable></Td><Td right>{fmtNum(r.gmv)}</Td><Td right>{fmtNum(r.orders)}</Td><Td right>{fmtNum(r.live_gmv)}</Td><Td right>{fmtNum(r.video_gmv)}</Td>
                    <Td right>{canWrite && <span className="inline-flex gap-1"><Button size="sm" variant="secondary" onClick={() => { save.reset(); setKoc(''); setNote(''); setThisShop(false); setLink(r.username_norm) }}><Link2 className="h-3.5 w-3.5" />Liên kết KOC</Button><Button size="sm" variant="ghost" onClick={() => { setNote(''); setThisShop(false); save.mutate({ username: r.username_norm, koc_id: null }) }}>Không phải KOC của mình</Button></span>}</Td></tr>
                ))}
              </Table>
              <Pagination page={page} pageSize={pageSize} total={d.total} unit="tài khoản" busy={list.isFetching} onPage={setPage} onPageSize={(n) => { setPageSize(n); setPage(1) }} />
            </>
          )}
        </Card>
        <Card title="Quyết định đối soát tay" padded={false}>
          <div className="px-4"><ErrorBox error={decisions.error ?? (link ? null : save.error)} /></div>
          {decisions.data?.length === 0 ? <div className="p-4"><Empty>Chưa có quyết định tay.</Empty></div> : (
            <Table paginate unit="quyết định" pageParam="p69" head={[{ label: 'Username' }, { label: 'KOC' }, { label: 'Phạm vi' }, { label: 'Ghi chú' }, { label: 'Ngày' }, { label: '' }]}>
              {(decisions.data ?? []).map((x) => <tr key={x.id}><Td>@{x.username}</Td><Td>{x.koc_id ? <Link to={`/marketing/kocs/${x.koc_id}`} className="text-brand-700 underline">{x.koc_name}</Link> : 'Không phải KOC của mình'}</Td><Td>{x.shop_key === '*' ? 'Mọi gian hàng' : x.shop_key}</Td><Td>{x.note || '—'}</Td><Td>{fmtDate(x.verified_at)}</Td><Td right>{canWrite && <Button size="sm" variant="ghost" onClick={() => { remove.reset(); setDrop(x) }}>Bỏ</Button>}</Td></tr>)}
            </Table>
          )}
        </Card>
      </div>
      {link && (
        <Modal open title={`Liên kết @${link} với KOC`} onClose={() => setLink(null)} footer={<><Button variant="ghost" onClick={() => setLink(null)}>Hủy</Button><Button loading={save.isPending} disabled={!koc} onClick={() => save.mutate({ username: link, koc_id: koc })}>Xác nhận liên kết</Button></>}>
          <div className="space-y-3">
            <KocPicker value={koc} onChange={setKoc} />
            <Field label="Ghi chú xác minh"><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={thisShop} onChange={(e) => setThisShop(e.target.checked)} />Chỉ áp dụng cho gian hàng của báo cáo này</label>
            <ErrorBox error={save.error} />
          </div>
        </Modal>
      )}
      {drop && <ConfirmModal title="Bỏ quyết định đối soát" confirmLabel="Bỏ quyết định" loading={remove.isPending} error={remove.error} onClose={() => setDrop(null)} onConfirm={() => remove.mutate(drop)}>Username @{drop.username} sẽ quay về khớp tự động. Nhật ký vẫn lưu quyết định cũ.</ConfirmModal>}
    </>
  )
}
